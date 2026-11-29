"""Regressions for incomplete breadth responses and evidence aggregation."""
import csv
import json

import pytest

from scripts.market_breadth_report import OUTPUT, build, insert, integer, parse_counts


def table(rows, name='沪深A股破净家数'):
    return {'data': {'data': [{'columns': [{'name': '日期'}, {'name': name}], 'rows': rows}]}}


def test_explicit_zero_survives_and_missing_day_is_not_invented():
    parsed = parse_counts(table([['2007-03-12', 1], ['2007-03-13', 0]]))
    assert parsed['2007-03-13'] == 0
    assert '2007-03-14' not in parsed


@pytest.mark.parametrize('value', [-1, 2.1, None, True])
def test_invalid_counts_are_rejected(value):
    with pytest.raises(ValueError):
        integer(value)


def test_single_exchange_and_entity_list_are_quarantined():
    with pytest.raises(ValueError):
        parse_counts(table([['2007-03-12', 1]], '上海破净家数'))
    with pytest.raises(ValueError):
        parse_counts({'data': {'data': [{'columns': [{'name': 'Wind代码'}, {'name': '市净率'}],
                                       'rows': [['600000.SH', 0.8]]}]}})


def test_conflicting_evidence_stops_publication():
    values = {'2005-01-04': 73}
    insert(values, '2005-01-04', 73)
    with pytest.raises(RuntimeError):
        insert(values, '2005-01-04', 74)


def test_report_csv_agrees_with_raw_evidence(tmp_path):
    import shutil
    shutil.copytree(OUTPUT / 'raw', tmp_path / 'raw')
    summary = build(tmp_path)
    with (tmp_path / 'daily.csv').open(encoding='utf-8-sig', newline='') as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == summary['expected_days']
    assert len({r['date'] for r in rows}) == len(rows)
    assert rows == sorted(rows, key=lambda r:r['date'])
    for row in rows:
        if row['ratio_pct']:
            total = sum(int(row[c]) for c in ('sh_mainboard', 'sz_a', 'star'))
            assert total == int(row['listed_total'])
            assert float(row['ratio_pct']) == pytest.approx(int(row['below_book']) / total * 100)
            assert 0 <= int(row['below_book']) <= total
    january = next(r for r in rows if r['date'] == '2005-01-04')
    assert january['below_book'] == '73'
    assert january['star'] == '0'
    march = next(r for r in rows if r['date'] == '2007-03-13')
    assert march['below_book'] == ''
    assert summary['complete'] is False
    assert summary['full_stats'] is None
    assert summary['last']['ratio_pct'] == pytest.approx(426 / 5225 * 100)
    embedded = (tmp_path / 'report.html').read_text(encoding='utf-8')
    assert '__DATA__' not in embedded and '__ECHARTS__' not in embedded
    assert json.dumps(summary['last'], ensure_ascii=False) in embedded
