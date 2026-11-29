/* Production data only. Calendar-aligned display and independent interval accumulation. */
const $=id=>document.getElementById(id),finite=v=>typeof v==='number'&&Number.isFinite(v),money=v=>finite(v)?(v>0?'+':'')+v.toFixed(2):'—',number=(v,d=2)=>finite(v)?v.toFixed(d):'—';
const shellTitle=document.querySelector('.shell-page-title');if(shellTitle)shellTitle.textContent='沪深300 ETF 资金流向';
const identity={
 '510300.SH':{name:'华泰柏瑞',color:'#2563eb',dash:'solid',symbol:'circle'},
 '510310.SH':{name:'易方达',color:'#ea580c',dash:[9,5],symbol:'rect'},
 '510330.SH':{name:'华夏',color:'#0d9488',dash:[3,3],symbol:'diamond'},
 '159919.SZ':{name:'嘉实',color:'#7c3aed',dash:[9,4,2,4],symbol:'circle'},
 '510320.SH':{name:'中金',color:'#876E28',dash:'solid',symbol:'rect'},
 '510350.SH':{name:'工银瑞信',color:'#476E79',dash:[6,4],symbol:'diamond'}
};
let payload=null,allDays=[],days=[],model=null,date=null,mode='daily',range='3m',highlight=null,selectedEtf=null;
let historyComplete=false,requestedObservationDate=null,requestId=0,controller=null;
const query=new URLSearchParams(location.search),charts={};
let detailOpener=null;
const add=(tag,parent,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;parent.append(n);return n;};
const codeName=c=>identity[c]?.name||payload.names[c]||c;
document.querySelector('.flow-footnote').append(' 仅当日计算通过且金额有效的记录计入估算。');
function setStatus(text,kind=''){const host=$('status');host.replaceChildren();host.textContent=text;host.dataset.state=kind;if(kind==='error'){const b=add('button',host,'重试读取');b.onclick=load;}const a=add('a',host,'来源核验');a.href='./data-center.html#dataset-fund_flow';}
function lookup(code,day=date){return model.lookup.get(day+'|'+code);}
const availabilityLabels={SHARES_PENDING:'当日份额待更新',NAV_PENDING:'当日单位净值缺失',CALCULATION_UNAVAILABLE:'该日未通过计算检查',MISSING_RECORD:'该日记录缺失'};
function availabilityText(item){
 let text=availabilityLabels[item.state]||'';
 if(item.state==='SHARES_PENDING'&&item.latestShareDate)text+='，份额截至 '+item.latestShareDate;
 if(item.state==='NAV_PENDING'&&item.latestNavDate)text+='，净值截至 '+item.latestNavDate;
 if(item.latestAvailableDate)text+='；最近可计算日 '+item.latestAvailableDate;
 return text;
}
function renderAvailability(){
 const coverage=FlowModel.availability(payload.rows,payload.codes,date,payload.sourceCoverage||{}),host=$('flow-gap-note');host.replaceChildren();
 for(const code of payload.codes){const item=coverage[code];if(item.state==='CURRENT')continue;
  const line=add('p',host);add('span',line,codeName(code)+'：'+availabilityText(item)+'。当日不补零。');
  if(item.latestAvailableDate){const button=add('button',line,'查看 '+item.latestAvailableDate);button.type='button';button.onclick=()=>{selectDay(item.latestAvailableDate);$('observation').focus({preventScroll:true});};}
 }
 host.hidden=!host.childElementCount;
 return coverage;
}
function selectDay(day){
 if(!allDays.length)return;
 requestedObservationDate=day;
 date=allDays.includes(day)?day:allDays.findLast(d=>d<=day)||allDays[0];
 if(!days.includes(date))windowData();
 query.set('observed_date',date);history.replaceState(null,'','?'+query);render();
}
function windowData(){
 const end=date||allDays.at(-1);let start=allDays[0];
 if(range!=='all'&&end){
  const d=new Date(end+'T12:00:00Z'),original=d.getUTCDate();d.setUTCDate(1);
  d.setUTCMonth(d.getUTCMonth()-({'3m':3,'6m':6,'1y':12,'3y':36,'5y':60}[range]));
  const last=new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0)).getUTCDate();d.setUTCDate(Math.min(original,last));start=d.toISOString().slice(0,10);
 }
 days=allDays.filter(d=>d>=start&&(range==='all'||d<=end));
 model=FlowModel.build(payload.rows,payload.codes,days);
}
function readings(){
 const coverage=renderAvailability();
 const valid=payload.codes.map(c=>lookup(c)).filter(FlowModel.valid),flowSummary=FlowModel.summary(payload.codes.map(c=>lookup(c)).filter(Boolean),payload.codes),sum=flowSummary.total??flowSummary.knownSubtotal,complete=flowSummary.status==='PASS';
 const host=$('summary');host.replaceChildren();const heading=add('div',host,null,'flow-summary-heading');add('h2',heading,complete?'组合当日估算净申赎':'已知成员小计');add('p',heading,date+' · 覆盖 '+valid.length+' / '+payload.codes.length+' 只');const amount=add('div',host,money(valid.length?sum:null),'flow-amount '+(sum<0?'flow-negative':'flow-positive'));add('small',amount,'亿元');
 const offsets=add('div',host,null,'flow-offsets');for(const [label,positive]of[['净申购成员合计',true],['净赎回成员合计',false]]){const group=add('p',offsets,label);const v=valid.reduce((s,r)=>s+(positive?Math.max(0,r.net_flow_yi):Math.abs(Math.min(0,r.net_flow_yi))),0);add('strong',group,valid.length?number(v)+' 亿元':'—');}
 const missing=payload.codes.filter(c=>!FlowModel.valid(lookup(c)));if(missing.length)add('p',host,'缺失 / 未通过检查：'+missing.map(codeName).join('、'),'flow-missing-note');
 $('flow-coverage').textContent=(complete?'计算通过 ':'有效成员 ')+valid.length+' / '+payload.codes.length;$('flow-coverage').dataset.state=complete?'complete':'partial';
 const list=$('contributions');list.replaceChildren();const extent=Math.max(.01,...valid.map(r=>Math.abs(r.net_flow_yi)));
 for(const code of payload.codes){const r=lookup(code),v=FlowModel.valid(r)?r.net_flow_yi:null,b=add('button',list,null,'flow-member');b.dataset.code=code;b.setAttribute('aria-pressed',String(selectedEtf===code));const name=add('span',b,codeName(code));add('small',name,code);const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 200 24');svg.setAttribute('preserveAspectRatio','none');svg.setAttribute('aria-hidden','true');svg.innerHTML='<line x1="100" y1="0" x2="100" y2="24" stroke="#cbd5e1"/>'+(finite(v)?'<rect x="'+(v<0?100+v/extent*96:100)+'" y="8" rx="2" width="'+Math.abs(v)/extent*96+'" height="8" fill="'+(v<0?'#0d9488':'#d93025')+'"/>':'');b.append(svg);
  const reading=add('span',b,null,'flow-member-reading');
  add('b',reading,money(v),v<0?'flow-negative':'flow-positive');
  add('span',reading,'明细','reading-row-action');
  if(coverage[code].state!=='CURRENT')add('small',name,availabilityLabels[coverage[code].state],'flow-member-state');
  b.setAttribute('aria-controls','member-detail');b.onclick=()=>openDetail(code);
 }
 $('observation').value=date;$('observation').min=allDays[0];$('observation').max=allDays.at(-1);$('date-note').textContent=requestedObservationDate&&requestedObservationDate!==date?'请求日 '+requestedObservationDate+' 无记录 · 实际采用 '+date:date===allDays.at(-1)?'最新可用交易日':'已选历史交易日';$('day-slider').max=days.length-1;$('day-slider').value=days.indexOf(date);$('day-slider').setAttribute('aria-valuetext',date);
 $('slider-date').textContent=date;
}
function baseChart(node,series,yName='亿元',axis={}){
 const chart=DashboardChartTheme.init(node,{renderer:'svg'}),labels=Math.max(2,Math.min(8,Math.floor((node.clientWidth-90)/90)));chart.setOption({animation:false,tooltip:{trigger:'axis',confine:true,axisPointer:{type:'line',snap:true},valueFormatter:v=>finite(v)?number(v)+' '+yName:'—'},grid:{left:window.innerWidth<700?48:60,right:16,top:28,bottom:36},xAxis:{type:'category',boundaryGap:true,data:days,axisLabel:{fontSize:12,hideOverlap:true,interval:Math.max(0,Math.ceil(days.length/labels)-1),formatter:d=>range==='3m'||range==='6m'?d===days[0]?d:d.slice(5):d.slice(0,7)}},yAxis:{type:'value',name:yName,axisLabel:{fontSize:12,formatter:v=>Number(v).toLocaleString('zh-CN',{maximumFractionDigits:2})},splitLine:{lineStyle:{color:'#e8edf4',type:'dashed'}},...axis},series});
 chart.getZr().on('click',e=>{if(!chart.containPixel({gridIndex:0},[e.offsetX,e.offsetY]))return;const i=Math.round(chart.convertFromPixel({gridIndex:0},[e.offsetX,e.offsetY])[0]);if(days[i])selectDay(days[i]);});return chart;
}
const cursor=()=>({silent:true,symbol:'none',label:{show:false},data:[{xAxis:date,lineStyle:{color:'#617588',width:1}},{yAxis:0,lineStyle:{color:'#b9c7d1',width:1}}]});
function sample(code){const s=identity[code]||{color:'#245480',symbol:'circle',dash:'solid'},dash=Array.isArray(s.dash)?s.dash.join(' '):'';
 const mark=s.symbol==='rect'?'<rect x="20" y="6" width="8" height="8" fill="#f4f6f7" stroke="'+s.color+'"/>':s.symbol==='diamond'?'<path d="M24 5L29 10L24 15L19 10Z" fill="#f4f6f7" stroke="'+s.color+'"/>':'<circle cx="24" cy="10" r="4" fill="#f4f6f7" stroke="'+s.color+'"/>';
 return '<svg viewBox="0 0 48 20" aria-hidden="true"><line x1="1" y1="10" x2="47" y2="10" stroke="'+s.color+'" stroke-width="2" stroke-dasharray="'+dash+'"/>'+mark+'</svg>';
}
function renderHistory(){
 charts.history?.dispose();delete charts.history;$('history-chart').hidden=mode==='atlas';$('atlas').hidden=mode!=='atlas';$('curve-legend').hidden=mode!=='members';
 document.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));document.querySelectorAll('[data-range]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.range===range)));
 const cumulativeMode=mode==='cumulative'||mode==='members';
 const basis=model.baselineDate?model.baselineDate+' 为共同历史基期（从下一交易日起累计）':'自 '+days[0]+' 起累计（含首日）';
 const gaps=cumulativeMode?payload.codes.flatMap(code=>{const i=model.per[code].findIndex((v,i)=>v===null&&(!model.baselineDate||days[i]>=model.baselineDate));return i<0?[]:[codeName(code)+' '+days[i]+' 起缺失'];}):[];
 $('range-note').textContent='实际覆盖 '+days[0]+' 至 '+days.at(-1)+(cumulativeMode?' · '+basis+'，读数截至 '+date+' · 亿元；缺失后停止累计'+(gaps.length?'（'+gaps.join('；')+'）':''):' · 亿元');
 if(mode==='atlas'){renderAtlas();return;}
 let series,axis={};
 if(mode==='members'){
  const values=payload.codes.flatMap(c=>model.per[c]).filter(finite),lo=Math.min(0,...values),hi=Math.max(0,...values),pad=Math.max((hi-lo)*.08,.01);axis={min:lo-pad,max:hi+pad};
  const legend=$('curve-legend');legend.replaceChildren();
  series=payload.codes.map(code=>{const style=identity[code],value=model.per[code][days.indexOf(date)],b=add('button',legend,null,'flow-key');b.dataset.code=code;b.setAttribute('aria-pressed',String(highlight===code));b.innerHTML=sample(code);const label=add('span',b,codeName(code));add('small',label,'区间累计 · 亿元');const amount=add('strong',b,money(value));amount.dataset.value=finite(value)?String(value):'';b.onclick=()=>{highlight=highlight===code?null:code;renderHistory();$('curve-legend').querySelector('[data-code="'+code+'"]').focus({preventScroll:true});};
   return{name:code,type:'line',data:model.per[code],showSymbol:false,connectNulls:false,lineStyle:{color:style.color,type:style.dash,width:highlight===code?3:2,opacity:highlight&&highlight!==code?.25:1},itemStyle:{color:style.color},z:highlight===code?10:2,markLine:cursor(),markPoint:{symbol:style.symbol,symbolSize:8,label:{show:false},itemStyle:{color:'#f4f6f7',borderColor:style.color,borderWidth:2,opacity:highlight&&highlight!==code?.25:1},data:finite(value)?[{coord:[date,value]}]:[]}};
  });
 }else{const bar=mode==='daily',data=bar?model.daily:model.cumulative;series=[{name:bar?'组合当日净申赎':'组合区间累计',type:bar?'bar':'line',data,showSymbol:false,connectNulls:false,barMaxWidth:14,lineStyle:{color:'#2563eb',width:2},itemStyle:{color:bar?p=>p.value<0?'#0d9488':'#d93025':'#2563eb'},markLine:cursor()}];}
 charts.history=baseChart($('history-chart'),series,'亿元',axis);
}
function renderAtlas(){
 const host=$('atlas');host.replaceChildren();const max=Math.max(.01,...payload.rows.filter(r=>days.includes(r.trade_date)&&FlowModel.valid(r)).map(r=>Math.abs(r.net_flow_yi)));
 const scale=add('p',host,'统一色阶：−'+number(max)+' 至 +'+number(max)+' 亿元 · × 为缺失，0为中性色');
 const table=add('table',host),head=add('tr',add('thead',table));add('th',head,'ETF / 交易日');
 for(const day of days){const th=add('td',head),b=add('button',th,day.slice(5));b.title=day;b.onclick=()=>selectDay(day);}
 const body=add('tbody',table);for(const code of payload.codes){const tr=add('tr',body),name=add('th',tr),button=add('button',name,codeName(code));button.onclick=()=>openDetail(code);
 for(const day of days){const r=lookup(code,day),value=FlowModel.valid(r)?r.net_flow_yi:null,td=add('td',tr),b=add('button',td,finite(value)?'':'×');b.setAttribute('aria-label',codeName(code)+' '+day+' '+money(value)+' 亿元');b.setAttribute('aria-pressed',String(day===date));b.dataset.value=finite(value)?String(value):'';b.title=codeName(code)+' '+day+' '+money(value)+' 亿元';if(!finite(value))b.className='flow-missing';else b.style.background=value===0?'#e3e8eb':'rgba('+(value>0?'172,80,62':'41,117,101')+','+(.12+.78*Math.abs(value)/max)+')';b.onclick=()=>selectDay(day);}
 }
}
function openDetail(code){
 detailOpener={node:document.activeElement,code};
 selectedEtf=code;readings();renderDetail();
 $('detail-close').focus({preventScroll:true});
 $('member-detail').scrollIntoView({block:'nearest',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
}
function renderDetail(){
 for(const k of['detailFlow','detailShares']){charts[k]?.dispose();delete charts[k];}
 $('detail-toggle').textContent=selectedEtf?'收起单只明细':'展开单只明细';$('detail-toggle').setAttribute('aria-expanded',String(Boolean(selectedEtf)));
 $('member-detail').hidden=!selectedEtf;if(!selectedEtf)return;const code=selectedEtf,r=lookup(code);
 $('detail-title').textContent=codeName(code)+' · '+code;$('detail-date').textContent='观察日 '+date;
 const availability=FlowModel.availability(payload.rows,[code],date,payload.sourceCoverage||{})[code];
 $('detail-availability').hidden=availability.state==='CURRENT';$('detail-availability').textContent=availabilityText(availability);
 const metrics=$('detail-readings');metrics.replaceChildren();
 for(const [label,value,n]of[['当日估算净申赎',money(FlowModel.valid(r)?r.net_flow_yi:null)+' 亿元',FlowModel.valid(r)?r.net_flow_yi:null],['份额变化（统一亿份）',money(finite(r?.delta_shares_wan)?r.delta_shares_wan/10000:null)+' 亿份',r?.delta_shares_wan],['调整后单位净值',number(r?.nav_adj,4),null]]){const item=add('div',metrics);add('span',item,label);add('strong',item,value,finite(n)?n<0?'flow-negative':'flow-positive':'');}
 charts.detailFlow=baseChart($('detail-flow'),[{type:'bar',name:'当日估算净申赎',data:days.map(d=>{const r=lookup(code,d);return FlowModel.valid(r)?r.net_flow_yi:null;}),barMaxWidth:14,itemStyle:{color:p=>p.value<0?'#0d9488':'#d93025'},markLine:cursor()}]);
 charts.detailShares=baseChart($('detail-shares'),[{type:'line',name:'调整后份额',data:days.map(d=>{const r=lookup(code,d);return finite(r?.shares_adj_wan)?r.shares_adj_wan/10000:null;}),showSymbol:false,connectNulls:false,lineStyle:{color:identity[code].color,width:2},markLine:cursor()}],'亿份');
 const group='flow-detail';charts.detailFlow.group=group;charts.detailShares.group=group;echarts.connect(group);
}
function renderTable(){if($('fund-flow-table-region').hidden)return;const body=$('fund-flow-table').tBodies[0];body.replaceChildren();const fragment=document.createDocumentFragment();for(const r of payload.rows.filter(r=>days.includes(r.trade_date))){const tr=add('tr',fragment);for(const v of[r.trade_date,codeName(r.etf_code)+' '+r.etf_code,number(r.shares_adj_wan),number(r.nav_adj,4),money(r.delta_shares_wan),money(FlowModel.valid(r)?r.net_flow_yi:null),r.status==='PASS'?'计算通过':r.status==='WARNING'?'输入有警示':'无法计算'])add('td',tr,v);}body.append(fragment);}
function render(){if(!days.length)return;readings();renderHistory();renderDetail();renderTable();}
function clearFailedData(){
 payload=null;model=null;allDays=[];days=[];date=null;selectedEtf=null;highlight=null;
 Object.values(charts).forEach(c=>c.dispose());Object.keys(charts).forEach(k=>delete charts[k]);
 for(const id of ['summary','contributions','curve-legend','atlas'])$(id).replaceChildren();
 $('member-detail').hidden=true;$('detail-toggle').textContent='展开单只明细';$('detail-toggle').setAttribute('aria-expanded','false');
 $('fund-flow-table').tBodies[0].replaceChildren();$('fund-flow-table-region').hidden=true;
 $('fund-flow-table-toggle').setAttribute('aria-expanded','false');$('fund-flow-table-toggle').textContent='展开交易日数据';
 $('day-slider').max=0;$('day-slider').value=0;$('slider-date').textContent='—';$('range-note').textContent='当前组合数据不可用，请重试读取。';
 $('flow-coverage').textContent='数据不可用';$('flow-coverage').dataset.state='partial';
 $('flow-gap-note').replaceChildren();$('flow-gap-note').hidden=true;
}
async function load(){
 const token=++requestId;controller?.abort();controller=new AbortController();setStatus('正在读取正式计算记录…');$('preset').setAttribute('aria-busy','true');
 const preset=$('preset').value;try{const response=await fetch('/api/fund-flow/overview?'+new URLSearchParams({preset,start:'2000-01-01',end:'latest'}),{signal:controller.signal,cache:'no-store'});const result=await response.json();if(token!==requestId)return false;if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'读取失败');
 payload=result;allDays=[...new Set(result.rows.map(r=>r.trade_date))].sort();historyComplete=Boolean(result.historyComplete);if(highlight&&!payload.codes.includes(highlight))highlight=null;if(selectedEtf&&!payload.codes.includes(selectedEtf))selectedEtf=null;
 if(!allDays.length)throw Error('当前组合暂无历史记录，请补齐历史数据');
 requestedObservationDate=date||query.get('observed_date')||allDays.at(-1);
 date=allDays.includes(requestedObservationDate)?requestedObservationDate:allDays.findLast(d=>d<=requestedObservationDate)||allDays[0];
 windowData();query.set('preset',preset);query.set('observed_date',date);history.replaceState(null,'','?'+query);render();setStatus('净申赎为估算值');return true;
 }catch(e){if(e.name==='AbortError'||token!==requestId)return false;clearFailedData();setStatus('读取失败：'+e.message,'error');return false;}finally{if(token===requestId)$('preset').removeAttribute('aria-busy');}
}

async function refresh({ backfill = !historyComplete } = {}) {
  date = null;
  $('backfill').disabled = true;
  requestedObservationDate = null;
  query.delete('observed_date');
  const currentParams = new URLSearchParams(location.search);
  currentParams.delete("observed_date");
  history.replaceState(null, "", `${location.pathname}${currentParams.size ? `?${currentParams}` : ""}${location.hash}`);
  const button = $("refresh");
  button.disabled = true;
  button.textContent = backfill ? "补齐历史数据中…" : "增量更新中…";
  setStatus("正在调用交易所份额接口和独立NAV接口…");
  try {
    const response = await fetch(`/api/fund-flow/sync?backfill=${backfill}`, { method: "POST" });
    const body = await response.json();
    if (response.status === 409) {
      setStatus("已有资金流更新正在执行，等待完成后重新读取数据…", "warning");
      for (let attempt = 0; attempt < 100; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 3000));
        const statusResponse = await fetch("/api/fund-flow/sync-status", {cache: "no-store"});
        if (!statusResponse.ok) throw Error("无法查询资金流更新状态，请重启服务后重试");
        if (!(await statusResponse.json()).updating) {
          if (await load()) setStatus("已有资金流更新结束，已重新读取最新数据。", "success");
          return;
        }
      }
      throw Error("资金流更新等待超过 5 分钟，请稍后重试");
    }
    if (!response.ok) throw Error(body.detail || "读取失败");
    if (!await load()) return;
    if (body.mode === "already_verified") setStatus(`${body.latestTradeDate} 计算记录已齐全，已跳过重复采集；来源核验状态见数据中心。`, "success");
    else if (body.warnings?.length) setStatus(`刷新完成，但有提示：${body.warnings.join("；")}`, "warning");
    else setStatus(`刷新完成，已执行${body.mode === "backfill" ? "历史回填" : "增量更新"}；最新来源日期 ${body.latestTradeDate || "暂无新增"}。`, "success");
  } catch (error) {
    setStatus(`刷新失败：${error.message}`, "error");
  } finally {
    button.disabled = false;
    $('backfill').disabled = false;
    button.textContent = historyComplete ? "增量更新" : "补齐历史数据";
  }
}


const preset=query.get('preset');if([...$('preset').options].some(o=>o.value===preset))$('preset').value=preset;
$('preset').onchange=load;
$('observation').onchange=()=>{if($('observation').value)selectDay($('observation').value);};
$('latest').onclick=()=>selectDay(allDays.at(-1));$('day-slider').oninput=()=>selectDay(days[Number($('day-slider').value)]);
document.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>{mode=b.dataset.mode;if(model){renderHistory();}});
document.querySelectorAll('[data-range]').forEach(b=>b.onclick=()=>{range=b.dataset.range;if(payload){windowData();render();}});
$('refresh').onclick=()=>refresh({backfill:false});$('backfill').onclick=()=>refresh({backfill:true});
function closeDetail(){
 selectedEtf=null;readings();renderDetail();$('detail-toggle').textContent='展开单只明细';$('detail-toggle').setAttribute('aria-expanded','false');
 const original=detailOpener?.node;
 const target=original?.isConnected&&original.matches('button,a,input,select,summary,[tabindex]')?original:document.querySelector(`.flow-member[data-code="${detailOpener?.code}"]`);
 (target||$('detail-toggle')).focus({preventScroll:true});
 detailOpener=null;
}
$('detail-close').onclick=closeDetail;
$('detail-toggle').onclick=()=>{if(selectedEtf)closeDetail();else if(payload?.codes?.length)openDetail(payload.codes[0]);};
$('fund-flow-table-toggle').onclick=e=>{const region=$('fund-flow-table-region');region.hidden=!region.hidden;e.currentTarget.setAttribute('aria-expanded',String(!region.hidden));e.currentTarget.textContent=region.hidden?'展开交易日数据':'收起交易日数据';if(payload)renderTable();};
new ResizeObserver(()=>Object.values(charts).forEach(c=>c.resize())).observe($('history-chart'));
window.addEventListener('resize',()=>Object.values(charts).forEach(c=>c.resize()));
load();
