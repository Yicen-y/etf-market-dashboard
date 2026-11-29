const {chromium}=require('playwright');const assert=require('node:assert/strict'),os=require('node:os'),path=require('node:path');
const base=process.env.UI_BASE_URL||'http://127.0.0.1:8002';
(async()=>{const b=await chromium.launch({channel:'chrome',headless:true});try{const p=await b.newPage({viewport:{width:1440,height:1100}}),errors=[];p.on('pageerror',e=>errors.push(e.message));await p.goto(`${base}/web/overview.html`);await p.waitForSelector('#overview-content:not(.hidden)');
 assert.equal(await p.locator('#overview-flow-chart').count(),1,'overview must show a curve chart instead of the daily list');
 await p.waitForFunction(()=>window.echarts?.getInstanceByDom(document.getElementById('overview-flow-chart'))?.getOption().series.length===4);
 const get=()=>p.evaluate(()=>echarts.getInstanceByDom(document.getElementById('overview-flow-chart')).getOption());
 const overview=await(await p.request.get(`${base}/api/rotation/overview`)).json();const end=String(overview.observation_date).replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3');
 const payload=await(await p.request.get(`${base}/api/fund-flow/overview?preset=core_four&start=2000-01-01&end=${end}`)).json();
 for(const range of ['3m','6m','1y','3y','5y','all']){await p.locator(`[data-overview-flow-range="${range}"]`).click();const option=await get(),days=option.xAxis[0].data;
  assert.equal(option.series.length,4);assert(days.at(-1)<=end);assert.equal(await p.locator(`[data-overview-flow-range="${range}"]`).getAttribute('aria-pressed'),'true');
  const expected=require('../web/flow-model.js').build(payload.rows,payload.codes,days);
  for(let i=0;i<4;i++){assert.deepEqual(option.series[i].data,expected.per[payload.codes[i]]);assert.equal(option.series[i].connectNulls,false);}
 }
 for(const width of [1440,1280,768,390,320]){await p.setViewportSize({width,height:1100});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`overflow ${width}`);if(width===1440||width===390)await p.locator('.overview-topic--flow').screenshot({path:path.join(os.tmpdir(),`overview-flow-${width}.png`)});}
 let fail=true;await p.route('**/api/fund-flow/overview?*',r=>fail?r.fulfill({status:503,json:{detail:'测试历史读取失败'}}):r.continue());
 await p.reload();await p.waitForSelector('#overview-flow-retry:not([hidden])');
 assert.match(await p.locator('#fund-flow-meta').innerText(),/暂不可用/);
 assert.equal(await p.evaluate(()=>echarts.getInstanceByDom(document.getElementById('overview-flow-chart'))?.getOption()?.series?.length||0),0,'failed load must not retain stale curves');
 fail=false;await p.locator('#overview-flow-retry').click();await p.waitForFunction(()=>echarts.getInstanceByDom(document.getElementById('overview-flow-chart'))?.getOption().series.length===4);
 assert(!(await p.locator('#overview-flow-retry').isVisible()));assert.deepEqual(errors,[]);
 console.log('PASS overview flow: four actual cumulative series, all six ranges match detail model, observed-date cutoff, five widths, failure/retry, no page errors');
}finally{await b.close();}})().catch(e=>{console.error(e);process.exit(1)});
