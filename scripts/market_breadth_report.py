"""Archive Wind daily breadth queries and build a standalone, evidence-backed report."""
from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'reports' / 'market-breadth'
START, END = '2005-01-01', '2026-10-13'
STAR_START = '2019-07-22'
CODES = ('G8324463', 'G8324476', 'M0341773')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def date_key(value):
    value = str(value)[:10]
    if len(value) == 8 and value.isdigit():
        value = f'{value[:4]}-{value[4:6]}-{value[6:]}'
    return datetime.strptime(value, '%Y-%m-%d').date().isoformat()


def payload(envelope):
    result = envelope['result']
    if result.get('isError'):
        raise ValueError('Wind error: ' + ' '.join(x.get('text', '') for x in result.get('content', [])))
    texts = [x['text'] for x in result.get('content', []) if x.get('type') == 'text']
    if not texts:
        raise ValueError('Wind response has no text payload')
    data = json.loads(texts[0])
    if data.get('error') or data.get('ok') is False:
        raise ValueError(str(data))
    return data


def integer(value):
    if isinstance(value, bool) or value is None or float(value) < 0 or not float(value).is_integer():
        raise ValueError(f'Invalid count {value!r}')
    return int(value)


def insert(mapping, key, value):
    if key in mapping and mapping[key] != value:
        raise RuntimeError(f'Conflicting values for {key}: {mapping[key]} / {value}')
    mapping[key] = value


def parse_counts(data):
    counts = {}
    tables = data.get('data', {}).get('data', [])
    for table in tables:
        names = [x['name'] for x in table.get('columns', [])]
        # Reject entity lists, single-exchange results, and ambiguous counts.
        if len(names) != 2 or 'Wind代码' in names:
            continue
        dates = [i for i, name in enumerate(names) if '日期' in name]
        values = [i for i, name in enumerate(names) if '沪深' in name and '破净' in name]
        if len(dates) != 1 or len(values) != 1:
            continue
        for row in table['rows']:
            insert(counts, date_key(row[dates[0]]), integer(row[values[0]]))
    if not counts:
        raise ValueError('No explicit daily Shanghai/Shenzhen aggregate table')
    return counts


def load_evidence(raw):
    counts, denominators, issues, evidence = {}, {code: {} for code in CODES}, [], []
    for path in sorted(raw.glob('*.json')):
        envelope = read_json(path)
        evidence.append({'file': path.name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                         'at': envelope.get('at'), 'args': envelope.get('args')})
        try:
            data = payload(envelope)
            if 'metrics' in data:
                for metric in data['metrics']:
                    code = metric['meta']['code']
                    if code not in denominators:
                        continue
                    dates, values = metric.get('date', []), metric.get('value', [])
                    if len(dates) != len(values):
                        raise ValueError('Unequal date/value lengths')
                    for day, value in zip(dates, values):
                        insert(denominators[code], date_key(day), integer(value))
                if '部分数据' in data.get('summary', ''):
                    issues.append({'file': path.name, 'reason': data['summary']})
            else:
                parsed = parse_counts(data)
                for day, value in parsed.items():
                    insert(counts, day, value)
        except (ValueError, KeyError, TypeError) as exc:
            issues.append({'file': path.name, 'reason': str(exc)})
    return counts, denominators, issues, evidence


def collect(output):
    """Resume serial, month/year bounded calls using the existing credential vault."""
    from scripts.wind_credentials import get_authorization
    from scripts.wind_mcp_client import WindMcpClient

    auth = get_authorization()
    if not auth:
        raise RuntimeError('Wind credential unavailable in the existing credential store')
    raw = output / 'raw'
    raw.mkdir(parents=True, exist_ok=True)
    requests = []
    for year in range(2005, 2027):
        for month in range(1, 13):
            begin = f'{year}-{month:02d}-01'
            if begin > END:
                break
            end = min(f'{year}-{month:02d}-{calendar.monthrange(year, month)[1]}', END)
            args = {'question': f'统计{begin}至{end}沪深A股破净股数量（每日0<市净率PB(LF)<1）。按交易日分别COUNT DISTINCT Wind代码，只返回日期和家数，包含当时上市而后来退市的A股。'}
            requests.append((f'month-{year}{month:02d}', 'analytics_data', 'get_financial_data', args))
        args = {'question': ','.join(CODES), 'beginDate': f'{year}-01-01',
                'endDate': min(f'{year}-12-31', END)}
        requests.append((f'denom-{year}', 'economic_data', 'query_economic_indicator_data', args))
    for name, service, tool, args in requests:
        path = raw / f'{name}.json'
        probe = raw / name.replace('month-', 'probe-')
        candidates = [path, probe.with_suffix('.json')]
        cached = False
        for candidate in candidates:
            if not candidate.exists():
                continue
            try:
                data = payload(read_json(candidate))
                cached = bool(parse_counts(data)) if service == 'analytics_data' else all(
                    any(m['meta']['code'] == c and m.get('date') for m in data.get('metrics', []))
                    for c in (CODES if args['endDate'] >= STAR_START else CODES[:2]))
            except (ValueError, KeyError, TypeError):
                pass
            if cached:
                break
        if cached:
            continue
        endpoint = f'https://mcp.wind.com.cn/vserver_{service}/mcp/'
        try:
            with WindMcpClient(endpoint, auth, timeout=120) as client:
                client.initialize()
                result = client.call_tool(tool, args)
        except Exception as exc:
            # The existing client redacts credentials from transport failures.
            result = {'isError': True, 'content': [{'type': 'text', 'text': str(exc)}]}
        envelope = {'tool': tool, 'args': args, 'result': result,
                    'at': datetime.now(timezone.utc).isoformat()}
        if path.exists():
            archive = path.with_name(path.stem + '-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f') + '.json')
            archive.write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
        path.write_text(json.dumps(envelope, ensure_ascii=False), encoding='utf-8')
        if result.get('isError'):
            raise RuntimeError(f'{name}: collection stopped; see {path}')
        data = payload(envelope)
        if service == 'analytics_data':
            parse_counts(data)
        elif '部分数据' in data.get('summary', ''):
            raise RuntimeError(f'{name}: truncated response; subdivide the requested year')
        print(f'Archived {name}', flush=True)


def build(output):
    counts, denominators, issues, evidence = load_evidence(output / 'raw')
    source_calendar = read_json(ROOT / 'data/verification/mainland_calendar.json')
    dates = sorted({date_key(x) for x in source_calendar['dates'] if START <= date_key(x) <= END})
    rows = []
    for day in dates:
        sh, sz = (denominators[c].get(day) for c in CODES[:2])
        star = 0 if day < STAR_START else denominators[CODES[2]].get(day)
        total = sh + sz + star if None not in (sh, sz, star) else None
        count = counts.get(day)
        if total is not None and count is not None and count > total:
            raise ValueError(f'{day}: count exceeds denominator')
        status = 'RETURNED_SCOPE_PENDING' if total is not None and count is not None else 'MISSING'
        rows.append({'date': day, 'sh_mainboard': sh, 'sz_a': sz, 'star': star,
                     'listed_total': total, 'below_book': count,
                     'ratio_pct': count / total * 100 if status != 'MISSING' else None,
                     'status': status})
    if set(counts) - set(dates):
        raise ValueError(f'Counts outside calendar: {sorted(set(counts) - set(dates))}')
    with (output / 'daily.csv').open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    valid = [r for r in rows if r['ratio_pct'] is not None]
    complete = len(valid) == len(rows)
    last = rows[-1]
    full_stats = None
    if complete:
        full_stats = {f'ge_{t}_pct': sum(r['ratio_pct'] >= t for r in valid) / len(valid) * 100 for t in (10, 12)}
        full_stats['last_percentile'] = sum(r['ratio_pct'] <= last['ratio_pct'] for r in valid) / len(valid) * 100
    histogram = [sum(i <= r['ratio_pct'] < i + 1 for r in valid) for i in range(100)]
    cases = []
    for begin, end, claimed in [('2005-07','2005-07','24.4%'),('2008-11','2008-11','14.1%'),
                               ('2013-06','2013-06','6.8%'),('2018-10','2019-01','12%—14%'),
                               ('2024-02','2024-02','16.6%，850家'),('2024-09','2024-09','16.4%'),
                               ('2025-04','2025-04','10.75%')]:
        expected = [r for r in rows if begin <= r['date'][:7] <= end]
        available = [r for r in expected if r['ratio_pct'] is not None]
        cases.append({'period': begin if begin == end else f'{begin}—{end}', 'claimed': claimed,
                      'expected': len(expected), 'available': len(available),
                      'min': min((r['ratio_pct'] for r in available), default=None),
                      'max': max((r['ratio_pct'] for r in available), default=None),
                      'peak': max(available, key=lambda r:r['ratio_pct']) if available else None})
    summary = {'start': START, 'end': END, 'expected_days': len(rows), 'count_days': len(counts),
               'paired_days': len(valid), 'coverage_pct': len(valid) / len(rows) * 100,
               'complete': complete, 'scope_verified': False,
               'calendar': {k: v for k, v in source_calendar.items() if k != 'dates'},
               'last': last, 'full_stats': full_stats, 'cases': cases, 'issues': issues,
               'sample_min': min(valid, key=lambda r:r['ratio_pct']) if valid else None,
               'sample_max': max(valid, key=lambda r:r['ratio_pct']) if valid else None,
               'evidence': evidence, 'generated_at': datetime.now(timezone.utc).isoformat()}
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'report.html').write_text(render(rows, summary, histogram), encoding='utf-8')
    return summary


def render(rows, summary, histogram):
    template = (Path(__file__).with_name('market_breadth_report.html')).read_text(encoding='utf-8')
    data = json.dumps({'rows': rows, 'summary': summary, 'histogram': histogram}, ensure_ascii=False).replace('</', '<\\/')
    # Bundle the repository's existing chart runtime so file:// works offline.
    runtime = (ROOT / 'web/echarts.min.js').read_text(encoding='utf-8').replace('</script', '<\\/script')
    return template.replace('__ECHARTS__', runtime).replace('__DATA__', data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collect', action='store_true', help='Resume Wind collection using configured credentials')
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    try:
        if args.collect:
            collect(args.output)
    finally:
        result = build(args.output)
        print(json.dumps({k: result[k] for k in ('expected_days', 'paired_days', 'coverage_pct', 'complete')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
