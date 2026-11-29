import json
import sqlite3
from datetime import date

from scripts import sw2021 as sw
from scripts.overview_incremental import run_extras
from test_sw2021 import collect, add_wind, wind_payload


def test_missing_wind_dates_are_fetched_imported_and_reused(tmp_path):
    from scripts.sw2021_wind_incremental import sync_code
    db = tmp_path / 'market.db'
    collect(db)
    add_wind(db, tmp_path, [('2024-01-02', '100')], end=date(2024, 1, 2))
    calls = []
    def fetch(code, begin, end, skill_dir):
        calls.append((code, begin, end))
        return wind_payload([('2024-01-03', '102')])
    result = sync_code('801050', db, end=date(2024, 1, 3), fetcher=fetch)
    assert calls == [('801050.SI', '2024-01-03', '2024-01-03')]
    assert result['state'] == 'UPDATED'
    assert sw.verify_code('801050', db)['status_counts'] == {'VERIFIED': 2}
    result = sync_code('801050', db, end=date(2024, 1, 3), fetcher=fetch)
    assert result['state'] == 'NO_NEW_ROWS' and len(calls) == 1


def test_error_envelope_is_archived_and_never_changes_verification(tmp_path):
    from scripts.sw2021_wind_incremental import sync_code
    db = tmp_path / 'market.db'
    collect(db)
    result = sync_code('801050', db, end=date(2024, 1, 3),
                       fetcher=lambda *_: b'{"ok":false,"code":"AUTH_ERROR","message":"denied"}')
    assert result['state'] == 'FAILED' and result['reason_code'] == 'AUTH_ERROR'
    with sqlite3.connect(db) as con:
        assert con.execute('select count(*) from sw2021_wind_daily').fetchone()[0] == 0
        assert con.execute('select status from sw2021_wind_batches').fetchone()[0] == 'FAILED'
    assert list((tmp_path / 'verification/sw2021/wind').glob('*.json'))


def test_partial_wind_response_does_not_claim_full_coverage(tmp_path):
    from scripts.sw2021_wind_incremental import sync_code
    db = tmp_path / 'market.db'
    collect(db)
    result = sync_code('801050', db, end=date(2024, 1, 3),
                       fetcher=lambda *_: wind_payload([('2024-01-02', '100')]))
    assert result['state'] == 'PARTIAL'
    assert result['missing_dates'] == ['2024-01-03']
    assert sw.verify_code('801050', db)['status_counts']['WIND_MISSING'] == 1


def test_overview_fetches_wind_before_verify_and_stops_batch_after_auth_error(tmp_path):
    calls = []
    def wind(code, *_a, **_k):
        calls.append(('wind', code))
        return {'state': 'FAILED', 'reason_code': 'AUTH_ERROR'}
    def verify(code, *_):
        calls.append(('verify', code))
        return {'status_counts': {'WIND_MISSING': 1}}
    rows = run_extras(tmp_path/'market.db', '20261125', include_flow=False,
                      sw_codes=('801010','801030'), sw_start=lambda *_: date(2026,11,23),
                      sw_collect=lambda *_a, **_k: {'status':'COMPLETED','inserted':1,'revised':0},
                      sw_wind_sync=wind, sw_verify=verify, strength_refresh=lambda *_: 0)
    assert calls == [('wind','801010'),('verify','801010'),('verify','801030')]
    assert rows[0]['reason_code'] == 'AUTH_ERROR'
    assert all(r['verification_status'] != 'PASS' for r in rows if r['dataset_id'].startswith('sw2021:'))


def test_overview_real_import_and_verification_pipeline(tmp_path):
    from scripts.sw2021_wind_incremental import sync_code
    db = tmp_path / 'market.db'
    collect(db)
    rows = run_extras(db, '20240103', include_flow=False, sw_codes=('801050',),
        sw_collect=lambda *_a, **_k: {'status':'COMPLETED','inserted':0,'revised':0},
        sw_wind_sync=lambda code, path, **kw: sync_code(code, path, **kw,
            fetcher=lambda *_: wind_payload()), strength_refresh=lambda *_: 0)
    row = rows[0]
    assert row['verification_status'] == 'PASS'
    assert row['fetch_status'] == 'SUCCESS'
    assert row['latest_date'] == '2024-01-03'


def test_existing_wind_only_history_is_not_labelled_waiting_for_wind(tmp_path):
    rows = run_extras(tmp_path/'market.db', '20261125', include_flow=False,
        sw_codes=('801050',), sw_start=lambda *_: date(2026,10,26),
        sw_collect=lambda *_a, **_k: {'status':'COMPLETED','inserted':0,'revised':0},
        sw_wind_sync=lambda *_a, **_k: {'state':'NO_NEW_ROWS'},
        sw_verify=lambda *_: {'status_counts':{'VERIFIED':22,'AK_MISSING':1}},
        strength_refresh=lambda *_: 0)
    assert rows[0]['verification_status'] != 'PASS'
    assert rows[0]['reason_code'] == 'WIND_SINGLE_SOURCE_HISTORY'


def test_one_empty_series_does_not_block_other_indices_after_successful_probe(tmp_path):
    called = []
    def wind(code, *_a, **_k):
        called.append(code)
        return ({'state':'FAILED','reason_code':'WIND_NO_DATA'} if code=='801030' else
                {'state':'UPDATED','records_added':1})
    rows = run_extras(tmp_path/'market.db','20261125',include_flow=False,
        sw_codes=('801010','801030','801040'),sw_start=lambda *_: date(2026,11,23),
        sw_collect=lambda *_a, **_k: {'status':'COMPLETED','inserted':1,'revised':0},
        sw_wind_sync=wind, sw_verify=lambda *_: {'status_counts':{'VERIFIED':1}},
        strength_refresh=lambda *_: 0)
    assert called == ['801010','801030','801040']
    assert rows[1]['verification_status'] != 'PASS'
    assert rows[2]['verification_status'] == 'PASS'


def test_calendar_is_refreshed_before_wind_and_verification(tmp_path):
    calls=[]
    def calendar(path):
        calls.append('calendar')
        with sqlite3.connect(path) as db:
            db.execute("INSERT INTO sw2021_trade_calendar VALUES ('2026-11-25','provider fixture')")
    def wind(*_a, **_k):
        calls.append('wind')
        return {'state':'NO_NEW_ROWS'}
    def verify(*_):
        calls.append('verify')
        return {'status_counts':{'VERIFIED':1}}
    run_extras(tmp_path/'market.db','20261125',include_flow=False,sw_codes=('801010',),
        sw_start=lambda *_: date(2026,11,23),
        sw_collect=lambda *_a, **_k: {'status':'COMPLETED','inserted':0,'revised':0},
        sw_wind_sync=wind,sw_verify=verify,sw_calendar_refresh=calendar,strength_refresh=lambda *_:0)
    assert calls == ['calendar','wind','verify']


def test_interior_gap_does_not_refetch_or_revise_existing_good_wind_rows(tmp_path):
    from scripts.sw2021_wind_incremental import sync_code
    db=tmp_path/'market.db'
    collect(db)
    add_wind(db,tmp_path,[('2024-01-03','102')],end=date(2024,1,3))
    with sqlite3.connect(db) as c:
        original=c.execute("select batch_id from sw2021_wind_daily where trade_date='2024-01-03'").fetchone()[0]
    calls=[]
    def fetch(code,begin,end,skill):
        calls.append((begin,end))
        return wind_payload([('2024-01-02','100')])
    assert sync_code('801050',db,end=date(2024,1,3),fetcher=fetch)['state']=='UPDATED'
    assert calls == [('2024-01-02','2024-01-02')]
    with sqlite3.connect(db) as c:
        assert c.execute("select batch_id from sw2021_wind_daily where trade_date='2024-01-03'").fetchone()[0]==original


def test_mcp_backend_error_is_not_misclassified_as_local_qc(tmp_path):
    from scripts.sw2021_wind_incremental import sync_code
    db=tmp_path/'market.db'
    collect(db)
    raw=json.dumps({'isError':True,'content':[{'type':'text','text':'backend unavailable'}]}).encode()
    result=sync_code('801050',db,end=date(2024,1,3),fetcher=lambda *_:raw)
    assert result['reason_code']=='WIND_BACKEND_ERROR'


def test_single_day_cli_requests_context_but_imports_only_the_missing_day(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scripts import sw2021_wind_incremental as incremental
    db = tmp_path / 'market.db'
    collect(db)
    add_wind(db, tmp_path, [('2024-01-02', '100')], end=date(2024, 1, 2))
    with sqlite3.connect(db) as con:
        original = con.execute("SELECT batch_id FROM sw2021_wind_daily WHERE trade_date='2024-01-02'").fetchone()[0]
    skill = tmp_path / 'skill'
    (skill / 'scripts').mkdir(parents=True)
    requests = []

    def run(command, *, cwd, **kwargs):
        request = json.loads((cwd / command[-1][1:]).read_text(encoding='utf-8'))
        requests.append(request)
        # Overlap deliberately revises an already-good date. It must stay untouched.
        return SimpleNamespace(stdout=wind_payload([('2024-01-02', '99'), ('2024-01-03', '102')]), returncode=0)

    monkeypatch.setattr(incremental.subprocess, 'run', run)
    result = incremental.sync_code('801050', db, end=date(2024, 1, 3), skill_dir=skill)
    assert requests == [{'windcode':'801050.SI','begin_date':'2023-12-27','end_date':'2024-01-03','period':'1d','count':0}]
    assert result['state'] == 'UPDATED' and result['records_added'] == 1
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT close,batch_id FROM sw2021_wind_daily WHERE trade_date='2024-01-02'").fetchone() == (100, original)
        assert con.execute("SELECT close FROM sw2021_wind_daily WHERE trade_date='2024-01-03'").fetchone()[0] == 102
    assert not list((skill / 'scripts').glob('request-*.json'))


def test_real_wind_policy_admission_completes_update_without_claiming_dual_source(tmp_path):
    db = tmp_path / 'market.db'
    collect(db)
    add_wind(db, tmp_path)
    with sqlite3.connect(db) as con:
        con.execute("DELETE FROM sw2021_daily WHERE trade_date='2024-01-03'")
        con.executemany('INSERT INTO sw2021_trade_calendar VALUES (?,?)',
                        [('2024-01-02','fixture'),('2024-01-03','fixture')])
    rows = run_extras(db, '20240103', include_flow=False, sw_codes=('801050',),
        sw_start=lambda *_: date(2024,1,2),
        sw_collect=lambda *_a, **_k: {'status':'COMPLETED','inserted':0,'revised':0},
        sw_wind_sync=lambda *_a, **_k: {'state':'NO_NEW_ROWS','missing_dates':[]})
    row = next(item for item in rows if item['dataset_id'] == 'sw2021:801050')
    assert row['state'] == 'NO_NEW_ROWS' and row['verification_status'] == 'PASS'
    assert row['latest_date'] == '2024-01-03'
    assert row['provider'] == 'Wind MCP 单源准入'
    assert row['reason_code'] == 'WIND_SINGLE_SOURCE_POLICY_ACCEPTED'
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT status FROM sw2021_verification WHERE trade_date='2024-01-03'").fetchone()[0] == 'AK_MISSING'


def test_unadmitted_conflict_is_not_overridden_by_wind_single_source_policy(tmp_path):
    db = tmp_path / 'market.db'
    collect(db)
    add_wind(db, tmp_path, [('2024-01-02','100'),('2024-01-03','103')])
    with sqlite3.connect(db) as con:
        con.executemany('INSERT INTO sw2021_trade_calendar VALUES (?,?)',
                        [('2024-01-02','fixture'),('2024-01-03','fixture')])
    rows = run_extras(db,'20240103',include_flow=False,sw_codes=('801050',),
        sw_start=lambda *_:date(2024,1,2),
        sw_collect=lambda *_a,**_k:{'status':'COMPLETED','inserted':0,'revised':0},
        sw_wind_sync=lambda *_a,**_k:{'state':'NO_NEW_ROWS','missing_dates':[]})
    row = next(item for item in rows if item['dataset_id']=='sw2021:801050')
    assert row['state']=='PARTIAL' and row['reason_code']=='SOURCE_VALUE_CONFLICT'
