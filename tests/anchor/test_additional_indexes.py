"""Existing published total-return series must be usable in the anchor charts."""
import pytest
from fastapi.testclient import TestClient

from server import app
from scripts.anchor.api import load_snapshot


@pytest.mark.parametrize('code', ['H00821', 'H00918', '932000CNY010', 'H20180', 'H20035'])
def test_additional_total_return_index_uses_published_points_and_full_ma_window(code):
    manifest, snapshot = load_snapshot()
    observations = {row['tradeDate']: row['closeValue'] for row in snapshot['flatRecords']
                    if row['indexCode'] == code}
    days = snapshot['tradingCalendar']['dates'][-1250:]
    expected_ma = sum(observations[day] for day in days) / 1250
    client = TestClient(app)
    response = client.get('/api/anchor/metrics', params={'index_code': code})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload['snapshot_id'] == manifest['snapshot_id']
    item = payload['indexes'][code]
    assert item['return_type'] == 'total_return'
    latest = item['rows'][-1]
    assert latest['tradeDate'] == days[-1]
    assert latest['close'] == observations[days[-1]]
    assert latest['ma'] == pytest.approx(expected_ma)
    assert latest['deviation'] == pytest.approx(latest['close'] / expected_ma - 1)
    assert latest['quality'] == 'READY'
    assert latest['rsi'] is not None
    std = client.get('/api/anchor/metrics', params={'index_code':code,'channel':'std'})
    assert std.status_code == 200
    assert std.json()['indexes'][code]['rows'][-1]['std'] is not None
