(() => {
  const chart = echarts.init(document.getElementById('chart'));
  const pointChartA = echarts.init(document.getElementById('compare-point-a'));
  const pointChartB = echarts.init(document.getElementById('compare-point-b'));
  const $ = id => document.getElementById(id);
  const RANGE_KEY = 'anchor-history-range';
  const ZOOM_KEY = 'anchor-history-zoom';
  const PARAMETERS_KEY = 'anchor-parameters-v2';
  const activeParameterView = () => document.querySelector('.anchor-view-button.active')?.dataset.view || 'H20903';
  const parameterIds = ['window', 'base', 'upper', 'lower', 'comparison'];
  let savedParameters = {};
  let parametersByView = {};
  const validParameter = (id, value) => {
    if (typeof value !== 'string' || !value) return false;
    const input = $(id);
    if (input.tagName === 'SELECT') return [...input.options].some(option => option.value === value);
    if (id === 'base') {
      const date = new Date(`${value}T00:00:00Z`);
      return /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
    }
    return Number.isFinite(Number(value)) && Number(value) >= Number(input.min) && Number(value) <= Number(input.max) && Number.isInteger(Number(value));
  };
  try {
    const stored = JSON.parse(localStorage.getItem(PARAMETERS_KEY) || '{}');
    for (const view of ['H20903', 'H00922', '881001.WI', 'nikkei225', 'all']) {
      parametersByView[view] = {};
      for (const id of parameterIds) if (validParameter(id, stored?.[view]?.[id])) parametersByView[view][id] = stored[view][id];
    }
    // Old settings had no index identity; migrate them only to the arrival view.
    if (!localStorage.getItem(PARAMETERS_KEY)) {
      const view = new URLSearchParams(location.search).get('index_code') || activeParameterView();
      const legacy = JSON.parse(localStorage.getItem('anchor-parameters-v1') || '{}');
      if (parametersByView[view]) for (const id of parameterIds) if (validParameter(id, legacy?.[id])) parametersByView[view][id] = legacy[id];
      localStorage.setItem(PARAMETERS_KEY, JSON.stringify(parametersByView));
    }
  } catch (_) { /* Keep valid session settings if storage is unavailable. */ }
  const persistParameters = () => {
    parametersByView[activeParameterView()] = {...savedParameters};
    try { localStorage.setItem(PARAMETERS_KEY, JSON.stringify(parametersByView)); } catch (_) { /* Keep this session usable if storage is unavailable. */ }
  };
  const routeParams = new URLSearchParams(location.search);
  const rangeButtons = [...document.querySelectorAll('[data-anchor-range]')];
  const dateLabel = day => `${day.slice(0,4)}-${day.slice(4,6)}-${day.slice(6,8)}`;
  const monthsBefore = (day, months) => {
    const first = new Date(Date.UTC(Number(day.slice(0,4)), Number(day.slice(4,6)) - 1 - months, 1));
    const monthLength = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
    first.setUTCDate(Math.min(Number(day.slice(6,8)), monthLength));
    return first.toISOString().slice(0,10).replaceAll('-','');
  };
  let requestedObservationDate = /^\d{4}-\d{2}-\d{2}$/.test(routeParams.get('observed_date') || '') ? routeParams.get('observed_date') : null;
  const requestedDateKey = requestedObservationDate?.replaceAll('-', '') || null;
  const fmt = value => value == null ? '—' : Number(value).toFixed(2);
  const setStatus = (message, state, summary) => {
    const status = state === 'error' ? 'error' : state === 'loading' ? 'loading' : state === 'stale' ? 'stale' : 'review';
    window.DashboardStatus.render($('status'), {state:status, summary:summary || (message.length > 90 ? `${message.slice(0, 86)}…` : message), detail:message});
  };
  function renderObservation(codes, view, observationDate) {
    const target = $('anchor-observation'); target.replaceChildren();
    for (const code of codes) {
      const item = data.indexes[code];
      const latest = item.rows.at(-1);
      const visibleRows = item.rows.filter(row => row.tradeDate <= observationDate);
      const observation = visibleRows.at(-1);
      const valid = [...visibleRows].reverse().find(row => [row.close, row.ma, row.deviation, row.rsi].every(Number.isFinite));
      const card = document.createElement('section'); card.className = 'anchor-observation-card';
      const heading = document.createElement('div'); heading.className = 'anchor-observation-heading';
      const name = document.createElement('strong'); name.textContent = item.name;
      const date = document.createElement('span'); date.textContent = valid ? `数据截至 ${latest.tradeDate} · 观察日 ${observation?.tradeDate || '无'}` : '暂无完整指标';
      heading.append(name, date); card.append(heading);
      const metrics = document.createElement('div'); metrics.className = 'anchor-observation-metrics';
      for (const [label, value, unit] of [
        ['偏离均线', valid?.deviation == null ? null : valid.deviation * 100, '%'],
        ['RSI90', valid?.rsi, ''],
        ['指数点位', valid?.close, ''],
        [`MA${data.window}`, valid?.ma, '']
      ]) {
        const cell = document.createElement('div');
        const caption = document.createElement('span'); caption.textContent = label;
        const number = document.createElement('strong'); number.textContent = value == null ? '—' : `${fmt(value)}${unit}`;
        cell.append(caption, number); metrics.append(cell);
      }
      card.append(metrics);
      const note = document.createElement('p');
      const requestedNote = requestedObservationDate && observation?.tradeDate !== requestedDateKey
        ? `请求观察日 ${requestedObservationDate}，实际使用最近可用日 ${observation?.tradeDate || '无'}。`
        : '';
      note.textContent = !valid ? '有效指标不足；不展示估算值。' : `${requestedNote}${observation?.tradeDate !== valid.tradeDate ? `观察日 ${observation?.tradeDate || '无'} 无完整指标，以上为最近有效日。` : '观察日指标完整。'} ${code === '881001.WI' ? 'Wind 交易日历已核验；收益口径仍待确认。' : '历史来源待核验。'}`;
      card.append(note); target.append(card);
    }
    target.classList.toggle('anchor-observation-compare', view === 'all');
  }
  const syncCustomDates = () => {
    const custom = $('range').value === 'custom';
    for (const id of ['start', 'end']) $(id).closest('label').hidden = !custom;
  };
  function clearCharts() { chart.clear(); pointChartA.clear(); pointChartB.clear(); }
  const infoDialog = document.getElementById('anchor-chart-info');
  const infoCopy = document.getElementById('anchor-chart-info-copy');
  const guideDialog=document.getElementById('anchor-guide-dialog');
  document.getElementById('anchor-guide-button').addEventListener('click',async()=>{try{const guide=await (await fetch('strategy-guides.json?v=20261121-windalla1')).json();const g=guide.anchor;const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));document.getElementById('anchor-guide-content').innerHTML=`<p>${esc(g.intro)}</p>${g.sections.map(section=>`<section><h3>${esc(section.title)}</h3>${section.type==='table'?`<table><thead><tr>${section.headers.map(x=>`<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${section.rows.map(row=>`<tr>${row.map(x=>`<td>${esc(x)}</td>`).join('')}</tr>`).join('')}</tbody></table>`:section.type==='formulas'?section.items.map(x=>`<div class="anchor-guide-formula"><div class="anchor-guide-formula-label">${esc(x.label)}</div><div>${esc(x.formula)}</div><p>${esc(x.note||'')}</p></div>`).join(''):section.type==='uses'?section.items.map(x=>`<p><b>${esc(x.number)}｜${esc(x.tag)}｜${esc(x.title)}</b><br>${esc(x.text)}</p>`).join(''):section.items?`<ul>${section.items.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:`<p>${esc(section.text)}</p>`}</section>`).join('')}`;guideDialog.showModal();if(window.MathJax?.startup?.promise)await window.MathJax.startup.promise;if(window.MathJax?.typesetPromise)await window.MathJax.typesetPromise([document.getElementById('anchor-guide-content')])}catch(error){document.getElementById('anchor-guide-content').textContent=`策略说明加载失败：${error.message}`;guideDialog.showModal()}});
  const explanations = [
    '指数点位显示所选全收益指数的每日收盘点位。长期均线按上方选择的均线周期计算；上轨和下轨分别是均线加上轨偏离比例、减去下轨偏离比例。它们是观察区间的参考线，不代表估值或买卖建议。',
    '相对均线偏离率 =（指数点位 ÷ 长期均线 − 1）× 100%。正值表示指数高于均线，负值表示低于均线。虚线标出上、下轨对应的偏离阈值。',
    '90日 RSI 根据最近90个交易日的平均上涨幅度和平均下跌幅度计算，用于观察近期涨跌动能。图中的参考线是本策略的观察阈值，不应单独视为买卖信号。'
  ];
  function showChartInfo(index) {
    const windAllA = document.querySelector('.anchor-view-button.active')?.dataset.view === '881001.WI';
    infoCopy.textContent = windAllA && index === 0
      ? '万得全A显示本地 Wind MCP 881001.WI 指数点位，原始响应未自证收益口径。长期均线按所选周期计算；上轨和下轨是可调整的观察范围，不能作为买卖建议。'
      : explanations[index];
    infoDialog.showModal();
  }
  document.querySelectorAll('[data-anchor-help]').forEach(button => button.addEventListener('click', () => showChartInfo(Number(button.dataset.anchorHelp))));
  let data;
  let visibleStart = null;
  let visibleEnd = null;
  let activeLoadId = 0;
  let activeLoadController = null;
  function renderDataTable() {
    const table = $('anchor-table'), head = table.tHead || table.createTHead(), body = table.tBodies[0];
    head.replaceChildren(); body.replaceChildren();
    if (!data?.indexes) return;
    const view = document.querySelector('.anchor-view-button.active')?.dataset.view || 'H20903';
    const codes = view === 'all' ? Object.keys(data.indexes) : [view === 'nikkei225' ? 'NKY225_TEMP' : view];
    if (!codes.every(code => data.indexes[code]?.rows?.length)) return;
    const fields = view === 'all' ? ['close', 'ma', 'deviation', 'rsi'] : ['close', 'ma', 'upper', 'lower', 'deviation', 'rsi'];
    const names = {close:'指数点位', ma:'均线', upper:'上轨', lower:'下轨', deviation:'偏离率（%）', rsi:'RSI90'};
    const header = document.createElement('tr');
    const columnKeys = ['trade-date', ...codes.flatMap(code => fields.map(field => `${code}-${field}`))];
    for (const [index, title] of ['交易日', ...codes.flatMap(code => fields.map(field => `${data.indexes[code].name} ${names[field]}`))].entries()) {
      const th = document.createElement('th'); th.scope = 'col'; th.textContent = title;
      th.dataset.uiColumn = columnKeys[index]; th.dataset.uiType = index === 0 ? 'date' : 'number';
      header.append(th);
    }
    head.append(header);
    const byCode = Object.fromEntries(codes.map(code => [code, new Map(data.indexes[code].rows.map(row => [row.tradeDate, row]))]));
    const fragment = document.createDocumentFragment();
    for (const day of data.indexes[codes[0]].rows.map(row => row.tradeDate).filter(day => day >= visibleStart && day <= visibleEnd)) {
      const tr = document.createElement('tr');
      const values = [day, ...codes.flatMap(code => fields.map(field => {
        const value = byCode[code].get(day)?.[field];
        return value == null ? '—' : fmt(field === 'deviation' ? value * 100 : value);
      }))];
      const rawValues = [day, ...codes.flatMap(code => fields.map(field => byCode[code].get(day)?.[field]))];
      for (const [index, value] of values.entries()) {
        const td = document.createElement('td'); td.textContent = value;
        const raw = rawValues[index]; td.dataset.sortValue = raw == null ? '' : String(index > 0 && fields[(index-1)%fields.length] === 'deviation' ? raw*100 : raw);
        tr.append(td);
      }
      fragment.append(tr);
    }
    body.append(fragment);
  }
  function render() {
    if (!data) return;
    const view = document.querySelector('.anchor-view-button.active')?.dataset.view || 'H20903';
    const single = view !== 'all';
    const viewCode = view === 'nikkei225' ? 'NKY225_TEMP' : view;
    const codes = single ? [viewCode] : Object.keys(data.indexes);
    if (!data.indexes || !codes.length || codes.some(code => !data.indexes[code]?.rows?.length)) {
      clearCharts();
      $('anchor-observation').replaceChildren();
      $('anchor-table').tBodies[0].replaceChildren();
      setStatus(`数据不可用：${data.data_note || '所选视图没有有效数据。'}`, 'error');
      return;
    }
    const rows = data.indexes[codes[0]].rows;
    const dates = rows.map(r => r.tradeDate);
    const series = [];
    for (const code of codes) {
      const item = data.indexes[code];
      if (single) {
        const upperLabel = `均线+${Number(data.upper_pct*100).toFixed(0)}%`;
        const lowerLabel = `均线-${Number(data.lower_pct*100).toFixed(0)}%`;
        for (const [key, name] of [['close','指数点位'],['ma','长期均线'],['upper',upperLabel],['lower',lowerLabel]])
          series.push({name,type:'line',xAxisIndex:0,yAxisIndex:0,showSymbol:false,connectNulls:false,data:item.rows.map(r => r[key])});
        series.push({name:'偏离率',type:'line',xAxisIndex:1,yAxisIndex:1,showSymbol:false,connectNulls:false,data:item.rows.map(r=>r.deviation == null ? null : r.deviation * 100),markLine:{silent:true,symbol:'none',data:[{yAxis:0},{yAxis:data.upper_pct*100},{yAxis:-data.lower_pct*100}]},...(code === '881001.WI' ? {markArea:{silent:true,data:[[{yAxis:0,itemStyle:{color:'rgba(239,68,68,.08)'}},{yAxis:data.upper_pct*100}],[{yAxis:-data.lower_pct*100,itemStyle:{color:'rgba(37,99,235,.08)'}},{yAxis:0}]]}} : {})});
        series.push({name:'90日RSI',type:'line',xAxisIndex:2,yAxisIndex:2,showSymbol:false,connectNulls:false,data:item.rows.map(r=>r.rsi),markLine:{silent:true,symbol:'none',data:[{yAxis:43},{yAxis:57},{yAxis:70}]}});
        const bandColor = getComputedStyle(document.documentElement).getPropertyValue('--anchor-band-fill').trim() || 'rgba(143,179,217,.28)';
        // Independent polygons preserve both actual boundary values and gaps.
        // Stacking the upper line would change its displayed values and tooltip.
        series.push({name:'均线偏离区间',type:'custom',xAxisIndex:0,yAxisIndex:0,
          silent:true,z:0,tooltip:{show:false},
          dimensions:['index','lowerStart','lowerEnd','upperStart','upperEnd'],
          encode:{x:0,y:[1,2,3,4]},
          data:item.rows.slice(0,-1).map((row,i)=>[i,row.lower,item.rows[i+1].lower,row.upper,item.rows[i+1].upper]),
          renderItem(params,api){
            const values=[1,2,3,4].map(i=>api.value(i));
            if(values.some(value=>value==null||!Number.isFinite(value))) return;
            const i=api.value(0);
            const points=[api.coord([i,values[0]]),api.coord([i+1,values[1]]),api.coord([i+1,values[3]]),api.coord([i,values[2]])];
            const clipped=echarts.graphic.clipPointsByRect(points,params.coordSys);
            return clipped.length ? {type:'polygon',shape:{points:clipped},style:{fill:bandColor}} : null;
          }});
      } else {
        const normalized = $('comparison').value === 'normalized';
        series.push({name:item.name + (normalized ? '归一化' : '偏离率'),type:'line',showSymbol:false,connectNulls:false,data:normalized ? data.comparison.rows.map(r=>r.normalized[code]) : item.rows.map(r=>r.deviation == null ? null : r.deviation * 100)});
      }
    }
    const rangeKey = $('range').value;
    let end = rangeKey === 'custom' ? ($('end').value.replaceAll('-','') || dates.at(-1)) : dates.at(-1);
    let start = rangeKey === 'custom' ? ($('start').value.replaceAll('-','') || dates[0]) : dates[0];
    const months = {'6m':6,'1y':12,'3y':36,'5y':60}[rangeKey];
    if (months) start = monthsBefore(end, months);
    if ($('range').value === 'custom' && ! $('start').value && ! $('end').value) {
      try {
        const savedZoom = JSON.parse(localStorage.getItem(ZOOM_KEY) || 'null');
        if (savedZoom?.start && savedZoom?.end && savedZoom.start >= dates[0] && savedZoom.end <= dates[dates.length-1] && savedZoom.start <= savedZoom.end) {
          start = savedZoom.start;
          end = savedZoom.end;
        }
      } catch {}
    }
    const startIndex=dates.findIndex(day=>day>=start);
    let endIndex=dates.length-1;
    while(endIndex>=0 && dates[endIndex]>end) endIndex--;
    if(startIndex<0 || endIndex<startIndex) { clearCharts(); $('anchor-table').tBodies[0].replaceChildren(); setStatus('所选日期范围内没有交易日，请调整起止日期。', 'warning'); return; }
    start=dates[startIndex]; end=dates[endIndex];
    visibleStart = start; visibleEnd = end;
    $('anchor-view-range').textContent = `显示区间：${dateLabel(start)} 至 ${dateLabel(end)}`;
    $('anchor-selected-date').textContent = `当前观察日：${dateLabel(end)}${end === dates.at(-1) ? '（最新）' : '（历史）'}`;
    renderObservation(codes, view, end);
    const pointA=document.getElementById('compare-point-a'),pointB=document.getElementById('compare-point-b');
    pointA.classList.toggle('hidden',single); pointB.classList.toggle('hidden',single);
    document.getElementById('chart').style.height=single?'620px':'440px';
    if (!single) {
      const zoomStart=startIndex/(dates.length-1||1)*100, zoomEnd=endIndex/(dates.length-1||1)*100;
      for (const [chartInstance,code] of [[pointChartA,codes[0]],[pointChartB,codes[1]]]) {
        const item=data.indexes[code];
        chartInstance.setOption({title:{text:`${item.name}：指数点位与${data.window}日均线`,left:75,textStyle:{fontSize:14,fontWeight:600,color:'#172033'}},tooltip:{trigger:'axis'},legend:{top:24,left:75,data:['指数点位',`${data.window}日均线`]},grid:{left:75,right:30,top:65,bottom:48},xAxis:{type:'category',data:dates,axisLabel:{hideOverlap:true}},yAxis:{type:'value',scale:true},dataZoom:[{type:'inside',start:zoomStart,end:zoomEnd},{type:'slider',start:zoomStart,end:zoomEnd,bottom:5}],series:[{name:'指数点位',type:'line',showSymbol:false,data:item.rows.map(r=>r.close)},{name:`${data.window}日均线`,type:'line',showSymbol:false,data:item.rows.map(r=>r.ma)}]},true);
      }
    pointChartA.resize(); pointChartB.resize();
    } else { pointChartA.clear(); pointChartB.clear(); }
    const axisCount = single ? 3 : 1;
    const indices = Array.from({length:axisCount},(_,i)=>i);
    const titles = single ? [
      {text:`指数点位与 MA${data.window}`,left:40,top:0},
      {text:'相对均线偏离率',left:75,top:'43%'},
      {text:'90日 RSI',left:75,top:'72%'}
    ] : [{text:$('comparison').value === 'normalized' ? '双指数归一化全收益对比' : '双指数相对均线偏离率对比',left:75,top:0}];
    titles.forEach(title => { title.textStyle = {fontSize:14,fontWeight:600,color:'#172033'}; });
    const legends = single ? [
      {show:true,top:24,left:75,right:30,type:'scroll',data:['指数点位','长期均线',`均线+${Number(data.upper_pct*100).toFixed(0)}%`,`均线-${Number(data.lower_pct*100).toFixed(0)}%`]},
    ] : [{show:true,top:24,left:75,right:30,type:'scroll',data:series.map(item=>item.name)}];
    const graphic = [];
    chart.resize();
    chart.setOption({title:titles,graphic,tooltip:{trigger:'axis',formatter:params=>{const i=params[0]?.dataIndex;if(i==null)return '';return [dates[i],...codes.map(code=>{const r=data.indexes[code].rows[i];return `${data.indexes[code].name}<br>点位 ${fmt(r.close)} / 均线 ${fmt(r.ma)}<br>上轨 ${fmt(r.upper)} / 下轨 ${fmt(r.lower)}<br>偏离 ${fmt(r.deviation==null?null:r.deviation*100)}% / 90日RSI ${fmt(r.rsi)}<br>质量 ${r.quality}；来源待核验`;})].join('<br>');}},legend:legends,axisPointer:{link:[{xAxisIndex:'all'}]},grid:single?[{left:75,right:30,top:65,height:'32%'},{left:75,right:30,top:'49%',height:'16%'},{left:75,right:30,top:'72%',height:'13%'}]:[{left:75,right:30,top:65,bottom:95}],xAxis:indices.map(i=>({type:'category',gridIndex:i,data:dates,axisLabel:{show:i===axisCount-1}})),yAxis:indices.map(i=>({type:'value',gridIndex:i,scale:true,axisLabel:{formatter:single ? (i===1?'{value}%':'{value}') : ($('comparison').value==='deviation'?'{value}%':'{value}')}})),dataZoom:[{type:'inside',xAxisIndex:indices,startValue:start,endValue:end},{type:'slider',xAxisIndex:indices,startValue:start,endValue:end,bottom:30}],series},true);
    const last = rows[endIndex];
    const latestDataDate = rows.at(-1).tradeDate;
    const visibleRows = rows.slice(0, endIndex + 1);
    const valid = [...visibleRows].reverse().find(row => [row.close, row.ma, row.deviation, row.rsi].every(Number.isFinite));
    const observationSummary = `数据截至 ${latestDataDate} · 观察日 ${last.tradeDate}${last.tradeDate === latestDataDate ? '（最新）' : '（历史）'}`;
    const statusMessage = view === '881001.WI'
      ? `万得全A（Wind MCP 881001.WI）· 已通过交易日历核验，收益口径仍待确认 · 最近交易日 ${last.tradeDate} · 点位 ${fmt(last.close)} / ${data.window}日均线 ${fmt(last.ma)} / 乖离率 ${fmt(last.deviation == null ? null : last.deviation*100)}% / 90日RSI ${fmt(last.rsi)} · 缺失 ${data.indexes[codes[0]].missing_dates.length} 日 · 异常候选 ${data.indexes[codes[0]].anomalies.length} 个`
      : view === 'nikkei225'
      ? `日经225指数点位（价格指数，不是日经全收益指数）· Wind中文名称查询临时数据，代码映射待核验 · 最近交易日 ${last.tradeDate} · 点位 ${fmt(last.close)} / ${data.window}日均线 ${fmt(last.ma)} / 偏离 ${fmt(last.deviation == null ? null : last.deviation*100)}% / 90日RSI ${fmt(last.rsi)} · 异常候选 ${data.indexes[codes[0]].anomalies.length} 个`
      : `快照 ${data.snapshot_id} · 更新 ${data.updated_at} · 最近交易日 ${last.tradeDate} · ${single ? `点位 ${fmt(last.close)} / 均线 ${fmt(last.ma)} / 偏离 ${fmt(last.deviation == null ? null : last.deviation*100)}% / 90日RSI ${fmt(last.rsi)}` : `共同基准日 ${data.comparison.baseDate}`} · 历史来源待核验 · 相对快照参考日历 ${data.calendar_reference} 缺失 ${codes.map(c=>data.indexes[c].missing_dates.length).join(' / ')} 个 · 已阻断 ${codes.map(c=>data.indexes[c].blocked_dates.length).join(' / ')} 个 · 未解决质量记录 ${codes.map(c=>data.indexes[c].open_quality_issues.length).join(' / ')} 个 · 异常候选 ${codes.map(c=>data.indexes[c].anomalies.length).join(' / ')} 个`;
    const contextMessage = requestedObservationDate && last.tradeDate !== requestedDateKey
      ? ` · 请求观察日 ${requestedObservationDate}，实际采用 ${last.tradeDate}` : '';
    setStatus(`${observationSummary}${contextMessage} · ${statusMessage}`, valid && valid.tradeDate !== last.tradeDate ? 'stale' : 'warning', `${observationSummary}${contextMessage} · 最近有效指标日 ${valid?.tradeDate || '无'}`);
    if (!$('anchor-table-region').hidden) renderDataTable();
  }
  async function load() {
    const comparisonView = document.querySelector('.anchor-view-button.active')?.dataset.view === 'all';
    for (const id of ['comparison', 'base']) $(id).closest('label').hidden = !comparisonView;
    document.querySelectorAll('.anchor-view-button').forEach(button => button.setAttribute('aria-pressed', String(button.classList.contains('active'))));
    const loadId = ++activeLoadId;
    activeLoadController?.abort();
    const controller = new AbortController();
    activeLoadController = controller;
    data = null;
    setStatus('正在读取数据…', 'loading');
    try {
      const base = $('base').value.replaceAll('-','');
      const activeView = document.querySelector('.anchor-view-button.active')?.dataset.view || 'H20903';
      const endpointCode = activeView === 'nikkei225' ? 'nikkei225' : activeView;
      const response = await fetch(`/api/anchor/metrics?index_code=${endpointCode}&ma_window=${$('window').value}&base_date=${base}&upper_pct=${Number($('upper').value)/100}&lower_pct=${Number($('lower').value)/100}`, {signal:controller.signal});
      const result = await response.json();
      if (loadId !== activeLoadId) return;
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : '请求参数无效');
      if (!result || typeof result.indexes !== 'object' || result.indexes === null) throw new Error('接口响应缺少指数数据');
      data = result;
      render();
    } catch (error) { if (loadId !== activeLoadId || error.name === 'AbortError') return; data = null; clearCharts(); $('anchor-observation').replaceChildren(); $('anchor-table').tBodies[0].replaceChildren(); setStatus(`数据不可用：${error.message}`, 'error'); }
  }
  const rangeSelect = $('range');
  const applyViewBounds = view => { $('upper').value = savedParameters.upper ?? (view === '881001.WI' ? '25' : '15'); $('lower').value = savedParameters.lower ?? (view === '881001.WI' ? '20' : '15'); };
  const restoreViewParameters = () => {
    savedParameters = {...(parametersByView[activeParameterView()] || {})};
    $('window').value = savedParameters.window ?? '1250';
    $('base').value = savedParameters.base ?? '2020-01-01';
    $('comparison').value = savedParameters.comparison ?? 'deviation';
    applyViewBounds(activeParameterView());
  };
  $('anchor-parameter-reset').addEventListener('click',()=>{ savedParameters = {}; persistParameters(); $('window').value='1250'; applyViewBounds(document.querySelector('.anchor-view-button.active')?.dataset.view); $('base').value='2020-01-01'; $('comparison').value='deviation'; load(); });
  $('anchor-table-toggle').addEventListener('click', event => {
    const region = $('anchor-table-region'); region.hidden = !region.hidden;
    event.currentTarget.setAttribute('aria-expanded', String(!region.hidden));
    event.currentTarget.textContent = region.hidden ? '展开交易日明细' : '收起交易日明细';
    if (!region.hidden) renderDataTable();
  });
  const savedRange = localStorage.getItem(RANGE_KEY);
  if (savedRange && [...rangeSelect.options].some(option => option.value === savedRange)) rangeSelect.value = savedRange;
  const syncRangeButtons = () => rangeButtons.forEach(button => {
    const active = button.dataset.anchorRange === rangeSelect.value;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  const requestedIndexCode = routeParams.get('index_code');
  if (requestedIndexCode && ['H20903', 'H00922', '881001.WI', 'nikkei225', 'all'].includes(requestedIndexCode)) {
    document.querySelectorAll('.anchor-view-button').forEach(button => button.classList.toggle('active', button.dataset.view === requestedIndexCode));
    if (requestedIndexCode === '881001.WI') applyViewBounds(requestedIndexCode);
  }
  if (requestedDateKey) {
    rangeSelect.value = 'custom';
    $('end').value = requestedObservationDate;
  }
  restoreViewParameters();
  syncRangeButtons();
  syncCustomDates();
  for (const button of document.querySelectorAll('.anchor-view-button')) button.addEventListener('click',()=>{const previous=document.querySelector('.anchor-view-button.active')?.dataset.view;document.querySelectorAll('.anchor-view-button').forEach(item=>item.classList.toggle('active',item===button));restoreViewParameters();routeParams.set('index_code',button.dataset.view);history.replaceState(null,'',`?${routeParams}`);load()});
  const clearRequestedObservation = () => { requestedObservationDate = null; routeParams.delete('observed_date'); history.replaceState(null,'',`${location.pathname}${routeParams.size?`?${routeParams}`:''}${location.hash}`); };
  for (const id of ['start','end']) $(id).addEventListener('change',()=>{clearRequestedObservation();render()});
  rangeButtons.forEach(button => button.addEventListener('click', () => {
    clearRequestedObservation();
    rangeSelect.value = button.dataset.anchorRange;
    localStorage.setItem(RANGE_KEY, rangeSelect.value);
    if (rangeSelect.value !== 'custom') localStorage.removeItem(ZOOM_KEY);
    syncRangeButtons(); syncCustomDates(); render();
  }));
  chart.on('datazoom', event => {
    if ($('range').value !== 'custom' || $('start').value || $('end').value) return;
    const zoom = event.batch?.[0] || event;
    const start = String(zoom.startValue ?? '');
    const end = String(zoom.endValue ?? '');
    if (/^\d{8}$/.test(start) && /^\d{8}$/.test(end)) localStorage.setItem(ZOOM_KEY, JSON.stringify({start,end}));
  });
  for (const id of parameterIds) $(id).addEventListener('change',()=>{
    if (!validParameter(id, $(id).value) || !$(id).reportValidity()) return;
    savedParameters[id] = $(id).value;
    persistParameters();
    if (id === 'comparison') render(); else load();
  });
  window.addEventListener('resize',()=>{chart.resize();pointChartA.resize();pointChartB.resize()});
  window.addEventListener('dashboard-data-updated', load);
  load();
})();
