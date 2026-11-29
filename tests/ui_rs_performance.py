"""Read-only RS payload, timing, interaction and request-order regression."""
import json
from statistics import median
import sys
from time import perf_counter

from playwright.sync_api import sync_playwright


def run(base):
    measurements = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        for _ in range(3):
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route('**/*', lambda route: route.continue_()
                       if route.request.method == 'GET' and route.request.url.startswith(base + '/') else route.abort())
            started = perf_counter()
            page.goto(base + '/web/industry-strength.html', wait_until='domcontentloaded')
            page.wait_for_function("document.querySelectorAll('#rs-matrix tbody tr').length === 31", timeout=90000)
            elapsed = perf_counter() - started
            resources = page.evaluate("performance.getEntriesByType('resource').filter(r => r.name.includes('/api/industry-strength/')).map(r => ({url:r.name, bytes:r.transferSize}))")
            assert len(resources) == 3, resources
            assert sum('/series?' in row['url'] for row in resources) == 1
            assert sum('/cross-section?' in row['url'] for row in resources) == 1
            assert sum(row['bytes'] for row in resources) < 1_000_000
            measurements.append({'seconds': round(elapsed, 3), 'requests': len(resources),
                                 'bytes': sum(row['bytes'] for row in resources)})
            assert not errors, errors
            page.close()

        page = browser.new_page(viewport={'width': 1440, 'height': 1000})
        requests = []
        page.on('request', lambda request: requests.append(request.url) if '/api/industry-strength/' in request.url else None)
        page.goto(base + '/web/industry-strength.html?ranking=CANDIDATE')
        page.wait_for_function("document.querySelectorAll('#rs-matrix tbody tr').length === 31")
        day = page.locator('#strength-date-input').input_value()
        first_code = page.locator('#rs-industry-select').input_value()
        other_code = next(code for code in page.locator('#rs-industry-select option').evaluate_all('nodes => nodes.map(n => n.value)') if code != first_code)
        before = len(requests)
        page.locator('#rs-industry-select').select_option(other_code)
        page.wait_for_function("code => document.querySelector('#rs-matrix .rs-selected')?.dataset.code === code", arg=other_code)
        assert len(requests) == before + 1, requests[before:]
        assert '/series?' in requests[-1]
        series = page.request.get(base + f'/api/industry-strength/series?code={other_code}&ranking=CANDIDATE').json()
        row = next(row for row in series['rows'] if row['tradeDate'] == day)
        cells = page.locator(f'#rs-matrix tr[data-code="{other_code}"] td').all_text_contents()
        assert cells[5] == f"{row['rs']:.1f}"
        assert cells[6] == f"{row['close']:.2f}"
        historical = series['rows'][-41]['tradeDate']
        previous = series['rows'][-61]['tradeDate']
        page.locator('#strength-date-input').fill(historical)
        page.locator('#strength-date-input').blur()
        page.wait_for_function("day => document.querySelector('#rs-shift-context').textContent.includes(day)", arg=previous)
        old = next(row for row in series['rows'] if row['tradeDate'] == previous)
        shifts = page.locator(f'#rs-shifts tr[data-code="{other_code}"] td').all_text_contents()
        assert shifts[1] == str(old['rank'])
        before = len(requests)
        for tab in ('matrix', 'shifts', 'ranking'):
            page.locator(f'#rs-tab-{tab}').click()
        page.set_viewport_size({'width': 390, 'height': 844})
        page.wait_for_timeout(200)
        assert len(requests) == before
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('#strength-unlock').click()
        page.wait_for_function("day => document.querySelector('#strength-date-input').value === day", arg=day)
        page.close()

        # Hold an older board response while a newer observation finishes.
        page = browser.new_page()
        page.goto(base + '/web/industry-strength.html?ranking=CANDIDATE')
        page.wait_for_function("document.querySelectorAll('#rs-matrix tbody tr').length === 31")
        async_errors = []
        page.on('pageerror', lambda error: async_errors.append(str(error)))
        held = []
        page.route(f'**/api/industry-strength/cross-section?*day={historical}*', lambda route: held.append(route))
        page.locator('#strength-date-input').fill(historical)
        page.locator('#strength-date-input').blur()
        page.wait_for_timeout(200)
        newer = series['rows'][-21]['tradeDate']
        page.locator('#strength-date-input').fill(newer)
        page.locator('#strength-date-input').blur()
        page.wait_for_function("day => document.querySelector('#rs-shift-context').textContent.includes('观察日 ' + day)", arg=newer)
        assert held
        for route in held:
            route.abort()
        page.wait_for_timeout(100)
        assert f'观察日 {newer}' in page.locator('#rs-shift-context').inner_text()
        assert not async_errors, async_errors
        page.close()
        browser.close()
    print(json.dumps({'loads': measurements, 'medianSeconds': median(item['seconds'] for item in measurements),
                      'checks': 'single selected history, shared cross-section, prior20, tabs, mobile, request cancellation'}, ensure_ascii=False))


if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8001')
