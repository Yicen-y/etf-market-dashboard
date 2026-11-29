/* The suite consumes published /api/anchor/metrics; it does not embed market data. */
(() => {
  const $=id=>document.getElementById(id),KEY='anchor-suite-v3';
  const INDEXES={
    H20903:{name:'中证A股全收益',color:'#2563eb'},
    H00922:{name:'中证红利全收益',color:'#d97706'},
    H00821:{name:'沪深300红利全收益',color:'#dc2626'},
    H00918:{name:'沪深300成长全收益',color:'#0891b2'},
    '932000CNY010':{name:'中证2000全收益',color:'#be185d'},
    H20180:{name:'中证银行全收益',color:'#15803d'},
    H20035:{name:'沪深300非银金融全收益',color:'#475569'},
    '881001.WI':{name:'万得全A',color:'#0d9488'},
    nikkei225:{name:'日经225指数点位',color:'#7c3aed'}
  };
  const keys=Object.keys(INDEXES),iso=day=>day?String(day).replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3'):'—',key=day=>String(day||'').replaceAll('-','');
  const finite=value=>typeof value==='number'&&Number.isFinite(value),fmt=(v,d=2)=>finite(v)?v.toFixed(d):'—',pct=v=>finite(v)?`${(v*100).toFixed(2)}%`:'—';
  const add=(tag,parent,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;parent.append(n);return n;};
  const read=(k,fallback)=>{try{return JSON.parse(localStorage.getItem(k))||fallback;}catch{return fallback;}};
  const legacy=read('anchor-parameters-v2',{}),oldRange=localStorage.getItem('anchor-history-range')||'all';
  if(!Object.keys(legacy).length){const old=read('anchor-parameters-v1',{}),arrival=new URLSearchParams(location.search).get('index_code')||'H20903';if(keys.includes(arrival)||arrival==='all')legacy[arrival]=old;}
  const defaultSingle=code=>({window:1250,method:'pct',pct:{up:code==='881001.WI'?25:15,down:code==='881001.WI'?20:15},std:{up:2,down:2}});
  const legacyCfg=(code,comparison=false)=>{const v=(comparison?(['H20903','H00922'].includes(code)?legacy.all:{}):legacy[code])||{};return{window:Number(v.window)||1250,up:Number(v.upper??(code==='881001.WI'?25:15)),down:Number(v.lower??(code==='881001.WI'?20:15))};};
  const validWindow=n=>Number.isInteger(n)&&n>=1&&n<=5000;
  const state=read(KEY,{});
  state.single={code:'H20903',date:null,range:oldRange,mode:'history',locked:false,...(state.single||{})};
  if(state.single.mode==='ruler')state.single.mode='history';
  state.compare={codes:['H20903','H00922'],date:null,range:'all',mode:'parallel',metric:'deviation',...(state.compare||{})};
  if(!keys.includes(state.single.code))state.single.code='H20903';
  state.compare.codes=(state.compare.codes||[]).filter(c=>keys.includes(c));if(!state.compare.codes.length)state.compare.codes=['H20903','H00922'];
  state.singleParams=state.singleParams||{};state.compareParams=state.compareParams||{};
  for(const code of keys){const d=defaultSingle(code),m=legacyCfg(code),saved=state.singleParams[code]||{};
    state.singleParams[code]={...d,...saved,pct:{...d.pct,...(!state.singleParams[code]?{up:m.up,down:m.down}:{}),...saved.pct},std:{...d.std,...saved.std}};
    if(!state.singleParams[code]||!saved.window)state.singleParams[code].window=m.window;
    state.compareParams[code]={...legacyCfg(code,true),...(state.compareParams[code]||{})};
    if(!validWindow(state.singleParams[code].window))state.singleParams[code].window=1250;
    if(!validWindow(state.compareParams[code].window))state.compareParams[code].window=1250;
  }
  const route=new URLSearchParams(location.search),requested=route.get('index_code'),alias=requested==='NKY225_TEMP'?'nikkei225':requested;
  let view=['single','compare'].includes(route.get('view'))?route.get('view'):alias==='all'?'compare':'single';
  if(keys.includes(alias))state.single.code=alias;
  // A linked overview reading has its own calculation context; keep saved preferences intact.
  const entryWindow=Number(route.get('ma_window')),entryUpper=Number(route.get('upper_pct')),entryLower=Number(route.get('lower_pct'));
  let entryOverride=keys.includes(alias)&&route.get('channel')==='pct'&&route.has('ma_window')&&route.has('upper_pct')&&route.has('lower_pct')&&validWindow(entryWindow)&&Number.isFinite(entryUpper)&&entryUpper>=0&&entryUpper<=2&&Number.isFinite(entryLower)&&entryLower>=0&&entryLower<=1
    ? {code:alias,config:{window:entryWindow,method:'pct',pct:{up:entryUpper*100,down:entryLower*100},std:{up:2,down:2}}}:null;
  if(/^\d{4}-\d{2}-\d{2}$/.test(route.get('observed_date')||'')){state[view].date=key(route.get('observed_date'));state[view].locked=true;}
  let chartInstances=[],datasets={},calendar=[],serial=0,draftMethods=null,currentBase=null,rendering=false;
  let hoverDay=null,leaveTimer=null,syncingZoom=false;
  let loading=false,loadedContext=null;
  const cache=new Map(),active=()=>state[view],codes=()=>view==='single'?[state.single.code]:state.compare.codes;
  const observationDate=()=>hoverDay||active().date;
  const save=()=>{try{localStorage.setItem(KEY,JSON.stringify(state));}catch{}};
  const updateRoute=()=>{route.set('view',view);route.set('index_code',view==='compare'?'all':state.single.code);if(active().date&&active().locked)route.set('observed_date',iso(active().date));else route.delete('observed_date');history.replaceState(null,'',`?${route}`);};
  function config(code){if(view==='single')return entryOverride?.code===code?entryOverride.config:state.singleParams[code];const p=state.compareParams[code];return{window:p.window,method:'pct',pct:{up:p.up,down:p.down},std:{up:2,down:2}};}
  function clearEntryOverride(){entryOverride=null;for(const key of['ma_window','channel','upper_pct','lower_pct'])route.delete(key);}
  async function metrics(code,cfg){const params=new URLSearchParams({index_code:code,ma_window:cfg.window,channel:cfg.method,upper_pct:cfg.pct.up/100,lower_pct:cfg.pct.down/100,upper_sigma:cfg.std.up,lower_sigma:cfg.std.down});const url=`/api/anchor/metrics?${params}`;
    if(!cache.has(url))cache.set(url,fetch(url,{cache:'no-store'}).then(async response=>{const data=await response.json();if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:`HTTP ${response.status}`);const item=Object.values(data.indexes||{})[0];if(!item?.rows?.length)throw Error('暂无历史数据');return{...item,meta:data,lookup:new Map(item.rows.map(row=>[row.tradeDate,row]))};}).catch(error=>{cache.delete(url);throw error;}));return cache.get(url);
  }
  function dispose(){chartInstances.forEach(c=>c.dispose());chartInstances=[];$('suite-plots').replaceChildren();}
  async function load(){const token=++serial,list=[...codes()],settings=list.map(c=>structuredClone(config(c))),context=JSON.stringify([view,list,settings]),preserve=loadedContext===context&&calendar.length>0;
    const targets=['suite-readings','suite-plots','ruler-area','atlas-area','anchor-table-region'].map($).filter(node=>!node.hidden);
    const finishes=targets.map(target=>window.DashboardUI?.begin(target,{preserve,label:'正在读取完整历史并计算指标…'})||(()=>{}));
    loading=true;hoverDay=null;clearTimeout(leaveTimer);if(!preserve){datasets={};calendar=[];}
    $('status').textContent='正在读取完整历史并计算指标…';$('suite-content').setAttribute('aria-busy','true');
    try {
    const results=await Promise.all(list.map((code,i)=>metrics(code,settings[i]).then(data=>({code,data})).catch(error=>({code,error:error.message}))));if(token!==serial)return;
    datasets=Object.fromEntries(results.map(item=>[item.code,item.data||{error:item.error,rows:[],lookup:new Map()}]));
    calendar=[...new Set(results.flatMap(item=>item.data?.rows.map(r=>r.tradeDate)||[]))].sort();
    if(!calendar.length){loadedContext=null;dispose();$('suite-readings').replaceChildren();$('ruler-area').replaceChildren();$('atlas-area').replaceChildren();$('anchor-table').tHead.replaceChildren();$('anchor-table').tBodies[0].replaceChildren();$('status').textContent='数据暂不可用：'+results.map(r=>`${INDEXES[r.code].name} ${r.error||'无历史'}`).join('；');return;}
    if(!active().date||!active().locked)active().date=calendar.at(-1);
    if(view==='single'&&!calendar.includes(active().date)){active().date=calendar.findLast(d=>d<=active().date)||calendar[0];}
    $('status').textContent=results.map(r=>`${INDEXES[r.code].name}：${r.error?'读取失败 '+r.error:r.code==='881001.WI'?'Wind日历已核验，收益口径待确认':r.code==='nikkei225'?'价格指数，独立日本交易日历':'全收益指数，历史来源待核验'}`).join('；')+(view==='single'&&entryOverride?.code===state.single.code?'；当前沿用总览参数，已保存设置保留':'');
    loadedContext=context;loading=false;save();updateRoute();render();
    } finally {
      finishes.forEach(finish=>finish());
      if(token===serial){loading=false;$('suite-content').setAttribute('aria-busy','false');}
    }
  }
  function bounds(){const s=active(),last=calendar.at(-1);let start=calendar[0],end=last;
    if(s.range==='custom'){start=key(s.start)||start;end=key(s.end)||end;}else if(s.range!=='all'){const months={'6m':6,'1y':12,'3y':36,'5y':60}[s.range];if(months){const d=new Date(`${iso(last)}T12:00:00Z`);d.setUTCMonth(d.getUTCMonth()-months);start=key(d.toISOString().slice(0,10));}}
    return{start,end,days:calendar.filter(d=>d>=start&&d<=end)};
  }
  function at(code){return datasets[code]?.lookup.get(observationDate());}
  function position(code){const row=at(code);return datasets[code]?.error?'请求失败':!row||!finite(row.close)?'当日无记录 / 休市':!finite(row.ma)?'历史不足 / 均线未形成':row.close>row.upper?'高于通道上轨':row.close<row.lower?'低于通道下轨':row.deviation>=0?'高于长期均线':'低于长期均线';}
  function tone(code){const row=at(code);return !finite(row?.deviation)?'neutral':row.close>row.upper?'over':row.close<row.lower?'under':row.deviation>=0?'above':'below';}
  function renderReadings(){if(loading)return;const host=$('suite-readings');host.replaceChildren();const day=observationDate();
    if(view==='single'){
      const code=state.single.code,row=at(code),p=config(code),lead=add('div',host,null,'suite-lead'),copy=add('div',lead,null,'anchor-reading-copy');
      host.dataset.tone=tone(code);
      const heading=add('div',copy,null,'anchor-reading-heading');add('h2',heading,INDEXES[code].name);add('span',heading,position(code),'anchor-position-badge');add('span',heading,`${p.method==='std'?'标准差通道':'固定百分比通道'} · MA${p.window}`,'anchor-algo-badge');
      add('p',copy,!finite(row?.ma)?'当前观察日的有效历史不足以形成长期均线。':`当前点位${position(code)}，偏离率反映点位与长期均线的距离。`,'anchor-reading-subtitle');
      const value=add('div',lead,null,'anchor-reading-value');add('span',value,'相对长期均线偏离率');add('strong',value,pct(row?.deviation),'suite-big');
      const text=add('div',host,null,'suite-reading-metrics');for(const [name,value]of[['观察日',iso(day)],['当日点位',fmt(row?.close)],[`移动均线（${p.window}日）`,fmt(row?.ma)],['下轨',fmt(row?.lower)],['上轨',fmt(row?.upper)],['RSI90',fmt(row?.rsi)]]){const cell=add('span',text);add('span',cell,name);add('b',cell,value);}
    }else{
      delete host.dataset.tone;
      const heading=add('div',host,null,'anchor-comparison-heading'),copy=add('div',heading);add('h2',copy,'多指数估值锚对比汇总');add('p',copy,`观察日 ${iso(day)} · 点击指数名称进入单指数，点击行编辑该指数参数。`);add('span',heading,`已选 ${codes().length} 只指数`,'anchor-algo-badge');
      const wrap=add('div',host,null,'table-wrap'),table=add('table',wrap);table.id='compare-readings';const tr=add('tr',add('thead',table));['指数','偏离率','收盘点位','移动均线','下轨','上轨','均线周期','当日状态'].forEach(t=>add('th',tr,t));const body=add('tbody',table);
      for(const code of codes()){
        const row=at(code),line=add('tr',body);line.dataset.code=code;
        const name=add('button',add('td',line),INDEXES[code].name,'anchor-index-link');name.type='button';name.style.color=INDEXES[code].color;
        name.onclick=()=>{state.single.code=code;state.single.date=day;state.single.locked=true;view='single';save();updateRoute();controls();load();};
        [pct(row?.deviation),fmt(row?.close),fmt(row?.ma),fmt(row?.lower),fmt(row?.upper),String(config(code).window)].forEach((v,i)=>add('td',line,v,i===0?`anchor-deviation ${tone(code)}`:null));
        const status=add('td',line);add('span',status,position(code),`anchor-position-badge ${tone(code)}`);
        line.addEventListener('click',event=>{if(event.target.closest('button'))return;const editor=$('anchor-parameter-index');if(editor){editor.value=code;editor.dispatchEvent(new Event('change'));}if($('anchor-parameter-panel')?.hidden)$('anchor-parameters-open').click();});
      }
    }
    $('suite-date').value=iso(day);$('suite-date').min=iso(calendar[0]);$('suite-date').max=iso(calendar.at(-1));
    $('suite-date-note').textContent=hoverDay?`悬停预览 ${iso(day)} · 点击锁定`:day===calendar.at(-1)?`最新可用数据日 ${iso(day)}`:`已选观察日 ${iso(day)}${active().locked?' · 已锁定':''}`;
    $('suite-slider').max=String(calendar.length-1);$('suite-slider').value=String(Math.max(0,calendar.indexOf(day)));$('suite-slider').setAttribute('aria-valuetext',iso(day));
    const items=codes().map(code=>({code,name:INDEXES[code].name,position:position(code),window:config(code).window,method:config(code).method}));
    document.dispatchEvent(new CustomEvent('anchor-readings',{detail:{view,date:iso(day),codes:codes(),items,counts:{'超上轨':codes().filter(c=>tone(c)==='over').length,'破下轨':codes().filter(c=>tone(c)==='under').length,'无记录':codes().filter(c=>!finite(at(c)?.close)).length}}}));
  }
  function selectDay(day,fromInput=false,locked=true){if(loading||!calendar.length)return;hoverDay=null;clearTimeout(leaveTimer);let actual=day;if(!calendar.includes(day))actual=calendar.findLast(d=>d<=day)||calendar[0];active().date=actual;active().locked=locked;const visible=bounds();if(actual<visible.start||actual>visible.end){active().range='all';active().zoom=null;save();updateRoute();render();}else{const zoom=active().zoom,index=visible.days.indexOf(actual),outsideZoom=zoom&&(index<(visible.days.length-1)*zoom.start/100||index>(visible.days.length-1)*zoom.end/100);if(outsideZoom)active().zoom=null;save();updateRoute();if(outsideZoom)render();else{renderReadings();updateCursors();if(active().mode==='ruler')renderRulers();}}if(fromInput&&actual!==day)$('suite-date-note').textContent=`采用此前有效交易日 ${iso(actual)}`;}
  function previewDay(day){if(loading||active().locked||hoverDay===day)return;clearTimeout(leaveTimer);hoverDay=day;renderReadings();updateCursors();}
  function leavePreview(){clearTimeout(leaveTimer);leaveTimer=setTimeout(()=>{if(loading||!hoverDay)return;hoverDay=null;renderReadings();updateCursors();},100);}
  function zoomNote(){const {days}=bounds(),zoom=active().zoom;$('suite-zoom-note').textContent=zoom&&days.length&&(zoom.start>.001||zoom.end<99.999)?`滚轮视窗 ${iso(days[Math.round((days.length-1)*zoom.start/100)])} 至 ${iso(days[Math.round((days.length-1)*zoom.end/100)])}`:'';}
  function syncZoom(chart,event){if(loading||syncingZoom)return;const item=event.batch?.[0]||event,option=chart.getOption().dataZoom[0];const start=Number(item.start??option.start),end=Number(item.end??option.end);if(!Number.isFinite(start)||!Number.isFinite(end))return;active().zoom={start,end};syncingZoom=true;try{for(const other of chartInstances)if(other!==chart)other.dispatchAction({type:'dataZoom',start,end});}finally{syncingZoom=false;}save();zoomNote();chartInstances.forEach(axisLabels);}
  function updateCursors(){
    const day=observationDate();
    for(const chart of chartInstances){
      const option=chart.getOption();
      const thresholds=s=>view==='single'&&s.id==='deviation'?[{yAxis:0,lineStyle:{color:'#94a3b8',width:1}},...(config(state.single.code).method==='pct'?[{yAxis:config(state.single.code).pct.up/100,lineStyle:{color:'#d93025',type:'dashed',width:1}},{yAxis:-config(state.single.code).pct.down/100,lineStyle:{color:'#0d9488',type:'dashed',width:1}}]:[])]:[];
      const series=option.series.map((s,i)=>s.type==='line'?{id:s.id,name:s.name,markLine:{silent:true,symbol:'none',label:{show:false},data:[...thresholds(s),...(view==='compare'&&i===0?[{yAxis:state.compare.metric==='deviation'?0:state.compare.metric==='rsi90'?50:100,lineStyle:{color:'#a0acb8',type:'dashed',width:1}}]:[]),{xAxis:day,lineStyle:{color:'#8e9bab',type:'dashed',width:1}}]}}:{id:s.id,name:s.name});
      chart.setOption({series});
      if(view==='compare'&&active().mode==='parallel'){
        const s=option.series[0],index=option.xAxis[0].data.indexOf(day),value=s.data[index];
        chart.getDom().parentElement.querySelector('h3').textContent=`${s.name} · ${state.compare.metric==='deviation'?pct(value):fmt(value)+(state.compare.metric==='rsi90'?' RSI90':'（起点100）')} · ${iso(day)}`;
      }
    }
  }

  function axisLabels(chart){
    const option=chart.getOption(),days=option.xAxis[0].data||[],z=option.dataZoom?.[0]||{start:0,end:100},start=Math.round((days.length-1)*z.start/100),end=Math.round((days.length-1)*z.end/100);
    const short=days.length&&new Date(iso(days[end]))-new Date(iso(days[start]))<370*86400000;
    const count=Math.max(2,Math.min(10,Math.floor((chart.getWidth()-100)/(short?115:90)))),step=Math.max(1,Math.ceil((end-start+1)/count));
    chart.setOption({xAxis:{axisLabel:{fontSize:13,color:'#52677a',interval:i=>i>=start&&(i-start)%step===0,formatter:d=>short?iso(d):iso(d).slice(0,7)}}});
  }
  function resizeCharts(){
    if(loading||!calendar.length)return;
    if(chartInstances.some(c=>c.__anchorDpr!==window.devicePixelRatio)){render();return;}
    chartInstances.forEach(c=>{c.resize();axisLabels(c);});
  }

  function baseChart(node,days,series,extra={}){
    const chart=echarts.init(node,undefined,{renderer:'svg'});chart.__anchorDpr=window.devicePixelRatio;chartInstances.push(chart);const zoom=active().zoom||{start:0,end:100};
    chart.setOption({animation:false,tooltip:{trigger:'axis',showContent:true,confine:true,textStyle:{fontSize:13,color:'#192c40'},axisPointer:{type:'none'},formatter:()=>{const day=observationDate(),i=days.indexOf(day);return iso(day)+'<br>'+series.filter(s=>s.type==='line').map(s=>s.name+'：'+(s.name.includes('偏离率')||(view==='compare'&&state.compare.metric==='deviation')?pct(s.data[i]):fmt(s.data[i]))).join('<br>');}},legend:{top:0,left:58,right:10,type:'scroll',textStyle:{fontSize:13,color:'#192c40'},data:series.filter(s=>s.type==='line').map(s=>s.name)},grid:{left:64,right:24,top:38,bottom:40},xAxis:{type:'category',boundaryGap:false,data:days,axisLabel:{hideOverlap:true,formatter:d=>iso(d).slice(0,7)}},yAxis:{type:'value',scale:true,splitLine:{lineStyle:{color:'#e2e7eb',width:1}}},dataZoom:[{type:'inside',xAxisIndex:0,filterMode:'none',zoomOnMouseWheel:true,moveOnMouseWheel:false,moveOnMouseMove:true,minValueSpan:4,...zoom}],series,...extra});
    const dateAt=event=>{if(!chart.containPixel({gridIndex:0},[event.offsetX,event.offsetY]))return null;const coords=chart.convertFromPixel({gridIndex:0},[event.offsetX,event.offsetY]);return days[Math.max(0,Math.min(days.length-1,Math.round(coords[0])))];};
    chart.getZr().on('click',event=>{const day=dateAt(event);if(day)selectDay(day);});
    chart.getZr().on('mousemove',event=>{const day=dateAt(event);if(day)previewDay(day);else leavePreview();});
    chart.getZr().on('globalout',leavePreview);
    chart.on('datazoom',event=>syncZoom(chart,event));
    chart.setOption({xAxis:{axisLabel:{fontSize:13,color:'#52677a'}},yAxis:{axisLabel:{fontSize:13,color:'#52677a'}}});
    axisLabels(chart);return chart;
  }
  const line=(id,name,data,color,type='solid')=>({id,name,type:'line',data,showSymbol:false,connectNulls:false,lineStyle:{color,width:2,type},itemStyle:{color}});
  function chartSection(title,height=240){const section=add('section',$('suite-plots'),null,'suite-chart-section');add('h3',section,title);const node=add('div',section,null,'suite-chart');node.style.height=`${height}px`;return node;}
  function renderSingle(days){const code=state.single.code,item=datasets[code];const rows=days.map(d=>item.lookup.get(d)),p=config(code),amplitude=p[p.method],unit=p.method==='pct'?'%':'σ';const price=chartSection(`${INDEXES[code].name} · 历史点位与均线通道`,320);
    const series=[line('close','指数点位',rows.map(r=>r?.close??null),'#2563eb'),line('ma',p.window+' 日均线',rows.map(r=>r?.ma??null),'#0d9488'),line('upper','上轨 +'+amplitude.up+unit,rows.map(r=>r?.upper??null),'#d93025','dashed'),line('lower','下轨 −'+amplitude.down+unit,rows.map(r=>r?.lower??null),'#64748b','dashed'),{id:'band',name:'通道底纹',type:'custom',silent:true,clip:true,dimensions:['day','lo','hi'],encode:{x:0,y:[1,2]},data:rows.map((r,i)=>[i,r?.lower??null,r?.upper??null]),renderItem:(params,api)=>{const i=Number(api.value(0));if(i<1)return;const a=rows[i-1],b=rows[i];if(![a?.lower,a?.upper,b?.lower,b?.upper].every(finite))return;return{type:'polygon',shape:{points:[[i-1,a.lower],[i-1,a.upper],[i,b.upper],[i,b.lower]].map(p=>api.coord(p))},style:{fill:'rgba(37,99,235,.045)'}};},z:0}];
    baseChart(price,days,series);baseChart(chartSection('历史偏离率',180),days,[line('deviation','相对均线偏离率',rows.map(r=>r?.deviation??null),'#2563eb')],{yAxis:{type:'value',scale:true,axisLabel:{formatter:v=>`${(v*100).toFixed(0)}%`},splitLine:{lineStyle:{color:'#e2e7eb'}}}});
  }
  function comparisonSeries(days){currentBase=null;const selected=codes();if(state.compare.metric==='normalized'){currentBase=days.find(day=>selected.every(code=>finite(datasets[code].lookup.get(day)?.close)))||null;}
    $('suite-range-note').textContent+=state.compare.metric==='normalized'?currentBase?` · 实际共同基准日 ${iso(currentBase)}（起点=100）`:' · 当前区间没有共同基准日，无法归一比较':'';
    return selected.map(code=>({code,name:INDEXES[code].name,data:days.map(day=>{const row=datasets[code].lookup.get(day);if(state.compare.metric==='deviation')return row?.deviation??null;if(state.compare.metric==='rsi90')return row?.rsi??null;const base=datasets[code].lookup.get(currentBase)?.close;return currentBase&&finite(row?.close)&&finite(base)?row.close/base*100:null;})}));
  }
  function renderCompare(days){const series=comparisonSeries(days);if(state.compare.metric==='normalized'&&!currentBase){add('p',$('suite-plots'),'没有所有已选指数均有有效点位的共同基准日。','suite-empty');return;}
    const values=series.flatMap(s=>s.data).filter(finite),min=values.length?Math.min(...values):0,max=values.length?Math.max(...values):1,pad=Math.max((max-min)*.08,state.compare.metric==='deviation'?.02:1),axis={type:'value',min:Math.min(min-pad,state.compare.metric==='deviation'?0:min-pad),max:max+pad,axisLabel:{formatter:v=>state.compare.metric==='deviation'?`${(v*100).toFixed(0)}%`:v.toFixed(0)},splitLine:{lineStyle:{color:'#e2e7eb'}}};
    if(active().mode==='overlay')baseChart(chartSection('指数对比 · 叠加走势',340),days,series.map(s=>line(s.code,s.name,s.data,INDEXES[s.code].color)),{yAxis:axis});
    else for(const s of series){const row=at(s.code);baseChart(chartSection(`${s.name} · ${pct(row?.deviation)} · ${iso(active().date)}`,180),days,[line(s.code,s.name,s.data,INDEXES[s.code].color)],{yAxis:axis});}
    // Each metric keeps its own meaningful horizontal reference.
    chartInstances.forEach(chart=>chart.setOption({graphic:[{type:'text',left:68,top:20,style:{text:state.compare.metric==='deviation'?'共同参照：0%':state.compare.metric==='rsi90'?'RSI90 · 共同参照：50':'共同起点：100',fill:'#64748b',fontSize:11}}],yAxis:{axisLine:{onZero:true}}}));
  }
  function renderRulers(){const host=$('ruler-area');host.replaceChildren();const selected=codes(),all=selected.flatMap(code=>{const r=at(code);return finite(r?.ma)&&r.ma!==0?[(r.lower/r.ma-1),(r.upper/r.ma-1),r.deviation].filter(finite):[];}),extent=Math.max(.2,...all.map(Math.abs))*1.15;
    for(const code of selected){const row=at(code),item=add('section',host,null,'suite-ruler-row');const label=add('div',item);add('strong',label,INDEXES[code].name).style.color=INDEXES[code].color;add('span',label,` ${pct(row?.deviation)}`);
      const width=Math.min(800,Math.max(320,host.clientWidth||800)),svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox',`0 0 ${width} 90`);svg.setAttribute('role','img');svg.setAttribute('aria-label',`${INDEXES[code].name}偏离标尺 ${pct(row?.deviation)}`);item.append(svg);
      const x=v=>32+(v+extent)/(2*extent)*(width-64),shape=(tag,attrs,text)=>{const n=document.createElementNS(svg.namespaceURI,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,String(v));if(text)n.textContent=text;svg.append(n);};
      shape('rect',{x:32,y:33,width:width-64,height:10,rx:5,fill:'#edf1f7'});
      for(const v of[-extent,0,extent])shape('text',{x:x(v),y:78,'text-anchor':'middle',fill:'#52677a','font-size':13},pct(v));
      if(finite(row?.ma)&&row.ma!==0&&finite(row.lower)&&finite(row.upper)){const lo=row.lower/row.ma-1,hi=row.upper/row.ma-1;shape('rect',{x:32,y:33,width:Math.max(0,x(lo)-32),height:10,rx:5,fill:'#bfe9e2'});shape('rect',{x:x(hi),y:33,width:Math.max(0,width-32-x(hi)),height:10,rx:5,fill:'#f9cecb'});for(const[v,name,color]of[[lo,'下轨','#0f766e'],[hi,'上轨','#b42318']]){shape('line',{x1:x(v),y1:29,x2:x(v),y2:47,stroke:color,'stroke-width':2});shape('text',{x:x(v),y:20,'text-anchor':'middle',fill:color,'font-size':12},`${name} ${pct(v)}`);}}
      shape('line',{x1:x(0),y1:23,x2:x(0),y2:57,stroke:'#94a3b8','stroke-dasharray':'3 3'});
      if(finite(row?.deviation))shape('circle',{cx:x(row.deviation),cy:38,r:6,fill:tone(code)==='over'?'#d93025':tone(code)==='under'?'#0d9488':INDEXES[code].color,stroke:'#fff','stroke-width':2});else add('p',item,datasets[code].error?'请求失败':!row||!finite(row.close)?'当日无记录 / 休市；不使用前一交易日替代':'均线尚未形成或历史不足','suite-empty');
    }
  }
  function renderAtlas(){const host=$('atlas-area');host.replaceChildren();if(view!=='single'||active().mode!=='atlas')return;const code=state.single.code,groups=new Map();for(const row of datasets[code].rows){const y=row.tradeDate.slice(0,4);if(!groups.has(y))groups.set(y,[]);groups.get(y).push(row);}const values=datasets[code].rows.map(r=>r.deviation).filter(finite),lo=values.length?Math.min(...values):-.1,hi=values.length?Math.max(...values):.1;
    for(const [year,rows]of groups){const button=add('button',host,year);button.type='button';button.setAttribute('aria-pressed',String(active().year===year));const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 200 70');button.append(svg);let d='',gap=true;for(const row of rows){if(!finite(row.deviation)){gap=true;continue;}const date=new Date(`${iso(row.tradeDate)}T12:00:00Z`),start=Date.UTC(Number(year),0,1),end=Date.UTC(Number(year)+1,0,1),x=4+(date.getTime()-start)/(end-start)*192,y=62-(row.deviation-lo)/(hi-lo||1)*54;d+=`${gap?'M':'L'}${x.toFixed(2)},${y.toFixed(2)} `;gap=false;}const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d',d);path.setAttribute('fill','none');path.setAttribute('stroke','#21598f');svg.append(path);button.addEventListener('click',()=>{active().year=year;active().locked=true;active().zoom=null;active().range='custom';active().start=`${year}-01-01`;active().end=`${year}-12-31`;active().date=rows.at(-1).tradeDate;save();updateRoute();render();});}
  }
  function renderTable(){if(loading)return;const region=$('anchor-table-region');if(region.hidden)return;const table=$('anchor-table');table.tHead.replaceChildren();table.tBodies[0].replaceChildren();const head=add('tr',table.tHead);['日期',...codes().flatMap(c=>['点位','均线','上轨','下轨','偏离率','RSI90'].map(t=>`${INDEXES[c].name} ${t}`))].forEach(v=>add('th',head,v));const frag=document.createDocumentFragment();for(const day of bounds().days){const tr=add('tr',frag);add('td',tr,iso(day));for(const code of codes()){const r=datasets[code].lookup.get(day);for(const field of['close','ma','upper','lower','deviation','rsi'])add('td',tr,field==='deviation'?pct(r?.[field]):fmt(r?.[field]));}}table.tBodies[0].append(frag);}
  function render(){if(loading||!calendar.length)return;hoverDay=null;clearTimeout(leaveTimer);rendering=true;dispose();renderReadings();const {days,start,end}=bounds();$('suite-range-note').textContent=`显示区间 ${iso(days[0]||start)} 至 ${iso(days.at(-1)||end)} · 显示范围不改变均线计算窗口`;zoomNote();$('custom-dates').hidden=active().range!=='custom';$('suite-start').value=active().start||iso(start);$('suite-end').value=active().end||iso(end);
    document.querySelectorAll('[data-suite-range]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.suiteRange===active().range)));
    $('ruler-area').hidden=active().mode!=='ruler';$('atlas-area').hidden=view!=='single'||active().mode!=='atlas';$('suite-chart-title').textContent=view==='single'?'历史点位与均线通道':'指数对比 · 历史证据';
    if(active().mode==='ruler')renderRulers();renderAtlas();if(!days.length)add('p',$('suite-plots'),'所选区间没有交易日。','suite-empty');else if(view==='single')renderSingle(days);else if(active().mode!=='ruler')renderCompare(days);
    updateCursors();renderTable();rendering=false;
  }
  function fillSingleForm(){const p=view==='single'?config(state.single.code):state.singleParams[state.single.code];draftMethods=structuredClone(p);priorMethod=p.method;$('suite-window').value=p.window;$('suite-method').value=p.method;fillAmplitudes();}
  function fillAmplitudes(){const method=$('suite-method').value,values=draftMethods[method];$('suite-up').value=values.up;$('suite-down').value=values.down;$('suite-up-label').textContent=`上轨幅度（${method==='pct'?'%':'σ'}）`;$('suite-down-label').textContent=`下轨幅度（${method==='pct'?'%':'σ'}）`;$('suite-up').max=method==='pct'?200:20;$('suite-down').max=method==='pct'?100:20;}
  function compareForms(){const host=$('comparison-forms');host.replaceChildren();for(const code of state.compare.codes){const p=state.compareParams[code],form=add('form',host);form.dataset.code=code;add('strong',form,INDEXES[code].name);const inputs={};for(const[name,label,min,max]of[['window','均线周期',1,5000],['up','上偏移（%）',0,200],['down','下偏移（%）',0,100]]){const l=add('label',form,label),i=add('input',l);i.type='number';i.min=min;i.max=max;i.step=name==='window'?'1':'any';i.required=true;i.value=p[name];i.name=name;inputs[name]=i;}const button=add('button',form,'应用');button.type='submit';form.addEventListener('submit',event=>{event.preventDefault();state.compareParams[code]=Object.fromEntries(Object.entries(inputs).map(([k,i])=>[k,Number(i.value)]));save();load();});}}
  function controls(){$('compare-picker').open=false;document.querySelectorAll('[data-suite]').forEach(b=>{const selected=b.dataset.suite===view;b.setAttribute('aria-selected',String(selected));b.tabIndex=selected?0:-1;});$('suite-content').setAttribute('role','tabpanel');$('suite-content').setAttribute('aria-labelledby',`tab-${view}`);
    $('single-picker-label').hidden=view!=='single';$('compare-picker').hidden=view!=='compare';$('single-modes').hidden=view!=='single';$('compare-modes').hidden=view!=='compare';$('single-parameters').hidden=view!=='single';$('comparison-parameters').hidden=view!=='compare';$('suite-metric').value=state.compare.metric;$('suite-metric').closest('label').hidden=state.compare.mode==='ruler';$('single-picker').value=state.single.code;
    document.querySelectorAll('[data-single-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.singleMode===state.single.mode)));document.querySelectorAll('[data-compare-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.compareMode===state.compare.mode)));
    $('compare-options').replaceChildren();for(const code of keys){const l=add('label',$('compare-options')),i=add('input',l);i.type='checkbox';i.value=code;i.checked=state.compare.codes.includes(code);add('span',l,INDEXES[code].name).style.color=INDEXES[code].color;i.addEventListener('change',()=>{const set=state.compare.codes;if(!i.checked&&set.length===1){i.checked=true;return;}state.compare.codes=i.checked?[...set,code]:set.filter(c=>c!==code);save();compareForms();load();});}fillSingleForm();compareForms();
  }
  keys.forEach(code=>{const option=add('option',$('single-picker'),INDEXES[code].name);option.value=code;});
  document.querySelectorAll('[data-suite]').forEach(b=>b.addEventListener('click',()=>{view=b.dataset.suite;save();updateRoute();controls();load();}));
  document.querySelector('.suite-tabs').addEventListener('keydown',event=>{
    if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
    event.preventDefault();const next=event.key==='Home'?'single':event.key==='End'?'compare':view==='single'?'compare':'single';
    const tab=$(`tab-${next}`);tab.click();tab.focus();
  });
  $('single-picker').addEventListener('change',()=>{clearEntryOverride();state.single.code=$('single-picker').value;state.single.date=null;state.single.locked=false;state.single.zoom=null;save();updateRoute();fillSingleForm();load();});
  document.querySelectorAll('[data-single-mode]').forEach(b=>b.addEventListener('click',()=>{state.single.mode=b.dataset.singleMode;controls();save();render();}));
  document.querySelectorAll('[data-compare-mode]').forEach(b=>b.addEventListener('click',()=>{state.compare.mode=b.dataset.compareMode;controls();save();render();}));
  $('suite-metric').addEventListener('change',()=>{state.compare.metric=$('suite-metric').value;save();render();});
  document.querySelectorAll('[data-suite-range]').forEach(b=>b.addEventListener('click',()=>{active().range=b.dataset.suiteRange;active().zoom=null;save();render();}));
  $('custom-apply').addEventListener('click',()=>{if($('suite-start').value>$('suite-end').value){$('suite-range-note').textContent='起始日不能晚于结束日。';return;}active().start=$('suite-start').value;active().end=$('suite-end').value;active().zoom=null;save();render();});
  $('suite-date').addEventListener('change',()=>{if($('suite-date').value)selectDay(key($('suite-date').value),true);});$('suite-slider').addEventListener('input',()=>selectDay(calendar[Number($('suite-slider').value)]));$('suite-latest').addEventListener('click',()=>selectDay(calendar.at(-1),false,false));
  let priorMethod=state.singleParams[state.single.code].method;
  $('suite-method').addEventListener('change',()=>{draftMethods[priorMethod]={up:Number($('suite-up').value),down:Number($('suite-down').value)};priorMethod=$('suite-method').value;fillAmplitudes();});
  $('single-parameter-form').addEventListener('submit',event=>{event.preventDefault();const method=$('suite-method').value;draftMethods[method]={up:Number($('suite-up').value),down:Number($('suite-down').value)};state.singleParams[state.single.code]={window:Number($('suite-window').value),method,pct:{...draftMethods.pct},std:{...draftMethods.std}};clearEntryOverride();priorMethod=method;save();updateRoute();$('parameter-message').textContent='已保存当前指数参数';load();});
  $('anchor-table-toggle').addEventListener('click',()=>{const hidden=!$('anchor-table-region').hidden;$('anchor-table-region').hidden=hidden;$('anchor-table-toggle').setAttribute('aria-expanded',String(!hidden));$('anchor-table-toggle').textContent=hidden?'展开交易日明细':'收起交易日明细';renderTable();});
  window.addEventListener('resize',()=>{resizeCharts();if(calendar.length&&active().mode==='ruler')renderRulers();});window.addEventListener('dashboard-data-updated',()=>{cache.clear();load();});
  let resizeFrame;new ResizeObserver(()=>{cancelAnimationFrame(resizeFrame);resizeFrame=requestAnimationFrame(resizeCharts);}).observe($('suite-plots'));
  window.AnchorSuiteUI={beginDraft(){fillSingleForm();compareForms();},discardDraft(){fillSingleForm();compareForms();},resetParameters(code){if(!keys.includes(code))return;if(view==='single'){clearEntryOverride();state.singleParams[code]=defaultSingle(code);}else state.compareParams[code]={window:1250,up:code==='881001.WI'?25:15,down:code==='881001.WI'?20:15};save();updateRoute();fillSingleForm();compareForms();load();}};
  controls();load();
})();
