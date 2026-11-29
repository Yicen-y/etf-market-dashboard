import sqlite3

import pytest
from fastapi.testclient import TestClient

import server

from scripts.sw2021 import migrate
from scripts.sw2021_admission import preview, sync, review, queue, batch_preview, batch_review


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / 'market.db'
    migrate(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO sw2021_trade_calendar VALUES ('2026-11-20','test')")
    return path


def add(db_path, code, source, close, *, qc='QC_PASSED', batch='v1', day='2026-11-20'):
    with sqlite3.connect(db_path) as db:
        if source == 'WIND':
            db.execute('UPDATE sw2021_indices SET wind_code=? WHERE index_code=?', (code + '.SI', code))
            db.execute('''INSERT OR REPLACE INTO sw2021_wind_daily
                (index_code,trade_date,close,batch_id,fetched_at,open,high,low,quality_status)
                VALUES (?,?,?,?,?,?,?,?,?)''', (code, day, close, batch, '2026-11-20T18:00:00Z', close, close, close, qc))
        else:
            db.execute('''INSERT OR REPLACE INTO sw2021_daily
                (index_code,trade_date,open,high,low,close,source,fetched_at,batch_id,quality_status,raw_ordinal)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (code, day, close, close, close, close, 'AKShare', '2026-11-20T18:00:00Z', batch, qc, 0))


def test_wind_primary_and_valid_wind_only_uses_scoped_policy(db_path):
    add(db_path, '801010', 'WIND', 100)
    add(db_path, '801010', 'AK', 100.005)
    add(db_path, '801030', 'WIND', 200)
    add(db_path, '801040', 'AK', 300)
    states = {(r['code'], r['tradeDate']): r for r in preview(db_path)['records']}
    assert states['801010', '2026-11-20']['status'] == 'AUTO_VERIFIED'
    assert states['801010', '2026-11-20']['selectedSource'] == 'WIND'
    assert states['801030', '2026-11-20']['status'] == 'WIND_ONLY_POLICY'
    assert states['801030', '2026-11-20']['admissionStatus'] == 'POLICY_APPROVED_WIND'
    assert states['801040', '2026-11-20']['status'] == 'PENDING_MANUAL'
    sync(db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT close FROM sw2021_admitted_daily WHERE index_code='801010'").fetchone()[0] == 100
        assert db.execute("SELECT close FROM sw2021_admitted_daily WHERE index_code='801030'").fetchone()[0] == 200
        assert db.execute('SELECT COUNT(*) FROM sw2021_admission_reviews').fetchone()[0] == 0
    assert {r['code'] for r in queue(db_path)['records']} == {'801040'}


def test_conflict_qc_and_version_bound_manual_decision(db_path):
    add(db_path, '801010', 'WIND', 100)
    add(db_path, '801010', 'AK', 105)
    add(db_path, '801030', 'WIND', 200, qc='FAILED')
    add(db_path, '801030', 'AK', 201)
    add(db_path, '801040', 'WIND', 300)
    add(db_path, '801040', 'AK', 301, qc='FAILED')
    sync(db_path)
    items = {r['code']: r for r in queue(db_path)['records']}
    assert items['801010']['status'] == 'SOURCE_CONFLICT'
    assert items['801030']['status'] == 'PENDING_MANUAL'
    assert items['801040']['status'] == 'PENDING_MANUAL'
    review(db_path, '801010', '2026-11-20', items['801010']['version'], 'APPROVE', 'AKSHARE', 'checked', 'evidence')
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT close FROM sw2021_admitted_daily WHERE index_code='801010'").fetchone()[0] == 105
    add(db_path, '801010', 'WIND', 110, batch='v2')
    sync(db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT 1 FROM sw2021_admitted_daily WHERE index_code='801010'").fetchone() is None
    assert queue(db_path)['records'][0]['status'] in {'SOURCE_CONFLICT', 'PENDING_MANUAL'}


def test_rejection_duplicate_review_and_ak_approval_invalidated_by_new_wind(db_path):
    add(db_path,'801010','AK',100)
    sync(db_path)
    item=queue(db_path)['records'][0]
    assert review(db_path,item['code'],item['tradeDate'],item['version'],'REJECT',None,'bad','record')['status']=='REJECTED'
    assert review(db_path,item['code'],item['tradeDate'],item['version'],'REJECT',None,'bad','record')['duplicate']
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM sw2021_admission_reviews").fetchone()[0]==1
        assert db.execute("SELECT COUNT(*) FROM sw2021_admitted_daily").fetchone()[0]==0
        assert db.execute("SELECT COUNT(*) FROM sw2021_candidate_daily WHERE index_code='801010'").fetchone()[0]==0
    review(db_path,item['code'],item['tradeDate'],item['version'],'APPROVE','AKSHARE','verified','record')
    assert preview(db_path)['admissionCounts']['MANUAL_APPROVED']==1
    add(db_path,'801010','WIND',110)
    sync(db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM sw2021_admitted_daily").fetchone()[0]==0
    assert queue(db_path)['records'][0]['status']=='SOURCE_CONFLICT'


def test_large_jump_cannot_enter_batch_and_qc_failed_ak_does_not_hide_wind(db_path):
    add(db_path,'801010','WIND',100,day='2026-11-20')
    add(db_path,'801010','WIND',200,day='2026-11-23')
    add(db_path,'801030','WIND',300)
    add(db_path,'801030','AK',300,qc='FAILED')
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO sw2021_trade_calendar VALUES ('2026-11-23','test')")
    sync(db_path)
    assert batch_preview(db_path,'2026-11-23','LARGE_CHANGE_REVIEW')['eligibleCount']==0
    item=next(r for r in queue(db_path)['records'] if r['code']=='801030')
    assert item['reason']=='WIND_ONLY'
    with sqlite3.connect(db_path) as db:
        row=db.execute("SELECT source,close FROM sw2021_complete_daily WHERE index_code='801030'").fetchone()
        assert row[1]==300 and row[0].startswith('Wind')


def test_source_switch_jump_requires_individual_review(db_path):
    add(db_path,'801010','AK',100,day='2026-11-20')
    add(db_path,'801010','WIND',150,day='2026-11-23')
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO sw2021_trade_calendar VALUES ('2026-11-23','test')")
    sync(db_path)
    item=next(r for r in queue(db_path,day='2026-11-23')['records'] if r['code']=='801010')
    assert item['warning']=='SOURCE_SWITCH_REVIEW'
    assert batch_preview(db_path,'2026-11-23','SOURCE_SWITCH_REVIEW')['blockedCount']==1


def test_wind_policy_price_revision_requires_review(db_path):
    add(db_path,'801010','WIND',100)
    sync(db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT admission_status FROM sw2021_admissions WHERE index_code='801010'").fetchone()[0]=='POLICY_APPROVED_WIND'
        assert db.execute('SELECT COUNT(*) FROM sw2021_admission_policy_events').fetchone()[0]==1
    add(db_path,'801010','WIND',101,batch='v2')
    sync(db_path)
    row=next(r for r in queue(db_path)['records'] if r['code']=='801010')
    assert row['warning']=='SOURCE_REVISION_REVIEW'
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM sw2021_admitted_daily WHERE index_code='801010'").fetchone()[0]==0


def test_wind_policy_is_revoked_if_new_akshare_conflicts(db_path):
    add(db_path,'801010','WIND',100)
    sync(db_path)
    add(db_path,'801010','AK',105)
    sync(db_path)
    item=next(r for r in queue(db_path)['records'] if r['code']=='801010')
    assert item['status']=='SOURCE_CONFLICT'
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM sw2021_admitted_daily WHERE index_code='801010'").fetchone()[0]==0


def test_batch_requires_exact_preview_and_is_idempotent(db_path):
    day='2021-12-10'
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO sw2021_trade_calendar VALUES (?, 'test')",(day,))
    add(db_path,'801010','WIND',100,day=day)
    add(db_path,'801030','WIND',200,day=day)
    sync(db_path)
    plan=batch_preview(db_path,day,'WIND_ONLY')
    assert plan['eligibleCount']==2
    versions={r['code']:r['version'] for r in plan['records']}
    with pytest.raises(ValueError):
        batch_review(db_path,day,'WIND_ONLY',{'801010':'old'},'checked','record')
    assert batch_review(db_path,day,'WIND_ONLY',versions,'checked','record')['approved']==2
    sync(db_path)
    with sqlite3.connect(db_path) as db:
        assert db.execute('SELECT COUNT(*) FROM sw2021_admitted_daily').fetchone()[0]==2
        assert db.execute('SELECT COUNT(*) FROM sw2021_admission_reviews').fetchone()[0]==2


def test_admission_http_read_only_and_local_review(db_path,monkeypatch):
    add(db_path,'801010','AK',100)
    sync(db_path)
    monkeypatch.setattr(server,'DATABASE_PATH',db_path)
    client=TestClient(server.app)
    result=client.get('/api/sw2021/admission/queue?day=2026-11-20').json()
    item=next(r for r in result['records'] if r['code']=='801010')
    assert client.get('/api/sw2021/admission/preview').json()['counts']['PENDING_MANUAL']>=1
    payload={'code':item['code'],'tradeDate':item['tradeDate'],'version':item['version'],
             'action':'APPROVE','source':'AKSHARE','reason':'checked','evidence':'fixture'}
    assert client.post('/api/sw2021/admission/review',json=payload,headers={'origin':'https://other.example'}).status_code==403
    assert client.post('/api/sw2021/admission/review',json=payload).status_code==200
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT close FROM sw2021_admitted_daily WHERE index_code='801010'").fetchone()[0]==100
