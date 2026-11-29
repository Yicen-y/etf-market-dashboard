const {chromium}=require('playwright');
const assert=require('node:assert/strict'),path=require('node:path'),os=require('node:os');
const base=process.env.UI_BASE_URL||'http://127.0.0.1:8002';
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});try{
 const p=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[];p.on('pageerror',e=>errors.push(e.message));
 await p.goto(`${base}/web/overview.html`);await p.waitForSelector('#overview-content:not(.hidden)');
 assert.equal(await p.locator('.overview-return-box').count(),2,'both return bases must render without a click');
 assert.equal(await p.locator('[data-return-basis]').count(),0,'remove switching controls');
 await p.waitForFunction(()=>document.querySelector('[data-return-panel=index]').dataset.state!=='loading');
 const actual=await(await p.request.get(`${base}/api/rotation/overview`)).json();
 const left=p.locator('[data-return-panel=etf]'),right=p.locator('[data-return-panel=index]');
 assert.match(await left.innerText(),/ETF 价格/);assert.match(await right.innerText(),/全收益指数/);
 const diff=(actual.etf.returns['512530'].value-actual.etf.returns['562310'].value)*100;
 assert.equal(await left.locator('.briefing-return-difference strong').innerText(),Math.abs(diff).toFixed(2));
 assert.notEqual(await right.locator('.briefing-return-difference strong').innerText(),'—');
 const query=new URLSearchParams({codes:'H00821,H00918',start:actual.etf.base_date,end:actual.etf.data_date,snapshot_id:actual.snapshot_id});
 const index=await(await p.request.get(`${base}/api/snapshot/index-view?${query}`)).json();
 const start=index.records.find(r=>r.tradeDate===actual.etf.base_date),end=index.records.find(r=>r.tradeDate===actual.etf.data_date);
 const growth=end.values.H00918/start.values.H00918-1,dividend=end.values.H00821/start.values.H00821-1;
 assert.equal(await right.locator('.briefing-return-difference strong').innerText(),Math.abs((dividend-growth)*100).toFixed(2));
 assert.equal(await left.locator('.briefing-return-axis').innerText(),await right.locator('.briefing-return-axis').innerText(),'same scale for direct comparison');
 assert.match(await left.innerText(),/不含分红再投资/);assert.match(await right.innerText(),/包含分红再投资/);
 for(const width of [1440,1280,768,390,320]){
  await p.setViewportSize({width,height:1100});const a=await left.boundingBox(),b=await right.boundingBox();
  assert(a.x<b.x&&Math.abs(a.y-b.y)<2,`same row at ${width}`);
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`overflow at ${width}`);
  if(width===1440)await p.locator('.overview-etf-panel').screenshot({path:path.join(os.tmpdir(),'overview-returns-desktop.png')});
  if(width===390)await p.locator('.overview-etf-panel').screenshot({path:path.join(os.tmpdir(),'overview-returns-mobile.png')});
 }
 await p.route('**/api/snapshot/index-view?*',r=>r.fulfill({status:503,json:{detail:'test unavailable'}}));
 await p.reload();await p.waitForFunction(()=>document.querySelector('[data-return-panel=index]')?.dataset.state==='unavailable');
 assert.equal(await left.locator('.briefing-return-difference strong').innerText(),Math.abs(diff).toFixed(2));
 assert.equal(await right.locator('.briefing-return-difference strong').innerText(),'—');
 assert.match(await right.innerText(),/暂不可用/);assert.deepEqual(errors,[]);
 console.log('PASS two simultaneous return boxes, left/right layout at five widths, real ETF/index data and isolated index failure');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
