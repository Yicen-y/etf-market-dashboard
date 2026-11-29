"""Compare durable task claims with existing effective-data evidence.

The Manifest and the dataset price tables remain authoritative. This module
never creates a second publication version or changes market prices.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

from .jobs import get_job_detail, record_dataset_result, set_job
from .storage import inspect_release


def _tables(db: sqlite3.Connection) -> set[str]:
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _industry_attempts(db: sqlite3.Connection, task_id: str, tables: set[str]) -> list[dict]:
    if "industry_total_return_attempts" not in tables:
        return []
    results = []
    rows = db.execute("""SELECT attempt_id,index_code,request_start,request_end,state,reason_code,
        provider_id,provider_symbol,raw_sha256,raw_payload,records_added,records_revised,completed_at
        FROM industry_total_return_attempts WHERE attempt_id LIKE ? ORDER BY completed_at, rowid""",
        (task_id + ":%",)).fetchall()
    for row in rows:
        (attempt_id, code, start, end, state, reason, provider, symbol, digest,
         raw, added, revised, completed_at) = row
        latest_row = (db.execute("""SELECT trade_date,batch_id FROM industry_total_return_prices
            WHERE index_code=? ORDER BY trade_date DESC LIMIT 1""", (code,)).fetchone()
            if "industry_total_return_prices" in tables else None)
        latest = latest_row[0] if latest_row else None
        hash_ok = bool(raw and digest and hashlib.sha256(raw).hexdigest() == digest)
        applied_days = set()
        superseded_days = set()
        batch_id = None
        if hash_ok and state == "SUCCESS":
            batch_id = hashlib.sha256(f"{code}:{start}:{end}:{digest}".encode()).hexdigest()
            applied_days = {item[0] for item in db.execute("""SELECT trade_date
                FROM industry_total_return_prices WHERE index_code=? AND batch_id=?""", (code, batch_id))}
            if "industry_total_return_revisions" in tables:
                superseded_days = {item[0] for item in db.execute("""SELECT trade_date
                    FROM industry_total_return_revisions WHERE index_code=? AND old_batch_id=?""",
                    (code, batch_id))}
        if state == "SUCCESS":
            proven = hash_ok and added + revised > 0 and len(applied_days | superseded_days) >= added + revised
            reconciliation = ("MATCH_SUPERSEDED" if proven and superseded_days else "MATCH" if proven
                              else "RECONCILIATION_REQUIRED")
            task_result = "SUCCESS" if proven else "RECONCILIATION_REQUIRED"
        elif state == "NO_NEW_DATA":
            reconciliation = "MATCH" if latest and added == revised == 0 else "UNCONFIRMABLE"
            task_result = "NO_NEW_DATA" if reconciliation == "MATCH" else "RECONCILIATION_REQUIRED"
        else:
            reconciliation = "MATCH" if state in {"FAILED", "PENDING_VERIFICATION"} else "UNCONFIRMABLE"
            task_result = state
        results.append({"dataset_id": "industry_total_return", "instrument_id": f"INDEX:CSI:{code}",
                        "provider_id": provider, "provider_symbol": symbol,
                        "candidate_batch_id": batch_id, "attempt_id": attempt_id,
                        "request_start": start, "request_end": end,
                        "fetch_completed_at": completed_at, "audit_state": state,
                        "reason_code": reason, "records_changed": added + revised,
                        "records_added": added, "records_revised": revised,
                        "effective_latest_date": latest,
                        "effective_version": latest_row[1] if latest_row else None,
                        "task_result": task_result, "reconciliation": reconciliation})
    return results


def _wind_attempts(db: sqlite3.Connection, task_id: str, tables: set[str]) -> list[dict]:
    if "wind_index_update_attempts" not in tables:
        return []
    results = []
    for row in db.execute("""SELECT attempt_id,request_start,request_end,state,reason_code,
        provider_id,provider_symbol,raw_sha256,raw_response,inserted_rows,latest_date,completed_at
        FROM wind_index_update_attempts WHERE attempt_id LIKE ? ORDER BY completed_at,rowid""",
        (task_id + ":%",)):
        (attempt_id, start, end, state, reason, provider, symbol, digest,
         raw, inserted, recorded_latest, completed_at) = row
        latest = (db.execute("SELECT MAX(trade_date) FROM wind_index_daily_prices WHERE wind_code='881001.WI'")
                  .fetchone()[0] if "wind_index_daily_prices" in tables else None)
        batch = (db.execute("""SELECT raw_response,raw_sha256 FROM wind_index_kline_batches
            WHERE batch_id=? AND wind_code='881001.WI'""", (digest,)).fetchone()
            if digest and "wind_index_kline_batches" in tables else None)
        batch_ok = bool(batch and batch[1] == digest and hashlib.sha256(batch[0]).hexdigest() == digest)
        matching = (db.execute("""SELECT COUNT(*) FROM wind_index_daily_prices
            WHERE wind_code='881001.WI' AND batch_id=? AND verification_status='PASS'""",
            (digest,)).fetchone()[0] if batch_ok else 0)
        if state in {"SUCCESS", "PARTIAL_SUCCESS"}:
            reconciliation = ("MATCH" if inserted > 0 and matching >= inserted and latest >= recorded_latest
                              else "RECONCILIATION_REQUIRED")
            outcome = state if reconciliation == "MATCH" else "RECONCILIATION_REQUIRED"
        elif state == "NO_NEW_DATA":
            reconciliation = "MATCH" if latest and inserted == 0 else "UNCONFIRMABLE"
            outcome = "NO_NEW_DATA" if reconciliation == "MATCH" else "RECONCILIATION_REQUIRED"
        else:
            reconciliation = "MATCH" if state in {"FAILED", "PENDING_VERIFICATION"} else "UNCONFIRMABLE"
            outcome = state
        results.append({"dataset_id": "wind_all_a", "instrument_id": "INDEX:WIND:881001.WI",
                        "provider_id": provider, "provider_symbol": symbol,
                        "candidate_batch_id": digest if batch_ok else None, "attempt_id": attempt_id,
                        "request_start": start, "request_end": end,
                        "fetch_completed_at": completed_at, "audit_state": state,
                        "reason_code": reason, "records_changed": inserted,
                        "records_added": inserted, "records_revised": 0,
                        "effective_latest_date": latest, "effective_version": digest if matching else None,
                        "task_result": outcome, "reconciliation": reconciliation,
                        "candidate_raw_hash_verified": (bool(raw and digest and
                            hashlib.sha256(raw).hexdigest() == digest) if raw is not None else None)})
    return results


def _market_rows(data_root: Path, database: Path, job: dict, release: dict) -> list[dict]:
    from .snapshot import read_dataset, read_manifest

    reported = {row["dataset_id"]: row for row in job["datasets"]}
    rows = []
    linked_version = None
    effective_dates = {}
    candidate_batch_id = None
    gate_hash = None
    active = release.get("active_snapshot_id")
    if release["state"] == "CONSISTENT":
        manifest = read_manifest(data_root)
        gate = manifest.get("quality_gate_report") or {}
        if manifest.get("fetch_batch_id") and (gate.get("status"), gate.get("scope"), gate.get("index_gate"),
            gate.get("etf_gate"), gate.get("reference_verification_required"),
            gate.get("candidate_batch_id")) == (
                "PASS", "FORMAL", "PASS", "PASS", True, manifest.get("fetch_batch_id")):
            expected_hash = hashlib.sha256(json.dumps(gate, sort_keys=True,
                                      separators=(",", ":")).encode()).hexdigest()
            if manifest.get("validation_report_hash") == expected_hash:
                gate_hash = expected_hash
                candidate_batch_id = manifest.get("fetch_batch_id")
                if gate.get("task_id") == job["job_id"]:
                    linked_version = manifest["snapshot_id"]
        for kind, dataset_id in (("etf", "etf_prices"), ("index", "index_prices")):
            payload = read_dataset(data_root, manifest, kind)
            effective_dates[dataset_id] = max((row["tradeDate"] for row in payload.get("flatRecords", [])),
                                              default=None)
    published = set()
    if database.is_file() and gate_hash:
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
            if "release_manifest" in _tables(db):
                published = {row[0] for row in db.execute(
                    """SELECT snapshot_id FROM release_manifest WHERE status='published'
                    AND validation_report_hash=? AND snapshot_id=?""", (gate_hash, active))}
    market_datasets = (("index_prices",) if job["dataset"] == "index_prices"
                       else ("etf_prices", "index_prices"))
    for dataset_id in market_datasets:
        row = reported.get(dataset_id)
        version = (row or {}).get("version") or job.get("snapshot_id") or linked_version
        state = (row or {}).get("state")
        if state == "SKIPPED":
            outcome = "SKIPPED"
            reconciliation = "MATCH"
        elif state in {"PUBLISHED", "UPDATED", "PARTIAL", "NO_NEW_ROWS"}:
            reconciliation = ("MATCH" if version and version in published and version == active
                              and release["state"] == "CONSISTENT" else "RECONCILIATION_REQUIRED")
            outcome = ("NO_NEW_DATA" if state == "NO_NEW_ROWS" else
                       "PENDING_VERIFICATION" if state == "PARTIAL" else "SUCCESS") if reconciliation == "MATCH" else "RECONCILIATION_REQUIRED"
        elif state == "FAILED" or state is None and linked_version:
            reconciliation = "UNCONFIRMABLE" if not version else (
                "COMMITTED_REPORT_MISSING" if state is None and version in published
                and version == active and release["state"] == "CONSISTENT" else
                "COMMITTED_REPORT_FAILED" if version in published and version == active
                and release["state"] == "CONSISTENT"
                else "UNCONFIRMABLE")
            outcome = "SUCCESS" if reconciliation in {"COMMITTED_REPORT_FAILED", "COMMITTED_REPORT_MISSING"} else "FAILED"
        else:
            reconciliation = "UNCONFIRMABLE"
            outcome = "RECONCILIATION_REQUIRED"
        rows.append({"dataset_id": dataset_id, "instrument_id": "ALL", "provider_id": "per-record provenance",
                     "candidate_batch_id": candidate_batch_id if version == active else None,
                     "request_start": None, "request_end": job.get("update_window"),
                     "reported_state": state,
                     "fetch_status": (row or {}).get("fetch_status"),
                     "verification_status": (row or {}).get("verification_status"),
                     "publication_status": (row or {}).get("publication_status"),
                     "reason_code": (row or {}).get("reason_code"),
                     "effective_latest_date": effective_dates.get(dataset_id),
                     "effective_version": active, "task_result": outcome,
                     "reconciliation": reconciliation})
    return rows


def inspect_task(data_root: Path, database: Path, task_id: str) -> dict:
    """Read-only reconciliation; legacy tasks without lineage remain unconfirmable."""
    data_root, database = Path(data_root), Path(database)
    job = get_job_detail(data_root, task_id)
    if job is None:
        raise ValueError("task not found")
    release = inspect_release(data_root, database)
    evidence = []
    if database.is_file():
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
            tables = _tables(db)
            evidence = _industry_attempts(db, task_id, tables) + _wind_attempts(db, task_id, tables)
    reported = {row["dataset_id"]: row for row in job["datasets"]}
    for row in evidence:
        report = (reported.get(f"industry_total_return:{row['instrument_id'].split(':')[-1]}")
                  if row["dataset_id"] == "industry_total_return" else reported.get("wind_all_a"))
        row["reported_state"] = report["state"] if report else None
        if row["reconciliation"] not in {"MATCH", "MATCH_SUPERSEDED"}:
            continue
        if not report:
            row["reconciliation"] = ("COMMITTED_REPORT_MISSING" if row["audit_state"] in {"SUCCESS", "PARTIAL_SUCCESS"}
                                     else "UNREPORTED_ATTEMPT")
        elif row["audit_state"] == "SUCCESS":
            if report["state"] == "FAILED":
                row["reconciliation"] = "COMMITTED_REPORT_FAILED"
            elif report["state"] not in {"PUBLISHED", "UPDATED"}:
                row["reconciliation"] = "RECONCILIATION_REQUIRED"
        elif row["audit_state"] == "PARTIAL_SUCCESS":
            if report["state"] == "FAILED":
                row["reconciliation"] = "COMMITTED_REPORT_FAILED"
            elif report["state"] != "PARTIAL":
                row["reconciliation"] = "RECONCILIATION_REQUIRED"
        elif (row["audit_state"] == "NO_NEW_DATA" and report["state"] != "NO_NEW_ROWS"
              or row["audit_state"] in {"FAILED", "PENDING_VERIFICATION"}
              and report["state"] not in {"FAILED", "PARTIAL"}):
            row["reconciliation"] = "RECONCILIATION_REQUIRED"
    if job["dataset"] in {"all_prices", "industry_total_return"}:
        from .industry_total_return_sync import INDICES
        observed = {row["instrument_id"].split(":")[-1] for row in evidence}
        for code, _, _ in INDICES:
            if code not in observed:
                evidence.append({"dataset_id": "industry_total_return", "instrument_id": f"INDEX:CSI:{code}",
                                 "task_result": "RECONCILIATION_REQUIRED",
                                 "reconciliation": "UNCONFIRMABLE", "reason_code": "ATTEMPT_NOT_RECORDED"})
    if job["dataset"] in {"all_prices", "market_prices", "index_prices"}:
        evidence = _market_rows(data_root, database, job, release) + evidence
    if job["dataset"] in {"all_prices", "wind_all_a"} and not any(
        row["dataset_id"] == "wind_all_a" for row in evidence):
        wind_report = reported.get("wind_all_a")
        skipped = wind_report and wind_report["state"] == "SKIPPED"
        evidence.append({"dataset_id": "wind_all_a", "instrument_id": "INDEX:WIND:881001.WI",
                         "task_result": "SKIPPED" if skipped else "RECONCILIATION_REQUIRED",
                         "reconciliation": "SKIPPED_REPORTED" if skipped else "UNCONFIRMABLE",
                         "reason_code": wind_report.get("reason_code") if skipped else "ATTEMPT_NOT_RECORDED"})
    if not evidence:
        evidence = [{"dataset_id": job["dataset"], "instrument_id": "UNKNOWN",
                     "task_result": "RECONCILIATION_REQUIRED", "reconciliation": "UNCONFIRMABLE"}]
    outcomes = [row["task_result"] for row in evidence]
    task_result = ("RECONCILIATION_REQUIRED" if any(row["reconciliation"] in
                   {"RECONCILIATION_REQUIRED", "UNCONFIRMABLE"} for row in evidence) else
                   "PARTIAL_SUCCESS" if "PARTIAL_SUCCESS" in outcomes else
                   "PARTIAL_SUCCESS" if any(item in {"FAILED", "PENDING_VERIFICATION", "SKIPPED"} for item in outcomes)
                   and any(item in {"SUCCESS", "NO_NEW_DATA"} for item in outcomes) else
                   "PENDING_VERIFICATION" if "PENDING_VERIFICATION" in outcomes else
                   "FAILED" if "FAILED" in outcomes else
                   "SKIPPED" if all(item == "SKIPPED" for item in outcomes) else
                   "NO_NEW_DATA" if all(item == "NO_NEW_DATA" for item in outcomes) else "SUCCESS")
    last_error = job.get("error")
    return {"task_id": task_id, "trigger": job.get("trigger"),
            "requested_window": job.get("update_window"), "reported_job_state": job["state"],
            "reported_stage": job.get("stage"),
            "last_exception_type": last_error if str(last_error or "").isidentifier() else
                                   "REDACTED_OR_LEGACY" if last_error else None,
            "task_result": task_result,
            "market_release": release, "datasets": evidence,
            "historical_detail_incomplete": job["historical_detail_incomplete"]}


def repair_task(data_root: Path, database: Path, task_id: str) -> dict:
    """Only repair a single-dataset task when every committed attempt is proven."""
    result = inspect_task(data_root, database, task_id)
    market = [row for row in result["datasets"] if row["dataset_id"] in {"etf_prices", "index_prices"}]
    if (result["reported_job_state"] == "FAILED" and market
        and all(row["reconciliation"] in {"MATCH", "COMMITTED_REPORT_FAILED",
                                          "COMMITTED_REPORT_MISSING"}
                for row in market)):
        for row in market:
            record_dataset_result(data_root, task_id, row["dataset_id"], row["dataset_id"],
                                  "PUBLISHED", row["provider_id"], latest_date=row["effective_latest_date"],
                                  fetch_status="SUCCESS", verification_status="PASS",
                                  publication_status="PUBLISHED", version=row["effective_version"])
        standalone_market = get_job_detail(data_root, task_id)["dataset"] in {"market_prices", "index_prices"}
        fully_proven = standalone_market or result["task_result"] in {"SUCCESS", "NO_NEW_DATA"}
        set_job(data_root, task_id, state="SUCCEEDED" if fully_proven else "PARTIAL",
                stage="MARKET_RECONCILED" if fully_proven else "MARKET_RECONCILED_SUPPLEMENTAL_UNKNOWN",
                snapshot_id=market[0]["effective_version"], publication_status="PUBLISHED")
        result = inspect_task(data_root, database, task_id)
    elif (result["reported_job_state"] == "FAILED" and result["task_result"] in {"SUCCESS", "NO_NEW_DATA"}
        and all(row["dataset_id"] in {"industry_total_return", "wind_all_a"} and row["reconciliation"] in
                {"MATCH", "MATCH_SUPERSEDED", "COMMITTED_REPORT_MISSING", "COMMITTED_REPORT_FAILED",
                 "UNREPORTED_ATTEMPT"} for row in result["datasets"])):
        for row in result["datasets"]:
            changed = row["task_result"] == "SUCCESS"
            record_dataset_result(data_root, task_id,
                                  f"industry_total_return:{row['instrument_id'].split(':')[-1]}"
                                  if row["dataset_id"] == "industry_total_return" else "wind_all_a",
                                  row["instrument_id"], "PUBLISHED" if changed else "NO_NEW_ROWS",
                                  row["provider_id"],
                                  records_added=row["records_added"],
                                  records_revised=row["records_revised"],
                                  latest_date=row["effective_latest_date"],
                                  fetch_status="SUCCESS", verification_status="PASS",
                                  publication_status="PUBLISHED" if changed else "UNCHANGED",
                                  version=row["effective_version"])
        set_job(data_root, task_id, state="SUCCEEDED",
                stage="RECONCILED_COMMITTED" if result["task_result"] == "SUCCESS"
                      else "RECONCILED_NO_NEW_DATA")
        result = inspect_task(data_root, database, task_id)
    elif (result["reported_job_state"] == "FAILED" and result["task_result"] == "PARTIAL_SUCCESS"
          and get_job_detail(data_root, task_id)["dataset"] == "wind_all_a"
          and len(result["datasets"]) == 1
          and result["datasets"][0]["audit_state"] == "PARTIAL_SUCCESS"
          and result["datasets"][0]["reconciliation"] in
          {"MATCH", "COMMITTED_REPORT_FAILED", "COMMITTED_REPORT_MISSING"}):
        row = result["datasets"][0]
        record_dataset_result(data_root, task_id, "wind_all_a", "万得全A", "PARTIAL",
                              row["provider_id"], reason_code=row["reason_code"],
                              records_added=row["records_added"],
                              latest_date=row["effective_latest_date"],
                              fetch_status="PARTIAL", verification_status="PASS",
                              publication_status="PARTIAL", version=row["effective_version"])
        set_job(data_root, task_id, state="PARTIAL", stage="RECONCILED_PARTIAL",
                publication_status="PARTIAL")
        result = inspect_task(data_root, database, task_id)
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Reconcile a task against effective market evidence")
    parser.add_argument("task_id")
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--repair", action="store_true")
    args = parser.parse_args(argv)
    report = (repair_task if args.repair else inspect_task)(args.data_root, args.database, args.task_id)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
