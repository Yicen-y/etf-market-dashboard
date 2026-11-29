/* End-to-end local export validation. Artifacts stay in the OS temporary directory. */
const {chromium}=require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const base=process.env.UI_BASE_URL||'http://127.0.0.1:8003';
const out=path.join(os.tmpdir(),'codex-page-exports');fs.mkdirSync(out,{recursive:true});
const routes=['overview.html','anchor.html','fund-flow.html','index.html?strategy=dividend-growth','index.html?strategy=prism','industry-rotation.html','industry-strength.html','dividend-research.html','nasdaq-premium.html','bond-value.html','data-center.html','job-detail.html','settings.html'];
async function capture(page){
 const end=Date.now()+90000;let last;
 while(Date.now()<end){try{return await page.evaluate(()=>window.DashboardReport.capture());}catch(e){if(!/加载|读取|核对|等待/.test(e.message))throw e;last=e;await page.waitForTimeout(700);}}
 throw last;
}
async function render(request,snapshot,format){
 const post=await request.post(`${base}/api/exports`,{data:{...snapshot,format}});assert(post.ok(),await post.text());const {id}=await post.json();
 const end=Date.now()+120000;
 while(Date.now()<end){const response=await request.get(`${base}/api/exports/${id}`);assert(response.ok());const job=await response.json();
  if(job.state==='FAILED')throw Error(job.error);
  if(job.state==='SUCCEEDED'){const file=await request.get(`${base}/api/exports/${id}/download`);assert(file.ok());return {body:await file.body(),job};}
  await new Promise(resolve=>setTimeout(resolve,500));
 }throw Error('export timed out');
}
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});try{
 const page=await browser.newPage({viewport:{width:1440,height:1000},acceptDownloads:true});const errors=[];page.on('pageerror',e=>errors.push(e.message));const results=[];
 for(const route of routes){
  await page.goto(`${base}/web/${route}`);await page.waitForSelector('#report-export-menu');await page.waitForTimeout(1500);
  await capture(page);
  if(route==='settings.html'){await page.locator('#credential-ifind').fill('EXPORT-SECRET-SENTINEL');}
  const before=await page.evaluate(()=>({url:location.href,scrollY,open:[...document.querySelectorAll('details')].map(d=>d.open),inputs:[...document.querySelectorAll('input,select')].map(n=>[n.id,n.value])}));
  const snapshot=await capture(page);assert(snapshot.html.length>100);assert(!snapshot.html.includes('EXPORT-SECRET-SENTINEL'));
  if(route==='fund-flow.html')for(const name of ['华泰柏瑞','易方达','华夏','嘉实'])assert(snapshot.html.includes(name),`missing member ${name}`);
  const after=await page.evaluate(()=>({url:location.href,scrollY,open:[...document.querySelectorAll('details')].map(d=>d.open),inputs:[...document.querySelectorAll('input,select')].map(n=>[n.id,n.value])}));assert.deepEqual(after,before,`capture changed live state ${route}`);
  const stem=route.replace(/[^a-z0-9]+/gi,'-');fs.writeFileSync(path.join(out,stem+'.html'),snapshot.html);
  const png=await render(page.request,snapshot,'png');assert.equal(png.body.subarray(1,4).toString(),'PNG');fs.writeFileSync(path.join(out,stem+'.png'),png.body);
  const pdf=await render(page.request,snapshot,'pdf');assert.equal(pdf.body.subarray(0,4).toString(),'%PDF');fs.writeFileSync(path.join(out,stem+'.pdf'),pdf.body);
  results.push({route,title:snapshot.title,png:png.body.length,pdf:pdf.body.length});console.log(JSON.stringify(results.at(-1)));
  for(const width of [1440,390,320]){await page.setViewportSize({width,height:1000});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`page overflow ${route} ${width}`);}
  await page.setViewportSize({width:1440,height:1000});
 }
 await page.goto(`${base}/web/overview.html`);await page.waitForTimeout(1800);await capture(page);
 await page.locator('#report-export-menu summary').click();const downloadPromise=page.waitForEvent('download',{timeout:120000});await page.locator('[data-report-format=png]').click();const download=await downloadPromise;assert(download.suggestedFilename().endsWith('.png'));await download.saveAs(path.join(out,'ui-download.png'));
 await page.setViewportSize({width:390,height:900});await page.locator('#report-export-menu summary').click();await page.locator('#report-export-menu summary').click();const box=await page.locator('.report-export-options').boundingBox();assert(box&&box.x>=0&&box.x+box.width<=390);await page.keyboard.press('Escape');assert.equal(await page.locator('#report-export-menu').getAttribute('open'),null);
 await page.screenshot({path:path.join(out,'mobile-menu.png')});assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({results,errors},null,2));console.log(`PASS all pages PNG/PDF, current state retained, credential omitted, UI download and mobile menu: ${out}`);
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
