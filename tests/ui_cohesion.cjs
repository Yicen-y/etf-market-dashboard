/* Real local APIs, delayed responses and user-visible route identity regression. */
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const os = require('node:os');
const fs = require('node:fs');
const path = require('node:path');
const base = process.env.UI_BASE_URL || 'http://127.0.0.1:8002';
const evidence = path.join(os.tmpdir(), 'codex-ui-cohesion');
fs.mkdirSync(evidence, {recursive:true});

(async () => {
  const browser = await chromium.launch({channel:'chrome', headless:true});
  try {
    const context = await browser.newContext({viewport:{width:1440,height:1000},acceptDownloads:true});
    const page = await context.newPage();
    const errors = [], frames = [], checks = [];
    page.on('pageerror', error => errors.push(error.message));
    await context.addInitScript(() => {
      window.__cohesionFrames = [];
      let previous = '';
      function frame() {
        const title = document.getElementById('page-title');
        if (title) {
          const item = {title:title.textContent,view:document.documentElement.dataset.dashboardView,
            etf:!!document.getElementById('etf-metrics')?.getClientRects().length};
          const key = JSON.stringify(item);
          if (key !== previous) { previous=key;window.__cohesionFrames.push(item); }
        }
        if (performance.now() < 10000) requestAnimationFrame(frame);
      }
      requestAnimationFrame(frame);
    });
    let hold = true, fail = false;
    await page.route('**/api/snapshot/index-view?**', async route => {
      if (hold) await new Promise(resolve => setTimeout(resolve, 650));
      if (fail) return route.fulfill({status:503,json:{detail:'UI regression test outage'}});
      return route.continue();
    });
    const ready = async strategy => {
      await page.waitForFunction(strategy => window.activeDashboard===strategy &&
        !document.documentElement.hasAttribute('data-ui-loading') &&
        (strategy==='dividend-growth' ? document.querySelector('#kpis').children.length===5 :
          !!document.querySelector('#prism-observation h2')), strategy, {timeout:90000});
      await page.waitForTimeout(120);
    };
    await page.goto(`${base}/web/index.html?strategy=prism`, {waitUntil:'domcontentloaded'});
    assert.equal(await page.locator('#page-title').innerText(), '风格轮动三棱镜');
    assert(!(await page.locator('#etf-metrics').isVisible()));
    assert(await page.locator('#dashboard-view-placeholder').isVisible());
    await ready('prism');
    frames.push(...await page.evaluate(() => window.__cohesionFrames));
    assert(frames.every(frame => frame.title==='风格轮动三棱镜' && !frame.etf), JSON.stringify(frames));
    assert(!(await page.evaluate(() => echarts.getInstanceByDom(document.getElementById('prism-main-chart')))),
      'folded cumulative chart must not initialize before it is opened');
    assert.equal(await page.locator('#prism-table tbody tr').count(), 0);
    await page.locator('#toggle-prism-table').click();
    assert(await page.locator('#prism-table tbody tr').count() > 1000);
    await page.locator('#toggle-prism-table').click();
    await page.locator('.pw-cumulative summary').click();
    assert(await page.locator('#prism-main-chart').isVisible());
    await page.waitForFunction(() => {
      const chart = echarts.getInstanceByDom(document.getElementById('prism-main-chart'));
      return chart && chart.getWidth() > 100 && chart.getOption().series[0]?.data.length > 1000;
    });
    const download = page.waitForEvent('download');
    await page.locator('#download-prism-csv').click();
    assert((await download).suggestedFilename().endsWith('.csv'));
    await page.locator('.pw-cumulative summary').click();
    checks.push('cold prism identity is correct in every sampled frame; deferred table and CSV retain actual history');

    // A slow request must not paint over a newer selection, including A -> B -> A.
    await page.evaluate(id => switchDashboard(id), 'dividend-hs300');
    assert.equal(await page.locator('#page-title').innerText(), '风格轮动三棱镜');
    assert(!(await page.locator('#etf-metrics').isVisible()));
    await page.evaluate(id => switchDashboard(id), 'growth-value-300');
    await page.evaluate(id => switchDashboard(id), 'dividend-hs300');
    await ready('dividend-hs300');
    assert((await page.locator('.pw-picker-trigger').innerText()).includes('沪深300'));
    await page.evaluate(id => switchDashboard(id), 'dividend-growth');
    await ready('dividend-growth');
    await page.waitForFunction(() => document.querySelector('#index-kpis').children.length===4, {}, {timeout:90000});
    assert(await page.locator('#main-chart').isVisible());
    assert(await page.locator('#index-total-chart').isVisible());
    await page.locator('#benchmark-date').fill('2026-01-05');
    await page.locator('#benchmark-date').blur();
    assert((await page.locator('#etf-metrics-context').innerText()).includes('2026-01-05'));
    checks.push('rapid strategy switches preserve final selection; ETF metrics and two original charts remain');

    fail = true;
    await page.evaluate(id => switchDashboard(id), 'nonferrous-chemical');
    await page.locator('#dashboard-view-retry').waitFor({state:'visible'});
    assert.equal(await page.locator('#page-title').innerText(), '风格轮动三棱镜');
    assert(!(await page.locator('#etf-metrics').isVisible()));
    fail = false; hold = false;
    await page.locator('#dashboard-view-retry').click();
    await ready('nonferrous-chemical');
    checks.push('failed selection keeps target view and can retry without reloading the application');

    await page.screenshot({path:path.join(evidence,'prism-desktop.png'),fullPage:false});
    for (const width of [320,390,768,1280,1440]) {
      await page.setViewportSize({width,height:1000});
      await page.waitForTimeout(150);
      assert(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth), `overflow ${width}`);
    }
    await page.emulateMedia({reducedMotion:'reduce'});
    await page.locator('.pw-picker-trigger').click();
    assert(await page.locator('.pw-picker-panel').isVisible());
    assert.equal(await page.locator('.ui-surface-enter').count(),0);
    await page.keyboard.press('Escape');
    assert(!(await page.locator('.pw-picker-panel').isVisible()));
    assert.deepEqual(errors, []);
    fs.writeFileSync(path.join(evidence,'result.json'),JSON.stringify({checks,frames,errors},null,2));
    console.log(JSON.stringify({checks,errors,evidence}));
  } finally { await browser.close(); }
})().catch(error => { console.error(error);process.exit(1); });
