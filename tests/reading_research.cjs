const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const base=process.env.UI_BASE_URL||'http://127.0.0.1:8002';
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const gate=()=>{let release;return{promise:new Promise(resolve=>release=resolve),release:()=>release()};};
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1000},acceptDownloads:true}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const ah=await(await page.request.get(base+'/api/research/dividend-ah')).json();
  const regression=await(await page.request.get(base+'/api/research/dividend-regression?mode=fixed_asof&fit_start=20121231&sigma=1.5')).json();
  const yieldData=await(await page.request.get(base+'/api/research/dividend-yield?window=5y')).json();
  await page.goto(base+'/web/dividend-research.html');
  await page.waitForFunction(()=>document.querySelectorAll('#ah-table tbody tr').length>0);
  assert(ah.rows.length>500,'real fixture must cover history beyond the former cap');
  assert.equal(await page.locator('#ah-table tbody tr').count(),ah.rows.length,'all A/H records must reach the shared paginator');
  const allRequest=page.waitForRequest(r=>r.url().includes('/api/research/dividend-yield?'));
  await page.locator('#yield-range').selectOption('all');
  const allUrl=new URL((await allRequest).url());
  assert.equal(allUrl.searchParams.get('window'),'5y','display range must not alter percentile calculation window');
  assert(allUrl.searchParams.get('start')<='20000101','all must explicitly request full local history');
  await page.waitForFunction(()=>[...document.querySelectorAll('#yield-table tbody tr')].some(row=>row.cells[0].textContent<'2010-01-01'));

  // A delayed old success and old failure may not replace the selected mode.
  for(const oldFails of [false,true]){
   const old=gate(),arrived=gate();
   await page.route('**/api/research/dividend-regression?*',async route=>{
    const mode=new URL(route.request().url()).searchParams.get('mode');
    if(mode==='fixed_asof'){arrived.release();await old.promise;if(oldFails)return route.fulfill({status:503,json:{detail:'old mode failed'}});}
    return route.fulfill({json:{...regression,mode,annualizedGrowth:mode==='fixed_asof'?0:null,rows:regression.rows.slice(-3)}});
   });
   await page.locator('#mode').selectOption('fixed_asof');await arrived.promise;
   await page.locator('#mode').selectOption('expanding_point_in_time');
   await page.waitForFunction(()=>document.querySelector('#reg-meta').textContent.includes('扩展窗口'));
   old.release();await pause(180);
   assert((await page.locator('#reg-meta').innerText()).includes('扩展窗口'),'selected mode must survive the old response');
   assert((await page.locator('#reg-meta').innerText()).includes('年化趋势 —'),'missing annualized growth must remain unavailable');
   await page.unroute('**/api/research/dividend-regression?*');
  }

  // The remaining tests isolate the date/cost loaders; avoid recalculating the
  // unrelated full historical regression on every synthetic date change.
  await page.route('**/api/research/dividend-regression?*',route=>{
   const mode=new URL(route.request().url()).searchParams.get('mode');
   return route.fulfill({json:{...regression,mode,annualizedGrowth:mode==='fixed_asof'?0:null,rows:regression.rows.slice(-3)}});
  });
  await page.locator('#mode').selectOption('fixed_asof');
  await page.waitForFunction(()=>document.querySelector('#reg-meta').textContent.includes('年化趋势 0.00%'));
  await page.locator('#mode').selectOption('expanding_point_in_time');
  await page.waitForFunction(()=>document.querySelector('#reg-meta').textContent.includes('年化趋势 —'));

  // The date loader also protects its rows/CSV from an older range.
  const oldYield=gate(),yieldArrived=gate();
  await page.route('**/api/research/dividend-yield?*',async route=>{
   const start=new URL(route.request().url()).searchParams.get('start');
   if(start==='20240101'){yieldArrived.release();await oldYield.promise;return route.fulfill({status:503,json:{detail:'old dates failed'}});}
   const day='20250102',row={...yieldData.rows.at(-1),tradeDate:day,qualityStatus:'READY',sampleCount:123};
   return route.fulfill({json:{...yieldData,rows:[row],latest:{...yieldData.latest,yieldDate:day,cn10yDate:day}}});
  });
  await page.locator('#research-start').fill('2024-01-01');await page.locator('#research-start').blur();await yieldArrived.promise;
  await page.locator('#research-start').fill('2025-01-01');await page.locator('#research-start').blur();
  await page.waitForFunction(()=>document.querySelector('#research-status').textContent.includes('2025-01-02'));
  oldYield.release();await pause(180);
  assert((await page.locator('#research-status').innerText()).includes('2025-01-02'));
  const records=page.locator('details.ui-records').filter({has:page.locator('#yield-table')});
  await records.locator(':scope > summary').click();
  await records.locator('.ui-data-tools details > summary').click();
  await records.getByRole('checkbox',{name:'原始状态',exact:true}).check();
  await records.getByRole('checkbox',{name:'分位样本数',exact:true}).check();
  assert((await page.locator('#yield-table tbody tr:visible').innerText()).includes('READY'));
  assert((await page.locator('#yield-table tbody tr:visible').innerText()).includes('123'));
  await page.keyboard.press('Escape');
  const yieldMore=page.locator('details.reading-more').filter({has:page.locator('#yield-export')});
  await yieldMore.locator(':scope > summary').click();
  const yieldDownload=page.waitForEvent('download');await page.locator('#yield-export').click();
  const fs=require('node:fs'),yieldCsv=fs.readFileSync(await(await yieldDownload).path(),'utf8');
  assert(yieldCsv.includes('20250102')&&yieldCsv.includes('READY')&&!yieldCsv.includes('20240102'));
  await page.unroute('**/api/research/dividend-yield?*');

  const oldBacktest=gate(),backtestArrived=gate();
  await page.route('**/api/research/dividend-ah-backtest?*',async route=>{
   const cost=new URL(route.request().url()).searchParams.get('cost_bps');
   if(cost==='5'){backtestArrived.release();await oldBacktest.promise;return route.fulfill({status:503,json:{detail:'old cost failed'}});}
   return route.fulfill({json:{qualityStatus:'UNVERIFIED_SOURCE',startDate:'20250101',endDate:'20250102',summary:[],observationCount:2,dataWarning:'fixture source warning'}});
  });
  await page.locator('#ah-cost-bps').fill('5');await page.locator('#ah-backtest').click();await backtestArrived.promise;
  await page.locator('#ah-cost-bps').fill('10');await page.locator('#ah-backtest').click();
  await page.waitForFunction(()=>document.querySelector('#ah-backtest-state').textContent.includes('2025-01-01'));
  oldBacktest.release();await pause(180);
  assert((await page.locator('#ah-backtest-state').innerText()).includes('2025-01-01'));
  const context=page.locator('details.reading-details').filter({has:page.locator('#ah-backtest-context')});
  await context.locator(':scope > summary').click();
  assert((await page.locator('#ah-backtest-context').innerText()).includes('fixture source warning'));

  await page.goto(base+'/web/nasdaq-premium.html',{waitUntil:'domcontentloaded'});
  await page.waitForSelector('#snapshotStatus[data-state="ready"]');
  assert.equal(await page.locator('#tbl tbody tr').count(),18,'skill dashboard covers all 18 ETFs');
  assert.equal(await page.locator('#sectorCards > button').count(),4);
  const failed=await browser.newPage();
  await failed.route('**/api/nasdaq-premium/**',route=>route.fulfill({status:503,json:{detail:'test outage'}}));
  await failed.goto(base+'/web/nasdaq-premium.html',{waitUntil:'domcontentloaded'});
  await failed.waitForSelector('#snapshotStatus[data-state="error"]');
  assert(!(await failed.locator('#snapshotContent').isVisible()));
  const phone=await browser.newPage({viewport:{width:390,height:900},isMobile:true,hasTouch:true});
  phone.on('pageerror',error=>errors.push(error.message));
  await phone.goto(base+'/web/dividend-research.html',{waitUntil:'domcontentloaded'});
  await phone.waitForFunction(()=>document.querySelectorAll('#yield-table tbody tr').length>0);
  const phoneRecords=phone.locator('details.ui-records').filter({has:phone.locator('#yield-table')});
  await phoneRecords.locator(':scope > summary').tap();
  await phoneRecords.locator('.ui-data-tools details > summary').tap();
  await phoneRecords.getByRole('checkbox',{name:'原始状态',exact:true}).tap();
  await phoneRecords.getByRole('checkbox',{name:'分位样本数',exact:true}).tap();
  assert(await phone.locator('#yield-table th[data-ui-column="raw-status"]').isVisible());
  assert(await phone.locator('#yield-table th[data-ui-column="sample-count"]').isVisible());
  assert(await phone.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]);
  console.log('PASS full A/H/raw history; all-range with fixed percentile basis; independent response guards; unavailable growth; touch/keyboard-accessible raw state and limits; original CSV');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
