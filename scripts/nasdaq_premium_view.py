"""Read-only view of unverified Wind Nasdaq ETF premium candidates."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import sqlite3


def load(database: Path, *, code: str | None = None, start: str | None = None,
         end: str | None = None) -> dict:
    if start:
        date.fromisoformat(start)
    if end:
        date.fromisoformat(end)
    if start and end and start > end:
        raise ValueError("开始日期不能晚于结束日期")
    with sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        universe = [dict(row) for row in db.execute(
            "SELECT fund_code AS code, fund_name AS name, listed_date AS listedDate "
            "FROM nasdaq_wind_premium_universe ORDER BY fund_code")]
        if code and code not in {item['code'] for item in universe}:
            raise ValueError("未知 ETF 代码")
        where = ["c.quality_status='PENDING_BASIS'"]
        args: list[str] = []
        if code:
            where.append("c.fund_code=?")
            args.append(code)
        # Rank against all valid history up to each date, not just the requested window.
        sql = f"""SELECT code, name, tradeDate, premiumPct, fieldLabel, fetchedAt, premiumBasis FROM (
          SELECT c.fund_code AS code, u.fund_name AS name, c.trade_date AS tradeDate,
                 c.premium_pct AS premiumPct, f.raw_field_label AS fieldLabel,
                 c.fetched_at AS fetchedAt, c.premium_basis AS premiumBasis,
                 ROW_NUMBER() OVER (PARTITION BY c.fund_code,c.trade_date
                                    ORDER BY c.fetched_at DESC,c.request_id DESC) AS rn
          FROM nasdaq_wind_premium_candidates c
          JOIN nasdaq_wind_premium_fetches f ON f.request_id=c.request_id
          JOIN nasdaq_wind_premium_universe u ON u.fund_code=c.fund_code
          WHERE {' AND '.join(where)}) WHERE rn=1 ORDER BY tradeDate,code"""
        rows = [dict(row) for row in db.execute(sql, args)]
        # Product coverage describes the stored history, independent of the chart filter.
        coverage = {row['code']: dict(row) for row in db.execute(
            "SELECT fund_code AS code, MIN(trade_date) AS firstRawTradeDate, "
            "MAX(trade_date) AS lastRawTradeDate, "
            "COUNT(DISTINCT trade_date) AS storedTradeDays "
            "FROM nasdaq_wind_premium_candidates "
            "WHERE quality_status='PENDING_BASIS' GROUP BY fund_code")}
        early_windows: dict[str, list[tuple[date, date]]] = {}
        for item in db.execute(
            "SELECT fund_code,start_date,end_date FROM nasdaq_wind_premium_fetches "
            "WHERE status='FETCHED_UNVERIFIED' AND start_date<'2019-01-01' "
            "ORDER BY fund_code,start_date,end_date"):
            early_windows.setdefault(item['fund_code'], []).append(
                (date.fromisoformat(item['start_date']), date.fromisoformat(item['end_date'])))
        latest_fetch = db.execute("SELECT MAX(fetched_at) FROM nasdaq_wind_premium_fetches WHERE status='FETCHED_UNVERIFIED'").fetchone()[0]
    for row in rows:
        label = (row['fieldLabel'] or '').upper()
        row['fieldCategory'] = ('IOPV_LABEL' if 'IOPV' in label else
                                'PREMIUM_LABEL' if '折溢价率' in label or '溢折率' in label else 'UNKNOWN')
        row['basisStatus'] = 'UNKNOWN'
        row['percentilePct'] = None
        row['historySampleCount'] = 0
    latest_by_code = {}
    count_by_code = {}
    for row in rows:
        latest_by_code[row['code']] = row
        count_by_code[row['code']] = count_by_code.get(row['code'], 0) + 1
    funds = []
    for item in universe:
        early_status = 'NOT_REQUIRED'
        if item['listedDate'] < '2019-01-01':
            cursor = date.fromisoformat(item['listedDate'])
            for begin, finish in early_windows.get(item['code'], []):
                if begin > cursor:
                    break
                if finish >= cursor:
                    cursor = finish + timedelta(days=1)
            early_status = 'COMPLETE' if cursor > date(2018, 12, 31) else 'PARTIAL'
        funds.append({**item, **coverage.get(item['code'], {}),
                      "pre2019BackfillStatus": early_status,
                      "latestTradeDate": latest_by_code.get(item['code'], {}).get('tradeDate'),
                      "latestPremiumPct": latest_by_code.get(item['code'], {}).get('premiumPct'),
                      "latestFieldLabel": latest_by_code.get(item['code'], {}).get('fieldLabel'),
                      "observations": count_by_code.get(item['code'], 0)})
    rows = [row for row in rows if (not start or row['tradeDate'] >= start) and (not end or row['tradeDate'] <= end)]
    metric_labels = sorted({row['fieldLabel'] or '字段名缺失' for row in rows})
    return {"mode": "fund" if code else "raw-market", "code": code, "universe": universe,
            "funds": funds,
            "pre2019BackfillPending": [item['code'] for item in funds if item['pre2019BackfillStatus'] == 'PARTIAL'],
            "rows": rows,
            "statistics": {"averagePct": None, "maximumPct": None, "minimumPct": None,
                           "days": len({row['tradeDate'] for row in rows}), "observations": len(rows)},
            "latestTradeDate": max((row['tradeDate'] for row in rows), default=None), "latestFetchAt": latest_fetch,
            "fieldLabels": metric_labels,
            "fetchStatus": "FETCHED" if rows else "EMPTY",
            "qualityStatus": "PENDING_BASIS", "basisStatus": "UNKNOWN",
            "aggregationStatus": "WITHHELD_UNKNOWN_BASIS",
            "warning": "原始字段按名称分类展示；分母口径尚未核实，均值、极值汇总和历史百分位暂停计算。"}
