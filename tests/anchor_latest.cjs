const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true}),context=await b.newContext({viewport:{width:1440,height:1100}});
 await context.addInitScript(()=>{if(!localStorage.getItem('anchor-suite-v3'))localStorage.setItem('anchor-suite-v3',JSON.stringify({single:{code:'881001.WI',date:'20261120',range:'6m',mode:'history',locked:false}}));});
 const p=await context.newPage(),errors=[];p.on('pageerror',e=>errors.push(e.message));
 const ready=()=>p.waitForFunction(()=>document.querySelector('#suite-content')?.getAttribute('aria-busy')==='false'&&document.querySelector('#suite-readings').children.length,{},{timeout:90000});
 await p.goto('http://127.0.0.1:8001/web/overview.html');await p.locator('.mobile-nav-toggle').click();await p.locator('a[href="./anchor.html"]').first().click();await ready();
 assert.equal(await p.locator('#single-picker').inputValue(),'881001.WI');assert.equal(await p.locator('#suite-date').inputValue(),'2026-11-23');assert((await p.locator('#suite-readings').innerText()).includes('5269.36'));
 const data=await(await p.request.get('http://127.0.0.1:8001/api/anchor/metrics?index_code=881001.WI')).json(),rows=data.indexes['881001.WI'].rows;
 assert.equal(rows.find(r=>r.tradeDate==='20261120').close,5194.02);assert.equal(rows.at(-1).tradeDate,'20261123');assert.equal(rows.at(-1).close,5269.36);
 await p.screenshot({path:'artifacts/anchor-refinement/wind23-live.png',fullPage:true});
 await p.locator('#suite-date').fill('2026-11-20');await p.locator('#suite-date').blur();await p.reload();await ready();assert.equal(await p.locator('#suite-date').inputValue(),'2026-11-20');assert((await p.locator('#suite-readings').innerText()).includes('5194.02'));
 await p.locator('#suite-latest').click();assert.equal(await p.locator('#suite-date').inputValue(),'2026-11-23');await p.reload();await ready();assert.equal(await p.locator('#suite-date').inputValue(),'2026-11-23');
 assert.deepEqual(errors,[]);fs.writeFileSync('artifacts/anchor-refinement/wind23-browser.json',JSON.stringify({latest:rows.at(-1),confirmedNov20:5194.02,errors},null,2));await b.close();console.log('PASS: normal entry and existing latest-following state show Nov23; locked Nov20 survives reload; API and page values agree.');
})().catch(e=>{console.error(e);process.exit(1)});
