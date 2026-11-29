"""Fetch missing SW2021 Wind bars before the existing verification/admission gates.

The deployed process calls the installed Wind CLI, never the agent's MCP session.
Source envelopes (including failures) go through the existing audited importer.
"""
from __future__ import annotations

from datetime import date, timedelta
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import uuid

from .sw2021 import INDUSTRIES, START, import_wind, migrate


def _request_start(begin: date, end: date) -> date:
    return max(START, begin - timedelta(days=7)) if begin == end else begin


def fetch_kline(code: str, begin: str, end: str, skill_dir: Path) -> bytes:
    relative = f'scripts/request-sw2021-{uuid.uuid4().hex}.json'
    request_file = skill_dir / relative
    # The upstream sometimes returns an empty singleton interval. Request context
    # while leaving the importer scoped to the original missing date/window.
    request_begin = _request_start(date.fromisoformat(begin), date.fromisoformat(end)).isoformat()
    request = {'windcode': code, 'begin_date': request_begin, 'end_date': end,
               'period': '1d', 'count': 0}
    try:
        request_file.write_text(json.dumps(request), encoding='utf-8')
        result = subprocess.run(['node', 'scripts/cli.mjs', 'call', 'index_data',
                                 'get_index_kline', '@'+relative], cwd=skill_dir,
                                capture_output=True, timeout=90, check=False)
        return result.stdout or json.dumps({'ok': False, 'code': 'WIND_CLI_FAILED',
                                           'message': f'CLI exited {result.returncode} without a receipt'}).encode()
    finally:
        request_file.unlink(missing_ok=True)


def sync_code(code: str, database: Path, *, end: date, fetcher=None, skill_dir=None) -> dict:
    if code not in INDUSTRIES:
        raise ValueError('Unknown SW2021 code')
    migrate(database)
    fetcher = fetcher or fetch_kline
    skill_dir = Path(skill_dir or os.environ.get('WIND_MCP_SKILL_DIR') or
                     Path.home()/'.agents/skills/wind-mcp-skill')
    with sqlite3.connect(database) as db:
        expected = {r[0] for r in db.execute(
            'SELECT trade_date FROM sw2021_trade_calendar WHERE trade_date BETWEEN ? AND ? '
            'UNION SELECT trade_date FROM sw2021_daily WHERE index_code=? AND trade_date BETWEEN ? AND ?',
            (START.isoformat(), end.isoformat(), code, START.isoformat(), end.isoformat()))}
        present = {r[0] for r in db.execute(
            "SELECT trade_date FROM sw2021_wind_daily WHERE index_code=? AND quality_status='QC_PASSED'", (code,))}
    missing = sorted(expected-present)
    result = {'code': code, 'state': 'NO_NEW_ROWS', 'records_added': 0,
              'missing_dates': missing, 'reason_code': None, 'calls': 0}
    if not missing:
        return result
    # Split at already-good observations. Filling an old hole must not replace
    # later source batches or invalidate their version-bound review decisions.
    windows = []
    first = last = None
    for day in sorted(expected):
        value = date.fromisoformat(day)
        if day in present or (first and (value-first).days >= 90):
            if first:
                windows.append((first,last))
                first = last = None
        if day not in present:
            first = first or value
            last = value
    if first:
        windows.append((first,last))
    raw_dir = database.parent/'verification/sw2021/requests'
    raw_dir.mkdir(parents=True, exist_ok=True)
    for begin, finish in windows:
        needed = {day for day in missing if begin.isoformat() <= day <= finish.isoformat()}
        if needed:
            result['calls'] += 1
            envelope = None
            file = raw_dir/f'{code}-{uuid.uuid4().hex}.json'
            try:
                try:
                    raw = fetcher(code+'.SI', begin.isoformat(), finish.isoformat(), skill_dir)
                except Exception as error:
                    reason = 'UPSTREAM_TIMEOUT' if isinstance(error, subprocess.TimeoutExpired) else type(error).__name__.upper()
                    raw = json.dumps({'ok': False, 'code': reason, 'message': 'Wind CLI request failed'}).encode()
                file.write_bytes(raw)
                try:
                    envelope = json.loads(raw)
                except (ValueError, UnicodeError):
                    pass
                imported = import_wind(code, code+'.SI', file, database,
                                       start=_request_start(begin, finish), end=finish, include_dates=needed)
                with sqlite3.connect(database) as db:
                    acquired = {r[0] for r in db.execute(
                        "SELECT trade_date FROM sw2021_wind_daily WHERE index_code=? AND quality_status='QC_PASSED'",
                        (code,))}
                result['records_added'] += len(acquired-present)
                present = acquired
                result['batch_id'] = imported['batch_id']
            except Exception as error:
                reason = (envelope.get('code') if isinstance(envelope, dict) and envelope.get('ok') is False else
                          'WIND_BACKEND_ERROR' if (isinstance(envelope, dict) and envelope.get('isError'))
                              or str(error).startswith('Wind response error:') else
                          'WIND_NO_DATA' if 'empty history' in str(error) else 'WIND_VALIDATION_FAILED')
                result.update(state='FAILED', reason_code=reason, error_type=type(error).__name__)
                break
    result['missing_dates'] = sorted(expected-present)
    if result['state'] != 'FAILED':
        result.update(state='PARTIAL' if result['missing_dates'] else 'UPDATED',
                      reason_code='WIND_TRADING_DATES_MISSING' if result['missing_dates'] else None)
    return result
