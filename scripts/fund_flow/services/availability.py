"""Source observation dates are separate from successful calculation dates."""
from __future__ import annotations

from collections.abc import Sequence
import sqlite3
from datetime import date
import json
from pathlib import Path


def expected_source_date(connection: sqlite3.Connection, data_root: Path, end: date) -> str | None:
    """Use the covered exchange calendar; otherwise compare observed market days."""
    try:
        payload = json.loads((data_root/'market_calendar.json').read_text(encoding='utf-8'))
        dates = payload['dates']
        if not isinstance(dates,list) or dates != sorted(set(dates)):
            raise ValueError('Invalid calendar')
        parsed = [date.fromisoformat(f'{day[:4]}-{day[4:6]}-{day[6:]}') for day in dates if isinstance(day,str) and len(day)==8]
        if len(parsed)!=len(dates):
            raise ValueError('Invalid calendar dates')
        if payload.get('covered_through','') >= end.strftime('%Y%m%d'):
            return max((day.isoformat() for day in parsed if day<=end),default=None)
    except (OSError,ValueError,TypeError,KeyError):
        pass
    row = connection.execute('SELECT MAX(effective_trade_date) FROM fund_flow_etf_daily_raw WHERE effective_trade_date<=?',(end.isoformat(),)).fetchone()
    return row[0] if row else None


def source_coverage(connection: sqlite3.Connection, codes: Sequence[str]) -> dict:
    result = {code: {'latestShareDate': None, 'latestNavDate': None,
                     'latestCalculatedDate': None} for code in codes}
    if not codes:
        return result
    placeholders = ','.join('?' for _ in codes)
    queries = (
        ('latestShareDate', 'fund_flow_etf_daily_raw', 'effective_trade_date', 'total_share IS NOT NULL'),
        ('latestNavDate', 'fund_flow_nav_daily_raw', 'nav_date', 'nav > 0'),
        ('latestCalculatedDate', 'fund_flow_etf_daily_metrics', 'trade_date', "status='PASS' AND net_flow_yi IS NOT NULL"),
    )
    for key, table, day, condition in queries:
        rows = connection.execute(
            f'SELECT etf_code, MAX({day}) FROM {table} WHERE etf_code IN ({placeholders}) AND {condition} GROUP BY etf_code',
            list(codes),
        )
        for code, latest in rows:
            result[code][key] = latest
    return result
