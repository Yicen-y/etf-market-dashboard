(function () {
  const $ = id => document.getElementById(id);
  $('strength-rs-chart').closest('.strength-primary-charts').prepend($('strength-rs-chart').closest('section'));
  const context = document.createElement('details'); context.className = 'rs-context reference-card';
  const contextTitle = document.createElement('summary'); contextTitle.textContent = '数据口径与来源 · ';
  const sourceBadge = document.createElement('span'); sourceBadge.id = 'strength-source-badge'; sourceBadge.textContent = '正在读取…';
  contextTitle.append(sourceBadge);
  const status = document.createElement('p'); status.id = 'strength-status'; status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
  const latestDate = document.createElement('p'); latestDate.id = 'strength-latest-date';
  context.append(contextTitle, latestDate, status);
  const priorContext = document.querySelector('.shell-page-context .subline'); if (priorContext) context.append(priorContext);
  context.append(document.querySelector('.strength-basis')); document.querySelector('.dashboard-content').append(context);
  const chartControls = document.createElement('p');
  chartControls.textContent = '排名柱或矩阵行业可切换观察对象。上下图共享观察日、悬停读数和时间区间，滑块可调整显示范围。';
  context.append(chartControls);
  const score = $('strength-score');
  const rank = $('strength-rank');
  const readingException = document.createElement('p');
  readingException.className = 'reading-exception';
  readingException.id = 'strength-reading-exception';
  readingException.setAttribute('role', 'status');
  readingException.hidden = true;
  score.after(readingException);
  score.setAttribute('aria-describedby', readingException.id);
  rank.setAttribute('aria-describedby', readingException.id);
  function reportError(message) { status.textContent = message; sourceBadge.textContent = message; sourceBadge.dataset.state = 'error'; context.open = true; $('rs-error').textContent = message; $('rs-error').hidden = false; }
  $('strength-unlock').textContent='回到最新';
  const charts = ['strength-price-chart', 'strength-rs-chart'].map(id => window.DashboardChartTheme.init($(id), { renderer: 'svg' }));
  const rankingChart = window.DashboardChartTheme.init($('strength-ranking-chart'), { renderer: 'svg' });
  let boardData = null;
  const views=[['ranking','排名图',$('strength-ranking-chart').closest('section')],['matrix','强弱矩阵',$('rs-matrix').closest('section')],['shifts','名次变化',$('rs-shifts').closest('section')]];
  const board=document.createElement('section');board.className='rs-board reference-card';views[0][2].before(board);
  const boardHeading=document.createElement('div');boardHeading.className='rs-board-heading';
  boardHeading.append($('strength-ranking-title').closest('.panel-heading').firstElementChild);board.append(boardHeading);
  views[0][2].querySelector('.panel-heading').remove();
  views.slice(1).forEach(([, , panel])=>panel.querySelector('h2').remove());
  const tabs=document.createElement('div');tabs.className='rs-board-tabs';tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','全行业观察视图');boardHeading.append(tabs);
  let boardView = 'ranking';
  function updateBoardHeading() {
    const day=boardData?.observationDate;
    $('strength-ranking-title').textContent=`${day ? iso(day)+' ' : ''}${{ranking:'行业 RS 排名',matrix:'全行业强弱矩阵',shifts:'名次变化 · 前20个交易日对比'}[boardView]}`;
    const note = $('strength-ranking-date');
    note.hidden = !boardData || boardData.industries.some(item => item.current.rs != null);
    note.textContent = note.hidden ? '' : '交易日窗口存在缺口，该日暂无可计算排名';
  }
  function setBoard(key,focus=false){boardView=key;views.forEach(([id,,panel])=>{const button=$(`rs-tab-${id}`),active=id===key;panel.hidden=!active;button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1;if(active&&focus)button.focus();});if(boardData)updateBoardHeading();if(key==='ranking')requestAnimationFrame(()=>{rankingChart.resize();});}
  views.forEach(([id,name,panel],index)=>{panel.id=`rs-view-${id}`;panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby',`rs-tab-${id}`);const button=document.createElement('button');button.id=`rs-tab-${id}`;button.type='button';button.textContent=name;button.setAttribute('role','tab');button.setAttribute('aria-controls',panel.id);button.addEventListener('click',()=>setBoard(id));button.addEventListener('keydown',event=>{let next;if(event.key==='ArrowRight')next=(index+1)%views.length;else if(event.key==='ArrowLeft')next=(index+views.length-1)%views.length;else if(event.key==='Home')next=0;else if(event.key==='End')next=views.length-1;if(next!=null){event.preventDefault();setBoard(views[next][0],true);}});tabs.append(button);board.append(panel);});setBoard('ranking');
  const rangeButtons = [...document.querySelectorAll('[data-strength-range]')];
  const routeParams = new URLSearchParams(location.search);
  const rankingSelect = $('strength-ranking-type');
  rankingSelect.value = ['OFFICIAL','CANDIDATE','LEGACY'].includes(routeParams.get('ranking')) ? routeParams.get('ranking') : 'OFFICIAL';
  let requestedObservationDate = /^\d{4}-\d{2}-\d{2}$/.test(routeParams.get('observed_date') || '') ? routeParams.get('observed_date') : null;
  const requestedDateKey = () => requestedObservationDate?.replaceAll('-', '') || null;
  const savedRange = localStorage.getItem('industry-strength-range');
  let rangeKey = ['6m', '1y', '3y', '5y', 'all'].includes(savedRange) ? savedRange : '1y';
  let overview = null;
  let selected = null;
  let dates = [];
  let selectedCode = null;
  let requestId = 0;
  let syncing = false;
  let releaseSync = null;
  let zoom = { start: 0, end: 100 };
  let lockedIndex = null;
  let boardKey = null;
  let tableSerial = 0;
  let tableTimer = null;
  let tableController = null;
  let overviewRequestId = 0;
  let overviewRanking = null, selectedContext = null, loadingOverview = false, loadingSeries = false;
  let finishTables = () => {};
  const seriesCache = new Map();
  const boardCache = new Map();
  const seriesTargets = [document.querySelector('.strength-summary'), document.querySelector('.strength-primary-charts')];
  const boardTargets = views.map(([, , panel]) => panel);
  function beginData(targets, preserve, label) {
    const finishes = targets.map(target => window.DashboardUI?.begin(target, {preserve, label}) || (() => {}));
    return () => finishes.forEach(finish => finish());
  }
  function clearReadings() {
    selected = null; selectedContext = null; dates = []; lockedIndex = null;
    charts.forEach(chart=>chart.clear());
    for (const id of ['strength-name','rs-identity','rs-close','strength-score','strength-rank','strength-components']) $(id).textContent = '—';
    readingException.hidden = true;
    readingException.textContent = '';
    $('rs-error').hidden = true; sourceBadge.textContent = '正在读取…'; sourceBadge.dataset.state = 'loading';
  }
  function viewParams() {
    const params = new URLSearchParams({ranking: rankingSelect.value, revision: overview.revision});
    if (routeParams.has('input_digest')) {
      params.set('input_digest', routeParams.get('input_digest'));
      params.set('observed_date', routeParams.get('observed_date') || '');
    }
    return params;
  }
  function getSeries(code) {
    const params = viewParams(); params.set('code', code);
    const key = params.toString();
    if (!seriesCache.has(key)) {
      const request = get(`/api/industry-strength/series?${params}`);
      seriesCache.set(key, request);
      request.catch(() => { if (seriesCache.get(key) === request) seriesCache.delete(key); });
    }
    return seriesCache.get(key);
  }
  function renderTables(day) {
    const params = viewParams(); params.set('day', iso(day));
    const key = params.toString();
    if (boardKey === key && (tableTimer || tableController)) return;
    boardKey = key;
    const serial = ++tableSerial;
    clearTimeout(tableTimer); tableTimer = null;
    tableController?.abort(); tableController = null;
    finishTables(); finishTables = () => {};
    if (boardCache.has(key)) { renderBoard(boardCache.get(key)); return; }
    const preserve = boardData?.observationDate === day;
    const finish = beginData(boardTargets, preserve, `正在读取 ${iso(day)} 的全行业排名…`);
    finishTables = finish;
    if (!preserve) {
      boardData = null;
      $('rs-matrix').tBodies[0].replaceChildren(); $('rs-shifts').tBodies[0].replaceChildren();
      rankingChart.clear();
    }
    $('rs-shift-context').textContent = `正在读取 ${iso(day)} 的全行业排名…`;
    tableTimer = setTimeout(async () => {
      tableTimer = null;
      const controller = new AbortController(); tableController = controller;
      try {
        const data = await get(`/api/industry-strength/cross-section?${params}`, {signal: controller.signal});
        if (serial !== tableSerial) return;
        boardCache.set(key, data);
        if (boardCache.size > 60) boardCache.delete(boardCache.keys().next().value);
        renderBoard(data);
      } catch (error) {
        if (serial === tableSerial && error.name !== 'AbortError') {
          $('rs-shift-context').textContent = `排名明细读取失败：${error.message}`;
          reportError(`排名明细读取失败：${error.message}`);
        }
      } finally {
        finish();
        if (serial === tableSerial) { tableController = null; finishTables = () => {}; }
      }
    }, 75);
  }
  function renderBoard(data) {
    boardData = data;
    $('rs-shift-context').textContent = `观察日 ${iso(data.observationDate)} · 前期 ${data.previousDate ? iso(data.previousDate) : '不足20个交易日'}`;
    for (const [id, shift] of [['rs-matrix', false], ['rs-shifts', true]]) {
      const body = $(id).tBodies[0]; body.replaceChildren();
      for (const item of data.industries) {
        const row = item.current, old = item.previous;
        const tr = body.insertRow(); tr.dataset.code = item.code;
        tr.classList.toggle('rs-selected', item.code === selectedCode);
        const delta = old.rank != null && row.rank != null ? old.rank - row.rank : null;
        const values = shift
          ? [item.name, old.rank ?? '—', row.rank ?? '—', delta == null ? '—' : delta > 0 ? `↑${delta}` : delta < 0 ? `↓${-delta}` : '持平', fmt(row.rs), fmt(row.close, 2)]
          : [row.rank ?? '—', item.name, fmt(row.rs20), fmt(row.rs40), fmt(row.rs60), fmt(row.rs), fmt(row.close, 2)];
        values.forEach((value, index) => {
          const cell = tr.insertCell(); cell.textContent = value;
          if (!shift && index >= 2 && index <= 5) {
            const score = row[['rs20','rs40','rs60','rs'][index - 2]];
            if (score != null) { cell.style.background = score >= 85 ? '#2563eb' : score >= 65 ? '#93c5fd' : score >= 45 ? '#dbeafe' : '#f8fafc'; cell.style.color = score >= 85 ? '#fff' : '#0f172a'; }
          }
        });
        const cell = tr.cells[shift ? 0 : 1], button = document.createElement('button');
        button.type = 'button'; button.textContent = item.name;
        button.addEventListener('click', () => select(item.code)); cell.replaceChildren(button);
      }
    }
    renderRanking(data);
  }
  const updateButton = $('strength-update');
  const updateStatus = $('strength-update-status');
  let updateJob = sessionStorage.getItem('strength-update-job');
  let updatePoll;

  const iso = key => String(key).replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3');
  const fmt = (value, digits = 1) => value == null ? '—' : Number(value).toFixed(digits);
  async function get(url, options = {}) {
    const response = await fetch(url, { cache: 'no-store', ...options });
    if (!response.ok) {
      const body=await response.json().catch(()=>({}));
      throw Error(body.detail||`HTTP ${response.status}`);
    }
    return response.json();
  }
  function showUpdate(message, state = 'running') {
    updateStatus.classList.remove('hidden');
    updateStatus.dataset.state = state;
    updateStatus.textContent = message;
  }
  async function reloadStrength() {
    const current = ++overviewRequestId, ranking = rankingSelect.value;
    const preserve = overviewRanking === ranking && !!selected?.rows?.length;
    const finish = beginData([...seriesTargets, ...boardTargets], preserve, '正在读取行业强弱历史…');
    loadingOverview = true; loadingSeries = false;
    requestId++; tableSerial++; clearTimeout(tableTimer); tableTimer = null;
    tableController?.abort(); tableController = null; boardKey = null; finishTables(); finishTables = () => {};
    if (!preserve) {
      clearReadings(); boardData = null; rankingChart.clear();
      $('rs-matrix').tBodies[0].replaceChildren(); $('rs-shifts').tBodies[0].replaceChildren();
    }
    boardCache.clear(); seriesCache.clear();
    try {
      const data = await get(`/api/industry-strength/overview?ranking=${ranking}&include_history=false`);
      if (current !== overviewRequestId) return;
      overview = data; overviewRanking = ranking; loadingOverview = false;
      await renderOverview();
    } catch (error) {
      if (current === overviewRequestId) throw error;
    } finally {
      if (current === overviewRequestId) loadingOverview = false;
      finish();
    }
  }
  async function pollUpdate() {
    if (!updateJob) return;
    try {
      const job = await get(`/api/jobs/${encodeURIComponent(updateJob)}/details`);
      const done = ['SUCCEEDED', 'PARTIAL', 'FAILED'].includes(job.state);
      updateButton.disabled = !done;
      if (!done) {
        showUpdate(`正在增量更新申万行业及 RS · ${job.stage || '准备中'}。研究专题数据请在对应研究页刷新。`);
        updatePoll = setTimeout(pollUpdate, 2500);
        return;
      }
      const datasets = job.datasets || [];
      const sw = datasets.filter(row => row.dataset_id?.startsWith('sw2021:'));
      const swIncomplete = sw.filter(row => !['PUBLISHED', 'NO_NEW_ROWS'].includes(row.state));
      const rs = datasets.find(row => row.dataset_id === 'industry_strength');
      const rsResult = rs?.state === 'PUBLISHED' ? `RS 已更新 ${rs.records_added ?? 0} 条`
        : rs?.state === 'NO_NEW_ROWS' ? 'RS 无新增数据'
        : `RS 未完成${rs?.reason_code ? `（${rs.reason_code}）` : ''}`;
      const warning = job.state !== 'SUCCEEDED' || sw.length !== 31 || swIncomplete.length > 0 ||
        !rs || !['PUBLISHED', 'NO_NEW_ROWS'].includes(rs.state);
      const message = `更新任务${warning ? '部分未完成' : '完成'}：申万行业 ${sw.length - swIncomplete.length}/${sw.length} 项完成；${rsResult}。研究专题数据请在对应研究页刷新。`;
      showUpdate(message, warning ? 'warning' : 'ready');
      sessionStorage.removeItem('strength-update-job');
      updateJob = null;
      try { await reloadStrength(); }
      catch (error) { showUpdate(`${message} 看板重载失败：${error.message}`, 'warning'); }
    } catch (error) {
      updateButton.disabled = false;
      showUpdate(`更新状态读取失败：${error.message}。请到数据中心查看任务。`, 'error');
    }
  }
  async function startUpdate() {
    updateButton.disabled = true;
    showUpdate('正在创建一键增量更新任务…');
    try {
      const response = await fetch('/api/jobs/overview-update?scope=strength', { method: 'POST', cache: 'no-store' });
      const payload = await response.json();
      if (!response.ok) throw Error(payload.detail || `HTTP ${response.status}`);
      updateJob = payload.job_id;
      sessionStorage.setItem('strength-update-job', updateJob);
      clearTimeout(updatePoll);
      await pollUpdate();
    } catch (error) {
      updateButton.disabled = false;
      showUpdate(`无法启动更新：${error.message}`, 'error');
    }
  }
  function baseOption(series, min, max, legend = false, slider = false) {
    return {
      animation: false,
      tooltip: { trigger: 'axis', confine: true, axisPointer: { type: 'line', snap: true }, valueFormatter: value => fmt(value, 2) },
      legend: { show: false },
      grid: { left: window.innerWidth < 700 ? 44 : 52, right: window.innerWidth < 700 ? 42 : 64, top: 20, bottom: slider ? 58 : 32 },
      xAxis: { type: 'category', boundaryGap: false, data: dates,
        axisPointer: { show: true, type: 'line', snap: true },
        axisLabel: { color: '#64748b', fontSize:12, hideOverlap: true, formatter: value => iso(value).slice(0, 7) } },
      yAxis: { type: 'value', min, max, scale: min == null,
        axisLabel: { color: '#64748b', fontSize:12 }, splitLine: { lineStyle: { color: '#e8edf4', type:'dashed' } } },
      dataZoom: [
        { type: 'inside', filterMode: 'none', start: zoom.start, end: zoom.end },
        ...(slider ? [{ type: 'slider', filterMode: 'none', start: zoom.start, end: zoom.end, bottom: 8, height: 20 }] : [])
      ],
      series
    };
  }
  const line = (name, data, color, width = 2, opacity = 1) => ({
    name, type: 'line', data, showSymbol: false, connectNulls: false, silent: false,
    lineStyle: { color, width, opacity }, itemStyle: { color }, z: width > 2 ? 10 : 2
  });
  function currentIndex() { return Math.max(0, Math.min(dates.length - 1, Math.round(zoom.end * (dates.length - 1) / 100))); }
  function renderRanking(data) {
    if (!data) return;
    const day = data.observationDate;
    const ranked = data.industries.map(item => ({...item, score: item.current.rs}))
      .filter(item => item.score != null)
      .sort((a, b) => b.score - a.score || a.code.localeCompare(b.code));
    const labels = ranked.map(item => `${String(ranked.findIndex(other=>other.score===item.score)+1).padStart(2,'0')}  ${item.name}`);
    rankingChart.setOption({
      animation: false,
      tooltip: { trigger: 'item', confine: true, formatter: item => `${iso(day)}<br>${item.name}：${fmt(item.value)} 分` },
      grid: { left: window.innerWidth < 700 ? 98 : 126, right: 62, top: 12, bottom: 35 },
      xAxis: { type: 'value', min: 0, max: 100, axisLabel: { color: '#64748b' }, splitLine: { lineStyle: { color: '#e2e8f0' } } },
      yAxis: { type: 'category', inverse: true, data: labels, axisTick: { show: false },
        axisLabel: { color: '#334155', fontSize: window.innerWidth < 700 ? 11 : 12 } },
      series: [{ type: 'bar', name: 'RS', barMaxWidth: 18,
        data: ranked.map(item => ({ value: item.score, code: item.code,
          itemStyle: { color: item.code === selectedCode ? '#2563eb' : item.score >= 90 ? '#93c5fd' : '#cbd5e1', borderRadius:[0,3,3,0] } })),
        label: { show: true, position: 'right', formatter: item => fmt(item.value), color: '#334155', fontSize: 11 },
        markLine: { silent: true, symbol: 'none', label: { show: true, position: 'end', fontSize: 11, formatter: params => params.value===10?'低位 10':'关注 90' },
          lineStyle: { type: 'dashed', width: 1 }, data: [{ xAxis: 10, lineStyle:{color:'#69bfb6'},label:{color:'#0d9488'} }, { xAxis: 90, lineStyle:{color:'#ef8b85'},label:{color:'#d93025'} }] } }]
    }, true);
    updateBoardHeading();
  }
  function updateObservation(index) {
    if (loadingOverview || loadingSeries || !selected?.rows?.length) return;
    const row = selected.rows[Math.max(0, Math.min(selected.rows.length - 1, index))];
    $('rs-error').hidden = true;
    const actualDate = iso(row.tradeDate);
    const dateContext = requestedObservationDate
      ? `总览请求 ${requestedObservationDate} · 实际观察 ${actualDate}${requestedObservationDate === actualDate ? '' : '（最近可用）'}`
      : `观察日 ${actualDate} · ${actualDate === iso(overview?.latestTradeDate) ? '最新' : '历史'}`;
    $('strength-observation-date').textContent = `${dateContext} · ${lockedIndex == null ? '未锁定' : '已锁定'}`;
    $('strength-date-input').value = iso(row.tradeDate);
    $('strength-unlock').classList.remove('hidden');
    $('strength-name').textContent = selected.name;
    $('rs-industry-select').value=selectedCode;
    $('rs-identity').textContent=`${selectedCode} · ${actualDate}`;
    $('rs-close').textContent=fmt(row.close,2);
    syncing=true;charts.forEach(chart=>chart.setOption({series:[{markLine:{silent:true,symbol:'none',label:{formatter:'{b}',fontSize:11,color:'#64748b',position:'end'},data:[...(chart===charts[1]?[{yAxis:90,name:'关注 90',lineStyle:{color:'#ef8b85',type:'dashed'},label:{color:'#d93025'}},{yAxis:50,name:'中线 50',lineStyle:{color:'#a8b8cd',type:'dashed'}},{yAxis:10,name:'低位 10',lineStyle:{color:'#69bfb6',type:'dashed'},label:{color:'#0d9488'}}]:[]),{xAxis:row.tradeDate,label:{show:false},lineStyle:{color:'#8b9cad',type:'dashed'}}]}}]}));syncing=false;
    renderTables(row.tradeDate);
    score.textContent = fmt(row.rs);
    rank.textContent = `${row.rank == null ? '—' : row.rank} / 31`;
    const missingReading = row.rs == null || row.rank == null;
    const reason = row.sourceStatus === 'INCOMPLETE' ? '交易日窗口存在缺口' : '所选排名缺少当日结果';
    readingException.textContent = missingReading ? `当日 RS 不可用 · ${reason}` : '';
    readingException.hidden = !missingReading;
    $('strength-components').replaceChildren();[row.rs20,row.rs40,row.rs60].forEach((value,i)=>{const part=document.createElement('span');part.textContent=fmt(value);part.dataset.period=`${[20,40,60][i]}D`;part.setAttribute('aria-label',`${[20,40,60][i]}日 ${fmt(value)}`);$('strength-components').append(part);});
    const source = row.sourceStatus === 'INCOMPLETE' ? '该日行业 RS 因交易日窗口缺口不可计算'
      : row.sourceStatus === 'WIND_ONLY_INPUT' ? '所选行业的计算输入含 Wind 单源补齐数据'
      : row.sourceStatus === 'UNVERIFIED_INPUT' ? '所选行业的计算输入含未完成双源核验数据'
      : row.sourceStatus === 'MANUAL_INPUT' ? '所选行业的计算输入含人工批准数据' : '计算输入已双源核验';
    const missing = overview.uncomputableDates?.length || 0;
    const rankingLabel=rankingSelect.selectedOptions[0].textContent;
    const verification=row.verificationStatus?` · 核验 ${row.verificationStatus}`:'';
    sourceBadge.textContent=`${rankingLabel} · ${source}`;sourceBadge.dataset.state='ready';
    $('strength-status').textContent = `${rankingLabel} · 数据日 ${iso(overview?.latestTradeDate)} · ${dateContext} · ${source}${verification}${row.classificationStatus && row.classificationStatus !== 'SW2021_PERIOD' ? ' · 申万2021分类回溯区间' : ''}${missing ? ` · ${missing} 个交易日因窗口缺口不可计算` : ''}${overview.sourceOnlyDates?.length ? ' · 交易日历待同步' : ''}`;
  }
  function applyZoom(start, end, manual = false) {
    if (!dates.length) return;
    zoom = { start: Math.max(0, Math.min(100, Number(start))), end: Math.max(0, Math.min(100, Number(end))) };
    if (zoom.end < zoom.start) zoom.end = zoom.start;
    if (releaseSync) clearTimeout(releaseSync);
    syncing = true;
    charts.forEach(chart => chart.dispatchAction({ type: 'dataZoom', start: zoom.start, end: zoom.end }));
    releaseSync = setTimeout(() => { syncing = false; releaseSync = null; }, 50);
    const first = Math.round(zoom.start * (dates.length - 1) / 100);
    const last = currentIndex();
    if (lockedIndex != null && (lockedIndex < first || lockedIndex > last)) lockedIndex = null;
    $('strength-view-range').textContent = `显示区间：${iso(dates[first])} 至 ${iso(dates[last])}`;
    if (manual) rangeKey = 'custom';
    rangeButtons.forEach(button => {
      const active = button.dataset.strengthRange === rangeKey;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    });
    updateObservation(lockedIndex ?? last);
  }
  function setRange(key) {
    if (!dates.length) return;
    rangeKey = key;
    localStorage.setItem('industry-strength-range', key);
    if (key === 'all') { applyZoom(0, 100); return; }
    const last = new Date(iso(dates.at(-1)) + 'T00:00:00Z');
    if (key === '6m') last.setUTCMonth(last.getUTCMonth() - 6);
    else last.setUTCFullYear(last.getUTCFullYear() - Number(key.slice(0, -1)));
    const startDate = last.toISOString().slice(0, 10);
    let index = dates.findIndex(day => day >= startDate);
    if (index < 0) index = 0;
    applyZoom(index * 100 / (dates.length - 1 || 1), 100);
  }
  function focusDate(index, fromContext = false) {
    if (!dates.length) return;
    const width = Math.max(1, Math.round((zoom.end - zoom.start) * (dates.length - 1) / 100));
    lockedIndex = index;
    if (!fromContext) {
      requestedObservationDate = iso(dates[index]);
      routeParams.set('observed_date', requestedObservationDate);
      routeParams.delete('input_digest');
      history.replaceState(null, '', `?${routeParams}`);
    }
    if (index < Math.round(zoom.start * (dates.length - 1) / 100) || index > currentIndex()) {
      applyZoom(Math.max(0, index - width) * 100 / (dates.length - 1), index * 100 / (dates.length - 1), true);
    }
    updateObservation(index);
    charts.forEach(chart => chart.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: index }));
  }
  function unlock() {
    lockedIndex = null;
    requestedObservationDate=null;routeParams.delete('observed_date');routeParams.delete('input_digest');history.replaceState(null,'',`?${routeParams}`);
    setRange(rangeKey === 'custom' ? '1y' : rangeKey);
    charts.forEach(chart => chart.dispatchAction({ type: 'hideTip' }));
  }
  function draw() {
    if (!selected?.rows?.length || !overview) return;
    dates = selected.rows.map(row => row.tradeDate);
    const prices = selected.rows.map(row => row.close);
    const rs = selected.rows.map(row => row.rs);
    const priceOption = baseOption([line(`${selected.name}指数点位`, prices, '#475569', 2)], null, null, false, true);
    const rsOption = baseOption([
      line('综合 RS', rs, '#2563eb', 2)
    ], 0, 100, true);
    rsOption.tooltip.valueFormatter = value => fmt(value);
    rsOption.series.slice(1).forEach(item => { item.lineStyle.type = 'dashed'; item.silent = true; item.symbol = 'none'; });
    charts[0].setOption(priceOption, true);
    charts[1].setOption(rsOption, true);

    $('strength-price-title').textContent = `${selected.name}（${selectedCode}）指数收盘点位`;
    $('strength-rs-title').textContent = `${selected.name}（${selectedCode}）行业 RS 指标`;
    $('strength-date-input').min = iso(dates[0]);
    $('strength-date-input').max = iso(dates.at(-1));
    setRange(rangeKey === 'custom' ? '1y' : rangeKey);
  }
  async function select(code) {
    if (loadingOverview || !overview || overviewRanking !== rankingSelect.value) return;
    const current = ++requestId;
    const context = `${viewParams()}&code=${encodeURIComponent(code)}`;
    const preserve = selectedContext === context && !!selected?.rows?.length;
    const finish = beginData(seriesTargets, preserve, '正在读取行业强弱历史…');
    loadingSeries = true;
    const priorDate=$('strength-date-input').value,priorZoom={...zoom},priorRange=rangeKey;
    if(priorDate)requestedObservationDate=priorDate;
    if (!preserve) clearReadings();
    selectedCode = code;
    $('rs-industry-select').value = code;
    $('strength-status').textContent = '正在读取行业强弱历史…';
    try {
      const result = await getSeries(code);
      if (current !== requestId) return;
      const contextIndex=requestedObservationDate?result.rows.findIndex(row=>iso(row.tradeDate)===requestedObservationDate):null;
      if(contextIndex===-1)throw Error(`请求日 ${requestedObservationDate} 的${rankingSelect.selectedOptions[0].textContent}暂无记录`);
      selected = result;
      selectedContext = context; loadingSeries = false;
      draw();
      if(priorRange==='custom'){rangeKey='custom';applyZoom(priorZoom.start,priorZoom.end,true);}
      routeParams.set('code', code);
      routeParams.set('ranking', rankingSelect.value);
      history.replaceState(null, '', `?${routeParams}`);
      const dateKey = requestedDateKey();
      if (dateKey) {
        const index = dates.findIndex(day => iso(day) === requestedObservationDate);
        if (index < 0) throw Error(`请求日 ${requestedObservationDate} 的${rankingSelect.selectedOptions[0].textContent}暂无记录`);
        focusDate(index, true);
      }
    } catch (error) {
      if (current === requestId) reportError(`数据加载失败：${error.message}`);
    } finally {
      if (current === requestId) loadingSeries = false;
      finish();
    }
  }
  function renderOverview() {
    const latest = overview.latestTradeDate;
    const expected = overview.latestExpectedTradeDate;
    $('strength-latest-date').textContent = latest
      ? `RS 截至 ${iso(latest)}${expected && expected > latest ? ` · 最新交易日 ${iso(expected)} 不可计算` : ''}`
      : expected ? `截至 ${iso(expected)} 暂无可计算 RS` : '暂无数据';
    seriesCache.clear();$('rs-industry-select').replaceChildren();overview.industries.forEach(item=>{const option=document.createElement('option');option.value=item.code;option.textContent=`${item.name} · ${item.code}`;$('rs-industry-select').append(option);});
    if (!overview.industries.length) { charts.forEach(chart=>chart.clear()); reportError(overview.qualityStatus === 'INCOMPLETE' ? '交易日窗口存在缺口，暂不能计算行业 RS。' : '当前排名暂无数据，请切换排名类型或在数据中心检查来源。'); return; }
    const requested = routeParams.get('code');
    return select(overview.industries.some(item => item.code === requested) ? requested : overview.industries[0].code);
  }
  charts.forEach(chart => {
    chart.on('updateAxisPointer', event => {
      if (syncing || !dates.length || !event.axesInfo?.length) return;
      const index = event.axesInfo[0].value;
      if (!Number.isInteger(index)) return;
      syncing = true;
      charts.filter(other=>other!==chart).forEach(other=>other.dispatchAction({type:'showTip',seriesIndex:0,dataIndex:index}));
      syncing = false;
    });
    chart.getZr().on('click',event=>{if(!dates.length||!chart.containPixel({gridIndex:0},[event.offsetX,event.offsetY]))return;const point=chart.convertFromPixel({gridIndex:0},[event.offsetX,event.offsetY]);const i=Math.max(0,Math.min(dates.length-1,Math.round(point[0])));if(Number.isFinite(i))focusDate(i);});
    chart.on('datazoom', () => {
      if (syncing || !dates.length) return;
      const state = chart.getOption().dataZoom[0];
      applyZoom(state.start, state.end, true);
    });
    chart.getZr().on('globalout', () => { charts.forEach(other=>other.dispatchAction({type:'hideTip'})); });
  });
  rankingChart.on('click', event => {
    if (!event.data?.code) return;
    select(event.data.code);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
  rangeButtons.forEach(button => button.addEventListener('click', () => setRange(button.dataset.strengthRange)));
  $('strength-date-input').addEventListener('change', event => {
    if (!dates.length || !event.target.value) return;
    let index = dates.findIndex(day => day >= event.target.value);
    if (index < 0) index = dates.length - 1;
    if (index > 0 && dates[index] !== event.target.value) index--;
    focusDate(index);
  });
  $('strength-unlock').addEventListener('click', unlock);
  $('rs-industry-select').addEventListener('change',event=>select(event.target.value));
  rankingSelect.addEventListener('change',()=>{
    requestId++;tableSerial++;seriesCache.clear();
    routeParams.set('ranking',rankingSelect.value);routeParams.delete('input_digest');
    history.replaceState(null,'',`?${routeParams}`);
    reloadStrength().catch(error=>{reportError(`数据加载失败：${error.message}`);});
  });
  updateButton.addEventListener('click', startUpdate);
  document.addEventListener('keydown', event => { if (event.key === 'Escape' && lockedIndex != null) unlock(); });
  window.addEventListener('resize', () => { charts.forEach(chart => chart.resize()); rankingChart.resize(); if (boardData) renderRanking(boardData); });
  const resizeCharts = new ResizeObserver(() => { charts.forEach(chart=>chart.resize()); if (!views[0][2].hidden) rankingChart.resize(); });
  resizeCharts.observe(document.querySelector('.strength-primary-charts')); resizeCharts.observe(board);
  reloadStrength()
    .catch(error => { reportError(`数据加载失败：${error.message}`); });
  if (updateJob) pollUpdate();
})();
