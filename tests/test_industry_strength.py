import sqlite3
from hashlib import sha256
from datetime import date, timedelta

from fastapi.testclient import TestClient

import server
from scripts.industry_strength import _percentiles, cross_section, overview, refresh, series
import json
import pytest
from scripts.sw2021 import INDUSTRIES


def _sample_db(path, days=62):
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE sw2021_trade_calendar (trade_date TEXT PRIMARY KEY, source TEXT NOT NULL)')
        db.execute('CREATE TABLE sw2021_complete_daily ('
                   'index_code TEXT,trade_date TEXT,close REAL,release_status TEXT,classification_status TEXT)')
        base = date(2022, 1, 1)
        records = []
        for index in range(days):
            day = (base + timedelta(days=index)).isoformat()
            db.execute('INSERT INTO sw2021_trade_calendar VALUES (?,?)', (day, 'test'))
            for place, code in enumerate(INDUSTRIES):
                records.append((code, day, 100 + index * (place + 1),
                                'WIND_ONLY' if index == 1 and place == 0 else 'VERIFIED', 'SW2021_PERIOD'))
        db.executemany('INSERT INTO sw2021_complete_daily VALUES (?,?,?,?,?)', records)


def test_tied_percentiles_and_full_universe():
    assert _percentiles({'a': 1, 'b': 1, 'c': 3}) == {'a': 25, 'b': 25, 'c': 100}


def test_strength_warmup_ranking_and_incremental_update(tmp_path):
    path = tmp_path / 'strength.db'
    _sample_db(path)
    assert refresh(path) == 62
    view = overview(path)
    assert len(view['industries']) == 31
    assert len(view['history']) == 2
    assert sorted(item['rank'] for item in view['industries']) == list(range(1, 32))
    assert view['industries'][0]['rs'] == 100
    assert refresh(path) == 0
    strongest = view['industries'][0]['code']
    record = series(strongest, path)['rows'][0]
    assert record['rs'] == (record['rs20'] + record['rs40'] + record['rs60']) / 3
    with sqlite3.connect(path) as db:
        day = (date(2022, 1, 1) + timedelta(days=62)).isoformat()
        db.execute('INSERT INTO sw2021_trade_calendar VALUES (?,?)', (day, 'test'))
        db.executemany('INSERT INTO sw2021_complete_daily VALUES (?,?,?,?,?)',
                       [(code, day, 100 + 62 * (place + 1), 'VERIFIED', 'SW2021_PERIOD')
                        for place, code in enumerate(INDUSTRIES)])
    assert refresh(path) == 31
    assert len(series(strongest, path)['rows']) == 3


def test_historical_revision_recalculates_existing_scores(tmp_path):
    path = tmp_path / 'strength.db'
    _sample_db(path)
    assert refresh(path) == 62
    code = next(iter(INDUSTRIES))
    before = series(code, path)['rows'][0]['return60']
    with sqlite3.connect(path) as db:
        db.execute('UPDATE sw2021_complete_daily SET close=1000 WHERE index_code=? AND trade_date=?',
                   (code, '2022-01-01'))
    assert refresh(path) == 62
    after = series(code, path)['rows'][0]['return60']
    assert after != before
    assert refresh(path) == 0


def test_missing_calendar_day_is_not_compressed_into_rs_window(tmp_path):
    path = tmp_path / 'strength.db'
    _sample_db(path, days=95)
    missing_code = next(iter(INDUSTRIES))
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM sw2021_complete_daily WHERE trade_date=? AND index_code=?',
                   ('2022-01-31', missing_code))
    assert refresh(path) == 4 * 31
    view = overview(path)
    assert view['qualityStatus'] == 'INCOMPLETE'
    assert '2022-03-02' in view['uncomputableDates']
    assert '2022-04-02' not in view['uncomputableDates']
    assert all(row['tradeDate'] != '2022-03-02' for row in series(next(iter(INDUSTRIES)), path)['rows'])
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO sw2021_complete_daily VALUES (?,?,?,?,?)',
                   (missing_code, '2022-01-31', 130, 'VERIFIED', 'SW2021_PERIOD'))
    assert refresh(path) == 35 * 31
    assert overview(path)['qualityStatus'] == 'PASS'


def test_latest_source_gap_is_reported_incomplete(tmp_path):
    path = tmp_path / 'strength.db'
    _sample_db(path)
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM sw2021_complete_daily WHERE trade_date=?', ('2022-03-03',))
    assert refresh(path) == 31
    view = overview(path)
    assert view['latestTradeDate'] == '2022-03-02'
    assert view['latestExpectedTradeDate'] == '2022-03-03'
    assert view['qualityStatus'] == 'INCOMPLETE'


def test_new_gap_removes_previously_published_score(tmp_path):
    path = tmp_path / 'strength.db'
    _sample_db(path)
    assert refresh(path) == 62
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM sw2021_complete_daily WHERE trade_date=?', ('2022-03-03',))
    assert refresh(path) == 31
    view = overview(path)
    assert view['latestTradeDate'] == '2022-03-02'
    assert view['uncomputableDates'] == ['2022-03-03']
    day = series(next(iter(INDUSTRIES)), path)['rows'][-1]
    assert day['tradeDate'] == '2022-03-03'
    assert day['rs'] is None and day['sourceStatus'] == 'INCOMPLETE'
    assert refresh(path) == 0


def test_complete_source_day_after_stale_calendar_remains_available(tmp_path):
    path = tmp_path / 'strength.db'
    _sample_db(path)
    assert refresh(path) == 62
    with sqlite3.connect(path) as db:
        db.executemany('INSERT INTO sw2021_complete_daily VALUES (?,?,?,?,?)',
                       [(code, '2022-03-04', 163 * (place + 1), 'VERIFIED', 'SW2021_PERIOD')
                        for place, code in enumerate(INDUSTRIES)])
    assert refresh(path) == 31
    view = overview(path)
    assert view['latestTradeDate'] == '2022-03-04'
    assert view['sourceOnlyDates'] == ['2022-03-04']


def test_partial_source_day_after_stale_calendar_is_incomplete(tmp_path):
    path = tmp_path / 'strength.db'
    _sample_db(path)
    assert refresh(path) == 62
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO sw2021_complete_daily VALUES (?,?,?,?,?)',
                   (next(iter(INDUSTRIES)), '2022-03-04', 163, 'VERIFIED', 'SW2021_PERIOD'))
    assert refresh(path) == 0
    view = overview(path)
    assert view['latestTradeDate'] == '2022-03-03'
    assert view['sourceOnlyDates'] == ['2022-03-04']
    assert view['uncomputableDates'] == ['2022-03-04']


def test_strength_http_routes(tmp_path, monkeypatch):
    path = tmp_path / 'strength.db'
    _sample_db(path)
    refresh(path)
    monkeypatch.setattr(server, 'DATABASE_PATH', path)
    client = TestClient(server.app)
    before = sha256(path.read_bytes()).digest()
    assert client.get('/api/industry-strength/overview').json()['latestTradeDate'] == '2022-03-03'
    code = next(iter(INDUSTRIES))
    assert len(client.get(f'/api/industry-strength/series?code={code}').json()['rows']) == 2
    assert client.get('/api/industry-strength/series?code=bad').status_code == 404
    assert sha256(path.read_bytes()).digest() == before


def test_compact_overview_and_cross_section_match_historical_series(tmp_path, monkeypatch):
    path = tmp_path / 'strength.db'
    _sample_db(path, days=130)
    refresh(path)
    monkeypatch.setattr(server, 'DATABASE_PATH', path)
    client = TestClient(server.app)
    full = overview(path)
    compact = client.get('/api/industry-strength/overview?include_history=false').json()
    assert compact['history'] == []
    assert compact['industries'] == full['industries']
    assert compact['revision'] == full['revision']
    day = full['latestTradeDate']
    response = client.get('/api/industry-strength/cross-section', params={'day': day, 'revision': compact['revision']})
    assert response.status_code == 200
    assert len(response.content) < 30_000
    board = response.json()
    assert len(board['industries']) == 31
    assert board['previousDate'] == (date(2022, 1, 1) + timedelta(days=109)).isoformat()
    for item in board['industries']:
        history = {row['tradeDate']: row for row in series(item['code'], path)['rows']}
        for key, observed in [('current', day), ('previous', board['previousDate'])]:
            for field, value in item[key].items():
                assert value == history[observed][field]
    first = cross_section(full['history'][0]['tradeDate'], path)
    assert first['previousDate'] is None
    assert all(item['previous'] == {} for item in first['industries'])
    assert len(json.dumps(compact)) < 15_000


def test_cross_section_preserves_missing_scores_and_calendar_offsets(tmp_path):
    path = tmp_path / 'strength.db'
    _sample_db(path, days=150)
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM sw2021_complete_daily WHERE trade_date=? AND index_code=?',
                   ('2022-04-01', next(iter(INDUSTRIES))))
    refresh(path)
    gap = cross_section('2022-04-11', path)
    assert all(item['current'].get('rs') is None for item in gap['industries'])
    assert all(item['current'].get('close') is not None for item in gap['industries'])
    latest = cross_section('2022-05-30', path)
    assert latest['previousDate'] == '2022-05-10'
    assert all(item['previous'].get('rank') is None for item in latest['industries'])


def test_revisions_reject_mixed_overview_series_and_cross_section(tmp_path, monkeypatch):
    path = tmp_path / 'strength.db'
    _sample_db(path, days=90)
    refresh(path)
    original = overview(path, include_history=False)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE sw2021_complete_daily SET close=close+100 WHERE trade_date='2022-01-31'")
    refresh(path)
    monkeypatch.setattr(server, 'DATABASE_PATH', path)
    client = TestClient(server.app)
    params = {'revision': original['revision'], 'day': original['latestTradeDate']}
    assert client.get('/api/industry-strength/cross-section', params=params).status_code == 409
    params['code'] = next(iter(INDUSTRIES))
    assert client.get('/api/industry-strength/series', params=params).status_code == 409


@pytest.mark.parametrize('day', ['2022-1-01', '2022-02-30', 'invalid', '2022-01-01'])
def test_cross_section_rejects_invalid_or_unavailable_dates(tmp_path, day):
    path = tmp_path / 'strength.db'
    _sample_db(path)
    refresh(path)
    with pytest.raises(ValueError):
        cross_section(day, path)
