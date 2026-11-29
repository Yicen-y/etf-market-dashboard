const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const os = require('node:os');
const base = process.env.ETF_TEST_URL || 'http://127.0.0.1:8001';
const codes = ['H00821','H00918','932000CNY010','H20180','H20035'];
(async () => {
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    const errors=[]; page.on('pageerror',e=>errors.push(e.message));
    const ready = () => page.waitForFunction(() => document.querySelector('#suite-content')?.getAttribute('aria-busy') === 'false' && document.querySelectorAll('.suite-chart').length > 0);
    await page.goto(base+'/web/anchor.html?index_code=H00821'); await ready();
    assert.equal(await page.locator('#single-picker option').count(),9);
    for (const code of codes) {
      await page.locator('#single-picker').selectOption(code); await ready();
      const payload = await (await page.request.get(base+'/api/anchor/metrics?index_code='+code)).json();
      const latest = payload.indexes[code].rows.at(-1);
      const chart = await page.locator('.suite-chart').first().evaluate(node => {
        const option=echarts.getInstanceByDom(node).getOption();
        return {close:option.series.find(s=>s.id==='close').data.at(-1),ma:option.series.find(s=>s.id==='ma').data.at(-1)};
      });
      assert.equal(chart.close,latest.close); assert.equal(chart.ma,latest.ma);
      assert.equal(await page.locator('.suite-chart').count(),2);
      assert(!(await page.locator('#status').innerText()).includes('读取失败'));
      await page.locator('[data-single-mode="atlas"]').click();
      assert(await page.locator('#atlas-area').isVisible());
      const paths=await page.locator('#atlas-area svg path').evaluateAll(nodes=>nodes.map(n=>n.getAttribute('d')));
      assert(paths.some(d=>d.length>100) && paths.every(d=>!d.includes('NaN')));
      await page.locator('[data-single-mode="history"]').click();
    }
    await page.locator('#single-picker').selectOption('H00821'); await ready();
    await page.evaluate(()=>scrollTo(0,0));
    await page.screenshot({path:path.join(os.tmpdir(),'anchor-five-single.png')});
    await page.locator('#anchor-parameters-open').click();
    await page.locator('#suite-window').fill('400');
    await page.locator('#suite-method').selectOption('std');
    await page.locator('#single-parameter-form button[type="submit"]').click(); await ready();
    assert((await page.locator('#suite-readings').innerText()).includes('MA400'));
    await page.locator('#single-picker').selectOption('H00918'); await ready();
    assert.equal(await page.locator('#suite-window').inputValue(),'1250');
    await page.locator('#single-picker').selectOption('H00821'); await ready();
    assert.equal(await page.locator('#suite-window').inputValue(),'400');
    assert.equal(await page.locator('#suite-method').inputValue(),'std');
    await page.reload(); await ready();
    assert.equal(await page.locator('#single-picker').inputValue(),'H00821');
    assert((await page.locator('#suite-readings').innerText()).includes('MA400'));
    await page.locator('#tab-compare').click(); await ready();
    await page.locator('#compare-picker > summary').click();
    for (const code of codes) {await page.locator(`#compare-options input[value="${code}"]`).check(); await ready();}
    for (const code of ['H20903','H00922']) {await page.locator(`#compare-options input[value="${code}"]`).uncheck(); await ready();}
    assert.equal(await page.locator('#compare-options input:checked').count(),5);
    await page.locator('#compare-picker > summary').click();
    await page.locator('[data-compare-mode="parallel"]').click();
    assert.equal(await page.locator('.suite-chart').count(),5);
    await page.locator('[data-compare-mode="overlay"]').click();
    assert.equal(await page.locator('.suite-chart').count(),1);
    const count=await page.locator('.suite-chart').evaluate(node=>echarts.getInstanceByDom(node).getOption().series.filter(s=>s.type==='line').length);
    assert.equal(count,5);
    await page.locator('#suite-metric').selectOption('normalized');
    assert(!(await page.locator('#suite-range-note').innerText()).includes('没有共同基准日'));
    await page.evaluate(()=>scrollTo(0,0));
    await page.screenshot({path:path.join(os.tmpdir(),'anchor-five-compare.png')});
    await page.locator('[data-compare-mode="ruler"]').click();
    assert.equal(await page.locator('#ruler-area .suite-ruler-row').count(),5);
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert.deepEqual(errors,[]);
    console.log('PASS: five new total-return indexes match live chart points/MA; separate parameters, standard deviation, reload, five-index parallel/overlay/rulers, normalized comparison, mobile, zero page errors.');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
