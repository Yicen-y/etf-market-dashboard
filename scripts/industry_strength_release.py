"""Materialized candidate and admitted SW2021 RS, separate from legacy history."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3

from .config import DATABASE_PATH
from .industry_strength import _trading_days, calculate, ranking_input_digest
from .sw2021 import INDUSTRIES


SCHEMA = """
CREATE TABLE IF NOT EXISTS sw2021_strength_release (
 ranking_type TEXT NOT NULL, index_code TEXT NOT NULL, trade_date TEXT NOT NULL,
 close REAL NOT NULL, return_20 REAL NOT NULL, return_40 REAL NOT NULL,
 return_60 REAL NOT NULL, rs_20 REAL NOT NULL, rs_40 REAL NOT NULL,
 rs_60 REAL NOT NULL, rs REAL NOT NULL, rank INTEGER NOT NULL,
 universe_size INTEGER NOT NULL, source_status TEXT NOT NULL,
 classification_status TEXT NOT NULL, input_digest TEXT NOT NULL,
 calculation_status TEXT NOT NULL, verification_status TEXT NOT NULL,
 decision_status TEXT NOT NULL, calculated_at TEXT NOT NULL,
 PRIMARY KEY(ranking_type,index_code,trade_date)
);
CREATE INDEX IF NOT EXISTS ix_sw2021_strength_release_latest
 ON sw2021_strength_release(ranking_type,trade_date,rank);
CREATE TABLE IF NOT EXISTS sw2021_strength_release_digests (
 ranking_type TEXT NOT NULL, trade_date TEXT NOT NULL, digest TEXT NOT NULL,
 PRIMARY KEY(ranking_type,trade_date)
);
"""

INVALIDATION_TRIGGERS = "\n".join(
    f"""CREATE TRIGGER IF NOT EXISTS sw2021_release_{table}_{event.lower()}
    AFTER {event} ON {table} BEGIN
      UPDATE sw2021_admissions SET admission_status='STALE_SOURCE',
        approved_source=NULL,approved_close=NULL
        WHERE index_code={ref}.index_code AND trade_date={ref}.trade_date;
      DELETE FROM sw2021_strength_release WHERE trade_date>={ref}.trade_date;
      DELETE FROM sw2021_strength_release_digests WHERE trade_date>={ref}.trade_date;
    END;"""
    for table in ('sw2021_daily','sw2021_wind_daily')
    for event, ref in (('INSERT','NEW'),('UPDATE','NEW'),('DELETE','OLD'))
)

# Explicit semantic links: SW2021 price index -> CSI total-return index.
# Similar industry names are not sufficient evidence for other mappings.
PRISM_MAPPING = {
    '801780': ('H20180', '银行行业相关；申万价格指数与中证全收益指数口径不同'),
    '801120': ('H00807', '食品饮料行业相关；两指数编制与收益口径不同'),
    '801050': ('H00819', '有色金属行业相关；两指数编制与收益口径不同'),
    '801950': ('H20596', '煤炭行业相关；两指数编制与收益口径不同'),
    '801750': ('H20651', '计算机行业相关；两指数编制与收益口径不同'),
}


def migrate(database: Path = DATABASE_PATH) -> None:
    with sqlite3.connect(database) as db:
        db.executescript(SCHEMA)
        db.executescript(INVALIDATION_TRIGGERS)


def refresh(database: Path = DATABASE_PATH) -> dict:
    """Recalculate affected windows after admission sync or a review decision."""
    migrate(database)
    results = {}
    with sqlite3.connect(database, timeout=60) as db:
        for kind, view in (('CANDIDATE','sw2021_candidate_daily'),
                           ('OFFICIAL','sw2021_admitted_daily')):
            status_column = 'admission_status' if kind == 'CANDIDATE' else 'release_status'
            input_rows = db.execute(f'''SELECT index_code,trade_date,close,
                CASE WHEN {status_column}='AUTO_VERIFIED' THEN 'VERIFIED'
                     WHEN {status_column}='POLICY_APPROVED_WIND' THEN 'WIND_ONLY'
                     WHEN {status_column}='MANUAL_APPROVED' THEN 'MANUAL_APPROVED'
                     ELSE 'UNVERIFIED' END,
                classification_status,candidate_version,{status_column}
                FROM {view} ORDER BY trade_date,index_code''').fetchall()
            bars = [row[:5] for row in input_rows]
            calendar, _ = _trading_days(db,bars)
            by_day = defaultdict(list)
            for row in input_rows:
                by_day[row[1]].append(tuple(row))
            digests = {day:sha256(json.dumps(by_day[day],separators=(',',':')).encode()).hexdigest()
                       for day in calendar}
            previous = dict(db.execute('SELECT trade_date,digest FROM sw2021_strength_release_digests WHERE ranking_type=?',(kind,)))
            changed = [day for day in previous.keys() | digests.keys() if previous.get(day)!=digests.get(day)]
            if not changed:
                results[kind] = 0
                continue
            start = min(changed)
            calculated = [row for row in calculate(bars,calendar) if row[1]>=start]
            policy_days = {row[1] for row in input_rows if row[6]=='POLICY_APPROVED_WIND'}
            manual_days = {row[1] for row in input_rows if row[6]=='MANUAL_APPROVED'}
            pending_days = {row[1] for row in input_rows if row[6] not in
                            ('AUTO_VERIFIED','POLICY_APPROVED_WIND','MANUAL_APPROVED')}
            policy_prefix = [0]
            manual_prefix = [0]
            pending_prefix = [0]
            for day in calendar:
                policy_prefix.append(policy_prefix[-1]+(day in policy_days))
                manual_prefix.append(manual_prefix[-1]+(day in manual_days))
                pending_prefix.append(pending_prefix[-1]+(day in pending_days))
            verification_by_day = {}
            for index in range(60,len(calendar)):
                policy = policy_prefix[index+1] > policy_prefix[index-60]
                manual = manual_prefix[index+1] > manual_prefix[index-60]
                pending = pending_prefix[index+1] > pending_prefix[index-60]
                verification_by_day[calendar[index]] = (
                    'PENDING_ADMISSION' if kind=='CANDIDATE' and pending else
                    'WIND_POLICY_AND_MANUAL' if policy and manual else
                    'WIND_POLICY_ACCEPTED' if policy else
                    'MANUAL_APPROVED_INPUT' if manual else 'DUAL_SOURCE_VERIFIED')
            db.execute('DELETE FROM sw2021_strength_release WHERE ranking_type=? AND trade_date>=?',(kind,start))
            now = datetime.now(timezone.utc).isoformat()
            db.executemany('''INSERT INTO sw2021_strength_release VALUES
                (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                [(kind,*row,digests[row[1]],'PASS',
                  verification_by_day[row[1]],
                  'PUBLISHED' if kind=='OFFICIAL' else 'RESEARCH_ONLY',now)
                 for row in calculated])
            db.execute('DELETE FROM sw2021_strength_release_digests WHERE ranking_type=?',(kind,))
            db.executemany('INSERT INTO sw2021_strength_release_digests VALUES (?,?,?)',
                           [(kind,day,digest) for day,digest in digests.items()])
            results[kind]=len(calculated)
    return results


def _prism(db: sqlite3.Connection, code: str, day: str) -> dict:
    mapping = PRISM_MAPPING.get(code)
    if not mapping:
        return {'prismCode':None,'mappingStatus':'UNMAPPED','prismStatus':'NO_MAPPING'}
    prism_code, note = mapping
    metadata = db.execute("SELECT name FROM industry_total_return_indices WHERE index_code=? AND return_type='total_return'",(prism_code,)).fetchone()
    if not metadata:
        return {'prismCode':prism_code,'mappingStatus':'UNVERIFIED','mappingNote':note,
                'prismStatus':'MAPPING_UNAVAILABLE'}
    # Same exchange-day sequence and ratio definition as industry_rotation.prism().
    rows = db.execute('''SELECT w.trade_date,w.close_value,p.close_value
        FROM wind_index_daily_prices w LEFT JOIN industry_total_return_prices p
        ON p.trade_date=REPLACE(w.trade_date,'-','') AND p.index_code=?
        WHERE w.wind_code='881001.WI' AND w.verification_status='PASS'
          AND w.trade_date<=? ORDER BY w.trade_date DESC LIMIT 242''',(prism_code,day)).fetchall()
    result = {'prismCode':prism_code,'mappingStatus':'MAPPED','mappingNote':note,
              'prismDate':day.replace('-',''),'ratio':None,'ma242':None,'deviation':None}
    if not rows or rows[0][0].replace('-','') != day.replace('-',''):
        result['prismStatus']='SAME_DAY_MISSING'
        return result
    if rows[0][2] is None or rows[0][1] in (None,0):
        result['prismStatus']='SAME_DAY_MISSING'
        return result
    try:
        ratios = [None if r[2] is None or r[1] in (None,0) else float(r[2])/float(r[1]) for r in rows]
    except (TypeError, ValueError, ZeroDivisionError):
        result['prismStatus']='QUALITY_BLOCKED'
        return result
    ratio = ratios[0]
    result['ratio']=ratio
    if len(rows)!=242 or any(value is None or not math.isfinite(value) for value in ratios):
        result['prismStatus']='MA242_UNAVAILABLE'
        return result
    ma = sum(ratios)/242
    if ma<=0 or not math.isfinite(ma):
        result['prismStatus']='MA242_UNAVAILABLE'
        return result
    result.update(ma242=ma,deviation=ratio/ma-1,prismStatus='AVAILABLE')
    return result


def top3(database: Path = DATABASE_PATH, ranking_type: str = 'OFFICIAL') -> dict:
    if ranking_type not in ('OFFICIAL','CANDIDATE'):
        raise ValueError('unknown ranking type')
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        latest=db.execute('SELECT MAX(trade_date) FROM sw2021_strength_release WHERE ranking_type=?',(ranking_type,)).fetchone()[0]
        pending=db.execute("SELECT MAX(trade_date) FROM sw2021_strength_release WHERE ranking_type='CANDIDATE'").fetchone()[0]
        trading_day=db.execute('SELECT MAX(trade_date) FROM sw2021_trade_calendar').fetchone()[0]
        source_day=db.execute('SELECT MAX(trade_date) FROM sw2021_candidate_daily').fetchone()[0]
        trading_day=max((day for day in (trading_day,pending,source_day) if day),default=None)
        if latest is None:
            return {'observationDate':None,'latestTradingDate':trading_day,'latestCandidateDate':pending,'rankingType':ranking_type,
                    'calculationStatus':'NO_RESULT','verificationStatus':'PENDING_ADMISSION',
                    'decisionStatus':'UNAVAILABLE','industries':[]}
        rows=db.execute('''SELECT *
            FROM sw2021_strength_release WHERE ranking_type=? AND trade_date=? ORDER BY rank,index_code LIMIT 3''',
            (ranking_type,latest)).fetchall()
        industries=[]
        for row in rows:
            item={'swCode':row['index_code'],'name':INDUSTRIES[row['index_code']],
                  'rank':row['rank'],'rs':row['rs'],'classificationStatus':row['classification_status'],
                  'inputDigest':ranking_input_digest(row)}
            item.update(_prism(db,row['index_code'],latest))
            industries.append(item)
        return {'observationDate':latest,'latestTradingDate':trading_day,'latestCandidateDate':pending,'rankingType':ranking_type,
                'calculationStatus':'PASS','verificationStatus':rows[0]['verification_status'],
                'decisionStatus':'PUBLISHED' if ranking_type=='OFFICIAL' else 'RESEARCH_ONLY',
                'industries':industries}
