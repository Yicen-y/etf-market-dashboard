"""Additional overview datasets beyond the existing guarded market updater."""
from __future__ import annotations

from datetime import date
from pathlib import Path
import sqlite3


def _row(dataset_id: str, label: str, state: str, provider: str, *, added: int = 0,
         revised: int = 0, latest: str | None = None, reason: str | None = None,
         partial_published: bool = False) -> dict:
    return {"dataset_id": dataset_id, "label": label, "state": state,
            "provider": provider, "reason_code": reason, "records_added": added,
            "records_revised": revised, "latest_date": latest,
            "fetch_status": "SKIPPED" if reason == "ALREADY_VERIFIED" else
                            "FAILED" if state == "FAILED" else
                            "SKIPPED" if state == "SKIPPED" else
                            "PARTIAL" if state == "PARTIAL" else "SUCCESS",
            "verification_status": "PARTIAL" if state == "PARTIAL" and partial_published else
                                   "PENDING_VERIFICATION" if state == "PARTIAL" else
                                   "NOT_RUN" if state == "SKIPPED" else
                                   "FAILED" if state == "FAILED" else "PASS",
            "publication_status": "PUBLISHED" if state == "PUBLISHED" else
                                  "PARTIAL" if partial_published else
                                  "UNCHANGED" if state == "NO_NEW_ROWS" else
                                  "SKIPPED" if state == "SKIPPED" else "WITHHELD"}


def _admitted_window(database: Path, code: str, start: date, end: date) -> set[str]:
    """Read the effective, version-bound admission decision for the whole update window."""
    with sqlite3.connect(database) as db:
        expected = {row[0] for row in db.execute(
            'SELECT trade_date FROM sw2021_trade_calendar WHERE trade_date BETWEEN ? AND ?',
            (start.isoformat(), end.isoformat()))}
        admitted = dict(db.execute(
            'SELECT trade_date,release_status FROM sw2021_admitted_daily '
            'WHERE index_code=? AND trade_date BETWEEN ? AND ?',
            (code, start.isoformat(), end.isoformat())))
    if end.isoformat() not in expected or expected - admitted.keys():
        return set()
    return set(admitted.values())


def run_extras(database: Path, through: str, *, flow_update=None, sw_codes=None,
               sw_start=None, sw_collect=None, sw_verify=None, sw_wind_sync=None, sw_calendar_refresh=None,
               strength_refresh=None, on_result=None, include_flow=True, current_sw=()) -> list[dict]:
    """Incrementally refresh shares/NAV/flow and SW candidates; preserve gates.

    SW AkShare collection alone is never treated as verified publication.
    Dividend yield has no call path here.
    """
    from .fund_flow.api import fund_flow_sync
    from .sw2021 import INDUSTRIES, collect_code, incremental_start, migrate, verify_code, load_calendar
    from .sw2021_wind_incremental import sync_code

    flow_update = flow_update or (lambda: fund_flow_sync(overlap_days=5, backfill=False))
    sw_codes = tuple(INDUSTRIES) if sw_codes is None else tuple(sw_codes)
    sw_start = sw_start or incremental_start
    # Injected collectors own their fixture calendar; production uses the real provider.
    sw_calendar_refresh = sw_calendar_refresh or (load_calendar if sw_collect is None else None)
    sw_collect = sw_collect or collect_code
    sw_verify = sw_verify or verify_code
    sw_wind_sync = sw_wind_sync or sync_code
    wind_stop_reason = None
    default_strength_refresh = strength_refresh is None
    release_counts = None
    admission_error = None
    end = date.fromisoformat(f"{through[:4]}-{through[4:6]}-{through[6:]}")
    rows = []
    sw_results = []

    def report(item):
        rows.append(item)
        if on_result is not None:
            on_result(item)

    if include_flow:
        try:
            result = flow_update()
            statuses = result.get("providerStatus", [])
            failed = any(item.get("status") == "failed" for item in statuses)
            warning = result.get("mode") != "already_verified" and (not statuses or bool(result.get("warnings")) or
                       any(item.get("status") != "success" for item in statuses))
            changed = result.get("inserted", 0) + result.get("updated", 0)
            state = "PARTIAL" if warning and changed else "FAILED" if failed or warning else (
                "PUBLISHED" if changed else "NO_NEW_ROWS")
            report(_row("etf_shares_flow", "ETF 份额、NAV 与资金流", state, "existing fund-flow providers",
                             added=result.get("inserted", 0), revised=result.get("updated", 0),
                             latest=result.get("latestTradeDate"),
                             reason="PROVIDER_PARTIAL" if warning else "ALREADY_VERIFIED" if result.get("mode") == "already_verified" else None,
                             partial_published=state == "PARTIAL"))
        except Exception as error:
            report(_row("etf_shares_flow", "ETF 份额、NAV 与资金流", "FAILED",
                             "existing fund-flow providers", reason=type(error).__name__.upper()))
    if sw_codes:
        migrate(database)
        if sw_calendar_refresh is not None:
            with sqlite3.connect(database) as db:
                calendar_latest = db.execute('SELECT MAX(trade_date) FROM sw2021_trade_calendar').fetchone()[0]
            try:
                changed = not calendar_latest or calendar_latest < end.isoformat()
                if changed:
                    sw_calendar_refresh(database)
                with sqlite3.connect(database) as db:
                    calendar_latest = db.execute('SELECT MAX(trade_date) FROM sw2021_trade_calendar').fetchone()[0]
                ready = bool(calendar_latest and calendar_latest >= end.isoformat())
                report(_row('sw2021_calendar','申万交易日历',
                    'PUBLISHED' if ready and changed else 'NO_NEW_ROWS' if ready else 'PARTIAL',
                    'AKShare tool_trade_date_hist_sina',latest=calendar_latest,
                    reason=None if ready else 'TRADING_CALENDAR_STALE'))
            except Exception as error:
                report(_row('sw2021_calendar','申万交易日历','FAILED',
                    'AKShare tool_trade_date_hist_sina',latest=calendar_latest,reason='TRADING_CALENDAR_FETCH_FAILED'))
    for code in sw_codes:
        if code in current_sw:
            report(_row(f"sw2021:{code}", f"申万一级行业 {code}", "NO_NEW_ROWS", "申万准入记录",
                        latest=end.isoformat(), reason="ALREADY_VERIFIED"))
            continue
        try:
            start = sw_start(database, code)
            result = sw_collect(code, database, start=start, end=end)
            wind = ({'state': 'FAILED', 'reason_code': wind_stop_reason} if wind_stop_reason else
                    sw_wind_sync(code, database, end=end))
            if wind.get('state') == 'FAILED' and wind.get('reason_code') not in {'WIND_NO_DATA','WIND_VALIDATION_FAILED'}:
                # Auth/network/backend failures stop the batch. A code-specific empty
                # series or QC rejection is reported locally; it cannot block other codes.
                wind_stop_reason = wind.get('reason_code') or 'WIND_FETCH_FAILED'
            checked = sw_verify(code, database)
            counts = checked.get("status_counts", {})
            if sw_verify is verify_code:
                # Report this update window, rather than unrelated pre-launch single-source history.
                with sqlite3.connect(database) as db:
                    counts = dict(db.execute('SELECT status,COUNT(*) FROM sw2021_verification '
                        'WHERE index_code=? AND trade_date BETWEEN ? AND ? GROUP BY status',
                        (code, start.isoformat(), end.isoformat())))
            verified = bool(counts.get("VERIFIED")) and not any(
                count for status, count in counts.items() if status not in {"VERIFIED", "HISTORICAL_BACKFILL_ONLY"})
            verified = verified and wind.get('state') not in {'FAILED', 'PARTIAL'}
            pending_reason = ('PENDING_WIND_VERIFICATION' if counts.get('WIND_MISSING') or not counts else
                              'SOURCE_VALUE_CONFLICT' if counts.get('CONFLICT') else
                              'SOURCE_QC_BLOCKED' if counts.get('WIND_QC_BLOCKED') or counts.get('QC_BLOCKED') else
                              'WIND_SINGLE_SOURCE_HISTORY' if counts.get('AK_MISSING') else
                              'PENDING_WIND_VERIFICATION')
            latest = end.isoformat() if verified else None
            if sw_verify is verify_code and not wind.get('missing_dates') and wind.get('state') != 'FAILED':
                with sqlite3.connect(database) as db:
                    target = db.execute('SELECT status FROM sw2021_verification WHERE index_code=? AND trade_date=?',
                                        (code, end.isoformat())).fetchone()
                if target and target[0] == 'VERIFIED':
                    latest = end.isoformat()
            added, revised = result.get("inserted", 0), result.get("revised", 0)
            state = ("FAILED" if result.get("status") == "FAILED" else
                     "PARTIAL" if not verified or result.get("status") == "PARTIAL" or wind.get('state') in {'FAILED','PARTIAL'} else
                     "PUBLISHED" if added or revised or wind.get('records_added') else "NO_NEW_ROWS")
            item = _row(f"sw2021:{code}", f"申万一级行业 {code}", state,
                        "AkShare / 申万研究；Wind CLI 增量核验",
                        added=added + wind.get('records_added', 0), revised=revised,
                        latest=latest,
                        reason=wind.get('reason_code') or (pending_reason if not verified else None))
            report(item)
            if sw_verify is verify_code:
                sw_results.append((code, start, wind, item))
        except Exception as error:
            report(_row(f"sw2021:{code}", f"申万一级行业 {code}", "FAILED",
                             "AkShare / 申万研究", reason=type(error).__name__.upper()))
    if default_strength_refresh and set(sw_codes) == set(INDUSTRIES) and set(sw_codes) <= set(current_sw):
        with sqlite3.connect(database) as db:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='sw2021_strength_release'").fetchone()
            released = ({row[0] for row in db.execute(
                "SELECT index_code FROM sw2021_strength_release WHERE ranking_type='OFFICIAL' "
                "AND calculation_status='PASS' AND decision_status='PUBLISHED' AND trade_date=?",
                (end.isoformat(),))} if exists else set())
        if set(INDUSTRIES) <= released:
            for dataset_id, label in (("sw2021_admission", "申万行业数据准入"),
                                      ("industry_strength", "行业强弱指标（准入版）")):
                report(_row(dataset_id, label, "NO_NEW_ROWS", "admitted SW2021 history",
                            latest=end.isoformat(), reason="ALREADY_VERIFIED"))
            return rows
    if default_strength_refresh and sw_codes:
        try:
            from .sw2021_admission import sync as admission_sync
            from .industry_strength_release import refresh as release_refresh
            admitted = admission_sync(database)
            for code, start, wind, item in sw_results:
                if item['state'] == 'FAILED' or wind.get('state') in {'FAILED', 'PARTIAL'}:
                    continue
                statuses = _admitted_window(database, code, start, end)
                if not statuses:
                    continue
                policy = 'POLICY_APPROVED_WIND' in statuses
                provider = ('Wind MCP 单源准入' if policy else
                            'Wind / AkShare 人工核验准入' if 'MANUAL_APPROVED' in statuses else
                            'Wind / AkShare 双源核验')
                state = 'PUBLISHED' if item['records_added'] or item['records_revised'] else 'NO_NEW_ROWS'
                item.update(_row(item['dataset_id'], item['label'], state, provider,
                                 added=item['records_added'], revised=item['records_revised'],
                                 latest=end.isoformat(),
                                 reason='WIND_SINGLE_SOURCE_POLICY_ACCEPTED' if policy else None))
                if on_result is not None:
                    on_result(item)
            release_counts = release_refresh(database)
            pending = admitted['statuses'].get('PENDING_MANUAL', 0)
            with sqlite3.connect(database) as db:
                admitted_today = db.execute('SELECT COUNT(*) FROM sw2021_admitted_daily WHERE trade_date=?',
                                            (end.isoformat(),)).fetchone()[0]
                admitted_latest = db.execute('SELECT MAX(trade_date) FROM '
                    '(SELECT trade_date FROM sw2021_admitted_daily GROUP BY trade_date HAVING COUNT(*)=?)',
                    (len(INDUSTRIES),)).fetchone()[0]
            incomplete = admitted_today != len(INDUSTRIES)
            report(_row('sw2021_admission','申万行业数据准入',
                             'SKIPPED' if not admitted['count'] else 'PARTIAL' if pending or incomplete else 'PUBLISHED',
                             'Wind 主源 / AkShare 核验',
                             latest=admitted_latest,
                             reason='NO_SW_DATA' if not admitted['count'] else 'CURRENT_SW_DATA_MISSING' if incomplete else 'PENDING_MANUAL_REVIEW' if pending else None))
        except Exception as error:
            admission_error = type(error).__name__.upper()
            report(_row('sw2021_admission','申万行业数据准入','FAILED',
                             'Wind 主源 / AkShare 核验',reason=admission_error))
    if default_strength_refresh:
        if release_counts is None:
            report(_row('industry_strength','行业强弱指标（准入版）',
                             'FAILED' if admission_error else 'SKIPPED',
                             'admitted SW2021 history',reason=admission_error or 'NO_SW_UPDATE'))
        else:
            with sqlite3.connect(database) as db:
                official_date = db.execute("SELECT MAX(trade_date) FROM sw2021_strength_release WHERE ranking_type='OFFICIAL'").fetchone()[0]
                candidate_date = db.execute("SELECT MAX(trade_date) FROM sw2021_strength_release WHERE ranking_type='CANDIDATE'").fetchone()[0]
            behind = not official_date or official_date < end.isoformat()
            pending = behind or bool(candidate_date and candidate_date > official_date)
            changed = sum(release_counts.values())
            report(_row('industry_strength','行业强弱指标（准入版）',
                             'SKIPPED' if not candidate_date else 'PARTIAL' if pending else 'PUBLISHED' if changed else 'NO_NEW_ROWS',
                             'admitted SW2021 history',added=changed,
                             latest=official_date,
                             reason='NO_RS_INPUT' if not candidate_date else 'INCOMPLETE_SW_UNIVERSE' if behind else 'PENDING_MANUAL_REVIEW' if pending else None,
                             partial_published=bool(official_date) and pending))
    else:
        try:
            count = strength_refresh(database)
            state = 'PUBLISHED' if count else 'NO_NEW_ROWS'
            report(_row("industry_strength", "行业强弱指标", state,
                             "injected test/history refresh", added=count))
        except Exception as error:
            report(_row("industry_strength", "行业强弱指标", "FAILED",
                             "approved SW2021 history", reason=type(error).__name__.upper()))
    return rows
