/* Shared presentation for industry and broad-market prisms. Metrics come from their controllers. */
(() => {
  const create = (tag, parent, text, className) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    parent?.append(node);
    return node;
  };
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  const number = (value, digits = 3) => finite(value) ? value.toFixed(digits) : '—';
  const signed = value => finite(value) ? `${value > 0 ? '+' : ''}${value.toFixed(2)}` : '—';
  const tone = value => !finite(value) || value === 0 ? 'neutral' : value > 0 ? 'rise' : 'safe';
  function badge(parent, text, state = 'neutral') {
    const node = create('span', parent, text, 'pw-badge');
    node.dataset.tone = state;
    return node;
  }

  function picker(parent, label, onSelect, loadReading) {
    const group = create('div', parent, null, 'pw-picker-group');
    const box = create('div', group, null, 'pw-picker');
    const trigger = create('button', box, '正在读取…', 'pw-picker-trigger');
    trigger.type = 'button';
    trigger.setAttribute('aria-label', label);
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-haspopup', 'listbox');
    const panel = create('div', box, null, 'pw-picker-panel');
    panel.hidden = true;
    const search = create('input', panel);
    search.type = 'search';
    search.placeholder = '搜索名称或代码';
    search.setAttribute('aria-label', `搜索${label}`);
    search.setAttribute('role', 'combobox');
    search.setAttribute('aria-autocomplete', 'list');
    search.setAttribute('aria-expanded', 'false');
    const head = create('div', panel, null, 'pw-picker-heading');
    create('span', head, label);
    create('span', head, '最新 40D差 / RSI');
    const list = create('div', panel, null, 'pw-picker-list');
    list.id = `pw-options-${document.querySelectorAll('.pw-picker').length}`;
    list.setAttribute('role', 'listbox');
    list.setAttribute('aria-label', label);
    search.setAttribute('aria-controls', list.id);
    trigger.setAttribute('aria-controls', list.id);
    const foot = create('div', panel, null, 'pw-picker-foot');
    create('span', foot, '↑↓ 切换 · Enter 确认');
    const count = create('span', foot);
    let items = [], selected = '', filtered = [], cursor = -1;
    const readings = new Map();
    const pending = new Set();
    let generation = 0;
    function position() {
      if (panel.hidden) return;
      const anchor = trigger.getBoundingClientRect();
      const rail = innerWidth <= 700 ? 60 : document.querySelector('.strategy-sidebar').getBoundingClientRect().right;
      const width = Math.min(400, innerWidth - rail - 24);
      const left = Math.max(rail + 12, Math.min(anchor.left, innerWidth - width - 12));
      const top = anchor.bottom + 8;
      Object.assign(panel.style, {position:'fixed',left:`${left}px`,right:'auto',top:`${top}px`,width:`${width}px`,maxHeight:`${Math.max(80,innerHeight-top-12)}px`,overflow:'auto'});
      list.style.maxHeight = `${Math.max(50,Math.min(420,innerHeight-top-120))}px`;
    }
    window.addEventListener('resize',position);
    window.addEventListener('scroll',position,true);
    async function loadReadings() {
      if (!loadReading) return;
      const version = generation;
      const queue = items.filter(item => !readings.has(item.value) && !pending.has(item.value));
      queue.forEach(item => pending.add(item.value));
      await Promise.all(Array.from({length: Math.min(3, queue.length)}, async () => {
        while (queue.length && version === generation) {
          const item = queue.shift();
          let reading = null;
          try { reading = await loadReading(item.value); }
          catch (_) { /* Keep the failed reading visibly unavailable. */ }
          if (version !== generation) return;
          readings.set(item.value, reading);
          pending.delete(item.value);
          if (!panel.hidden) render(false);
        }
      }));
    }
    function close(restore = false) {
      panel.hidden = true;
      trigger.setAttribute('aria-expanded', 'false');
      search.setAttribute('aria-expanded', 'false');
      search.removeAttribute('aria-activedescendant');
      if (restore) trigger.focus();
    }
    function choose(value) { close(true); onSelect(value); }
    function render(resetCursor = true) {
      const highlighted = filtered[cursor]?.value;
      const query = search.value.trim().toLowerCase();
      filtered = items.filter(item => `${item.label} ${item.code || item.value}`.toLowerCase().includes(query));
      list.replaceChildren();
      cursor = resetCursor ? -1 : filtered.findIndex(item => item.value === highlighted);
      search.removeAttribute('aria-activedescendant');
      for (const [index, item] of filtered.entries()) {
        const option = create('button', list, null, 'pw-picker-option');
        option.type = 'button';
        option.id = `${list.id}-${index}`;
        option.setAttribute('role', 'option');
        option.setAttribute('aria-selected', String(item.value === selected));
        option.classList.toggle('pw-highlight', cursor === index);
        if (cursor === index) search.setAttribute('aria-activedescendant', option.id);
        const name = create('span', option, item.label);
        if (item.code) create('small', name, ` · ${item.code}`);
        const reading = readings.get(item.value);
        create('small', option, reading ? `${signed(reading.spread == null ? null : reading.spread * 100)} pp / ${number(reading.rsi, 1)}` : pending.has(item.value) ? '读取中…' : readings.has(item.value) ? '暂不可用' : '未载入');
        option.addEventListener('click', () => choose(item.value));
      }
      if (!filtered.length) create('p', list, '没有匹配的指数或组合');
      count.textContent = `${filtered.length} / ${items.length}`;
    }
    trigger.addEventListener('click', () => {
      if (!panel.hidden) return close();
      search.value = '';
      render();
      panel.hidden = false;
      position();
      trigger.setAttribute('aria-expanded', 'true');
      search.setAttribute('aria-expanded', 'true');
      search.focus();
      loadReadings();
    });
    search.addEventListener('input', render);
    search.addEventListener('keydown', event => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (!filtered.length) return;
        if (cursor < 0) cursor = event.key === 'ArrowDown' ? 0 : filtered.length - 1;
        else cursor = (cursor + (event.key === 'ArrowDown' ? 1 : -1) + filtered.length) % filtered.length;
        list.querySelectorAll('[role=option]').forEach((node, index) => node.classList.toggle('pw-highlight', cursor === index));
        const option = list.children[cursor];
        search.setAttribute('aria-activedescendant', option.id);
        option.scrollIntoView({block: 'nearest'});
      }
      if (event.key === 'Enter' && cursor >= 0) { event.preventDefault(); choose(filtered[cursor].value); }
    });
    box.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !panel.hidden) { event.preventDefault(); event.stopPropagation(); close(true); }
    });
    document.addEventListener('pointerdown', event => { if (!box.contains(event.target)) close(); });
    box.addEventListener('focusout', event => { if (!box.contains(event.relatedTarget)) close(); });
    const stepper = create('div', group, null, 'pw-stepper');
    for (const [step, text, title] of [[-1, '‹', '上一项'], [1, '›', '下一项']]) {
      const button = create('button', stepper, text);
      button.type = 'button';
      button.setAttribute('aria-label', title);
      button.title = title;
      button.addEventListener('click', () => {
        if (items.length) onSelect(items[(items.findIndex(item => item.value === selected) + step + items.length) % items.length].value);
      });
    }
    return {
      setItems(next) { items = next; if (!panel.hidden) render(); },
      select(value) {
        selected = value;
        const item = items.find(item => item.value === value);
        trigger.textContent = item ? `${item.label}${item.code ? ` · ${item.code}` : ''}  ⌄` : '请选择';
        trigger.title = trigger.textContent;
        if (!panel.hidden) render(false);
      },
      reading(value, spread, rsi) { readings.set(value, {spread, rsi}); if (!panel.hidden) render(false); },
      invalidate() {
        generation++;
        readings.clear();
        pending.clear();
        if (!panel.hidden) loadReadings();
      }
    };
  }

  function mount({observation, controls, snapshot, slider, toolbar, rows, fold}) {
    const hero = create('section', null, null, 'pw-card pw-hero');
    observation.before(hero);
    hero.append(observation);
    hero.append(controls);
    const band = create('details', hero, null, 'pw-details reading-details');
    create('summary', band, '完整指标', 'pw-details-summary');
    band.append(snapshot);
    hero.append(slider);
    observation.classList.add('pw-observation');
    controls.classList.add('pw-date-controls');
    snapshot.classList.add('pw-snapshot');
    slider.classList.add('pw-slider');
    const sliderDate = create('time', null, '—', 'pw-slider-date');
    slider.querySelector('input').after(sliderDate);
    const charts = create('section', null, null, 'pw-card pw-charts');
    toolbar.before(charts);
    charts.append(toolbar, ...rows);
    toolbar.classList.add('pw-charts-toolbar');
    const captions = rows.map((row,index) => {
      row.classList.add('pw-chart-row');
      const caption = row.firstElementChild;
      caption.classList.add('pw-chart-caption');
      const meta = create('div', caption, '—', 'pw-chart-meta');
      if (index !== 1) meta.classList.add('pw-average-reading');
      const pill = badge(caption, '数据读取中');
      create('span',row,['单位：百分点','相对比值','超买 ≥70 · 超卖 ≤30'][index],'pw-chart-unit');
      return {caption, meta, pill};
    });
    fold.classList.add('pw-card', 'pw-cumulative');
    const cumulativeSummary = create('span', fold.querySelector('summary'), null, 'pw-cumulative-readings');
    function update({row, labels, latestDate, date, baseDate, returns, spread = row.return40Spread}) {
      const value = finite(spread) ? spread : null;
      const rsiTone = !finite(row.rsi14) ? 'neutral' : row.rsi14 >= 70 ? 'rise' : row.rsi14 <= 30 ? 'safe' : tone(value);
      const rsiLabel = !finite(row.rsi14) ? 'RSI待计算' : row.rsi14 >= 70 ? '超买警戒' : row.rsi14 <= 30 ? '超卖关注' : value == null ? '强弱待计算' : value === 0 ? '相对持平' : value > 0 ? '温和偏强' : '温和偏弱';
      const main = observation.firstElementChild;
      const meta = create('div', null, `数据截至 ${latestDate}`, 'pw-hero-meta');
      main.prepend(meta);
      const heading = main.querySelector('h2');
      const headline = create('div', null, null, 'pw-headline');
      heading.before(headline);
      headline.append(heading);
      badge(headline, rsiLabel, rsiTone);
      const difference = observation.lastElementChild;
      difference.dataset.tone = tone(value);
      difference.querySelector('strong').textContent = signed(value == null ? null : value * 100);
      create('small', difference, '近40日相对收益差', 'pw-kpi-label');
      sliderDate.textContent = date;
      const dateState=controls.querySelector('span');
      if(dateState){dateState.classList.add('pw-badge');dateState.dataset.tone=date===latestDate?'safe':'neutral';}
      const readings = [...snapshot.querySelectorAll('strong')];
      [row.returnA, row.returnB, value].forEach((metric, i) => { if (readings[i]) readings[i].dataset.tone = tone(metric); });
      cumulativeSummary.replaceChildren();
      badge(cumulativeSummary, `${labels.a} ${returns[0]}`, tone(row.returnA));
      create('span', cumulativeSummary, 'vs');
      badge(cumulativeSummary, `${labels.b} ${returns[1]}`, tone(row.returnB));
      create('span', cumulativeSummary, `共同基准日 ${baseDate}`, 'pw-cumulative-base');
      fold.querySelector('summary').title = `共同基准日 ${baseDate} · 展开查看累计收益`;
      const [spreadCaption, ratioCaption, rsiCaption] = captions;
      spreadCaption.meta.textContent = `242日均线 ${signed(row.return40Ma242 == null ? null : row.return40Ma242 * 100)} pp`;
      spreadCaption.pill.textContent = !finite(value) || !finite(row.return40Ma242) ? '均线待计算' : value >= row.return40Ma242 ? '高于242日均线' : '低于242日均线';
      spreadCaption.pill.dataset.tone = !finite(value) || !finite(row.return40Ma242) ? 'neutral' : tone(value - row.return40Ma242);
      spreadCaption.caption.querySelector('strong').dataset.tone = tone(value);
      const spreadReading=spreadCaption.caption.querySelector('strong');
      spreadReading.textContent=signed(value==null?null:value*100);
      create('small',spreadReading,' 个百分点','pw-reading-unit');
      ratioCaption.meta.textContent = `通道 ${number(row.ratioLower242)} ~ ${number(row.ratioUpper242)}`;
      let ratioLabel = '通道待计算', ratioTone = 'neutral';
      if ([row.ratio, row.ratioLower242, row.ratioUpper242, row.ratioMa242].every(finite) && row.ratioUpper242 > row.ratioLower242) {
        const position = (row.ratio - row.ratioLower242) / (row.ratioUpper242 - row.ratioLower242);
        ratioLabel = position > 1 ? '突破上轨 (+2σ)' : position < 0 ? '跌破下轨 (−2σ)' : position >= .85 ? '接近上轨' : position <= .15 ? '接近下轨' : row.ratio >= row.ratioMa242 ? '中上轨区间' : '中下轨区间';
        ratioTone = position > 1 ? 'rise' : position >= .85 ? 'warning' : position <= .15 ? 'safe' : 'neutral';
      }
      ratioCaption.pill.textContent = ratioLabel;
      ratioCaption.pill.dataset.tone = ratioTone;
      rsiCaption.meta.textContent = `242日均线 ${number(row.rsiMa242, 1)}`;
      rsiCaption.pill.textContent = !finite(row.rsi14) ? 'RSI待计算' : row.rsi14 >= 70 ? '超买警戒 ≥70' : row.rsi14 <= 30 ? '超卖关注 ≤30' : '中性区间';
      rsiCaption.pill.dataset.tone = finite(row.rsi14) && (row.rsi14 >= 70 || row.rsi14 <= 30) ? rsiTone : 'neutral';
    }
    return {update};
  }

  function rsiThresholds() {
    return [[70,'超买','#dc2626'],[30,'超卖','#0f766e']].map(([value,name,color]) => ({
      name,yAxis:value,
      lineStyle:{color,width:1.2,type:'dotted'},
      label:{show:true,formatter:`${name}${value}`,position:'insideEndTop',color,fontSize:10}
    }));
  }

  function spreadZeroLine(markLine = {}) {
    return {...markLine, silent:true, symbol:'none', data:[
      ...(markLine.data || []).filter(line => line.name !== '0 基准线'),
      {name:'0 基准线', yAxis:0,
        lineStyle:{color:'#b45309', width:2, type:'solid'},
        label:{show:true, formatter:'0 基准线', position:'insideEndTop', color:'#b45309', fontSize:12}}
    ]};
  }

  function installChartStyle(chart, kind) {
    if (chart.__prismPresentationInstalled) return;
    chart.__prismPresentationInstalled = true;
    const setOption = chart.setOption.bind(chart);
    const first = value => Array.isArray(value) ? value[0] || {} : value || {};
    chart.setOption = (option, ...args) => {
      if (kind === 'spread' && option.series?.[0]?.markLine) {
        option = {...option, series:option.series.map((series,index) => index === 0
          ? {...series, markLine:spreadZeroLine(series.markLine)} : series)};
      }
      if (!option.series?.some(series => series.type === 'line' && series.data)) return setOption(option, ...args);
      if (kind === 'rsi' && !option.series.some(series => /50.*基准线/.test(series.name))) {
        option = {...option,series:[...option.series,{name:'RSI 50基准线',type:'line',
          data:option.series[0].data.map(() => 50),showSymbol:false}]};
      }
      const fontFamily = getComputedStyle(chart.getDom()).fontFamily;
      const series = option.series.map((source, index) => {
        if (source.type !== 'line') return source;
        if (kind === 'rsi' && /50.*基准线/.test(source.name)) {
          return {...source, itemStyle:{...source.itemStyle,color:'#b45309'},
            lineStyle:{...source.lineStyle,color:'#b45309',width:2,opacity:1,type:'solid'}};
        }
        const average = source.name.includes('均线'), rail = /轨|基准线/.test(source.name);
        const color = kind === 'cumulative' ? ['#2563eb','#ea580c'][index % 2] : average ? '#2563eb' : rail ? '#7c8da6' : kind === 'ratio' ? '#0d9488' : '#1e293b';
        return {...source, itemStyle:{...source.itemStyle,color}, lineStyle:{...source.lineStyle,color,width:rail?1.4:average?2:2.2,opacity:1,type:average?[8,4]:rail?'dotted':'solid'}};
      });
      if (kind === 'rsi' && series[0]) {
        series[0].markLine = {...series[0].markLine,silent:true,symbol:'none',label:{show:false},data:[...(series[0].markLine?.data || []).filter(line=>line.name!=='超买'&&line.name!=='超卖'),...rsiThresholds()]};
        series[0].markArea = {data:[]};
      }
      if (kind === 'spread' && series[0]) series[0].markLine = spreadZeroLine(series[0].markLine);
      const xAxis = first(option.xAxis), yAxis = first(option.yAxis);
      return setOption({...option,
        tooltip:{...option.tooltip,trigger:'axis',showContent:false,axisPointer:{type:'cross'}},
        textStyle:{...option.textStyle,fontFamily,fontSize:12,color:'#334155'},
        legend:{...first(option.legend),top:0,bottom:null,left:18,type:'scroll',textStyle:{fontFamily,fontSize:12,color:'#475569'},data:series.map(s=>s.name.includes('均线')?{name:s.name,icon:'path://M0 0H8V2H0Z M12 0H20V2H12Z M24 0H32V2H24Z'}:{name:s.name})},
        grid:{...first(option.grid),left:48,right:18,top:38,bottom:30},
        xAxis:{...xAxis,axisPointer:{...xAxis.axisPointer,show:true,label:{show:true,formatter:p=>String(p.value).replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3')}},axisLabel:{...xAxis.axisLabel,fontFamily,fontSize:12,color:'#475569'}},
        yAxis:{...yAxis,name:'',axisLabel:{...yAxis.axisLabel,fontFamily,fontSize:12,color:'#475569'},splitLine:{lineStyle:{color:'#e2e8f0',type:'solid'}}},series
      }, ...args);
    };
  }

  function styleChart(chart, kind) {
    if (chart.__prismPresentationInstalled) return;
    const option = chart.getOption();
    if (!option.series?.length) return;
    const series = option.series.map((series,index) => {
      if (series.type !== 'line') return {name: series.name};
      if (kind === 'rsi' && /50.*基准线/.test(series.name)) {
        return {name:series.name,itemStyle:{color:'#b45309'},
          lineStyle:{color:'#b45309',width:2,opacity:1,type:'solid'}};
      }
      const average = series.name.includes('均线'), rail = /轨|基准线/.test(series.name);
      // Encode role with hue AND stroke pattern, consistently across all prism views.
      // Blue separates the average from black indicators and red/teal RSI thresholds.
      const color=kind==='cumulative'?['#2563eb','#ea580c'][index%2]:average ? '#2563eb' : rail ? '#7c8da6' : kind === 'ratio' ? '#0d9488' : '#1e293b';
      return {name: series.name, itemStyle:{color}, lineStyle: {width: rail ? 1.4 : average ? 2 : 2.2, color, opacity:1, type: average ? [8,4] : rail ? 'dotted' : 'solid'}};
    });
    const legendData = option.series.map(series => series.name.includes('均线')
      ? {name:series.name,icon:'path://M0 0H8V2H0Z M12 0H20V2H12Z M24 0H32V2H24Z'}
      : {name:series.name});
    const fontFamily=getComputedStyle(chart.getDom()).fontFamily;
    chart.setOption({textStyle:{fontFamily,fontSize:12,color:'#334155'},legend: {top: 0, bottom: null, left: 18, type: 'scroll', data:legendData, textStyle: {fontFamily,fontSize: 12, color: '#475569'}}, grid: {left: 48, right: 18, top: 38, bottom: 30}, xAxis: {axisLabel: {fontFamily,fontSize: 12, color: '#475569'}, axisLine: {lineStyle: {color: '#cbd5e1'}}}, yAxis: {name: '', nameTextStyle: {fontSize: 12, color: '#475569'}, axisLabel: {fontFamily,fontSize: 12, color: '#475569'}, splitLine: {lineStyle: {color: '#e2e8f0', type: 'solid'}}}, series});
    if (kind === 'rsi') chart.setOption({series: [{markLine:{silent:true,symbol:'none',label:{show:false},data:[...(option.series[0].markLine?.data||[]).filter(line=>line.name!=='超买'&&line.name!=='超卖'),...rsiThresholds()]},markArea: {data: []}}]});
    if (kind === 'spread') chart.setOption({series:[{markLine:spreadZeroLine(option.series[0].markLine)}]});
  }
  // Only genuine movement inside the plot takes over a selected date. Legend
  // clicks, leaving the chart, and programmatic linked cursors cannot unlock it.
  function bindHover(chart, pick) {
    const zr=chart.getZr();
    if(chart.__prismHoverHandler)zr.off('mousemove',chart.__prismHoverHandler);
    chart.__prismHoverHandler=event=>{
      if(event.event?.buttons || event.event?.pointerType==='touch')return;
      const pixel=[event.offsetX,event.offsetY];
      if(!chart.containPixel({gridIndex:0},pixel))return;
      const value=chart.convertFromPixel({xAxisIndex:0},pixel[0]);
      const index=Math.round(Number(Array.isArray(value)?value[0]:value));
      if(Number.isFinite(index))pick(index);
    };
    zr.on('mousemove',chart.__prismHoverHandler);
  }
  window.PrismWorkspace = {mount, picker, styleChart, installChartStyle, rsiThresholds, bindHover};
})();
