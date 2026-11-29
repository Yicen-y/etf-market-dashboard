/* Approved overview framework: real local browser plus isolated API edge cases. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const base=process.env.UI_BASE_URL||'http://127.0.0.1:8002';
const out=path.join(os.tmpdir(),'codex-overview-monitor');fs.mkdirSync(out,{recursive:true});
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1100}}),errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(`${base}/web/overview.html`);
    await page.waitForSelector('#overview-content:not(.hidden)');
    assert.equal(await page.locator('#overview-signals h1').count(),1,'one unified signal panel must replace the old headline');
    await page.waitForFunction(()=>document.querySelectorAll('.overview-anchor-reading[data-state]:not([data-state=loading])').length===3);
    assert.equal(await page.locator('.overview-anchor-reading').count(),3);
    assert.equal(await page.locator('.overview-anchor-reading h3').allTextContents().then(x=>x.join(',')),'万得全A,中证A股全收益,中证红利全收益');
    const actual=await (await page.request.get(`${base}/api/rotation/overview`)).json();
    const today=actual.groups.flatMap(g=>g.events||[]).filter(e=>e.date===actual.observation_date);
    assert.equal(await page.locator('#signal-new-count').textContent(),String(today.length));
    assert.match(await page.locator('#signal-persistent').innerText(),/未接入/);
    for(const module of ['anchor','rs','industry']){
      await page.locator(`[data-signal-module=${module}]`).click();
      assert.match(await page.locator('#signal-results').innerText(),/规则待配置/);
      assert.equal(await page.locator('#signal-results .overview-signal-record').count(),0);
    }
    await page.locator('[data-signal-module=all]').click();
    assert.equal(await page.locator('#signal-new-count').textContent(),String(today.length));
    await page.locator('#signal-rules summary').click();assert(await page.locator('#signal-rules table').isVisible());
    await page.locator('#signal-rules summary').click();
    let detailHref;
    for(const code of ['881001.WI','H20903','H00922']){
      const href=await page.locator(`.overview-anchor-reading[data-code="${code}"] h3 a`).getAttribute('href');
      const url=new URL(href,base);assert.equal(url.searchParams.get('index_code'),code);assert(url.searchParams.get('observed_date'));
      assert.equal(url.searchParams.get('ma_window'),'1250','detail must retain the overview calculation context');
      if(code==='H20903')detailHref=href;
    }
    for(const width of [1440,1280,768,390,320]){
      await page.setViewportSize({width,height:1100});await page.evaluate(()=>scrollTo(0,0));
      await page.waitForFunction(()=>[...document.querySelectorAll('.overview-anchor-ruler svg')].every(svg=>Math.abs(svg.viewBox.baseVal.width-svg.parentElement.clientWidth)<2));
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`overflow ${width}`);
      const order=await page.evaluate(()=>['overview-signals','overview-anchors','overview-etf-title'].map(id=>document.getElementById(id).getBoundingClientRect().top));
      assert(order[0]<order[1]&&order[1]<order[2]);
      if([1440,390].includes(width))await page.screenshot({path:path.join(out,`overview-${width}.png`),fullPage:true});
    }
    await page.evaluate(()=>document.body.style.zoom='2');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'200% layout');
    assert.deepEqual(errors,[]);await page.close();

    // Each scenario is supplied at the API boundary; assertions inspect real DOM behavior.
    const fixture=structuredClone(actual);fixture.observation_date='20261127';
    const event=(id,day='20261127')=>({strategy:id,date:day,field:'rsi14',label:'RSI 上穿70',previous:69,value:71,threshold:70});
    fixture.groups=Array.from({length:6},(_,i)=>({...actual.groups[0],id:`fixture-${i}`,name:`测试策略 ${i+1}`,data_date:'20261127',quality:i===5?'数据缺失':'完整',events:[event(`fixture-${i}`)]}));
    fixture.groups[0].events.push({...event('fixture-0'),field:'return40Spread',label:'收益差上穿均线',previous:.01,value:.02,threshold:.015},event('fixture-0','20261126'),event('fixture-0','20261130'));
    const edge=await browser.newPage({viewport:{width:1440,height:1100}}),edgeErrors=[];
    edge.on('pageerror',e=>edgeErrors.push(e.message));let failed=true;const requests=[];
    await edge.route('**/api/rotation/overview',r=>r.fulfill({json:fixture}));
    await edge.route('**/api/anchor/metrics?*',async r=>{
      const params=new URL(r.request().url()).searchParams,code=params.get('index_code');requests.push(Object.fromEntries(params));
      if(code==='H00922'&&failed)return r.fulfill({status:503,json:{detail:'测试数据暂不可读'}});
      const row={tradeDate:code==='H00922'?'20261126':'20261127',close:100,ma:100,lower:code==='881001.WI'?80:85,upper:code==='881001.WI'?125:115,quality:'READY',deviation:code==='881001.WI'?0:code==='H20903'?null:.15};
      return r.fulfill({json:{indexes:{[code]:{provenance:code==='881001.WI'?'WIND_MCP_CALENDAR_PASS_RETURN_TYPE_UNCONFIRMED':'LEGACY_UNVERIFIED',rows:[{...row,tradeDate:'20261125',deviation:.12},row,{...row,tradeDate:'20261130',deviation:.9}]}}}});
    });
    await edge.goto(`${base}/web/overview.html`);
    await edge.waitForFunction(()=>document.querySelectorAll('.overview-anchor-reading[data-state]:not([data-state=loading])').length===3);
    assert.equal(await edge.locator('#signal-new-count').innerText(),'7');
    assert.match(await edge.locator('#signal-undetermined').innerText(),/1 组/);
    assert.equal(await edge.locator('.overview-signal-record').count(),4);
    await edge.locator('.signal-list-footer button').focus();await edge.keyboard.press('Enter');
    assert.equal(await edge.locator('.overview-signal-record').count(),6);
    assert(await edge.locator('.signal-list-footer button').evaluate(n=>document.activeElement===n),'focus follows rebuilt disclosure control');
    await edge.locator('.signal-record-details summary').first().click();
    assert.equal(await edge.locator('.signal-event-detail').count(),7);
    assert.match(await edge.locator('.signal-record-details').first().innerText(),/1.00 pp.*2.00 pp/);
    const eventUrl=new URL(await edge.locator('.signal-record-head a').first().getAttribute('href'),base);
    assert.equal(eventUrl.searchParams.get('strategy'),'fixture-0');assert.equal(eventUrl.searchParams.get('observed_date'),'2026-11-27');
    await edge.locator('#event-period').selectOption('5');await edge.locator('.signal-list-footer button').click();
    assert.equal(await edge.locator('.overview-signal-record').count(),7,'prior day included, future day excluded');
    assert.match(await edge.locator('.signal-list-footer').innerText(),/8 条事件/);
    assert.equal(await edge.locator('#signal-new-count').innerText(),'7','headline remains the observation-day count');
    const wind=edge.locator('[data-code="881001.WI"]'),csi=edge.locator('[data-code="H20903"]'),dividend=edge.locator('[data-code="H00922"]');
    assert.equal(await wind.locator('.overview-anchor-value').innerText(),'0.00%');
    assert.equal(await csi.locator('.overview-anchor-value').innerText(),'—','missing current row cannot use an earlier valid value');
    assert.match(await dividend.innerText(),/测试数据暂不可读/);
    assert(requests.every(r=>r.ma_window==='1250'));
    assert.equal(requests.find(r=>r.index_code==='881001.WI').upper_pct,'0.25');
    assert.equal(requests.find(r=>r.index_code==='881001.WI').lower_pct,'0.2');
    failed=false;await edge.locator('#overview-anchor-retry').click();
    await edge.waitForFunction(()=>document.querySelector('[data-code="H00922"] .overview-anchor-value').textContent==='+15.00%');
    assert.match(await dividend.innerText(),/2026-11-26.*早于观察日/);
    assert.match(await edge.locator('#anchor-meta').innerText(),/实际数据日见各项/);
    await edge.screenshot({path:path.join(out,'edge-states.png'),fullPage:true});
    fixture.groups.forEach(g=>{g.events=[];g.quality='完整';});await edge.reload();await edge.waitForSelector('#overview-content:not(.hidden)');
    assert.equal(await edge.locator('#signal-new-count').innerText(),'0');assert.match(await edge.locator('#signal-results').innerText(),/该区间无新触发/);
    fixture.groups[0].quality='数据缺失';await edge.reload();await edge.waitForSelector('#overview-content:not(.hidden)');
    assert.match(await edge.locator('#signal-results').innerText(),/暂无可确认/);
    fixture.groups=[];await edge.reload();await edge.waitForSelector('#overview-content:not(.hidden)');
    assert.equal(await edge.locator('#signal-new-count').innerText(),'—');assert.match(await edge.locator('#signal-results').innerText(),/数据暂不可用/);
    assert.deepEqual(edgeErrors,[]);await edge.close();
    const detail=await browser.newPage({viewport:{width:1440,height:1100}}),detailRequests=[];
    const saved={window:250,method:'std',pct:{up:12,down:8},std:{up:3,down:2}};
    await detail.addInitScript(value=>{if(!sessionStorage.getItem('monitor-detail-seeded')){localStorage.setItem('anchor-suite-v3',JSON.stringify({single:{code:'H20903',range:'1y',mode:'history'},singleParams:{H20903:value}}));sessionStorage.setItem('monitor-detail-seeded','1');}},saved);
    await detail.route('**/api/anchor/metrics?*',r=>{detailRequests.push(Object.fromEntries(new URL(r.request().url()).searchParams));return r.continue();});
    await detail.goto(new URL(detailHref,`${base}/web/overview.html`).href);
    await detail.waitForSelector('#suite-readings h2');
    assert.equal(detailRequests.at(-1).ma_window,'1250');assert.equal(detailRequests.at(-1).channel,'pct');
    assert.deepEqual(await detail.evaluate(()=>JSON.parse(localStorage.getItem('anchor-suite-v3')).singleParams.H20903),saved);
    await detail.locator('[data-suite-range="5y"]').click();
    assert.deepEqual(await detail.evaluate(()=>JSON.parse(localStorage.getItem('anchor-suite-v3')).singleParams.H20903),saved,'range changes must not save the temporary overview parameters');
    await detail.reload();await detail.waitForSelector('#suite-readings h2');assert.equal(detailRequests.at(-1).ma_window,'1250');
    await detail.locator('#anchor-parameters-open').click();
    assert.equal(await detail.locator('#suite-window').inputValue(),'1250');assert.equal(await detail.locator('#suite-method').inputValue(),'pct');
    await detail.goto(`${base}/web/anchor.html?index_code=H20903`);await detail.waitForSelector('#suite-readings h2');
    assert.equal(detailRequests.at(-1).ma_window,'250');assert.equal(detailRequests.at(-1).channel,'std');
    await detail.goto(new URL(detailHref,`${base}/web/overview.html`).href);await detail.waitForSelector('#suite-readings h2');
    await detail.locator('#anchor-parameters-open').click();await detail.locator('#suite-window').fill('300');
    await detail.waitForFunction(()=>JSON.parse(localStorage.getItem('anchor-suite-v3')).singleParams.H20903.window===300);
    assert.equal(new URL(detail.url()).searchParams.get('ma_window'),null,'explicit parameter change must leave entry override mode');
    await detail.close();
    console.log('PASS overview framework: real data, five widths/200%, aggregation/range/disclosure/focus, inactive rules, zero/missing/future/stale/failed anchors/retry; linked parameters preserve saved preferences and explicit edits work');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
