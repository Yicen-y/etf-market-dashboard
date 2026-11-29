/* The page shell moves the existing controls without duplicating data or actions. */
(() => {
  const $ = id => document.getElementById(id);
  const create = (tag, parent, text, cls) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  };
  const bar = document.querySelector('.app-topbar');
  const heading = document.querySelector('.suite-heading');
  const title = heading.querySelector('h1'), tabs = heading.querySelector('.suite-tabs');
  const index = $('single-picker-label'), compare = $('compare-picker');
  const date = $('suite-date').closest('label'), latest = $('suite-latest');
  const guide = $('anchor-guide-button'), update = heading.querySelector('[data-dashboard-update]');
  const sidebarToggle = bar.querySelector('.shell-sidebar-toggle');
  bar.replaceChildren(sidebarToggle, title, tabs, index, compare, date, latest);
  bar.classList.add('anchor-research-bar');
  const actions = create('div', bar, null, 'anchor-bar-actions');
  const parameters = create('button', actions, '参数设置');
  parameters.id = 'anchor-parameters-open';
  parameters.type = 'button';
  parameters.setAttribute('aria-controls', 'anchor-parameter-panel');
  actions.append(guide, update);
  const more = create('div', actions, null, 'anchor-more');
  const toggle = create('button', more, '更多');
  toggle.type = 'button';
  toggle.setAttribute('aria-expanded', 'false');
  toggle.setAttribute('aria-controls', 'anchor-more-menu');
  const menu = create('div', more);
  menu.id = 'anchor-more-menu';
  menu.hidden = true;
  menu.setAttribute('role', 'group');
  menu.setAttribute('aria-label', '收起的页面操作');
  $('suite-content').prepend($('suite-date-note'));
  document.querySelector('.suite-toolbar').remove();
  heading.remove();

  const content = $('suite-content');
  const children = [...content.children].filter(n => !['status', 'single-parameters', 'comparison-parameters'].includes(n.id));
  const strip = create('div', content, null, 'anchor-source-strip');
  content.prepend(strip);
  strip.append($('status'), $('suite-date-note'));
  const split = create('div', content, null, 'anchor-split');
  const main = create('div', split, null, 'anchor-main');
  main.append(...children.filter(n => n.id !== 'suite-date-note'));
  const chartCard = create('section', main, null, 'anchor-chart-card');
  chartCard.setAttribute('aria-label', '历史证据图表');
  const chartNodes = [...main.children].filter(n => !['suite-readings'].includes(n.id) && !n.matches('.suite-details,.suite-footnote,.anchor-chart-card'));
  chartCard.append(...chartNodes);
  main.insertBefore(chartCard, main.querySelector('.suite-details'));
  const timeline = create('div', chartCard, null, 'anchor-timeline');
  chartCard.insertBefore(timeline, $('suite-range-note'));
  timeline.append($('suite-range-note'), $('suite-zoom-note'), document.querySelector('.suite-scrub'));
  const observation = create('output', document.querySelector('.suite-scrub'));
  observation.id = 'anchor-observation-date';
  observation.htmlFor = 'suite-slider';

  const panel = create('aside', split, null, 'anchor-parameter-panel');
  panel.id = 'anchor-parameter-panel';
  panel.setAttribute('aria-labelledby', 'anchor-parameter-title');
  const narrow = matchMedia('(max-width: 1100px)');
  panel.hidden = true;
  const panelHeading = create('div', panel, null, 'anchor-parameter-heading');
  const panelTitle = create('h2', panelHeading, '通道参数');
  panelTitle.id = 'anchor-parameter-title';
  const reset = create('button', panelHeading, '恢复默认', 'anchor-text-button');
  reset.type = 'button';
  const help = create('p', panel, '修改后自动应用，可恢复默认。', 'anchor-panel-help');
  const editorLabel = create('label', panel, '编辑指数', 'anchor-editor-label');
  const editor = create('select', editorLabel);
  editor.id = 'anchor-parameter-index';
  const algorithm = create('p', panel, '通道算法：固定百分比通道（各指数独立设置）', 'anchor-panel-help');
  panel.append($('single-parameters'), $('comparison-parameters'));
  $('comparison-parameters').open = true;
  const summary = create('div', panel, null, 'anchor-position-summary');
  summary.setAttribute('aria-live', 'polite');
  const feedback = create('p', panel, '', 'anchor-panel-feedback');
  feedback.setAttribute('role', 'status');
  const close = create('button', panel, '收起参数', 'anchor-panel-close');
  close.type = 'button';

  function setPanel(open) {
    panel.hidden = !open;
    parameters.setAttribute('aria-expanded', String(open));
    parameters.classList.toggle('active-toggle', open);
  }
  parameters.onclick = () => {
    setPanel(panel.hidden);
    if (!panel.hidden && matchMedia('(max-width:1100px)').matches) panel.scrollIntoView({behavior:'instant', block:'start'});
  };
  close.onclick = () => { setPanel(false); parameters.focus({preventScroll:true}); };
  setPanel(!panel.hidden);
  // Resizing must not undo the user's explicit choice to open the editor.
  let selectedCode = '', lastDetail = null, pendingApply, pendingForm;
  function applyPending() {
    clearTimeout(pendingApply);
    const form = pendingForm;
    pendingForm = null;
    if (!form?.isConnected) return;
    if (form.checkValidity()) form.requestSubmit();
    else feedback.textContent = '请检查参数范围。';
  }
  // Commit an edit in its original index context before a picker/tab rebuilds forms.
  document.addEventListener('click', event => {
    if (pendingForm && !pendingForm.contains(event.target) && event.target !== reset) applyPending();
  }, true);
  document.addEventListener('change', event => {
    if (event.target.matches('#single-picker,#anchor-parameter-index,#compare-options input')) applyPending();
  }, true);
  const enhanced = new WeakSet();
  function enhanceForm(form) {
    if (enhanced.has(form)) return;
    enhanced.add(form);
    const methodLabel = form.querySelector('select')?.closest('label');
    if (methodLabel) form.prepend(methodLabel);
    for (const input of form.querySelectorAll('input[type=number]')) {
      const label = input.closest('label');
      const field = input.name || input.id.replace('suite-', '');
      const slider = create('input', label, null, 'anchor-param-slider');
      slider.type = 'range';
      slider.min = input.min || '0'; slider.max = input.max || '5000';
      slider.step = field === 'window' ? '1' : '0.1';
      slider.setAttribute('aria-label', label.textContent.trim() + '滑块');
      const sync = () => {
        slider.max = input.max || '5000'; slider.value = input.value;
        for (const button of label.querySelectorAll('[data-period]')) button.setAttribute('aria-pressed', String(button.dataset.period === input.value));
      };
      input.addEventListener('input', sync);
      slider.addEventListener('input', () => { input.value = slider.value; input.dispatchEvent(new Event('input', {bubbles:true})); });
      if (field === 'window') {
        const quick = create('div', label, null, 'anchor-quick-periods');
        for (const days of [250, 1210, 1250]) {
          const button = create('button', quick, String(days)); button.type = 'button'; button.dataset.period = String(days);
          button.onclick = () => { input.value = days; input.dispatchEvent(new Event('input', {bubbles:true})); };
        }
      }
      sync();
    }
    form.addEventListener('input', event => {
      if (!event.target.matches('input[type=number]')) return;
      clearTimeout(pendingApply);
      pendingForm = form;
      feedback.textContent = '参数已调整，正在重算…';
      pendingApply = setTimeout(applyPending, 400);
    });
    form.querySelector('select')?.addEventListener('change', () => {
      for (const range of form.querySelectorAll('input[type=range]')) {
        const number = range.closest('label').querySelector('input[type=number]');
        range.max = number.max; range.value = number.value;
      }
      form.requestSubmit();
    });
    form.addEventListener('submit', () => { clearTimeout(pendingApply); pendingForm = null; feedback.textContent = '正在按当前参数读取计算结果…'; });
  }
  function showEditor() {
    selectedCode = editor.value;
    for (const form of $('comparison-forms').querySelectorAll('form')) form.hidden = form.dataset.code !== selectedCode;
    for (const row of document.querySelectorAll('#compare-readings tbody tr')) row.classList.toggle('is-editing', row.dataset.code === selectedCode);
    renderSummary();
  }
  function syncEditor() {
    const comparing = $('tab-compare').getAttribute('aria-selected') === 'true';
    editorLabel.hidden = !comparing; algorithm.hidden = !comparing;
    const forms = [...$('comparison-forms').querySelectorAll('form')];
    const existing = editor.value;
    if ([...editor.options].map(option => option.value).join(',') !== forms.map(form => form.dataset.code).join(',')) {
      editor.replaceChildren();
      for (const form of forms) { const option = create('option', editor, form.querySelector('strong').textContent); option.value = form.dataset.code; }
    }
    for (const form of forms) enhanceForm(form);
    if (forms.some(f => f.dataset.code === existing)) editor.value = existing;
    enhanceForm($('single-parameter-form'));
    selectedCode = comparing ? editor.value : $('single-picker').value;
    showEditor();
  }
  function renderSummary() {
    const comparing = $('tab-compare').getAttribute('aria-selected') === 'true';
    const code = comparing ? editor.value : $('single-picker').value;
    const name = comparing ? editor.selectedOptions[0]?.textContent : $('single-picker').selectedOptions[0]?.textContent;
    panelTitle.textContent = (name || '当前指数') + ' · 通道参数';
    if (!lastDetail || lastDetail.view !== (comparing ? 'compare' : 'single') || !lastDetail.codes.includes(code)) {
      summary.replaceChildren();
      create('p', summary, '等待当前指数的计算结果。');
      return;
    }
    const item = lastDetail.items.find(item => item.code === code);
    if (!item) return;
    panelTitle.textContent = item.name + ' · 通道参数';
    observation.value = lastDetail.date;
    summary.replaceChildren();
    create('strong', summary, '当前通道区间位置');
    create('span', summary, lastDetail.date, 'anchor-summary-date');
    create('p', summary, item.position);
    if (comparing) {
      const counts = create('div', summary, null, 'anchor-summary-counts');
      for (const [name, value] of Object.entries(lastDetail.counts)) create('span', counts, `${name} ${value}`);
    } else create('p', summary, `MA${item.window} · ${item.method === 'std' ? '标准差通道' : '固定百分比通道'}`, 'anchor-panel-help');
    feedback.textContent = '';
    for (const range of panel.querySelectorAll('input[type=range]')) {
      const number = range.closest('label').querySelector('input[type=number]');
      range.max = number.max; range.value = number.value;
      for (const button of range.closest('label').querySelectorAll('[data-period]')) button.setAttribute('aria-pressed', String(button.dataset.period === number.value));
    }
  }
  editor.onchange = showEditor;
  reset.onclick = () => { clearTimeout(pendingApply); pendingForm = null; const comparing = $('tab-compare').getAttribute('aria-selected') === 'true'; window.AnchorSuiteUI.resetParameters(comparing ? editor.value : $('single-picker').value); };
  $('single-picker').addEventListener('change', syncEditor);
  document.addEventListener('anchor-readings', event => { lastDetail = event.detail; syncEditor(); renderSummary(); });
  new MutationObserver(syncEditor).observe($('comparison-forms'), {childList:true});
  syncEditor();

  function closeMenu(restore = false) { menu.hidden = true; toggle.setAttribute('aria-expanded', 'false'); if (restore) toggle.focus(); }
  toggle.onclick = () => { menu.hidden = !menu.hidden; toggle.setAttribute('aria-expanded', String(!menu.hidden)); if (!menu.hidden) menu.querySelector('button')?.focus(); };
  menu.addEventListener('click', event => { if (event.target.closest('button')) closeMenu(true); });
  document.addEventListener('pointerdown', event => { if (!more.contains(event.target)) closeMenu(); if (!compare.contains(event.target)) compare.open = false; });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') { if (!menu.hidden) closeMenu(true); compare.open = false; } });
  let scheduled = false;
  function fit() {
    scheduled = false; closeMenu();
    bar.classList.remove('anchor-bar-tight');
    actions.insertBefore(guide, more); actions.insertBefore(update, more); more.hidden = true;
    const nodes = [sidebarToggle, title, tabs, index.hidden ? compare : index, date, latest];
    const width = n => n.getBoundingClientRect().width;
    const base = nodes.reduce((sum, n) => sum + width(n), 0) + width(parameters) + 8 * (nodes.length + 2);
    const available = bar.clientWidth - 32;
    if (base + width(guide) + width(update) + 16 > available) {
      more.hidden = false; menu.append(update);
      if (base + width(guide) + width(more) + 8 > available) menu.prepend(guide);
    }
    document.documentElement.style.setProperty('--anchor-bar-height', bar.getBoundingClientRect().height + 'px');
  }
  function schedule() { if (!scheduled) { scheduled = true; requestAnimationFrame(fit); } }
  new ResizeObserver(schedule).observe(bar);
  new MutationObserver(schedule).observe(index, {attributes:true, attributeFilter:['hidden']});
  window.addEventListener('resize', schedule);
  window.visualViewport?.addEventListener('resize', schedule);
  const updateCount = () => { compare.querySelector('summary').textContent = '对比指数 · 已选 ' + compare.querySelectorAll('input:checked').length + ' 只'; schedule(); };
  new MutationObserver(updateCount).observe($('compare-options'), {childList:true});
  compare.addEventListener('change', updateCount); updateCount(); schedule();
})();
