import importlib
import sqlite3
from datetime import date

import pytest

from fastapi.testclient import TestClient

import server
from scripts import daily_verified
from scripts.config import INDEXES

from scripts.jobs import claim_job, get_job_detail, record_dataset_result


def _subject():
    return importlib.import_module('scripts.update_orchestration')


def test_industry_failure_does_not_block_wind_and_keeps_old_rows(tmp_path):
    module = _subject()
    database = tmp_path / 'market.db'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE industry_total_return_prices(index_code TEXT,trade_date TEXT,close_value REAL)')
        db.execute("INSERT INTO industry_total_return_prices VALUES('H20596','20261117',100)")
        db.execute('CREATE TABLE wind_index_daily_prices(wind_code TEXT,trade_date TEXT,close_value REAL)')
        db.execute("INSERT INTO wind_index_daily_prices VALUES('881001.WI','2026-11-17',100)")
    def fail_industry(**_kwargs):
        raise TimeoutError('private endpoint')
    def good_wind(*_args, **_kwargs):
        return {'status': 'PASS', 'inserted_rows': 1, 'latest_date': '2026-11-18'}
    results = module.run_supplemental(database, '20261118', industry_sync=fail_industry,
                                      credential_check=lambda: 'test-credential',
                                      wind_calendar=lambda: {'2026-11-18'}, wind_sync=good_wind,
                                      wind_cli_dir=tmp_path)
    by_id = {row['dataset_id']: row for row in results}
    assert set(by_id) == {'industry_total_return', 'wind_all_a'}
    assert by_id['industry_total_return']['state'] == 'FAILED'
    assert by_id['industry_total_return']['reason_code'] == 'UPSTREAM_TIMEOUT'
    assert by_id['wind_all_a']['state'] == 'PUBLISHED'
    assert by_id['wind_all_a']['latest_date'] == '2026-11-18'
    assert all(row['duration_ms'] >= 0 and row['fetch_status'] and row['verification_status']
               and row['publication_status'] and row['provider'] for row in results)
    with sqlite3.connect(database) as db:
        assert db.execute('SELECT close_value FROM industry_total_return_prices').fetchone()[0] == 100


def test_missing_wind_credential_is_explicit_and_industry_can_update(tmp_path):
    module = _subject()
    calls = []
    def industry(**kwargs):
        calls.append(kwargs)
        return [{'added': 2, 'revised': 0, 'last': '20261118'}]
    results = module.run_supplemental(tmp_path / 'market.db', '20261118', industry_sync=industry,
                                      credential_check=lambda: None,
                                      wind_calendar=lambda: (_ for _ in ()).throw(AssertionError('wind called')))
    by_id = {row['dataset_id']: row for row in results}
    assert calls and by_id['industry_total_return']['state'] == 'PUBLISHED'
    assert by_id['wind_all_a']['state'] == 'SKIPPED'
    assert by_id['wind_all_a']['reason_code'] == 'SKIPPED_MISSING_CREDENTIAL'
    assert by_id['wind_all_a']['publication_status'] == 'SKIPPED'


def test_wind_trailing_lag_reports_partial_publication(tmp_path):
    rows = _subject().run_supplemental(
        tmp_path / 'market.db', '20261120',
        industry_sync=lambda **_k: [], credential_check=lambda: 'test-credential',
        wind_calendar=lambda: {'2026-11-18', '2026-11-19', '2026-11-20'},
        wind_sync=lambda *_a, **_k: {'status': 'PARTIAL', 'inserted_rows': 2,
                                      'latest_date': '2026-11-19',
                                      'reason_code': 'UPSTREAM_TRAILING_UNAVAILABLE'},
        wind_cli_dir=tmp_path)
    wind = next(row for row in rows if row['dataset_id'] == 'wind_all_a')
    assert wind['state'] == 'PARTIAL'
    assert wind['records_added'] == 2
    assert wind['latest_date'] == '2026-11-19'
    assert wind['reason_code'] == 'UPSTREAM_TRAILING_UNAVAILABLE'
    assert wind['verification_status'] == 'PASS'


def test_wind_failure_reports_classified_audit_reason(tmp_path):
    database = tmp_path / 'market.db'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE wind_index_update_attempts(attempt_id TEXT,reason_code TEXT)')
        db.execute("INSERT INTO wind_index_update_attempts VALUES('attempt-1','TRADING_DATE_MISSING')")

    def fail_wind(*_args, **_kwargs):
        error = ValueError('Missing Wind trading dates')
        error.audit_attempt_id = 'attempt-1'
        raise error

    rows = _subject().run_supplemental(
        database, '20261120', industry_sync=lambda **_k: [],
        credential_check=lambda: 'test-credential', wind_calendar=lambda: {'2026-11-20'},
        wind_sync=fail_wind, wind_cli_dir=tmp_path)
    wind = next(row for row in rows if row['dataset_id'] == 'wind_all_a')
    assert wind['state'] == 'FAILED'
    assert wind['reason_code'] == 'TRADING_DATE_MISSING'


def test_nasdaq_premium_updates_with_other_datasets_without_cross_source_gate(tmp_path):
    database = tmp_path / 'market.db'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE nasdaq_wind_premium_candidates(fund_code TEXT,trade_date TEXT)')
        db.execute("INSERT INTO nasdaq_wind_premium_candidates VALUES('513100.SH','2026-11-17')")
    seen = []
    def premium(db, root, **kwargs):
        seen.append((db, root, kwargs['start'], kwargs['end']))
        return {'inserted': 12, 'failed': 0, 'stopped': None}
    rows = _subject().run_supplemental(
        database, '20261118',
        industry_sync=lambda **_k: [{'added': 0, 'revised': 0, 'last': '20261117'}],
        credential_check=lambda: 'test-credential', wind_calendar=lambda: set(),
        wind_sync=lambda *_a, **_k: {'status': 'UNCHANGED', 'inserted_rows': 0},
        premium_sync=premium, wind_cli_dir=tmp_path)
    result = {row['dataset_id']: row for row in rows}['nasdaq_premium']
    assert seen == [(database, tmp_path, date(2013, 5, 15), date(2026, 11, 18))]
    assert result['state'] == 'PUBLISHED'
    assert result['verification_status'] == result['source_quality'] == 'PASS'
    assert result['basis_status'] == 'UNKNOWN'


def test_nasdaq_premium_partial_fetch_is_not_reported_all_pass(tmp_path):
    rows = _subject().run_supplemental(
        tmp_path / 'market.db', '20261118',
        industry_sync=lambda **_k: [], credential_check=lambda: 'test-credential',
        wind_calendar=lambda: set(),
        wind_sync=lambda *_a, **_k: {'status': 'UNCHANGED', 'inserted_rows': 0},
        premium_sync=lambda *_a, **_k: {'inserted': 10, 'failed': 1})
    result = {row['dataset_id']: row for row in rows}['nasdaq_premium']
    assert result['state'] == 'PARTIAL'
    assert result['verification_status'] == 'PARTIAL'


def test_both_supplemental_datasets_publish_when_sources_pass(tmp_path):
    results = _subject().run_supplemental(
        tmp_path / 'market.db', '20261118',
        industry_sync=lambda **_k: [{'added': 1, 'revised': 0, 'last': '20261118'}],
        credential_check=lambda: 'test-credential', wind_calendar=lambda: {'2026-11-18'},
        wind_sync=lambda *_a, **_k: {'status': 'PASS', 'inserted_rows': 1,
                                     'latest_date': '2026-11-18'}, wind_cli_dir=tmp_path)
    assert [row['state'] for row in results] == ['PUBLISHED', 'PUBLISHED']
    assert [row['publication_status'] for row in results] == ['PUBLISHED', 'PUBLISHED']


@pytest.mark.parametrize('failure,reason', [
    (ConnectionError('Wind MCP disconnected'), 'SOURCE_UNAVAILABLE'),
    (ValueError('calendar verification failed'), 'VALIDATION_FAILED'),
])
def test_wind_failure_does_not_rollback_industry_or_old_wind_price(tmp_path, failure, reason):
    database = tmp_path / 'market.db'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE wind_index_daily_prices(wind_code TEXT,trade_date TEXT,close_value REAL)')
        db.execute("INSERT INTO wind_index_daily_prices VALUES('881001.WI','2026-11-17',100)")
    def failed_wind(*_args, **_kwargs):
        raise failure
    rows = _subject().run_supplemental(
        database, '20261118',
        industry_sync=lambda **_k: [{'added': 1, 'revised': 0, 'last': '20261118'}],
        credential_check=lambda: 'test-credential', wind_calendar=lambda: {'2026-11-18'},
        wind_sync=failed_wind, wind_cli_dir=tmp_path)
    assert rows[0]['state'] == 'PUBLISHED'
    assert rows[1]['state'] == 'FAILED' and rows[1]['reason_code'] == reason
    assert rows[1]['latest_date'] == '2026-11-17'
    with sqlite3.connect(database) as db:
        assert db.execute('SELECT MAX(trade_date),MAX(close_value) FROM wind_index_daily_prices').fetchone() == (
            '2026-11-17', 100)


def test_market_result_is_partial_when_one_index_candidate_is_withheld():
    rows = _subject().market_results({'snapshot_id': 'market-v2',
        'publicationStatus': 'PUBLISHED', 'etfLatestTradeDate': '20261118',
        'indexLatestTradeDate': '20261117', 'sourceIssues': [
            {'kind': 'index', 'symbol': 'H00300', 'trade_date': '20261118',
             'issue_code': 'REFERENCE_GATE_NO_REFERENCE'}]})
    assert rows[0]['state'] == 'PUBLISHED'
    assert rows[1]['state'] == 'PARTIAL'
    assert rows[1]['reason_code'] == 'REFERENCE_GATE_NO_REFERENCE'


def test_no_new_rows_are_distinct_from_successful_publication(tmp_path):
    module = _subject()
    results = module.run_supplemental(tmp_path / 'market.db', '20261118',
                                      industry_sync=lambda **_k: [{'added': 0, 'revised': 0, 'last': '20261117'}],
                                      credential_check=lambda: 'test-credential',
                                      wind_calendar=lambda: set(),
                                      wind_sync=lambda *_a, **_k: {'status': 'UNCHANGED', 'inserted_rows': 0,
                                                                   'latest_date': '2026-11-17'},
                                      wind_cli_dir=tmp_path)
    assert [row['state'] for row in results] == ['NO_NEW_ROWS', 'NO_NEW_ROWS']
    assert all(row['publication_status'] == 'UNCHANGED' for row in results)


def test_job_detail_persists_three_phases_version_and_duration(tmp_path):
    job, _ = claim_job(tmp_path, 'all_prices', '2026-11-19', 'manual')
    record_dataset_result(tmp_path, job['job_id'], 'wind_all_a', '万得全A', 'SKIPPED',
                          'Wind MCP', 'SKIPPED_MISSING_CREDENTIAL',
                          fetch_status='SKIPPED', verification_status='NOT_RUN',
                          publication_status='SKIPPED', duration_ms=3, version='2026-11-18')
    row = get_job_detail(tmp_path, job['job_id'])['datasets'][0]
    assert (row['fetch_status'], row['verification_status'], row['publication_status'],
            row['duration_ms'], row['version']) == ('SKIPPED', 'NOT_RUN', 'SKIPPED', 3, '2026-11-18')


def test_manual_refresh_runs_shared_supplemental_tasks_and_reports_partial(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(server, 'DATA_ROOT', tmp_path)
    monkeypatch.setattr(server, 'DATABASE_PATH', tmp_path / 'market.db')
    monkeypatch.setattr(server, 'run_daily', lambda **_k: {'through': '20261118', 'indexes': {}})
    monkeypatch.setattr(server, 'update_dataset', lambda **_k: {
        'snapshot_id': 'market-v2', 'publicationStatus': 'PUBLISHED',
        'etfLatestTradeDate': '20261118', 'indexLatestTradeDate': '20261118'})
    def supplemental(database, through, **_kwargs):
        calls.append((database, through))
        return _subject().run_supplemental(database, through,
            industry_sync=lambda **_k: [{'added': 1, 'revised': 0, 'last': '20261118'}],
            credential_check=lambda: None)
    monkeypatch.setattr(server, 'run_supplemental', supplemental, raising=False)
    response = TestClient(server.app).post('/api/jobs/update')
    assert response.status_code == 202
    detail = get_job_detail(tmp_path, response.json()['job_id'])
    assert calls == [(tmp_path / 'market.db', '20261118')]
    by_id = {row['dataset_id']: row for row in detail['datasets']}
    assert set(by_id) >= {'etf_prices', 'index_prices', 'industry_total_return', 'wind_all_a'}
    assert detail['state'] == 'PARTIAL'
    assert by_id['industry_total_return']['state'] == 'PUBLISHED'
    assert by_id['wind_all_a']['reason_code'] == 'SKIPPED_MISSING_CREDENTIAL'


def test_daily_uses_same_supplemental_result_model(tmp_path, monkeypatch):
    database = tmp_path / 'market.db'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE index_prices(index_code TEXT,trade_date TEXT)')
        db.executemany('INSERT INTO index_prices VALUES (?,?)', [(code, '20261117') for code in INDEXES])
    monkeypatch.setattr(daily_verified, 'report', lambda *_a: None)
    supplemental = lambda db, through, **_k: _subject().run_supplemental(
        db, through, industry_sync=lambda **_kw: [{'added': 0, 'revised': 0, 'last': '20261117'}],
        credential_check=lambda: None)
    result = daily_verified.run_daily(database=database, data_root=tmp_path, through='20261118',
                                      verifier=lambda *_a, **_k: 0,
                                      publisher=lambda **_k: {'snapshot_id': 'market-v2',
                                        'publicationStatus': 'PUBLISHED'},
                                      supplemental_runner=supplemental)
    by_id = {row['dataset_id']: row for row in result['datasets']}
    assert set(by_id) >= {'etf_prices', 'index_prices', 'industry_total_return', 'wind_all_a'}
    assert by_id['wind_all_a']['reason_code'] == 'SKIPPED_MISSING_CREDENTIAL'
    assert result['overall_state'] == 'PARTIAL'


def test_daily_market_failure_keeps_four_dataset_results_and_supplemental_success(tmp_path, monkeypatch):
    database = tmp_path / 'market.db'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE index_prices(index_code TEXT,trade_date TEXT)')
        db.executemany('INSERT INTO index_prices VALUES (?,?)', [(code, '20261117') for code in INDEXES])
    monkeypatch.setattr(daily_verified, 'report', lambda *_a: None)
    supplemental = lambda db, through, **_k: _subject().run_supplemental(
        db, through, industry_sync=lambda **_kw: [{'added': 1, 'revised': 0, 'last': '20261118'}],
        credential_check=lambda: None)
    result = daily_verified.run_daily(database=database, data_root=tmp_path, through='20261118',
                                      verifier=lambda *_a, **_k: 0,
                                      publisher=lambda **_k: (_ for _ in ()).throw(TimeoutError('source')),
                                      supplemental_runner=supplemental)
    by_id = {row['dataset_id']: row for row in result['datasets']}
    assert set(by_id) == {'etf_prices', 'index_prices', 'industry_total_return', 'wind_all_a'}
    assert result['publication']['status'] == 'WITHHELD'
    assert by_id['etf_prices']['state'] == by_id['index_prices']['state'] == 'FAILED'
    assert by_id['industry_total_return']['state'] == 'PUBLISHED'


def test_manual_market_failure_keeps_independent_supplemental_results(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'DATA_ROOT', tmp_path)
    monkeypatch.setattr(server, 'DATABASE_PATH', tmp_path / 'market.db')
    monkeypatch.setattr(server, 'run_daily', lambda **_k: {'through': '20261118', 'indexes': {}})
    monkeypatch.setattr(server, 'update_dataset', lambda **_k: (_ for _ in ()).throw(TimeoutError('source')))
    monkeypatch.setattr(server, 'run_supplemental', lambda database, through, **_k: _subject().run_supplemental(
        database, through, industry_sync=lambda **_k: [{'added': 1, 'revised': 0, 'last': through}],
        credential_check=lambda: None))
    response = TestClient(server.app).post('/api/jobs/update')
    assert response.status_code == 202
    detail = get_job_detail(tmp_path, response.json()['job_id'])
    by_id = {row['dataset_id']: row for row in detail['datasets']}
    assert set(by_id) >= {'etf_prices', 'index_prices', 'industry_total_return', 'wind_all_a'}
    assert by_id['etf_prices']['state'] == by_id['index_prices']['state'] == 'FAILED'
    assert by_id['industry_total_return']['state'] == 'PUBLISHED'


def test_manual_update_reports_withheld_index_candidate_as_partial(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'DATA_ROOT', tmp_path)
    monkeypatch.setattr(server, 'DATABASE_PATH', tmp_path / 'market.db')
    monkeypatch.setattr(server, 'run_daily', lambda **_k: {'through': '20261118', 'indexes': {}})
    monkeypatch.setattr(server, 'update_dataset', lambda **_k: {
        'snapshot_id': 'market-v2', 'publicationStatus': 'UNCHANGED',
        'etfLatestTradeDate': '20261118', 'indexLatestTradeDate': '20261118',
        'sourceIssues': [{'kind': 'index', 'symbol': 'H00300', 'trade_date': '20261118',
                          'issue_code': 'REFERENCE_GATE_NO_REFERENCE'}]})
    monkeypatch.setattr(server, 'run_supplemental', lambda *_a, **_k: [])
    response = TestClient(server.app).post('/api/jobs/update')
    detail = get_job_detail(tmp_path, response.json()['job_id'])
    by_id = {row['dataset_id']: row for row in detail['datasets']}
    assert detail['state'] == 'PARTIAL'
    assert by_id['etf_prices']['state'] == 'NO_NEW_ROWS'
    assert by_id['index_prices']['state'] == 'PARTIAL'
    assert by_id['index_prices']['reason_code'] == 'REFERENCE_GATE_NO_REFERENCE'
    assert by_id['index:H00300']['state'] == 'FAILED'


def test_repeated_same_day_supplemental_run_reports_no_new_rows(tmp_path):
    calls = []
    def industry(**_kwargs):
        calls.append('industry')
        return [{'added': 1 if len(calls) == 1 else 0, 'revised': 0, 'last': '20261118'}]
    first = _subject().run_supplemental(tmp_path / 'market.db', '20261118',
                                        industry_sync=industry, credential_check=lambda: None)
    second = _subject().run_supplemental(tmp_path / 'market.db', '20261118',
                                         industry_sync=industry, credential_check=lambda: None)
    assert first[0]['state'] == 'PUBLISHED'
    assert second[0]['state'] == 'NO_NEW_ROWS'
    assert first[0]['version'] == second[0]['version'] == '20261118'


def test_industry_partial_success_preserves_series_outcomes(tmp_path):
    rows = _subject().run_supplemental(tmp_path / 'market.db', '20261118',
        industry_sync=lambda **_k: [
            {'code': 'H20596', 'state': 'SUCCESS', 'added': 1, 'revised': 0, 'last': '20261118'},
            {'code': 'H00819', 'state': 'FAILED', 'reasonCode': 'UPSTREAM_TIMEOUT',
             'added': 0, 'revised': 0, 'last': '20261117'}],
        credential_check=lambda: None)
    industry = rows[0]
    assert industry['state'] == 'PARTIAL'
    assert industry['publication_status'] == 'PARTIAL'
    assert industry['verification_status'] == 'PARTIAL'
    assert industry['reason_code'] == 'UPSTREAM_TIMEOUT'
    assert [row['state'] for row in industry['series']] == ['SUCCESS', 'FAILED']


def test_legacy_manual_update_keeps_response_and_exposes_four_dataset_results(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'DATA_ROOT', tmp_path)
    monkeypatch.setattr(server, 'DATABASE_PATH', tmp_path / 'market.db')
    monkeypatch.setattr(server, 'update_dataset', lambda **_k: {
        'snapshot_id': 'market-v2', 'publicationStatus': 'PUBLISHED',
        'effectiveEndDate': '20261118', 'etfCount': 1, 'indexCount': 1,
        'strategyCount': 1, 'etfLatestTradeDate': '20261118',
        'indexLatestTradeDate': '20261118'})
    monkeypatch.setattr(server, 'run_supplemental', lambda db, through, **_k: _subject().run_supplemental(
        db, through, industry_sync=lambda **_kw: [{'added': 1, 'revised': 0, 'last': through}],
        credential_check=lambda: None))
    monkeypatch.setattr(server, 'health', lambda: {'state': server.status['state'],
                                                   'summary': server.status['summary']})
    previous = server.status.copy()
    try:
        result = server.update()
        assert result['state'] == 'partial'
        assert {row['dataset_id'] for row in result['summary']['datasets']} == {
            'etf_prices', 'index_prices', 'industry_total_return', 'wind_all_a'}
    finally:
        server.status.update(previous)
