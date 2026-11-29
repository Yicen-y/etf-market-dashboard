/* Browser plugin not available: use the installed Playwright and local APIs. */
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const base = process.env.UI_BASE_URL || 'http://127.0.0.1:8002';
const output = path.join(os.tmpdir(), 'codex-flow-cumulative');
fs.mkdirSync(output, {recursive:true});

(async () => {
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    const errors = [], checks = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => {if(message.type()==='error')errors.push(message.text());});
    const ready = () => page.waitForFunction(() =>
      !document.querySelector('#preset').hasAttribute('aria-busy') &&
      document.querySelectorAll('.flow-member').length > 0);
    const chartData = () => page.locator('#history-chart').evaluate(node => {
      const option = echarts.getInstanceByDom(node).getOption();
      return {days:option.xAxis[0].data,series:option.series.map(s=>({name:s.name,data:s.data}))};
    });
    await page.goto(`${base}/web/fund-flow.html`);
    await ready();
    assert((await page.title()).includes('沪深300'));
    assert((await page.locator('#summary').innerText()).includes('亿元'));

    for (const preset of ['core_four','original_shanghai_five','all_six']) {
      await page.locator('#preset').selectOption(preset);
      await ready();
      const response = await page.request.get(`${base}/api/fund-flow/overview?preset=${preset}&start=2000-01-01&end=latest`);
      assert(response.ok());
      const api = await response.json();
      const commonBase=api.codes.map(code=>api.rows.find(r=>r.etf_code===code).trade_date).sort().at(-1);
      for (const range of ['3y','5y','all']) {
        await page.locator(`[data-range="${range}"]`).click();
        await page.locator('[data-mode="cumulative"]').click();
        const total = await chartData();
        const baseIndex=total.days.indexOf(commonBase);
        assert(baseIndex>=0);
        assert(total.series[0].data.slice(0,baseIndex).every(v=>v===null));
        assert.equal(total.series[0].data[baseIndex],0,`${preset}/${range}: full history must start at its common zero base`);
        assert(total.series[0].data.filter(Number.isFinite).length > 1,'total cumulative curve must contain history');
        assert((await page.locator('#range-note').innerText()).includes('历史基期'));
        await page.locator('[data-mode="members"]').click();
        const members = await chartData();
        assert.equal(members.series.length,api.codes.length);
        for (const series of members.series) {
          assert(series.data.slice(0,baseIndex).every(v=>v===null));
          assert.equal(series.data[baseIndex],0);
          assert(series.data.filter(Number.isFinite).length > 1,`${series.name} curve must contain history`);
          let sum=0,available=true;
          for (let i=baseIndex+1;i<members.days.length;i++) {
            const row=api.rows.find(r=>r.etf_code===series.name&&r.trade_date===members.days[i]);
            if (row?.status!=='PASS'||!Number.isFinite(row.net_flow_yi)) available=false;
            if (available) sum+=row.net_flow_yi;
            if (available) assert(Math.abs(series.data[i]-sum)<1e-9,'cumulative must equal complete raw daily flows');
            else assert.equal(series.data[i],null,'real gaps must stop accumulation');
          }
        }
        // The combined curve uses only dates with complete coverage, not a
        // subtotal from the surviving members after another member is missing.
        for (let i=0;i<total.days.length;i++) {
          const values=members.series.map(s=>s.data[i]);
          if (values.every(Number.isFinite)) assert(Math.abs(total.series[0].data[i]-values.reduce((a,b)=>a+b,0))<1e-8);
          else assert.equal(total.series[0].data[i],null);
        }
        checks.push(`${preset}/${range}: both curves, raw sums and real gaps`);
      }
    }

    await page.locator('#preset').selectOption('core_four');
    await ready();
    await page.locator('[data-mode="cumulative"]').click();
    await page.locator('.flow-history').screenshot({path:path.join(output,'cumulative-desktop.png')});
    await page.locator('[data-mode="members"]').click();
    await page.locator('.flow-history').screenshot({path:path.join(output,'members-desktop.png')});
    await page.locator('[data-range="3m"]').click();
    assert((await chartData()).series.every(s=>Number.isFinite(s.data.at(-1))),'recent complete intervals still rebase independently');
    await page.locator('.flow-key').first().click();
    assert.equal(await page.locator('.flow-key').first().getAttribute('aria-pressed'),'true');
    await page.locator('[data-range="5y"]').click();
    await page.setViewportSize({width:390,height:900});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.locator('.flow-history').screenshot({path:path.join(output,'members-mobile.png')});

    // Isolated transport fixture: a known baseline is not a daily zero, and a
    // later gap is never reclassified as a baseline or silently filled.
    const fixture={codes:['510300.SH','510310.SH'],names:{},historyComplete:true,rows:[]};
    for (const code of fixture.codes) fixture.rows.push({etf_code:code,trade_date:'2026-11-19',status:'BLOCKED',net_flow_yi:null,delta_shares_wan:null,cum_flow_yi:0,shares_adj_wan:10000,nav_adj:4});
    for (const [day,a,b] of [['2026-11-20',1,2],['2026-11-23',3,null],['2026-11-24',3,4]]) {
      for (const [code,value] of fixture.codes.map((c,i)=>[c,i===0?a:b])) fixture.rows.push({etf_code:code,trade_date:day,status:value===null?'BLOCKED':'PASS',net_flow_yi:value});
    }
    const isolated=await browser.newPage();
    isolated.on('pageerror',error=>errors.push(error.message));
    isolated.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
    await isolated.route('**/api/fund-flow/overview?*',route=>route.fulfill({json:fixture}));
    await isolated.goto(`${base}/web/fund-flow.html`);
    await isolated.waitForSelector('.flow-member');
    await isolated.locator('[data-range="all"]').click();
    const data=()=>isolated.locator('#history-chart').evaluate(n=>echarts.getInstanceByDom(n).getOption().series.map(s=>s.data));
    assert.deepEqual((await data())[0],[null,3,null,7]);
    await isolated.locator('[data-mode="cumulative"]').click();
    assert.deepEqual((await data())[0],[0,3,null,null]);
    await isolated.locator('[data-mode="members"]').click();
    assert.deepEqual(await data(),[[0,1,4,7],[0,2,null,null]]);
    assert((await isolated.locator('#range-note').innerText()).includes('2026-11-23 起缺失'));
    assert.equal(await isolated.locator('.flow-key').last().locator('strong').innerText(),'—');
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(output,'checks.json'),JSON.stringify({checks,errors},null,2));
    console.log(JSON.stringify({checks,fixture:'baseline/daily null/gap/rebase passed',errors,output}));
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exit(1);});
