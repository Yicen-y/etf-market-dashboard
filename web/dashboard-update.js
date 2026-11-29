(() => {
  const button = document.querySelector('[data-dashboard-update]');
  const status = document.querySelector('[data-dashboard-update-status]');
  if (!button || !status) return;

  const relevant = button.dataset.dashboardUpdate.split(',');
  const scope = relevant.includes('index_prices') ? 'anchor' : relevant.includes('nasdaq_premium') ? 'premium' : 'rotation';
  const storageKey = 'dashboard-update-job-' + scope;
  let jobId = sessionStorage.getItem(storageKey);
  let timer;

  function show(message, state = 'running') {
    status.hidden = false;
    status.dataset.state = state;
    status.textContent = message;
  }

  const reasons = {
    ALREADY_VERIFIED: '最新交易日已核验，跳过采集',
    UPSTREAM_TRAILING_UNAVAILABLE: 'Wind 尚未返回最近交易日',
    TRADING_DATE_MISSING: 'Wind 返回缺少应有交易日',
  };

  async function poll() {
    if (!jobId) return;
    try {
      const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/details`, {cache: 'no-store'});
      const job = await response.json();
      if (!response.ok) throw new Error(job.detail || `HTTP ${response.status}`);
      const done = ['SUCCEEDED', 'PARTIAL', 'FAILED'].includes(job.state);
      button.disabled = !done;
      if (!done) {
        show(`正在增量更新 · ${job.stage || '准备中'}。`);
        timer = setTimeout(poll, 2500);
        return;
      }
      const rows = (job.datasets || []).filter(row => relevant.includes(row.dataset_id));
      const ok = new Set(['PUBLISHED', 'UPDATED', 'NO_NEW_ROWS']);
      const summary = rows.length
        ? rows.map(row => `${row.label || row.dataset_id}：${ok.has(row.state) ?
            row.state === 'NO_NEW_ROWS' ? '无新增' : '已更新' :
            row.state === 'PARTIAL' && row.records_added ? `已更新 ${row.records_added} 条，仍有待补日期` :
            row.state === 'SKIPPED' ? '已跳过' : '未完成'}${row.reason_code ? `（${reasons[row.reason_code] || row.reason_code}）` : ''}`).join('；')
        : '本页数据集未返回更新结果';
      const warning = rows.length !== relevant.length || rows.some(row => !ok.has(row.state)) || job.state !== 'SUCCEEDED';
      show(`${summary}。${job.state === 'PARTIAL' ? '本板块部分完成；' : ''}`, warning ? 'warning' : 'ready');
      sessionStorage.removeItem(storageKey);
      jobId = null;
      window.dispatchEvent(new Event('dashboard-data-updated'));
    } catch (error) {
      button.disabled = false;
      show(`更新状态读取失败：${error.message}。可到数据中心查看任务。`, 'error');
    }
  }

  button.addEventListener('click', async () => {
    button.disabled = true;
    show('正在创建增量更新任务…');
    try {
      const response = await fetch(`/api/jobs/overview-update?scope=${scope}`, {method: 'POST', cache: 'no-store'});
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || `HTTP ${response.status}`);
      jobId = result.job_id;
      sessionStorage.setItem(storageKey, jobId);
      clearTimeout(timer);
      await poll();
    } catch (error) {
      button.disabled = false;
      show(`无法启动更新：${error.message}`, 'error');
    }
  });
  if (jobId) poll();
})();
