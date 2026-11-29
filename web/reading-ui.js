/* Presentation helpers. Data, calculations and original event owners stay local. */
(() => {
  'use strict';
  const labels={
    READY:'数据可用',PASS:'计算通过',BLOCKED:'计算受阻',WARNING:'需注意',
    UNVERIFIED_SOURCE:'来源待核验',MISSING_OFFICIAL:'缺少官方数据',
    MISSING_SERIES:'历史数据不足',INCOMPLETE:'覆盖不全',
    MISSING_DATA:'数据不足',NO_DATA:'暂无数据',UNAVAILABLE:'暂不可用'
  };
  const status=code=>labels[code]||String(code??'');
  const create=(tag,className,text)=>{
    const node=document.createElement(tag);
    if(className)node.className=className;
    if(text!=null)node.textContent=text;
    return node;
  };
  function fold(nodes,title,{id}={}){
    const items=nodes.filter(Boolean);
    if(!items.length)return null;
    if(id&&document.getElementById(id))return document.getElementById(id);
    const existing=items[0].closest('details.reading-details');
    if(existing)return existing;
    const details=create('details','reading-details');
    if(id)details.id=id;
    const summary=create('summary',null,title);
    items[0].before(details);
    details.append(summary,...items);
    return details;
  }
  function actions(host,nodes,{label='更多'}={}){
    const items=nodes.filter(Boolean);
    if(!host||!items.length)return null;
    const existing=items[0].closest('details.reading-more');
    if(existing)return existing;
    const details=create('details','reading-more');
    details.dataset.uiMenu='';
    const summary=create('summary',null,label);
    const panel=create('div','reading-more-content');
    panel.setAttribute('role','group');
    panel.setAttribute('aria-label','更多页面操作');
    panel.append(...items);details.append(summary,panel);host.append(details);
    let frame=0;
    function position(){
      if(!details.open)return;
      const anchor=summary.getBoundingClientRect();
      const scale=Number(getComputedStyle(document.body).zoom)||1;
      const rail=document.querySelector('.strategy-sidebar')?.getBoundingClientRect().right||0;
      const margin=8,availableWidth=Math.max(40,innerWidth-rail-margin*2);
      panel.style.maxWidth=`${availableWidth/scale}px`;
      panel.style.maxHeight=`${Math.max(40,innerHeight-margin*2)/scale}px`;
      const box=panel.getBoundingClientRect();
      const below=innerHeight-anchor.bottom-margin,above=anchor.top-margin;
      const useBelow=below>=box.height||below>=above;
      const height=Math.min(box.height,Math.max(40,useBelow?below:above));
      panel.style.maxHeight=`${height/scale}px`;
      const left=Math.max(rail+margin,Math.min(anchor.right-box.width,innerWidth-box.width-margin));
      const top=useBelow?anchor.bottom+4:Math.max(margin,anchor.top-height-4);
      panel.style.left=`${left/scale}px`;panel.style.top=`${top/scale}px`;
    }
    function schedule(){if(details.open&&!frame)frame=requestAnimationFrame(()=>{frame=0;position();});}
    details.addEventListener('toggle',position);
    summary.addEventListener('click',()=>queueMicrotask(position));
    window.addEventListener('resize',schedule);
    window.addEventListener('scroll',schedule,true);
    // Do not restore focus over a dialog or another explicit owner selection.
    panel.addEventListener('click',event=>{
      if(!event.target.closest('button,a'))return;
      details.open=false;
      queueMicrotask(()=>{
        if(panel.contains(document.activeElement)||document.activeElement===document.body)summary.focus({preventScroll:true});
      });
    });
    return details;
  }
  window.DashboardReading={status,fold,actions};

  function init(){
    document.documentElement.dataset.uiReading='true';
    const groups=new Map();
    for(const node of document.querySelectorAll('[data-reading-secondary]')){
      const host=node.parentElement;
      if(!groups.has(host))groups.set(host,[]);
      groups.get(host).push(node);
    }
    for(const [host,nodes]of groups)actions(host,nodes);
    for(const node of document.querySelectorAll('[data-reading-note]')){
      fold([node],node.dataset.readingNote||'数据与计算说明');
    }
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});
  else init();
})();
