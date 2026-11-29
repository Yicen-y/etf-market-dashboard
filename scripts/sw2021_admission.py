"""Version-bound admission of SW2021 Wind and AkShare observations.

This layer never changes source tables or the legacy merged RS series.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3

from .config import DATABASE_PATH
from .sw2021 import INDUSTRIES, SW2021_INDEX_LAUNCH


TOLERANCE = Decimal('0.0001')
WIND_SINGLE_SOURCE_POLICY = 'SW2021_L1_WIND_SINGLE_20261122'
SCHEMA = """
CREATE TABLE IF NOT EXISTS sw2021_admissions (
 index_code TEXT NOT NULL, trade_date TEXT NOT NULL,
 wind_close REAL, ak_close REAL, wind_batch TEXT, ak_batch TEXT,
 wind_qc TEXT, ak_qc TEXT, wind_version TEXT, ak_version TEXT,
 relative_error REAL, candidate_status TEXT NOT NULL, candidate_reason TEXT NOT NULL,
 candidate_source TEXT, candidate_close REAL, candidate_version TEXT NOT NULL,
 admission_status TEXT NOT NULL, approved_source TEXT, approved_close REAL,
 classification_status TEXT NOT NULL, warning TEXT, updated_at TEXT NOT NULL,
 PRIMARY KEY(index_code,trade_date)
);
CREATE INDEX IF NOT EXISTS ix_sw2021_admissions_queue
 ON sw2021_admissions(admission_status,trade_date,candidate_reason);
CREATE TABLE IF NOT EXISTS sw2021_admission_reviews (
 review_id INTEGER PRIMARY KEY AUTOINCREMENT,
 index_code TEXT NOT NULL, trade_date TEXT NOT NULL,
 candidate_version TEXT NOT NULL, action TEXT NOT NULL, selected_source TEXT,
 reason TEXT NOT NULL, evidence TEXT NOT NULL,
 before_status TEXT NOT NULL, after_status TEXT NOT NULL,
 reviewed_at TEXT NOT NULL, review_group TEXT
);
CREATE TABLE IF NOT EXISTS sw2021_admission_policy_events (
 policy_id TEXT PRIMARY KEY, scope TEXT NOT NULL, rule TEXT NOT NULL,
 evidence TEXT NOT NULL, recorded_at TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS sw2021_candidate_daily AS
 SELECT index_code,trade_date,candidate_close AS close,
        candidate_source AS source,candidate_status,admission_status,
        candidate_version,classification_status
 FROM sw2021_admissions WHERE candidate_close IS NOT NULL
   AND admission_status NOT IN ('REJECTED','STALE_SOURCE');
CREATE VIEW IF NOT EXISTS sw2021_admitted_daily AS
 SELECT index_code,trade_date,approved_close AS close,
        approved_source AS source,admission_status AS release_status,
        candidate_version,classification_status
 FROM sw2021_admissions
 WHERE admission_status IN ('AUTO_VERIFIED','MANUAL_APPROVED','POLICY_APPROVED_WIND')
   AND approved_close IS NOT NULL;
"""


def migrate(database: Path = DATABASE_PATH) -> None:
    with sqlite3.connect(database) as db:
        old_view = db.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='sw2021_candidate_daily'").fetchone()
        if old_view and "admission_status NOT IN ('REJECTED','STALE_SOURCE')" not in old_view[0]:
            db.execute('DROP VIEW sw2021_candidate_daily')
        admitted_view = db.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='sw2021_admitted_daily'").fetchone()
        if admitted_view and 'POLICY_APPROVED_WIND' not in admitted_view[0]:
            db.execute('DROP VIEW sw2021_admitted_daily')
        db.executescript(SCHEMA)


def _version(row: sqlite3.Row | None) -> str | None:
    if row is None:
        return None
    fields = ('index_code', 'trade_date', 'open', 'high', 'low', 'close',
              'quality_status', 'batch_id')
    payload = [row[field] for field in fields]
    return sha256(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def _valid(row: sqlite3.Row | None) -> bool:
    return bool(row and row['quality_status'] == 'QC_PASSED'
                and row['close'] is not None and math.isfinite(row['close']) and row['close'] > 0
                and all(row[field] is not None and math.isfinite(row[field]) and row[field] > 0
                        for field in ('open', 'high', 'low'))
                and row['low'] <= min(row['open'], row['close'])
                <= max(row['open'], row['close']) <= row['high'])


def _source_rows(db: sqlite3.Connection) -> tuple[dict, dict, list[str]]:
    db.row_factory = sqlite3.Row
    ak = {(r['index_code'], r['trade_date']): r for r in db.execute('SELECT * FROM sw2021_daily')}
    wind = {(r['index_code'], r['trade_date']): r for r in db.execute('SELECT * FROM sw2021_wind_daily')}
    calendar = [r[0] for r in db.execute('SELECT trade_date FROM sw2021_trade_calendar ORDER BY trade_date')]
    if calendar:
        later = sorted({day for _, day in ak.keys() | wind.keys() if day > calendar[-1]})
        calendar.extend(later)
    return ak, wind, calendar


def _candidates(db: sqlite3.Connection) -> list[dict]:
    ak, wind, calendar = _source_rows(db)
    official_calendar = {r[0] for r in db.execute('SELECT trade_date FROM sw2021_trade_calendar')}
    mapped = {r[0]: r[1] for r in db.execute('SELECT index_code,wind_code FROM sw2021_indices')}
    has_admissions = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sw2021_admissions'").fetchone()
    existing = {(r['index_code'], r['trade_date']): r for r in db.execute('SELECT * FROM sw2021_admissions')} if has_admissions else {}
    has_reviews = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sw2021_admission_reviews'").fetchone()
    reviews = {}
    if has_reviews:
        for item in db.execute('SELECT * FROM sw2021_admission_reviews ORDER BY review_id'):
            reviews[item['index_code'], item['trade_date'], item['candidate_version']] = item
    records = []
    prior = {}
    prior_candidate = {}
    for day in calendar:
        for code in INDUSTRIES:
            a, w = ak.get((code, day)), wind.get((code, day))
            av = _valid(a)
            wv = _valid(w) and mapped.get(code) == code + '.SI'
            warning = None if day in official_calendar else 'CALENDAR_REVIEW'
            selected = None
            candidate_status = 'MISSING'
            reason = 'BOTH_MISSING'
            relative = None
            if (a and a['quality_status'] == 'REVIEW') or (w and w['quality_status'] == 'REVIEW'):
                warning = 'SOURCE_QC_REVIEW'
            for source, row, valid in (('WIND', w, wv), ('AKSHARE', a, av)):
                previous = prior.get((source, code))
                if valid and previous and abs(row['close'] / previous - 1) > .3:
                    warning = 'LARGE_CHANGE_REVIEW'
                if valid:
                    prior[source, code] = row['close']
            if wv and av:
                relative = float(abs(Decimal(str(w['close'])) - Decimal(str(a['close'])))
                                 / abs(Decimal(str(w['close']))))
                if Decimal(str(relative)) <= TOLERANCE and not warning:
                    candidate_status, reason, selected = 'AUTO_VERIFIED', 'DUAL_SOURCE_MATCH', 'WIND'
                else:
                    candidate_status = 'SOURCE_CONFLICT' if Decimal(str(relative)) > TOLERANCE else 'PENDING_MANUAL'
                    reason = 'SOURCE_CONFLICT' if candidate_status == 'SOURCE_CONFLICT' else warning
                    selected = 'WIND'
            elif wv or av:
                selected = 'WIND' if wv else 'AKSHARE'
                candidate_status, reason = 'PENDING_MANUAL', ('WIND_ONLY' if wv else 'AKSHARE_ONLY')
                if warning:
                    reason = warning
                elif wv and a is None and day >= SW2021_INDEX_LAUNCH:
                    candidate_status = 'WIND_ONLY_POLICY'
            elif a or w:
                candidate_status, reason = 'QC_BLOCKED', 'NO_VALID_SOURCE'
            current = w if selected == 'WIND' else a if selected == 'AKSHARE' else None
            previous_choice = prior_candidate.get(code)
            if current is not None:
                if (previous_choice and previous_choice[0] != selected and
                    abs(current['close']/previous_choice[1]-1) > .3):
                    warning = 'SOURCE_SWITCH_REVIEW'
                    if candidate_status in ('AUTO_VERIFIED','WIND_ONLY_POLICY'):
                        candidate_status, reason = 'PENDING_MANUAL', warning
                prior_candidate[code] = (selected,current['close'])
            version = sha256(json.dumps([_version(w), _version(a)], separators=(',', ':')).encode()).hexdigest()
            old = existing.get((code, day))
            if (old and old['candidate_status']=='WIND_ONLY_POLICY' and
                candidate_status=='WIND_ONLY_POLICY' and w and old['wind_close'] is not None and
                old['wind_close'] != w['close']):
                candidate_status, reason, warning = 'PENDING_MANUAL','SOURCE_REVISION_REVIEW','SOURCE_REVISION_REVIEW'
            current_review = reviews.get((code, day, version))
            admission = ('AUTO_VERIFIED' if candidate_status == 'AUTO_VERIFIED' else
                         'POLICY_APPROVED_WIND' if candidate_status == 'WIND_ONLY_POLICY' else
                         'PENDING_MANUAL' if candidate_status not in ('MISSING','QC_BLOCKED') else candidate_status)
            approved_source = 'WIND' if candidate_status in ('AUTO_VERIFIED','WIND_ONLY_POLICY') else None
            if current_review:
                if current_review['action'] == 'APPROVE' and current_review['selected_source'] in ('WIND','AKSHARE'):
                    chosen = w if current_review['selected_source'] == 'WIND' else a
                    if _valid(chosen):
                        admission, approved_source = 'MANUAL_APPROVED', current_review['selected_source']
                elif current_review['action'] == 'REJECT':
                    admission, approved_source = 'REJECTED', None
                elif current_review['action'] == 'DEFER':
                    admission, approved_source = 'DEFERRED', None
            if old and old['admission_status'] == 'MANUAL_APPROVED' and old['candidate_version'] != version:
                warning = warning or 'APPROVAL_STALE'
                if admission == 'PENDING_MANUAL':
                    reason = 'APPROVAL_STALE'
            chosen = w if approved_source == 'WIND' else a if approved_source == 'AKSHARE' else None
            records.append(dict(code=code, name=INDUSTRIES[code], tradeDate=day,
                windClose=w['close'] if w else None, akClose=a['close'] if a else None,
                windBatch=w['batch_id'] if w else None, akBatch=a['batch_id'] if a else None,
                windQc=w['quality_status'] if w else None, akQc=a['quality_status'] if a else None,
                windVersion=_version(w), akVersion=_version(a), version=version,
                relativeError=relative, status=candidate_status, reason=reason,
                selectedSource=selected, candidateClose=current['close'] if current else None,
                admissionStatus=admission, approvedSource=approved_source,
                approvedClose=chosen['close'] if chosen else None,
                classificationStatus=('RETROSPECTIVE_ONLY' if code in ('801960','801970','801980') and day < SW2021_INDEX_LAUNCH
                                      else 'PRE_SW2021_REVIEW' if day < SW2021_INDEX_LAUNCH else 'SW2021_PERIOD'),
                warning=warning))
    return records


def preview(database: Path = DATABASE_PATH) -> dict:
    """Read-only impact preview; no schema changes or approvals."""
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        records = _candidates(db)
        has_rs = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sw2021_industry_strength'").fetchone()
        old_dates = {r[0] for r in db.execute('SELECT DISTINCT trade_date FROM sw2021_industry_strength')} if has_rs else set()
    counts = dict(Counter(r['status'] for r in records))
    admission_counts = dict(Counter(r['admissionStatus'] for r in records))
    approved_days = Counter(r['tradeDate'] for r in records if r['admissionStatus'] in ('AUTO_VERIFIED','MANUAL_APPROVED','POLICY_APPROVED_WIND'))
    full_dates = {day for day, count in approved_days.items() if count == len(INDUSTRIES)}
    return {'counts': counts, 'admissionCounts': admission_counts,
            'legacyRsDates': len(old_dates), 'fullyAdmittedDates': len(full_dates), 'records': records}


def sync(database: Path = DATABASE_PATH) -> dict:
    migrate(database)
    with sqlite3.connect(database, timeout=30) as db:
        db.execute('''INSERT OR IGNORE INTO sw2021_admission_policy_events VALUES (?,?,?,?,?)''',
                   (WIND_SINGLE_SOURCE_POLICY,'申万2021一级行业、分类启用后',
                    '仅 Wind 有效且 AkShare 原始记录缺失；代码身份、交易日、OHLC 与价格 QC 通过且无独立警告时，按 Wind 单源政策准入；不称为双源核验',
                    '用户于 2026-11-22 明确指示：申万一级行业 Wind MCP 单源数据可认为可信，AkShare 无法补充',
                    datetime.now(timezone.utc).isoformat()))
        records = _candidates(db)
        now = datetime.now(timezone.utc).isoformat()
        db.executemany('''INSERT INTO sw2021_admissions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(index_code,trade_date) DO UPDATE SET
          wind_close=excluded.wind_close,ak_close=excluded.ak_close,
          wind_batch=excluded.wind_batch,ak_batch=excluded.ak_batch,
          wind_qc=excluded.wind_qc,ak_qc=excluded.ak_qc,
          wind_version=excluded.wind_version,ak_version=excluded.ak_version,
          relative_error=excluded.relative_error,candidate_status=excluded.candidate_status,
          candidate_reason=excluded.candidate_reason,candidate_source=excluded.candidate_source,
          candidate_close=excluded.candidate_close,candidate_version=excluded.candidate_version,
          admission_status=excluded.admission_status,approved_source=excluded.approved_source,
          approved_close=excluded.approved_close,classification_status=excluded.classification_status,
          warning=excluded.warning,updated_at=excluded.updated_at''',
          [(r['code'],r['tradeDate'],r['windClose'],r['akClose'],r['windBatch'],r['akBatch'],
            r['windQc'],r['akQc'],r['windVersion'],r['akVersion'],r['relativeError'],
            r['status'],r['reason'],r['selectedSource'],r['candidateClose'],r['version'],
            r['admissionStatus'],r['approvedSource'],r['approvedClose'],r['classificationStatus'],
            r['warning'],now) for r in records])
        current_keys = {(r['code'],r['tradeDate']) for r in records}
        stale_keys = [tuple(key) for key in db.execute('SELECT index_code,trade_date FROM sw2021_admissions')
                      if tuple(key) not in current_keys]
        db.executemany('DELETE FROM sw2021_admissions WHERE index_code=? AND trade_date=?',stale_keys)
    return {'count': len(records), 'statuses': dict(Counter(r['admissionStatus'] for r in records))}


def queue(database: Path = DATABASE_PATH, *, day: str | None = None, limit: int = 200) -> dict:
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        where = "WHERE admission_status IN ('PENDING_MANUAL','DEFERRED','STALE_SOURCE')"
        args = []
        if day:
            where += ' AND trade_date=?'
            args.append(day)
        total = db.execute(f'SELECT COUNT(*) FROM sw2021_admissions {where}', args).fetchone()[0]
        groups = [dict(tradeDate=r[0],reason=r[1],count=r[2]) for r in db.execute(
            f'''SELECT trade_date,candidate_reason,COUNT(*) FROM sw2021_admissions {where}
                GROUP BY trade_date,candidate_reason ORDER BY trade_date DESC,candidate_reason''',args)]
        rows = db.execute(f'''SELECT a.*,i.name FROM sw2021_admissions a
            JOIN sw2021_indices i ON i.index_code=a.index_code {where}
            ORDER BY trade_date DESC,index_code LIMIT ?''', [*args,limit]).fetchall()
        records = [dict(code=r['index_code'], name=r['name'], tradeDate=r['trade_date'],
            windClose=r['wind_close'],akClose=r['ak_close'],windQc=r['wind_qc'],akQc=r['ak_qc'],
            windBatch=r['wind_batch'],akBatch=r['ak_batch'],relativeError=r['relative_error'],
            status=r['candidate_status'],reason=r['candidate_reason'],warning=r['warning'],
            admissionStatus=r['admission_status'],version=r['candidate_version'],
            windVersion=r['wind_version'],akVersion=r['ak_version']) for r in rows]
    return {'total': total, 'groups':groups, 'records': records}


def review(database: Path, code: str, day: str, version: str, action: str,
           source: str | None, reason: str, evidence: str, group: str | None = None,
           connection: sqlite3.Connection | None = None) -> dict:
    if action not in {'APPROVE','REJECT','DEFER'} or code not in INDUSTRIES or not reason.strip() or not evidence.strip():
        raise ValueError('invalid review decision or evidence')
    from contextlib import nullcontext
    with (nullcontext(connection) if connection is not None else sqlite3.connect(database, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        if connection is None:
            db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM sw2021_admissions WHERE index_code=? AND trade_date=?', (code,day)).fetchone()
        if not row or row['candidate_version'] != version:
            raise ValueError('candidate version changed; reload the queue')
        current_sources = {}
        for source_name, table in (('WIND','sw2021_wind_daily'),('AKSHARE','sw2021_daily')):
            current_sources[source_name] = db.execute(
                f'SELECT * FROM {table} WHERE index_code=? AND trade_date=?',(code,day)).fetchone()
        if (row['admission_status']=='STALE_SOURCE' or
            _version(current_sources['WIND'])!=row['wind_version'] or
            _version(current_sources['AKSHARE'])!=row['ak_version']):
            raise ValueError('source changed; refresh admissions before reviewing')
        if action == 'APPROVE' and (source not in ('WIND','AKSHARE') or row['candidate_status'] in ('MISSING','QC_BLOCKED')
                                   or row['wind_qc' if source == 'WIND' else 'ak_qc'] != 'QC_PASSED'):
            raise ValueError('selected candidate has not passed QC')
        if action == 'APPROVE':
            candidate = current_sources[source]
            if source == 'WIND':
                mapped = db.execute('SELECT wind_code FROM sw2021_indices WHERE index_code=?',(code,)).fetchone()
                if not mapped or mapped[0] != code+'.SI':
                    raise ValueError('Wind index identity does not match the SW2021 code')
            if not _valid(candidate) or _version(candidate) != row['wind_version' if source == 'WIND' else 'ak_version']:
                raise ValueError('selected source changed or failed QC; refresh admissions')
        previous = db.execute('''SELECT action,selected_source,reason,evidence FROM sw2021_admission_reviews
            WHERE index_code=? AND trade_date=? AND candidate_version=? ORDER BY review_id DESC LIMIT 1''',
            (code,day,version)).fetchone()
        if previous and tuple(previous) == (action,source,reason,evidence):
            return {'status': row['admission_status'], 'duplicate': True}
        after = 'MANUAL_APPROVED' if action == 'APPROVE' else 'REJECTED' if action == 'REJECT' else 'DEFERRED'
        value = row['wind_close' if source == 'WIND' else 'ak_close'] if action == 'APPROVE' else None
        db.execute('''INSERT INTO sw2021_admission_reviews
            (index_code,trade_date,candidate_version,action,selected_source,reason,evidence,before_status,after_status,reviewed_at,review_group)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)''', (code,day,version,action,source,reason,evidence,
                                               row['admission_status'],after,datetime.now(timezone.utc).isoformat(),group))
        db.execute('''UPDATE sw2021_admissions SET admission_status=?,approved_source=?,approved_close=?
            WHERE index_code=? AND trade_date=? AND candidate_version=?''', (after,source if action == 'APPROVE' else None,
                                                                           value,code,day,version))
        return {'status': after, 'duplicate': False}


def batch_preview(database: Path, day: str, reason: str) -> dict:
    """List exactly the safe same-day, same-reason records before a batch decision."""
    if not day or not reason:
        raise ValueError('date and reason required')
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute('''SELECT a.*,i.name FROM sw2021_admissions a JOIN sw2021_indices i
            ON i.index_code=a.index_code WHERE a.trade_date=? AND a.candidate_reason=?
            AND a.admission_status IN ('PENDING_MANUAL','DEFERRED') ORDER BY a.index_code''', (day,reason)).fetchall()
    eligible = [dict(code=r['index_code'],name=r['name'],tradeDate=day,
                     version=r['candidate_version'],source=r['candidate_source'],
                     close=r['candidate_close']) for r in rows
                if r['warning'] is None and r['candidate_status']=='PENDING_MANUAL'
                and r['candidate_reason'] in ('WIND_ONLY','AKSHARE_ONLY')
                and r['candidate_source'] in ('WIND','AKSHARE')
                and r['wind_qc' if r['candidate_source']=='WIND' else 'ak_qc']=='QC_PASSED']
    return {'day':day,'reason':reason,'matchingCount':len(rows),'eligibleCount':len(eligible),
            'records':eligible,'blockedCount':len(rows)-len(eligible)}


def batch_review(database: Path, day: str, reason_code: str, versions: dict[str,str],
                 reason: str, evidence: str) -> dict:
    preview_result = batch_preview(database, day, reason_code)
    records = preview_result['records']
    if not records or preview_result['blockedCount'] or versions != {r['code']:r['version'] for r in records}:
        raise ValueError('batch changed or contains ineligible records; preview again')
    group = sha256(json.dumps([day,reason_code,versions,datetime.now(timezone.utc).isoformat()],sort_keys=True).encode()).hexdigest()[:16]
    with sqlite3.connect(database, timeout=30) as db:
        db.execute('BEGIN IMMEDIATE')
        for row in records:
            current = db.execute('SELECT candidate_version,admission_status,candidate_reason,warning FROM sw2021_admissions WHERE index_code=? AND trade_date=?',
                                 (row['code'],day)).fetchone()
            if (not current or current[0] != row['version'] or current[1] not in ('PENDING_MANUAL','DEFERRED')
                or current[2] != reason_code or current[3] is not None):
                raise ValueError('batch version changed; preview again')
        results = [review(database,r['code'],day,r['version'],'APPROVE',r['source'],reason,evidence,group,db)
                   for r in records]
    return {'group':group,'approved':sum(not r['duplicate'] for r in results),'count':len(records)}
