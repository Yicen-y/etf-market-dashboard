/* Presentation and selection adapter; published metrics and benchmark calculations stay in app.js. */
(() => {
  const get=id=>document.getElementById(id), root=get('prism-content');
  const create=(tag,parent,text,className)=>{const node=document.createElement(tag);if(text!=null)node.textContent=text;if(className)node.className=className;parent.append(node);return node;};
  const number=(value,digits=3)=>typeof value==='number'&&Number.isFinite(value)?value.toFixed(digits):'—';
  const pp=value=>number(value==null?null:value*100,2);
  const snapshot=get('prism-snapshot'), toolbar=get('prism-time-toolbar');
  const controls=create('div',root,null,'research-date-controls');
  const label=create('label',controls,'交易日明细 ');label.htmlFor='research-date';
  const input=create('input',controls);input.type='date';input.id='research-date';
  const state=create('span',controls);state.id='research-date-state';
  const sliderRow=create('div',root,null,'research-slider');
  const sliderLabel=create('label',sliderRow,'移动观察日');sliderLabel.htmlFor='research-slider';
  const slider=create('input',sliderRow);slider.type='range';slider.id='research-slider';slider.step='1';
  const latest=create('button',sliderRow,'回到最新');latest.type='button';
  root.insertBefore(controls,toolbar);root.insertBefore(snapshot,toolbar);root.insertBefore(sliderRow,toolbar);
  const cumulative=get('prism-main-chart').closest('section');
  const fold=document.createElement('details');fold.className='research-cumulative';
  create('summary',fold,'两只指数的累计收益');cumulative.before(fold);fold.append(cumulative);
  const secondary=root.querySelector('.prism-secondary-grid');
  const spread=get('prism-spread-chart').closest('section'),ratio=get('prism-ratio-chart').closest('section'),rsi=get('prism-rsi-chart').closest('section');
  secondary.before(spread,ratio,rsi);secondary.remove();rsi.after(fold);
  const titles=[[spread,'40日收益差'],[ratio,'相对比值与布林带'],[rsi,'比值 RSI（14）']];
  for(const [section,title] of titles){section.classList.add('research-chart-row');const heading=section.querySelector('h2');const caption=document.createElement('div');caption.className='research-chart-caption';section.prepend(caption);caption.append(heading);heading.textContent=title;create('strong',caption,'—','research-chart-value');}
  const workspace=window.PrismWorkspace.mount({root,observation:get('prism-observation'),controls,snapshot,slider:sliderRow,toolbar,rows:[spread,ratio,rsi],fold});
  const header=document.querySelector('.shell-page-header'),panel=header.querySelector('.control-panel');
  const picker=window.PrismWorkspace.picker(header,'风格轮动三棱镜组合',id=>switchDashboard(id));
  const pickerGroup=header.querySelector('.pw-picker-group');pickerGroup.classList.add('pw-broad-only');
  picker.setItems(window.DashboardNavigation.strategies.filter(([id])=>id!=='dividend-growth').map(([value,label])=>({value,label})));
  const loadPickerReadings=()=>fetch('/api/rotation/overview').then(response=>{if(!response.ok)throw Error(`HTTP ${response.status}`);return response.json();}).then(data=>{for(const group of data.groups||[])picker.reading(group.id,group.spread,group.rsi);}).catch(()=>{});
  loadPickerReadings();window.addEventListener('dashboard-data-updated',loadPickerReadings);
  const settings=create('details',header,null,'pw-date-settings pw-broad-only');create('summary',settings,'计算日期');
  settings.addEventListener('keydown',event=>{if(event.key==='Escape'&&settings.open){event.preventDefault();event.stopPropagation();settings.open=false;settings.querySelector('summary').focus();}});
  document.addEventListener('pointerdown',event=>{if(!settings.contains(event.target))settings.open=false;});
  const actions=create('div',header,null,'pw-header-actions');
  const actionButtons=[get('strategy-guide-button'),get('refresh-data')];
  let broadHeader=null;
  function syncHeader(){
    const active=document.body.classList.contains('prism-active');
    if(active===broadHeader)return;
    broadHeader=active;
    document.body.classList.toggle('etf-comparison-active',!active);
    actions.append(...actionButtons);
    if(active){settings.append(panel);}
    else{header.insertBefore(panel,pickerGroup);settings.open=false;}
  }
  new MutationObserver(syncHeader).observe(document.body,{attributes:true,attributeFilter:['class']});syncHeader();
  document.addEventListener('dashboard-view-selected',event=>picker.select(event.detail.strategy));
  // Each visit starts at all history; switching ranges never changes benchmark.value.
  prismInteraction.rangeKey='all';
  let requestedDate=null;
  const priorSnapshot=prismUpdateSnapshot;
  prismUpdateSnapshot=function(index){
    priorSnapshot(index);const rows=prismInteraction.rows;if(!rows.length)return;
    const i=Math.max(0,Math.min(index??rows.length-1,rows.length-1)),row=rows[i],labels=prismInteraction.labels;
    for(const [section,title] of titles)section.querySelector('h2').textContent=title;
    const spreadValue=row.return40CoverageStatus==='PASS'?row.return40Spread:null;
    const valid=typeof spreadValue==='number'&&Number.isFinite(spreadValue);
    const observation=get('prism-observation');observation.replaceChildren();
    const main=create('div',observation);create('h2',main,valid?spreadValue===0?'近40日，两者持平':`近40日，${spreadValue>0?labels.a:labels.b}领先`:'近40日，强弱暂不可用');
    create('p',main,`比值 RSI ${number(row.rsi14,1)}`);
    const difference=create('div',observation,null,'research-difference');create('strong',difference,valid?pp(Math.abs(spreadValue)):'—');create('span',difference,' 个百分点');
    snapshot.replaceChildren();
    const group=(title,entries)=>{const node=create('div',snapshot);create('h3',node,title);for(const [label,value] of entries){const line=create('div',node,null,'research-reading');create('span',line,label);create('strong',line,value);}};
    const actualBase=keyToIso(resolveBenchmarkDate(benchmark.value,indexDataset.records));
    group(`累计收益 · 共同基准日 ${actualBase}`,[[labels.a,fmtPct(row.returnA)],[labels.b,fmtPct(row.returnB)]]);
    group('40日收益差', [['收益差',`${pp(spreadValue)} 个百分点`],['242日均线',`${pp(row.return40Ma242)} 个百分点`]]);
    group('相对比值',[['相对比值',number(row.ratio)],['242日均线',number(row.ratioMa242)],['布林下轨 / 上轨',`${number(row.ratioLower242)} / ${number(row.ratioUpper242)}`]]);
    group('比值 RSI（14）',[['RSI',number(row.rsi14,1)],['242日均线',number(row.rsiMa242,1)]]);
    input.value=keyToIso(row.tradeDate);input.min=keyToIso(prismInteraction.dates[prismInteraction.viewStart]);input.max=keyToIso(prismInteraction.dates[prismInteraction.viewEnd]);
    state.textContent=i===rows.length-1?'最新交易日':'已选历史交易日';
    if(requestedDate&&requestedDate!==row.tradeDate&&prismInteraction.lockedIndex!=null)state.textContent+=` · 采用最近有效交易日 ${input.value}`;
    slider.min=String(prismInteraction.viewStart);slider.max=String(prismInteraction.viewEnd);slider.value=String(i);slider.setAttribute('aria-valuetext',input.value);
    spread.querySelector('.research-chart-value').textContent=`${pp(spreadValue)} 个百分点`;
    charts.spread.setOption({yAxis:{axisPointer:{label:{formatter:params=>`${pp(Number(params.value))} pp`}}}});
    ratio.querySelector('.research-chart-value').textContent=number(row.ratio);
    rsi.querySelector('.research-chart-value').textContent=number(row.rsi14,1);
    workspace.update({row,labels,latestDate:keyToIso(rows.at(-1).tradeDate),date:keyToIso(row.tradeDate),baseDate:actualBase,returns:[fmtPct(row.returnA),fmtPct(row.returnB)],spread:spreadValue});
    picker.select(window.activeDashboard);
    const latestRow=rows.at(-1);picker.reading(window.activeDashboard,latestRow.return40CoverageStatus==='PASS'?latestRow.return40Spread:null,latestRow.rsi14);
    pageTitle.textContent='风格轮动三棱镜';
    // markLine persists when tooltips disappear, including initially collapsed charts.
    prismChartList().forEach(chart=>{if(!window.DashboardUI.isVisible(chart.getDom()))return;const series=chart.getOption().series?.[0];if(!series)return;const lines=(series.markLine?.data||[]).filter(line=>line.name!=='观察日');chart.setOption({tooltip:{showContent:false},series:[{markLine:{silent:true,symbol:'none',label:{show:false},data:[...lines,{name:'观察日',xAxis:row.tradeDate,lineStyle:{color:'#8a795d',type:'dashed',width:1}}]}}]});});
  };
  prismLock=function(index,requested=null){if(index==null)return;requestedDate=requested;clearTimeout(prismInteraction.leaveTimer);prismInteraction.lockedIndex=index;prismInteraction.hoverIndex=index;prismUpdateSnapshot(index);prismShowTips(index);};
  prismUnlock=function(){prismInteraction.lockedIndex=null;prismInteraction.hoverIndex=null;prismHideTips();prismUpdateSnapshot(prismInteraction.viewEnd??prismInteraction.rows.length-1);};
  const priorZoom=prismSyncZoom;
  prismSyncZoom=function(...args){priorZoom(...args);const i=prismInteraction.lockedIndex??prismInteraction.viewEnd;prismUpdateSnapshot(i);if(prismInteraction.lockedIndex!=null)prismShowTips(i);};
  input.addEventListener('change',()=>{const requested=input.value.replaceAll('-','');let i=prismInteraction.viewEnd;while(i>=prismInteraction.viewStart&&prismInteraction.dates[i]>requested)i--;i=Math.max(prismInteraction.viewStart,i);prismLock(i,requested);});
  slider.addEventListener('input',()=>prismLock(Number(slider.value)));
  latest.addEventListener('click',()=>{const i=prismInteraction.rows.length-1;prismInteraction.lockedIndex=null;prismInteraction.hoverIndex=null;prismUpdateSnapshot(i);prismShowTips(i);});
  const followMouse=index=>{
    if(!isPrismDashboard()||prismInteraction.syncing||!prismInteraction.rows.length)return;
    if(index<prismInteraction.viewStart||index>prismInteraction.viewEnd)return;
    const changed=prismInteraction.lockedIndex!=null||prismInteraction.hoverIndex!==index;
    prismInteraction.lockedIndex=null;requestedDate=null;
    clearTimeout(prismInteraction.leaveTimer);
    if(changed)prismSetCursor(index);
  };
  window.decorateDashboardCharts=visible=>{
    if(!isPrismDashboard())return;
    for(const chart of visible){
      window.PrismWorkspace.bindHover(chart,followMouse);
      window.PrismWorkspace.styleChart(chart,chart===charts.ratio?'ratio':chart===charts.spread?'spread':chart===charts.rsi?'rsi':'cumulative');
      if(chart===charts.spread)chart.setOption({yAxis:{name:'',axisLabel:{formatter:value=>(value*100).toFixed(0)}},tooltip:{valueFormatter:value=>`${pp(value)} 个百分点`}});
    }
    if(prismInteraction.rows.length)prismUpdateSnapshot(prismInteraction.lockedIndex??prismInteraction.viewEnd);
  };
  fold.addEventListener('toggle',()=>{resizeCharts();});
  // Container changes (including navigation layout) need not emit window.resize.
  let contentWidth=0;
  const contentObserver=new ResizeObserver(entries=>{
    const width=entries[0].contentRect.width;
    if(Math.abs(width-contentWidth)<1)return;
    contentWidth=width;
    if(isPrismDashboard())resizeCharts();
  });
  contentObserver.observe(document.querySelector('.dashboard-content'));
})();
