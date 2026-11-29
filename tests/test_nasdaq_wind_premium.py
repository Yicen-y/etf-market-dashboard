import json
import sqlite3
from datetime import date

from scripts import nasdaq_wind_premium as subject


def envelope(code="513100.SH", value=1.25, day="2019-01-02"):
    inner = {"data": {"data": [{"columns": [
        {"name": "Wind代码", "type": "string"},
        {"name": "折溢价率", "type": "number", "unit": "%"},
        {"name": "日期", "type": "date"}],
        "rows": [[code, value, day]]}]}, "error": None}
    return json.dumps({"content": [{"text": json.dumps(inner)}], "isError": False}).encode()


def test_premium_parser_keeps_unknown_basis_and_rejects_wrong_identity():
    state, rows, error = subject.parse(envelope(), "513100.SH", date(2019, 1, 1), date(2019, 3, 31))
    assert (state, rows, error) == ("FETCHED_UNVERIFIED", [("2019-01-02", 1.25)], None)
    assert subject.parse(envelope(code="159513.SZ"), "513100.SH", date(2019, 1, 1), date(2019, 3, 31))[2] == "IDENTITY_MISMATCH"


def test_collector_writes_candidates_and_resumes_without_refetch(tmp_path, monkeypatch):
    calls = []
    def fetch(code, name, begin, finish, skill_dir):
        calls.append(code)
        return envelope()
    monkeypatch.setattr(subject, "UNIVERSE", (("513100.SH", "国泰纳斯达克100ETF", "2013-05-15"),))
    monkeypatch.setattr(subject, "fetch", fetch)
    database = tmp_path / "isolated.db"
    result = subject.collect(database, tmp_path, start=date(2019, 1, 1), end=date(2019, 3, 31), pause=0)
    again = subject.collect(database, tmp_path, start=date(2019, 1, 1), end=date(2019, 3, 31), pause=0)
    assert result["inserted"] == 1 and again["skipped"] == 1 and calls == ["513100.SH"]
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT premium_pct,premium_basis,quality_status FROM nasdaq_wind_premium_candidates").fetchone() == (1.25, "UNKNOWN", "PENDING_BASIS")


def test_collector_only_requests_new_dates_within_current_quarter(tmp_path, monkeypatch):
    calls = []
    def fetch(code, name, begin, finish, skill_dir):
        calls.append((begin, finish))
        return envelope(day=finish.isoformat())
    monkeypatch.setattr(subject, "UNIVERSE", (("513100.SH", "国泰纳斯达克100ETF", "2013-05-15"),))
    monkeypatch.setattr(subject, "fetch", fetch)
    database = tmp_path / "isolated.db"
    subject.collect(database, tmp_path, start=date(2019, 1, 1), end=date(2019, 1, 2), pause=0)
    subject.collect(database, tmp_path, start=date(2019, 1, 1), end=date(2019, 1, 3), pause=0)
    assert calls == [(date(2019, 1, 1), date(2019, 1, 2)),
                     (date(2019, 1, 3), date(2019, 1, 3))]


def test_collector_skips_quarter_covered_by_smaller_successful_windows(tmp_path, monkeypatch):
    calls = []
    def fetch(code, name, begin, finish, skill_dir):
        calls.append((begin, finish))
        return envelope(day=begin.isoformat())
    monkeypatch.setattr(subject, "UNIVERSE", (("513100.SH", "国泰", "2013-05-15"),))
    monkeypatch.setattr(subject, "fetch", fetch)
    database = tmp_path / "isolated.db"
    for begin, finish in ((date(2018, 7, 1), date(2018, 7, 31)),
                          (date(2018, 8, 1), date(2018, 8, 15)),
                          (date(2018, 8, 16), date(2018, 8, 31)),
                          (date(2018, 9, 1), date(2018, 9, 15)),
                          (date(2018, 9, 16), date(2018, 9, 30))):
        assert subject.collect(database, tmp_path, start=begin, end=finish, pause=0)["inserted"] == 1
    calls.clear()
    result = subject.collect(database, tmp_path, start=date(2018, 7, 1),
                             end=date(2018, 9, 30), pause=0)
    assert result["skipped"] == 1 and result["calls"] == 0 and calls == []


def test_collector_retries_only_first_uncovered_gap(tmp_path, monkeypatch):
    calls = []
    def fetch(code, name, begin, finish, skill_dir):
        calls.append((begin, finish))
        return envelope(day=begin.isoformat())
    monkeypatch.setattr(subject, "UNIVERSE", (("513100.SH", "国泰", "2013-05-15"),))
    monkeypatch.setattr(subject, "fetch", fetch)
    database = tmp_path / "isolated.db"
    subject.collect(database, tmp_path, start=date(2018, 7, 1), end=date(2018, 7, 31), pause=0)
    subject.collect(database, tmp_path, start=date(2018, 9, 1), end=date(2018, 9, 30), pause=0)
    calls.clear()
    subject.collect(database, tmp_path, start=date(2018, 7, 1), end=date(2018, 9, 30), pause=0)
    assert calls == [(date(2018, 8, 1), date(2018, 8, 31))]


def test_collector_can_backfill_one_listed_fund_without_fetching_others(tmp_path, monkeypatch):
    calls = []
    def fetch(code, name, begin, finish, skill_dir):
        calls.append((code, begin, finish))
        return envelope(code=code, day=begin.isoformat())
    monkeypatch.setattr(subject, 'UNIVERSE', (
        ('513100.SH', '国泰', '2013-05-15'), ('159941.SZ', '广发', '2015-07-13')))
    monkeypatch.setattr(subject, 'fetch', fetch)
    database = tmp_path / 'isolated.db'
    result = subject.collect(database, tmp_path, start=date(2013, 1, 1),
                             end=date(2013, 6, 30), codes=('513100.SH',), pause=0)
    assert result['inserted'] == 1
    assert calls == [('513100.SH', date(2013, 5, 15), date(2013, 6, 30))]
    with sqlite3.connect(database) as db:
        assert db.execute('SELECT MIN(trade_date) FROM nasdaq_wind_premium_candidates').fetchone()[0] == '2013-05-15'


def test_recent_incremental_window_precedes_early_gap_retry(tmp_path, monkeypatch):
    calls = []
    def fetch(code, name, begin, finish, skill_dir):
        calls.append((code, begin, finish))
        return envelope(code=code, day=begin.isoformat())
    monkeypatch.setattr(subject, 'UNIVERSE', (
        ('513100.SH', '国泰', '2013-05-15'), ('159941.SZ', '广发', '2015-07-13')))
    monkeypatch.setattr(subject, 'fetch', fetch)
    result = subject.collect(tmp_path / 'isolated.db', tmp_path, start=date(2013, 5, 15),
                             end=date(2019, 1, 3), max_calls=2, pause=0)
    assert result['stopped'] == 'MAX_CALLS'
    assert calls == [('513100.SH', date(2019, 1, 1), date(2019, 1, 3)),
                     ('159941.SZ', date(2019, 1, 1), date(2019, 1, 3))]


def test_100_row_response_is_not_accepted_as_complete():
    rows = [["513100.SH", 1.0, "2019-01-02"] for _ in range(100)]
    inner = {"data": {"data": [{"columns": [
        {"name": "Wind代码", "type": "string"},
        {"name": "折溢价率", "type": "number", "unit": "%"},
        {"name": "日期", "type": "date"}], "rows": rows}]}}
    raw = json.dumps({"content": [{"text": json.dumps(inner)}]}).encode()
    assert subject.parse(raw, "513100.SH", date(2019, 1, 1), date(2019, 3, 31))[0] == "FAILED"


def test_parser_ignores_off_exchange_alias_but_rejects_other_fund():
    inner = {"data": {"data": [{"columns": [
        {"name": "Wind代码", "type": "string"},
        {"name": "折溢价率", "type": "number", "unit": "%"},
        {"name": "日期", "type": "date"}],
        "rows": [["513100.SH", 1.25, "2019-01-02"],
                 ["513100.OF", 1.25, "2019-01-02"]]}]}}
    raw = json.dumps({"content": [{"text": json.dumps(inner)}]}).encode()
    assert subject.parse(raw, "513100.SH", date(2019, 1, 1), date(2019, 3, 31))[1] == [("2019-01-02", 1.25)]
    inner["data"]["data"][0]["rows"][1][0] = "513300.SH"
    raw = json.dumps({"content": [{"text": json.dumps(inner)}]}).encode()
    assert subject.parse(raw, "513100.SH", date(2019, 1, 1), date(2019, 3, 31))[2] == "IDENTITY_MISMATCH"


def test_parser_accepts_identical_scaled_duplicate_only():
    table = {"columns": [{"name": "Wind代码", "type": "string"},
                         {"name": "折溢价率", "type": "number", "unit": "%"},
                         {"name": "日期", "type": "date"},
                         {"name": "折溢价率百分数", "type": "number", "unit": "%"}],
             "rows": [["513390.SH", 7.4363, "2026-01-05", 743.63]]}
    def parse_table():
        raw = json.dumps({"content": [{"text": json.dumps({"data": {"data": [table]}})}]}).encode()
        return subject.parse(raw, "513390.SH", date(2026, 1, 1), date(2026, 3, 31))
    assert parse_table()[1] == [("2026-01-05", 7.4363)]
    table["rows"][0][3] = 70
    assert parse_table()[2] == "BASIS_OR_UNIT_UNKNOWN"
