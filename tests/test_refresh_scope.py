import sqlite3
from scripts.refresh_scope import current_inputs
from scripts.update_orchestration import run_supplemental
from scripts.jobs import claim_job, record_dataset_result


def test_verified_wind_skips_only_matching_trade_day(tmp_path):
    database = tmp_path / "market.db"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE wind_index_daily_prices(wind_code,trade_date,verification_status)")
        db.execute("INSERT INTO wind_index_daily_prices VALUES ('881001.WI','2026-11-24','PASS')")
    job, _ = claim_job(tmp_path, "all_prices", "20261124", "rotation")
    record_dataset_result(tmp_path, job["job_id"], "wind_all_a", "Wind", "PUBLISHED",
                          latest_date="2026-11-24", verification_status="PASS")
    def ready(day):
        return current_inputs(database, tmp_path, day, {"wind_all_a"})[0]
    assert ready("20261124")["wind_all_a"]["fetch_status"] == "SKIPPED"
    assert not ready("20261125")
    with sqlite3.connect(database) as db:
        db.execute("UPDATE wind_index_daily_prices SET verification_status='REVIEW'")
    assert not ready("20261124")


def test_premium_scope_only_calls_premium(tmp_path):
    def unexpected(*args, **kwargs):
        raise AssertionError("unrelated collector was invoked")
    results = run_supplemental(tmp_path / "market.db", "20261124", selected={"nasdaq_premium"},
                               industry_sync=unexpected, wind_sync=unexpected, wind_calendar=unexpected,
                               credential_check=lambda: True, premium_sync=lambda *args, **kwargs: {})
    assert [(r["dataset_id"], r["state"]) for r in results] == [("nasdaq_premium", "NO_NEW_ROWS")]



def test_rotation_route_fetches_only_missing_benchmark(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server
    from scripts import refresh_scope, update_orchestration
    from scripts.jobs import get_job_detail
    day = "20261124"
    db_path = tmp_path / "market.db"
    monkeypatch.setattr(server, "DATABASE_PATH", db_path)
    monkeypatch.setattr(server, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(refresh_scope, "target_date", lambda _: day)
    prior, _ = claim_job(tmp_path, "history", day, "test")
    record_dataset_result(tmp_path, prior["job_id"], "industry_total_return", "Industry",
                          "PUBLISHED", latest_date=day, verification_status="PASS")
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE industry_total_return_prices(index_code, trade_date)")
        db.executemany("INSERT INTO industry_total_return_prices VALUES (?,?)",
                       [(code, day) for code, _, _ in refresh_scope.INDICES])
    def unexpected(*args, **kwargs):
        raise AssertionError("unrelated dataset requested")
    calls = []
    def wind(database, calendar, through, **kwargs):
        calls.append(through)
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE wind_index_daily_prices(wind_code,trade_date,verification_status)")
            db.execute("INSERT INTO wind_index_daily_prices VALUES ('881001.WI',?,'PASS')",(through,))
        return {"status":"PASS", "inserted_rows":1, "latest_date":through}
    monkeypatch.setattr(server, "run_daily", unexpected)
    monkeypatch.setattr(update_orchestration, "sync_industry_total_return", unexpected)
    monkeypatch.setattr(update_orchestration, "incremental_update", wind)
    monkeypatch.setattr(update_orchestration, "get_authorization", lambda: True)
    monkeypatch.setattr(update_orchestration, "_calendar_dates", lambda: {"2026-11-24"})
    client = TestClient(server.app)
    for expected in ("PUBLISHED", "NO_NEW_ROWS"):
        response = client.post("/api/jobs/overview-update?scope=rotation")
        assert response.status_code == 202
        job = get_job_detail(tmp_path, response.json()["job_id"])
        assert job["state"] == "SUCCEEDED"
        rows = {row["dataset_id"]:row for row in job["datasets"]}
        assert set(rows) == {"industry_total_return", "wind_all_a"}
        assert rows["industry_total_return"]["fetch_status"] == "SKIPPED"
        assert rows["wind_all_a"]["state"] == expected
    assert calls == ["2026-11-24"]
