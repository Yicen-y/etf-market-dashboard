"""Read-only browser regression against a running local service.

Run python tests/ui_p1_fixes.py http://127.0.0.1:8001.
"""
import csv
import io
import sys
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright


def run(base):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        page = browser.new_page(viewport={'width': 1440, 'height': 1000}, accept_downloads=True)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/*', lambda route: route.continue_()
                   if route.request.method == 'GET' and route.request.url.startswith(base + '/') else route.abort())
        page.goto(base + '/web/fund-flow.html?observed_date=2026-06-01')
        page.wait_for_selector('.flow-member')
        assert page.locator('#observation').input_value() == '2026-06-01'
        assert '2026-06-01' in page.locator('#summary').inner_text()
        for interval in ('6m', 'all', '3m'):
            page.locator(f'[data-range="{interval}"]').click()
            assert page.locator('#observation').input_value() == '2026-06-01'
        page.locator('#latest').click()
        assert page.locator('#observation').input_value() > '2026-06-01'
        page.goto(base + '/web/fund-flow.html?observed_date=2026-06-06')
        page.wait_for_selector('.flow-member')
        assert page.locator('#observation').input_value() == '2026-06-05'
        assert '请求日 2026-06-06' in page.locator('#date-note').inner_text()
        assert '实际采用 2026-06-05' in page.locator('#date-note').inner_text()

        page.goto(base + '/web/overview.html')
        page.wait_for_selector('.overview-strategy-card')
        for card in page.locator('.overview-strategy-card').all():
            link = card.locator('.overview-strategy-name').get_attribute('href')
            query = parse_qs(urlparse(link).query)
            shown_day = card.locator('.overview-strategy-date').inner_text().split()[-1].replace('-', '')
            assert query['observed_date'] == [shown_day]
            assert query.get('snapshot_id')
        page.locator('#industry-rs-type').select_option('CANDIDATE')
        page.wait_for_selector('.overview-rs-item')
        summary = page.request.get(base + '/api/overview/industry-top3?ranking=CANDIDATE').json()
        leader = summary['industries'][0]
        page.locator('#overview-industry-strength-link').click()
        page.wait_for_url('**/industry-strength.html?*')
        page.wait_for_function("document.querySelector('#strength-status')?.textContent.includes('候选排名')", timeout=90000)
        assert page.locator('#strength-ranking-type').input_value() == 'CANDIDATE'
        assert page.locator('#strength-date-input').input_value() == summary['observationDate']
        assert page.locator('#strength-score').inner_text() == f"{leader['rs']:.1f}"
        assert page.locator('#strength-rank').inner_text() == f"{leader['rank']} / 31"
        stale_url = page.url.replace(leader['inputDigest'], 'obsolete')
        page.goto(stale_url)
        page.wait_for_function("document.querySelector('#strength-status')?.textContent.includes('版本已变化')", timeout=90000)

        page.goto(base + '/web/index.html?strategy=dividend-hs300&snapshot_id=obsolete')
        page.wait_for_function("document.querySelector('#message').textContent.includes('原总览快照已变化')")
        page.goto(base + '/web/nasdaq-premium.html')
        page.wait_for_selector('#snapshotStatus[data-state="ready"]', timeout=90000)
        payload = page.request.get(base + '/api/nasdaq-premium/dashboard').json()
        assert page.locator('#tbl tbody tr').count() == len(payload['rows']) == 18
        assert page.locator('#sectorCards > button').count() == 4
        for row in payload['rows']:
            displayed = page.locator('#tbl tbody tr').filter(has_text=row['code'])
            assert f"{row['premium']:+.2f}%" in displayed.inner_text()
            assert displayed.locator('time').get_attribute('datetime') == row['time']
        page.locator('#chartTabs > button').nth(1).click()
        assert page.locator('#chartTabs > button').nth(1).get_attribute('aria-pressed') == 'true'
        assert 'NaN' not in page.locator('#chart').inner_html()
        page.locator('#btnRefresh').click()
        page.wait_for_selector('#snapshotStatus[data-state="ready"]')
        page.set_viewport_size({'width': 390, 'height': 844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert errors == [], errors
        browser.close()
        print('PASS historical dates, card links, candidate rank/version, skill premium snapshot/chart/refresh, mobile layout')


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8001')
