const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const out=require('node:path').join(require('node:os').tmpdir(),'codex-overview-briefing');
const base=process.env.UI_BASE_URL||'http://127.0.0.1:8002';
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1100}});
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  const response=await page.request.get(`${base}/api/rotation/overview`);
  assert(response.ok());const actual=await response.json();
  await page.goto(`${base}/web/overview.html`);
  await page.waitForFunction(()=>document.querySelector('.briefing-return-difference strong'));
  await page.waitForFunction(()=>!document.querySelector('#briefing-source-state').textContent.includes('核验中'),{},{timeout:90000});
  await page.waitForFunction(()=>document.querySelectorAll('.overview-anchor-reading:not([data-state=loading])').length===3,{},{timeout:90000});
  await page.waitForFunction(()=>document.querySelector('#overview-flow-chart').getAttribute('aria-busy')==='false',{},{timeout:90000});
  const count=actual.groups.flatMap(group=>group.events).filter(event=>event.date===actual.observation_date).length;
  assert.equal(await page.locator('#overview-signals-title').innerText(),'信号总览');
  assert.equal(await page.locator('#signal-new-count').innerText(),String(count));
  const expected=(actual.etf.returns['512530'].value-actual.etf.returns['562310'].value)*100;
  assert.equal(await page.locator('[data-return-panel=etf] .briefing-return-difference strong').innerText(),Math.abs(expected).toFixed(2));
  await page.waitForFunction(()=>document.querySelector('[data-return-panel=index]').dataset.state!=='loading');
  assert((await page.locator('[data-return-panel=index]').innerText()).includes('包含分红再投资'));
  assert.notEqual(await page.locator('[data-return-panel=index] .briefing-return-difference strong').innerText(),Math.abs(expected).toFixed(2));
  assert.equal(await page.locator('[data-return-basis]').count(),0);
  await page.locator('#event-period').selectOption('5');
  const recentGroups=actual.groups.reduce((sum,group)=>sum+new Set(group.events.map(event=>event.date)).size,0);
  if(recentGroups>4)await page.locator('.signal-list-footer button').click();
  assert.equal(await page.locator('.overview-signal-record').count(),recentGroups);
  await page.locator('#event-period').selectOption('1');
  await page.locator('.overview-strategy-more').click();
  assert.equal(await page.locator('.overview-strategy-card').count(),actual.groups.length);
  await page.locator('.overview-strategy-more').click();
  await page.locator('#overview-filter').selectOption('quality');
  assert.equal(await page.locator('.overview-strategy-card').count(),actual.groups.filter(group=>group.quality!=='完整').length);
  await page.locator('#overview-filter').selectOption('all');
  await page.locator('#industry-detail-toggle').click();
  assert.equal(await page.locator('#industry-detail-toggle').getAttribute('aria-expanded'),'true');
  await page.locator('#industry-detail-toggle').click();
  await page.setViewportSize({width:390,height:1000});
  await page.locator('.shell-sidebar-toggle').click();
  assert(await page.locator('body').evaluate(node=>node.classList.contains('sidebar-overlay-open')));
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('.shell-sidebar-toggle').getAttribute('aria-expanded'),'false');
  await page.setViewportSize({width:1440,height:1100});
  await page.locator('#briefing-source-state').click();
  assert(await page.locator('#data-status').isVisible());
  await page.locator('#briefing-sources summary').click();
  const sizes=[];
  for(const width of [1920,1440,768,390,375]){
    await page.setViewportSize({width,height:1100});await page.evaluate(()=>scrollTo(0,0));
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`overflow at ${width}`);
    assert(await page.locator('#event-period').evaluate(node=>parseFloat(getComputedStyle(node).fontSize)>=14));
    const layout=await page.evaluate(()=>({main:document.querySelector('.overview-page').getBoundingClientRect().width,
      events:document.querySelector('#overview-signals').getBoundingClientRect().toJSON(),
      anchors:document.querySelector('#overview-anchors').getBoundingClientRect().toJSON(),
      returns:document.querySelector('.overview-etf-panel').getBoundingClientRect().toJSON(),
      flow:document.querySelector('#overview-flow-chart').getBoundingClientRect().height>=240}));
    assert(layout.main<=1288);assert(layout.flow,`flow chart height at ${width}`);
    assert(layout.events.bottom<=layout.anchors.top);assert(layout.anchors.bottom<=layout.returns.top);
    await page.screenshot({path:`${out}/desktop-${width}.png`,fullPage:true});
    if(width===1440)await page.screenshot({path:`${out}/preview.png`});
    sizes.push({width,...layout});
  }
  const fixture=async(transform)=>{
    const p=await browser.newPage({viewport:{width:390,height:900}});
    await p.route('**/api/rotation/overview',route=>{const data=structuredClone(actual);transform(data);return route.fulfill({json:data});});
    await p.route('**/api/snapshot/index-view?*',route=>route.fulfill({status:503,json:{detail:'fixture index unavailable'}}));
    await p.route('**/api/data-center',route=>route.fulfill({status:503,json:{detail:'fixture source unavailable'}}));
    await p.route('**/api/anchor/metrics?*',route=>route.fulfill({json:{indexes:{H20903:{rows:[{tradeDate:actual.observation_date,deviation:null}]}}}}));
    await p.goto(`${base}/web/overview.html`);await p.waitForFunction(()=>!document.querySelector('#overview-content').classList.contains('hidden'));
    return p;
  };
  let p=await fixture(data=>data.groups.forEach(group=>{group.events=[];group.quality='完整';}));
  assert.equal(await p.locator('#signal-new-count').innerText(),'0');assert.match(await p.locator('#signal-results').innerText(),/该区间无新触发/);await p.close();
  p=await fixture(data=>data.groups.forEach(group=>{group.events=[];group.quality='数据落后或缺失';}));
  assert.match(await p.locator('#signal-results').innerText(),/暂无可确认/);await p.close();
  p=await fixture(data=>{data.groups=[];data.etf.returns['562310'].value=null;});
  assert.equal(await p.locator('#signal-new-count').innerText(),'—');assert.match(await p.locator('#signal-results').innerText(),/数据暂不可用/);
  assert.equal(await p.locator('[data-return-panel=etf] .briefing-return-difference strong').innerText(),'—');
  await p.waitForFunction(()=>document.querySelector('[data-return-panel=index]').dataset.state!=='loading');
  assert.equal(await p.locator('[data-return-panel=index] .briefing-return-difference strong').innerText(),'—');
  await p.waitForFunction(()=>document.querySelector('#briefing-source-state').textContent.includes('暂不可用'));
  assert(!(await p.locator('#briefing-source-state').innerText()).includes('已核验'));await p.close();
  assert.deepEqual(errors,[]);
  fs.writeFileSync(`${out}/checks.json`,JSON.stringify({sizes,errors,actualTriggered:count,expectedEtfDifference:expected,
    interactions:['simultaneous return bases','recent dates','all strategies','quality filter','industry details','menu/Escape','provenance'],
    states:['zero triggers','incomplete inputs','missing groups/return','failed index/source']},null,2));
  console.log('PASS: actual data, 5 widths, 7 interactions, 4 edge-state scenarios; no page errors.');
  await browser.close();
})().catch(error=>{console.error(error);process.exit(1);});
