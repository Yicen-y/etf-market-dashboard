import sqlite3
from datetime import date, timedelta
from hashlib import sha256

from fastapi.testclient import TestClient

import server
from scripts.sw2021 import INDUSTRIES, migrate as sw_migrate
from scripts.sw2021_admission import sync as admission_sync, queue, review, batch_preview, batch_review
from scripts.industry_strength_release import refresh, top3, _prism, PRISM_MAPPING


def populated(tmp_path, *, pending_last=False):
    path = tmp_path / 'market.db'
    sw_migrate(path)
    with sqlite3.connect(path) as db:
        db.executemany('UPDATE sw2021_indices SET wind_code=? WHERE index_code=?',
                       [(code+'.SI',code) for code in INDUSTRIES])
        db.execute('CREATE TABLE industry_total_return_indices (index_code TEXT,name TEXT,return_type TEXT)')
        db.execute('CREATE TABLE industry_total_return_prices (trade_date TEXT,index_code TEXT,close_value REAL)')
        db.execute('CREATE TABLE wind_index_daily_prices (trade_date TEXT,wind_code TEXT,close_value REAL,verification_status TEXT)')
        db.executemany('INSERT INTO industry_total_return_indices VALUES (?, ?, ?)',
                       [(p,INDUSTRIES[c],'total_return') for c,(p,_) in PRISM_MAPPING.items()])
        calendar = [(date(2022,1,1)+timedelta(days=i)).isoformat() for i in range(62)]
        db.executemany('INSERT INTO sw2021_trade_calendar VALUES (?,?)',[(day,'fixture') for day in calendar])
        wind=[]; ak=[]
        for i,day in enumerate(calendar):
            for place,code in enumerate(INDUSTRIES):
                close=100+i*(place+1)*.01
                if not (pending_last and i==61 and place==0):
                    wind.append((code,day,close,'batch1','now',close,close,close,'QC_PASSED'))
                ak.append((code,day,close,close,close,close,'AKShare','now','batch1','QC_PASSED',0))
        db.executemany('''INSERT INTO sw2021_wind_daily
            (index_code,trade_date,close,batch_id,fetched_at,open,high,low,quality_status)
            VALUES (?,?,?,?,?,?,?,?,?)''',wind)
        db.executemany('''INSERT INTO sw2021_daily
            (index_code,trade_date,open,high,low,close,source,fetched_at,batch_id,quality_status,raw_ordinal)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)''',ak)
    admission_sync(path)
    refresh(path)
    return path,calendar


def test_candidate_keeps_latest_and_official_keeps_prior(tmp_path):
    path,days=populated(tmp_path,pending_last=True)
    assert top3(path,'CANDIDATE')['observationDate']==days[-1]
    official=top3(path,'OFFICIAL')
    assert official['observationDate']==days[-2]
    assert official['latestTradingDate']==days[-1]
    item=next(r for r in queue(path,day=days[-1])['records'] if r['code']==next(iter(INDUSTRIES)))
    review(path,item['code'],days[-1],item['version'],'APPROVE','AKSHARE','checked','fixture')
    refresh(path)
    assert top3(path,'OFFICIAL')['observationDate']==days[-1]
    assert refresh(path)=={'CANDIDATE':0,'OFFICIAL':0}


def test_wind_single_source_policy_publishes_with_distinct_verification_status(tmp_path):
    path,days=populated(tmp_path)
    code=next(iter(INDUSTRIES))
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM sw2021_daily WHERE index_code=? AND trade_date=?',(code,days[-1]))
    admission_sync(path)
    refresh(path)
    official=top3(path,'OFFICIAL')
    assert official['observationDate']==days[-1]
    assert official['verificationStatus']=='WIND_POLICY_ACCEPTED'
    assert official['decisionStatus']=='PUBLISHED'
    assert top3(path,'CANDIDATE')['verificationStatus']=='WIND_POLICY_ACCEPTED'


def test_batch_guard_and_revision_invalidation(tmp_path):
    path,days=populated(tmp_path,pending_last=True)
    pending=batch_preview(path,days[-1],'AKSHARE_ONLY')
    assert pending['eligibleCount']==1
    versions={r['code']:r['version'] for r in pending['records']}
    assert batch_review(path,days[-1],'AKSHARE_ONLY',versions,'checked','fixture')['approved']==1
    with sqlite3.connect(path) as db:
        db.execute('UPDATE sw2021_daily SET close=close+1,batch_id=? WHERE index_code=? AND trade_date=?',
                   ('revision',next(iter(INDUSTRIES)),days[-1]))
    assert top3(path,'OFFICIAL')['observationDate']==days[-2]
    admission_sync(path)
    refresh(path)
    assert top3(path,'OFFICIAL')['observationDate']==days[-2]


def test_top3_same_day_prism_and_read_only_get(tmp_path,monkeypatch):
    path,days=populated(tmp_path)
    candidate=top3(path,'OFFICIAL')
    leader=candidate['industries'][0]
    assert len(candidate['industries'])==3
    assert [r['rank'] for r in candidate['industries']]==[1,2,3]
    assert leader['prismStatus'] in ('NO_MAPPING','SAME_DAY_MISSING')
    # A mapped industry can only use a same-date observation, even if a newer quote exists.
    mapped=next(code for code in PRISM_MAPPING)
    prism_code=PRISM_MAPPING[mapped][0]
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO wind_index_daily_prices VALUES (?,?,?,?)",(days[-1],'881001.WI',100,'PASS'))
        db.execute('INSERT INTO industry_total_return_prices VALUES (?,?,?)',(days[-1].replace('-',''),prism_code,200))
    monkeypatch.setattr(server,'DATABASE_PATH',path)
    before=sha256(path.read_bytes()).digest()
    client=TestClient(server.app)
    response=client.get('/api/overview/industry-top3?ranking=OFFICIAL')
    assert response.status_code==200
    assert response.json()['observationDate']==days[-1]
    assert sha256(path.read_bytes()).digest()==before


def test_prism_ratio_ma242_and_same_day_guard(tmp_path):
    path=tmp_path/'prism.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE industry_total_return_indices (index_code TEXT,name TEXT,return_type TEXT)')
        db.execute('CREATE TABLE industry_total_return_prices (trade_date TEXT,index_code TEXT,close_value REAL)')
        db.execute('CREATE TABLE wind_index_daily_prices (trade_date TEXT,wind_code TEXT,close_value REAL,verification_status TEXT)')
        db.execute("INSERT INTO industry_total_return_indices VALUES ('H20180','银行','total_return')")
        days=[(date(2022,1,1)+timedelta(days=i)).isoformat() for i in range(242)]
        db.executemany('INSERT INTO wind_index_daily_prices VALUES (?,?,?,?)',
                       [(day,'881001.WI',100,'PASS') for day in days])
        db.executemany('INSERT INTO industry_total_return_prices VALUES (?,?,?)',
                       [(day.replace('-',''),'H20180',300 if i==241 else 200)
                        for i,day in enumerate(days)])
        actual=_prism(db,'801780',days[-1])
        assert actual['prismStatus']=='AVAILABLE'
        assert actual['ratio']==3
        assert abs(actual['ma242']-(241*2+3)/242)<1e-12
        assert abs(actual['deviation']-(3/actual['ma242']-1))<1e-12
        assert _prism(db,'801780',(date.fromisoformat(days[-1])+timedelta(days=1)).isoformat())['prismStatus']=='SAME_DAY_MISSING'


def test_detail_preserves_candidate_type_date_digest_and_rank(tmp_path, monkeypatch):
    path, days = populated(tmp_path, pending_last=True)
    monkeypatch.setattr(server, 'DATABASE_PATH', path)
    client = TestClient(server.app)
    for ranking, day in [('CANDIDATE', days[-1]), ('OFFICIAL', days[-2])]:
        summary = top3(path, ranking)
        leader = summary['industries'][0]
        view = client.get('/api/industry-strength/overview', params={'ranking': ranking}).json()
        assert view['rankingType'] == ranking
        assert view['latestTradeDate'] == day
        params = {'code': leader['swCode'], 'ranking': ranking, 'observed_date': day,
                  'input_digest': leader['inputDigest']}
        response = client.get('/api/industry-strength/series', params=params)
        assert response.status_code == 200
        row = next(row for row in response.json()['rows'] if row['tradeDate'] == day)
        assert row['rs'] == leader['rs']
        assert row['rank'] == leader['rank']
        assert row['inputDigest'] == leader['inputDigest']
        params['input_digest'] = 'obsolete'
        assert client.get('/api/industry-strength/series', params=params).status_code == 409


def test_candidate_after_calendar_tail_remains_accessible(tmp_path):
    path, days = populated(tmp_path)
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM sw2021_trade_calendar WHERE trade_date=?', (days[-1],))
    summary = top3(path, 'CANDIDATE')
    assert summary['latestTradingDate'] == summary['observationDate'] == days[-1]


def test_historical_input_correction_expires_latest_detail_link(tmp_path):
    from scripts.industry_strength import series
    path, days = populated(tmp_path)
    before = top3(path, 'CANDIDATE')
    leader = before['industries'][0]
    with sqlite3.connect(path) as db:
        db.execute('UPDATE sw2021_wind_daily SET close=close+1 WHERE index_code=? AND trade_date=?',
                   (leader['swCode'], days[-21]))
    admission_sync(path)
    refresh(path)
    import pytest
    with pytest.raises(ValueError, match='版本已变化'):
        series(leader['swCode'], path, 'CANDIDATE', days[-1], leader['inputDigest'])


def test_cross_section_uses_requested_ranking_and_bound_input(tmp_path, monkeypatch):
    path, days = populated(tmp_path, pending_last=True)
    monkeypatch.setattr(server, 'DATABASE_PATH', path)
    client = TestClient(server.app)
    for ranking in ('OFFICIAL', 'CANDIDATE'):
        summary = top3(path, ranking)
        leader = summary['industries'][0]
        params = {'day': summary['observationDate'], 'ranking': ranking,
                  'observed_date': summary['observationDate'], 'input_digest': leader['inputDigest']}
        response = client.get('/api/industry-strength/cross-section', params=params)
        assert response.status_code == 200
        board = response.json()
        assert board['rankingType'] == ranking
        row = next(item for item in board['industries'] if item['code'] == leader['swCode'])['current']
        assert row['rank'] == leader['rank']
        assert row['rs'] == leader['rs']
        params['input_digest'] = 'obsolete'
        assert client.get('/api/industry-strength/cross-section', params=params).status_code == 409
