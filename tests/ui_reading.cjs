/* Approved reading improvements; real APIs and existing business controls. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const base=process.env.UI_BASE_URL||'http://127.0.0.1:8002';
const out=path.join(os.tmpdir(),'codex-ui-reading');fs.mkdirSync(out,{recursive:true});
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1000},acceptDownloads:true}),errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(`${base}/web/anchor.html`);
    await page.waitForSelector('#suite-readings h2');
    assert(await page.evaluate(()=>!!window.DashboardReading),'shared reading controls must be installed');
    assert(!(await page.locator('#anchor-parameter-panel').isVisible()),'parameters must start collapsed');
    assert(await page.locator('#single-picker').isVisible());
    assert(await page.locator('#suite-date').isVisible());
    assert(await page.locator('.suite-reading-metrics > span > span').first().evaluate(n=>parseFloat(getComputedStyle(n).fontSize)>=13));
    await page.locator('#anchor-parameters-open').click();
    assert(await page.locator('#anchor-parameter-panel').isVisible());
    await page.locator('#anchor-parameters-open').click();
    assert(!(await page.locator('#anchor-parameter-panel').isVisible()));
    assert.equal(await page.evaluate(()=>document.activeElement.id),'anchor-parameters-open');
    await page.screenshot({path:path.join(out,'anchor-desktop.png')});

    for(const file of ['index.html?strategy=prism','industry-rotation.html']){
      await page.goto(`${base}/web/${file}`);
      await page.waitForSelector('.pw-observation h2');
      const detail=page.locator('details.pw-details');
      assert.equal(await detail.getAttribute('open'),null);
      assert(await page.locator('.pw-date-controls input[type=date]').isVisible());
      await detail.locator(':scope > summary').click();
      assert(await page.locator('.pw-snapshot').isVisible());
      assert(await page.locator('.pw-snapshot strong').count()>6);
      await detail.locator(':scope > summary').click();
      assert(!(await page.locator('.pw-snapshot').isVisible()));
      assert(await page.locator('.pw-cumulative-base').isVisible(),'visible cumulative returns need their common base outside the folded metrics');
      assert(/共同基准日 \d{4}-\d{2}-\d{2}/.test(await page.locator('.pw-cumulative-base').innerText()));
    }

    await page.goto(`${base}/web/dividend-research.html`);
    await page.waitForFunction(()=>document.querySelectorAll('#yield-table tbody tr').length>100);
    const details=page.locator('details.ui-records').filter({has:page.locator('#yield-table')});
    assert(!(await page.locator('#yield-table').isVisible()));
    await details.locator(':scope > summary').click();
    const total=await page.locator('#yield-table tbody tr').count();
    const distant=await page.locator('#yield-table tbody tr').nth(80).locator('td').first().innerText();
    const visibleRows=()=>page.locator('#yield-table tbody tr:visible');
    assert.equal(await visibleRows().count(),20);
    const first=await visibleRows().first().innerText();
    await details.getByRole('button',{name:'下一页',exact:true}).click();
    assert.notEqual(await visibleRows().first().innerText(),first);
    await details.locator('.ui-data-tools input[type=search]').fill(distant);
    assert.equal(await visibleRows().count(),1,'search must include rows outside the current page');
    assert((await visibleRows().first().innerText()).includes(distant));
    await details.locator('.ui-data-tools input[type=search]').fill('');
    assert.equal(await visibleRows().count(),20);
    assert(total>100);
    await page.screenshot({path:path.join(out,'research-table.png')});

    await page.goto(`${base}/web/fund-flow.html`);
    await page.waitForSelector('.flow-member');
    assert.equal(await page.locator('.flow-member .reading-row-action').count(),4);
    const more=page.locator('details.reading-more').filter({has:page.locator('#backfill')});
    const closedHeight=await more.evaluate(n=>n.parentElement.getBoundingClientRect().height);
    await more.locator(':scope > summary').click();
    assert(await page.locator('#backfill').isVisible());
    assert(Math.abs(await more.evaluate(n=>n.parentElement.getBoundingClientRect().height)-closedHeight)<1,'More should overlay the work surface without shifting the toolbar');
    await page.keyboard.press('Escape');
    assert.equal(await more.getAttribute('open'),null);
    await page.locator('.flow-member').first().focus();
    await page.keyboard.press('Enter');
    assert(await page.locator('#member-detail').isVisible());
    assert.equal(await page.evaluate(()=>document.activeElement.id),'detail-close');
    await page.locator('#detail-close').click();
    assert(await page.locator('.flow-member').first().evaluate(n=>n===document.activeElement));
    for(const width of [1280,768,390,320]){
      await page.setViewportSize({width,height:1000});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`flow overflow ${width}`);
    }
    await page.screenshot({path:path.join(out,'flow-mobile.png')});
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({checks:['anchor label/parameters/focus','both prism disclosures and dates','full-result pagination/search','flow actions/details/mobile'],errors,out}));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
