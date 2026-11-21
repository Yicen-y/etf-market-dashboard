from contextlib import nullcontext
import hashlib
import inspect
import json
import sqlite3
from datetime import date, timedelta

import pytest

from scripts import update_data
from scripts.storage import init_reliability_schema, publish_snapshot
from scripts import index_verification
from scripts.config import INDEXES, PRODUCTS
from scripts.fetch_data import FetchResult


def test_formal_update_defaults_to_reference_gate():
    assert inspect.signature(update_data.update_dataset).parameters['require_reference_verification'].default is True
    assert inspect.signature(update_data._update_dataset).parameters['require_reference_verification'].default is True


def test_disabling_reference_gate_never_reaches_market_release(tmp_path, monkeypatch):
    manifest = tmp_path / 'current_manifest.json'
    manifest.write_text('{"snapshot_id":"old"}', encoding='utf-8')
    monkeypatch.setattr(update_data, 'DATA_PATH', tmp_path / 'etf_prices.json')
    monkeypatch.setattr(update_data, 'DATABASE_PATH', tmp_path / 'etf_market.db')
    monkeypatch.setattr(update_data, '_exclusive_update', lambda _root: nullcontext())
    monkeypatch.setattr(update_data, 'recover_prepared_release', lambda *_: {'state': 'OK'})
    monkeypatch.setattr(update_data, '_update_dataset', lambda *_a, **_k: {'snapshot_id': 'unsafe'})
    with pytest.raises(ValueError, match='reference verification'):
        update_data.update_dataset(require_reference_verification=False)
    assert manifest.read_text(encoding='utf-8') == '{"snapshot_id":"old"}'


def test_private_update_also_rejects_disabled_gate_before_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(update_data, 'DATA_PATH', tmp_path / 'etf_prices.json')
    monkeypatch.setattr(update_data, 'DATABASE_PATH', tmp_path / 'etf_market.db')
    monkeypatch.setattr(update_data, 'read_records', lambda *_: (_ for _ in ()).throw(AssertionError('fetch started')))
    with pytest.raises(ValueError, match='reference verification'):
        update_data._update_dataset(require_reference_verification=False)


def test_cli_formal_modes_always_request_reference_gate(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(update_data, 'DATA_PATH', tmp_path / 'etf_prices.json')
    monkeypatch.setattr(update_data, 'DATABASE_PATH', tmp_path / 'market.db')
    monkeypatch.setattr(update_data, 'update_dataset', lambda **kwargs: (
        calls.append(kwargs) or {'publicationStatus': 'UNCHANGED'}))
    for args in ([], ['--index-only'], ['--h00922-only'],
                 ['--require-reference-verification']):
        update_data.main(args)
    assert len(calls) == 4
    assert all(call['require_reference_verification'] is True for call in calls)
    capsys.readouterr()


def test_blocked_candidate_evidence_survives_unchanged_release(tmp_path):
    database = tmp_path / 'market.db'
    init_reliability_schema(database)
    with sqlite3.connect(database) as db:
        index_verification.migrate(db)
        db.execute("INSERT INTO index_prices VALUES ('20261117','H00300',5990,'approved','first')")
    manifest = tmp_path / 'current_manifest.json'
    manifest.write_text('{"snapshot_id":"approved"}', encoding='utf-8')
    raw = [{'symbol': 'H00300', 'kind': 'index', 'trade_date': '20261118',
            'value_raw': '5991', 'unit_raw': 'index_point', 'provider': 'CSI official HTTP',
            'upstream_publisher': 'CSI', 'fetch_batch_id': 'candidate'}]
    issues = [{'symbol': 'H00300', 'kind': 'index', 'trade_date': '20261118',
               'issue_code': 'REFERENCE_GATE_NO_REFERENCE', 'batch_id': 'candidate'}]
    update_data.record_unpublished_evidence(database, raw, issues)
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM raw_observations WHERE fetch_batch_id='candidate'").fetchone()[0] == 1
        assert db.execute("SELECT issue_code FROM quality_issues WHERE batch_id='candidate'").fetchone()[0] == 'REFERENCE_GATE_NO_REFERENCE'
        assert db.execute("SELECT close_price FROM etf_prices").fetchone() is None
        assert db.execute("SELECT close_value FROM index_prices").fetchone()[0] == 5990
    assert manifest.read_text(encoding='utf-8') == '{"snapshot_id":"approved"}'


def test_reference_rejections_are_returned_in_public_source_issues():
    issues = [{'symbol': 'H00300', 'kind': 'index', 'trade_date': '20261118',
               'issue_code': 'REFERENCE_GATE_MISMATCH'},
              {'symbol': '510330', 'kind': 'etf', 'trade_date': '20261118',
               'issue_code': 'SOURCE_TRAILING_UNAVAILABLE'},
              {'symbol': 'H00300', 'kind': 'index', 'trade_date': '20261117',
               'issue_code': 'LEGACY_INVALID_OBSERVATION'}]
    assert [row['issue_code'] for row in update_data.reported_source_issues(issues)] == [
        'REFERENCE_GATE_MISMATCH', 'SOURCE_TRAILING_UNAVAILABLE']


@pytest.mark.parametrize('scenario,expected', [
    ('no_reference', 'NO_REFERENCE'),
    ('identity_conflict', 'IDENTITY_CONFLICT'),
    ('point_mismatch', 'MISMATCH'),
])
def test_rejected_index_candidate_keeps_formal_market_and_manifest(tmp_path, scenario, expected):
    database = tmp_path / 'market.db'
    init_reliability_schema(database)
    raw_file = tmp_path / 'reference.raw'
    raw_file.write_bytes(b'official CSI response')
    digest = hashlib.sha256(raw_file.read_bytes()).hexdigest()
    with sqlite3.connect(database) as db:
        index_verification.migrate(db)
        db.execute("INSERT INTO index_prices VALUES ('20261117','H00300',5990,'approved','first')")
        db.execute("INSERT INTO index_verification_runs VALUES ('run','verify-daily','now','{}','COMPLETED',NULL)")
        if scenario != 'no_reference':
            db.execute('INSERT INTO index_reference_batches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       ('batch', 'run', 'H00300', 'CSI official HTTP', 'CSI', '{}', 'now',
                        digest, str(raw_file), json.dumps({'observed': {
                            'code': 'H00300', 'return_type': 'total_return', 'currency': 'CNY',
                            'publisher': 'CSI', 'base_date': '20041231'}}),
                        '20261118', '20261118', 'FETCHED'))
            db.execute("INSERT INTO index_reference_observations VALUES ('batch','20261118',0,5990,NULL)")
    manifest = tmp_path / 'current_manifest.json'
    manifest.write_text('{"snapshot_id":"approved"}', encoding='utf-8')
    candidate = {'indexCode': 'H00300', 'tradeDate': '20261118',
                 'closeValue': 5991 if scenario == 'point_mismatch' else 5990}
    if scenario == 'identity_conflict':
        candidate['candidate_price_basis'] = 'PRICE_INDEX'
    assert index_verification.gate_index_candidates(database, [candidate]) == [
        ('H00300', '20261118', expected)]
    issue = {'symbol': 'H00300', 'kind': 'index', 'trade_date': '20261118',
             'issue_code': f'REFERENCE_GATE_{expected}', 'batch_id': 'candidate'}
    update_data.record_unpublished_evidence(database, [{
        'symbol': 'H00300', 'kind': 'index', 'trade_date': '20261118',
        'value_raw': str(candidate['closeValue']), 'unit_raw': 'index_point',
        'provider': 'CSI official HTTP', 'upstream_publisher': 'CSI',
        'fetch_batch_id': 'candidate'}], [issue])
    with sqlite3.connect(database) as db:
        assert db.execute('SELECT MAX(trade_date),MAX(close_value) FROM index_prices').fetchone() == ('20261117', 5990.0)
        assert db.execute("SELECT COUNT(*) FROM raw_observations WHERE fetch_batch_id='candidate'").fetchone()[0] == 1
        assert db.execute("SELECT issue_code FROM quality_issues WHERE batch_id='candidate'").fetchone()[0] == issue['issue_code']
    assert manifest.read_text(encoding='utf-8') == '{"snapshot_id":"approved"}'


@pytest.mark.parametrize('scenario,expected', [
    ('no_reference', 'NO_REFERENCE'),
    ('identity_conflict', 'IDENTITY_CONFLICT'),
    ('point_mismatch', 'MISMATCH'),
])
def test_formal_updater_preserves_old_snapshot_for_only_unverified_new_index_point(
        tmp_path, monkeypatch, scenario, expected):
    """Exercise the real updater loop against synthetic history and a temp market DB."""
    database = tmp_path / 'market.db'
    init_reliability_schema(database)
    with sqlite3.connect(database) as db:
        index_verification.migrate(db)
        db.execute("INSERT INTO index_prices VALUES ('20261117','H00300',5990,'approved','first')")
        if scenario != 'no_reference':
            archive = tmp_path / 'reference.raw'
            archive.write_bytes(b'official reference')
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            db.execute("INSERT INTO index_verification_runs VALUES ('run','verify-daily','now','{}','COMPLETED',NULL)")
            db.execute('INSERT INTO index_reference_batches VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       ('batch', 'run', 'H00300', 'CSI official HTTP', 'CSI', '{}', 'now',
                        digest, str(archive), json.dumps({'observed': {
                            'code': 'H00300', 'return_type': 'total_return', 'currency': 'CNY',
                            'publisher': 'CSI', 'base_date': '20041231'}}),
                        '20261118', '20261118', 'FETCHED'))
            db.execute('INSERT INTO index_reference_observations VALUES (?,?,?,?,?)',
                       ('batch', '20261118', 0, 5990 if scenario == 'point_mismatch' else 5991, None))
    publish_snapshot(tmp_path, 'approved',
                     {'snapshot_id': 'approved', 'records': [], 'flatRecords': []},
                     {'snapshot_id': 'approved', 'records': [{'tradeDate': '20261117'}],
                      'flatRecords': [{'tradeDate': '20261117', 'indexCode': 'H00300', 'closeValue': 5990.0}]})
    manifest = tmp_path / 'current_manifest.json'
    prior = manifest.read_bytes()
    target = '20261118'
    days = []
    cursor = date(2026, 11, 17)
    while len(days) < 660:
        if cursor.weekday() < 5:
            days.append(cursor.strftime('%Y%m%d'))
        cursor -= timedelta(days=1)
    days.reverse()
    index_rows = [{'tradeDate': day, 'indexCode': code,
                   'closeValue': 1000 + offset * 0.7 + number * 3}
                  for number, code in enumerate(INDEXES) for offset, day in enumerate(days)]
    etf_days = days[-8:] + [target]
    etf_rows = [{'tradeDate': day, 'productCode': code,
                 'closePrice': 1 + number * 0.1 + offset * 0.001}
                for number, code in enumerate(PRODUCTS) for offset, day in enumerate(etf_days)]
    monkeypatch.setattr(update_data, 'DATA_PATH', tmp_path / 'etf_prices.json')
    monkeypatch.setattr(update_data, 'DATABASE_PATH', database)
    monkeypatch.setattr(update_data, 'read_records', lambda *_: etf_rows)
    monkeypatch.setattr(update_data, 'read_index_records', lambda *_: index_rows)
    monkeypatch.setattr(update_data, 'legacy_h00922_recheck_dates', lambda *_: [])
    monkeypatch.setattr(update_data, 'fetch_exchange_trading_dates', lambda *_: days + [target])
    monkeypatch.setattr(update_data, 'extend_exchange_dates_from_issuer', lambda _db, dates, _end: dates)
    monkeypatch.setattr(update_data, 'index_fetch_ranges', lambda *_: [])
    monkeypatch.setattr(update_data, 'fetch_product_history', lambda code, start, end, _key: FetchResult(
        rows=[row for row in etf_rows if row['productCode'] == code and start <= row['tradeDate'] <= end],
        provider='AkShare', upstream='Eastmoney', request={}, raw_bytes=b'etf replay',
        price_basis='UNADJUSTED_CLOSE'))
    def official(code, start, end):
        rows = ([{'tradeDate': target, 'indexCode': code, 'closeValue': 5991.0}]
                if code == 'H00300' else [])
        return FetchResult(rows=rows, provider='CSI official HTTP', upstream='CSI',
                           request={}, raw_bytes=b'index candidate',
                           price_basis='PRICE_INDEX' if scenario == 'identity_conflict'
                           else 'OFFICIAL_DAILY_CLOSE')
    monkeypatch.setattr(update_data, 'fetch_index_history_official', official)
    empty = lambda code, start, end, *_a: FetchResult(
        rows=[], provider='AkShare', upstream='CSI', request={}, raw_bytes=b'')
    monkeypatch.setattr(update_data, 'fetch_index_history_etfirst', empty)
    monkeypatch.setattr(update_data, 'fetch_csi_total_return_history', empty)
    monkeypatch.setattr(update_data, 'fetch_index_history', empty)
    monkeypatch.setattr(update_data, 'same_published_market', lambda *_: 'approved')
    monkeypatch.setattr(update_data, 'sync_nikkei_anchor', lambda: {'status': 'NO_NEW_ROWS'})
    monkeypatch.setattr(update_data, 'publish_snapshot', lambda *_a, **_k: (
        _ for _ in ()).throw(AssertionError('blocked point reached publication')))
    result = update_data.update_dataset(end_date=target, require_reference_verification=True)
    assert result['snapshot_id'] == 'approved' and result['publicationStatus'] == 'UNCHANGED'
    assert any(issue['issue_code'] == f'REFERENCE_GATE_{expected}' and issue['symbol'] == 'H00300'
               for issue in result['sourceIssues'])
    with sqlite3.connect(database) as db:
        assert db.execute('SELECT close_value FROM index_prices WHERE index_code="H00300"').fetchone()[0] == 5990
        assert db.execute("SELECT COUNT(*) FROM raw_observations WHERE symbol='H00300' AND trade_date=?", (target,)).fetchone()[0] == 1
        assert db.execute('SELECT COUNT(*) FROM quality_issues WHERE issue_code=?',
                          (f'REFERENCE_GATE_{expected}',)).fetchone()[0] == 1
    assert manifest.read_bytes() == prior
