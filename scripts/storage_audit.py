"""Read-only inventory and cleanup preview; never deletes market evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from collections import defaultdict
from pathlib import Path
import sqlite3

from .config import DATA_PATH, DATABASE_PATH
from .snapshot import read_manifest


def inventory(data_root: Path) -> dict:
    root = data_root.resolve()
    try:
        current = read_manifest(root)["snapshot_id"]
    except (OSError, ValueError, KeyError, TypeError):
        current = None
    categories = defaultdict(lambda: {"files": 0, "bytes": 0})
    preview = []
    for directory, folders, files in os.walk(root, followlinks=False):
        folders[:] = [name for name in folders if not (Path(directory) / name).is_symlink()]
        for name in files:
            path = Path(directory) / name
            if path.is_symlink():
                continue
            relative = path.relative_to(root)
            parts = relative.parts
            if parts[0] == "raw":
                category = "raw_evidence"
            elif parts[0] == "backups" or name.endswith(".bak"):
                category = "backups"
            elif parts[0] == "releases":
                category = "current_release" if len(parts) > 1 and parts[1] == current else "rollback_releases"
            elif name in ("current_manifest.json", "etf_market.db", "etf_prices.json", "index_prices.json"):
                category = "runtime"
            elif name.endswith(".tmp") or parts[0] in ("cache", "tmp"):
                category = "temporary_preview"
            else:
                category = "other_preserved"
            size = path.stat().st_size
            categories[category]["files"] += 1
            categories[category]["bytes"] += size
            if category == "temporary_preview":
                preview.append({"path": relative.as_posix(), "bytes": size})
    return {"current_snapshot_id": current, "categories": dict(sorted(categories.items())),
            "cleanup_preview_only": sorted(preview, key=lambda row: row["path"]),
            "removed_files": 0}


def dataset_health(database: Path, data_root: Path) -> dict:
    """Read existing quality evidence without inferring staleness from calendar days."""
    from .fund_flow.config import ETF_UNIVERSE
    from .industry_total_return_sync import INDICES
    from .storage import inspect_release

    database, data_root = Path(database).resolve(), Path(data_root).resolve()
    report = {"database": str(database), "market_release": inspect_release(data_root, database),
              "industry_total_return": [], "wind_all_a": {}, "etf_shares": []}
    if not database.is_file():
        return report
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

        def observed_values(table: str, code_column: str, code: str) -> tuple[float | None, int]:
            values = []
            invalid = 0
            for (raw,) in db.execute(
                f"SELECT close_value FROM {table} WHERE {code_column}=? ORDER BY trade_date", (code,)):
                try:
                    value = float(raw)
                    if not math.isfinite(value) or value <= 0:
                        raise ValueError("nonpositive or nonfinite")
                except (TypeError, ValueError):
                    value = None
                    invalid += 1
                values.append(value)
            moves = [abs(current / previous - 1) * 100 for previous, current in zip(values, values[1:])
                     if previous is not None and current is not None]
            return max(moves, default=None), invalid

        for code, name, _ in INDICES:
            latest = (db.execute("""SELECT p.trade_date,p.close_value,p.batch_id,b.raw_sha256,b.raw_payload,p.updated_at
                FROM industry_total_return_prices p LEFT JOIN industry_total_return_batches b
                ON b.batch_id=p.batch_id WHERE p.index_code=? ORDER BY p.trade_date DESC LIMIT 1""",
                (code,)).fetchone() if {"industry_total_return_prices", "industry_total_return_batches"} <= tables else None)
            attempt = (db.execute("""SELECT state,reason_code,completed_at,raw_sha256,raw_payload
                FROM industry_total_return_attempts WHERE index_code=? ORDER BY completed_at DESC,rowid DESC LIMIT 1""",
                (code,)).fetchone() if "industry_total_return_attempts" in tables else None)
            revisions = (db.execute("SELECT COUNT(*) FROM industry_total_return_revisions WHERE index_code=?",
                                    (code,)).fetchone()[0] if "industry_total_return_revisions" in tables else 0)
            last_failure = (db.execute("""SELECT reason_code,completed_at FROM industry_total_return_attempts
                WHERE index_code=? AND state IN ('FAILED','PENDING_VERIFICATION')
                ORDER BY completed_at DESC,rowid DESC LIMIT 1""", (code,)).fetchone()
                if "industry_total_return_attempts" in tables else None)
            last_verified = (db.execute("""SELECT MAX(completed_at) FROM industry_total_return_attempts
                WHERE index_code=? AND state IN ('SUCCESS','NO_NEW_DATA')""", (code,)).fetchone()[0]
                if "industry_total_return_attempts" in tables else None)
            evidence = ("HASH_VERIFIED" if latest and latest[3] and latest[4]
                        and hashlib.sha256(latest[4]).hexdigest() == latest[3] else "INCOMPLETE")
            max_daily_move, invalid_values = (observed_values("industry_total_return_prices", "index_code", code)
                if "industry_total_return_prices" in tables else (None, 0))
            report["industry_total_return"].append({
                "dataset_id": "industry_total_return", "instrument_id": f"INDEX:CSI:{code}",
                "name": name, "provider_id": "official_industry_http", "upstream_id": "CSI",
                "provider_symbol": f"{code}.CSI", "return_type": "total_return",
                "latest_date": latest[0] if latest else None,
                "latest_value": latest[1] if latest else None,
                "latest_batch_id": latest[2] if latest else None,
                "raw_evidence": evidence, "latest_attempt": attempt[0] if attempt else "NOT_RECORDED",
                "latest_reason": attempt[1] if attempt else None,
                "last_fetched_at": attempt[2] if attempt else None,
                "last_verified_at": last_verified,
                "last_effective_change_at": latest[5] if latest else None,
                "last_attempt_raw_evidence": ("HASH_VERIFIED" if attempt and attempt[3] and attempt[4]
                    and hashlib.sha256(attempt[4]).hexdigest() == attempt[3] else "NOT_STORED"),
                "revision_count": revisions, "freshness": "NOT_ASSESSED",
                "max_observed_daily_move_pct": max_daily_move,
                "invalid_value_count": invalid_values,
                "last_failure_reason": last_failure[0] if last_failure else None,
                "last_failure_at": last_failure[1] if last_failure else None,
                "current_validity": ("VALID" if latest and not invalid_values and evidence == "HASH_VERIFIED" and attempt
                                     and attempt[0] in {"SUCCESS", "NO_NEW_DATA"} else
                                     "PREVIOUS_VALID_WITH_FAILED_UPDATE" if latest and attempt
                                     and attempt[0] in {"FAILED", "PENDING_VERIFICATION"}
                                     and not invalid_values and evidence == "HASH_VERIFIED" else
                                     "EXISTING_PUBLISHED_UNAUDITED" if latest and not invalid_values
                                     and evidence == "HASH_VERIFIED" else
                                     "EVIDENCE_INCOMPLETE" if latest else "NO_DATA"),
            })

        wind_has_status = ("wind_index_daily_prices" in tables and "verification_status" in
                           {row[1] for row in db.execute("PRAGMA table_info(wind_index_daily_prices)")})
        wind_status_sql = "p.verification_status" if wind_has_status else "'UNVERIFIED'"
        wind = (db.execute(f"""SELECT p.trade_date,p.close_value,{wind_status_sql},p.batch_id,
            b.raw_sha256,b.raw_response,b.fetched_at FROM wind_index_daily_prices p
            LEFT JOIN wind_index_kline_batches b ON b.batch_id=p.batch_id
            WHERE p.wind_code='881001.WI' ORDER BY p.trade_date DESC LIMIT 1""").fetchone()
            if {"wind_index_daily_prices", "wind_index_kline_batches"} <= tables else None)
        wind_attempt = (db.execute("""SELECT state,reason_code,completed_at FROM wind_index_update_attempts
            WHERE wind_code='881001.WI' ORDER BY completed_at DESC,rowid DESC LIMIT 1""").fetchone()
            if "wind_index_update_attempts" in tables else None)
        wind_revisions = (db.execute("SELECT COUNT(*) FROM wind_index_revisions WHERE wind_code='881001.WI'").fetchone()[0]
                          if "wind_index_revisions" in tables else 0)
        wind_failure = (db.execute("""SELECT reason_code,completed_at FROM wind_index_update_attempts
            WHERE wind_code='881001.WI' AND state IN ('FAILED','PENDING_VERIFICATION')
            ORDER BY completed_at DESC,rowid DESC LIMIT 1""").fetchone()
            if "wind_index_update_attempts" in tables else None)
        wind_last_verified = (db.execute("""SELECT MAX(completed_at) FROM wind_index_update_attempts
            WHERE wind_code='881001.WI' AND state IN ('SUCCESS','PARTIAL_SUCCESS','NO_NEW_DATA')""").fetchone()[0]
            if "wind_index_update_attempts" in tables else None)
        wind_evidence = ("HASH_VERIFIED" if wind and wind[4] and wind[5]
                         and hashlib.sha256(wind[5]).hexdigest() == wind[4] else "INCOMPLETE")
        wind_max_move, wind_invalid = (observed_values("wind_index_daily_prices", "wind_code", "881001.WI")
                                       if "wind_index_daily_prices" in tables else (None, 0))
        report["wind_all_a"] = {"dataset_id": "wind_alla_daily_close", "job_dataset_id": "wind_all_a",
            "instrument_id": "INDEX:WIND:881001.WI",
            "provider_id": "wind_mcp_index_kline", "upstream_id": "Wind", "provider_symbol": "881001.WI",
            "return_basis_evidence": "UNCONFIRMED_IN_RESPONSE", "latest_date": wind[0] if wind else None,
            "latest_value": wind[1] if wind else None, "calendar_verification": wind[2] if wind else "NOT_RECORDED",
            "latest_batch_id": wind[3] if wind else None, "raw_evidence": wind_evidence,
            "latest_attempt": wind_attempt[0] if wind_attempt else "NOT_RECORDED",
            "latest_reason": wind_attempt[1] if wind_attempt else None,
            "last_fetched_at": wind_attempt[2] if wind_attempt else None,
            "last_verified_at": wind_last_verified,
            "last_effective_change_at": wind[6] if wind else None,
            "revision_count": wind_revisions, "freshness": "NOT_ASSESSED",
            "max_observed_daily_move_pct": wind_max_move,
            "invalid_value_count": wind_invalid,
            "last_failure_reason": wind_failure[0] if wind_failure else None,
            "last_failure_at": wind_failure[1] if wind_failure else None,
            "current_validity": ("PASS_WITH_BASIS_UNCONFIRMED" if wind and not wind_invalid and wind[2] == "PASS"
                                 and wind_evidence == "HASH_VERIFIED"
                                 else "PENDING_VERIFICATION" if wind else "NO_DATA")}

        for code, fund in ETF_UNIVERSE.items():
            clean = (db.execute("""SELECT trade_date,validation_status,source_id
                FROM fund_flow_etf_daily_clean WHERE etf_code=? ORDER BY trade_date DESC LIMIT 1""",
                (code,)).fetchone() if "fund_flow_etf_daily_clean" in tables else None)
            source = (db.execute("SELECT retrieved_at,error_message,checksum FROM fund_flow_data_sources WHERE source_id=?",
                                 (clean[2],)).fetchone() if clean and "fund_flow_data_sources" in tables else None)
            market_code, exchange = code.split(".")
            report["etf_shares"].append({"dataset_id": "etf_shares",
                "instrument_id": f"ETF:{exchange}:{market_code}",
                "provider_id": "akshare_szse_shares" if exchange == "SZ" else "akshare_sse_shares",
                "upstream_id": "SZSE" if exchange == "SZ" else "SSE",
                "provider_symbol": market_code,
                "name": fund["name"], "latest_date": clean[0] if clean else None,
                "latest_verification": clean[1] if clean else "NOT_RECORDED",
                "source_id": clean[2] if clean else None,
                "last_fetched_at": source[0] if source else None,
                "last_source_error": source[1] if source else None,
                "raw_evidence": "CHECKSUM_RECORDED_UNVERIFIED" if source and source[2] else "INCOMPLETE",
                "historical_revision_evidence": "NOT_TRACKED", "freshness": "NOT_ASSESSED",
                "current_validity": ("PASS_WITH_INCOMPLETE_EVIDENCE" if clean and clean[1] == "PASS" else
                                     "PENDING_VERIFICATION" if clean else "NO_DATA")})
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Preview disk use without deleting files")
    parser.add_argument("--root", type=Path, default=DATA_PATH.parent)
    parser.add_argument("--database", type=Path, default=DATABASE_PATH)
    parser.add_argument("--dataset-health", action="store_true", help="Read-only per-dataset evidence and state")
    parser.add_argument("--task-id", help="Include read-only task-to-effective-data reconciliation")
    args = parser.parse_args(argv)
    result = dataset_health(args.database, args.root) if args.dataset_health else inventory(args.root)
    if args.task_id:
        from .task_reconciliation import inspect_task
        result["task_reconciliation"] = inspect_task(args.root, args.database, args.task_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
