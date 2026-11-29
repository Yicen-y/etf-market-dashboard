import json
import math
from datetime import date, timedelta
from pathlib import Path
import subprocess
import shutil

from scripts.config import STRATEGIES
from scripts.prism_metrics import calculate_prism_metrics, trim_to_analysis_ready
from scripts.update_data import complete_metric_rows


ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('ratio', 'ratioMa242', 'ratioUpper242', 'ratioLower242',
          'return40Spread', 'return40Ma242', 'rsi14', 'rsiMa242')


def _fixture():
    days = [(date(2024, 1, 1) + timedelta(days=i)).strftime('%Y%m%d') for i in range(660)]
    metrics = {}
    for pair, strategy in enumerate(STRATEGIES):
        rows = []
        for i, day in enumerate(days):
            a = 100 + i * (0.11 + pair * .004) + 3 * math.sin(i / 9 + pair)
            b = 105 + i * (0.07 + pair * .003) + 2 * math.cos(i / 11 + pair)
            values = {strategy['a']: a, strategy['b']: b}
            if i == 340:
                values.pop(strategy['a'])
            rows.append({'tradeDate': day, 'values': values})
        calculated = calculate_prism_metrics(rows, strategy['a'], strategy['b'], trading_dates=days)
        metrics[strategy['id']] = complete_metric_rows(
            trim_to_analysis_ready(calculated), strategy['a'], strategy['b'])
    return days, metrics


def _frontend(payload):
    result = subprocess.run(['node', str(ROOT / 'tests/prism_frontend_contract.cjs'), str(ROOT / 'web/app.js')],
                            input=json.dumps(payload), text=True, encoding='utf-8', capture_output=True, check=True)
    return json.loads(result.stdout)


def test_all_eight_configured_prisms_consume_every_backend_metric_without_rewarming():
    days, metrics = _fixture()
    for end in (days[-1], days[380]):
        actual = _frontend({'strategies': STRATEGIES, 'strategyMetrics': metrics, 'rawRecords': [],
                            'benchmarkDate': days[300], 'endDate': end})
        for strategy in STRATEGIES:
            code = strategy['id']
            expected = [row for row in metrics[code] if row['tradeDate'] <= end]
            rows = actual[code].get('rows')
            assert rows is not None, (code, actual[code])
            assert [row['tradeDate'] for row in rows] == [row['tradeDate'] for row in expected]
            for observed, authoritative in zip(rows, expected):
                for field in FIELDS:
                    left, right = observed.get(field), authoritative.get(field)
                    assert (left is None) == (right is None), (code, field, authoritative['tradeDate'])
                    if right is not None:
                        assert abs(left - right) <= 1e-10, (code, field, authoritative['tradeDate'])


def test_missing_published_metrics_cannot_fall_back_to_frontend_calculation():
    days, metrics = _fixture()
    metrics.pop(STRATEGIES[0]['id'])
    actual = _frontend({'strategies': STRATEGIES, 'strategyMetrics': metrics, 'rawRecords': [],
                        'benchmarkDate': days[300], 'endDate': days[-1]})
    assert '后端' in actual[STRATEGIES[0]['id']]['error']


def test_copied_published_snapshot_matches_all_eight_visible_history_rows(tmp_path):
    days, metrics = _fixture()
    source = tmp_path / 'published-index-prices.json'
    source.write_text(json.dumps({
        'strategies': STRATEGIES, 'strategyMetrics': metrics,
        'records': [], 'latestTradeDate': days[-1],
    }), encoding='utf-8')
    snapshot = tmp_path / 'index_prices.json'
    shutil.copyfile(source, snapshot)
    result = subprocess.run(['node', str(ROOT / 'tests/prism_snapshot_audit.cjs'),
                             str(ROOT / 'web/app.js'), str(snapshot)],
                            text=True, encoding='utf-8', capture_output=True, check=True)
    summary = json.loads(result.stdout)
    assert {item['id'] for item in summary} == {item['id'] for item in STRATEGIES}
    assert all(item['checked'] == item['rows'] * len(FIELDS) for item in summary)
