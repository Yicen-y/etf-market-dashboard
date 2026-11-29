/* Progressive display-only components. Never writes market data or calls update APIs. */
(() => {
  'use strict';
  const create = (tag, className, text) => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  };
  let sequence = 0;
  let activeSurface = null;
  document.addEventListener('pointerdown',event=>{
    if(activeSurface&&!activeSurface.panel.contains(event.target)&&!activeSurface.anchor.contains(event.target))activeSurface.dismiss(false);
  });
  document.addEventListener('keydown',event=>{
    if(activeSurface&&event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();activeSurface.dismiss(true);}
  });
  const repositionSurface=()=>activeSurface?.position();
  window.addEventListener('resize',repositionSurface);
  window.addEventListener('scroll',repositionSurface,true);
  window.visualViewport?.addEventListener('resize',repositionSurface);
  window.visualViewport?.addEventListener('scroll',repositionSurface);

  // Both menus use one viewport-aware surface, including inside clipped panels.
  function floatingSurface(panel, anchor, onDismiss) {
    const topLayer = typeof panel.showPopover === 'function';
    if (topLayer) panel.setAttribute('popover','manual');
    panel.classList.add('ui-floating-surface');
    let open = false;
    function position() {
      if (!open) return;
      if(!anchor.isConnected){hide();onDismiss(false);return;}
      const view=window.visualViewport;
      const leftEdge=view?.offsetLeft || 0, topEdge=view?.offsetTop || 0;
      const width=view?.width || document.documentElement.clientWidth;
      const height=view?.height || innerHeight;
      const rect=anchor.getBoundingClientRect(), margin=12, gap=6;
      if(rect.bottom<topEdge||rect.top>topEdge+height){hide();onDismiss(false);return;}
      const zoom=panel.offsetWidth?panel.getBoundingClientRect().width/panel.offsetWidth:1;
      const scale=Number.isFinite(zoom)&&zoom>0?zoom:1;
      const panelWidth=Math.min(Math.max(rect.width,260*scale),400*scale,width-margin*2);
      panel.style.width=`${panelWidth/scale}px`;
      const below=topEdge+height-margin-rect.bottom-gap, above=rect.top-topEdge-margin-gap;
      const useAbove=below<Math.min(panel.scrollHeight*scale,240*scale)&&above>below;
      const available=Math.max(40,Math.min(300*scale,useAbove?above:below));
      panel.style.maxHeight=`${available/scale}px`;
      const panelHeight=Math.min(panel.scrollHeight*scale,available);
      panel.style.left=`${Math.max(leftEdge+margin,Math.min(rect.left,leftEdge+width-panelWidth-margin))/scale}px`;
      panel.style.top=`${(useAbove?Math.max(topEdge+margin,rect.top-gap-panelHeight):Math.min(rect.bottom+gap,topEdge+height-margin-panelHeight))/scale}px`;
    }
    const surface={panel,anchor,position,dismiss:returnFocus=>{onDismiss(returnFocus);hide();}};
    function hide() {open=false;if(activeSurface===surface)activeSurface=null;if(topLayer&&panel.matches(':popover-open'))panel.hidePopover();panel.hidden=true;}
    function show() {if(activeSurface&&activeSurface!==surface)activeSurface.dismiss(false);activeSurface=surface;open=true;panel.hidden=false;if(topLayer&&!panel.matches(':popover-open'))panel.showPopover();position();}
    return {show,hide,position};
  }

  // Preserve the original row nodes and handlers. Filtering is local to the
  // currently rendered result; upstream filters and exports keep their ownership.
  function enhanceTable(table) {
    const body=table.tBodies[0];
    if(!body||table.dataset.uiTableReady)return;
    table.dataset.uiTableReady='true';table.classList.add('ui-enhanced-table');
    const wrapper=table.parentElement, name=table.dataset.uiTable||'明细';
    wrapper.tabIndex=wrapper.tabIndex<0?0:wrapper.tabIndex;
    wrapper.setAttribute('aria-label',`${name}，可横向滚动`);
    const tools=create('div','ui-data-tools');tools.role='group';tools.setAttribute('aria-label',`${name}表格工具`);
    const label=create('label','','当前结果搜索'), search=create('input');search.type='search';search.placeholder='搜索当前筛选结果';label.append(search);label.hidden=table.dataset.uiSearch==='external';
    const columns=create('details'), trigger=create('summary','','显示列'), menu=create('div','ui-column-menu');columns.append(trigger,menu);
    const reset=create('button','','清除本表筛选');reset.type='button';
    const stateLabel=create('label','','本表状态'), status=create('select');stateLabel.append(status);stateLabel.hidden=true;
    const count=create('span','ui-table-count');count.role='status';tools.append(label,stateLabel,columns,reset,count);wrapper.before(tools);
    const empty=create('div','ui-filter-empty');empty.hidden=true;empty.append(create('p','','没有匹配记录，请调整关键词。'));
    const clear=create('button','','清除本表筛选');clear.type='button';empty.append(clear);wrapper.after(empty);
    const disclosure=table.dataset.uiDisclosure;
    const records=disclosure?create('details','ui-records'):null;
    const pageSizes=['20','50','100','all'];
    let page=1, pageSize=pageSizes.includes(table.dataset.uiPageSize)?table.dataset.uiPageSize:'20';
    let recordsCount, pageLabel, previousPage, nextPage;
    if(records){
      const summary=create('summary');recordsCount=create('span','ui-records-count');
      summary.append(create('span','',disclosure),recordsCount);
      const pagination=create('div','ui-table-pagination');pagination.role='group';pagination.setAttribute('aria-label',`${name}分页`);
      const sizeLabel=create('label','','每页显示'),sizeSelect=create('select');
      for(const size of pageSizes){const option=create('option','',size==='all'?'全部':size);option.value=size;sizeSelect.append(option);}
      sizeSelect.value=pageSize;sizeLabel.append(sizeSelect);
      previousPage=create('button','','上一页');previousPage.type='button';
      nextPage=create('button','','下一页');nextPage.type='button';
      pageLabel=create('span','ui-table-page-label');pageLabel.role='status';
      pagination.append(sizeLabel,previousPage,pageLabel,nextPage);
      tools.before(records);records.append(summary,tools,wrapper,empty,pagination);
      sizeSelect.addEventListener('change',()=>{pageSize=sizeSelect.value;apply();});
      previousPage.addEventListener('click',()=>{page--;apply(false);});
      nextPage.addEventListener('click',()=>{page++;apply(false);});
      records.addEventListener('toggle',()=>{if(!records.open){columns.open=false;surface.hide();}});
    }
    const surface=floatingSurface(menu,trigger,restoreFocus=>{columns.open=false;if(restoreFocus)trigger.focus();});
    columns.addEventListener('toggle',()=>{if(columns.open)surface.show();else surface.hide();});
    columns.addEventListener('focusout',()=>requestAnimationFrame(()=>{if(!columns.contains(document.activeElement)){columns.open=false;surface.hide();}}));
    let rows=[],headers=[],schema=[],hidden=new Set(),sortColumn=-1,sortKey=null,direction=1,statusColumn=-1;
    let presentedRows=[];
    let preferences={};
    const tableKey=table.dataset.uiKey||table.id||body.id;
    const storageKey=tableKey?`workbench-columns-v1:${location.pathname}:${tableKey}`:null;
    try{const saved=storageKey?JSON.parse(localStorage.getItem(storageKey)||'null'):null;if(saved&&typeof saved==='object'&&!Array.isArray(saved))preferences=saved;}catch(_){}
    const save=()=>{if(storageKey)try{localStorage.setItem(storageKey,JSON.stringify(preferences));}catch(_){}};
    const cellText=(row,i)=>row.cells[i]?.textContent.trim()||'';
    const observe=()=>observer.observe(table,{childList:true,subtree:true,characterData:true});
    const missing=value=>value==null||/^(?:|—|--|暂无|缺失|N\/A|null)$/i.test(String(value).trim());
    function valueFor(row,i) {
      const cell=row.cells[i],config=schema[i],raw=cell?.dataset.sortValue;
      if(raw!==undefined){if(missing(raw))return null;if(config.type==='number')return Number.isFinite(Number(raw))?Number(raw):null;return raw;}
      const text=cellText(row,i);if(missing(text))return null;
      const normalized=text.replace(/[,，]/g,'').replace(/−/g,'-').trim();
      if(config.type==='number') {
        // Financial values may carry a percent/unit and an explanatory suffix.
        // Never let the explanation or a second number become the sort key.
        const match=normalized.match(/^([+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?)(?=$|\s|[%％（(]|亿元|万元|万份|亿份|pp|天|日)/i);
        return match&&Number.isFinite(Number(match[1]))?Number(match[1]):null;
      }
      if(config.type==='date')return normalized;
      if(config.type==='text')return text;
      // Unconfigured third-party tables only coerce an entirely numeric value.
      const numeric=normalized.replace(/(?:亿元|万元|万份|亿份|%|pp|天|日)$/,'');
      return /^[+-]?\d+(?:\.\d+)?$/.test(numeric)?Number(numeric):text;
    }
    function syncVisibility(){
      if(records)records.hidden=wrapper.hidden;
      tools.hidden=wrapper.hidden;empty.hidden=wrapper.hidden||!rows.length||rows.some(row=>!row.hidden);
      if(wrapper.hidden){columns.open=false;surface.hide();}
    }
    new MutationObserver(syncVisibility).observe(wrapper,{attributes:true,attributeFilter:['hidden']});
    function apply(resetPage=true) {
      observer.disconnect();
      const term=search.value.trim().toLocaleLowerCase(),ordered=[...rows];
      if(sortColumn>=0)ordered.sort((a,b)=>{
        const left=valueFor(a,sortColumn),right=valueFor(b,sortColumn);
        if(missing(left)||missing(right))return Number(missing(left))-Number(missing(right));
        return direction*(typeof left==='number'&&typeof right==='number'?left-right:String(left).localeCompare(String(right),'zh-CN',{numeric:true}));
      });
      const matching=ordered.filter(row=>(!term||row.textContent.toLocaleLowerCase().includes(term))&&
        (statusColumn<0||status.value==='all'||cellText(row,statusColumn)===status.value));
      let visible=matching;
      if(records){
        const limit=pageSize==='all'?Math.max(1,matching.length):Number(pageSize);
        const pages=Math.max(1,Math.ceil(matching.length/limit));
        page=resetPage?1:Math.max(1,Math.min(page,pages));
        visible=matching.slice((page-1)*limit,page*limit);
        const total=`${rows.length} 条`;
        if(recordsCount.textContent!==total)recordsCount.textContent=total;
        const pageText=matching.length?`第 ${page} / ${pages} 页`:'0 条匹配记录';
        if(pageLabel.textContent!==pageText)pageLabel.textContent=pageText;
        previousPage.disabled=page===1;nextPage.disabled=page===pages;
      }
      const visibleRows=new Set(visible);
      for(const row of ordered){
        row.hidden=!visibleRows.has(row);
        [...row.cells].forEach((cell,i)=>cell.hidden=hidden.has(i));
      }
      // Restore the owner's original order when clearing a local sort.
      if(!records||!ordered.every((row,i)=>row===presentedRows[i])||ordered.length!==presentedRows.length){
        const fragment=document.createDocumentFragment();ordered.forEach(row=>fragment.append(row));body.append(fragment);
      }
      if(records)presentedRows=ordered;
      headers.forEach((header,i)=>{
        header.scope='col';header.hidden=hidden.has(i);
        if(i===sortColumn)header.setAttribute('aria-sort',direction===1?'ascending':'descending');else header.removeAttribute('aria-sort');
        const indicator=header.querySelector('.ui-sort-indicator');if(indicator)indicator.textContent=i===sortColumn?(direction===1?' ↑':' ↓'):' ↕';
      });
      const results=`当前结果 ${matching.length} / ${rows.length} 条`;
      if(count.textContent!==results)count.textContent=results;
      reset.disabled=!search.value&&status.value==='all'&&sortColumn<0;
      syncVisibility();surface.position();observe();
    }
    function sync() {
      observer.disconnect();headers=[...(table.tHead?.rows[0]?.cells||[])];
      schema=headers.map((header,i)=>({key:header.dataset.uiColumn||`column-${i}`,type:header.dataset.uiType||'auto',sortable:header.dataset.uiSort!=='false',essential:i===0||header.dataset.uiEssential==='true',defaultHidden:header.dataset.uiDefaultHidden==='true'}));
      hidden=new Set(schema.flatMap((config,i)=>!config.essential&&(Object.hasOwn(preferences,config.key)?preferences[config.key]===false:config.defaultHidden)?[i]:[]));
      const sourceRows=[...body.rows].filter(row=>row.cells.length===headers.length&&[...row.cells].every(cell=>cell.colSpan===1));
      // In-place updates keep the source order even while the view is sorted.
      if(!records||sourceRows.length!==presentedRows.length||!sourceRows.every((row,i)=>row===presentedRows[i])){
        rows=sourceRows;
        if(records)presentedRows=sourceRows;
      }
      sortColumn=sortKey==null?-1:schema.findIndex(config=>config.key===sortKey);
      if(sortColumn<0)sortKey=null;
      statusColumn=table.dataset.uiStatusFilter==='external'?-1:headers.findIndex(header=>header.dataset.uiStatus==='true');
      const previous=status.value;status.replaceChildren();const all=create('option','','全部状态');all.value='all';status.append(all);
      if(statusColumn>=0)[...new Set(rows.map(row=>cellText(row,statusColumn)).filter(Boolean))].sort().forEach(value=>{const option=create('option','',value);option.value=value;status.append(option);});
      stateLabel.hidden=statusColumn<0;if([...status.options].some(option=>option.value===previous))status.value=previous;
      headers.forEach((header,i)=>{
        if(header.querySelector('button')||!schema[i].sortable||header.colSpan!==1)return;
        const button=create('button','ui-sort');button.type='button';button.append(document.createTextNode(header.textContent.trim()));
        const indicator=create('span','ui-sort-indicator',' ↕');indicator.setAttribute('aria-hidden','true');button.append(indicator);button.setAttribute('aria-label',`按${header.textContent.trim()}排序`);
        button.addEventListener('click',()=>{direction=sortColumn===i?-direction:1;sortColumn=i;sortKey=schema[i].key;apply();});header.replaceChildren(button);
      });
      menu.replaceChildren();headers.forEach((header,i)=>{
        const field=create('label'),check=create('input');check.type='checkbox';check.checked=!hidden.has(i);check.disabled=schema[i].essential;
        check.addEventListener('change',()=>{if(check.checked)hidden.delete(i);else hidden.add(i);preferences[schema[i].key]=check.checked;save();apply(false);});
        field.append(check,document.createTextNode(header.textContent.replace(/[↕↑↓]/g,'').trim()));menu.append(field);
      });
      const restore=create('button','','恢复默认列');restore.type='button';restore.addEventListener('click',()=>{preferences={};save();sync();menu.querySelector('button')?.focus();});menu.append(restore);
      apply(false);
    }
    let pending=false;
    const observer=new MutationObserver(()=>{if(pending)return;pending=true;queueMicrotask(()=>{pending=false;sync();});});
    const clearFilters=()=>{search.value='';status.value='all';sortColumn=-1;sortKey=null;apply();search.focus();};
    reset.addEventListener('click',clearFilters);clear.addEventListener('click',clearFilters);search.addEventListener('input',()=>apply());status.addEventListener('change',()=>apply());
    sync();
  }

  function enhanceIndustrySearch() {
    const input = document.getElementById('strength-search'), tabs = document.getElementById('strength-tabs');
    if (!input || !tabs) return;
    const selector=input.closest('.strength-selector'); if(!selector)return; selector.classList.add('ui-search-selector');
    const list=create('div','ui-industry-options');list.id='ui-industry-options';list.role='listbox';list.setAttribute('aria-label','行业搜索结果');list.hidden=true;selector.append(list);
    input.role='combobox';input.setAttribute('aria-controls',list.id);input.setAttribute('aria-autocomplete','list');input.setAttribute('aria-expanded','false');
    input.placeholder='搜索行业名称或代码';
    let cursor=-1, candidates=[],ignoreFocus=false;
    const close=(returnFocus=false)=>{ignoreFocus=true;surface.hide();input.setAttribute('aria-expanded','false');input.removeAttribute('aria-activedescendant');cursor=-1;if(returnFocus)input.focus();ignoreFocus=false;};
    const surface=floatingSurface(list,input,returnFocus=>close(returnFocus));
    const choose=button=>{button.click();input.value='';input.dispatchEvent(new Event('input',{bubbles:true}));close(true);};
    function show() {
      const term=input.value.trim().toLocaleLowerCase();
      candidates=[...tabs.querySelectorAll('button[data-code]')].filter(button=>!term||`${button.textContent} ${button.dataset.code}`.toLocaleLowerCase().includes(term));
      list.replaceChildren();cursor=-1;input.removeAttribute('aria-activedescendant');
      candidates.forEach((original,i)=>{
        const option=create('button','ui-industry-option');option.type='button';option.tabIndex=-1;option.role='option';option.id=`industry-choice-${i}`;
        option.setAttribute('aria-selected',String(original.getAttribute('aria-pressed')==='true'));
        option.append(create('span','',original.textContent),create('small','',original.dataset.code));
        option.addEventListener('click',()=>choose(original));list.append(option);
      });
      if (!candidates.length) list.append(create('p','','没有匹配行业，请调整关键词。'));
      surface.show();input.setAttribute('aria-expanded','true');
    }
    input.addEventListener('input',show);input.addEventListener('focus',()=>{if(!ignoreFocus)show();});
    input.addEventListener('keydown',event=>{
      if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();return;}
      if(event.key==='ArrowDown'||event.key==='ArrowUp'){
        event.preventDefault();if(list.hidden)show();if(!candidates.length)return;
        cursor=cursor<0?(event.key==='ArrowDown'?0:candidates.length-1):(cursor+(event.key==='ArrowDown'?1:-1)+candidates.length)%candidates.length;
        list.querySelectorAll('[role=option]').forEach((option,i)=>option.setAttribute('aria-selected',String(i===cursor)));
        input.setAttribute('aria-activedescendant',`industry-choice-${cursor}`);list.children[cursor].scrollIntoView({block:'nearest'});
      }
      if(event.key==='Enter'&&!list.hidden&&cursor>=0){event.preventDefault();choose(candidates[cursor]);}
    });
    selector.addEventListener('focusout',()=>requestAnimationFrame(()=>{if(document.activeElement!==input&&!list.contains(document.activeElement))close();}));
    document.addEventListener('pointerdown',event=>{if(!selector.contains(event.target))close();});
  }

  function enhanceNavigation() {
    const root=document.querySelector('[data-dashboard-navigation]');if(!root)return;
    const content=document.querySelector('.dashboard-content');
    const location=create('nav','workbench-location');location.setAttribute('aria-label','当前位置');
    const home=create('a','','研究看板');home.href='./overview.html';
    const title=create('span','',document.querySelector('.page-heading h1')?.textContent || document.title.split(/[·—-]/)[0]);
    location.append(home,create('span','','/'),title);content?.prepend(location);
    const pageTitle=document.querySelector('.page-heading h1');
    if(pageTitle)new MutationObserver(()=>{title.textContent=pageTitle.textContent;}).observe(pageTitle,{childList:true,subtree:true,characterData:true});
    root.querySelectorAll('[data-sidebar-toggle]').forEach(button=>button.setAttribute('aria-controls',button.dataset.sidebarToggle));
    const toggle=root.querySelector('.mobile-nav-toggle');
    toggle?.addEventListener('click',()=>{if(toggle.getAttribute('aria-expanded')==='true')root.querySelector('[aria-current=page]')?.focus();});
    // Close an open mobile menu before focus can move behind it.
    root.addEventListener('focusout',event=>{
      // Focus leaves the old link before activeElement becomes the new one.
      // Keep in-menu transfers open through pointerup so native links can navigate.
      if(event.relatedTarget&&root.contains(event.relatedTarget))return;
      setTimeout(()=>{
      if(!root.contains(document.activeElement)&&root.classList.contains('mobile-nav-open')){
        root.classList.remove('mobile-nav-open');toggle?.setAttribute('aria-expanded','false');
      }
      },0);
    });
    root.querySelectorAll('button[data-strategy]').forEach(button=>button.addEventListener('click',()=>{
      if(matchMedia('(max-width:900px)').matches)toggle?.focus();
    }));
    root.querySelectorAll('a.sidebar-standalone').forEach(link=>{
      if(link.querySelector('svg'))return;
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('class','sidebar-icon');svg.setAttribute('aria-hidden','true');svg.setAttribute('fill','none');svg.setAttribute('stroke','currentColor');svg.setAttribute('stroke-width','1.8');
      const path=document.createElementNS(svg.namespaceURI,'path');
      path.setAttribute('d',link.href.includes('data-center')?'M4 5h16v14H4z M4 10h16 M10 10v9':link.href.includes('overview')?'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z':link.href.includes('anchor')?'M4 16l5-5 4 2 7-9 M4 20h16':'M4 6h16 M4 12h16 M4 18h16');
      svg.append(path);link.prepend(svg);
    });
  }

  function enhanceHelp() {
    const texts={
      rs:['行业 RS 口径','过去 20、40、60 个交易日的涨幅分别在 31 个申万一级行业中排名，三项百分位等权平均。RS 是相对强弱的历史观察；请同时核对观察日与来源准入状态。'],
      flow:['估算净申赎口径','净申赎基于份额变化和对应净值估算。计算通过、来源核验与数据新鲜度分别判断。单位和缺失值以原明细为准；不能将缺失数据当作零。'],
      premium:['溢价率口径','ETF 场内价格与净值口径及日期需对应。原始字段类别、单位、跨市场时间差与缺失记录以本页数据说明为准。溢价率不代表未来收益。']
    };
    const section=document.querySelector('[data-dashboard-navigation]')?.dataset.activeSection;
    const type=section==='industry-strength'?'rs':section==='fund-flow'?'flow':section==='nasdaq-premium'?'premium':null;
    if(!type)return;
    const [title,copy]=texts[type];const button=create('button','ui-help-button','指标口径');button.type='button';button.setAttribute('aria-label',`查看${title}`);
    const dialog=create('dialog','ui-help-dialog');const heading=create('h2','',title);heading.id=`ui-help-${++sequence}`;dialog.setAttribute('aria-labelledby',heading.id);
    const form=create('form');form.method='dialog';const close=create('button','','关闭说明');form.append(close);dialog.append(heading,create('p','',copy),form);document.body.append(dialog);
    button.addEventListener('click',()=>dialog.showModal());document.querySelector('.page-heading')?.append(button);
  }

  function enhanceGroups() {
    for(const selector of ['.anchor-view-switch','.anchor-range-group','.prism-range-group']){
      document.querySelectorAll(selector).forEach(group=>{
        group.setAttribute('role','group');
        const sync=()=>group.querySelectorAll('button').forEach(button=>button.setAttribute('aria-pressed',String(button.classList.contains('active'))));
        sync();new MutationObserver(sync).observe(group,{subtree:true,attributes:true,attributeFilter:['class']});
      });
    }
  }
  function init() {
    document.querySelectorAll('table[data-ui-table]').forEach(enhanceTable);
    for(const id of ['watchlist','etfirst-yield-list']) {
      const host=document.getElementById(id);if(!host)continue;
      const discover=()=>host.querySelectorAll('table:not([data-ui-table-ready])').forEach(table=>{
        // Mixed error rows use colspan; keep the owning page's layout intact.
        if(table.querySelector('tbody td[colspan]'))return;
        table.dataset.uiTable='股息率记录';
        const kind=new URLSearchParams(location.search).get('type')==='STOCK'?'STOCK':'ETF';
        table.dataset.uiKey=`${id}:${kind}`;enhanceTable(table);
      });
      discover();new MutationObserver(discover).observe(host,{childList:true,subtree:true});
    }
    enhanceIndustrySearch();enhanceNavigation();enhanceHelp();enhanceGroups();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
