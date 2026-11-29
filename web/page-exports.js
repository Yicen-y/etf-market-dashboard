/* Shared local report downloads. Capture freezes the current view before the job starts. */
(() => {
  const start=()=>{
    const header=document.querySelector('.app-topbar');
    if(!header||document.getElementById('report-export-menu'))return;
    const menu=document.createElement('details');menu.id='report-export-menu';menu.className='report-export-menu';
    menu.innerHTML='<summary class="ui-button">导出 / 分享</summary><div class="report-export-options"><p>保存当前视图的完整分享报告</p><button type="button" data-report-format="png">保存高清图片 · PNG</button><button type="button" data-report-format="pdf">保存分页文档 · PDF</button><p id="report-export-status" role="status" aria-live="polite">主要图表、指标及来源说明；不含原始历史明细。</p></div>';
    header.append(menu);
    const summary=menu.querySelector('summary'),status=menu.querySelector('[role=status]'),buttons=[...menu.querySelectorAll('button')];
    let busy=false;
    document.addEventListener('pointerdown',event=>{if(!menu.contains(event.target))menu.open=false;});
    menu.addEventListener('keydown',event=>{if(event.key==='Escape'){menu.open=false;summary.focus();}});
    const json=async(url,options)=>{
      const response=await fetch(url,options),data=await response.json();
      if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:`导出请求失败（${response.status}）`);
      return data;
    };
    for(const button of buttons)button.addEventListener('click',async()=>{
      if(busy)return;busy=true;buttons.forEach(item=>item.disabled=true);summary.setAttribute('aria-busy','true');summary.textContent='正在导出…';
      try{
        status.textContent='正在整理当前图表和页面内容…';
        const snapshot=await window.DashboardReport.capture();
        const job=await json('/api/exports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...snapshot,format:button.dataset.reportFormat})});
        const deadline=Date.now()+180000;let result;
        while(Date.now()<deadline){
          result=await json(`/api/exports/${encodeURIComponent(job.id)}`);
          if(result.state==='SUCCEEDED')break;
          if(result.state==='FAILED')throw Error(result.error||'文件生成失败，请重试。');
          status.textContent=result.stage||'正在生成文件…';
          await new Promise(resolve=>setTimeout(resolve,600));
        }
        if(result?.state!=='SUCCEEDED')throw Error('生成文件等待超时，请稍后重试。');
        const response=await fetch(`/api/exports/${encodeURIComponent(job.id)}/download`);
        if(!response.ok)throw Error('文件下载失败，请重试导出。');
        const blob=await response.blob(),url=URL.createObjectURL(blob),link=document.createElement('a');
        link.href=url;link.download=result.filename||`${snapshot.title}.${button.dataset.reportFormat}`;document.body.append(link);link.click();link.remove();
        setTimeout(()=>URL.revokeObjectURL(url),60000);
        status.textContent='文件已生成并开始下载。';
      }catch(error){status.textContent=`导出未完成：${error.message}`;menu.open=true;}
      finally{busy=false;buttons.forEach(item=>item.disabled=false);summary.removeAttribute('aria-busy');summary.textContent='导出 / 分享';}
    });
  };
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start();
})();
