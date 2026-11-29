/* Freeze the selected view into an inert, self-contained report. Never opens live details. */
(() => {
  'use strict';
  const EXCLUDE='script,style,link,iframe,object,embed,dialog,nav,.reading-more,[data-ui-menu],.ui-records,.ui-table-tools,.ui-data-tools,.ui-column-menu,.ui-table-pagination,.ui-data-loading-overlay,.ui-view-placeholder,.shell-sidebar-toggle,.mobile-nav-toggle,.shell-sidebar-scrim,[data-report-exclude],.report-export-menu,#main-data-panel,.suite-details,#prism-data-panel,.flow-scrubber,.suite-scrub,.reading-row-action';
  const STYLES=['display','color','background-color','font-family','font-size','font-weight','font-style','line-height','letter-spacing','text-align','text-decoration','white-space','word-break','overflow-wrap','vertical-align','padding-top','padding-right','padding-bottom','padding-left','margin-top','margin-right','margin-bottom','margin-left','border-top','border-right','border-bottom','border-left','border-radius','box-sizing','gap','row-gap','column-gap','align-items','align-content','justify-content','justify-items','flex-direction','flex-wrap','flex-grow','flex-shrink','flex-basis','grid-column','grid-row','order','list-style-type','border-collapse','border-spacing','font-variant-numeric','fill','stroke','stroke-width','stroke-dasharray','text-anchor'];
  const visibleCSS=node=>{
    for(let current=node;current&&current!==document.body;current=current.parentElement){
      if(current.hidden||current.classList.contains('hidden'))return false;
      const style=getComputedStyle(current);
      if(style.display==='none'||style.visibility==='hidden')return false;
    }
    return true;
  };
  const busy=node=>visibleCSS(node)&&!node.closest('.report-export-menu,[data-report-exclude]');
  function checkReady(main){
    if(window.DashboardUI?.pendingReportRequests?.())throw Error("页面数据仍在读取，请等待当前请求完成后再导出。");
    if(document.documentElement.dataset.uiLoading==='view'||main.getAttribute('aria-busy')==='true')throw Error('主要数据仍在加载，请等待加载完成后再导出。');
    if([...main.querySelectorAll('[aria-busy="true"],.ui-data-pending,[data-state="loading"]')].some(busy))throw Error('部分主要内容仍在加载，请稍后重试导出。');
    const pending=[...document.querySelectorAll('#overview-meta,#status,.credential-status,#briefing-source-state,#industry-rs-list')].filter(visibleCSS);
    if(pending.some(node=>/正在读取|正在加载|正在核对|核验中/.test(node.textContent.trim())))throw Error('页面仍在读取数据或核验来源，请完成后重试导出。');
  }
  function styles(source,target){
    const computed=getComputedStyle(source);
    for(const name of STYLES){const value=computed.getPropertyValue(name);if(value&&!value.includes('url('))target.style.setProperty(name,value);}
    target.style.position='static';target.style.overflow='visible';target.style.maxHeight='none';target.style.minWidth='0';target.style.maxWidth='100%';
    if(computed.display==='grid'){
      const columns=computed.gridTemplateColumns.split(/\s+(?![^()]*\))/).filter(Boolean);
      if(columns.length&&computed.gridTemplateColumns!=='none')target.style.gridTemplateColumns=`repeat(${Math.min(columns.length,4)}, minmax(0, 1fr))`;
    }
    if(computed.position==='absolute'||computed.position==='fixed')target.style.position='static';
    if(target.matches('section,article,header'))target.style.breakInside='avoid';
  }
  function freezeCharts(){
    const charts=window.DashboardUI?.exportCharts?.()||[...document.querySelectorAll('[_echarts_instance_]')].map(node=>({node,option:window.echarts.getInstanceByDom(node)?.getOption()}));
    // Freeze option objects now: callbacks remain callable but no mutable source instance is reused.
    return new Map(charts.map(entry=>[entry.node,entry]));
  }
  function captureNode(source,context){
    if(source.nodeType===Node.TEXT_NODE)return document.createTextNode(source.textContent);
    if(source.nodeType!==Node.ELEMENT_NODE)return null;
    if(source.matches(EXCLUDE)||!visibleCSS(source))return null;
    if(source.matches('[id$="table-region"],table[data-ui-disclosure]'))return null;
    if(source.matches('input[type=password],.credential-input,.credential-input-wrap,.credential-actions,.credential-visibility'))return null;
    if(context.settings&&source.closest('.credential-card')&&source.matches('input,textarea,select'))return null;
    const businessButton=source.matches('button')&&(source.matches('.flow-member,.flow-key,.anchor-index-link')||(source.closest('td,th')&&!/^(?:查看|下载|导出|刷新|重试|批准|拒绝|确认|删除|编辑|保存|运行|展开|收起|关闭|明细)/.test(source.textContent.trim())));
    if(source.matches('button')&&!businessButton){
      if(source.getAttribute('aria-pressed')!=='true'&&source.getAttribute('aria-selected')!=='true'&&!source.classList.contains('active'))return null;
      const text=document.createElement('span');text.textContent=source.textContent.trim();styles(source,text);text.style.display='inline-block';return text;
    }
    if(source.matches('input,textarea,select')){
      if(source.matches('input[type=range],input[type=hidden],input[type=file]'))return null;
      if(source.matches('input[type=radio],input[type=checkbox]'))return source.checked?document.createTextNode('已选 '):null;
      const node=document.createElement('span');node.textContent=source.matches('select')?source.selectedOptions[0]?.textContent||'—':source.value||'—';styles(source,node);node.style.display='inline-block';node.style.padding='3px 7px';return node;
    }
    if(source.matches('canvas')){const image=document.createElement('img');image.src=source.toDataURL('image/png');image.style.cssText='display:block;max-width:100%;height:auto';return image;}
    if(source.matches('img')&&!source.src.startsWith('data:'))throw Error('报告含尚未固化的外部图片，暂时无法完整导出。');
    const entry=context.charts.get(source);
    if(entry){
      const node=document.createElement('div');styles(source,node);node.style.cssText+=';display:block;width:100%;height:'+Math.max(180,source.clientHeight||parseFloat(getComputedStyle(source).height)||300)+'px;break-inside:avoid';
      context.pending.push({entry,node});return node;
    }
    const node=businessButton?document.createElement('div'):source.cloneNode(false);
    for(const attribute of [...node.attributes]){
      if(attribute.name==='style'||attribute.name==='class'||attribute.name.startsWith('on')||attribute.name.startsWith('data-')||['hidden','tabindex','aria-live','aria-busy','open'].includes(attribute.name))node.removeAttribute(attribute.name);
      if(['href','src','xlink:href'].includes(attribute.name)&&!attribute.value.startsWith('#')&&!attribute.value.startsWith('data:'))node.removeAttribute(attribute.name);
    }
    styles(source,node);
    if(source.matches('section,article')&&[...context.charts.keys()].filter(chart=>source.contains(chart)).length===1)node.setAttribute('data-report-chart-panel','');
    if(source.matches('table')){node.style.width='100%';node.style.tableLayout='fixed';}
    if(source.matches('th,td')){node.style.whiteSpace='normal';node.style.overflowWrap='anywhere';}
    if(source.matches('details')){node.open=true;node.style.display='block';node.style.contentVisibility='visible';}
    if(source.matches('summary'))node.style.listStyleType='none';
    if(source.matches('a')){node.removeAttribute('href');node.style.textDecoration='none';}
    if(source.matches('svg')){
      const box=source.getBoundingClientRect(),computed=getComputedStyle(source);
      node.style.width=box.width>80?'100%':computed.width;
      node.style.height=box.width>80?'auto':computed.height;
      const defs=document.createElementNS('http://www.w3.org/2000/svg','defs');
      for(const use of source.querySelectorAll('use')){
        const reference=use.getAttribute('href')||use.getAttribute('xlink:href');
        if(reference?.startsWith('#')&&!source.querySelector(`[id="${CSS.escape(reference.slice(1))}"]`)){const original=document.getElementById(reference.slice(1));if(original)defs.append(original.cloneNode(true));}
      }
      if(defs.childElementCount)node.append(defs);
    }
    for(const child of source.childNodes){const clone=captureNode(child,context);if(clone)node.append(clone);}
    if(source.matches('form'))node.removeAttribute('action');
    return node;
  }
  async function capture(){
    const main=document.querySelector('.dashboard-content');if(!main)throw Error('当前页面不支持分享报告。');
    checkReady(main);await document.fonts.ready;
    const page_id=location.pathname.split('/').pop()||'index.html',settings=page_id==='settings.html';
    const title=document.querySelector('.app-topbar h1')?.textContent.trim()||main.querySelector('h1')?.textContent.trim()||document.title.split('·')[0].trim();
    const context={charts:freezeCharts(),pending:[],settings};
    const frame=document.createElement('iframe');frame.setAttribute('aria-hidden','true');frame.tabIndex=-1;frame.style.cssText='position:fixed;left:-20000px;top:0;width:1200px;height:900px;border:0;pointer-events:none';document.body.append(frame);
    const rendered=[];
    try{
      const doc=frame.contentDocument;doc.open();doc.write('<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;background:white;color:#0f172a;font:14px/1.5 Microsoft YaHei,Segoe UI,sans-serif"></body></html>');doc.close();
      const report=doc.createElement('main');report.style.cssText='width:1200px;box-sizing:border-box;padding:28px;background:white';doc.body.append(report);
      const header=doc.createElement('header');header.style.cssText='border-bottom:2px solid #173451;margin-bottom:20px;padding-bottom:14px';
      const heading=doc.createElement('h1');heading.textContent=title;heading.style.cssText='font-size:28px;margin:0 0 8px';header.append(heading);
      const date=doc.createElement('p');date.textContent='生成时间：'+new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'medium',timeStyle:'medium',hour12:false}).format(new Date())+'（北京时间）';date.style.cssText='font-size:12px;color:#526176;margin:0';header.append(date);report.append(header);
      const filters=[...main.querySelectorAll('.ui-data-tools input[type=search],.ui-data-tools select')].filter(node=>visibleCSS(node)&&node.value&&node.value!=='all').map(node=>node.matches('select')?node.selectedOptions[0]?.textContent:node.value);
      if(filters.length){const note=doc.createElement('p');note.textContent='表格筛选：'+filters.join('；');note.style.cssText='font-size:13px;color:#526176';header.append(note);}

      const top=document.querySelector('.app-topbar .page-hero,.app-topbar .flow-heading');
      if(top){const copy=captureNode(top,context);if(copy)report.append(copy);}
      const copy=captureNode(main,context);copy.style.cssText+=';width:100%;max-width:none;margin:0;padding:0';report.append(copy);
      for(const {entry,node} of context.pending){
        const width=node.clientWidth||1100,height=parseFloat(node.style.height)||300;
        const chart=window.echarts.init(node,null,{renderer:'svg',width,height});rendered.push(chart);
        if(entry.configure)entry.configure(chart);else chart.setOption(entry.option,true);
        chart.setOption({animation:false,animationDuration:0,animationDurationUpdate:0,toolbox:{show:false},dataZoom:(chart.getOption().dataZoom||[]).map(zoom=>({...zoom,show:false}))});
        // DOM serialization escapes quoted font families correctly; ECharts' string
        // SVG serializer can emit invalid style attributes for the system font stack.
        const svg=node.querySelector('svg');if(!svg)throw Error('图表尚未完成绘制，请重试导出。');
        const uri='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg));
        const image=doc.createElement('img');image.src=uri;image.alt=entry.node.getAttribute('aria-label')||'图表';image.style.cssText='display:block;width:100%;height:auto';node.replaceChildren(image);node.style.height='auto';
      }
      await Promise.all([...report.querySelectorAll('img')].map(image=>image.decode()));
      checkReady(main);
      const footer=doc.createElement('p');footer.style.cssText='font-size:12px;color:#526176;border-top:1px solid #dbe5f1;margin-top:24px;padding-top:12px';footer.textContent='报告保留当前观察日与所选参数。历史指标仅供研究；来源与数据质量说明见正文。';report.append(footer);
      return {page_id,title,html:report.outerHTML};
    }finally{rendered.forEach(chart=>chart.dispose());frame.remove();}
  }
  window.DashboardReport={capture};
})();
