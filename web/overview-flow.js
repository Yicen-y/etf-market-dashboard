/* Compact version of the detail page's member accumulation, using the shared model. */
(() => {
  const $=id=>document.getElementById(id);
  const members=[
    {code:'510300.SH',name:'华泰柏瑞',color:'#2563eb',dash:'solid'},
    {code:'510310.SH',name:'易方达',color:'#ea580c',dash:[9,5]},
    {code:'510330.SH',name:'华夏',color:'#0d9488',dash:[3,3]},
    {code:'159919.SZ',name:'嘉实',color:'#7c3aed',dash:[9,4,2,4]}
  ];
  const codes=members.map(item=>item.code),node=$('overview-flow-chart');
  const finite=value=>typeof value==='number'&&Number.isFinite(value);
  let payload,chart,range='all',observationDate,request=0,controller;
  for(const item of members){
    const label=document.createElement('span');
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 32 12');svg.setAttribute('aria-hidden','true');
    const line=document.createElementNS(svg.namespaceURI,'line');
    for(const[k,v]of Object.entries({x1:0,y1:6,x2:32,y2:6,stroke:item.color,'stroke-width':2,'stroke-dasharray':Array.isArray(item.dash)?item.dash.join(' '):''}))line.setAttribute(k,v);
    svg.append(line);label.append(svg,document.createTextNode(item.name));label.title=`${item.name} · ${item.code}`;$('overview-flow-legend').append(label);
  }
  function startDate(end){
    if(range==='all')return '2000-01-01';
    const d=new Date(end+'T12:00:00Z'),day=d.getUTCDate();d.setUTCDate(1);
    d.setUTCMonth(d.getUTCMonth()-({'3m':3,'6m':6,'1y':12,'3y':36,'5y':60}[range]));
    d.setUTCDate(Math.min(day,new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0)).getUTCDate()));
    return d.toISOString().slice(0,10);
  }
  function render(){
    document.querySelectorAll('[data-overview-flow-range]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.overviewFlowRange===range)));
    if(!payload)return;
    const allDays=[...new Set(payload.rows.map(row=>row.trade_date).filter(day=>day<=observationDate))].sort();
    const end=allDays.at(-1);
    if(!end)throw Error('观察日及之前暂无历史记录');
    const days=allDays.filter(day=>day>=startDate(end));
    const model=FlowModel.build(payload.rows,codes,days);
    if(!chart)chart=DashboardChartTheme.init(node,{renderer:'svg'});
    const labels=Math.max(2,Math.min(5,Math.floor((node.clientWidth-65)/90)));
    chart.setOption({animation:false,tooltip:{trigger:'axis',confine:true,axisPointer:{type:'line'},valueFormatter:value=>finite(value)?value.toFixed(2)+' 亿元':'—'},
      grid:{left:58,right:12,top:26,bottom:32},
      xAxis:{type:'category',boundaryGap:false,data:days,axisLabel:{fontSize:12,hideOverlap:true,interval:Math.max(0,Math.ceil(days.length/labels)-1),formatter:day=>range==='3m'||range==='6m'?day.slice(5):day.slice(0,7)}},
      yAxis:{type:'value',name:'亿元',axisLabel:{fontSize:12,formatter:value=>Number(value).toLocaleString('zh-CN',{maximumFractionDigits:0})},splitLine:{lineStyle:{type:'dashed',color:'#dbe5f1'}}},
      series:members.map(item=>({id:item.code,name:item.name,type:'line',data:model.per[item.code],showSymbol:false,connectNulls:false,lineStyle:{color:item.color,width:2,type:item.dash},itemStyle:{color:item.color},markLine:{silent:true,symbol:'none',label:{show:false},lineStyle:{color:'#a8b8c9',width:1},data:[{yAxis:0}]}}))
    },true);
    const gaps=members.flatMap(item=>{
      const i=model.per[item.code].findIndex((value,i)=>value===null&&(!model.baselineDate||days[i]>=model.baselineDate));
      return i<0?[]:[`${item.name} ${days[i]} 起缺失`];
    });
    const basis=model.baselineDate?`${model.baselineDate} 为基期，下一交易日起累计`:`自 ${days[0]} 起累计（含首日）`;
    $('fund-flow-meta').textContent=`分 ETF 区间累计 · ${days[0]} 至 ${end} · ${basis}${end<observationDate?' · 早于观察日 '+observationDate:''}`;
    $('fund-flow-status').textContent=gaps.length?`缺失后停止累计：${gaps.join('；')}。不补零。`:'净申赎为估算值；缺失后停止累计，不补零。';
    $('fund-flow-status').dataset.state=gaps.length?'warning':'complete';
    const params=new URLSearchParams({preset:'core_four',observed_date:observationDate});
    $('overview-flow-link').href='./fund-flow.html?'+params;
  }
  async function load(day){
    observationDate=String(day||'').replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3');
    const token=++request;controller?.abort();controller=new AbortController();payload=null;
    chart?.clear();node.setAttribute('aria-busy','true');$('overview-flow-retry').hidden=true;
    $('fund-flow-meta').textContent='正在读取四只 ETF 历史…';$('fund-flow-status').textContent='';
    try{
      const params=new URLSearchParams({preset:'core_four',start:'2000-01-01',end:observationDate});
      const response=await fetch('/api/fund-flow/overview?'+params,{signal:controller.signal,cache:'no-store'}),data=await response.json();
      if(token!==request)return;
      if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'数据读取失败');
      payload={...data,rows:(data.rows||[]).filter(row=>codes.includes(row.etf_code)&&row.trade_date<=observationDate)};
      render();
    }catch(error){
      if(token!==request||error.name==='AbortError')return;
      payload=null;chart?.clear();$('fund-flow-meta').textContent='四只 ETF 曲线暂不可用';$('fund-flow-status').textContent=error.message;$('fund-flow-status').dataset.state='warning';$('overview-flow-retry').hidden=false;
    }finally{if(token===request)node.setAttribute('aria-busy','false');}
  }
  document.querySelectorAll('[data-overview-flow-range]').forEach(button=>button.addEventListener('click',()=>{range=button.dataset.overviewFlowRange;render();}));
  $('overview-flow-retry').addEventListener('click',()=>load(observationDate));
  let frame;new ResizeObserver(()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{chart?.resize();if(payload)render();});}).observe(node);
  window.OverviewFlow={load};
})();
