"""Calendar verification and guarded incremental update for Wind All A (881001.WI)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import subprocess
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import DATABASE_PATH
from .import_wind_alla import CODE

SOURCE = "AkShare tool_trade_date_hist_sina (Sina trading calendar)"

AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS wind_index_update_attempts (
 attempt_id TEXT PRIMARY KEY, wind_code TEXT NOT NULL, request_start TEXT,
 request_end TEXT NOT NULL, state TEXT NOT NULL, reason_code TEXT,
 started_at TEXT NOT NULL, completed_at TEXT NOT NULL,
 provider_id TEXT NOT NULL, upstream_id TEXT NOT NULL, provider_symbol TEXT NOT NULL,
 return_type TEXT NOT NULL, parser_version TEXT NOT NULL,
 raw_sha256 TEXT, raw_response BLOB, record_count INTEGER NOT NULL,
 inserted_rows INTEGER NOT NULL, latest_date TEXT
);
CREATE INDEX IF NOT EXISTS ix_wind_attempts_date ON wind_index_update_attempts(wind_code,completed_at);
CREATE TABLE IF NOT EXISTS wind_index_revisions (
 revision_id INTEGER PRIMARY KEY AUTOINCREMENT, wind_code TEXT NOT NULL,
 trade_date TEXT NOT NULL, old_close TEXT NOT NULL, new_close TEXT NOT NULL,
 old_batch_id TEXT, raw_sha256 TEXT NOT NULL, detected_at TEXT NOT NULL,
 UNIQUE(wind_code,trade_date,raw_sha256)
);
"""


class WindHistoricalRevision(ValueError):
    def __init__(self, day: str, old_close: str, new_close: str, old_batch_id: str | None):
        super().__init__(f"Wind historical revision requires review: {day}")
        self.day, self.old_close, self.new_close = day, old_close, new_close
        self.old_batch_id = old_batch_id


def _write_attempt(db: sqlite3.Connection, *, state: str, reason: str | None,
                   started_at: str, through: str, evidence: dict, latest: str | None,
                   inserted: int = 0) -> str:
    raw = evidence.get("raw")
    attempt_id = evidence.setdefault("attempt_id", uuid.uuid4().hex)
    db.execute("""INSERT INTO wind_index_update_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (attempt_id, CODE, evidence.get("begin"), through, state, reason,
                started_at, datetime.now(timezone.utc).isoformat(), "wind_mcp_index_kline", "Wind", CODE,
                "unverified", "wind-kline-v1",
                hashlib.sha256(raw).hexdigest() if raw else None,
                raw if state not in {"SUCCESS", "NO_NEW_DATA"} else None,
                evidence.get("count", 0), inserted, latest))
    return attempt_id


def _failure_state(error: Exception) -> tuple[str, str]:
    if isinstance(error, WindHistoricalRevision):
        return "PENDING_VERIFICATION", "HISTORICAL_REVISION"
    if isinstance(error, TimeoutError):
        return "FAILED", "UPSTREAM_TIMEOUT"
    if isinstance(error, (ConnectionError, OSError)) or "Wind MCP unavailable" in str(error):
        return "FAILED", "SOURCE_UNAVAILABLE"
    if isinstance(error, sqlite3.Error):
        return "FAILED", "DATABASE_ERROR"
    if "Unexpected Wind MCP response tool" in str(error):
        return "PENDING_VERIFICATION", "IDENTITY_MISMATCH"
    if "Missing Wind trading dates" in str(error):
        return "PENDING_VERIFICATION", "TRADING_DATE_MISSING"
    if "trading date" in str(error):
        return "PENDING_VERIFICATION", "CALENDAR_CONFLICT"
    return "PENDING_VERIFICATION", "SCHEMA_OR_VALUE_CONFLICT"


def verify_calendar(db: sqlite3.Connection, calendar_dates: set[str], through: str) -> dict:
    """Mark dates verified only after exact equality with the independent calendar."""
    rows = db.execute(
        "SELECT trade_date FROM wind_index_daily_prices WHERE wind_code=? AND trade_date BETWEEN '2019-01-01' AND ? ORDER BY trade_date",
        (CODE, through),
    ).fetchall()
    actual = [row[0] for row in rows]
    expected = sorted(day for day in calendar_dates if "2019-01-01" <= day <= through)
    if len(actual) != len(set(actual)) or set(actual) != set(expected):
        return {"status": "FAIL", "actual_count": len(actual), "expected_count": len(expected),
                "missing_dates": sorted(set(expected) - set(actual)),
                "nontrading_dates": sorted(set(actual) - set(expected))}
    encoded = json.dumps(expected, separators=(",", ":")).encode()
    digest = hashlib.sha256(encoded).hexdigest()
    checked_at = datetime.now(timezone.utc).isoformat()
    db.execute("""CREATE TABLE IF NOT EXISTS wind_index_calendar_checks (
        check_id TEXT PRIMARY KEY, wind_code TEXT NOT NULL, calendar_source TEXT NOT NULL,
        calendar_sha256 TEXT NOT NULL, calendar_dates_json TEXT NOT NULL,
        start_date TEXT NOT NULL, end_date TEXT NOT NULL, expected_count INTEGER NOT NULL,
        actual_count INTEGER NOT NULL, checked_at TEXT NOT NULL, status TEXT NOT NULL)""")
    columns = {row[1] for row in db.execute("PRAGMA table_info(wind_index_daily_prices)")}
    if "verification_status" not in columns:
        db.execute("ALTER TABLE wind_index_daily_prices ADD COLUMN verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED'")
    if "calendar_check_id" not in columns:
        db.execute("ALTER TABLE wind_index_daily_prices ADD COLUMN calendar_check_id TEXT")
    db.execute(
        "INSERT OR IGNORE INTO wind_index_calendar_checks VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (digest, CODE, SOURCE, digest, encoded.decode(), "2019-01-01", through,
         len(expected), len(actual), checked_at, "PASS"),
    )
    db.execute(
        "UPDATE wind_index_daily_prices SET verification_status='PASS',calendar_check_id=? "
        "WHERE wind_code=? AND trade_date BETWEEN '2019-01-01' AND ? "
        "AND (verification_status!='PASS' OR calendar_check_id!=?)",
        (digest, CODE, through, digest),
    )
    return {"status": "PASS", "actual_count": len(actual), "expected_count": len(expected),
            "calendar_sha256": digest, "check_id": digest}


def _calendar_dates() -> set[str]:
    import akshare as ak

    dates = ak.tool_trade_date_hist_sina()["trade_date"]
    return {str(value)[:10] for value in dates}


def _fetch_wind(begin: str, end: str, skill_dir: Path) -> bytes:
    request = {"windcode": CODE, "begin_date": begin, "end_date": end, "period": "1d"}
    request_name = f"request-881001-{uuid.uuid4().hex}.json"
    request_path = skill_dir / "scripts" / request_name
    try:
        request_path.write_text(json.dumps(request), encoding="utf-8")
        result = subprocess.run(
            ["node", "scripts/cli.mjs", "call", "index_data", "get_index_kline", f"@scripts/{request_name}"],
            cwd=skill_dir, capture_output=True, check=True,
        )
        return result.stdout
    finally:
        request_path.unlink(missing_ok=True)


def incremental_update(db_path: Path, calendar_dates: set[str], through: str,
                       raw_response: bytes | None = None, skill_dir: Path | None = None,
                       task_id: str | None = None) -> dict:
    """Run the existing guarded update, then preserve failures outside its rollback."""
    started_at = datetime.now(timezone.utc).isoformat()
    evidence = {"raw": raw_response,
                "attempt_id": f"{task_id}:{uuid.uuid4().hex}" if task_id else uuid.uuid4().hex}
    with sqlite3.connect(db_path) as db:
        db.executescript(AUDIT_SCHEMA)
    try:
        return _incremental_update(db_path, calendar_dates, through, raw_response, skill_dir,
                                   started_at, evidence)
    except Exception as error:
        state, reason = _failure_state(error)
        with sqlite3.connect(db_path) as db:
            _write_attempt(db, state=state, reason=reason, started_at=started_at,
                           through=through, evidence=evidence, latest=evidence.get("latest"))
            if isinstance(error, WindHistoricalRevision) and evidence.get("raw"):
                db.execute("""INSERT OR IGNORE INTO wind_index_revisions
                    (wind_code,trade_date,old_close,new_close,old_batch_id,raw_sha256,detected_at)
                    VALUES (?,?,?,?,?,?,?)""",
                    (CODE, error.day, error.old_close, error.new_close, error.old_batch_id,
                     hashlib.sha256(evidence["raw"]).hexdigest(),
                     datetime.now(timezone.utc).isoformat()))
        error.audit_attempt_id = evidence["attempt_id"]
        raise


def _incremental_update(db_path: Path, calendar_dates: set[str], through: str,
                        raw_response: bytes | None, skill_dir: Path | None,
                        started_at: str, evidence: dict) -> dict:
    with sqlite3.connect(db_path) as db:
        row = db.execute("SELECT MAX(trade_date) FROM wind_index_daily_prices WHERE wind_code=?", (CODE,)).fetchone()
        if not row or not row[0]:
            raise ValueError("Initial Wind All A history must be imported first")
        latest = row[0]
        evidence["latest"] = latest
        if through <= latest:
            _write_attempt(db, state="NO_NEW_DATA", reason=None, started_at=started_at,
                           through=through, evidence=evidence, latest=latest)
            return {"status": "UNCHANGED", "latest_date": latest, "inserted_rows": 0,
                    "attempt_id": evidence["attempt_id"]}
        needed = sorted(day for day in calendar_dates if latest < day <= through)
        if not needed:
            _write_attempt(db, state="NO_NEW_DATA", reason=None, started_at=started_at,
                           through=through, evidence=evidence, latest=latest)
            return {"status": "UNCHANGED", "latest_date": latest, "inserted_rows": 0,
                    "attempt_id": evidence["attempt_id"]}
        begin = (date.fromisoformat(latest) - timedelta(days=14)).isoformat()
        evidence["begin"] = begin
        if raw_response is None:
            if skill_dir is None:
                raise ValueError("Wind CLI skill directory required for live update")
            raw_response = _fetch_wind(begin, through, skill_dir)
        evidence["raw"] = raw_response
        envelope = json.loads(raw_response.decode("utf-8-sig"))
        if envelope.get("isError") or envelope.get("ok") is False:
            raise ValueError(f"Wind MCP unavailable: {envelope.get('code', 'unknown')}")
        meta = envelope.get("cli_meta", {})
        if meta.get("server_type") != "index_data" or meta.get("tool_name") != "get_index_kline":
            raise ValueError("Unexpected Wind MCP response tool")
        payload = json.loads(envelope["content"][0]["text"])
        if payload.get("error"):
            raise ValueError(f"Wind MCP error: {payload['error']}")
        table = payload["data"]
        evidence["count"] = len(table.get("rows", []))
        names = [column["name"] for column in table["columns"]]
        fields = ("TIME", "OPEN", "MATCH", "HIGH", "LOW", "TURNOVER", "VOLUME")
        if any(name not in names for name in fields):
            raise ValueError("Wind response missing required daily K-line fields")
        observations = {}
        for values in table["rows"]:
            item = dict(zip(names, values))
            day = item["TIME"][:10]
            if day < begin or day > through or day not in calendar_dates or day in observations:
                raise ValueError(f"Invalid or duplicate Wind trading date: {day}")
            if any(Decimal(item[field]) <= 0 for field in ("OPEN", "MATCH", "HIGH", "LOW")):
                raise ValueError(f"Invalid Wind price: {day}")
            observations[day] = item
        missing = set(needed) - observations.keys()
        if missing:
            raise ValueError(f"Missing Wind trading dates: {sorted(missing)}")
        for day, item in observations.items():
            existing = db.execute(
                "SELECT open_value,close_value,high_value,low_value,turnover,volume,batch_id FROM wind_index_daily_prices "
                "WHERE wind_code=? AND trade_date=?", (CODE, day),
            ).fetchone()
            values = tuple(item[field] for field in fields[1:])
            if existing is not None and existing[:6] != values:
                raise WindHistoricalRevision(day, existing[1], item["MATCH"], existing[6])
        sha = hashlib.sha256(raw_response).hexdigest()
        request = json.dumps({"windcode": CODE, "begin_date": begin, "end_date": through, "period": "1d"}, sort_keys=True)
        now = datetime.now(timezone.utc).isoformat()
        db.execute("PRAGMA foreign_keys=ON")
        db.execute(
            "INSERT OR IGNORE INTO wind_index_kline_batches VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (sha, CODE, "Wind MCP", "index_data.get_index_kline", request, now,
             sha, raw_response, min(observations), max(observations), len(observations)),
        )
        for day in needed:
            item = observations[day]
            db.execute(
                "INSERT INTO wind_index_daily_prices(wind_code,trade_date,open_value,close_value,high_value,low_value,turnover,volume,source_timestamp,batch_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (CODE, day, *(item[field] for field in fields[1:]), item["TIME"], sha),
            )
        result = verify_calendar(db, calendar_dates, through)
        if result["status"] != "PASS":
            raise ValueError(f"Calendar verification failed: {result}")
        _write_attempt(db, state="SUCCESS", reason=None, started_at=started_at,
                       through=through, evidence=evidence, latest=through, inserted=len(needed))
        return {"status": "PASS", "inserted_rows": len(needed), "latest_date": through,
                "calendar_sha256": result["calendar_sha256"],
                "attempt_id": evidence["attempt_id"]}


def main() -> None:
    from .jobs import claim_job, record_dataset_result, set_job

    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("verify", "incremental"))
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    local_now = datetime.now(ZoneInfo("Asia/Shanghai"))
    completed_day = local_now.date() if local_now.hour >= 16 else local_now.date() - timedelta(days=1)
    parser.add_argument("--through", default=completed_day.isoformat())
    parser.add_argument("--wind-cli-dir", type=Path, default=Path.home() / ".agents/skills/wind-mcp-skill")
    args = parser.parse_args()
    if args.mode == "verify":
        calendar = _calendar_dates()
        if not any(day >= args.through for day in calendar):
            raise SystemExit("Trading calendar does not cover the requested through date")
        with sqlite3.connect(args.database) as db:
            result = verify_calendar(db, calendar, args.through)
    else:
        job, created = claim_job(args.database.parent, "wind_all_a", args.through,
                                 "wind_cli", reuse_success=False)
        if not created:
            raise SystemExit("Wind update already active for this window")
        task_id = job["job_id"]
        set_job(args.database.parent, task_id, state="RUNNING", stage="FETCHING")
        try:
            calendar = _calendar_dates()
            if not any(day >= args.through for day in calendar):
                raise ValueError("Trading calendar does not cover the requested through date")
            result = incremental_update(args.database, calendar, args.through,
                                        skill_dir=args.wind_cli_dir, task_id=task_id)
            state = "PUBLISHED" if result["status"] == "PASS" else "NO_NEW_ROWS" if result[
                "status"] == "UNCHANGED" else "FAILED"
            record_dataset_result(args.database.parent, task_id, "wind_all_a", "万得全A", state,
                                  "wind_mcp_index_kline", records_added=result.get("inserted_rows"),
                                  latest_date=result.get("latest_date"),
                                  fetch_status="SUCCESS" if state != "FAILED" else "FAILED",
                                  verification_status="PASS" if state != "FAILED" else "FAILED",
                                  publication_status="PUBLISHED" if state == "PUBLISHED" else
                                                     "UNCHANGED" if state == "NO_NEW_ROWS" else "WITHHELD")
            set_job(args.database.parent, task_id, state="SUCCEEDED" if state != "FAILED" else "FAILED",
                    stage=state)
        except Exception as error:
            set_job(args.database.parent, task_id, state="FAILED", stage="INTERRUPTED",
                    error=type(error).__name__)
            raise
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
