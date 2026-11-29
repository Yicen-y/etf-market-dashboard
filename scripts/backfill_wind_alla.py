"""Import archived Wind All A history atomically after exact calendar validation."""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .import_wind_alla import CODE
from .wind_alla_incremental import verify_calendar


def backfill(database: Path, responses: Path, calendar: set[str]) -> dict:
    start, end = '2012-12-31', '2018-12-31'
    observations, batches = {}, []
    fields = ('OPEN', 'MATCH', 'HIGH', 'LOW', 'TURNOVER', 'VOLUME')
    for year in range(2013, 2019):
        raw = (responses / f'{year}.json').read_bytes()
        envelope = json.loads(raw.decode('utf-8-sig'))
        if envelope.get('isError') or envelope.get('ok') is False:
            raise ValueError('Wind returned an error')
        if envelope['cli_meta']['tool_name'] != 'get_index_kline' or envelope['cli_meta']['server_type'] != 'index_data':
            raise ValueError('Unexpected Wind tool')
        table = json.loads(envelope['content'][0]['text'])['data']
        names = [column['name'] for column in table['columns']]
        batch_rows = []
        begin = start if year == 2013 else f'{year}-01-01'
        for values in table['rows']:
            row = dict(zip(names, values)); day = row['TIME'][:10]
            datetime.strptime(day, '%Y-%m-%d')
            if not begin <= day <= f'{year}-12-31' or day not in calendar or day in observations:
                raise ValueError(f'Unexpected or duplicate trading date: {day}')
            prices = [Decimal(row[field]) for field in fields[:4]]
            if not all(value.is_finite() and value > 0 for value in prices) or not prices[3] <= min(prices[:2]) <= max(prices[:2]) <= prices[2]:
                raise ValueError(f'Invalid OHLC: {day}')
            observations[day] = row
            batch_rows.append(day)
        if not batch_rows:
            raise ValueError('Empty Wind batch')
        batches.append((raw, begin, f'{year}-12-31', batch_rows))
    expected = {day for day in calendar if start <= day <= end}
    if set(observations) != expected:
        raise ValueError(f'Calendar mismatch: missing={sorted(expected-set(observations))}, extra={sorted(set(observations)-expected)}')
    inserted = 0
    with sqlite3.connect(database) as db:
        db.execute('BEGIN IMMEDIATE')
        for raw, begin, finish, days in batches:
            sha = hashlib.sha256(raw).hexdigest()
            request = json.dumps(dict(windcode=CODE, begin_date=begin, end_date=finish, period='1d'), sort_keys=True)
            db.execute('INSERT OR IGNORE INTO wind_index_kline_batches VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                       (sha,CODE,'Wind MCP','index_data.get_index_kline',request,datetime.now(timezone.utc).isoformat(),sha,raw,min(days),max(days),len(days)))
            for day in days:
                row = observations[day]; values = tuple(row[field] for field in fields)
                old = db.execute('SELECT open_value,close_value,high_value,low_value,turnover,volume FROM wind_index_daily_prices WHERE wind_code=? AND trade_date=?',(CODE,day)).fetchone()
                if old is not None:
                    if old != values:
                        raise ValueError(f'Historical revision requires review: {day}')
                    continue
                db.execute('INSERT INTO wind_index_daily_prices (wind_code,trade_date,open_value,close_value,high_value,low_value,turnover,volume,source_timestamp,batch_id) VALUES (?,?,?,?,?,?,?,?,?,?)',(CODE,day,*values,row['TIME'],sha))
                inserted += 1
        through = db.execute('SELECT MAX(trade_date) FROM wind_index_daily_prices WHERE wind_code=?',(CODE,)).fetchone()[0]
        previous_end = db.execute('SELECT MAX(end_date) FROM wind_index_calendar_checks WHERE wind_code=? AND status=?',(CODE,'PASS')).fetchone()[0]
        through = max(through, previous_end or through)
        result = verify_calendar(db, calendar, through)
        if result['status'] != 'PASS':
            raise ValueError(f'Full history verification failed: {result}')
    return dict(inserted_rows=inserted, first_date=start, last_date=through, verification=result)
