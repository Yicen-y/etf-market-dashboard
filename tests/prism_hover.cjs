const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('fs');
(async()=>{
 fs.mkdirSync('artifacts/prism-hover',{recursive:true});
 const b=await chromium.launch({channel:'chrome'}),p=await b.newPage({viewport:{width:1440,height:1000}}),errors=[];
 p.on('pageerror',e=>errors.push(e.message));
 try{
  for(const kind of ['prism','industry']){
   await p.goto('http://127.0.0.1:8001/web/'+(kind==='prism'?'index.html?strategy=prism':'industry-rotation.html?code=H20596'));
   const prefix=kind==='prism'?'prism':'industry',input=kind==='prism'?'#research-date':'#industry-research-date';
   await p.waitForFunction(prefix=>document.querySelector('#'+prefix+'-snapshot h3'),prefix);
   const chart=p.locator('#'+prefix+'-spread-chart');await chart.scrollIntoViewIfNeeded();
   const points=await p.evaluate(prefix=>{
    const c=echarts.getInstanceByDom(document.querySelector('#'+prefix+'-spread-chart')),o=c.getOption(),n=o.xAxis[0].data.length;
    return [.3,.65].map(f=>{const i=Math.round((n-1)*f);return{i,date:o.xAxis[0].data[i].replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3'),x:c.convertToPixel({xAxisIndex:0},i),y:100}});
   },prefix);
   let box=await chart.boundingBox();
   await p.mouse.move(box.x+points[0].x,box.y+points[0].y);await p.waitForTimeout(200);
   const firstDate=await p.locator(input).inputValue();
   await p.mouse.click(box.x+points[0].x,box.y+points[0].y);
   await p.mouse.move(box.x+points[1].x,box.y+points[1].y,{steps:5});await p.waitForTimeout(200);
   const selected=await p.locator(input).inputValue();assert.notEqual(selected,firstDate,kind+' follows after click');
   assert.equal(await p.locator('.pw-slider-date').innerText(),selected);
   const proof=await p.evaluate(({prefix,selected})=>['spread','ratio','rsi'].map(key=>{
    const o=echarts.getInstanceByDom(document.querySelector('#'+prefix+'-'+key+'-chart')).getOption();
    return{cursor:o.series[0].markLine.data.find(x=>x.name==='观察日').xAxis,pointer:o.xAxis[0].axisPointer.show};
   }),{prefix,selected});
   assert(proof.every(x=>x.cursor===selected.replaceAll('-','')&&x.pointer));
   // Movement in another chart takes over the selection as well.
   const ratio=p.locator('#'+prefix+'-ratio-chart');await ratio.scrollIntoViewIfNeeded();box=await ratio.boundingBox();
   const x=await p.evaluate(prefix=>{const c=echarts.getInstanceByDom(document.querySelector('#'+prefix+'-ratio-chart'));return c.convertToPixel({xAxisIndex:0},Math.round(c.getOption().xAxis[0].data.length*.45));},prefix);
   await p.mouse.move(box.x+x,box.y+100);await p.waitForTimeout(200);
   assert.notEqual(await p.locator(input).inputValue(),selected,kind+' cross-chart hover');
   await p.mouse.move(2,2);await p.waitForTimeout(200);
   await p.locator(input).fill(points[0].date);await p.locator(input).blur();await p.waitForTimeout(200);
   assert.equal(await p.locator(input).inputValue(),points[0].date,kind+' manual date remains selected');
   const latest=p.locator(kind==='prism'?'.research-slider button':'.industry-research-slider button');
   await latest.click();assert.equal(await p.locator(input).inputValue(),await p.locator(input).getAttribute('max'));
   await p.screenshot({path:'artifacts/prism-hover/'+kind+'.png'});
   console.log('PASS',kind,'hover/click/move, blue date, three cursors, cross-chart hover, date input/latest');
  }
  assert.deepEqual(errors,[]);
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exit(1)});
