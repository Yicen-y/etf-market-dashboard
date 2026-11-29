"""Store the 17 requested CSI industry total-return series in separate SQLite tables."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import uuid

from .config import DATABASE_PATH
from .fetch_data import fetch_exchange_trading_dates
from .index_verification import _fetch


INDICES = (
    ("H20596", "煤炭", "周期"), ("H00819", "有色金属", "周期"),
    ("H20229", "军工", "制造"), ("H20522", "新能源汽车", "成长"),
    ("H20539", "白酒", "消费"), ("H00807", "食品饮料", "消费"),
    ("H20451", "医疗", "医药"), ("H21152", "创新药", "医药"),
    ("H20180", "银行", "金融"), ("H20168", "证券", "金融"),
    ("H20595", "保险", "金融"), ("H20025", "地产", "地产"),
    ("H20184", "半导体", "科技"), ("H20651", "计算机", "科技"),
    ("H21071", "人工智能", "科技"), ("H21151", "光伏", "新能源"),
    ("H00941", "新能源", "新能源"),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS industry_total_return_indices (
 index_code TEXT PRIMARY KEY, name TEXT NOT NULL, rotation_category TEXT NOT NULL,
 provider_symbol TEXT NOT NULL, return_type TEXT NOT NULL CHECK(return_type='total_return'),
 source_url TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS industry_total_return_batches (
 batch_id TEXT PRIMARY KEY, index_code TEXT NOT NULL, request_start TEXT NOT NULL,
 request_end TEXT NOT NULL, row_count INTEGER NOT NULL, raw_sha256 TEXT NOT NULL,
 raw_payload BLOB NOT NULL, fetched_at TEXT NOT NULL, source_url TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS industry_total_return_prices (
 trade_date TEXT NOT NULL, index_code TEXT NOT NULL, close_value REAL NOT NULL CHECK(close_value>0),
 source TEXT NOT NULL, batch_id TEXT NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(index_code,trade_date),
 FOREIGN KEY(index_code) REFERENCES industry_total_return_indices(index_code),
 FOREIGN KEY(batch_id) REFERENCES industry_total_return_batches(batch_id)
);
CREATE INDEX IF NOT EXISTS ix_industry_total_return_prices_date
 ON industry_total_return_prices(trade_date);
CREATE TABLE IF NOT EXISTS industry_total_return_attempts (
 attempt_id TEXT PRIMARY KEY, index_code TEXT NOT NULL, request_start TEXT NOT NULL,
 request_end TEXT NOT NULL, state TEXT NOT NULL, reason_code TEXT,
 started_at TEXT NOT NULL, completed_at TEXT NOT NULL,
 provider_id TEXT NOT NULL, upstream_id TEXT NOT NULL, provider_symbol TEXT NOT NULL,
 return_type TEXT NOT NULL, parser_version TEXT NOT NULL,
 raw_sha256 TEXT, raw_payload BLOB, row_count INTEGER NOT NULL,
 records_added INTEGER NOT NULL, records_revised INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_industry_attempts_code_time
 ON industry_total_return_attempts(index_code,completed_at);
CREATE TABLE IF NOT EXISTS industry_total_return_revisions (
 revision_id INTEGER PRIMARY KEY AUTOINCREMENT, index_code TEXT NOT NULL,
 trade_date TEXT NOT NULL, old_value REAL NOT NULL, new_value REAL NOT NULL,
 old_batch_id TEXT NOT NULL, new_batch_id TEXT NOT NULL, detected_at TEXT NOT NULL,
 UNIQUE(index_code,trade_date,new_batch_id)
);
"""


def validate(result, code: str, calendar: set[str], start: str, end: str) -> list[tuple[str, float]]:
    if (result.provider != "CSI official HTTP" or result.upstream != "CSI"
        or result.status != "success" or not result.raw_bytes or not result.raw_sha256
        or not str(result.source_url or "").startswith("https://www.csindex.com.cn/")
        or hashlib.sha256(result.raw_bytes).hexdigest() != result.raw_sha256):
        raise ValueError(f"{code}: official raw response missing")
    if not result.rows:
        raise ValueError(f"{code}: no observations")
    observations = []
    seen = set()
    for row in result.rows:
        day, value = row["tradeDate"], float(row["closeValue"])
        if row["indexCode"] != code or not start <= day <= end:
            raise ValueError(f"{code}: response identity or date mismatch")
        if "Total Return" not in str(row.get("indexNameEnAll") or ""):
            raise ValueError(f"{code}: provider did not identify a total-return series")
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{code}: invalid close on {day}")
        if day not in calendar:
            if day == start:
                continue  # CSI can include a prior holiday placeholder at the range boundary.
            raise ValueError(f"{code}: unexpected non-trading date {day}")
        if day in seen:
            raise ValueError(f"{code}: duplicate trading day {day}")
        seen.add(day)
        observations.append((day, value))
    observations.sort()
    if not observations:
        raise ValueError(f"{code}: no exchange trading days")
    expected = {day for day in calendar if observations[0][0] <= day <= observations[-1][0]}
    missing = sorted(expected - seen)
    if missing:
        raise ValueError(f"{code}: {len(missing)} missing trading days, first {missing[0]}")
    return observations


def _existing_prices(database: Path) -> dict[str, dict[str, float]]:
    if not database.exists():
        return {}
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='industry_total_return_prices'").fetchone():
            return {}
        prices: dict[str, dict[str, float]] = {}
        for code, day, value in db.execute("SELECT index_code,trade_date,close_value FROM industry_total_return_prices"):
            prices.setdefault(code, {})[day] = value
        return prices


def _failure_reason(error: Exception) -> tuple[str, str]:
    if isinstance(error, TimeoutError):
        return "FAILED", "UPSTREAM_TIMEOUT"
    if isinstance(error, (ConnectionError, OSError)):
        return "FAILED", "SOURCE_UNAVAILABLE"
    if isinstance(error, sqlite3.Error):
        return "FAILED", "DATABASE_ERROR"
    detail = str(error).lower()
    if "total-return" in detail:
        return "PENDING_VERIFICATION", "RETURN_TYPE_UNCONFIRMED"
    if "identity" in detail:
        return "PENDING_VERIFICATION", "IDENTITY_MISMATCH"
    if "raw response" in detail:
        return "PENDING_VERIFICATION", "SOURCE_EVIDENCE_INCOMPLETE"
    if "trading" in detail or "duplicate" in detail:
        return "PENDING_VERIFICATION", "CALENDAR_CONFLICT"
    return "PENDING_VERIFICATION", "VALIDATION_FAILED"


def _attempt(db: sqlite3.Connection, code: str, request_start: str, end: str, state: str,
             reason_code: str | None, started_at: str, result, count: int,
             added: int, revised: int, task_id: str | None = None) -> str:
    now = datetime.now(timezone.utc).isoformat()
    raw = getattr(result, "raw_bytes", None)
    raw = raw if isinstance(raw, bytes) else None
    attempt_id = f"{task_id}:{uuid.uuid4().hex}" if task_id else uuid.uuid4().hex
    db.execute("""INSERT INTO industry_total_return_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (attempt_id, code, request_start, end, state, reason_code,
                started_at, now, "official_industry_http", getattr(result, "upstream", "CSI"),
                f"{code}.CSI", "total_return", "industry-sync-v1",
                hashlib.sha256(raw).hexdigest() if raw else None, raw, count, added, revised))
    return attempt_id


def sync(database: Path = DATABASE_PATH, *, start: str = "20190101", end: str,
         overlap_days: int = 7, full: bool = False,
         fetcher=_fetch, calendar_fetcher=fetch_exchange_trading_dates, dry_run=False,
         task_id: str | None = None, skip_verified: bool = False) -> list[dict]:
    if overlap_days < 1:
        raise ValueError("overlap_days must be positive")
    datetime.strptime(start, "%Y%m%d")
    datetime.strptime(end, "%Y%m%d")
    if start > end:
        raise ValueError("start must not be after end")
    existing = _existing_prices(database)
    windows = {}
    for code, _, _ in INDICES:
        latest = max(existing.get(code, {}), default=None)
        windows[code] = max(start, (datetime.strptime(latest, "%Y%m%d") - timedelta(days=overlap_days)).strftime("%Y%m%d")) if latest and not full else start
    ready = set()
    if skip_verified and not full and database.is_file():
        with sqlite3.connect(database) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='industry_total_return_attempts'").fetchone():
                for code in windows:
                    if end not in existing.get(code, {}):
                        continue
                    last = db.execute("""SELECT state FROM industry_total_return_attempts
                        WHERE index_code=? ORDER BY completed_at DESC,rowid DESC LIMIT 1""", (code,)).fetchone()
                    if last and last[0] in {"SUCCESS", "NO_NEW_DATA"}:
                        ready.add(code)
    pending = [begin for code, begin in windows.items() if code not in ready]
    calendar = set(calendar_fetcher(min(pending), end)) if pending else set()
    if pending and not calendar:
        raise ValueError("exchange trading calendar is unavailable")
    summary = []
    if not dry_run:
        database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(database) as db:
            db.executescript(SCHEMA)
    for code, name, category in INDICES:
        if code in ready:
            summary.append({"code": code, "name": name, "state": "NO_NEW_DATA", "last": end,
                            "reasonCode": "ALREADY_VERIFIED", "added": 0, "revised": 0})
            continue
        request_start = windows[code]
        started_at = datetime.now(timezone.utc).isoformat()
        result = None
        try:
            result = fetcher(code, request_start, end)
            latest = max(existing.get(code, {}), default=None)
            if not result.rows and latest and not any(latest < day <= end for day in calendar):
                if (result.provider != "CSI official HTTP" or result.upstream != "CSI"
                    or result.status != "success" or not str(result.source_url or "").startswith(
                        "https://www.csindex.com.cn/")):
                    raise ValueError(f"{code}: official raw response missing")
                rows = []
            else:
                rows = validate(result, code, calendar, request_start, end)
            if rows and max(day for day, _ in rows) < max(day for day in calendar if day <= end):
                raise ValueError(f"{code}: missing trading days at the requested tail")
            previous = existing.get(code, {})
            added = sum(day not in previous for day, _ in rows)
            revised = sum(day in previous and previous[day] != value for day, value in rows)
            state = "SUCCESS" if added or revised else "NO_NEW_DATA"
            attempt_id = None
            if not rows:
                if not dry_run:
                    with sqlite3.connect(database) as db:
                        attempt_id = _attempt(db, code, request_start, end, state, None, started_at,
                                              result, 0, 0, 0, task_id)
                summary.append({"code": code, "name": name, "state": state, "count": 0,
                                "requestStart": request_start, "first": None, "last": latest,
                                "added": 0, "revised": 0, "rawSha256": result.raw_sha256,
                                "attemptId": attempt_id})
                continue
            if not dry_run:
                now = datetime.now(timezone.utc).isoformat()
                digest = hashlib.sha256(result.raw_bytes).hexdigest() if result.raw_bytes else None
                batch_id = hashlib.sha256(f"{code}:{request_start}:{end}:{digest}".encode()).hexdigest()
                with sqlite3.connect(database, timeout=10) as db:
                    db.execute("PRAGMA foreign_keys=ON")
                    db.execute("BEGIN IMMEDIATE")
                    with db:
                        current = dict(db.execute("""SELECT trade_date,close_value
                            FROM industry_total_return_prices WHERE index_code=?
                            AND trade_date BETWEEN ? AND ?""", (code, request_start, end)))
                        added = sum(day not in current for day, _ in rows)
                        revised = sum(day in current and current[day] != value for day, value in rows)
                        state = "SUCCESS" if added or revised else "NO_NEW_DATA"
                        db.execute("""INSERT INTO industry_total_return_indices VALUES(?,?,?,?,?,?,?)
                            ON CONFLICT(index_code) DO UPDATE SET name=excluded.name,
                            rotation_category=excluded.rotation_category,provider_symbol=excluded.provider_symbol,
                            return_type=excluded.return_type,source_url=excluded.source_url,updated_at=excluded.updated_at""",
                            (code, name, category, f"{code}.CSI", "total_return", result.source_url, now))
                        db.execute("INSERT OR IGNORE INTO industry_total_return_batches VALUES(?,?,?,?,?,?,?,?,?)",
                            (batch_id, code, request_start, end, len(rows), digest,
                             result.raw_bytes, result.fetched_at, result.source_url))
                        for day, value in rows:
                            old = db.execute("""SELECT close_value,batch_id FROM industry_total_return_prices
                                WHERE index_code=? AND trade_date=?""", (code, day)).fetchone()
                            if old and old[0] != value:
                                db.execute("""INSERT OR IGNORE INTO industry_total_return_revisions
                                    (index_code,trade_date,old_value,new_value,old_batch_id,new_batch_id,detected_at)
                                    VALUES(?,?,?,?,?,?,?)""",
                                    (code, day, old[0], value, old[1], batch_id, now))
                        db.executemany("""INSERT INTO industry_total_return_prices VALUES(?,?,?,?,?,?)
                            ON CONFLICT(index_code,trade_date) DO UPDATE SET close_value=excluded.close_value,
                            source=excluded.source,batch_id=excluded.batch_id,updated_at=excluded.updated_at
                            WHERE industry_total_return_prices.close_value<>excluded.close_value""",
                            [(day, code, value, "CSI official HTTP", batch_id, now) for day, value in rows])
                        attempt_id = _attempt(db, code, request_start, end, state, None, started_at,
                                              result, len(rows), added, revised, task_id)
            summary.append({"code": code, "name": name, "state": state,
                            "count": len(rows), "requestStart": request_start,
                            "first": rows[0][0] if rows else None,
                            "last": rows[-1][0] if rows else latest,
                            "added": added, "revised": revised,
                            "rawSha256": result.raw_sha256, "attemptId": attempt_id})
        except Exception as error:
            state, reason = _failure_reason(error)
            attempt_id = None
            if not dry_run:
                with sqlite3.connect(database) as db:
                    attempt_id = _attempt(db, code, request_start, end, state, reason, started_at,
                                          result, len(getattr(result, "rows", []) or []), 0, 0,
                                          task_id)
            summary.append({"code": code, "name": name, "state": state,
                            "reasonCode": reason, "count": 0,
                            "requestStart": request_start, "first": None,
                            "last": max(existing.get(code, {}), default=None),
                            "added": 0, "revised": 0, "attemptId": attempt_id,
                            "rawSha256": (hashlib.sha256(result.raw_bytes).hexdigest()
                                          if isinstance(getattr(result, "raw_bytes", None), bytes)
                                          and result.raw_bytes else None)})
    return summary


def main() -> None:
    from .jobs import claim_job, record_dataset_rows, set_job

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    parser.add_argument("--start", default="20190101")
    parser.add_argument("--end", required=True)
    parser.add_argument("--overlap-days", type=int, default=7,
                        help="calendar days to re-fetch before each series' latest saved date")
    parser.add_argument("--full", action="store_true", help="re-fetch from --start")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps(sync(args.database, start=args.start, end=args.end,
                              overlap_days=args.overlap_days, full=args.full,
                              dry_run=True), ensure_ascii=False, indent=2))
        return
    job, created = claim_job(args.database.parent, "industry_total_return",
                             datetime.strptime(args.end, "%Y%m%d").date().isoformat(),
                             "industry_cli", reuse_success=False)
    if not created:
        raise SystemExit("industry update already active for this window")
    task_id = job["job_id"]
    set_job(args.database.parent, task_id, state="RUNNING", stage="FETCHING")
    try:
        rows = sync(args.database, start=args.start, end=args.end,
                    overlap_days=args.overlap_days, full=args.full, task_id=task_id)
        passed = [row for row in rows if row["state"] in {"SUCCESS", "NO_NEW_DATA"}]
        failed = [row for row in rows if row["state"] not in {"SUCCESS", "NO_NEW_DATA"}]
        state = "PARTIAL" if passed and failed else "FAILED" if failed else "PUBLISHED" if any(
            row["state"] == "SUCCESS" for row in rows) else "NO_NEW_ROWS"
        record_dataset_rows(args.database.parent, task_id, [{
            "dataset_id": "industry_total_return", "label": "行业全收益指数", "state": state,
            "provider": "official_industry_http", "series": rows,
            "records_added": sum(row["added"] for row in passed),
            "records_revised": sum(row["revised"] for row in passed),
            "latest_date": max((row.get("last") for row in passed if row.get("last")), default=None)}])
        set_job(args.database.parent, task_id,
                state="PARTIAL" if state == "PARTIAL" else "FAILED" if state == "FAILED" else "SUCCEEDED",
                stage=state)
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        if failed:
            raise SystemExit(1)
    except Exception as error:
        set_job(args.database.parent, task_id, state="FAILED", stage="INTERRUPTED",
                error=type(error).__name__)
        raise


if __name__ == "__main__":
    main()
