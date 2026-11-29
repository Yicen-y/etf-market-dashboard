"""C3 task-to-effective-data checks use disposable jobs and market databases."""
import sqlite3
import json
import subprocess
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from scripts.jobs import claim_job, get_job_detail, record_dataset_result, set_job
from scripts import industry_total_return_sync as industry
from scripts import wind_alla_incremental as wind
from scripts.fetch_data import FetchResult
from scripts.import_wind_alla import SCHEMA as WIND_SCHEMA
from scripts.storage import (init_reliability_schema, publish_snapshot,
                             record_release_manifest, upsert_market_records_atomic)


def _csi(code, value=101):
    return FetchResult([{"tradeDate": "20261118", "indexCode": code,
                         "closeValue": value, "indexNameEnAll": "CSI Total Return Index"}],
                       "CSI official HTTP", "CSI", {}, raw_bytes=f"{code}:{value}".encode(),
                       source_url="https://www.csindex.com.cn/csindex-home/perf/index-perf")


def _formal_gate(task_id=None):
    result = {"status": "PASS", "scope": "FORMAL", "index_gate": "PASS", "etf_gate": "PASS",
              "reference_verification_required": True, "candidate_batch_id": "batch"}
    if task_id:
        result["task_id"] = task_id
    return result


def test_committed_industry_attempt_recovers_failed_task_report(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task, repair_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    set_job(root, job["job_id"], state="RUNNING", stage="FETCHING")
    rows = industry.sync(database, start="20261118", end="20261118",
                         fetcher=lambda code, *_: _csi(code),
                         calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    assert rows[0]["state"] == "SUCCESS"
    set_job(root, job["job_id"], state="FAILED", stage="RESULT_WRITE", error="lost response")

    before = inspect_task(root, database, job["job_id"])
    assert before["datasets"][0]["reconciliation"] == "COMMITTED_REPORT_MISSING"
    assert before["datasets"][0]["effective_latest_date"] == "20261118"
    repaired = repair_task(root, database, job["job_id"])
    assert repaired["task_result"] == "SUCCESS"
    assert repair_task(root, database, job["job_id"])["task_result"] == "SUCCESS"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT close_value FROM industry_total_return_prices").fetchone()[0] == 101


def test_partial_industry_task_retains_successful_series(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task, repair_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),
                                          ("H00819", "有色金属", "周期")))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    def fetch(code, *_):
        if code == "H00819":
            raise TimeoutError("source unavailable")
        return _csi(code)
    industry.sync(database, start="20261118", end="20261118", fetcher=fetch,
                  calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    report = inspect_task(root, database, job["job_id"])
    assert report["task_result"] == "PARTIAL_SUCCESS"
    assert {row["instrument_id"]: row["task_result"] for row in report["datasets"]} == {
        "INDEX:CSI:H20596": "SUCCESS", "INDEX:CSI:H00819": "FAILED"}
    assert repair_task(root, database, job["job_id"])["task_result"] == "PARTIAL_SUCCESS"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT DISTINCT index_code FROM industry_total_return_prices").fetchall() == [
            ("H20596",)]


def test_missing_expected_industry_attempt_is_not_silently_success(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task, repair_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),
                                          ("H00819", "有色金属", "周期")))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    monkeypatch.setattr(industry, "INDICES", industry.INDICES[:1])
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code),
                  calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),
                                          ("H00819", "有色金属", "周期")))
    set_job(root, job["job_id"], state="FAILED", stage="ORPHANED")
    report = repair_task(root, database, job["job_id"])
    assert report["task_result"] == "RECONCILIATION_REQUIRED"
    assert report["reported_job_state"] == "FAILED"


def test_historical_revision_counts_as_effective_change_without_new_latest_date(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code),
                  calendar_fetcher=lambda *_: ("20261118",))
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code, value=102),
                  calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    report = inspect_task(root, database, job["job_id"])
    assert report["task_result"] == "SUCCESS"
    assert report["datasets"][0]["records_changed"] == 1
    assert report["datasets"][0]["effective_latest_date"] == "20261118"


def test_reported_market_success_without_active_release_requires_reconciliation(tmp_path):
    from scripts.task_reconciliation import inspect_task

    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "all_prices", "2026-11-18", "test", reuse_success=False)
    record_dataset_result(root, job["job_id"], "etf_prices", "ETF", "PUBLISHED", version="missing")
    record_dataset_result(root, job["job_id"], "index_prices", "指数", "PUBLISHED", version="missing")
    set_job(root, job["job_id"], state="SUCCEEDED", stage="PUBLISHED", snapshot_id="missing")
    report = inspect_task(root, database, job["job_id"])
    assert report["task_result"] == "RECONCILIATION_REQUIRED"
    assert all(row["reconciliation"] == "RECONCILIATION_REQUIRED" for row in report["datasets"][:2])


def test_wind_committed_attempt_recovers_failed_task_report(tmp_path):
    from scripts.task_reconciliation import inspect_task, repair_task

    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    with sqlite3.connect(database) as db:
        db.executescript(WIND_SCHEMA)
        db.execute("INSERT INTO wind_index_daily_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
                   ("881001.WI", "2026-11-17", "100", "100", "101", "99", "1", "1", "2026-11-17", "old"))
    job, _ = claim_job(root, "wind_all_a", "2026-11-18", "test", reuse_success=False)
    fields = ["TIME", "OPEN", "MATCH", "HIGH", "LOW", "TURNOVER", "VOLUME"]
    rows = [["2026-11-17", "100", "100", "101", "99", "1", "1"],
            ["2026-11-18", "101", "101", "102", "100", "2", "2"]]
    payload = {"data": {"columns": [{"name": name} for name in fields], "rows": rows}}
    raw = json.dumps({"cli_meta": {"server_type": "index_data", "tool_name": "get_index_kline"},
                      "content": [{"text": json.dumps(payload)}], "isError": False}).encode()
    wind.incremental_update(database, {"2026-11-17", "2026-11-18"}, "2026-11-18",
                            raw_response=raw, task_id=job["job_id"])
    set_job(root, job["job_id"], state="FAILED", stage="RESULT_WRITE")
    before = inspect_task(root, database, job["job_id"])
    assert before["datasets"][0]["reconciliation"] == "COMMITTED_REPORT_MISSING"
    assert repair_task(root, database, job["job_id"])["task_result"] == "SUCCESS"


def test_wind_partial_prefix_is_reconciled_without_claiming_latest_day(tmp_path):
    from scripts.task_reconciliation import inspect_task, repair_task

    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    with sqlite3.connect(database) as db:
        db.executescript(WIND_SCHEMA)
        db.execute("INSERT INTO wind_index_daily_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
                   ("881001.WI", "2026-11-17", "100", "100", "101", "99", "1", "1", "2026-11-17", "old"))
    job, _ = claim_job(root, "wind_all_a", "2026-11-19", "test", reuse_success=False)
    fields = ["TIME", "OPEN", "MATCH", "HIGH", "LOW", "TURNOVER", "VOLUME"]
    rows = [["2026-11-17", "100", "100", "101", "99", "1", "1"],
            ["2026-11-18", "101", "101", "102", "100", "2", "2"]]
    payload = {"data": {"columns": [{"name": name} for name in fields], "rows": rows}}
    raw = json.dumps({"cli_meta": {"server_type": "index_data", "tool_name": "get_index_kline"},
                      "content": [{"text": json.dumps(payload)}], "isError": False}).encode()
    result = wind.incremental_update(database, {"2026-11-17", "2026-11-18", "2026-11-19"},
                                     "2026-11-19", raw_response=raw, task_id=job["job_id"])
    assert result["status"] == "PARTIAL"
    record_dataset_result(root, job["job_id"], "wind_all_a", "万得全A", "PARTIAL",
                          reason_code=result["reason_code"], records_added=1,
                          latest_date="2026-11-18")
    set_job(root, job["job_id"], state="PARTIAL", stage="PARTIAL")
    report = inspect_task(root, database, job["job_id"])
    assert report["task_result"] == "PARTIAL_SUCCESS"
    assert report["datasets"][0]["reconciliation"] == "MATCH"
    assert report["datasets"][0]["effective_latest_date"] == "2026-11-18"

    set_job(root, job["job_id"], state="FAILED", stage="RESULT_WRITE")
    recovered = repair_task(root, database, job["job_id"])
    assert recovered["reported_job_state"] == "PARTIAL"
    assert recovered["task_result"] == "PARTIAL_SUCCESS"


def test_published_market_snapshot_recovers_failed_job_without_rollback(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task, repair_task

    monkeypatch.setattr(industry, "INDICES", ())
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    init_reliability_schema(database)
    etf_row = {"tradeDate": "20261118", "productCode": "510330", "closePrice": 4.2}
    index_row = {"tradeDate": "20261118", "indexCode": "H00300", "closeValue": 5000}
    etf = {"snapshot_id": "release-1", "records": [{"tradeDate": "20261118"}],
           "flatRecords": [etf_row]}
    indexes = {"snapshot_id": "release-1", "records": [{"tradeDate": "20261118"}],
               "flatRecords": [index_row]}
    manifest = publish_snapshot(root, "release-1", etf, indexes,
                                fetch_batch_id="batch", quality_gate_report=_formal_gate())
    upsert_market_records_atomic(database, [etf_row], [index_row], "test")
    record_release_manifest(database, {**manifest, "status": "published"})
    job, _ = claim_job(root, "all_prices", "2026-11-18", "test", reuse_success=False)
    record_dataset_result(root, job["job_id"], "etf_prices", "ETF", "FAILED", version="release-1")
    record_dataset_result(root, job["job_id"], "index_prices", "指数", "FAILED", version="release-1")
    set_job(root, job["job_id"], state="FAILED", stage="RESULT_WRITE", snapshot_id="release-1")
    report = inspect_task(root, database, job["job_id"])
    assert report["market_release"]["state"] == "CONSISTENT"
    assert all(row["reconciliation"] == "COMMITTED_REPORT_FAILED" for row in report["datasets"][:2])
    recovered = repair_task(root, database, job["job_id"])
    assert recovered["reported_job_state"] == "PARTIAL"
    assert repair_task(root, database, job["job_id"])["reported_job_state"] == "PARTIAL"
    record_dataset_result(root, job["job_id"], "index_prices", "指数", "PARTIAL",
                          reason_code="INDEX_BEHIND_REFERENCE", version="release-1")
    assert next(row for row in inspect_task(root, database, job["job_id"])["datasets"]
                if row["dataset_id"] == "index_prices")["task_result"] == "PENDING_VERIFICATION"


def test_market_publish_can_be_linked_after_result_write_crash(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task, repair_task

    monkeypatch.setattr(industry, "INDICES", ())
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    init_reliability_schema(database)
    job, _ = claim_job(root, "all_prices", "2026-11-18", "test", reuse_success=False)
    etf_row = {"tradeDate": "20261118", "productCode": "510330", "closePrice": 4.2}
    index_row = {"tradeDate": "20261118", "indexCode": "H00300", "closeValue": 5000}
    etf = {"snapshot_id": "release-2", "records": [{"tradeDate": "20261118"}],
           "flatRecords": [etf_row]}
    indexes = {"snapshot_id": "release-2", "records": [{"tradeDate": "20261118"}],
               "flatRecords": [index_row]}
    manifest = publish_snapshot(root, "release-2", etf, indexes,
                                fetch_batch_id="batch",
                                quality_gate_report=_formal_gate(job["job_id"]))
    upsert_market_records_atomic(database, [etf_row], [index_row], "test")
    record_release_manifest(database, {**manifest, "status": "published"})
    set_job(root, job["job_id"], state="FAILED", stage="RESULT_WRITE")
    before = inspect_task(root, database, job["job_id"])
    assert all(row["reconciliation"] == "COMMITTED_REPORT_MISSING" for row in before["datasets"][:2])
    assert repair_task(root, database, job["job_id"])["reported_job_state"] == "PARTIAL"


def test_market_task_id_without_existing_quality_gate_cannot_recover(tmp_path, monkeypatch):
    from scripts.task_reconciliation import repair_task

    monkeypatch.setattr(industry, "INDICES", ())
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    init_reliability_schema(database)
    job, _ = claim_job(root, "market_prices", "2026-11-18", "test", reuse_success=False)
    etf_row = {"tradeDate": "20261118", "productCode": "510330", "closePrice": 4.2}
    index_row = {"tradeDate": "20261118", "indexCode": "H00300", "closeValue": 5000}
    etf = {"snapshot_id": "unsafe", "records": [{"tradeDate": "20261118"}], "flatRecords": [etf_row]}
    indexes = {"snapshot_id": "unsafe", "records": [{"tradeDate": "20261118"}],
               "flatRecords": [index_row]}
    manifest = publish_snapshot(root, "unsafe", etf, indexes,
                                quality_gate_report={"task_id": job["job_id"]})
    upsert_market_records_atomic(database, [etf_row], [index_row], "test")
    record_release_manifest(database, {**manifest, "status": "published"})
    set_job(root, job["job_id"], state="FAILED", stage="RESULT_WRITE")
    report = repair_task(root, database, job["job_id"])
    assert report["task_result"] == "RECONCILIATION_REQUIRED"
    assert report["reported_job_state"] == "FAILED"


def test_market_repair_can_resume_after_its_own_result_write_failure(tmp_path, monkeypatch):
    from scripts import task_reconciliation

    monkeypatch.setattr(industry, "INDICES", ())
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    init_reliability_schema(database)
    job, _ = claim_job(root, "market_prices", "2026-11-18", "test", reuse_success=False)
    etf_row = {"tradeDate": "20261118", "productCode": "510330", "closePrice": 4.2}
    index_row = {"tradeDate": "20261118", "indexCode": "H00300", "closeValue": 5000}
    etf = {"snapshot_id": "release", "records": [{"tradeDate": "20261118"}],
           "flatRecords": [etf_row]}
    indexes = {"snapshot_id": "release", "records": [{"tradeDate": "20261118"}],
               "flatRecords": [index_row]}
    manifest = publish_snapshot(root, "release", etf, indexes, fetch_batch_id="batch",
                                quality_gate_report=_formal_gate(job["job_id"]))
    upsert_market_records_atomic(database, [etf_row], [index_row], "test")
    record_release_manifest(database, {**manifest, "status": "published"})
    set_job(root, job["job_id"], state="FAILED", stage="RESULT_WRITE")
    original = task_reconciliation.record_dataset_result
    calls = 0
    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise sqlite3.OperationalError("injected jobs write failure")
        return original(*args, **kwargs)
    monkeypatch.setattr(task_reconciliation, "record_dataset_result", fail_second)
    import pytest
    with pytest.raises(sqlite3.OperationalError):
        task_reconciliation.repair_task(root, database, job["job_id"])
    monkeypatch.setattr(task_reconciliation, "record_dataset_result", original)
    assert task_reconciliation.repair_task(root, database, job["job_id"])["reported_job_state"] == "SUCCEEDED"


def test_formal_publisher_accepts_task_id_without_changing_existing_gate(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from scripts import update_data

    monkeypatch.setattr(update_data, "_exclusive_update", lambda *_: nullcontext())
    monkeypatch.setattr(update_data, "recover_prepared_release", lambda *_: {"state": "NO_PENDING"})
    monkeypatch.setattr(update_data, "read_manifest", lambda *_: {"snapshot_id": "legacy"})
    calls = []
    monkeypatch.setattr(update_data, "_update_dataset", lambda *_a, **kw: calls.append(kw) or {"ok": True})
    assert update_data.update_dataset(task_id="task-123", require_reference_verification=True) == {"ok": True}
    assert calls[0]["task_id"] == "task-123"
    assert calls[0]["require_reference_verification"] is True


def test_industry_partial_summary_persists_each_instrument_result(tmp_path):
    from scripts.jobs import record_dataset_rows

    job, _ = claim_job(tmp_path, "all_prices", "2026-11-18", "test", reuse_success=False)
    record_dataset_rows(tmp_path, job["job_id"], [{
        "dataset_id": "industry_total_return", "label": "行业", "state": "PARTIAL",
        "provider": "CSI", "records_added": 1, "records_revised": 0,
        "series": [{"code": "H20596", "name": "煤炭", "state": "SUCCESS", "added": 1,
                    "revised": 0, "last": "20261118"},
                   {"code": "H00819", "name": "有色", "state": "FAILED", "added": 0,
                    "revised": 0, "reasonCode": "UPSTREAM_TIMEOUT"}]}])
    details = {row["dataset_id"]: row for row in get_job_detail(tmp_path, job["job_id"])["datasets"]}
    assert details["industry_total_return"]["state"] == "PARTIAL"
    assert details["industry_total_return:H20596"]["state"] == "PUBLISHED"
    assert details["industry_total_return:H00819"]["state"] == "FAILED"


def test_legacy_web_refresh_creates_durable_task_receipt(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server

    monkeypatch.setattr(server, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(server, "DATABASE_PATH", tmp_path / "market.db")
    observed = []
    def publish(**kwargs):
        observed.append(kwargs.get("task_id"))
        return {"snapshot_id": "published", "publicationStatus": "PUBLISHED",
                "etfCount": 1, "indexCount": 1, "strategyCount": 1,
                "etfLatestTradeDate": "20261118", "indexLatestTradeDate": "20261118"}
    monkeypatch.setattr(server, "update_dataset", publish)
    monkeypatch.setattr(server, "run_supplemental", lambda *_a, **_k: [])
    monkeypatch.setattr(server, "health", lambda: {"state": "success"})
    response = TestClient(server.app).post("/api/update")
    assert response.status_code == 200
    assert len(observed) == 1 and observed[0]
    detail = get_job_detail(tmp_path, observed[0])
    assert detail["state"] == "SUCCEEDED"
    assert {row["dataset_id"] for row in detail["datasets"]} == {"etf_prices", "index_prices"}


def test_daily_cli_persists_task_and_passes_id_to_runner(tmp_path, monkeypatch):
    from scripts import daily_verified

    monkeypatch.setattr(daily_verified, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(daily_verified, "DATABASE_PATH", tmp_path / "market.db")
    calls = []
    def run(**kwargs):
        calls.append(kwargs)
        return {"indexes": {}, "publication": {"status": "PUBLISHED", "snapshot_id": "snap"},
                "overall_state": "SUCCEEDED", "datasets": [
                    {"dataset_id": "etf_prices", "label": "ETF", "state": "PUBLISHED", "version": "snap"},
                    {"dataset_id": "index_prices", "label": "指数", "state": "PUBLISHED", "version": "snap"},
                    {"dataset_id": "industry_total_return", "label": "行业", "state": "NO_NEW_ROWS"},
                    {"dataset_id": "wind_all_a", "label": "Wind", "state": "NO_NEW_ROWS"}]}
    monkeypatch.setattr(daily_verified, "run_daily", run)
    daily_verified.main(["--through", "20261118"])
    assert calls[0]["task_id"]
    detail = get_job_detail(tmp_path, calls[0]["task_id"])
    assert detail["state"] == "SUCCEEDED"
    assert len(detail["datasets"]) == 4


def test_industry_incremental_cli_records_partial_task(tmp_path, monkeypatch, capsys):
    import sys

    database = tmp_path / "market.db"
    observed = []
    def fake_sync(*_args, **kwargs):
        observed.append(kwargs["task_id"])
        return [{"code": "H20596", "name": "煤炭", "state": "SUCCESS", "added": 1,
                 "revised": 0, "last": "20261118"},
                {"code": "H00819", "name": "有色", "state": "FAILED", "added": 0,
                 "revised": 0, "reasonCode": "UPSTREAM_TIMEOUT"}]
    monkeypatch.setattr(industry, "sync", fake_sync)
    monkeypatch.setattr(sys, "argv", ["industry", "--database", str(database), "--end", "20261118"])
    import pytest
    with pytest.raises(SystemExit) as exit_info:
        industry.main()
    assert exit_info.value.code == 1
    capsys.readouterr()
    detail = get_job_detail(tmp_path, observed[0])
    assert detail["state"] == "PARTIAL"
    assert {row["dataset_id"] for row in detail["datasets"]} >= {
        "industry_total_return:H20596", "industry_total_return:H00819"}


def test_wind_incremental_cli_records_attempt_task(tmp_path, monkeypatch, capsys):
    import sys

    database = tmp_path / "market.db"
    observed = []
    monkeypatch.setattr(wind, "_calendar_dates", lambda: {"2026-11-18"})
    def fake_update(*_args, **kwargs):
        observed.append(kwargs["task_id"])
        return {"status": "PASS", "inserted_rows": 1, "latest_date": "2026-11-18"}
    monkeypatch.setattr(wind, "incremental_update", fake_update)
    monkeypatch.setattr(sys, "argv", ["wind", "incremental", "--database", str(database),
                                    "--through", "2026-11-18"])
    wind.main()
    capsys.readouterr()
    detail = get_job_detail(tmp_path, observed[0])
    assert detail["state"] == "SUCCEEDED"
    assert detail["datasets"][0]["dataset_id"] == "wind_all_a"


def test_market_cli_records_snapshot_task(tmp_path, monkeypatch, capsys):
    from scripts import update_data

    monkeypatch.setattr(update_data, "DATA_PATH", tmp_path / "etf_prices.json")
    monkeypatch.setattr(update_data, "DATABASE_PATH", tmp_path / "market.db")
    observed = []
    def publish(**kwargs):
        observed.append(kwargs.get("task_id"))
        return {"snapshot_id": "snap", "publicationStatus": "PUBLISHED",
                "etfLatestTradeDate": "20261118", "indexLatestTradeDate": "20261118"}
    monkeypatch.setattr(update_data, "update_dataset", publish)
    update_data.main(["--end-date", "20261118"])
    capsys.readouterr()
    assert observed[0]
    detail = get_job_detail(tmp_path, observed[0])
    assert detail["state"] == "SUCCEEDED"
    assert {row["dataset_id"] for row in detail["datasets"]} == {"etf_prices", "index_prices"}


def test_pending_candidate_is_never_reported_as_success(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    def wrong_basis(code, *_):
        candidate = _csi(code)
        candidate.rows[0]["indexNameEnAll"] = "Price Index"
        return candidate
    industry.sync(database, start="20261118", end="20261118", fetcher=wrong_basis,
                  calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    assert inspect_task(root, database, job["job_id"])["task_result"] == "PENDING_VERIFICATION"


def test_no_new_industry_task_can_recover_failed_result_write(tmp_path, monkeypatch):
    from scripts.task_reconciliation import repair_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code),
                  calendar_fetcher=lambda *_: ("20261118",))
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code),
                  calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    set_job(root, job["job_id"], state="FAILED", stage="RESULT_WRITE")
    report = repair_task(root, database, job["job_id"])
    assert report["task_result"] == "NO_NEW_DATA"
    assert report["reported_job_state"] == "SUCCEEDED"


def test_explicit_wind_skip_preserves_prior_data_validity(tmp_path):
    from scripts.task_reconciliation import inspect_task

    root = tmp_path / "data"
    root.mkdir()
    job, _ = claim_job(root, "wind_all_a", "2026-11-18", "test", reuse_success=False)
    record_dataset_result(root, job["job_id"], "wind_all_a", "万得全A", "SKIPPED",
                          reason_code="SKIPPED_MISSING_CREDENTIAL")
    set_job(root, job["job_id"], state="PARTIAL", stage="NO_CREDENTIAL")
    report = inspect_task(root, root / "market.db", job["job_id"])
    assert report["task_result"] == "SKIPPED"
    assert report["datasets"][0]["reconciliation"] == "SKIPPED_REPORTED"


def test_forced_exit_after_commit_is_idempotently_reconciled(tmp_path, monkeypatch):
    from scripts.task_reconciliation import repair_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    set_job(root, job["job_id"], state="RUNNING", stage="FETCHING")
    child = r'''
import os, sys
from pathlib import Path
from scripts import industry_total_return_sync as industry
from scripts.fetch_data import FetchResult
industry.INDICES = (("H20596", "coal", "cycle"),)
def fetch(code, *_):
    return FetchResult([{"tradeDate":"20261118","indexCode":code,"closeValue":101,
        "indexNameEnAll":"CSI Total Return Index"}], "CSI official HTTP","CSI",{},
        raw_bytes=b"candidate",source_url="https://www.csindex.com.cn/")
industry.sync(Path(sys.argv[1]), start="20261118",end="20261118",fetcher=fetch,
              calendar_fetcher=lambda *_:("20261118",),task_id=sys.argv[2])
os._exit(23)
'''
    process = subprocess.run([sys.executable, "-c", child, str(database), job["job_id"]],
                             cwd=str(Path(__file__).resolve().parents[1]), capture_output=True, text=True)
    assert process.returncode == 23, process.stderr
    with sqlite3.connect(root / "jobs.db") as db:
        db.execute("UPDATE update_jobs SET heartbeat_at='2000-01-01T00:00:00+00:00' WHERE job_id=?",
                   (job["job_id"],))
    first = repair_task(root, database, job["job_id"])
    second = repair_task(root, database, job["job_id"])
    assert first["reported_job_state"] == second["reported_job_state"] == "SUCCEEDED"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 1


def test_existing_dataset_health_cli_can_include_task_reconciliation(tmp_path, capsys):
    from scripts.storage_audit import main

    root = tmp_path / "data"
    root.mkdir()
    job, _ = claim_job(root, "wind_all_a", "2026-11-18", "test", reuse_success=False)
    main(["--root", str(root), "--database", str(root / "market.db"),
          "--dataset-health", "--task-id", job["job_id"]])
    report = json.loads(capsys.readouterr().out)
    assert report["task_reconciliation"]["task_id"] == job["job_id"]
    assert "market_release" in report


def test_success_report_without_effective_industry_price_is_flagged(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code),
                  calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    record_dataset_result(root, job["job_id"], "industry_total_return:H20596", "煤炭", "PUBLISHED")
    with sqlite3.connect(database) as db:
        db.execute("DELETE FROM industry_total_return_prices WHERE index_code='H20596'")
    report = inspect_task(root, database, job["job_id"])
    assert report["task_result"] == "RECONCILIATION_REQUIRED"
    assert report["datasets"][0]["reconciliation"] == "RECONCILIATION_REQUIRED"


def test_dataset_health_reports_last_verified_time_after_failed_candidate(tmp_path, monkeypatch):
    from scripts.storage_audit import dataset_health

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code),
                  calendar_fetcher=lambda *_: ("20261118",))
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda *_: (_ for _ in ()).throw(TimeoutError()),
                  calendar_fetcher=lambda *_: ("20261118",))
    health = dataset_health(database, root)["industry_total_return"][0]
    assert health["latest_attempt"] == "FAILED"
    assert health["last_verified_at"]
    assert health["last_effective_change_at"]


def test_reported_industry_success_conflicting_with_failed_audit_is_flagged(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda *_: (_ for _ in ()).throw(TimeoutError()),
                  calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    record_dataset_result(root, job["job_id"], "industry_total_return:H20596", "煤炭", "PUBLISHED")
    assert inspect_task(root, database, job["job_id"])["task_result"] == "RECONCILIATION_REQUIRED"


def test_concurrent_identical_industry_candidates_only_one_claims_change(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    database = tmp_path / "market.db"
    barrier = Barrier(2)
    def fetch(code, *_):
        barrier.wait(timeout=10)
        return _csi(code)
    def run():
        return industry.sync(database, start="20261118", end="20261118", fetcher=fetch,
                             calendar_fetcher=lambda *_: ("20261118",))[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda _: run(), range(2)))
    assert sorted(row["state"] for row in rows) == ["NO_NEW_DATA", "SUCCESS"]
    assert sum(row["added"] for row in rows) == 1
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 1


def test_historically_valid_industry_task_remains_confirmed_after_later_revision(tmp_path, monkeypatch):
    from scripts.task_reconciliation import inspect_task

    monkeypatch.setattr(industry, "INDICES", (("H20596", "煤炭", "周期"),))
    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    job, _ = claim_job(root, "industry_total_return", "2026-11-18", "test", reuse_success=False)
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code, 101),
                  calendar_fetcher=lambda *_: ("20261118",), task_id=job["job_id"])
    record_dataset_result(root, job["job_id"], "industry_total_return:H20596", "煤炭", "PUBLISHED")
    industry.sync(database, start="20261118", end="20261118",
                  fetcher=lambda code, *_: _csi(code, 102),
                  calendar_fetcher=lambda *_: ("20261118",))
    report = inspect_task(root, database, job["job_id"])
    assert report["task_result"] == "SUCCESS"
    assert report["datasets"][0]["reconciliation"] == "MATCH_SUPERSEDED"


def test_web_background_job_passes_durable_task_id_to_supplemental_updates(tmp_path, monkeypatch):
    import server

    database = tmp_path / "market.db"
    monkeypatch.setattr(server, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(server, "DATABASE_PATH", database)
    monkeypatch.setattr(server, "run_daily", lambda **_kw: {"through": "20261118", "indexes": {}})
    monkeypatch.setattr(server, "update_dataset", lambda **_kw: {
        "snapshot_id": "snapshot", "publicationStatus": "PUBLISHED",
        "etfLatestTradeDate": "20261118", "indexLatestTradeDate": "20261118"})
    observed = []
    def supplemental(_database, _through, **kwargs):
        observed.append(kwargs.get("task_id"))
        return [{"dataset_id": "industry_total_return", "label": "行业", "state": "NO_NEW_ROWS",
                 "provider": "CSI", "records_added": 0, "records_revised": 0},
                {"dataset_id": "wind_all_a", "label": "万得", "state": "SKIPPED",
                 "provider": "Wind", "records_added": 0, "records_revised": 0}]
    monkeypatch.setattr(server, "run_supplemental", supplemental)
    job, _ = claim_job(tmp_path, "all_prices", "2026-11-18", "test", reuse_success=False)
    server._run_update_job(job["job_id"])
    assert observed == [job["job_id"]]


def test_reconciliation_endpoint_is_read_only(tmp_path, monkeypatch):
    import hashlib
    from fastapi.testclient import TestClient
    import server

    root = tmp_path / "data"
    root.mkdir()
    database = root / "market.db"
    monkeypatch.setattr(server, "DATA_ROOT", root)
    monkeypatch.setattr(server, "DATABASE_PATH", database)
    job, _ = claim_job(root, "all_prices", "2026-11-18", "test", reuse_success=False)
    before = hashlib.sha256((root / "jobs.db").read_bytes()).hexdigest()
    response = TestClient(server.app).get(f"/api/jobs/{job['job_id']}/reconciliation")
    assert response.status_code == 200
    assert response.json()["task_result"] == "RECONCILIATION_REQUIRED"
    assert hashlib.sha256((root / "jobs.db").read_bytes()).hexdigest() == before
