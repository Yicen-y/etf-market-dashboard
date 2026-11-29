import sqlite3

import pytest

from scripts.nasdaq_premium_view import load
from scripts.nasdaq_wind_premium import SCHEMA


def fixture_db(tmp_path):
    path = tmp_path / 'market.db'
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)
        db.executemany('INSERT INTO nasdaq_wind_premium_universe VALUES (?,?,?,?,?,?)', [
            ('513100.SH', '甲ETF', '2013-05-15', 'NDX.GI', 'Wind MCP', '2026-01-01'),
            ('159941.SZ', '乙ETF', '2015-07-13', 'NDX.GI', 'Wind MCP', '2026-01-01')])
        db.executemany('INSERT INTO nasdaq_wind_premium_fetches VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', [
            (f'r{i}', code, '2026-01-02' if i == 3 else '2026-01-01', '2026-01-02', f'2026-01-0{i}T00:00:00', 'raw', 'hash', 1, 'FETCHED_UNVERIFIED', None, 'v1', label)
            for i, (code, label) in enumerate([('513100.SH', '折溢价率'), ('159941.SZ', 'IOPV溢折率'), ('513100.SH', '折溢价率')], 1)])
        db.executemany('INSERT INTO nasdaq_wind_premium_candidates VALUES (?,?,?,?,?,?,?,?,?)', [
            ('r1', '513100.SH', '2026-01-02', 1.0, 'UNKNOWN', 'PENDING_BASIS', 'Wind MCP', 'hash', '2026-01-01T00:00:00'),
            ('r2', '159941.SZ', '2026-01-02', 3.0, 'UNKNOWN', 'PENDING_BASIS', 'Wind MCP', 'hash', '2026-01-02T00:00:00'),
            ('r3', '513100.SH', '2026-01-02', 2.0, 'UNKNOWN', 'PENDING_BASIS', 'Wind MCP', 'hash', '2026-01-03T00:00:00')])
    return path


def test_unknown_bases_keep_latest_raw_values_and_withhold_aggregates(tmp_path):
    result = load(fixture_db(tmp_path))
    assert len(result['rows']) == 2
    assert [row['premiumPct'] for row in result['rows']] == [3.0, 2.0]
    assert {row['fieldCategory'] for row in result['rows']} == {'IOPV_LABEL', 'PREMIUM_LABEL'}
    assert result['statistics']['averagePct'] is None
    assert result['statistics']['maximumPct'] is None
    assert result['statistics']['minimumPct'] is None
    assert result['statistics']['observations'] == 2
    assert result['fetchStatus'] == 'FETCHED'
    assert result['qualityStatus'] == 'PENDING_BASIS'
    assert result['basisStatus'] == 'UNKNOWN'
    assert result['aggregationStatus'] == 'WITHHELD_UNKNOWN_BASIS'
    assert len(result['funds']) == 2
    assert result['funds'][0]['firstRawTradeDate'] == '2026-01-02'
    assert result['funds'][0]['lastRawTradeDate'] == '2026-01-02'
    assert result['funds'][0]['storedTradeDays'] == 1
    assert result['pre2019BackfillPending'] == ['159941.SZ', '513100.SH']


def test_fund_and_date_filters_reject_unknown_code(tmp_path):
    path = fixture_db(tmp_path)
    result = load(path, code='513100.SH', start='2026-01-02', end='2026-01-02')
    assert result['statistics']['averagePct'] is None
    assert result['rows'][0]['premiumPct'] == 2.0
    assert result['rows'][0]['fieldLabel'] == '折溢价率'
    assert result['funds'][0]['firstRawTradeDate'] == '2026-01-02'
    outside = load(path, start='2026-01-03', end='2026-01-04')
    assert outside['rows'] == []
    assert outside['funds'][0]['firstRawTradeDate'] == '2026-01-02'
    assert outside['funds'][0]['storedTradeDays'] == 1
    with pytest.raises(ValueError):
        load(path, code='bad')


def test_unknown_basis_history_never_produces_percentiles(tmp_path):
    path = fixture_db(tmp_path)
    with sqlite3.connect(path) as db:
        db.executemany('INSERT INTO nasdaq_wind_premium_candidates VALUES (?,?,?,?,?,?,?,?,?)', [
            ('r1', '513100.SH', '2026-01-01', 4.0, 'UNKNOWN', 'PENDING_BASIS', 'Wind MCP', 'hash', '2026-01-01T00:00:00'),
            ('r2', '159941.SZ', '2026-01-01', 4.0, 'UNKNOWN', 'PENDING_BASIS', 'Wind MCP', 'hash', '2026-01-02T00:00:00'),
            ('r1', '513100.SH', '2026-01-03', 2.0, 'UNKNOWN', 'PENDING_BASIS', 'Wind MCP', 'hash', '2026-01-01T00:00:00'),
            ('r2', '159941.SZ', '2026-01-03', 1.0, 'UNKNOWN', 'PENDING_BASIS', 'Wind MCP', 'hash', '2026-01-02T00:00:00')])
    fund = load(path, code='513100.SH')
    assert [row['premiumPct'] for row in fund['rows']] == [4.0, 2.0, 2.0]
    assert all(row['percentilePct'] is None for row in fund['rows'])
    assert all(row['historySampleCount'] == 0 for row in fund['rows'])
    market = load(path)
    assert all('averagePercentilePct' not in row for row in market['rows'])
    selected = load(path, code='513100.SH', start='2026-01-03', end='2026-01-03')
    assert selected['rows'][0]['premiumPct'] == 2.0
    assert selected['rows'][0]['percentilePct'] is None


def test_backfill_status_requires_successful_coverage_from_listing(tmp_path):
    path = fixture_db(tmp_path)
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO nasdaq_wind_premium_fetches VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   ('early-failed', '513100.SH', '2013-05-15', '2018-12-31',
                    '2026-01-04', 'raw', 'hash', 0, 'FAILED', 'NETWORK_ERROR', 'v1', None))
    assert '513100.SH' in load(path)['pre2019BackfillPending']
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO nasdaq_wind_premium_fetches VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                   ('early-ok', '513100.SH', '2013-05-15', '2018-12-31',
                    '2026-01-05', 'raw', 'hash', 1, 'FETCHED_UNVERIFIED', None, 'v1', '折溢价率'))
    result = load(path)
    assert result['pre2019BackfillPending'] == ['159941.SZ']
    assert next(f for f in result['funds'] if f['code'] == '513100.SH')['pre2019BackfillStatus'] == 'COMPLETE'
