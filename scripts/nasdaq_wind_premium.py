"""Collect Wind MCP Nasdaq-100 ETF premium candidates without publishing them.

The natural-language MCP result does not identify the NAV/IOPV denominator.
Every value therefore remains PENDING_BASIS, even if the request succeeds.
"""
from __future__ import annotations

import argparse
import base64
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import subprocess
import time
import uuid

from .config import DATABASE_PATH

SKILL_DIR = Path.home() / ".agents" / "skills" / "wind-mcp-skill"
UNIVERSE = (
    ("513100.SH", "国泰纳斯达克100ETF", "2013-05-15"),
    ("159941.SZ", "广发纳斯达克100ETF", "2015-07-13"),
    ("513300.SH", "华夏纳斯达克100ETF", "2020-11-05"),
    ("159632.SZ", "华安纳斯达克100ETF", "2022-08-03"),
    ("513110.SH", "华泰柏瑞纳斯达克100ETF", "2023-03-20"),
    ("159660.SZ", "汇添富纳斯达克100ETF", "2023-04-17"),
    ("159659.SZ", "招商纳斯达克100ETF", "2023-04-25"),
    ("513390.SH", "博时纳斯达克100ETF", "2023-05-08"),
    ("159501.SZ", "嘉实纳斯达克100ETF", "2023-06-14"),
    ("159513.SZ", "大成纳斯达克100ETF", "2023-07-28"),
    ("159696.SZ", "易方达纳斯达克100ETF", "2023-08-25"),
    ("513870.SH", "富国纳斯达克100ETF", "2023-11-02"),
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS nasdaq_wind_premium_universe (
 fund_code TEXT PRIMARY KEY, fund_name TEXT NOT NULL, listed_date TEXT NOT NULL,
 benchmark_code TEXT NOT NULL, provider_id TEXT NOT NULL, checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS nasdaq_wind_premium_fetches (
 request_id TEXT PRIMARY KEY, fund_code TEXT NOT NULL, start_date TEXT NOT NULL,
 end_date TEXT NOT NULL, fetched_at TEXT NOT NULL, raw_path TEXT NOT NULL,
 raw_sha256 TEXT NOT NULL, returned_count INTEGER NOT NULL, status TEXT NOT NULL,
 error_code TEXT, parser_version TEXT NOT NULL, raw_field_label TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ix_nasdaq_wind_premium_window
 ON nasdaq_wind_premium_fetches(fund_code,start_date,end_date,status)
 WHERE status='FETCHED_UNVERIFIED';
CREATE TABLE IF NOT EXISTS nasdaq_wind_premium_candidates (
 request_id TEXT NOT NULL, fund_code TEXT NOT NULL, trade_date TEXT NOT NULL,
 premium_pct REAL NOT NULL, premium_basis TEXT NOT NULL CHECK(premium_basis='UNKNOWN'),
 quality_status TEXT NOT NULL CHECK(quality_status='PENDING_BASIS'),
 source_provider TEXT NOT NULL, raw_sha256 TEXT NOT NULL, fetched_at TEXT NOT NULL,
 PRIMARY KEY(request_id,fund_code,trade_date)
);
CREATE INDEX IF NOT EXISTS ix_nasdaq_wind_premium_code_date
 ON nasdaq_wind_premium_candidates(fund_code,trade_date);
"""


def windows(start: date, end: date):
    year, month = start.year, ((start.month - 1) // 3) * 3 + 1
    while (year, month) <= (end.year, end.month):
        next_year, next_month = (year + 1, 1) if month == 10 else (year, month + 3)
        first = max(start, date(year, month, 1))
        last = min(end, date.fromordinal(date(next_year, next_month, 1).toordinal() - 1))
        if first <= last:
            yield first, last
        year, month = next_year, next_month


def fetch(code: str, name: str, start: date, end: date, skill_dir: Path) -> bytes:
    request = {"question": f"{code} {name}：返回{start.isoformat()}至{end.isoformat()}每个交易日直接披露的折溢价率历史值，日期和百分数单位；不要用价格或净值重新计算，不要使用复权净值。若无原生字段，请返回无数据。"}
    relative = f"scripts/request-nasdaq-premium-{uuid.uuid4().hex}.json"
    path = skill_dir / relative
    path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    try:
        result = subprocess.run(["node", "scripts/cli.mjs", "call", "fund_data",
                                 "get_fund_performance", "@" + relative], cwd=skill_dir,
                                capture_output=True, timeout=90, check=False)
        if result.returncode and not result.stdout:
            raise RuntimeError(f"Wind CLI exited {result.returncode}")
        return result.stdout
    finally:
        path.unlink(missing_ok=True)


def parse(raw: bytes, code: str, start: date, end: date) -> tuple[str, list[tuple], str | None]:
    if not raw:
        return "FAILED", [], "EMPTY_RESPONSE"
    envelope = json.loads(raw)
    if envelope.get("ok") is False:
        return "FAILED", [], str(envelope.get("code") or "WIND_ERROR")
    if envelope.get("isError"):
        return "FAILED", [], "WIND_TOOL_ERROR"
    inner = json.loads(envelope["content"][0]["text"])
    if inner.get("error"):
        return "FAILED", [], "WIND_BACKEND_ERROR"
    tables = inner.get("data", {}).get("data", [])
    if len(tables) != 1:
        return "FAILED", [], "STRUCTURE_CHANGED"
    table = tables[0]
    columns = table.get("columns", [])
    premium = [i for i, col in enumerate(columns)
               if (("溢" in col.get("name", "") and "率" in col.get("name", ""))
                   or "贴水率" in col.get("name", ""))
               and "复权" not in col.get("name", "") and col.get("unit") == "%"]
    dates = [i for i, col in enumerate(columns) if col.get("type") == "date"]
    if len(premium) == 2:
        plain = [i for i in premium if "百分数" not in columns[i]["name"]]
        scaled = [i for i in premium if "百分数" in columns[i]["name"]]
        if len(plain) == len(scaled) == 1 and all(
            len(row) == len(columns)
            and isinstance(row[plain[0]], (int, float))
            and isinstance(row[scaled[0]], (int, float))
            and math.isclose(row[scaled[0]], row[plain[0]] * 100, abs_tol=1e-6)
            for row in table.get("rows", [])
        ):
            premium = plain
    if len(premium) != 1 or len(dates) != 1:
        return "FAILED", [], "BASIS_OR_UNIT_UNKNOWN"
    records = []
    seen = set()
    raw_rows = table.get("rows", [])
    if len(raw_rows) >= 100:
        return "FAILED", [], "POSSIBLE_100_ROW_TRUNCATION"
    for row in raw_rows:
        if len(row) != len(columns):
            return "FAILED", [], "IDENTITY_MISMATCH"
        if row[0] == code.split(".")[0] + ".OF":
            continue  # Wind may append the same fund's off-exchange alias.
        if row[0] != code:
            return "FAILED", [], "IDENTITY_MISMATCH"
        day = date.fromisoformat(str(row[dates[0]])[:10])
        value = row[premium[0]]
        if not start <= day <= end or day.isoformat() in seen or not isinstance(value, (int, float)) or not math.isfinite(value):
            return "FAILED", [], "INVALID_RECORD"
        seen.add(day.isoformat())
        records.append((day.isoformat(), float(value)))
    return ("FETCHED_UNVERIFIED" if records else "EMPTY"), records, None


def ingest_direct(database: Path, data_root: Path, code: str, begin: date,
                  finish: date, raw: bytes) -> dict:
    """Persist a direct MCP response for one bounded window, without publishing it."""
    if code not in {item[0] for item in UNIVERSE}:
        raise ValueError("fund is not in the confirmed Nasdaq ETF universe")
    with sqlite3.connect(database, timeout=30) as db:
        db.executescript(SCHEMA)
        prior = db.execute("SELECT 1 FROM nasdaq_wind_premium_fetches WHERE fund_code=? AND start_date=? AND end_date=? AND status='FETCHED_UNVERIFIED'",
                           (code, begin.isoformat(), finish.isoformat())).fetchone()
        if prior:
            return {"status": "SKIPPED", "count": 0}
    state, records, error = parse(raw, code, begin, finish)
    digest = hashlib.sha256(raw).hexdigest()
    try:
        fields = json.loads(json.loads(raw)["content"][0]["text"])["data"]["data"][0]["columns"]
        field_label = next((col["name"] for col in fields
                            if ("溢" in col.get("name", "") and "率" in col.get("name", ""))
                            or "贴水率" in col.get("name", "")), None)
    except (ValueError, KeyError, IndexError, TypeError):
        field_label = None
    raw_dir = data_root / "raw" / "market" / "nasdaq_wind_premium"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / (uuid.uuid4().hex + ".json")
    raw_path.write_bytes(raw)
    request_id = uuid.uuid4().hex
    fetched_at = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(database, timeout=30) as db:
        db.execute("INSERT INTO nasdaq_wind_premium_fetches VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (request_id, code, begin.isoformat(), finish.isoformat(), fetched_at,
                    str(raw_path), digest, len(records), state, error, "wind-premium-v1", field_label))
        db.executemany("INSERT INTO nasdaq_wind_premium_candidates VALUES (?,?,?,?,?,?,?,?,?)",
                       [(request_id, code, day, value, "UNKNOWN", "PENDING_BASIS", "Wind MCP",
                         digest, fetched_at) for day, value in records])
    return {"status": state, "count": len(records), "error": error}


def collect(database: Path, data_root: Path, *, start: date, end: date,
            skill_dir: Path = SKILL_DIR, max_calls: int | None = None, pause: float = 0.5,
            codes: tuple[str, ...] | None = None) -> dict:
    unknown = set(codes or ()) - {item[0] for item in UNIVERSE}
    if unknown:
        raise ValueError(f"unknown Nasdaq ETF codes: {', '.join(sorted(unknown))}")
    database = database.resolve()
    data_root = data_root.resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    checked_at = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(database, timeout=30) as db:
        db.executescript(SCHEMA)
        columns = {row[1] for row in db.execute("PRAGMA table_info(nasdaq_wind_premium_fetches)")}
        if "raw_field_label" not in columns:
            db.execute("ALTER TABLE nasdaq_wind_premium_fetches ADD COLUMN raw_field_label TEXT")
        db.executemany("INSERT OR REPLACE INTO nasdaq_wind_premium_universe VALUES (?,?,?,?,?,?)",
                       [(code, name, listed, "NDX.GI", "wind_mcp_search_funds", checked_at)
                        for code, name, listed in UNIVERSE])
    calls = inserted = skipped = failed = 0
    # Refresh every fund's newest quarter before retrying older gaps. A quota
    # failure in one early window must not starve other funds' current data.
    tasks = sorted(
        ((begin, finish, code, name)
         for code, name, listed in UNIVERSE if codes is None or code in codes
         for begin, finish in windows(max(start, date.fromisoformat(listed)), end)),
        key=lambda task: task[1], reverse=True)
    for begin, finish, code, name in tasks:
        with sqlite3.connect(database) as db:
            covered = db.execute(
                "SELECT start_date,end_date FROM nasdaq_wind_premium_fetches "
                "WHERE fund_code=? AND start_date<=? AND end_date>=? "
                "AND status='FETCHED_UNVERIFIED' ORDER BY start_date,end_date",
                (code, finish.isoformat(), begin.isoformat()),
            ).fetchall()
        # Successful smaller requests can cover a quarter whose full-window
        # response failed. Request only the first genuinely uncovered span.
        cursor, gap_end = begin, finish
        for first, last in covered:
            first_day, last_day = date.fromisoformat(first), date.fromisoformat(last)
            if first_day > cursor:
                gap_end = min(finish, first_day - timedelta(days=1))
                break
            cursor = max(cursor, last_day + timedelta(days=1))
            if cursor > finish:
                break
        if cursor > finish:
            skipped += 1
            continue
        begin, finish = cursor, gap_end
        if max_calls is not None and calls >= max_calls:
            return {"calls": calls, "inserted": inserted, "skipped": skipped, "failed": failed, "stopped": "MAX_CALLS"}
        try:
            raw = fetch(code, name, begin, finish, skill_dir)
            state, records, error = parse(raw, code, begin, finish)
        except (OSError, ValueError, KeyError, IndexError, TypeError, RuntimeError, subprocess.TimeoutExpired) as exc:
            raw, state, records, error = b"", "FAILED", [], type(exc).__name__.upper()
        digest = hashlib.sha256(raw).hexdigest()
        try:
            fields = json.loads(json.loads(raw)["content"][0]["text"])["data"]["data"][0]["columns"]
            field_label = next((col["name"] for col in fields
                                if ("溢" in col.get("name", "") and "率" in col.get("name", ""))
                                or "贴水率" in col.get("name", "")), None)
        except (ValueError, KeyError, IndexError, TypeError):
            field_label = None
        raw_dir = data_root / "raw" / "market" / "nasdaq_wind_premium"
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path = raw_dir / (uuid.uuid4().hex + ".json")
        raw_path.write_bytes(raw)
        request_id = uuid.uuid4().hex
        fetched_at = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(database, timeout=30) as db:
            db.execute("INSERT INTO nasdaq_wind_premium_fetches VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (request_id, code, begin.isoformat(), finish.isoformat(), fetched_at,
                        str(raw_path), digest, len(records), state, error, "wind-premium-v1", field_label))
            db.executemany("INSERT INTO nasdaq_wind_premium_candidates VALUES (?,?,?,?,?,?,?,?,?)",
                           [(request_id, code, day, value, "UNKNOWN", "PENDING_BASIS", "Wind MCP",
                             digest, fetched_at) for day, value in records])
        calls += 1
        inserted += len(records)
        failed += state == "FAILED"
        print(f"{code} {begin}..{finish} {state} {len(records)}", flush=True)
        if error in {"AUTH_ERROR", "RATE_LIMIT_ERROR", "NETWORK_ERROR", "backend_error"}:
            return {"calls": calls, "inserted": inserted, "skipped": skipped, "failed": failed, "stopped": error}
        if pause:
            time.sleep(pause)
    return {"calls": calls, "inserted": inserted, "skipped": skipped, "failed": failed, "stopped": None}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2013, 5, 15))
    parser.add_argument("--end", type=date.fromisoformat, default=date.today())
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--ingest-b64")
    parser.add_argument("--code")
    parser.add_argument("--codes", nargs="+", help="Only collect these ETF codes")
    args = parser.parse_args()
    if args.ingest_b64:
        if not args.code:
            parser.error("--code is required with --ingest-b64")
        raw = base64.b64decode(args.ingest_b64, validate=True)
        result = ingest_direct(args.database, args.database.parent, args.code,
                               args.start, args.end, raw)
        print(json.dumps(result, ensure_ascii=False))
        return
    result = collect(args.database, args.database.parent, start=args.start, end=args.end,
                     max_calls=args.max_calls, codes=tuple(args.codes) if args.codes else None)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
