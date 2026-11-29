"""Read-only ETF date alignment and individual-history browser regression."""
import csv
import math
from pathlib import Path
import re
import sys

from playwright.sync_api import sync_playwright


CODES = ['512530', '562310', '510330']


def valid(row, code):
    value = row.get('prices', {}).get(code)
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def run(base):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        page = browser.new_page(viewport={'width': 1440, 'height': 1000}, accept_downloads=True)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/*', lambda route: route.continue_()
                   if route.request.method == 'GET' and route.request.url.startswith(base + '/') else route.abort())
        page.goto(base + '/web/index.html?strategy=dividend-growth')
        page.wait_for_selector('#kpis .value')
        assert page.locator('#etf-comparison-mode').input_value() == 'common'
        manifest = page.request.get(base + '/api/snapshot').json()
        payload = page.request.get(base + '/api/snapshot/data/etf_prices.json?snapshot_id=' + manifest['snapshot_id']).json()
        source = payload['records']
        common = [row for row in source if all(valid(row, code) for code in CODES)]
        first_day, last_day = common[0]['tradeDate'], common[-1]['tradeDate']

        def set_date(selector, value):
            page.locator(selector).fill(value)
            page.locator(selector).dispatch_event('change')

        def check_values(expected):
            shown = page.locator('#kpis .value').all_inner_texts()[:3]
            for actual, value in zip(shown, expected):
                if value is None:
                    assert actual == '—'
                else:
                    number = float(re.search(r'[+-]?\d+(?:\.\d+)?', actual).group()) / 100
                    assert abs(number - value) < .000051, (actual, value)

        set_date('#benchmark-date', '2020-01-02')
        assert page.locator('#kpis').get_attribute('data-base-date') == first_day
        text = page.locator('#etf-metrics-context').inner_text()
        assert '2020-01-02' in text and '2022-09-09' in text and '成长ETF' in text
        assert page.locator('#benchmark-date').input_value() == '2020-01-02'
        check_values([common[-1]['prices'][code] / common[0]['prices'][code] - 1 for code in CODES])
        chart_days = page.locator('#main-chart').evaluate('node => echarts.getInstanceByDom(node).getOption().xAxis[0].data')
        assert chart_days[0] == '2022-09-09'
        assert page.locator('#etf-coverage-details').get_attribute('open') is not None
        with page.expect_download() as pending:
            page.locator('#download-csv').click()
        with Path(pending.value.path()).open(encoding='utf-8-sig', newline='') as stream:
            exported = list(csv.DictReader(stream))
        assert exported[0]['交易日'] == '2022-09-09'
        assert all(row['对比口径'] == '共同可比区间' for row in exported)
        assert all(exported[0][f'{code}基准日'] == '2022-09-09' for code in CODES)

        page.locator('#etf-comparison-mode').select_option('individual')
        assert page.locator('#kpis').get_attribute('data-mode') == 'individual'
        assert '共同基准日' not in page.locator('#etf-metrics-context').inner_text()
        expected = []
        for code in CODES:
            available = [row for row in source if valid(row, code)]
            initial = next((row for row in reversed(available) if row['tradeDate'] <= '20200102'), available[0])
            expected.append(available[-1]['prices'][code] / initial['prices'][code] - 1)
        check_values(expected)
        assert page.locator('#kpis .value').all_inner_texts()[-2:] == ['—', '—']
        assert '暂停计算' in page.locator('#etf-comparison-note').inner_text()
        growth = page.locator('#main-chart').evaluate("node => { const option=echarts.getInstanceByDom(node).getOption(); return {days:option.xAxis[0].data, values:option.series.find(s=>s.name.includes('成长ETF')).data, count:option.series.length}; }")
        assert growth['count'] == 3
        first_growth = next(index for index, value in enumerate(growth['values']) if value is not None)
        assert growth['days'][first_growth] == '2022-09-09' and growth['values'][first_growth] == 0
        with page.expect_download() as pending:
            page.locator('#download-csv').click()
        with Path(pending.value.path()).open(encoding='utf-8-sig', newline='') as stream:
            exported = list(csv.DictReader(stream))
        assert exported[0]['512530基准日'] == '2020-01-02'
        assert exported[0]['562310基准日'] == '2022-09-09'
        assert exported[0]['红利−成长（pp）'] == '—'

        set_date('#end-date', '2021-12-31')
        initial = next(row for row in source if row['tradeDate'] == '20200102')
        final = next(row for row in source if row['tradeDate'] == '20211231')
        short_returns = []
        for code in CODES:
            value = final['prices'][code] / initial['prices'][code] - 1 if valid(initial, code) and valid(final, code) else None
            short_returns.append(value)
        check_values(short_returns)
        page.locator('#etf-comparison-mode').select_option('common')
        assert page.locator('#kpis .value').count() == 0
        assert page.locator('#download-csv').is_disabled()
        assert page.locator('#data-table tbody tr').count() == 0
        assert '2022-09-09' in page.locator('#etf-metrics-context').inner_text()
        assert page.locator('#end-date').input_value() == '2021-12-31'

        set_date('#end-date', last_day[:4] + '-' + last_day[4:6] + '-' + last_day[6:])
        assert page.locator('#kpis .value').count() == 5
        assert page.locator('#download-csv').is_enabled()
        for width in (1440, 390):
            page.set_viewport_size({'width': width, 'height': 1000})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('#etf-comparison-mode').select_option('individual')
        page.reload()
        page.wait_for_selector('#kpis .value')
        assert page.locator('#etf-comparison-mode').input_value() == 'individual'
        assert errors == [], errors
        browser.close()
        print('PASS 2020 request, common alignment, individual histories, missing growth ETF, empty range, CSV metadata, mode persistence and mobile layout')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8001')
