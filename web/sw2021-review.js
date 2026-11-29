(() => {
  const el = id => document.getElementById(id);
  const cell = (row, value) => { const td = document.createElement('td'); td.textContent = value == null ? '—' : String(value); row.append(td); return td; };
  const short = value => value ? `${value.slice(0,12)}${value.length > 12 ? '…' : ''}` : '—';
  const reasonLabel = {WIND_ONLY:'Wind 单源',AKSHARE_ONLY:'AkShare 单源',SOURCE_CONFLICT:'双源冲突',
    LARGE_CHANGE_REVIEW:'异常跳变',SOURCE_SWITCH_REVIEW:'换源跳变待核',SOURCE_REVISION_REVIEW:'Wind 修订待核',SOURCE_QC_REVIEW:'来源质检待核',CALENDAR_REVIEW:'交易日待核',APPROVAL_STALE:'旧批准已失效'};
  let selected = null;
  let batch = null;
  async function json(url, options) {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw Error(data.detail || `HTTP ${response.status}`);
    return data;
  }
  async function load() {
    batch = null;
    el('sw-admission-batch-approve').disabled = true;
    const day = el('sw-admission-day').value;
    try {
      const [impact, queue] = await Promise.all([
        json('/api/sw2021/admission/preview'),
        json(`/api/sw2021/admission/queue?limit=50${day ? `&day=${encodeURIComponent(day)}` : ''}`)
      ]);
      el('sw-admission-summary').textContent = `双源自动核验 ${impact.admissionCounts?.AUTO_VERIFIED || 0} 条；Wind 单源政策准入 ${impact.admissionCounts?.POLICY_APPROVED_WIND || 0} 条；人工批准 ${impact.admissionCounts?.MANUAL_APPROVED || 0} 条；待人工处理 ${queue.total} 条${day ? `（${day}）` : ''}。原历史 RS ${impact.legacyRsDates} 日保留；完整当日准入 ${impact.fullyAdmittedDates} 日。表格最多显示 50 条，请按日期筛选。`;
      const groups = el('sw-admission-group');
      groups.replaceChildren();
      const placeholder = document.createElement('option'); placeholder.value = ''; placeholder.textContent = '请选择日期与原因'; groups.append(placeholder);
      for (const group of queue.groups) {
        const option = document.createElement('option'); option.value = `${group.tradeDate}|${group.reason}`;
        option.textContent = `${group.tradeDate} · ${group.reason} · ${group.count} 条`; groups.append(option);
      }
      const body = el('sw-admission-rows'); body.replaceChildren();
      for (const item of queue.records) {
        const tr = document.createElement('tr');
        cell(tr,item.tradeDate); cell(tr,`${item.name} ${item.code}`);
        cell(tr,item.windClose); cell(tr,item.akClose);
        cell(tr,item.relativeError == null ? '—' : `${(item.relativeError*100).toFixed(4)}%`);
        cell(tr,`${reasonLabel[item.reason] || item.reason}${item.warning && item.warning !== item.reason ? ` / ${reasonLabel[item.warning] || item.warning}` : ''} · W ${item.windQc === 'QC_PASSED' ? '通过' : item.windQc || '缺失'} / A ${item.akQc === 'QC_PASSED' ? '通过' : item.akQc || '缺失'}`);
        const evidenceCell = cell(tr,`W ${short(item.windBatch)} / A ${short(item.akBatch)} · v ${short(item.version)}`);
        evidenceCell.title = `Wind 批次 ${item.windBatch || '无'}；AkShare 批次 ${item.akBatch || '无'}；候选版本 ${item.version}`;
        cell(tr,item.admissionStatus);
        const td = cell(tr,'');
        if (item.admissionStatus === 'STALE_SOURCE') { td.textContent = '需更新准入'; }
        else { const button = document.createElement('button'); button.type = 'button'; button.textContent = '审核';
          button.onclick = () => open(item); td.append(button); }
        body.append(tr);
      }
      if (!queue.records.length) { const tr = document.createElement('tr'); cell(tr,'当前筛选无待审核记录'); body.append(tr); }
    } catch (error) { el('sw-admission-summary').textContent = `准入队列读取失败：${error.message}`; }
  }
  function open(item) {
    selected = item;
    el('sw-admission-detail').textContent = `${item.tradeDate} · ${item.name} ${item.code} · Wind ${item.windClose ?? '缺失'} (${item.windQc || '缺失'}, ${item.windBatch || '无批次'}, ${item.windVersion || '无版本'}) · AkShare ${item.akClose ?? '缺失'} (${item.akQc || '缺失'}, ${item.akBatch || '无批次'}, ${item.akVersion || '无版本'}) · ${item.reason}。当前候选版本 ${item.version}`;
    el('sw-admission-source').value = item.windQc === 'QC_PASSED' ? 'WIND' : 'AKSHARE';
    el('sw-admission-reason').value = ''; el('sw-admission-evidence').value = '';
    el('sw-admission-decision-status').textContent = '';
    el('sw-admission-dialog').showModal();
  }
  async function decide(action) {
    if (!selected) return;
    const reason = el('sw-admission-reason').value.trim(), evidence = el('sw-admission-evidence').value.trim();
    if (!reason || !evidence) { el('sw-admission-decision-status').textContent = '请填写审核理由和可追溯证据。'; return; }
    try {
      const result = await json('/api/sw2021/admission/review', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:selected.code,tradeDate:selected.tradeDate,version:selected.version,action,source:action==='APPROVE' ? el('sw-admission-source').value : null,reason,evidence})});
      el('sw-admission-decision-status').textContent = `已记录：${result.status}`;
      await load();
    } catch (error) { el('sw-admission-decision-status').textContent = `审核失败：${error.message}`; }
  }
  async function previewBatch() {
    batch = null; el('sw-admission-batch-approve').disabled = true; el('sw-admission-batch-records').replaceChildren();
    const value = el('sw-admission-group').value;
    if (!value) { el('sw-admission-batch-status').textContent = '请先选择交易日与待审原因。'; return; }
    const [day,reason] = value.split('|');
    try {
      batch = await json(`/api/sw2021/admission/batch-preview?day=${encodeURIComponent(day)}&reason=${encodeURIComponent(reason)}`);
      const names = batch.records.map(row => `${row.name} ${row.code}（${row.source} ${row.close}）`);
      el('sw-admission-batch-status').textContent = `${day} · ${reason}：匹配 ${batch.matchingCount} 条，可批量 ${batch.eligibleCount} 条，排除 ${batch.blockedCount} 条。`;
      el('sw-admission-batch-records').textContent = names.join('、') || '无可批量审核记录';
      el('sw-admission-batch-approve').disabled = !batch.eligibleCount || !!batch.blockedCount;
    } catch (error) { el('sw-admission-batch-status').textContent = `预览失败：${error.message}`; }
  }
  async function approveBatch() {
    if (!batch || batch.blockedCount) return;
    const reason = el('sw-admission-batch-reason').value.trim(), evidence = el('sw-admission-batch-evidence').value.trim();
    if (!reason || !evidence) { el('sw-admission-batch-status').textContent = '请填写批量审核理由与证据。'; return; }
    el('sw-admission-batch-approve').disabled = true;
    try {
      const result = await json('/api/sw2021/admission/batch-review',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({tradeDate:batch.day,reasonCode:batch.reason,versions:Object.fromEntries(batch.records.map(row=>[row.code,row.version])),reason,evidence})});
      el('sw-admission-batch-status').textContent = `已审核 ${result.approved} 条，批次 ${result.group}。`;
      await load();
    } catch (error) { el('sw-admission-batch-status').textContent = `批量审核失败：${error.message}`; }
  }
  el('sw-admission-reload').onclick=load; el('sw-admission-filter').onclick=load;
  el('sw-admission-batch-preview').onclick=previewBatch; el('sw-admission-batch-approve').onclick=approveBatch;
  el('sw-admission-approve').onclick=()=>decide('APPROVE'); el('sw-admission-reject').onclick=()=>decide('REJECT');
  el('sw-admission-defer').onclick=()=>decide('DEFER'); el('sw-admission-close').onclick=()=>el('sw-admission-dialog').close();
  load();
})();
