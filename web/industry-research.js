/* Industry-specific view, with callbacks owned by the existing strategy controller. */
(() => {
  const $=id=>document.getElementById(id),root=$('industry-snapshot').parentElement;
  const add=(tag,parent,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;parent.append(n);return n;};
  const toolbar=root.querySelector('.industry-time-toolbar'),observation=$('industry-observation'),snapshot=$('industry-snapshot');
  toolbar.before(observation);
  observation.before($('industry-status'));
  const controls=document.createElement('div');controls.className='industry-research-date';toolbar.before(controls,snapshot);
  const label=add('label',controls,'交易日明细');label.htmlFor='industry-research-date';
  const input=add('input',controls);input.type='date';input.id='industry-research-date';const state=add('span',controls);
  const sliderRow=document.createElement('div');sliderRow.className='industry-research-slider';toolbar.before(sliderRow);
  const sliderLabel=add('label',sliderRow,'移动观察日');sliderLabel.htmlFor='industry-research-slider';
  const slider=add('input',sliderRow);slider.type='range';slider.step='1';slider.id='industry-research-slider';
  const latest=add('button',sliderRow,'回到最新');latest.type='button';
  const main=$('industry-main-chart').closest('section'),fold=document.createElement('details');fold.className='industry-research-cumulative';
  add('summary',fold,'行业指数与万得全A的累计收益');main.before(fold);fold.append(main);
  const secondary=root.querySelector('.industry-secondary-grid');const panels=[$('industry-spread-chart').closest('section'),$('industry-ratio-chart').closest('section'),$('industry-rsi-chart').closest('section')];
  secondary.before(...panels);secondary.remove();panels[2].after(fold);
  panels.forEach(panel=>{panel.classList.add('industry-research-chart');const head=panel.querySelector('h2'),caption=document.createElement('div');panel.prepend(caption);caption.append(head);add('strong',caption,'—','industry-research-value');});
  const workspace=window.PrismWorkspace.mount({root,observation,controls,snapshot,slider:sliderRow,toolbar,rows:panels,fold});
  const header=document.querySelector('.shell-page-header');
  let selectIndustry=()=>{};
  const picker=window.PrismWorkspace.picker(header,'中证行业全收益指数',code=>selectIndustry(code),async code=>{
    const response=await fetch(`/api/industry-rotation/prism?code=${encodeURIComponent(code)}`);
    if(!response.ok)throw Error(`HTTP ${response.status}`);
    const data=await response.json(),row=data.rows.at(-1);
    return {spread:row.return40Spread,rsi:row.rsi14};
  });
  window.addEventListener('dashboard-data-updated',()=>picker.invalidate());
  header.querySelector('.industry-header-actions').before(header.querySelector('.pw-picker-group'));
  const benchmark=add('span',header,'基准：万得全A','pw-benchmark');
  header.querySelector('.industry-header-actions').before(benchmark);
  $('industry-tabs').closest('.industry-panel').style.display='none';
  const fmt=(v,d=3)=>typeof v==='number'&&Number.isFinite(v)?v.toFixed(d):'—';
  const pp=v=>`${fmt(v==null?null:v*100,2)} 个百分点`;
  window.IndustryResearch={
    setCatalog(items,select){selectIndustry=select;picker.setItems(items.map(item=>({value:item.code,label:item.name,code:item.code})));},
    select(code){picker.select(code);},
    bind({pick,reset,resize}){input.addEventListener('change',()=>pick(input.value));slider.addEventListener('input',()=>pick(Number(slider.value)));latest.addEventListener('click',reset);fold.addEventListener('toggle',resize);},
    update({row,index,dates,start,end,data,returns,returnValues,latestRow,baseDate,requested}){
      observation.replaceChildren();const text=add('div',observation),v=row.return40Spread;
      add('h2',text,v==null?'近40日，强弱暂不可用':v>0?`近40日，${data.name}领先`:v<0?'近40日，万得全A领先':'近40日，两者持平');
      add('p',text,`比值 RSI ${fmt(row.rsi14,1)} · 历史研究观察，不构成交易指令。`);
      const diff=add('div',observation,null,'industry-research-difference');add('strong',diff,fmt(v==null?null:Math.abs(v)*100,2));add('span',diff,' 个百分点');
      snapshot.replaceChildren();const group=(title,entries)=>{const node=add('div',snapshot);add('h3',node,title);entries.forEach(([label,value])=>{const line=add('div',node,null,'industry-research-reading');add('span',line,label);add('strong',line,value);});};
      group(`累计收益 · 共同基准日 ${baseDate}`,[[data.name,returns[0]],['万得全A',returns[1]]]);
      group(`40日收益差 · ${data.name}减万得全A`,[['收益差',pp(v)],['242日均线',pp(row.return40Ma242)]]);
      group(`相对比值 · ${data.name} / 万得全A`,[['相对比值',fmt(row.ratio)],['242日均线',fmt(row.ratioMa242)],['布林下轨 / 上轨',`${fmt(row.ratioLower242)} / ${fmt(row.ratioUpper242)}`]]);
      group('比值 RSI（14）',[['RSI',fmt(row.rsi14,1)],['242日均线',fmt(row.rsiMa242,1)]]);
      input.min=dates[start];input.max=dates[end];input.value=dates[index];
      state.textContent=index===dates.length-1?'最新交易日':'已选历史交易日';if(requested&&requested!==input.value)state.textContent+=` · 采用最近有效交易日 ${input.value}`;
      slider.min=start;slider.max=end;slider.value=index;slider.setAttribute('aria-valuetext',input.value);
      ['40日收益差','相对比值与布林带','比值 RSI（14）'].forEach((title,i)=>{panels[i].querySelector('h2').textContent=title;panels[i].querySelector('strong').textContent=[pp(v),fmt(row.ratio),fmt(row.rsi14,1)][i];});
      document.querySelector('.page-heading h1').textContent='行业轮动／行业三棱镜';
      workspace.update({row:{...row,returnA:returnValues[0],returnB:returnValues[1]},labels:{a:data.name,b:'万得全A'},latestDate:String(data.latestTradeDate).replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3'),date:dates[index],baseDate,returns});
      picker.reading(data.code,latestRow.return40Spread,latestRow.rsi14);
    }
  };
})();
