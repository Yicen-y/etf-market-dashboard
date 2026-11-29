"""Different disclosure dates must not be reported as a complete basket."""
from datetime import date
import json

from scripts.fund_flow import api
from scripts.fund_flow.models import RawNAVRecord
from scripts.fund_flow.services.sync import sync_recent
from tests.test_fund_flow_sync import record


def test_overview_distinguishes_share_nav_and_calculation_dates(tmp_path, monkeypatch):
    path = tmp_path / 'flow.db'
    (tmp_path/'market_calendar.json').write_text(json.dumps({'dates':['20261125','20261126','20261127'],'covered_through':'20261127'}))
    class Shares:
        def fetch(self, codes, start, end):
            return [record('159919.SZ', date(2026,11,25),100), record('159919.SZ',date(2026,11,26),110)]
    class NAV:
        def fetch_nav(self,codes,start,end):
            return [RawNAVRecord('159919.SZ',day,4,None,'元/份','test-nav','v1') for day in (date(2026,11,25),date(2026,11,26),date(2026,11,27))]
    report = sync_recent(path,share_providers=[Shares()],nav_provider=NAV(),codes=['159919.SZ'],start=date(2026,11,25),end=date(2026,11,27))
    monkeypatch.setattr(api,'DATABASE_PATH',path)
    data = api._overview_for_codes(['159919.SZ'],None,'latest')
    assert data['sourceCoverage']['159919.SZ'] == {
        'latestShareDate':'2026-11-26','latestNavDate':'2026-11-27','latestCalculatedDate':'2026-11-26'
    }
    assert any('159919.SZ' in text and '2026-11-26' in text and '2026-11-27' in text for text in report.warnings)


def test_source_coverage_does_not_promote_warning_or_null_flow(tmp_path, monkeypatch):
    from scripts.fund_flow.db import seed_default_fund_master,open_fund_flow_connection
    path=tmp_path/'flow.db';seed_default_fund_master(path)
    with open_fund_flow_connection(path) as db:
        for day,status,flow in [('2026-11-25','PASS',0),('2026-11-26','WARNING',1),('2026-11-27','PASS',None)]:
            db.execute('INSERT INTO fund_flow_etf_daily_metrics(etf_code,trade_date,calc_version,status,net_flow_yi) VALUES (?,?,?,?,?)',('159919.SZ',day,'test',status,flow))
    monkeypatch.setattr(api,'DATABASE_PATH',path)
    data=api._overview_for_codes(['159919.SZ'],None,'latest')
    assert data['sourceCoverage']['159919.SZ']['latestCalculatedDate']=='2026-11-25'
    assert data['sourceCoverage']['159919.SZ']['latestShareDate'] is None


def test_szse_evening_observation_is_refetched_next_morning(tmp_path):
    from dataclasses import replace
    from scripts.refresh_scope import verified_flow_codes
    path=tmp_path/'flow.db'
    class Shares:
        fetched='2026-11-27T23:00:00+08:00'
        def fetch(self,codes,start,end):
            return [replace(record('159919.SZ',day,100+i),published_at=self.fetched)
                    for i,day in enumerate((date(2026,11,26),date(2026,11,27)))]
    provider=Shares()
    def sync():
        sync_recent(path,share_providers=[provider],nav_provider=None,codes=['159919.SZ'],start=date(2026,11,26),end=date(2026,11,27))
    sync()
    assert '159919.SZ' not in verified_flow_codes(path,'2026-11-27')
    for fetched in ('2026-11-28T00:01:00+08:00','2026-11-28T08:30:00+08:00'):
        provider.fetched=fetched
        sync()
        assert '159919.SZ' not in verified_flow_codes(path,'2026-11-27')


def test_closed_day_does_not_report_missing_disclosure(tmp_path):
    path=tmp_path/'flow.db'
    (tmp_path/'market_calendar.json').write_text(json.dumps({'dates':['20261126','20261127'],'covered_through':'20261128'}))
    class Shares:
        def fetch(self,codes,start,end):
            return [record('159919.SZ',day,100+i) for i,day in enumerate((date(2026,11,26),date(2026,11,27)))]
    report=sync_recent(path,share_providers=[Shares()],nav_provider=None,codes=['159919.SZ'],start=date(2026,11,26),end=date(2026,11,28))
    assert report.warnings==[]
