(function () {
  const $ = id => document.getElementById(id);
  const theme = window.DashboardChartTheme;
  const chartIds = ['industry-main-chart', 'industry-ratio-chart', 'industry-spread-chart', 'industry-rsi-chart'];
  const charts = chartIds.map((id,index) => index===0 ? window.DashboardUI.deferredChart($(id),node=>theme.init(node,{renderer:'svg'})) : theme.init($(id), {renderer:'svg'}));
  charts.forEach((chart,index)=>window.PrismWorkspace.installChartStyle(chart,['cumulative','ratio','spread','rsi'][index]));
  const rangeButtons = [...document.querySelectorAll('[data-industry-range]')];
  const rangeStorageKey = 'industry-rotation-time-range';
  const routeParams = new URLSearchParams(location.search);
  const requestedObservationDate = /^\d{4}-\d{2}-\d{2}$/.test(routeParams.get('observed_date') || '') ? routeParams.get('observed_date') : null;
  const requestedDateKey = requestedObservationDate?.replaceAll('-', '') || null;
  let rangeKey = 'all';
  let payload = null;
  let rows = [];
  let dates = [];
  let returnA = [];
  let returnB = [];
  let requestId = 0;
  let lockedIndex = null;
  let syncing = false;
  let customZoom = null;
  let visibleEnd = 0;
  let visibleStart = 0;
  let baseDate = null;
  let inputRequest = null;
  let loading = false;
  const dataTargets = [...chartIds.map(id => $(id).closest('section')), $('industry-observation'), $('industry-snapshot')];
  function beginData(preserve) {
    const finishes = dataTargets.map(target => window.DashboardUI?.begin(target, {preserve, label: '正在读取三棱镜数据…'}) || (() => {}));
    return () => finishes.forEach(finish => finish());
  }

  const dateLabel = key => String(key).replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3');
  const totalReturnName = name => name.endsWith('全收益') ? name : `${name}全收益`;
  const percent = value => theme.formatPercent(value);
  const number = (value, digits = 3) => value == null ? '—' : Number(value).toFixed(digits);
  const line = (name, data, color, type = 'solid') => ({
    name, type: 'line', data, showSymbol: false, connectNulls: false,
    lineStyle: { width: 2, color, type }, itemStyle: { color }
  });

  async function get(url) {
    const response = await fetch(url, { cache: 'no-store' });
    if (!response.ok) throw Error(`HTTP ${response.status}`);
    return response.json();
  }

  function chartOption(series, percentAxis = false, rsiAxis = false, slider = false) {
    return {
      animation: false,
      tooltip: { trigger: 'axis', showContent: false, confine: true, axisPointer: { type: 'none' } },
      legend: { top: 5, left: 70, type: 'scroll' },
      grid: { left: 64, right: 20, top: 40, bottom: 48 },
      xAxis: {
        type: 'category', data: dates, boundaryGap: false,
        axisPointer: { show: false },
        axisLabel: { color: '#64748b', hideOverlap: true, formatter: value => dateLabel(value).slice(0, 7) }
      },
      yAxis: {
        type: 'value', scale: !rsiAxis, min: rsiAxis ? 0 : undefined, max: rsiAxis ? 100 : undefined,
        axisLabel: { color: '#64748b', formatter: percentAxis ? value => `${(value * 100).toFixed(0)}%` : '{value}' },
        splitLine: { lineStyle: { color: '#e2e8f0' } }
      },
      dataZoom: [
        { type: 'inside', filterMode: 'none', start: 0, end: 100 },
      ],
      series
    };
  }

  function snapshot(index) {
    if (loading || !rows.length) return;
    const safe = Math.max(0, Math.min(rows.length - 1, index));
    const row = rows[safe];
    window.IndustryResearch.update({row,index:safe,dates:dates.map(dateLabel),start:visibleStart,end:visibleEnd,data:payload,returns:[percent(returnA[safe]),percent(returnB[safe])],returnValues:[returnA[safe],returnB[safe]],latestRow:rows.at(-1),baseDate:dateLabel(baseDate),requested:inputRequest});
    $('industry-status').textContent=`数据截至 ${dateLabel(payload.latestTradeDate)} · 观察日 ${dateLabel(row.tradeDate)} · ${payload.name} / 万得全A`;
    syncing=true;
    charts.forEach(chart=>{if(!window.DashboardUI.isVisible(chart.getDom()))return;const thresholds=chart===charts[3]?window.PrismWorkspace.rsiThresholds():[];chart.setOption({series:[{markLine:{silent:true,symbol:'none',label:{show:false},data:[...thresholds,{name:'观察日',xAxis:row.tradeDate,lineStyle:{color:'#2563eb',type:'dashed',width:1}}]}}]});});
    syncing=false;
  }

  function syncZoom(start, end, manual = false) {
    if (!dates.length) return;
    const left = Math.max(0, Math.min(100, Number(start) || 0));
    const right = Math.max(left, Math.min(100, end == null ? 100 : Number(end)));
    const first = Math.round(left * (dates.length - 1) / 100);
    const last = Math.round(right * (dates.length - 1) / 100);
    visibleEnd = last;
    visibleStart = first;
    syncing = true;
    charts.forEach(chart => chart.dispatchAction({ type: 'dataZoom', start: left, end: right }));
    syncing = false;
    updateAxisLabels();
    $('industry-view-range').textContent = `显示区间：${dateLabel(dates[first])} 至 ${dateLabel(dates[last])}`;
    if (lockedIndex != null && (lockedIndex < first || lockedIndex > last)) unlock();
    if (lockedIndex == null) snapshot(visibleEnd);
    else snapshot(lockedIndex);
    if (manual) { rangeKey = 'custom'; customZoom = { start: left, end: right }; }
    rangeButtons.forEach(button => {
      const active = button.dataset.industryRange === rangeKey;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    });
  }

  function setRange(key) {
    if (!dates.length) return;
    rangeKey = key;
    customZoom = null;
    localStorage.setItem(rangeStorageKey, key);
    const months = { '6m': 6, '1y': 12, '3y': 36, '5y': 60 }[key];
    let first = 0;
    if (months) {
      const cutoff = new Date(`${dateLabel(dates.at(-1))}T00:00:00Z`);
      cutoff.setUTCMonth(cutoff.getUTCMonth() - months);
      const target = cutoff.toISOString().slice(0, 10).replaceAll('-', '');
      first = Math.max(0, dates.findIndex(date => date >= target));
    }
    syncZoom(first / (dates.length - 1 || 1) * 100, 100);
  }

  function showTips(index) {
    syncing = true;
    charts.forEach(chart => chart.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: index }));
    syncing = false;
  }

  function hideTips() {
    charts.forEach(chart => chart.dispatchAction({ type: 'hideTip' }));
  }

  function unlock() {
    lockedIndex = null;
    hideTips();
    snapshot(visibleEnd);
  }

  function draw(data) {
    hideTips();
    payload = data;
    rows = data.rows;
    dates = rows.map(row => row.tradeDate);
    const baseRow = rows.find(row => row.values[data.code] > 0 && row.values[data.benchmarkCode] > 0);
    const base = baseRow?.values;
    baseDate=baseRow?.tradeDate;
    if (!base) throw Error('行业与万得全A没有共同交易日');
    const cumulative = (row, code) => row.values[code] > 0 ? row.values[code] / base[code] - 1 : null;
    returnA = rows.map(row => cumulative(row, data.code));
    returnB = rows.map(row => cumulative(row, data.benchmarkCode));
    lockedIndex = null;
    inputRequest=null;
    const pair = `${data.name}（${data.code}） / 万得全A`;
    $('industry-chart-title').textContent = `${pair}累计收益`;
    $('industry-ratio-title').textContent = `${pair}比值及242日布林线`;
    $('industry-spread-title').textContent = `${pair}的40日收益差及242日均线`;
    $('industry-rsi-title').textContent = `${pair}比值 RSI(14) 及242日均线`;
    const latestDate = dateLabel(data.latestTradeDate);
    $('industry-status').textContent = `数据截至 ${latestDate} · ${requestedObservationDate ? `请求观察日 ${requestedObservationDate}` : `观察日 ${latestDate}`} · 拖动图表下方滑块可框选时间窗口`;
    $('industry-basis').textContent = data.basisNote;
    charts[0].setOption(chartOption([
      line(`${totalReturnName(data.name)}累计收益`, returnA, '#2c6bed'),
      line('万得全A累计收益', returnB, '#e67e32')
    ], true, false, true), true);
    charts[1].setOption(chartOption([
      line('相对比值', rows.map(row => row.ratio), '#24766f'),
      line('242日均线', rows.map(row => row.ratioMa242), '#74888c', 'dashed'),
      line('上轨（+2σ）', rows.map(row => row.ratioUpper242), '#94a3b8', 'dotted'),
      line('下轨（−2σ）', rows.map(row => row.ratioLower242), '#94a3b8', 'dotted'),
    ]), true);
    charts[2].setOption(chartOption([
      line('40日收益差', rows.map(row => row.return40Spread), '#263f49'),
      line('242日均线', rows.map(row => row.return40Ma242), '#74888c', 'dashed')
    ], true), true);
    charts[3].setOption(chartOption([
      line('RSI(14)', rows.map(row => row.rsi14), '#263f49'),
      line('RSI 242日均线', rows.map(row => row.rsiMa242), '#74888c', 'dashed'),
      line('RSI 50基准线', rows.map(() => 50), '#94a3b8', 'dashed')
    ], false, true), true);
    charts[2].setOption({yAxis:{name:'百分点',axisLabel:{formatter:v=>(v*100).toFixed(0)},axisPointer:{label:{formatter:p=>`${(Number(p.value)*100).toFixed(2)} pp`}}}});
    charts.forEach((chart,index)=>window.PrismWorkspace.styleChart(chart,['cumulative','ratio','spread','rsi'][index]));
    if (rangeKey === 'custom' && customZoom) syncZoom(customZoom.start, customZoom.end, true);
    else setRange(rangeKey);
  }

  async function select(code) {
    const current = ++requestId;
    const preserve = payload?.code === code;
    const finish = beginData(preserve);
    loading = true;
    if (!preserve) { payload = null; rows = []; dates = []; lockedIndex = null; }
    window.IndustryResearch.select(code);
    document.querySelectorAll('.industry-tab').forEach(button =>
      button.setAttribute('aria-pressed', String(button.dataset.code === code)));
    const tabs = $('industry-tabs');
    const active = [...tabs.querySelectorAll('.industry-tab')].find(button => button.dataset.code === code);
    if (active) {
      const left = active.getBoundingClientRect().left - tabs.getBoundingClientRect().left + tabs.scrollLeft;
      tabs.scrollTo({ left: left - (tabs.clientWidth - active.clientWidth) / 2, behavior: 'smooth' });
    }
    $('industry-status').textContent = '正在读取三棱镜数据…';
    $('industry-status').hidden = false;
    try {
      const data = await get(`/api/industry-rotation/prism?code=${encodeURIComponent(code)}`);
      if (current !== requestId) return;
      loading = false;
      draw(data);
      if (requestedDateKey) {
        let index = dates.findLastIndex(day => day <= requestedDateKey);
        if (index < 0) index = 0;
        if(index<visibleStart||index>visibleEnd)setRange('all');
        lockedIndex = index;
        snapshot(index);
        showTips(index);
        const actualDate = dateLabel(dates[index]);
        $('industry-status').textContent = `数据截至 ${dateLabel(data.latestTradeDate)} · 请求观察日 ${requestedObservationDate} · 实际观察日 ${actualDate}${actualDate === requestedObservationDate ? '' : '（最近可用）'}`;
      }
      routeParams.set('code', code);
      history.replaceState(null, '', `?${routeParams}`);
      $('industry-status').hidden = true;
    } catch (error) {
      if (current === requestId) {
        if (!preserve) {
          charts.forEach(chart => chart.clear());
          $('industry-observation').replaceChildren(); $('industry-snapshot').replaceChildren();
          document.querySelectorAll('.industry-research-value,.pw-chart-meta,.pw-chart-caption .pw-badge,.pw-cumulative-readings').forEach(node => { node.textContent = '—'; });
        }
        $('industry-status').textContent = `数据加载失败：${error.message}`;
      }
    } finally {
      if (current === requestId) loading = false;
      finish();
    }
  }

  charts.forEach(chart => {
    window.PrismWorkspace.bindHover(chart,index=>{
      if(syncing||loading||!rows.length||index<visibleStart||index>visibleEnd)return;
      lockedIndex=null;inputRequest=null;
      snapshot(index);showTips(index);
    });
    chart.getZr().on('click',event=>{if(!rows.length||!chart.containPixel({gridIndex:0},[event.offsetX,event.offsetY]))return;const pixel=chart.convertFromPixel({gridIndex:0},[event.offsetX,event.offsetY]);const i=Math.max(visibleStart,Math.min(visibleEnd,Math.round(pixel[0])));if(!Number.isFinite(i))return;inputRequest=null;lockedIndex=i;snapshot(i);showTips(i);});
    chart.on('datazoom', () => {
      if (syncing || !dates.length) return;
      const zoom = chart.getOption().dataZoom[0];
      syncZoom(zoom.start, zoom.end, true);
    });
    chart.on('updateAxisPointer', event => {
      if (syncing || lockedIndex != null || !dates.length) return;
      const value = event.axesInfo?.find(axis => axis.axisDim === 'x')?.value;
      const index = typeof value === 'number' ? Math.round(value) : dates.indexOf(String(value));
      if (index >= 0 && index < rows.length) {
        snapshot(index);
        showTips(index);
      }
    });
    chart.on('click', event => {
      if (event.dataIndex == null) return;
      lockedIndex = event.dataIndex;
      snapshot(lockedIndex);
      showTips(lockedIndex);
    });
    chart.on('globalout', () => {
      if (lockedIndex == null && rows.length) {
        hideTips();
        snapshot(visibleEnd);
      }
    });
  });
  rangeButtons.forEach(button => button.addEventListener('click', () => setRange(button.dataset.industryRange)));
  $('industry-unlock').addEventListener('click', unlock);
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && lockedIndex != null) unlock(); });
  function updateAxisLabels() {
    if (!rows.length) return;
    const visible = visibleEnd - visibleStart + 1;
    charts.forEach(chart => {
      if (!chart.getOption().xAxis?.length) return;
      const count = Math.max(2, Math.floor((chart.getWidth() - 84) / 100));
      const step = Math.max(1, Math.ceil(visible / count));
      chart.setOption({xAxis:{axisLabel:{hideOverlap:true,
        interval:index => (index-visibleStart) % step === 0,
        formatter:value => dateLabel(value).slice(0, visible <= 260 ? 10 : 7)
      }}});
    });
  }
  const resizeCharts = () => { charts.forEach(chart => chart.resize()); updateAxisLabels(); };
  window.addEventListener('resize', resizeCharts);
  // The sidebar and container layout can change without a window resize event.
  let contentWidth = 0;
  const contentObserver = new ResizeObserver(entries => {
    const width = entries[0].contentRect.width;
    if (Math.abs(width - contentWidth) < 1) return;
    contentWidth = width;
    requestAnimationFrame(resizeCharts);
  });
  contentObserver.observe(document.querySelector('.dashboard-content'));
  window.IndustryResearch.bind({pick:value=>{if(!rows.length)return;inputRequest=typeof value==='string'?value:null;const i=typeof value==='number'?value:dates.findLastIndex(day=>day<=value.replaceAll('-',''));lockedIndex=Math.max(visibleStart,Math.min(visibleEnd,i));snapshot(lockedIndex);showTips(lockedIndex);},reset:()=>{inputRequest=null;if(visibleEnd!==rows.length-1)setRange('all');unlock();},resize:()=>{charts.forEach(chart=>chart.resize());if(rows.length)snapshot(lockedIndex??visibleEnd);}});

  const guideModal = $('industry-guide-modal');
  const guideContent = $('industry-guide-content');
  const guideClose = $('industry-guide-close');
  let guide = null;
  let guideReturnFocus = null;
  const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
  const guideText = value => escapeHtml(value)
    .replaceAll('{{A_NAME}}', escapeHtml(payload ? totalReturnName(payload.name) : '全收益指数'))
    .replaceAll('{{B_NAME}}', '万得全A');
  const guideFormula = item => `<div class="guide-formula"><div class="guide-formula-label">${guideText(item.label)}</div><div>${guideText(item.formula)}</div>${item.note ? `<p class="guide-note">${guideText(item.note)}</p>` : ''}</div>`;
  function guideSection(section) {
    let body = '';
    if (section.type === 'dynamic-pair' || section.type === 'notice') {
      body = `<div class="${section.type === 'notice' ? 'guide-notice' : 'guide-dynamic-pair'}">${guideText(section.text)}</div>`;
    } else if (section.type === 'uses') {
      body = section.items.map(item => `<article class="guide-use"><div class="guide-use-head"><span class="guide-use-number">${guideText(item.number)}</span><span class="guide-use-tag">${guideText(item.tag)}</span><span class="guide-use-title">${guideText(item.title)}</span></div><p>${guideText(item.text)}</p></article>`).join('');
    } else if (section.type === 'steps') {
      body = `<ol>${section.items.map(item => `<li>${guideText(item)}</li>`).join('')}</ol>`;
    } else {
      body = `${(section.paragraphs || []).map(item => `<p>${guideText(item)}</p>`).join('')}${(section.items || section.formulas || []).map(guideFormula).join('')}`;
    }
    return `<section class="guide-section"><h3>${guideText(section.title)}</h3>${body}</section>`;
  }
  async function openGuide() {
    guideReturnFocus = document.activeElement;
    document.querySelector('main').inert = true;
    document.body.classList.add('industry-guide-open');
    guideModal.classList.remove('hidden');
    guideClose.focus();
    guideContent.textContent = '正在加载策略说明…';
    try {
      if (!guide) guide = (await get('strategy-guides.json')).prism;
      guideContent.innerHTML = `${guide.emphasis ? `<p class="guide-emphasis"><strong>${guideText(guide.emphasis)}</strong></p>` : ""}<p class="guide-intro">${guideText(guide.intro)}</p>${guide.sections.map(guideSection).join('')}`;
      if (window.MathJax?.startup?.promise) await window.MathJax.startup.promise;
      if (window.MathJax?.typesetPromise) await window.MathJax.typesetPromise([guideContent]);
    } catch (error) {
      guideContent.textContent = `策略说明加载失败：${error.message}`;
    }
  }
  function closeGuide() {
    guideModal.classList.add('hidden');
    document.body.classList.remove('industry-guide-open');
    document.querySelector('main').inert = false;
    guideReturnFocus?.focus();
    guideReturnFocus = null;
  }
  $('industry-guide-button').addEventListener('click', openGuide);
  guideClose.addEventListener('click', closeGuide);
  guideModal.addEventListener('click', event => { if (event.target.dataset.guideClose === 'true') closeGuide(); });
  document.addEventListener('keydown', event => {
    if (guideModal.classList.contains('hidden')) return;
    if (event.key === 'Escape') { event.preventDefault(); closeGuide(); return; }
    if (event.key !== 'Tab') return;
    const focusable = [...guideModal.querySelectorAll('button:not([disabled]),a[href]')];
    if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable.at(-1).focus(); }
    else if (!event.shiftKey && document.activeElement === focusable.at(-1)) { event.preventDefault(); focusable[0].focus(); }
  });

  const finishInitial = beginData(false);
  get('/api/industry-rotation/catalog').then(data => {
    window.IndustryResearch.setCatalog(data.industries,select);
    const tabs = $('industry-tabs');
    tabs.replaceChildren();
    for (const item of data.industries) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'industry-tab';
      button.dataset.code = item.code;
      button.textContent = `${item.name} · ${item.code}`;
      button.setAttribute('aria-pressed', 'false');
      button.addEventListener('click', () => select(item.code));
      tabs.append(button);
    }
    const requested = new URLSearchParams(location.search).get('code');
    if (data.industries.length) select(data.industries.some(item => item.code === requested) ? requested : data.industries[0].code);
    else $('industry-status').textContent = '行业全收益数据尚未入库。';
  }).catch(error => {
    $('industry-tabs').textContent = '行业列表加载失败';
    $('industry-status').textContent = error.message;
  }).finally(finishInitial);
  window.addEventListener('dashboard-data-updated', () => {
    const code = document.querySelector('.industry-tab[aria-pressed="true"]')?.dataset.code;
    if (code) select(code);
  });
})();
