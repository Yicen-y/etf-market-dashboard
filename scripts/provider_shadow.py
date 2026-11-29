"""Isolated read-only baseline comparison for explicitly configured providers."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
from requests.exceptions import Timeout as RequestsTimeout
import sqlite3
from time import monotonic, sleep
from uuid import uuid4

from .fetch_data import FetchResult
from .provider_registry import ProviderRegistry
from .provider_source_selection import SourceSelection, SourceSelectionPolicy
from .providers import DataRequest


PARSER_VERSION = "shadow-index-v1"
RETRYABLE = frozenset({"TIMEOUT", "NETWORK", "RATE_LIMIT"})
BASELINE_TABLES = {
    "index_daily_close": ("index_prices", "index_code", "close_value"),
    "industry_total_return": ("industry_total_return_prices", "index_code", "close_value"),
    "etf_daily_close": ("etf_prices", "product_code", "close_price"),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS shadow_runs (
 task_id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL, instrument_id TEXT NOT NULL,
 status TEXT NOT NULL, reason_code TEXT, selection_reason TEXT NOT NULL,
 provider_id TEXT NOT NULL, upstream_id TEXT NOT NULL, provider_symbol TEXT NOT NULL,
 request_json TEXT NOT NULL, requested_at TEXT NOT NULL, fetched_at TEXT,
 candidate_rows INTEGER NOT NULL, raw_sha256 TEXT, raw_payload BLOB,
 parser_version TEXT NOT NULL, compare_json TEXT NOT NULL, duration_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS shadow_comparisons (
 task_id TEXT NOT NULL, trade_date TEXT NOT NULL, baseline_value REAL,
 candidate_value REAL, status TEXT NOT NULL, absolute_difference REAL,
 relative_difference REAL, jump INTEGER NOT NULL,
 PRIMARY KEY(task_id,trade_date)
);
CREATE TABLE IF NOT EXISTS provider_attempts (
 attempt_id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
 provider_id TEXT NOT NULL, role TEXT NOT NULL, upstream_id TEXT NOT NULL,
 status TEXT NOT NULL, error_class TEXT, duration_ms INTEGER NOT NULL,
 fetched_rows INTEGER NOT NULL, latest_date TEXT, attempted_at TEXT NOT NULL
);
"""


def classify_provider_error(error: Exception) -> str:
    status = getattr(error, "status_code", None) or getattr(getattr(error, "response", None), "status_code", None)
    if status in (401, 403) or isinstance(error, PermissionError):
        return "AUTH"
    if status == 429:
        return "RATE_LIMIT"
    if isinstance(error, (TimeoutError, RequestsTimeout)):
        return "TIMEOUT"
    if isinstance(error, FileNotFoundError):
        return "CONFIG"
    if isinstance(error, (ConnectionError, OSError)):
        return "NETWORK"
    if isinstance(error, (KeyError, TypeError, AttributeError, json.JSONDecodeError)):
        return "SCHEMA_CHANGED"
    if isinstance(error, ValueError):
        message = str(error).lower()
        if "basis" in message or "return" in message or "口径" in message:
            return "BASIS_CONFLICT"
        if "identity" in message or "instrument" in message or "symbol" in message:
            return "IDENTITY_CONFLICT"
        return "VALIDATION"
    return "UPSTREAM_ERROR"


def _safe_value(value: object) -> Decimal | None:
    try:
        number = Decimal(str(value))
        return number if number.is_finite() and number > 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tolerance(request: DataRequest) -> Decimal | None:
    # Mirrors the existing index publication gate; no permissive generic default.
    if request.dataset_id == "index_daily_close":
        return Decimal("0.00005") if request.market == "CNI" else Decimal("0.005")
    if request.dataset_id == "industry_total_return":
        return Decimal("0")  # No approved cross-source tolerance exists yet.
    if request.dataset_id == "etf_daily_close":
        return Decimal("0")  # ETF source basis needs its own comparison contract.
    return None


def _baseline_rows(path: Path, request: DataRequest) -> list[tuple[str, object]]:
    if request.dataset_id not in BASELINE_TABLES:
        return []
    table, code_column, value_column = BASELINE_TABLES[request.dataset_id]
    code = request.instrument_id.rsplit(":", 1)[1]
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        return db.execute(f"SELECT trade_date,{value_column} FROM {table} "
                          f"WHERE {code_column}=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date",
                          (code, request.start_date, request.end_date)).fetchall()


def _compare(request: DataRequest, baseline: list[tuple[str, object]], result: FetchResult):
    tolerance = _tolerance(request)
    if tolerance is None or request.return_type in {"UNKNOWN", "unverified"}:
        return {"status": "INCOMPARABLE", "reason_code": "BASIS_UNCONFIRMED"}, []
    field = "closePrice" if request.dataset_id == "etf_daily_close" else "closeValue"
    baseline_by_day = {day: _safe_value(value) for day, value in baseline}
    candidate_by_day: dict[str, list[Decimal | None]] = {}
    for row in result.rows:
        day = str(row.get("tradeDate", ""))
        if len(day) != 8 or not day.isdigit() or not request.start_date <= day <= request.end_date:
            return {"status": "INCOMPARABLE", "reason_code": "SCHEMA_CHANGED"}, []
        try:
            parsed_day = datetime.strptime(day, "%Y%m%d")
        except ValueError:
            return {"status": "INCOMPARABLE", "reason_code": "SCHEMA_CHANGED"}, []
        if request.calendar in {"MAINLAND", "SH", "SZ"} and parsed_day.weekday() >= 5:
            return {"status": "INCOMPARABLE", "reason_code": "CALENDAR_CONFLICT"}, []
        candidate_by_day.setdefault(day, []).append(_safe_value(row.get(field)))
    if not baseline_by_day:
        return {"status": "INCOMPARABLE", "reason_code": "NO_BASELINE"}, []
    if any(len(values) != 1 for values in candidate_by_day.values()):
        return {"status": "INCOMPARABLE", "reason_code": "DUPLICATE_DATE"}, []
    candidate = {day: values[0] for day, values in candidate_by_day.items()}
    baseline_days = set(baseline_by_day)
    candidate_days = set(candidate)
    missing = sorted(baseline_days - candidate_days)
    extra = sorted(candidate_days - baseline_days)
    invalid = sorted(day for day, value in candidate.items() if value is None)
    revisions = []
    jumps = []
    comparisons = []
    absolute = []
    relative = []
    previous = None
    common_valid = 0
    for day in sorted(baseline_days | candidate_days):
        old, new = baseline_by_day.get(day), candidate.get(day)
        delta = abs(old - new) if old is not None and new is not None else None
        relative_delta = delta / old if delta is not None and old else None
        if day in baseline_days and day not in candidate_days:
            state = "MISSING_SHADOW"
        elif day in candidate_days and day not in baseline_days:
            state = "UNPUBLISHED_SHADOW_DATE"
        elif old is None or new is None:
            state = "INVALID_VALUE"
        else:
            common_valid += 1
            absolute.append(delta)
            relative.append(relative_delta)
            state = "MATCH" if delta <= tolerance else "REVISION"
            if state == "REVISION":
                revisions.append(day)
            if previous is not None:
                old_prior, new_prior = previous
                return_gap = abs(new / new_prior - old / old_prior)
                if return_gap > 2 * tolerance / old:
                    jumps.append(day)
            previous = (old, new)
        comparisons.append((day, float(old) if old is not None else None,
                            float(new) if new is not None else None, state,
                            float(delta) if delta is not None else None,
                            float(relative_delta) if relative_delta is not None else None,
                            int(day in jumps)))
    valid_shadow = sorted(day for day, value in candidate.items() if value is not None)
    latest_baseline = max(baseline_days)
    latest_shadow = max(valid_shadow) if valid_shadow else None
    lag = max(0, (datetime.strptime(latest_baseline, "%Y%m%d") -
                  datetime.strptime(latest_shadow, "%Y%m%d")).days) if latest_shadow else None
    summary = {
        "status": "MATCH" if common_valid and not (missing or extra or invalid or revisions) else
                  "INCOMPARABLE" if not common_valid else "DIFFERENT",
        "reason_code": None if common_valid else "NO_COMMON_DATES",
        "baseline_coverage": [min(baseline_days), latest_baseline],
        "shadow_coverage": [min(candidate_days), max(candidate_days)] if candidate_days else None,
        "common_dates": common_valid, "missing_shadow_dates": missing,
        "unpublished_shadow_dates": extra, "invalid_dates": invalid,
        "historical_revisions": revisions, "jump_dates": jumps, "lag_days": lag,
        "max_absolute_difference": float(max(absolute)) if absolute else None,
        "max_relative_difference": float(max(relative)) if relative else None,
        "tolerance_absolute": str(tolerance),
    }
    return summary, comparisons


class ShadowRunner:
    """Never opens the baseline for writing; evidence lives in a separate DB."""

    def __init__(self, providers: ProviderRegistry, policy: SourceSelectionPolicy,
                 baseline_path: Path, evidence_path: Path):
        self.providers = providers
        self.policy = policy
        self.baseline_path = Path(baseline_path).resolve()
        self.evidence_path = Path(evidence_path).resolve()
        if self.baseline_path == self.evidence_path:
            raise ValueError("shadow evidence must use a separate database")
        if not self.baseline_path.is_file():
            raise FileNotFoundError(self.baseline_path)
        if self.evidence_path.exists():
            try:
                with sqlite3.connect(self.evidence_path.as_uri() + "?mode=ro", uri=True) as db:
                    known = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shadow_runs'").fetchone()
            except sqlite3.Error as error:
                raise ValueError("shadow evidence path is not a shadow database") from error
            if not known:
                raise ValueError("shadow evidence path is not a shadow database")

    def _attempt(self, db: sqlite3.Connection, task_id: str, selection: SourceSelection,
                 request: DataRequest, *, max_retries: int) -> tuple[FetchResult | None, str | None]:
        for attempt in range(max_retries + 1):
            started = monotonic()
            when = _utcnow()
            result = None
            error_class = None
            try:
                result = self.providers.fetch(selection.provider_id, request)
                if result.status != "success":
                    raise ValueError("fetch status is not success")
            except Exception as error:
                error_class = classify_provider_error(error)
            rows = result.rows if result is not None else []
            dates = [str(row.get("tradeDate")) for row in rows if row.get("tradeDate")]
            db.execute("INSERT INTO provider_attempts(task_id,provider_id,role,upstream_id,status,error_class,"
                       "duration_ms,fetched_rows,latest_date,attempted_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (task_id, selection.provider_id, selection.rule.role, selection.capability.upstream,
                        "SUCCESS" if error_class is None else "FAILED", error_class,
                        round((monotonic() - started) * 1000), len(rows), max(dates) if dates else None, when))
            if error_class is None:
                return result, None
            if error_class not in RETRYABLE or attempt >= max_retries:
                return None, error_class
            sleep(min(0.1 * (attempt + 1), 0.3))
        raise AssertionError("unreachable")

    def run(self, request: DataRequest, *, shadow_provider_id: str, task_id: str | None = None,
            probe_primary: bool = False, max_retries: int = 0) -> dict:
        if max_retries not in (0, 1, 2):
            raise ValueError("max_retries must be 0, 1 or 2")
        task_id = task_id or uuid4().hex
        selections = self.policy.select(request, role="SHADOW")
        selection = next((item for item in selections if item.provider_id == shadow_provider_id), None)
        if selection is None:
            raise ValueError("shadow provider was not explicitly enabled")
        self.evidence_path.parent.mkdir(parents=True, exist_ok=True)
        safe_request = {key: getattr(request, key) for key in (
            "instrument_id", "dataset_type", "market", "start_date", "end_date",
            "adjustment", "return_type", "currency", "unit", "calendar", "as_of")}
        with sqlite3.connect(self.evidence_path) as db:
            db.executescript(SCHEMA)
            old = db.execute("SELECT compare_json,request_json,provider_id FROM shadow_runs WHERE task_id=?", (task_id,)).fetchone()
            if old:
                previous = json.loads(old[1])
                if old[2] != shadow_provider_id or any(previous[key] != value for key, value in safe_request.items()
                                                       if key != "as_of"):
                    raise ValueError("task ID already belongs to another shadow request")
                return json.loads(old[0])
            started = monotonic()
            requested_at = _utcnow()
            primary_status = "NOT_PROBED"
            if probe_primary:
                primary = self.policy.select(request, role="PRIMARY")
                if primary:
                    _, primary_error = self._attempt(db, task_id, primary[0], request, max_retries=max_retries)
                    primary_status = "FAILED" if primary_error else "SUCCESS"
            rule = selection.rule
            cap = selection.capability
            result = None
            comparisons = []
            if not rule.symbol_verified or not rule.mapping_evidence or rule.expected_symbol != cap.provider_symbol:
                summary = {"status": "INCOMPARABLE", "reason_code": "SYMBOL_UNCONFIRMED"}
            elif rule.expected_upstream != cap.upstream:
                summary = {"status": "INCOMPARABLE", "reason_code": "UPSTREAM_CONFLICT"}
            elif not rule.basis_evidence or (
                    rule.expected_return_type, rule.expected_adjustment, rule.expected_unit,
                    rule.expected_currency, rule.expected_calendar) != (
                    request.return_type, request.adjustment, request.unit,
                    request.currency, request.calendar) or request.return_type in {"UNKNOWN", "unverified"}:
                summary = {"status": "INCOMPARABLE", "reason_code": "BASIS_UNCONFIRMED"}
            else:
                result, error_class = self._attempt(db, task_id, selection, request, max_retries=max_retries)
                if error_class:
                    summary = {"status": "INCOMPARABLE" if error_class in {"IDENTITY_CONFLICT", "BASIS_CONFLICT"}
                               else "SHADOW_FAILED", "reason_code": error_class}
                elif result.upstream != cap.upstream:
                    summary = {"status": "INCOMPARABLE", "reason_code": "UPSTREAM_CONFLICT"}
                else:
                    baseline = _baseline_rows(self.baseline_path, request)
                    summary, comparisons = _compare(request, baseline, result)
            summary = {"task_id": task_id, "dataset_id": request.dataset_id,
                       "instrument_id": request.instrument_id, "shadow_provider_id": shadow_provider_id,
                       "primary_status": primary_status, "max_absolute_difference": None, **summary}
            db.execute("INSERT INTO shadow_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (task_id, request.dataset_id, request.instrument_id, summary["status"],
                        summary.get("reason_code"), selection.reason, shadow_provider_id,
                        result.upstream if result else cap.upstream, cap.provider_symbol,
                        json.dumps(safe_request, sort_keys=True), requested_at,
                        result.fetched_at if result else None, len(result.rows) if result else 0,
                        result.raw_sha256 if result else None, result.raw_bytes if result else None,
                        PARSER_VERSION, json.dumps(summary, ensure_ascii=False, sort_keys=True),
                        round((monotonic() - started) * 1000)))
            db.executemany("INSERT INTO shadow_comparisons VALUES (?,?,?,?,?,?,?,?)",
                           [(task_id, *row) for row in comparisons])
            return summary

    def quality_report(self) -> list[dict]:
        if not self.evidence_path.exists():
            return []
        with sqlite3.connect(self.evidence_path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            rows = db.execute("SELECT task_id,provider_id,role,upstream_id,status,error_class,duration_ms,latest_date "
                              "FROM provider_attempts ORDER BY attempt_id").fetchall()
            comparisons = db.execute("SELECT provider_id,status,compare_json FROM shadow_runs").fetchall()
        grouped: dict[tuple[str, str], dict] = {}
        for task_id, provider, role, upstream, status, error, duration, latest in rows:
            item = grouped.setdefault((provider, upstream), {"requests": {}, "attempts": 0,
                                                             "error_counts": Counter(), "latest": None})
            key = (task_id, role)
            logical = item["requests"].setdefault(key, {"success": False, "duration": 0})
            logical["success"] |= status == "SUCCESS"
            logical["duration"] += duration
            item["attempts"] += 1
            if error:
                item["error_counts"][error] += 1
            if latest and (item["latest"] is None or latest > item["latest"]):
                item["latest"] = latest
        reports = []
        for (provider, upstream), item in sorted(grouped.items()):
            requests = tuple(item["requests"].values())
            statuses = Counter(status for source, status, _ in comparisons if source == provider)
            lags = [json.loads(payload).get("lag_days") for source, _, payload in comparisons if source == provider]
            reports.append({"provider_id": provider, "upstream_id": upstream,
                            "requests": len(requests), "attempts": item["attempts"],
                            "success_rate": sum(req["success"] for req in requests) / len(requests),
                            "mean_duration_ms": sum(req["duration"] for req in requests) / len(requests),
                            "latest_data_date": item["latest"],
                            "error_counts": dict(item["error_counts"]),
                            "comparison_status_counts": dict(statuses),
                            "max_lag_days": max((lag for lag in lags if lag is not None), default=None)})
        return reports
