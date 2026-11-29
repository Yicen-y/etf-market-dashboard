"""C2 dataset audit and fault isolation on disposable SQLite files."""
import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace

import pytest

from scripts.fetch_data import FetchResult
from scripts import industry_total_return_sync as industry
from scripts import wind_alla_incremental as wind
from scripts.import_wind_alla import SCHEMA as WIND_SCHEMA


TWO = (("H20596", "煤炭", "周期"), ("H00819", "有色金属", "周期"))
DATES = ("20261117", "20261118")


def csi_result(code, *, values=(100.0, 101.0), name="CSI Total Return Index", raw=None):
    raw = raw if raw is not None else f"{code}:{values}".encode()
    return FetchResult(
        [{"tradeDate": day, "indexCode": code, "closeValue": value,
          "indexNameEnAll": name} for day, value in zip(DATES, values)],
        "CSI official HTTP", "CSI", {}, raw_bytes=raw,
        source_url="https://www.csindex.com.cn/csindex-home/perf/index-perf")


def test_industry_failure_keeps_other_series_and_audits_each(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO)
    database = tmp_path / "market.db"
    def fetch(code, *_):
        if code == "H00819":
            raise TimeoutError("secret endpoint")
        return csi_result(code)
    rows = industry.sync(database, start="20261117", end="20261118",
                         fetcher=fetch, calendar_fetcher=lambda *_: DATES)
    assert {row["code"]: row["state"] for row in rows} == {
        "H20596": "SUCCESS", "H00819": "FAILED"}
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT DISTINCT index_code FROM industry_total_return_prices").fetchall() == [("H20596",)]
        audit = db.execute("SELECT index_code,state,reason_code,raw_sha256 FROM industry_total_return_attempts ORDER BY index_code").fetchall()
    assert audit[0][:3] == ("H00819", "FAILED", "UPSTREAM_TIMEOUT")
    assert audit[1][0:2] == ("H20596", "SUCCESS") and audit[1][3]
    assert b"secret endpoint" not in database.read_bytes()


def test_industry_revision_keeps_old_new_values_and_source_batches(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    values = [100.0, 101.0]
    def fetch(code, *_):
        return csi_result(code, values=tuple(values))
    first = industry.sync(database, start="20261117", end="20261118",
                          fetcher=fetch, calendar_fetcher=lambda *_: DATES)
    values[1] = 101.5
    second = industry.sync(database, start="20261117", end="20261118",
                           fetcher=fetch, calendar_fetcher=lambda *_: DATES)
    third = industry.sync(database, start="20261117", end="20261118",
                          fetcher=fetch, calendar_fetcher=lambda *_: DATES)
    assert [row[0]["state"] for row in (first, second, third)] == ["SUCCESS", "SUCCESS", "NO_NEW_DATA"]
    with sqlite3.connect(database) as db:
        revision = db.execute("SELECT old_value,new_value,old_batch_id,new_batch_id FROM industry_total_return_revisions").fetchone()
        assert revision[0:2] == (101.0, 101.5)
        assert revision[2] != revision[3]
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_revisions").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 2


def test_industry_empty_official_response_on_nontrading_day_is_no_new_data(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    industry.sync(database, start="20261117", end="20261118",
                  fetcher=lambda code, *_: csi_result(code),
                  calendar_fetcher=lambda *_: DATES)
    empty = FetchResult([], "CSI official HTTP", "CSI", {}, raw_bytes=b"",
                        source_url="https://www.csindex.com.cn/csindex-home/perf/index-perf")
    rows = industry.sync(database, start="20261117", end="20261119",
                         fetcher=lambda *_: empty, calendar_fetcher=lambda *_: DATES)
    assert rows[0]["state"] == "NO_NEW_DATA"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_batches").fetchone()[0] == 1
        assert db.execute("SELECT state FROM industry_total_return_attempts ORDER BY rowid DESC LIMIT 1").fetchone()[0] == "NO_NEW_DATA"


def test_industry_empty_unidentified_response_is_not_confirmed_no_new_data(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    industry.sync(database, start="20261117", end="20261118",
                  fetcher=lambda code, *_: csi_result(code), calendar_fetcher=lambda *_: DATES)
    empty = FetchResult([], "Unknown", "Unknown", {}, raw_bytes=b"",
                        source_url="https://example.invalid/")
    rows = industry.sync(database, start="20261117", end="20261119",
                         fetcher=lambda *_: empty, calendar_fetcher=lambda *_: DATES)
    assert rows[0]["state"] == "PENDING_VERIFICATION"


def test_industry_invalid_basis_is_pending_and_does_not_publish(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    rows = industry.sync(database, start="20261117", end="20261118",
                         fetcher=lambda code, *_: csi_result(code, name="Price Index"),
                         calendar_fetcher=lambda *_: DATES)
    assert rows[0]["state"] == "PENDING_VERIFICATION"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 0
        raw, digest = db.execute("SELECT raw_payload,raw_sha256 FROM industry_total_return_attempts").fetchone()
        assert hashlib.sha256(raw).hexdigest() == digest


def test_industry_diagnostic_retains_previous_validity_after_rejected_update(tmp_path, monkeypatch):
    from scripts.storage_audit import dataset_health
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    industry.sync(database, start="20261117", end="20261118",
                  fetcher=lambda code, *_: csi_result(code), calendar_fetcher=lambda *_: DATES)
    industry.sync(database, start="20261117", end="20261118",
                  fetcher=lambda code, *_: csi_result(code, name="Price Index"),
                  calendar_fetcher=lambda *_: DATES)
    health = dataset_health(database, tmp_path)["industry_total_return"][0]
    assert health["latest_date"] == "20261118"
    assert health["latest_attempt"] == "PENDING_VERIFICATION"
    assert health["current_validity"] == "PREVIOUS_VALID_WITH_FAILED_UPDATE"
    assert health["last_failure_reason"] == "RETURN_TYPE_UNCONFIRMED"


def test_industry_hash_mismatch_is_pending_and_does_not_publish(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    original = csi_result("H20596")
    candidate = SimpleNamespace(**original.__dict__, raw_sha256="0" * 64)
    rows = industry.sync(database, start="20261117", end="20261118",
                         fetcher=lambda *_: candidate, calendar_fetcher=lambda *_: DATES)
    assert rows[0]["state"] == "PENDING_VERIFICATION"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 0


def test_industry_failed_provider_envelope_cannot_publish_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    candidate = replace(csi_result("H20596"), status="failed")
    rows = industry.sync(database, start="20261117", end="20261118",
                         fetcher=lambda *_: candidate, calendar_fetcher=lambda *_: DATES)
    assert rows[0]["state"] == "PENDING_VERIFICATION"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 0


def test_industry_changed_response_structure_is_audited(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    rows = industry.sync(database, start="20261117", end="20261118",
                         fetcher=lambda *_: SimpleNamespace(provider="CSI official HTTP", upstream="CSI"),
                         calendar_fetcher=lambda *_: DATES)
    assert rows[0]["state"] == "PENDING_VERIFICATION"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT state,reason_code FROM industry_total_return_attempts").fetchone() == (
            "PENDING_VERIFICATION", "VALIDATION_FAILED")


@pytest.mark.parametrize("candidate,reason", [
    (FetchResult([{"tradeDate": "20261117", "indexCode": "H00819", "closeValue": 100,
                   "indexNameEnAll": "CSI Total Return Index"}],
                 "CSI official HTTP", "CSI", {}, raw_bytes=b"wrong-code",
                 source_url="https://www.csindex.com.cn/"), "IDENTITY_MISMATCH"),
    (FetchResult([{"tradeDate": "20261117", "indexCode": "H20596", "closeValue": 100,
                   "indexNameEnAll": "CSI Total Return Index"}],
                 "CSI official HTTP", "CSI", {}, raw_bytes=b"missing-day",
                 source_url="https://www.csindex.com.cn/"), "CALENDAR_CONFLICT"),
])
def test_industry_identity_or_calendar_conflict_stays_candidate(tmp_path, monkeypatch, candidate, reason):
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    database = tmp_path / "market.db"
    rows = industry.sync(database, start="20261117", end="20261118",
                         fetcher=lambda *_: candidate, calendar_fetcher=lambda *_: DATES)
    assert rows[0]["state"] == "PENDING_VERIFICATION"
    assert rows[0]["reasonCode"] == reason
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 0


def test_industry_sqlite_failure_is_local_to_one_series(tmp_path, monkeypatch):
    monkeypatch.setattr(industry, "INDICES", TWO)
    database = tmp_path / "market.db"
    with sqlite3.connect(database) as db:
        db.executescript(industry.SCHEMA)
        db.execute("""CREATE TRIGGER block_coal BEFORE INSERT ON industry_total_return_prices
            WHEN NEW.index_code='H20596' BEGIN SELECT RAISE(ABORT, 'blocked'); END""")
    rows = industry.sync(database, start="20261117", end="20261118",
                         fetcher=lambda code, *_: csi_result(code),
                         calendar_fetcher=lambda *_: DATES)
    assert {row["code"]: row["state"] for row in rows} == {
        "H20596": "FAILED", "H00819": "SUCCESS"}
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT DISTINCT index_code FROM industry_total_return_prices").fetchall() == [("H00819",)]
        assert db.execute("SELECT reason_code FROM industry_total_return_attempts WHERE index_code='H20596'").fetchone()[0] == "DATABASE_ERROR"


def test_industry_forced_process_exit_then_retry_preserves_first_commit(tmp_path, monkeypatch):
    database = tmp_path / "market.db"
    child = r'''
import os, sys
from pathlib import Path
from scripts import industry_total_return_sync as industry
from scripts.fetch_data import FetchResult
industry.INDICES = (("H20596","coal","cycle"),("H00819","metal","cycle"))
def fetch(code, *_):
    if code == "H00819": os._exit(23)
    return FetchResult([{"tradeDate":d,"indexCode":code,"closeValue":100+i,
        "indexNameEnAll":"CSI Total Return Index"} for i,d in enumerate(("20261117","20261118"))],
        "CSI official HTTP","CSI",{},raw_bytes=code.encode(),source_url="https://www.csindex.com.cn/")
industry.sync(Path(sys.argv[1]),start="20261117",end="20261118",fetcher=fetch,
              calendar_fetcher=lambda *_:("20261117","20261118"))
'''
    process = subprocess.run([sys.executable, "-c", child, str(database)],
                             cwd=str(Path(__file__).resolve().parents[1]), capture_output=True, text=True)
    assert process.returncode == 23, process.stderr
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 2
    monkeypatch.setattr(industry, "INDICES", TWO)
    rows = industry.sync(database, start="20261117", end="20261118",
                         fetcher=lambda code, *_: csi_result(code, values=(100, 101), raw=code.encode()),
                         calendar_fetcher=lambda *_: DATES)
    assert [row["state"] for row in rows] == ["NO_NEW_DATA", "SUCCESS"]
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_prices").fetchone()[0] == 4
        assert db.execute("SELECT COUNT(*) FROM industry_total_return_revisions").fetchone()[0] == 0


def wind_database(tmp_path):
    path = tmp_path / "wind.db"
    with sqlite3.connect(path) as db:
        db.executescript(WIND_SCHEMA)
        db.execute("INSERT INTO wind_index_daily_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
                   ("881001.WI", "2026-11-17", "100", "100", "101", "99", "1", "1", "2026-11-17", "old"))
    return path


def wind_response(*, old_close="100", fields=None, tool="get_index_kline"):
    fields = fields or ["TIME", "OPEN", "MATCH", "HIGH", "LOW", "TURNOVER", "VOLUME"]
    records = [
        {"TIME": "2026-11-17", "OPEN": "100", "MATCH": old_close, "HIGH": "101", "LOW": "99", "TURNOVER": "1", "VOLUME": "1"},
        {"TIME": "2026-11-18", "OPEN": "101", "MATCH": "101", "HIGH": "102", "LOW": "100", "TURNOVER": "2", "VOLUME": "2"},
    ]
    payload = {"data": {"columns": [{"name": name} for name in fields],
                        "rows": [[record[name] for name in fields] for record in records]}}
    return json.dumps({"cli_meta": {"server_type": "index_data", "tool_name": tool},
                       "content": [{"text": json.dumps(payload)}], "isError": False}).encode()


def test_wind_revision_candidate_is_audited_without_overwrite(tmp_path):
    database = wind_database(tmp_path)
    raw = wind_response(old_close="100.5")
    with pytest.raises(ValueError, match="historical revision"):
        wind.incremental_update(database, {"2026-11-17", "2026-11-18"}, "2026-11-18", raw_response=raw)
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT close_value FROM wind_index_daily_prices WHERE trade_date='2026-11-17'").fetchone()[0] == "100"
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 1
        old, new, digest = db.execute("SELECT old_close,new_close,raw_sha256 FROM wind_index_revisions").fetchone()
        assert (old, new, digest) == ("100", "100.5", hashlib.sha256(raw).hexdigest())
        assert db.execute("SELECT state,reason_code FROM wind_index_update_attempts").fetchone() == (
            "PENDING_VERIFICATION", "HISTORICAL_REVISION")


def test_wind_timeout_is_audited_and_previous_price_survives(tmp_path, monkeypatch):
    database = wind_database(tmp_path)
    monkeypatch.setattr(wind, "_fetch_wind", lambda *_: (_ for _ in ()).throw(TimeoutError("private token")))
    with pytest.raises(TimeoutError):
        wind.incremental_update(database, {"2026-11-17", "2026-11-18"}, "2026-11-18",
                                skill_dir=tmp_path)
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT state,reason_code FROM wind_index_update_attempts").fetchone() == (
            "FAILED", "UPSTREAM_TIMEOUT")
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 1
    assert b"private token" not in database.read_bytes()


def test_wind_wrong_tool_is_pending_and_no_price_is_committed(tmp_path):
    database = wind_database(tmp_path)
    with pytest.raises(ValueError, match="Unexpected Wind"):
        wind.incremental_update(database, {"2026-11-17", "2026-11-18"}, "2026-11-18",
                                raw_response=wind_response(tool="wrong_tool"))
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT state,reason_code FROM wind_index_update_attempts").fetchone() == (
            "PENDING_VERIFICATION", "IDENTITY_MISMATCH")


def test_wind_missing_trading_date_is_audited_with_raw_candidate(tmp_path):
    database = wind_database(tmp_path)
    raw = json.loads(wind_response())
    payload = json.loads(raw["content"][0]["text"])
    payload["data"]["rows"] = payload["data"]["rows"][:1]
    raw["content"][0]["text"] = json.dumps(payload)
    encoded = json.dumps(raw).encode()
    with pytest.raises(ValueError, match="Missing Wind trading dates"):
        wind.incremental_update(database, {"2026-11-17", "2026-11-18"}, "2026-11-18",
                                raw_response=encoded)
    with sqlite3.connect(database) as db:
        state, reason, candidate = db.execute(
            "SELECT state,reason_code,raw_response FROM wind_index_update_attempts").fetchone()
        assert (state, reason, candidate) == ("PENDING_VERIFICATION", "TRADING_DATE_MISSING", encoded)
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 1


def test_wind_no_new_trading_date_has_durable_no_new_data_state(tmp_path):
    database = wind_database(tmp_path)
    result = wind.incremental_update(database, {"2026-11-17"}, "2026-11-18")
    assert result["status"] == "UNCHANGED"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT state,reason_code FROM wind_index_update_attempts").fetchone() == (
            "NO_NEW_DATA", None)
        assert db.execute("SELECT COUNT(*) FROM wind_index_kline_batches").fetchone()[0] == 0


def test_wind_database_commit_failure_keeps_old_price_and_audits_failure(tmp_path):
    database = wind_database(tmp_path)
    with sqlite3.connect(database) as db:
        db.execute("""CREATE TRIGGER block_new_wind BEFORE INSERT ON wind_index_daily_prices
            WHEN NEW.trade_date='2026-11-18' BEGIN SELECT RAISE(ABORT, 'blocked'); END""")
    with pytest.raises(sqlite3.Error):
        wind.incremental_update(database, {"2026-11-17", "2026-11-18"}, "2026-11-18",
                                raw_response=wind_response())
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 1
        assert db.execute("SELECT state,reason_code FROM wind_index_update_attempts").fetchone() == (
            "FAILED", "DATABASE_ERROR")


def test_dataset_diagnostic_is_read_only_and_distinguishes_evidence(tmp_path, monkeypatch):
    from scripts.storage_audit import dataset_health
    from scripts.fund_flow.db import init_fund_flow_schema, seed_default_fund_master
    database = wind_database(tmp_path)
    monkeypatch.setattr(industry, "INDICES", TWO[:1])
    industry.sync(database, start="20261117", end="20261118",
                  fetcher=lambda code, *_: csi_result(code),
                  calendar_fetcher=lambda *_: DATES)
    init_fund_flow_schema(database)
    seed_default_fund_master(database)
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    report = dataset_health(database, tmp_path)
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before
    coal = next(row for row in report["industry_total_return"] if row["instrument_id"] == "INDEX:CSI:H20596")
    assert coal["latest_date"] == "20261118"
    assert coal["latest_attempt"] == "SUCCESS"
    assert coal["raw_evidence"] == "HASH_VERIFIED"
    assert coal["freshness"] == "NOT_ASSESSED"
    assert report["wind_all_a"]["instrument_id"] == "INDEX:WIND:881001.WI"
    assert report["wind_all_a"]["dataset_id"] == "wind_alla_daily_close"
    assert report["wind_all_a"]["provider_id"] == "wind_mcp_index_kline"
    assert report["wind_all_a"]["return_basis_evidence"] == "UNCONFIRMED_IN_RESPONSE"
    assert len(report["etf_shares"]) == 6
    assert {row["instrument_id"] for row in report["etf_shares"]} == {
        "ETF:SH:510300", "ETF:SH:510310", "ETF:SH:510320",
        "ETF:SH:510330", "ETF:SH:510350", "ETF:SZ:159919"}
    assert all(row["raw_evidence"] == "INCOMPLETE" for row in report["etf_shares"])


def test_dataset_diagnostic_reports_nonfinite_wind_price_without_crashing(tmp_path):
    from scripts.storage_audit import dataset_health
    database = wind_database(tmp_path)
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO wind_index_daily_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
                   ("881001.WI", "2026-11-18", "100", "NaN", "101", "99", "1", "1", "2026-11-18", "bad"))
    report = dataset_health(database, tmp_path)
    assert report["wind_all_a"]["invalid_value_count"] == 1
    assert report["wind_all_a"]["current_validity"] == "PENDING_VERIFICATION"
