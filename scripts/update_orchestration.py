"""Shared, independently reported supplemental market update tasks.

The existing provider and quality gates remain inside each dataset's sync.
These datasets have independent SQLite versions, not the ETF/index snapshot ID.
"""
from __future__ import annotations

from pathlib import Path
from datetime import date
import sqlite3
from time import monotonic

from .industry_total_return_sync import sync as sync_industry_total_return
from .wind_alla_incremental import _calendar_dates, incremental_update
from .wind_credentials import get_authorization


DATASETS = (
    ('etf_prices', 'ETF 行情'),
    ('index_prices', '主指数行情'),
    ('industry_total_return', '行业全收益指数'),
    ('wind_all_a', '万得全A'),
    ('nasdaq_premium', '纳指100 ETF 溢价率'),
)


def _latest(database: Path, table: str, code_column: str | None = None, code: str | None = None) -> str | None:
    if not database.exists():
        return None
    try:
        with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
            if code_column:
                return db.execute(f'SELECT MAX(trade_date) FROM {table} WHERE {code_column}=?', (code,)).fetchone()[0]
            return db.execute(f'SELECT MAX(trade_date) FROM {table}').fetchone()[0]
    except sqlite3.Error:
        return None


def _reason(error: Exception) -> str:
    if isinstance(error, TimeoutError):
        return 'UPSTREAM_TIMEOUT'
    if isinstance(error, (ConnectionError, OSError)):
        return 'SOURCE_UNAVAILABLE'
    if isinstance(error, ValueError):
        return 'VALIDATION_FAILED'
    return 'FETCH_OR_VALIDATION_FAILED'


def _wind_failure_reason(database: Path, error: Exception) -> str:
    """Expose the classified audit reason, without leaking the raw response."""
    attempt_id = getattr(error, 'audit_attempt_id', None)
    if attempt_id and database.exists():
        try:
            with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
                row = db.execute('SELECT reason_code FROM wind_index_update_attempts WHERE attempt_id=?',
                                 (attempt_id,)).fetchone()
            if row and row[0]:
                return row[0]
        except sqlite3.Error:
            pass
    return _reason(error)


def _result(dataset_id: str, state: str, provider: str, latest: str | None,
            started: float, *, added: int | None = None, revised: int | None = None,
            reason: str | None = None, error_type: str | None = None) -> dict:
    success = state in {'PUBLISHED', 'NO_NEW_ROWS'}
    return {'dataset_id': dataset_id, 'label': dict(DATASETS)[dataset_id], 'state': state,
            'fetch_status': 'SUCCESS' if success else 'PARTIAL' if state == 'PARTIAL'
                            else 'SKIPPED' if state == 'SKIPPED' else 'FAILED',
            'verification_status': 'PASS' if success else 'PARTIAL' if state == 'PARTIAL'
                                   else 'NOT_RUN' if state == 'SKIPPED' else 'FAILED',
            'publication_status': 'PUBLISHED' if state == 'PUBLISHED' else 'UNCHANGED' if state == 'NO_NEW_ROWS'
                                  else 'PARTIAL' if state == 'PARTIAL' else 'SKIPPED' if state == 'SKIPPED'
                                  else 'WITHHELD',
            'latest_date': latest, 'version': latest, 'provider': provider,
            'reason_code': reason, 'error_type': error_type,
            'records_added': added, 'records_revised': revised,
            'duration_ms': max(0, round((monotonic() - started) * 1000))}


def market_results(summary: dict, *, duration_ms: int = 0) -> list[dict]:
    """Represent the two components of the existing guarded market release."""
    state = ('NO_NEW_ROWS' if summary.get('publicationStatus') == 'UNCHANGED' else
             'PUBLISHED' if summary.get('snapshot_id') else 'FAILED')
    results = []
    for dataset_id, date_key in (('etf_prices', 'etfLatestTradeDate'),
                                 ('index_prices', 'indexLatestTradeDate')):
        kind = 'etf' if dataset_id == 'etf_prices' else 'index'
        issue = next((row for row in summary.get('sourceIssues', []) if row.get('kind') == kind), None)
        lag = (dataset_id == 'index_prices' and summary.get('indexLatestTradeDate')
               and summary.get('etfLatestTradeDate')
               and summary['indexLatestTradeDate'] < summary['etfLatestTradeDate'])
        item_state = 'PARTIAL' if state != 'FAILED' and (issue or lag) else state
        item = _result(dataset_id, item_state, 'per-record provenance', summary.get(date_key),
                       monotonic(), reason=issue.get('issue_code') if issue else
                       'INDEX_BEHIND_ETF' if lag else None)
        item['version'] = summary.get('snapshot_id')
        item['duration_ms'] = duration_ms
        results.append(item)
    return results


def market_failure_results(reason_code: str, *, error_type: str | None = None,
                           duration_ms: int = 0, database: Path | None = None) -> list[dict]:
    """A withheld combined release still has two explicit component outcomes."""
    results = []
    for dataset_id in ('etf_prices', 'index_prices'):
        item = _result(dataset_id, 'FAILED', 'per-record provenance',
                       _latest(database, dataset_id) if database else None, monotonic(),
                       reason=reason_code, error_type=error_type)
        item['duration_ms'] = duration_ms
        results.append(item)
    return results


def run_supplemental(database: Path, through: str, *, overlap_days: int = 7,
                     industry_sync=None, credential_check=None, wind_calendar=None,
                     wind_sync=None, wind_cli_dir: Path | None = None,
                     premium_sync=None, selected=None,
                     task_id: str | None = None, on_result=None) -> list[dict]:
    """Run industry and Wind tasks independently; never publish a guessed source."""
    industry_sync = industry_sync or sync_industry_total_return
    credential_check = credential_check or get_authorization
    wind_calendar = wind_calendar or _calendar_dates
    wind_sync = wind_sync or incremental_update
    wind_cli_dir = wind_cli_dir or Path.home() / '.agents/skills/wind-mcp-skill'
    results = []
    def report(item):
        results.append(item)
        if on_result is not None:
            on_result(item)
    if selected is None or 'industry_total_return' in selected:
        started = monotonic()
        try:
            industry_kwargs = {"task_id": task_id} if task_id else {}
            if selected is not None and industry_sync is sync_industry_total_return:
                industry_kwargs["skip_verified"] = True
            rows = industry_sync(database=database, end=through, overlap_days=overlap_days,
                                 **industry_kwargs)
            successful = [row for row in rows if row.get('state', 'SUCCESS') in {'SUCCESS', 'NO_NEW_DATA'}]
            failed = [row for row in rows if row.get('state') in {'FAILED', 'PENDING_VERIFICATION', 'STALE'}]
            added = sum(row['added'] for row in successful)
            revised = sum(row['revised'] for row in successful)
            latest = max((row.get('last') for row in successful if row.get('last')), default=None) or _latest(database, 'industry_total_return_prices')
            state = ('PARTIAL' if failed and successful else 'FAILED' if failed else
                     'PUBLISHED' if added or revised else 'NO_NEW_ROWS')
            item = _result('industry_total_return', state, 'CSI official HTTP', latest, started,
                           added=added, revised=revised,
                           reason=failed[0].get('reasonCode', 'PENDING_VERIFICATION') if failed else None)
            item['series'] = rows
            report(item)
        except Exception as error:
            report(_result('industry_total_return', 'FAILED', 'CSI official HTTP',
                                   _latest(database, 'industry_total_return_prices'), started,
                                   reason=_reason(error), error_type=type(error).__name__))
    if selected is None or 'wind_all_a' in selected:
        started = monotonic()
        latest_wind = _latest(database, 'wind_index_daily_prices', 'wind_code', '881001.WI')
        try:
            credential = credential_check()
            if not credential:
                report(_result('wind_all_a', 'SKIPPED', 'Wind MCP', latest_wind, started,
                                       reason='SKIPPED_MISSING_CREDENTIAL'))
            else:
                wind_kwargs = {"task_id": task_id} if task_id else {}
                result = wind_sync(database, wind_calendar(),
                                   f'{through[:4]}-{through[4:6]}-{through[6:]}',
                                   skill_dir=wind_cli_dir, **wind_kwargs)
                state = ('NO_NEW_ROWS' if result['status'] == 'UNCHANGED' else
                         'PUBLISHED' if result['status'] == 'PASS' else
                         'PARTIAL' if result['status'] == 'PARTIAL' and result.get('inserted_rows') else 'FAILED')
                item = _result('wind_all_a', state, 'Wind MCP', result.get('latest_date') or latest_wind,
                               started, added=result.get('inserted_rows'),
                               reason=result.get('reason_code') if state == 'PARTIAL' else
                               None if state != 'FAILED' else 'VALIDATION_FAILED')
                if state == 'PARTIAL':
                    item['verification_status'] = 'PASS'
                item['attempt_id'] = result.get('attempt_id')
                report(item)
        except Exception as error:
            item = _result('wind_all_a', 'FAILED', 'Wind MCP', latest_wind, started,
                           reason=_wind_failure_reason(database, error), error_type=type(error).__name__)
            item['attempt_id'] = getattr(error, 'audit_attempt_id', None)
            report(item)
    # The premium series is independent of the guarded market release.  Wind is
    # the sole requested source; a parsed response passes its source check,
    # while the NAV/IOPV denominator remains separately labelled unknown.
    if selected is not None and "nasdaq_premium" not in selected:
        return results
    from .nasdaq_wind_premium import collect as collect_premium
    started = monotonic()
    latest_premium = _latest(database, 'nasdaq_wind_premium_candidates')
    if selected is None and premium_sync is None and latest_premium is None:
        return results
    premium_sync = premium_sync or collect_premium
    try:
        if not credential_check():
            report(_result('nasdaq_premium', 'SKIPPED', 'Wind MCP', latest_premium,
                                   started, reason='SKIPPED_MISSING_CREDENTIAL'))
        else:
            result = premium_sync(database, database.parent, start=date(2013, 5, 15),
                                  end=date.fromisoformat(f'{through[:4]}-{through[4:6]}-{through[6:]}'),
                                  skill_dir=wind_cli_dir)
            added, failed = result.get('inserted', 0), result.get('failed', 0)
            incomplete = bool(failed or result.get('stopped'))
            state = 'PARTIAL' if incomplete and added else 'FAILED' if incomplete else 'PUBLISHED' if added else 'NO_NEW_ROWS'
            latest_premium = _latest(database, 'nasdaq_wind_premium_candidates')
            item = _result('nasdaq_premium', state, 'Wind MCP', latest_premium, started,
                           added=added, reason=result.get('stopped') or 'WIND_FETCH_PARTIAL' if incomplete else None)
            item['basis_status'] = 'UNKNOWN'
            item['source_quality'] = 'PASS' if not incomplete else 'PARTIAL' if added else 'FAILED'
            report(item)
    except Exception as error:
        report(_result('nasdaq_premium', 'FAILED', 'Wind MCP', latest_premium,
                               started, reason=_reason(error), error_type=type(error).__name__))
    return results
