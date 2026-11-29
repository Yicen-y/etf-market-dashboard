/* Read-only presentation of durable job outcomes; no update requests originate here. */
(() => {
  const $=id=>document.getElementById(id),panel=$('overview-progress-panel'),toggle=$('overview-progress-toggle');
  const expected={etf_prices:'ETF行情',index_prices:'主指数行情',industry_total_return:'行业全收益指数',wind_all_a:'万得全A',nasdaq_premium:'纳指100 ETF溢价率',etf_shares_flow:'ETF份额、NAV与资金流',sw2021_admission:'申万数据准入',industry_strength:'行业RS'};
  const labels={PUBLISHED:'已发布',UPDATED:'已更新',NO_NEW_ROWS:'无新增',PARTIAL:'部分完成',FAILED:'失败',SKIPPED:'已跳过',UNKNOWN:'未知',PASS:'通过',SUCCESS:'成功',FETCH_OK:'获取完成',VERIFIED:'已校验',UNCHANGED:'沿用现有',WITHHELD:'未发布',PENDING_VERIFICATION:'待核验',NOT_RUN:'未执行',RUNNING:'进行中',QUEUED:'排队中',NOT_REQUIRED:'无需执行'};
  const stages={VERIFY_REFERENCES:'核对更新基准',FETCHING:'获取行情',VALIDATING:'校验行情',VALIDATED:'行情校验完成',STAGING:'准备发布',PREPARED:'准备发布',PUBLISHED:'行情发布完成',EXTRA_DATASETS:'更新份额、行业与RS'};
  const reasons={HISTORICAL_REVISION:'历史值冲突，保留原数据',TRADING_DATE_MISSING:'缺少应有交易日',UPSTREAM_TRAILING_UNAVAILABLE:'上游尚未返回最近数据',PENDING_WIND_VERIFICATION:'等待Wind核验',ALREADY_VERIFIED:'最新交易日已核验，跳过采集',PENDING_MANUAL_REVIEW:'等待人工核验',NO_WIND_CREDENTIAL:'未配置Wind凭证',PROVIDER_PARTIAL:'部分数据源未完成'};
  const text=v=>labels[v]||v||'—',day=v=>v?String(v).replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3'):'—';
  Object.assign(reasons,{WIND_NO_DATA:'Wind返回空数据，未完成核验',WIND_VALIDATION_FAILED:'Wind回执未通过校验',
    WIND_SINGLE_SOURCE_POLICY_ACCEPTED:'Wind单源准入通过',CURRENT_SW_DATA_MISSING:'目标交易日尚未齐备31个已准入行业',
    INCOMPLETE_SW_UNIVERSE:'31行业输入未齐备，正式排名沿用上一有效日',
    WIND_TRADING_DATES_MISSING:'Wind缺少部分应有交易日',WIND_SINGLE_SOURCE_HISTORY:'窗口内含Wind单源历史，未冒充双源核验',
    SOURCE_VALUE_CONFLICT:'两源数值存在冲突',SOURCE_QC_BLOCKED:'来源质量检查未通过',
    AUTH_ERROR:'Wind认证失败，已停止后续调用',RATE_LIMIT_ERROR:'Wind调用受限，已停止后续调用',
    backend_error:'Wind后端异常，已停止后续调用',UPSTREAM_TIMEOUT:'Wind调用超时，已停止后续调用',
    TRADING_CALENDAR_STALE:'交易日历尚未覆盖目标日',TRADING_CALENDAR_FETCH_FAILED:'交易日历获取失败，保留准入门控',
    WIND_BACKEND_ERROR:'Wind后端异常，已停止后续调用'});
  const ok=r=>['PUBLISHED','UPDATED','NO_NEW_ROWS'].includes(r.state),done=j=>['SUCCEEDED','PARTIAL','FAILED'].includes(j.state);
  let lastJob=null;
  function open(){panel.hidden=false;toggle.setAttribute('aria-expanded','true');}
  function row(data,terminal){const tr=document.createElement('tr');tr.dataset.dataset=data.dataset_id;tr.dataset.state=ok(data)?'ready':data.state?'warning':'pending';
    for(const value of[expected[data.dataset_id]||data.label||data.dataset_id,data.state?text(data.state):terminal?'未返回结果':'等待结果',day(data.latest_date),text(data.fetch_status),text(data.verification_status),text(data.publication_status)]){const cell=document.createElement('td');cell.textContent=value;tr.append(cell);}
    if(data.reason_code||data.error_type){const note=document.createElement('small');note.textContent=reasons[data.reason_code]||data.reason_code||data.error_type;tr.cells[1].append(document.createElement('br'),note);}
    $('overview-progress-rows').append(tr);return tr;
  }
  function render(job){lastJob=job;const rows=job.datasets||[],terminal=done(job),seen=new Map(rows.map(r=>[r.dataset_id,r])),sw=rows.filter(r=>r.dataset_id.startsWith('sw2021:'));
    $('overview-progress-rows').replaceChildren();
    for(const [id,label]of Object.entries(expected))row(seen.get(id)||{dataset_id:id,label},terminal);
    if(sw.length){const group=row({dataset_id:'sw2021',label:'申万一级行业 · '+sw.length+'/31 项有结果',state:sw.length===31&&sw.every(ok)?'PUBLISHED':terminal?'PARTIAL':null},terminal);const detail=document.createElement('details'),summary=document.createElement('summary');summary.textContent='逐行业结果';detail.append(summary);for(const r of sw){const item=document.createElement('p');item.textContent=(r.label||r.dataset_id)+' · '+text(r.state)+' · 数据日 '+day(r.latest_date)+(r.reason_code?' · '+(reasons[r.reason_code]||r.reason_code):'');detail.append(item);}group.cells[0].append(detail);}
    else row({dataset_id:'sw2021',label:'申万一级行业 · 31项'},terminal);
    for(const r of rows)if(!expected[r.dataset_id]&&!r.dataset_id.startsWith('sw2021:'))row(r,terminal);
    const good=rows.filter(ok).length,attention=rows.filter(r=>!ok(r)).length;
    $('overview-progress-count').textContent=terminal?good+'项已更新/无新增'+(attention?' · '+attention+'项需处理':''):'进行中 · '+rows.length+'项有结果';
    $('overview-progress-stage').textContent=(terminal?job.state==='SUCCEEDED'?'本次更新完成':job.state==='PARTIAL'?'本次部分完成':'本次更新失败':stages[job.stage]||'任务进行中')+' · 目标日期 '+day(job.update_window);
    $('overview-progress-note').textContent='获取成功不等于校验或发布成功；“无新增”不单独保证已到最新交易日，请核对有效数据日。研究专题数据请在对应研究页刷新。'+(job.historical_detail_incomplete?' 此为旧任务，逐项明细可能不完整。':'');
    $('overview-progress-link').href='./job-detail.html?job='+encodeURIComponent(job.job_id);
    sessionStorage.setItem('overview-last-update-job',job.job_id);
  }
  function error(message){open();$('overview-progress-stage').textContent='进度暂不可读';$('overview-progress-note').textContent=message+'；保留上次读数，可点击刷新进度重试。';}
  toggle.onclick=()=>{panel.hidden=!panel.hidden;toggle.setAttribute('aria-expanded',String(!panel.hidden));};
  $('overview-progress-retry').onclick=async()=>{const id=sessionStorage.getItem('overview-update-job')||lastJob?.job_id||sessionStorage.getItem('overview-last-update-job');if(!id){$('overview-progress-note').textContent='尚无任务，请先点击增量更新。';return;}try{const response=await fetch('/api/jobs/'+encodeURIComponent(id)+'/details',{cache:'no-store'});if(!response.ok)throw Error('HTTP '+response.status);render(await response.json());}catch(e){error(e.message);}};
  window.OverviewUpdateProgress={render,error,starting(){open();$('overview-progress-count').textContent='正在创建任务';$('overview-progress-stage').textContent='正在创建更新任务…';$('overview-progress-rows').replaceChildren();}};
  if(!sessionStorage.getItem('overview-update-job')&&sessionStorage.getItem('overview-last-update-job'))$('overview-progress-retry').click();
})();
