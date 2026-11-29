const {chromium}=require('playwright');const assert=require('node:assert/strict');const fs=require('node:fs');
(async()=>{fs.mkdirSync('artifacts/prism-research',{recursive:true});const b=await chromium.launch({channel:'chrome',headless:true});const p=await b.newPage({viewport:{width:1440,height:1100}});const errors=[];p.on('pageerror',e=>errors.push(e.message));
await p.goto('http://127.0.0.1:8001/web/index.html?strategy=prism');await p.waitForFunction(()=>document.querySelector('#prism-snapshot h3'));
assert.equal(await p.locator('[data-prism-range=all]').getAttribute('class'),'prism-range-button active');const base=await p.locator('#benchmark-date').inputValue();
await p.locator('[data-prism-range="3y"]').click();
const target=await p.evaluate(()=>{const i=Math.round((prismInteraction.viewStart+prismInteraction.viewEnd)/2);return{i,x:charts.spread.convertToPixel({xAxisIndex:0},i)};});
await p.locator('#prism-spread-chart').click({position:{x:target.x,y:110}});
await p.mouse.move(10,10);await p.waitForTimeout(180);
assert.equal(await p.evaluate(()=>prismInteraction.lockedIndex),target.i,'chart locks actual date');
const selected=await p.locator('#research-date').inputValue();
await p.locator('.research-cumulative summary').click();await p.waitForTimeout(200);
assert.equal(await p.locator('#research-date').inputValue(),selected);
const values=await p.evaluate(()=>{const i=prismInteraction.lockedIndex;return{row:prismInteraction.rows[i],labels:prismInteraction.labels,readings:document.querySelector('#prism-snapshot').innerText,cursors:prismChartList().map(chart=>chart.getOption().series[0].markLine.data.find(x=>x.name==='观察日').xAxis),widths:prismChartList().map(chart=>chart.getOption().grid[0].left)};});
assert(values.cursors.every(day=>day===values.row.tradeDate));assert(values.readings.includes(values.row.ratio.toFixed(3)));assert(values.readings.includes((values.row.return40Spread*100).toFixed(2)));assert(values.readings.includes(values.row.rsiMa242.toFixed(1)));assert(values.widths.every(width=>width===64));
await p.locator('[data-prism-range="6m"]').click();assert.equal(await p.locator('#research-date').inputValue(),await p.evaluate(()=>keyToIso(prismInteraction.dates[prismInteraction.viewEnd])));assert.equal(await p.locator('#benchmark-date').inputValue(),base);
await p.locator('#research-date').fill('2026-11-15');await p.locator('#research-date').blur();assert.equal(await p.locator('#research-date').inputValue(),'2026-11-13');assert((await p.locator('#research-date-state').innerText()).includes('采用最近有效'));
await p.locator('[data-prism-range="1y"]').click();assert.equal(await p.locator('#research-date').inputValue(),'2026-11-13');
await p.locator('#research-slider').fill(await p.evaluate(()=>String(prismInteraction.viewEnd-10)));await p.locator('#research-slider').dispatchEvent('input');assert.equal(await p.evaluate(()=>prismInteraction.lockedIndex),await p.evaluate(()=>prismInteraction.viewEnd-10));
await p.locator('.research-slider button').click();assert.equal(await p.locator('#research-date-state').innerText(),'最新交易日');assert.equal(await p.locator('#research-date').inputValue(),await p.evaluate(()=>keyToIso(prismInteraction.dates.at(-1))));
await p.locator('[data-prism-range=all]').click();await p.locator('.research-cumulative summary').click();
for(const width of[1440,390]){await p.setViewportSize({width,height:1100});await p.evaluate(()=>{document.activeElement.blur();prismHideTips();scrollTo(0,0)});await p.mouse.move(1,1);await p.waitForTimeout(300);assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);await p.screenshot({path:`artifacts/prism-research/${width}.png`,fullPage:true});}
await p.setViewportSize({width:1440,height:1100});await p.locator('[data-strategy="dividend-hs300"]').click();await p.waitForFunction(()=>prismInteraction.labels.a!=='成长100R');assert(!(await p.locator('#prism-snapshot').innerText()).includes('成长100R'));await p.locator('[data-strategy="dividend-growth"]').click();await p.waitForFunction(()=>!document.body.classList.contains('prism-active'));assert.equal(await p.locator('.research-date-controls').isVisible(),false);
assert.deepEqual(errors,[]);fs.writeFileSync('artifacts/prism-research/checks.json',JSON.stringify({selected,values,errors},null,2));console.log('PASS: required journey, raw readings, 4 cursors, range retention/fallback, weekend, slider/latest, strategy switch, 2 widths.');await b.close();})().catch(e=>{console.error(e);process.exit(1)});

