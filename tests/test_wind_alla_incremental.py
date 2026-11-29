import json
import sqlite3

import pytest

from scripts.import_wind_alla import SCHEMA
from scripts.wind_alla_incremental import incremental_update, verify_calendar


def test_wind_request_explicitly_covers_the_requested_days(tmp_path,monkeypatch):
    from scripts import wind_alla_incremental as wind
    from types import SimpleNamespace
    (tmp_path/'scripts').mkdir()
    def run(_args,**_kwargs):
        request=json.loads(next((tmp_path/'scripts').glob('request-*.json')).read_text())
        assert request['count']==3
        return SimpleNamespace(stdout=b'{}')
    monkeypatch.setattr(wind.subprocess,'run',run)
    wind._fetch_wind('2026-11-21','2026-11-23',tmp_path)


def _database(tmp_path):
    path = tmp_path / "market.db"
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)
        db.execute(
            "INSERT INTO wind_index_daily_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("881001.WI", "2026-11-16", "5508.75", "5436.62", "5508.75", "5410.55",
             "1494156780400", "98688349800", "2026-11-16T00:00:00+08:00", "old-batch"),
        )
    return path


def _response(old_close="5436.62", include_next=False):
    names = ["TIME", "OPEN", "MATCH", "HIGH", "LOW", "TURNOVER", "VOLUME"]
    data = {"data": {"columns": [{"name": name} for name in names], "rows": [
        ["2026-11-16T00:00:00+08:00", "5508.75", old_close, "5508.75", "5410.55", "1494156780400", "98688349800"],
        ["2026-11-17T00:00:00+08:00", "5404.52", "5402.30", "5467.01", "5367.02", "1467516841800", "98707169400"],
    ]}}
    if include_next:
        data["data"]["rows"].append(
            ["2026-11-18T00:00:00+08:00", "5400.00", "5410.00", "5420.00", "5390.00", "100", "100"]
        )
    return json.dumps({"cli_meta": {"server_type": "index_data", "tool_name": "get_index_kline"},
                       "content": [{"text": json.dumps(data)}], "isError": False}).encode()


def test_calendar_mark_pass_and_gap(tmp_path):
    path = _database(tmp_path)
    with sqlite3.connect(path) as db:
        passed = verify_calendar(db, {"2026-11-16"}, "2026-11-16")
        assert passed["status"] == "PASS"
        assert db.execute("SELECT verification_status FROM wind_index_daily_prices").fetchone()[0] == "PASS"
        failed = verify_calendar(db, {"2026-11-16", "2026-11-17"}, "2026-11-17")
        assert failed["status"] == "FAIL"
        assert failed["missing_dates"] == ["2026-11-17"]


def test_new_dates_only_repair_preserves_confirmed_history(tmp_path):
    path = _database(tmp_path)
    raw=json.loads(_response())
    payload=json.loads(raw['content'][0]['text'])
    payload['data']['rows']=payload['data']['rows'][1:]
    raw['content'][0]['text']=json.dumps(payload)
    result=incremental_update(path,{'2026-11-16','2026-11-17'},'2026-11-17',
                              raw_response=json.dumps(raw).encode(),new_dates_only=True)
    assert result['status']=='PASS' and result['inserted_rows']==1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT close_value FROM wind_index_daily_prices WHERE trade_date='2026-11-16'").fetchone()[0]=='5436.62'
        request=json.loads(db.execute('SELECT request_json FROM wind_index_kline_batches').fetchone()[0])
        assert request['begin_date']=='2026-11-17'


def test_new_dates_only_repair_rejects_unrequested_historical_rows(tmp_path):
    path=_database(tmp_path)
    with pytest.raises(ValueError,match='Invalid or duplicate Wind trading date'):
        incremental_update(path,{'2026-11-16','2026-11-17'},'2026-11-17',
                           raw_response=_response(old_close='5437'),new_dates_only=True)
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT COUNT(*) FROM wind_index_daily_prices').fetchone()[0]==1


def test_calendar_verifies_backfilled_history_and_nontrading_end(tmp_path):
    path = _database(tmp_path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO wind_index_daily_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
                   ('881001.WI','2012-12-31','100','100','100','100','0','0','2012-12-31','old'))
        calendar = {'2012-12-31','2026-11-16'}
        result = verify_calendar(db, calendar, '2026-11-16')
        assert result['status'] == 'PASS'
        again = verify_calendar(db, calendar, '2026-11-17')
        assert again['check_id'] == result['check_id']
        assert db.execute('SELECT start_date,end_date FROM wind_index_calendar_checks').fetchone() == ('2012-12-31','2026-11-17')
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices WHERE calendar_check_id=?", (result['check_id'],)).fetchone()[0] == 2


def test_incremental_idempotent_and_revision_blocked(tmp_path):
    path = _database(tmp_path)
    calendar = {"2026-11-16", "2026-11-17"}
    result = incremental_update(path, calendar, "2026-11-17", raw_response=_response())
    assert result["status"] == "PASS" and result["inserted_rows"] == 1
    again = incremental_update(path, calendar, "2026-11-17", raw_response=_response())
    assert again["status"] == "UNCHANGED" and again["inserted_rows"] == 0
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM wind_index_calendar_checks").fetchone()[0] == 1
    with pytest.raises(ValueError, match="historical revision"):
        incremental_update(path, calendar | {"2026-11-18"}, "2026-11-18", raw_response=_response("5436.72", True))
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 2


def _november_update(tmp_path, old_close="5194.02", revised_close="5195.30"):
    path = tmp_path / "market.db"
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)
        db.execute(
            "INSERT INTO wind_index_daily_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("881001.WI", "2026-11-20", "5249.93", old_close, "5257.87", "5186.88",
             "1431114801200", "107678042600", "2026-11-20T00:00:00+08:00", "original-batch"),
        )
    names = ["TIME", "OPEN", "MATCH", "HIGH", "LOW", "TURNOVER", "VOLUME"]
    rows = [
        ["2026-11-20T00:00:00+08:00", "5250.23", revised_close, "5258.13", "5187.55",
         "1431114801300", "107678042600"],
        ["2026-11-23T00:00:00+08:00", "5140.68", "5269.36", "5284.67", "5106.27",
         "1563961807400", "112572773900"],
    ]
    payload = {"data": {"columns": [{"name": name} for name in names], "rows": rows}}
    raw = json.dumps({"cli_meta": {"server_type": "index_data", "tool_name": "get_index_kline"},
                      "content": [{"text": json.dumps(payload)}], "isError": False}).encode()
    return path, raw


def test_known_rejected_november_revision_does_not_block_new_date(tmp_path):
    path, raw = _november_update(tmp_path)
    result = incremental_update(path, {"2026-11-20", "2026-11-23"}, "2026-11-23",
                                raw_response=raw)
    assert result["status"] == "PASS"
    assert result["inserted_rows"] == 1
    assert result["ignored_historical_revision_dates"] == ["2026-11-20"]
    with sqlite3.connect(path) as db:
        original = db.execute(
            "SELECT open_value,close_value,high_value,low_value,turnover,volume,batch_id "
            "FROM wind_index_daily_prices WHERE trade_date='2026-11-20'"
        ).fetchone()
        assert original == ("5249.93", "5194.02", "5257.87", "5186.88",
                            "1431114801200", "107678042600", "original-batch")
        assert db.execute("SELECT close_value FROM wind_index_daily_prices WHERE trade_date='2026-11-23'").fetchone()[0] == "5269.36"
        assert db.execute(
            "SELECT old_close,new_close,old_batch_id FROM wind_index_revisions "
            "WHERE trade_date='2026-11-20'"
        ).fetchone() == ("5194.02", "5195.30", "original-batch")


@pytest.mark.parametrize("old_close,revised_close", [
    ("5194.02", "5195.31"),
    ("5194.03", "5195.30"),
])
def test_november_exception_does_not_allow_other_revisions(tmp_path, old_close, revised_close):
    path, raw = _november_update(tmp_path, old_close, revised_close)
    with pytest.raises(ValueError, match="historical revision"):
        incremental_update(path, {"2026-11-20", "2026-11-23"}, "2026-11-23",
                           raw_response=raw)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 1


def test_tolerated_high_and_low_with_november_exception(tmp_path):
    path, raw = _november_update(tmp_path)
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO wind_index_daily_prices VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("881001.WI", "2026-11-23", "5140.68", "5269.36", "5284.58", "5106.26",
             "1563961807400", "112572773900", "2026-11-23T00:00:00+08:00", "next-batch"),
        )
    envelope = json.loads(raw)
    payload = json.loads(envelope["content"][0]["text"])
    payload["data"]["rows"].append(
        ["2026-11-24T00:00:00+08:00", "5260", "5270.36", "5280", "5250", "100", "100"]
    )
    envelope["content"][0]["text"] = json.dumps(payload)
    result = incremental_update(path, {"2026-11-20", "2026-11-23", "2026-11-24"},
                                "2026-11-24", raw_response=json.dumps(envelope).encode())
    assert result["status"] == "PASS" and result["inserted_rows"] == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT high_value,low_value FROM wind_index_daily_prices WHERE trade_date='2026-11-23'").fetchone() == ("5284.58", "5106.26")


def test_incremental_rejects_missing_or_nontrading_date(tmp_path):
    path = _database(tmp_path)
    raw = json.loads(_response())
    payload = json.loads(raw["content"][0]["text"])
    payload["data"]["rows"].pop()
    raw["content"][0]["text"] = json.dumps(payload)
    with pytest.raises(ValueError, match="Missing Wind trading dates"):
        incremental_update(path, {"2026-11-16", "2026-11-17"}, "2026-11-17",
                           raw_response=json.dumps(raw).encode())
    payload["data"]["rows"].append(
        ["2026-11-14T00:00:00+08:00", "1", "1", "1", "1", "1", "1"]
    )
    raw["content"][0]["text"] = json.dumps(payload)
    with pytest.raises(ValueError, match="Invalid or duplicate Wind trading date"):
        incremental_update(path, {"2026-11-16", "2026-11-17"}, "2026-11-17",
                           raw_response=json.dumps(raw).encode())
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 1


def test_incremental_publishes_contiguous_prefix_when_latest_trade_day_is_unavailable(tmp_path):
    path = _database(tmp_path)
    calendar = {"2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19"}
    result = incremental_update(path, calendar, "2026-11-19", raw_response=_response(include_next=True))
    assert result["status"] == "PARTIAL"
    assert result["latest_date"] == "2026-11-18"
    assert result["inserted_rows"] == 2
    assert result["missing_dates"] == ["2026-11-19"]
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT MAX(trade_date) FROM wind_index_daily_prices").fetchone()[0] == "2026-11-18"
        assert db.execute("SELECT state,reason_code,inserted_rows,latest_date FROM wind_index_update_attempts").fetchone() == (
            "PARTIAL_SUCCESS", "UPSTREAM_TRAILING_UNAVAILABLE", 2, "2026-11-18")
        assert db.execute("SELECT end_date,status FROM wind_index_calendar_checks").fetchone() == (
            "2026-11-18", "PASS")
    with pytest.raises(ValueError, match="Missing Wind trading dates"):
        incremental_update(path, calendar, "2026-11-19", raw_response=_response(include_next=True))


def test_incremental_does_not_publish_across_internal_gap(tmp_path):
    path = _database(tmp_path)
    raw = json.loads(_response(include_next=True))
    payload = json.loads(raw["content"][0]["text"])
    payload["data"]["rows"].pop(1)  # 17 missing while 18 is present
    raw["content"][0]["text"] = json.dumps(payload)
    with pytest.raises(ValueError, match="Missing Wind trading dates"):
        incremental_update(path, {"2026-11-16", "2026-11-17", "2026-11-18"},
                           "2026-11-18", raw_response=json.dumps(raw).encode())
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM wind_index_daily_prices").fetchone()[0] == 1
