const {chromium}=require('playwright'),assert=require('node:assert/strict');
const base=process.env.UI_BASE_URL||'http://127.0.0.1:8003';
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});try{
 for(const file of ['dividend-research.html','data-center.html']){
  const page=await browser.newPage();let blocked=true;const releases=[];
  await page.route('**/api/**',async route=>{if(blocked)await new Promise(resolve=>releases.push(resolve));await route.continue();});
  await page.goto(`${base}/web/${file}`);await page.waitForFunction(()=>window.DashboardUI.pendingReportRequests()>0);
  const error=await page.evaluate(async()=>{try{await DashboardReport.capture();return '';}catch(e){return e.message;}});
  assert.match(error,/仍在读取/,`${file} must block a premature report`);
  blocked=false;releases.forEach(resolve=>resolve());await page.waitForFunction(()=>DashboardUI.pendingReportRequests()===0,{},{timeout:90000});
  const snapshot=await page.evaluate(()=>DashboardReport.capture());assert(!snapshot.html.includes('当前结果搜索'));
  assert.equal(await page.evaluate(html=>[...new DOMParser().parseFromString(html,'text/html').querySelectorAll('summary')].filter(n=>n.textContent.trim()==='显示列').length,snapshot.html),0);
  await page.close();
 }
 const page=await browser.newPage();await page.goto(`${base}/web/settings.html`);await page.waitForFunction(()=>DashboardUI.pendingReportRequests()===0);
 for(const [id,value]of [['ifind-local-code','H00300'],['ifind-source-code','000300.SH'],['ifind-start-date','2026-10-01'],['ifind-end-date','2026-11-27'],['credential-ifind','SECRET-NO-EXPORT']])await page.locator('#'+id).fill(value);
 const settings=await page.evaluate(()=>DashboardReport.capture());for(const value of ['H00300','000300.SH','2026-10-01','2026-11-27'])assert(settings.html.includes(value));assert(!settings.html.includes('SECRET-NO-EXPORT'));await page.close();
 console.log('PASS delayed real dividend/data-center reads prevent partial reports; report omits table tools');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
