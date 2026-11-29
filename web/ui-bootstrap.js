/* Establish presentation before the first paint; no market data is stored here. */
(() => {
  'use strict';
  const root = document.documentElement;
  root.dataset.uiCohesion = 'true';
  const prismStrategies = ['prism','dividend-hs300','growth-value-300','csi2000-hs300','nonferrous-chemical','banks-exbank-financial','dividend-growth-300','dividend-a-share','dividend-a-hk'];
  const isComparison = /(?:\/web\/?|\/index\.html)$/.test(location.pathname);
  const requested = new URLSearchParams(location.search).get('strategy');
  const initialStrategy = prismStrategies.includes(requested) ? requested : 'dividend-growth';
  const pending = new WeakMap();
  const deferredExports = new Map();
  // Track API reads for legacy controllers that do not publish aria-busy.
  // Return the original response/body values without delaying business requests.
  const reportReads = new Map(), originalFetch = window.fetch.bind(window);
  window.fetch = function(input, options){
    let tracked=false;
    try {
      const url=new URL(input instanceof Request?input.url:input,location.href);
      const method=String(options?.method||(input instanceof Request?input.method:'GET')).toUpperCase();
      tracked=method==='GET'&&url.origin===location.origin&&url.pathname.startsWith('/api/')&&!url.pathname.startsWith('/api/exports');
    } catch(_) {}
    if(!tracked)return originalFetch(input,options);
    const token={},state={reading:false};reportReads.set(token,state);
    const finish=()=>requestAnimationFrame(()=>reportReads.delete(token));
    return originalFetch(input,options).then(response=>{
      for(const name of ['json','text','blob','arrayBuffer','formData']){
        const consume=response[name].bind(response);
        response[name]=function(...args){state.reading=true;return consume(...args).finally(finish);};
      }
      requestAnimationFrame(()=>{if(!state.reading)reportReads.delete(token);});
      return response;
    },error=>{finish();throw error;});
  };
  function isVisible(node) {
    if (!node) return false;
    const disclosure = node.closest('details:not([open])');
    if (disclosure && !disclosure.querySelector(':scope > summary')?.contains(node)) return false;
    return node.checkVisibility ? node.checkVisibility() : node.getClientRects().length > 0;
  }
  try {
    const navigation = JSON.parse(localStorage.getItem('etf-dashboard-navigation') || '{}');
    root.dataset.uiSidebarCollapsed = String(matchMedia('(max-width:700px)').matches || navigation.collapsed === true);
  } catch { root.dataset.uiSidebarCollapsed = String(matchMedia('(max-width:700px)').matches); }

  function setView(strategy) {
    const prism = prismStrategies.includes(strategy);
    root.dataset.dashboardView = prism ? 'prism' : 'etf';
    document.body?.classList.toggle('prism-active', prism);
    document.body?.classList.toggle('etf-comparison-active', !prism);
    const title = document.getElementById('page-title');
    if (title) title.textContent = prism ? '风格轮动三棱镜' : '300红利与300成长轮动';
  }
  function begin(target, {preserve = false, label = '正在读取…'} = {}) {
    if (!target) return () => {};
    pending.get(target)?.finish();
    const token = {};
    const prior = {height:target.style.minHeight, busy:target.getAttribute('aria-busy')};
    const height = target.getBoundingClientRect().height;
    if (height > 0) target.style.minHeight = `${Math.ceil(height)}px`;
    target.classList.add('ui-data-pending');
    target.dataset.uiPreserve = String(preserve);
    target.setAttribute('aria-busy', 'true');
    const overlay = document.createElement('div');
    overlay.className = 'ui-data-loading-overlay';
    overlay.setAttribute('aria-hidden', 'true');
    const text = document.createElement('span');
    text.textContent = label;
    overlay.append(text);
    target.append(overlay);
    function finish() {
      if (pending.get(target)?.token !== token) return;
      overlay.remove();
      target.classList.remove('ui-data-pending');
      delete target.dataset.uiPreserve;
      target.style.minHeight = prior.height;
      if (prior.busy == null) target.removeAttribute('aria-busy');
      else target.setAttribute('aria-busy', prior.busy);
      pending.delete(target);
    }
    pending.set(target, {token, finish});
    return finish;
  }
  function viewLoading(strategy) {
    setView(strategy);
    root.dataset.uiLoading = 'view';
    delete root.dataset.uiLoadError;
    const label = document.querySelector('[data-ui-loading-label]');
    if (label) label.textContent = '正在读取所选看板数据…';
    document.getElementById('dashboard-view-retry')?.setAttribute('hidden', '');
    document.querySelector('.dashboard-content')?.setAttribute('aria-busy', 'true');
  }
  function ready() {
    delete root.dataset.uiLoading;
    delete root.dataset.uiLoadError;
    document.querySelector('.dashboard-content')?.setAttribute('aria-busy', 'false');
  }
  function failed() {
    root.dataset.uiLoadError = 'true';
    const label = document.querySelector('[data-ui-loading-label]');
    if (label) label.textContent = '当前看板暂未加载完成，请重试。';
    document.getElementById('dashboard-view-retry')?.removeAttribute('hidden');
    document.querySelector('.dashboard-content')?.setAttribute('aria-busy', 'false');
  }

// The folded cumulative chart keeps its options and events until it is revealed.
function deferredChart(node, initialize) {
  let instance=null, options=[], zoom=null;
  const events=new Map(), pointerEvents=new Map();
  const visible=()=>isVisible(node)&&node.clientWidth>0&&node.clientHeight>0;
  function materialize(){
    if(instance||!visible())return instance;
    instance=initialize(node);
    for(const [event,handlers] of events)handlers.forEach(handler=>instance.on(event,handler));
    for(const [event,handlers] of pointerEvents)handlers.forEach(handler=>instance.getZr().on(event,handler));
    for(const args of options)instance.setOption(...args);
    options=[];
    if(zoom)instance.dispatchAction(zoom);
    return instance;
  }
  function listen(map,event,handler){if(!map.has(event))map.set(event,new Set());map.get(event).add(handler);}
  function unlisten(map,event,handler){if(handler)map.get(event)?.delete(handler);else map.delete(event);}
  const pointer={
    on(event,handler){listen(pointerEvents,event,handler);instance?.getZr().on(event,handler);},
    off(event,handler){unlisten(pointerEvents,event,handler);instance?.getZr().off(event,handler);}
  };
  deferredExports.set(node, {node, configure(target){
    if(instance)target.setOption(instance.getOption(),true);
    else {for(const args of options)target.setOption(...args);if(zoom)target.dispatchAction(zoom);}
  }});
  return {
    getDom:()=>node,
    getZr:()=>pointer,
    getWidth:()=>materialize()?.getWidth()||0,
    getHeight:()=>materialize()?.getHeight()||0,
    getOption:()=>materialize()?.getOption()||{series:[],dataZoom:[],xAxis:[]},
    setOption(...args){
      if(instance||visible())return materialize().setOption(...args);
      if(args[1]===true||args[1]?.notMerge)options=[];
      options.push(args);
    },
    resize(){materialize()?.resize();},
    clear(){options=[];zoom=null;instance?.clear();},
    on(event,handler){listen(events,event,handler);instance?.on(event,handler);},
    off(event,handler){unlisten(events,event,handler);instance?.off(event,handler);},
    dispatchAction(action){
      if(action.type==='dataZoom')zoom=action;
      if(action.type!=='dataZoom'&&!visible())return;
      materialize()?.dispatchAction(action);
    }
  };
}

  function exportCharts(){
    const result=new Map();
    for(const node of document.querySelectorAll('[_echarts_instance_]')){
      const chart=window.echarts?.getInstanceByDom(node);
      if(chart)result.set(node,{node,option:chart.getOption(),configure(target){target.setOption(chart.getOption(),true);}});
    }
    for(const [node,entry] of deferredExports)if(node.isConnected)result.set(node,entry);
    return [...result.values()];
  }
  window.DashboardUI = {begin, setView, viewLoading, ready, failed, prismStrategies, deferredChart, isVisible, exportCharts, pendingReportRequests:()=>reportReads.size};
  if (isComparison) {
    root.dataset.uiLoading = 'view';
    setView(initialStrategy);
    // Parsing can pause for scripts; do not let the default ETF title paint meanwhile.
    const observer = new MutationObserver(() => {
      if (document.getElementById('page-title')) { setView(initialStrategy); observer.disconnect(); }
    });
    observer.observe(root, {childList:true, subtree:true});
  }
})();
