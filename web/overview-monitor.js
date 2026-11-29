/* Overview presentation only. New alert rules remain inactive until confirmed. */
(() => {
  const $ = id => document.getElementById(id);
  const indexes = [
    {code:"881001.WI", name:"万得全A", upper:.25, lower:.20},
    {code:"H20903", name:"中证A股全收益", upper:.15, lower:.15},
    {code:"H00922", name:"中证红利全收益", upper:.15, lower:.15}
  ];
  const pending = {
    anchor:{name:"五年之锚", href:"./anchor.html", note:"偏离率门槛与穿越条件待确认。三指数当前位置见下方。"},
    rs:{name:"行业 RS", href:"./industry-strength.html", note:"分数门槛、连续交易日数量及排名口径待确认。"},
    industry:{name:"行业三棱镜", href:"./industry-rotation.html", note:"收益差均线、穿越方向及布林带条件待确认。"}
  };
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const dayKey = value => String(value || "").replaceAll("-", "");
  const date = value => value ? dayKey(value).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3") : "—";
  const pct = value => finite(value) ? `${value > 0 ? "+" : ""}${(value*100).toFixed(2)}%` : "—";
  const add = (parent, tag, text, cls) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  };
  const link = (parent, href, label) => { const node=add(parent,"a",label); node.href=href; return node; };
  const href = (path, params) => `${path}?${new URLSearchParams(params)}`;
  let snapshot, module = "all", expanded = false, serial = 0;

  function records() {
    const groups = [];
    for (const group of snapshot.groups || []) {
      const byDay = new Map();
      for (const event of group.events || []) {
        const day = dayKey(event.date);
        if (!day || day > dayKey(snapshot.observation_date) || ($("event-period").value === "1" && day !== dayKey(snapshot.observation_date))) continue;
        if (!byDay.has(day)) byDay.set(day, []);
        byDay.get(day).push(event);
      }
      for (const [day, events] of byDay) groups.push({group, day, events});
    }
    return groups.sort((a,b) => b.day.localeCompare(a.day) || a.group.name.localeCompare(b.group.name,"zh-CN"));
  }

  function eventNumbers(event) {
    const format = value => !finite(value) ? "—" : event.field === "return40Spread" ? `${(value*100).toFixed(2)} pp` : value.toFixed(event.field === "rsi14" ? 1 : 3);
    return `前值 ${format(event.previous)} → 当日 ${format(event.value)} · 阈值 ${format(event.threshold)}`;
  }

  function renderSignals() {
    const host = $("signal-results"); host.replaceChildren();
    document.querySelectorAll("[data-signal-module]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.signalModule === module)));
    if (pending[module]) {
      const info=pending[module], empty=add(host,"div",null,"signal-pending");
      add(empty,"strong",`${info.name} · 规则待配置`);
      add(empty,"p",`${info.note} 该模块尚未参与触发统计。`);
      link(empty,href(info.href,{observed_date:date(snapshot.observation_date)}),`进入${info.name} →`);
      return;
    }
    const all = records(), list=add(host,"ul",null,"overview-signal-list");
    if (!all.length) {
      const empty=add(list,"li",null,"signal-pending");
      const groups=snapshot.groups || [], incomplete=groups.some(group => group.quality !== "完整");
      add(empty,"strong",!groups.length ? "策略三棱镜数据暂不可用" : incomplete ? "暂无可确认的新触发" : "策略三棱镜 · 该区间无新触发");
      add(empty,"p",!groups.length || incomplete ? "数据未齐全，可在下方策略区核验；其他三类规则待配置。" : "其他三类规则待配置；持续满足状态尚未接入。");
      return;
    }
    for (const {group,day,events} of expanded ? all : all.slice(0,4)) {
      const item=add(list,"li",null,"overview-signal-record"), head=add(item,"div",null,"signal-record-head");
      const target=href("./index.html",{strategy:group.id,snapshot_id:snapshot.snapshot_id,observed_date:date(day)});
      link(head,target,group.name);
      const time=add(head,"time",date(day));time.dateTime=date(day);
      const detail=add(item,"details",null,"signal-record-details"),summary=add(detail,"summary");
      add(summary,"span",events.length===1 ? events[0].label : `${events[0].label} 等 ${events.length} 项`);
      add(summary,"span",`${events.length} 条新触发`,"signal-record-count");
      for (const event of events) {
        const row=add(detail,"div",null,"signal-event-detail");
        add(row,"strong",event.label);add(row,"span",eventNumbers(event));
      }
      link(detail,target,"在图表中查看该日 →");
    }
    const footer=add(host,"div",null,"signal-list-footer");
    add(footer,"span",`当前范围 ${all.reduce((sum,record)=>sum+record.events.length,0)} 条事件 · ${all.length} 条合并记录`);
    if (all.length > 4) {
      const button=add(footer,"button",expanded ? "收起记录" : `查看全部 ${all.length} 条记录`);
      button.type="button";button.setAttribute("aria-expanded",String(expanded));
      button.addEventListener("click",()=>{expanded=!expanded;renderSignals();$("signal-results").querySelector(".signal-list-footer button")?.focus({preventScroll:true});});
    }
  }

  function renderCounts() {
    const groups=snapshot.groups || [], day=dayKey(snapshot.observation_date);
    const active=groups.filter(group=>(group.events || []).some(event=>dayKey(event.date)===day));
    const count=active.reduce((sum,group)=>sum+group.events.filter(event=>dayKey(event.date)===day).length,0);
    $("signal-new-count").textContent=groups.length ? count : "—";
    $("signal-new-unit").textContent=groups.length ? `条 / ${active.length} 组策略` : "数据未取得";
    const incomplete=groups.filter(group=>group.quality!=="完整").length;
    $("signal-undetermined").textContent=groups.length ? `${incomplete} 组策略` : "数据未取得";
    $("signal-undetermined").dataset.state=incomplete || !groups.length ? "warning" : "complete";
    $("signal-coverage").textContent=`当前仅统计策略三棱镜已发布事件；五年之锚、行业 RS、行业三棱镜共 3 类规则待配置。${incomplete ? "部分策略数据缺失或日期落后，触发记录可能不完整。" : ""}`;
    $("signal-existing-rule").textContent=`沿用已发布快照规则 ${snapshot.rule_version || "（版本未记录）"}；持续状态未接入。`;
  }

  function ruler(host, row, extent) {
    if (![row.deviation,row.ma,row.upper,row.lower].every(finite) || row.ma<=0) return;
    const low=row.lower/row.ma-1, high=row.upper/row.ma-1;
    const width=host.clientWidth || 360;
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg"),x=v=>24+(v+extent)/(extent*2)*(width-48);
    svg.setAttribute("viewBox",`0 0 ${width} 74`);svg.setAttribute("role","img");
    svg.setAttribute("aria-label",`距均线 ${pct(row.deviation)}，下轨 ${pct(low)}，上轨 ${pct(high)}`);host.append(svg);
    const draw=(tag,attrs,text)=>{const n=document.createElementNS(svg.namespaceURI,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!=null)n.textContent=text;svg.append(n);};
    draw("line",{x1:24,y1:32,x2:width-24,y2:32,stroke:"#c8d3df","stroke-width":2});
    draw("rect",{x:x(low),y:26,width:Math.max(0,x(high)-x(low)),height:12,fill:"#dce6f3"});
    draw("line",{x1:x(0),y1:16,x2:x(0),y2:48,stroke:"#526176","stroke-dasharray":"3 3"});
    for(const v of[low,high])draw("line",{x1:x(v),y1:23,x2:x(v),y2:41,stroke:"#7d92ab"});
    draw("circle",{cx:x(row.deviation),cy:32,r:5,fill:"#2563eb",stroke:"#fff","stroke-width":2});
    for(const[v,label]of[[low,pct(low)],[0,"均线"],[high,pct(high)]])draw("text",{x:x(v),y:66,"text-anchor":"middle",fill:"#526176","font-size":12},label);
  }

  function paintAnchors(results, observationDate) {
    const focusedCode=document.activeElement?.closest(".overview-anchor-reading")?.dataset.code;
    const host=$("overview-anchor-readings");host.replaceChildren();
    const extent=Math.max(.30,...results.flatMap(result=>{
      const r=result.row;return r && finite(r.ma) && r.ma>0 ? [r.deviation,r.upper/r.ma-1,r.lower/r.ma-1].filter(finite).map(Math.abs) : [];
    }))*1.12;
    const dates=results.map(result=>result.row?.tradeDate);
    const common=dates.every(Boolean) && dates.every(day=>dayKey(day)===dayKey(observationDate));
    $("anchor-meta").textContent=`距各自 1250 日均线 · ${common ? `共同数据日 ${date(dates[0])}${dayKey(dates[0])<dayKey(observationDate) ? "（早于观察日）" : ""}` : `观察日 ${date(observationDate)} · 实际数据日见各项`}`;
    for (const {config,row,index,error,loading} of results) {
      const item=add(host,"article",null,"overview-anchor-reading");item.dataset.code=config.code;
      item.dataset.state=loading ? "loading" : error || !finite(row?.deviation) ? "unavailable" : "ready";
      const heading=add(item,"h3");
      link(heading,href("./anchor.html",{index_code:config.code,observed_date:date(observationDate),ma_window:"1250",channel:"pct",upper_pct:config.upper,lower_pct:config.lower}),config.name);
      const value=add(item,"strong",loading ? "读取中" : pct(row?.deviation),"overview-anchor-value");
      if(finite(row?.deviation))value.dataset.polarity=row.deviation>0 ? "positive" : row.deviation<0 ? "negative" : "neutral";
      let position="等待数据";
      if (!loading) position=error ? "数据读取失败" : !finite(row?.deviation) ? "指标缺失" : ![row.ma,row.lower,row.upper].every(finite) || row.ma<=0 ? "通道数据缺失" : row.deviation>row.upper/row.ma-1 ? "高于上轨" : row.deviation<row.lower/row.ma-1 ? "低于下轨" : "通道内";
      add(item,"p",position,"overview-anchor-position");
      const plot=add(item,"div",null,"overview-anchor-ruler");if(row)ruler(plot,row,extent);
      if (!common && !loading) add(item,"p",`数据日 ${date(row?.tradeDate)}${row && dayKey(row.tradeDate)<dayKey(observationDate) ? " · 早于观察日" : ""}`,"overview-anchor-date");
      const source=loading ? "正在读取已发布数据…" : error ? `${error}；可刷新锚数据重试。` : index?.provenance === "LEGACY_UNVERIFIED" ? "全收益指数 · 历史来源待核验" : config.code === "881001.WI" ? "Wind 日历已核验 · 收益口径待确认" : "来源状态待核验";
      add(item,"p",source,"overview-anchor-source");
      if (!loading && !error && row?.quality !== "READY") add(item,"p","指标质量需核验","overview-anchor-warning");
    }
    if(focusedCode)host.querySelector(`[data-code="${focusedCode}"] h3 a`)?.focus({preventScroll:true});
    lastAnchors={results,observationDate};
  }

  let lastAnchors, resizeFrame;
  window.addEventListener("resize",()=>{
    if(resizeFrame)cancelAnimationFrame(resizeFrame);
    resizeFrame=requestAnimationFrame(()=>{if(lastAnchors)paintAnchors(lastAnchors.results,lastAnchors.observationDate);});
  });

  async function loadAnchors() {
    if (!snapshot) return;
    const current=++serial, observationDate=snapshot.observation_date;
    const results=indexes.map(config=>({config,loading:true}));
    $("overview-anchor-retry").disabled=true;
    paintAnchors(results,observationDate);
    await Promise.allSettled(indexes.map(async (config,i)=>{
      let result;
      try {
        const query=new URLSearchParams({index_code:config.code,ma_window:"1250",base_date:"20200101",upper_pct:String(config.upper),lower_pct:String(config.lower)});
        const response=await fetch(`/api/anchor/metrics?${query}`,{cache:"no-cache"});
        const payload=await response.json();
        if(!response.ok)throw new Error(payload.detail || `HTTP ${response.status}`);
        const index=payload.indexes?.[config.code];
        const row=(index?.rows || []).filter(row=>dayKey(row.tradeDate)<=dayKey(observationDate)).sort((a,b)=>dayKey(b.tradeDate).localeCompare(dayKey(a.tradeDate)))[0];
        if(!row)throw new Error("观察日及之前暂无记录");
        result={config,index,row};
      } catch(error) {result={config,error:error.message};}
      if(current!==serial)return;
      results[i]=result;paintAnchors(results,observationDate);
    }));
    if(current===serial)$("overview-anchor-retry").disabled=false;
  }

  $("overview-anchor-retry").addEventListener("click",loadAnchors);
  $("event-period").addEventListener("change",()=>{expanded=false;if(snapshot)renderSignals();});
  document.querySelectorAll("[data-signal-module]").forEach(button=>button.addEventListener("click",()=>{module=button.dataset.signalModule;expanded=false;if(snapshot)renderSignals();}));
  window.OverviewMonitor={render(payload){snapshot=payload;expanded=false;renderCounts();renderSignals();return loadAnchors();}};
})();
