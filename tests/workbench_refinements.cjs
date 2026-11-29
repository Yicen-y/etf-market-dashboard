// Display-only regressions. Fixture values exist only in an isolated browser DOM.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('fs');
const base=process.env.DASHBOARD_TEST_URL||'http://127.0.0.1:8001';
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  const checks=[],errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  const go=async route=>{await page.goto(`${base}/web/${route}.html`);await page.waitForSelector('.workbench-location');};
  const visibleOrder=()=>page.locator('#anchor-table tbody tr:not([hidden]) td:first-child').allTextContents();
  await go('anchor');await page.waitForSelector('.anchor-observation-card');
  await page.locator('#anchor-table-toggle').click();await page.waitForSelector('#anchor-table tbody tr');
  await page.evaluate(()=>{
    const table=document.getElementById('anchor-table');
    table.tHead.innerHTML='<tr><th data-ui-column="identity">标的</th><th data-ui-column="amount" data-ui-type="number">收益</th><th data-ui-column="state" data-ui-status="true">验证结论</th><th data-ui-column="action" data-ui-sort="false" data-ui-essential="true">核对</th></tr>';
    table.tBodies[0].innerHTML=[
      ['A','-2%（历史）',''],['B','-10%（历史）',''],['C','0%（参考）',''],
      ['D','1,200.25 万元（候选）',''],['E','—',''],['F','0%',' data-sort-value="-0.001"']
    ].map(([id,value,raw])=>`<tr><td>${id}</td><td${raw}>${value}</td><td>待核验</td><td><button>详情</button></td></tr>`).join('');
  });
  const tools=page.locator('.ui-data-tools').first();
  await page.getByRole('button',{name:'按收益排序',exact:true}).click();
  assert.deepEqual(await visibleOrder(),['B','A','F','C','D','E']);
  await page.getByRole('button',{name:'按收益排序',exact:true}).click();
  assert.deepEqual(await visibleOrder(),['D','C','F','A','B','E']);
  checks.push('signed numeric suffixes, units, raw values, zero and missing values sort correctly both ways');
  assert(await tools.locator('select option').allTextContents().then(items=>items.includes('待核验')));
  checks.push('status metadata survives a renamed header');
  await tools.getByRole('button',{name:'清除本表筛选'}).click();
  assert.deepEqual(await visibleOrder(),['A','B','C','D','E','F']);
  await tools.locator('summary').click();
  assert(await tools.locator('label').filter({hasText:'核对'}).locator('input').isDisabled());
  checks.push('clear sorting restores source order and action columns remain protected');
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'按收益排序',exact:true}).click();
  await page.evaluate(()=>{
    const table=document.getElementById('anchor-table');
    table.tHead.innerHTML='<tr><th data-ui-column="identity">标的</th><th data-ui-column="note" data-ui-type="text">备注</th><th data-ui-column="amount" data-ui-type="number">收益（更名）</th></tr>';
    table.tBodies[0].innerHTML='<tr><td>A</td><td>A</td><td>2%（历史）</td></tr><tr><td>B</td><td>Z</td><td>-10%（历史）</td></tr>';
  });
  await page.waitForFunction(()=>document.querySelector('#anchor-table tbody tr td').textContent==='B');
  assert.deepEqual(await visibleOrder(),['B','A']);
  checks.push('sort follows its column key when async headers change order or labels');

  await go('data-center');await page.waitForSelector('#dc-series tr');
  const section=page.locator('#dc-series-section'),sectionTools=section.locator('.ui-data-tools');
  assert.equal(await sectionTools.locator('select:visible').count(),0);
  assert.equal(await sectionTools.locator('input[type=search]:visible').count(),0);
  const table=section.locator('table');
  assert.equal(await table.locator('thead th').nth(1).isVisible(),false);
  assert.equal(await table.locator('thead th').nth(4).isVisible(),true);
  assert.equal(await table.locator('thead th').nth(7).isVisible(),true);
  assert.equal(await table.locator('thead th').nth(12).isVisible(),true);
  checks.push('no duplicate series filters; essential date quality publication and actions stay visible');
  await sectionTools.locator('summary').click();
  await sectionTools.locator('.ui-column-menu label').filter({hasText:'主来源 / 实际来源 / 上游'}).locator('input').check();
  await page.reload();await page.waitForSelector('#dc-series tr');
  assert(await table.locator('thead th').nth(2).isVisible());
  await page.evaluate(()=>document.querySelector('#dc-series-section th[data-ui-column="column-2"]').firstChild.firstChild.textContent='来源证据（新文案）');
  assert(await table.locator('thead th').nth(2).isVisible());
  checks.push('column visibility persists on reload and is keyed independently of the label');
  await sectionTools.locator('summary').click();
  await sectionTools.getByRole('button',{name:'恢复默认列'}).click();
  assert(!(await table.locator('thead th').nth(2).isVisible()));
  await page.reload();await page.waitForSelector('#dc-series tr');
  assert(!(await table.locator('thead th').nth(2).isVisible()));
  checks.push('default columns restore and remain default after reload');

  await page.setViewportSize({width:390,height:420});
  await sectionTools.locator('summary').scrollIntoViewIfNeeded();
  await sectionTools.locator('summary').click();
  const bounded=async selector=>page.locator(selector).evaluate(el=>{
    const r=el.getBoundingClientRect();return r.x>=0&&r.y>=0&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1;
  });
  assert(await bounded('#dc-series-section .ui-column-menu'));
  await page.keyboard.press('Escape');
  assert(await sectionTools.locator('summary').evaluate(el=>el===document.activeElement));
  await sectionTools.locator('summary').click();await page.locator('.workbench-location').click();
  assert.equal(await sectionTools.locator('details').getAttribute('open'),null);
  checks.push('short viewport menu stays bounded; Escape restores focus; outside click closes');

  await go('industry-strength');await page.waitForSelector('#strength-tabs button');
  await page.locator('#strength-search').scrollIntoViewIfNeeded();await page.locator('#strength-search').fill('银行');
  assert(await bounded('#ui-industry-options'));
  await page.locator('#ui-industry-options button').first().click();
  assert.equal(await page.locator('#strength-search').getAttribute('aria-expanded'),'false');
  assert(await page.locator('#strength-search').evaluate(el=>el===document.activeElement));
  checks.push('industry mouse selection closes popover and restores input focus');
  await page.locator('#strength-search').fill('银');await page.locator('#strength-search').press('ArrowUp');
  assert(await page.locator('#strength-search').getAttribute('aria-activedescendant'));
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('#strength-search').getAttribute('aria-expanded'),'false');
  checks.push('industry ArrowUp and Escape work');

  // Text magnification at 200% stresses wrapping without changing business UI.
  await page.addStyleTag({content:'body{zoom:2}'});
  await page.locator('#strength-search').scrollIntoViewIfNeeded();await page.locator('#strength-search').fill('银行');
  assert(await bounded('#ui-industry-options'));
  checks.push('industry surface stays in viewport at 200% magnification');
  const touchContext=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  const touchPage=await touchContext.newPage();
  await touchPage.goto(`${base}/web/industry-strength.html`);await touchPage.waitForSelector('#strength-tabs button');
  await touchPage.locator('#strength-search').fill('银行');
  await touchPage.locator('#ui-industry-options button').first().tap();
  assert.equal(await touchPage.locator('#strength-search').getAttribute('aria-expanded'),'false');
  await touchPage.waitForFunction(()=>document.querySelector('#strength-tabs [aria-pressed=true]')?.textContent.includes('银行'));
  checks.push('emulated touch selects an industry and closes the surface');
  await touchContext.close();
  assert.deepEqual(errors,[]);
  fs.mkdirSync('artifacts/workbench-refinements',{recursive:true});
  fs.writeFileSync('artifacts/workbench-refinements/checks.json',JSON.stringify({checks,errors},null,2));
  console.log(checks);
  await browser.close();
})().catch(error=>{console.error(error);process.exit(1);});
