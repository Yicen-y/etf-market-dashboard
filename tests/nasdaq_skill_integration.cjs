const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const base = process.env.ETF_TEST_URL || 'http://127.0.0.1:8001';

(async () => {
  const browser = await chromium.launch({channel:'chrome', headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    const errors = [], requests = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => requests.push(request.url()));
    await page.goto(base + '/web/overview.html', {waitUntil:'networkidle'});
    await page.locator('a[href="./nasdaq-premium.html"]').click();
    await page.waitForSelector('#snapshotStatus[data-state="ready"]');
    assert(page.url().endsWith('/web/nasdaq-premium.html'));
    assert.equal(await page.locator('iframe').count(), 0);
    assert.equal(await page.locator('a[href="./nasdaq-premium.html"][aria-current="page"]').count(), 1);
    const response = await page.request.get(base + '/api/nasdaq-premium/dashboard');
    assert(response.headers()['cache-control'].includes('no-store'));
    const data = await response.json();
    const source = path.join(__dirname,'../.agents/skills/@indiv-wangjingboge/wj-nasdaq-etf-premium-monitor/out/data.json');
    assert.deepEqual(data, JSON.parse(fs.readFileSync(source,'utf8')));
    assert.equal(await page.locator('#tbl tbody tr').count(), 18);
    for (const row of data.rows) {
      const displayed = page.locator('#tbl tbody tr').filter({hasText:row.code});
      assert((await displayed.innerText()).includes((row.premium > 0 ? '+' : '') + row.premium.toFixed(2) + '%'));
      assert.equal(await displayed.locator('time').getAttribute('datetime'), row.time);
    }
    assert(!requests.some(url => url.includes('/api/nasdaq-premium/series')));
    const chartStates = [];
    for (let i=0; i<4; i++) {
      await page.locator('#chartTabs > button').nth(i).click();
      assert.equal(await page.locator('#chartTabs > button[aria-pressed="true"]').count(), 1);
      const chart = await page.locator('#chart').innerHTML();
      assert(chart.length > 1000 && !chart.includes('NaN'));
      chartStates.push(chart);
    }
    assert.equal(new Set(chartStates).size, 4);
    await page.locator('#sectorCards > button').nth(1).focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('#sectorCards > button').nth(1).getAttribute('aria-pressed'), 'true');
    await page.locator('#sectorCards > button').first().click();
    const before = await page.locator('#tbl tbody').innerText();
    await page.route('**/api/nasdaq-premium/dashboard', route => route.fulfill({status:503,json:{detail:'outage'}}));
    await page.locator('#btnRefresh').click();
    await page.waitForSelector('#snapshotStatus[data-state="error"]');
    assert.equal(await page.locator('#tbl tbody').innerText(), before);
    assert(await page.locator('#snapshotContent').isVisible());
    await page.unroute('**/api/nasdaq-premium/dashboard');
    await page.locator('#btnRefresh').click();
    await page.waitForSelector('#snapshotStatus[data-state="ready"]');
    await page.locator('.shell-sidebar-toggle').click();
    assert(await page.locator('body').evaluate(node => node.classList.contains('sidebar-collapsed')));
    await page.locator('.shell-sidebar-toggle').click();
    await page.evaluate(() => scrollTo(0,0));
    const frame = await page.evaluate(() => ({sidebar:document.querySelector('.strategy-sidebar').getBoundingClientRect().right, header:document.querySelector('.app-topbar').getBoundingClientRect().left, top:document.querySelector('.app-topbar').getBoundingClientRect().top}));
    assert(Math.abs(frame.sidebar-frame.header) < 2 && Math.abs(frame.top) < 2);
    await page.screenshot({path:path.join(os.tmpdir(),'nasdaq-integrated-desktop.png')});
    await page.setViewportSize({width:390,height:844});
    await page.evaluate(() => scrollTo(0,0));
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.equal(await page.locator('#tbl th').evaluateAll(nodes => nodes.filter(n => getComputedStyle(n).display !== 'none').length), 5);
    await page.screenshot({path:path.join(os.tmpdir(),'nasdaq-integrated-mobile.png')});
    const failed = await browser.newPage();
    await failed.route('**/api/nasdaq-premium/dashboard', route => route.fulfill({status:503,json:{detail:'outage'}}));
    await failed.goto(base+'/web/nasdaq-premium.html');
    await failed.waitForSelector('#snapshotStatus[data-state="error"]');
    assert(!(await failed.locator('#snapshotContent').isVisible()));
    assert.deepEqual(errors, []);
    console.log('PASS original navigation, canonical skill data, 18 ETF rows, 4 charts, keyboard, reload/recovery, explicit failure, shell, desktop/mobile; no page errors.');
  } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exitCode=1;});
