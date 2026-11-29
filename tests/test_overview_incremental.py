from datetime import date
from pathlib import Path

from scripts.overview_incremental import run_extras


def test_incomplete_target_universe_keeps_prior_rs_date_and_reports_partial(tmp_path):
    from test_industry_strength_release import populated
    from scripts.sw2021 import INDUSTRIES

    path, days = populated(tmp_path, pending_last=True)
    target = days[-1]
    rows = run_extras(path, target.replace('-', ''), include_flow=False,
        sw_codes=(next(iter(INDUSTRIES)),), sw_start=lambda *_: date.fromisoformat(target),
        sw_collect=lambda *_a, **_k: {'status':'COMPLETED','inserted':0,'revised':0},
        sw_wind_sync=lambda *_a, **_k: {'state':'NO_NEW_ROWS'})
    admission = next(row for row in rows if row['dataset_id']=='sw2021_admission')
    strength = next(row for row in rows if row['dataset_id']=='industry_strength')
    assert admission['state']=='PARTIAL' and admission['reason_code']=='CURRENT_SW_DATA_MISSING'
    assert strength['state']=='PARTIAL' and strength['reason_code']=='INCOMPLETE_SW_UNIVERSE'
    assert strength['latest_date']==days[-2]


def test_overview_update_does_not_recompute_legacy_rs_without_sw_input(tmp_path, monkeypatch):
    from scripts import industry_strength

    monkeypatch.setattr(industry_strength, 'refresh', lambda _database: (_ for _ in ()).throw(AssertionError('legacy refresh')))
    rows = run_extras(tmp_path / 'market.db', '20261120', sw_codes=(),
                      flow_update=lambda: {'inserted': 0, 'updated': 0,
                                           'providerStatus': [{'status': 'success'}], 'warnings': []})
    rs = next(row for row in rows if row['dataset_id'] == 'industry_strength')
    assert rs['state'] == 'SKIPPED'
    assert rs['reason_code'] == 'NO_SW_UPDATE'


def test_default_sw_update_materializes_admission_without_touching_legacy(tmp_path,monkeypatch):
    from scripts import industry_strength
    monkeypatch.setattr(industry_strength,'refresh',lambda *_: (_ for _ in ()).throw(AssertionError('legacy refresh')))
    rows=run_extras(tmp_path/'market.db','20261120',sw_codes=('801010',),
                    flow_update=lambda: {'inserted':0,'updated':0,'providerStatus':[{'status':'success'}],'warnings':[]},
                    sw_start=lambda *_: date(2026,11,19),
                    sw_collect=lambda *_a,**_k: {'status':'COMPLETED','inserted':0,'revised':0},
                    sw_verify=lambda *_: {'status_counts':{'VERIFIED':1}})
    states={row['dataset_id']:row['state'] for row in rows}
    assert states['sw2021_admission']=='SKIPPED'
    assert states['industry_strength']=='SKIPPED'


def test_overview_extras_reports_fund_flow_and_each_sw_code_without_dividends(tmp_path):
    calls = []
    def flow():
        calls.append("flow")
        return {"inserted": 2, "updated": 1, "latestTradeDate": "2026-11-20",
                "providerStatus": [{"status": "success"}], "warnings": []}
    def collect(code, db, start, end):
        calls.append(code)
        return {"code": code, "status": "COMPLETED", "inserted": 1, "revised": 0}
    def verify(code, db):
        return {"code": code, "status_counts": {"VERIFIED": 1}}
    rows = run_extras(tmp_path / "test.db", "20261120", flow_update=flow,
                      sw_codes=("801010", "801030"), sw_start=lambda *_: date(2026, 11, 19),
                      sw_collect=collect, sw_verify=verify, strength_refresh=lambda *_: 2)
    assert calls == ["flow", "801010", "801030"]
    assert {row["dataset_id"] for row in rows} == {"etf_shares_flow", "sw2021:801010", "sw2021:801030", "industry_strength"}
    assert all(row["state"] == "PUBLISHED" for row in rows)


def test_overview_extras_keeps_partial_and_unverified_sources_visible(tmp_path):
    def collect(code, *_, **_kwargs):
        if code == "801030":
            raise TimeoutError("source down")
        return {"code": code, "status": "COMPLETED", "inserted": 1, "revised": 0}
    rows = run_extras(tmp_path / "test.db", "20261120",
                      flow_update=lambda: {"inserted": 0, "updated": 0, "latestTradeDate": None,
                                           "providerStatus": [{"status": "failed"}], "warnings": ["failed"]},
                      sw_codes=("801010", "801030"), sw_start=lambda *_: date(2026, 11, 19),
                      sw_collect=collect, sw_verify=lambda *_: {"status": "WIND_UNAVAILABLE"},
                      strength_refresh=lambda *_: 0)
    states = {row["dataset_id"]: row["state"] for row in rows}
    assert states["etf_shares_flow"] == "FAILED"
    assert states["sw2021:801010"] == "PARTIAL"
    assert states["sw2021:801030"] == "FAILED"
    assert states["industry_strength"] == "NO_NEW_ROWS"


def test_empty_fund_flow_provider_result_is_not_reported_as_success(tmp_path):
    rows = run_extras(tmp_path / "test.db", "20261120",
                      flow_update=lambda: {"inserted": 0, "updated": 0, "providerStatus": [], "warnings": []},
                      sw_codes=(), strength_refresh=lambda *_: 0)
    assert rows[0]["state"] == "FAILED"
    assert rows[0]["publication_status"] == "WITHHELD"


def test_fund_flow_partial_commit_is_reported_as_partial_publication(tmp_path):
    rows = run_extras(tmp_path / "test.db", "20261120",
                      flow_update=lambda: {"inserted": 1, "updated": 0,
                                           "providerStatus": [{"status": "success"}, {"status": "failed"}],
                                           "warnings": ["one source failed"]},
                      sw_codes=(), strength_refresh=lambda *_: 0)
    assert rows[0]["state"] == "PARTIAL"
    assert rows[0]["publication_status"] == "PARTIAL"


def test_first_sw_update_initializes_schema_before_incremental_start(tmp_path):
    seen = []
    rows = run_extras(tmp_path / "new.db", "20261120",
                      flow_update=lambda: {"inserted": 0, "updated": 0,
                                           "providerStatus": [{"status": "success"}], "warnings": []},
                      sw_codes=("801010",),
                      sw_collect=lambda _code, _db, *, start, end: (
                          seen.append((start, end)) or {"status": "COMPLETED", "inserted": 0, "revised": 0}),
                      sw_verify=lambda *_: {"status": "WIND_UNAVAILABLE"},
                      strength_refresh=lambda *_: 0)
    assert seen and seen[0][0].year <= 2026
    assert rows[1]["state"] == "PARTIAL"


def test_overview_button_queues_durable_incremental_job_without_dividend(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    from scripts.jobs import get_job

    seen = []
    monkeypatch.setattr(server, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(server, "_run_update_job", lambda task_id, extras=False: seen.append((task_id, extras)))
    response = TestClient(server.app).post("/api/jobs/overview-update")
    assert response.status_code == 202
    payload = response.json()
    assert payload["excluded"] == ["dividend_yield"]
    assert seen == [(payload["job_id"], True)]
    assert get_job(tmp_path, payload["job_id"])["trigger"] == "overview"


def test_overview_job_runs_existing_updates_and_extra_datasets_independently(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    from scripts import overview_incremental
    from scripts.jobs import get_job_detail

    monkeypatch.setattr(server, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(server, "DATABASE_PATH", tmp_path / "market.db")
    monkeypatch.setattr(server, "run_daily", lambda **_k: {"through": "20261120", "indexes": {}})
    monkeypatch.setattr(server, "update_dataset", lambda **_k: {
        "snapshot_id": "isolated-snapshot", "publicationStatus": "PUBLISHED",
        "etfLatestTradeDate": "20261120", "indexLatestTradeDate": "20261120"})
    monkeypatch.setattr(server, "run_supplemental", lambda *_a, **_k: [
        {"dataset_id": "industry_total_return", "state": "PUBLISHED"},
        {"dataset_id": "wind_all_a", "state": "SKIPPED", "reason_code": "SKIPPED_MISSING_CREDENTIAL"}])
    monkeypatch.setattr(overview_incremental, "run_extras", lambda *_a, **_k: [
        {"dataset_id": "etf_shares_flow", "state": "PUBLISHED"},
        {"dataset_id": "sw2021:801010", "state": "PARTIAL",
         "reason_code": "PENDING_WIND_VERIFICATION"},
        {"dataset_id": "industry_strength", "state": "PUBLISHED", "records_added": 31}])
    response = TestClient(server.app).post("/api/jobs/overview-update")
    assert response.status_code == 202
    detail = get_job_detail(tmp_path, response.json()["job_id"])
    assert detail["state"] == "PARTIAL"
    assert {row["dataset_id"] for row in detail["datasets"]} >= {
        "etf_prices", "index_prices", "industry_total_return", "wind_all_a",
        "etf_shares_flow", "sw2021:801010", "industry_strength"}
    assert all("dividend" not in row["dataset_id"] for row in detail["datasets"])


def test_overview_update_does_not_join_a_market_only_job(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    from scripts.jobs import claim_job

    monkeypatch.setattr(server, "DATA_ROOT", tmp_path)
    claim_job(tmp_path, "all_prices", date.today().isoformat(), "manual", reuse_success=False)
    response = TestClient(server.app).post("/api/jobs/overview-update")
    assert response.status_code == 409


def test_market_failure_preserves_independent_update_and_reports_partial(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    from scripts import overview_incremental
    from scripts.jobs import get_job_detail

    monkeypatch.setattr(server, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(server, "DATABASE_PATH", tmp_path / "market.db")
    monkeypatch.setattr(server, "run_daily", lambda **_k: {"through": "20261120", "indexes": {}})
    monkeypatch.setattr(server, "update_dataset", lambda **_k: (_ for _ in ()).throw(TimeoutError("market")))
    monkeypatch.setattr(server, "run_supplemental", lambda *_a, **_k: [
        {"dataset_id": "industry_total_return", "state": "PUBLISHED"},
        {"dataset_id": "wind_all_a", "state": "FAILED"}])
    monkeypatch.setattr(overview_incremental, "run_extras", lambda *_a, **_k: [
        {"dataset_id": "etf_shares_flow", "state": "FAILED"}])
    response = TestClient(server.app).post("/api/jobs/overview-update")
    detail = get_job_detail(tmp_path, response.json()["job_id"])
    assert detail["state"] == "PARTIAL"
    rows = {row["dataset_id"]: row["state"] for row in detail["datasets"]}
    assert rows["etf_prices"] == rows["index_prices"] == "FAILED"
    assert rows["industry_total_return"] == "PUBLISHED"
    assert rows["etf_shares_flow"] == "FAILED"


def test_overview_page_exposes_button_and_polls_result():
    html = Path("web/overview.html").read_text(encoding="utf-8")
    js = Path("web/overview.js").read_text(encoding="utf-8")
    assert 'id="overview-update"' in html
    assert 'id="overview-update-status"' in html
    assert "/api/jobs/overview-update" in js
    assert "/details" in js
    assert "股息率已排除" in js
