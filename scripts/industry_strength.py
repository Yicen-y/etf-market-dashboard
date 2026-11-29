"""Guosheng-style cross-sectional relative strength for 31 SW2021 industries.

RS = mean of the 20, 40 and 60 trading-day return percentile ranks.
The historical SW2021 classification before its launch is retrospective.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import threading

from .config import DATABASE_PATH
from .sw2021 import INDUSTRIES, SW2021_INDEX_LAUNCH


WINDOWS = (20, 40, 60)
_refresh_lock = threading.Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS sw2021_industry_strength (
 index_code TEXT NOT NULL, trade_date TEXT NOT NULL, close REAL NOT NULL,
 return_20 REAL NOT NULL, return_40 REAL NOT NULL, return_60 REAL NOT NULL,
 rs_20 REAL NOT NULL, rs_40 REAL NOT NULL, rs_60 REAL NOT NULL,
 rs REAL NOT NULL, rank INTEGER NOT NULL, universe_size INTEGER NOT NULL,
 source_status TEXT NOT NULL, classification_status TEXT NOT NULL,
 calculated_at TEXT NOT NULL,
 PRIMARY KEY(index_code,trade_date)
);
CREATE INDEX IF NOT EXISTS ix_sw2021_strength_date
 ON sw2021_industry_strength(trade_date,rs DESC);
CREATE TABLE IF NOT EXISTS sw2021_strength_source_digests (
 trade_date TEXT PRIMARY KEY, digest TEXT NOT NULL
);
"""


def _percentiles(returns: dict[str, float]) -> dict[str, float]:
    """Average tied ranks mapped to [0, 100], weakest to strongest."""
    ordered = sorted(returns.items(), key=lambda item: item[1])
    n = len(ordered)
    result = {}
    start = 0
    while start < n:
        end = start + 1
        while end < n and ordered[end][1] == ordered[start][1]:
            end += 1
        score = 100 * ((start + end - 1) / 2) / (n - 1) if n > 1 else 50.0
        for code, _ in ordered[start:end]:
            result[code] = score
        start = end
    return result


def calculate(bars: list[sqlite3.Row], calendar: list[str]) -> list[tuple]:
    """Calculate only windows containing every industry on every calendar day."""
    by_code = defaultdict(dict)
    for row in bars:
        code, day, close, release_status, classification_status = row
        if code in INDUSTRIES and close is not None and close > 0:
            by_code[code][day] = (float(close), release_status, classification_status)
    if len(by_code) != len(INDUSTRIES):
        return []
    complete = [all(day in by_code[code] for code in INDUSTRIES) for day in calendar]
    missing_prefix = [0]
    for valid in complete:
        missing_prefix.append(missing_prefix[-1] + (not valid))
    computed = []
    for index in range(max(WINDOWS), len(calendar)):
        if missing_prefix[index + 1] != missing_prefix[index - max(WINDOWS)]:
            continue
        day = calendar[index]
        period_returns = {}
        for window in WINDOWS:
            previous = calendar[index - window]
            period_returns[window] = {
                code: by_code[code][day][0] / by_code[code][previous][0] - 1
                for code in INDUSTRIES
            }
        percentiles = {window: _percentiles(period_returns[window]) for window in WINDOWS}
        scores = {code: sum(percentiles[w][code] for w in WINDOWS) / 3 for code in INDUSTRIES}
        ranked = sorted(INDUSTRIES, key=lambda code: (-scores[code], code))
        ranks = {code: next(i for i, candidate in enumerate(ranked, 1)
                            if scores[candidate] == scores[code]) for code in ranked}
        for code in INDUSTRIES:
            close, release, classification = by_code[code][day]
            # Score inputs include four source dates; expose Wind-only inputs.
            input_days = [day, *[calendar[index - w] for w in WINDOWS]]
            input_statuses = {by_code[code][d][1] for d in input_days}
            source_status = ('WIND_ONLY_INPUT' if 'WIND_ONLY' in input_statuses else
                             'MANUAL_INPUT' if 'MANUAL_APPROVED' in input_statuses else
                             'UNVERIFIED_INPUT' if input_statuses != {'VERIFIED'} else 'VERIFIED_INPUTS')
            computed.append((code, day, close,
                             *(period_returns[w][code] for w in WINDOWS),
                             *(percentiles[w][code] for w in WINDOWS),
                             scores[code], ranks[code], len(INDUSTRIES), source_status,
                             classification or ('PRE_SW2021_REVIEW' if day < SW2021_INDEX_LAUNCH else 'SW2021_PERIOD')))
    return computed


def _trading_days(db: sqlite3.Connection, bars: list[sqlite3.Row]) -> tuple[list[str], list[str]]:
    """Keep newer source dates visible when the local trade calendar lags."""
    calendar = [row[0] for row in db.execute('SELECT trade_date FROM sw2021_trade_calendar ORDER BY trade_date')]
    last_calendar_day = calendar[-1] if calendar else None
    source_days = set()
    for code, day, close, *_ in bars:
        if code in INDUSTRIES and close is not None and close > 0:
            source_days.add(day)
    source_only = sorted(day for day in source_days if last_calendar_day and day > last_calendar_day)
    return calendar + source_only, source_only


def refresh(database: Path = DATABASE_PATH, *, rebuild: bool = False) -> int:
    """Recompute from the earliest changed source or calendar date."""
    with _refresh_lock, sqlite3.connect(database, timeout=30) as db:
        db.executescript(SCHEMA)
        bars = db.execute('SELECT index_code,trade_date,close,release_status,classification_status '
                          'FROM sw2021_complete_daily ORDER BY trade_date,index_code').fetchall()
        calendar, _ = _trading_days(db, bars)
        by_day = defaultdict(list)
        for row in bars:
            by_day[row[1]].append(tuple(row))
        digests = {day: sha256(json.dumps(by_day[day], ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
                   for day in calendar}
        previous = dict(db.execute('SELECT trade_date,digest FROM sw2021_strength_source_digests'))
        changed = [day for day in previous.keys() | digests.keys() if previous.get(day) != digests.get(day)]
        if not rebuild and not changed:
            return 0
        first_changed = min(calendar) if rebuild and calendar else min(changed) if changed else None
        rows = [row for row in calculate(bars, calendar) if first_changed is not None and row[1] >= first_changed]
        if first_changed is not None:
            deleted = db.execute('DELETE FROM sw2021_industry_strength WHERE trade_date>=?',
                                 (first_changed,)).rowcount
        else:
            deleted = db.execute('DELETE FROM sw2021_industry_strength').rowcount
        if rows:
            now = datetime.now(timezone.utc).isoformat()
            db.executemany('INSERT OR REPLACE INTO sw2021_industry_strength VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           [(*row, now) for row in rows])
        db.execute('DELETE FROM sw2021_strength_source_digests')
        db.executemany('INSERT INTO sw2021_strength_source_digests VALUES (?,?)', digests.items())
        return len(rows) if rows else deleted


def _ranking_source(ranking_type):
    if ranking_type == 'LEGACY':
        return 'sw2021_industry_strength', 'sw2021_complete_daily', ' WHERE 1=1', ()
    if ranking_type not in ('OFFICIAL', 'CANDIDATE'):
        raise ValueError('未知排名类型')
    view = 'sw2021_admitted_daily' if ranking_type == 'OFFICIAL' else 'sw2021_candidate_daily'
    return 'sw2021_strength_release', view, ' WHERE ranking_type=?', (ranking_type,)


def ranking_input_digest(row):
    # Bind links to the materialized result as well as its observation-day input.
    # A correction within the preceding return window can change the ranking.
    values = (row['input_digest'], row['calculated_at'])
    return sha256(json.dumps(values, separators=(',', ':')).encode()).hexdigest()


def _read_calendar(db, source_view):
    calendar = [row[0] for row in db.execute('SELECT trade_date FROM sw2021_trade_calendar ORDER BY trade_date')]
    tail = calendar[-1] if calendar else ''
    newer = [row[0] for row in db.execute(
        f'SELECT DISTINCT trade_date FROM {source_view} WHERE trade_date>? AND close>0 ORDER BY trade_date',
        (tail,))] if calendar else []
    return calendar + newer, newer


def _revision(db, table, where, args, expected=None):
    state = tuple(db.execute(
        f'SELECT COUNT(*),MAX(calculated_at),MIN(trade_date),MAX(trade_date) FROM {table}{where}', args).fetchone())
    value = sha256(json.dumps(state, separators=(',', ':')).encode()).hexdigest()
    if expected is not None and expected != value:
        raise ValueError('行业数据版本已变化，请重新读取看板')
    return value


def overview(database: Path = DATABASE_PATH, ranking_type: str = 'LEGACY', *, include_history: bool = True) -> dict:
    table, source_view, where, args = _ranking_source(ranking_type)
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        latest = db.execute(f'SELECT MAX(trade_date) FROM {table}{where}', args).fetchone()[0]
        revision = _revision(db, table, where, args)
        calendar, source_only = _read_calendar(db, source_view)
        scored_days = {row[0] for row in db.execute(f'SELECT DISTINCT trade_date FROM {table}{where}', args)}
        uncomputable = [day for day in calendar[max(WINDOWS):] if day not in scored_days]
        quality = 'INCOMPLETE' if uncomputable else 'PASS'
        if latest is None:
            return {'rankingType': ranking_type, 'decisionStatus': 'PUBLISHED' if ranking_type == 'OFFICIAL' else 'RESEARCH_ONLY',
                    'latestTradeDate': None, 'latestExpectedTradeDate': calendar[-1] if calendar else None,
                    'sourceOnlyDates': source_only,
                    'qualityStatus': quality, 'uncomputableDates': uncomputable,
                    'industries': [], 'history': [], 'revision': revision}
        industries = [dict(code=row['index_code'], name=INDUSTRIES[row['index_code']],
                           rs=row['rs'], rank=row['rank'], rs20=row['rs_20'],
                           rs40=row['rs_40'], rs60=row['rs_60'],
                           sourceStatus=row['source_status'])
                      for row in db.execute(f'SELECT * FROM {table}{where} AND trade_date=? ORDER BY rank', (*args, latest))]
        history = defaultdict(dict)
        if include_history:
            for day, code, score in db.execute(f'SELECT trade_date,index_code,rs FROM {table}{where} ORDER BY trade_date,index_code', args):
                history[day][code] = score
        return {'rankingType': ranking_type, 'decisionStatus': 'PUBLISHED' if ranking_type == 'OFFICIAL' else 'RESEARCH_ONLY',
                'latestTradeDate': latest, 'latestExpectedTradeDate': calendar[-1] if calendar else None,
                'sourceOnlyDates': source_only,
                'qualityStatus': quality, 'uncomputableDates': uncomputable, 'industries': industries, 'revision': revision,
                'history': [{'tradeDate': day, 'scores': scores} for day, scores in history.items()],
                'method': '20/40/60交易日涨跌幅分别在31个申万一级行业中做升序百分位排名（并列取平均名次），三项等权平均'}


def series(code: str, database: Path = DATABASE_PATH, ranking_type: str = 'LEGACY',
           observed_date: str | None = None, input_digest: str | None = None, revision: str | None = None) -> dict:
    if code not in INDUSTRIES:
        raise ValueError('未知申万一级行业代码')
    table, source_view, where, args = _ranking_source(ranking_type)
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        revision = _revision(db, table, where, args, revision)
        scored = [dict(tradeDate=row['trade_date'], close=row['close'],
                     return20=row['return_20'], return40=row['return_40'], return60=row['return_60'],
                     rs20=row['rs_20'], rs40=row['rs_40'], rs60=row['rs_60'], rs=row['rs'],
                     rank=row['rank'], sourceStatus=row['source_status'],
                     classificationStatus=row['classification_status'],
                     inputDigest=ranking_input_digest(row) if ranking_type != 'LEGACY' else None,
                     verificationStatus=row['verification_status'] if ranking_type != 'LEGACY' else None)
                for row in db.execute(f'SELECT * FROM {table}{where} AND index_code=? ORDER BY trade_date',
                                      (*args, code))]
        if input_digest:
            context = next((row for row in scored if row['tradeDate'] == observed_date), None)
            if context is None or context['inputDigest'] != input_digest:
                raise ValueError('总览排名版本已变化，请返回总览重新读取')
        calendar = [row[0] for row in db.execute('SELECT trade_date FROM sw2021_trade_calendar ORDER BY trade_date')]
        if calendar:
            calendar += [row[0] for row in db.execute(
                f'SELECT DISTINCT trade_date FROM {source_view} WHERE trade_date>? ORDER BY trade_date',
                (calendar[-1],))]
        source = {row['trade_date']: row for row in db.execute(
            f'SELECT trade_date,close,classification_status FROM {source_view} WHERE index_code=?', (code,))}
        scored_by_day = {row['tradeDate']: row for row in scored}
        first_day = scored[0]['tradeDate'] if scored else calendar[max(WINDOWS)] if len(calendar) > max(WINDOWS) else None
        rows = []
        for day in calendar:
            if first_day is None or day < first_day:
                continue
            if day in scored_by_day:
                rows.append(scored_by_day[day])
                continue
            bar = source.get(day)
            rows.append(dict(tradeDate=day, close=bar['close'] if bar else None,
                             return20=None, return40=None, return60=None,
                             rs20=None, rs40=None, rs60=None, rs=None, rank=None,
                             sourceStatus='INCOMPLETE',
                             classificationStatus=bar['classification_status'] if bar else None))
    return {'code': code, 'name': INDUSTRIES[code], 'rows': rows, 'revision': revision,
            'rankingType': ranking_type, 'decisionStatus': 'PUBLISHED' if ranking_type == 'OFFICIAL' else 'RESEARCH_ONLY',
            'priceBasis': '申万一级行业指数原始收盘点位；未确认为全收益指数',
            'firstTradeDate': scored[0]['tradeDate'] if scored else None,
            'latestTradeDate': scored[-1]['tradeDate'] if scored else None,
            'latestExpectedTradeDate': calendar[-1] if calendar else None,
            'qualityStatus': 'INCOMPLETE' if any(row['rs'] is None for row in rows) else 'PASS'}


def cross_section(day: str, database: Path = DATABASE_PATH, ranking_type: str = 'LEGACY', *,
                  revision: str | None = None, observed_date: str | None = None,
                  input_digest: str | None = None) -> dict:
    if datetime.strptime(day, '%Y-%m-%d').strftime('%Y-%m-%d') != day:
        raise ValueError('观察日必须为 YYYY-MM-DD')
    table, source_view, where, args = _ranking_source(ranking_type)
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        revision = _revision(db, table, where, args, revision)
        if input_digest:
            context = db.execute(f'SELECT * FROM {table}{where} AND trade_date=? LIMIT 1',
                                 (*args, observed_date)).fetchone()
            if ranking_type == 'LEGACY' or context is None or ranking_input_digest(context) != input_digest:
                raise ValueError('总览排名版本已变化，请返回总览重新读取')
        calendar, _ = _read_calendar(db, source_view)
        first = db.execute(f'SELECT MIN(trade_date) FROM {table}{where}', args).fetchone()[0]
        dates = [value for value in calendar if first and value >= first]
        if day not in dates:
            raise ValueError('观察日不在行业 RS 数据范围内')
        index = dates.index(day)
        previous = dates[index - 20] if index >= 20 else None
        rows = db.execute(f'SELECT index_code,trade_date,close,rs_20,rs_40,rs_60,rs,rank '
                          f'FROM {table}{where} AND trade_date IN (?,?) ORDER BY rank,index_code',
                          (*args, day, previous)).fetchall()
        source_rows = db.execute(f'SELECT index_code,trade_date,close FROM {source_view} '
                                 'WHERE trade_date IN (?,?)', (day, previous)).fetchall()
    by_day = {(row['trade_date'], row['index_code']): dict(
        close=row['close'], rs20=row['rs_20'], rs40=row['rs_40'], rs60=row['rs_60'],
        rs=row['rs'], rank=row['rank']) for row in rows}
    for row in source_rows:
        by_day.setdefault((row['trade_date'], row['index_code']), {'close': row['close']})
    entries = [dict(code=code, name=name, current=by_day.get((day, code), {}),
                    previous=by_day.get((previous, code), {})) for code, name in INDUSTRIES.items()]
    entries.sort(key=lambda item: (item['current'].get('rank', float('inf')), item['code']))
    return {'observationDate': day, 'previousDate': previous, 'rankingType': ranking_type,
            'revision': revision, 'industries': entries}
