(function () {
  const STATUS_LABELS = {current:"最新有效",stale:"沿用旧版",review:"待核验",error:"失败",loading:"读取中",success:"更新完成"};
  function renderStatus(target, {state="review", summary="", detail="", href="/web/data-center.html", linkLabel="查看数据中心"} = {}) {
    const normalized = STATUS_LABELS[state] ? state : "review";
    target.replaceChildren();
    target.classList.add("status-compact");
    target.dataset.state = normalized;
    target.setAttribute("role", normalized === "error" ? "alert" : "status");
    target.setAttribute("aria-busy", String(normalized === "loading"));
    const badge = document.createElement("strong"); badge.className = "status-badge"; badge.textContent = STATUS_LABELS[normalized];
    const copy = document.createElement("span"); copy.className = "status-copy"; copy.textContent = summary;
    target.append(badge, copy);
    if (detail && detail !== summary) {
      const more = document.createElement("details"); more.className = "status-detail"; more.open = normalized === "error";
      const toggle = document.createElement("summary"); toggle.textContent = "原因与口径";
      const explanation = document.createElement("p"); explanation.textContent = detail;
      more.append(toggle, explanation); target.append(more);
    }
    if (href) { const link = document.createElement("a"); link.href = href; link.textContent = linkLabel; target.append(link); }
    return target;
  }
  window.DashboardStatus = {render:renderStatus};
  if (window.echarts && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    window.echarts.registerPreprocessor((option) => { option.animation = false; });
  }
  const strategies = [
    ["dividend-growth", "300红利 / 300成长（累计收益率）"],
    ["prism", "成长100R / 价值100R"],
    ["dividend-hs300", "300红利 / 沪深300"],
    ["growth-value-300", "300成长 / 300价值"],
    ["csi2000-hs300", "中证2000 / 沪深300"],
    ["nonferrous-chemical", "中证有色 / 中证化工"],
    ["banks-exbank-financial", "中证银行 / 非银金融"],
    ["dividend-growth-300", "300红利 / 300成长"],
    ["dividend-a-share", "中证红利 / 中证A股"],
    ["dividend-a-hk", "中证红利 / 港股通高股息"],
  ];
  window.DashboardNavigation = {strategies};
  const storageKey = "etf-dashboard-navigation";
  const icon = (path) => `<svg class="sidebar-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
  const chartIcon = icon('<path d="M3 18h18M5 15l4-5 4 3 6-7"/>');
  const flowIcon = icon('<path d="M4 7h16M4 17h16M8 4l-4 3 4 3M16 14l4 3-4 3"/>');
  const current = selected => selected ? ' aria-current="page"' : '';

  function loadState() {
    try { return JSON.parse(localStorage.getItem(storageKey) || "{}"); }
    catch (_) { return {}; }
  }

  function saveState(id, expanded) {
    const state = loadState();
    state[id] = expanded;
    try { localStorage.setItem(storageKey, JSON.stringify(state)); }
    catch (_) { /* Navigation still works when browser storage is unavailable. */ }
  }

  function renderNavigation(root) {
    const activeSection = root.dataset.activeSection || "rotation";
    const params = new URLSearchParams(location.search);
    const activeStrategy = root.dataset.activeStrategy || params.get("strategy") || "dividend-growth";
    const saved = loadState();
    const industryOpen = ["industry-rotation", "industry-strength"].includes(activeSection) || (saved.industryItems ?? false);
    root.classList.add("strategy-sidebar");
    root.setAttribute("aria-label", "ETF看板导航");
    root.innerHTML = `
      <button class="mobile-nav-toggle" type="button" aria-expanded="false" aria-controls="dashboard-nav-content"><span>投资分析看板</span><span aria-hidden="true">菜单</span></button>
      <nav id="dashboard-nav-content" class="dashboard-nav-content" aria-label="看板模块">
      <div class="sidebar-brand">${chartIcon}<span><small class="sidebar-kicker">A股 ETF</small><strong>投资分析看板</strong></span></div>
      <p class="sidebar-group-label">总览与数据</p>
      <a class="sidebar-standalone${activeSection === "overview" ? " active" : ""}" href="./overview.html"${current(activeSection === "overview")}>信息总览</a>
      <a class="sidebar-standalone${activeSection === "data-center" ? " active" : ""}" href="./data-center.html"${current(activeSection === "data-center")}>数据中心</a>
      <div class="sidebar-divider"></div>
      <p class="sidebar-group-label">策略看板</p>
      ${activeSection === "rotation" ? `<button class="strategy-item sidebar-feature${activeStrategy === "dividend-growth" ? " active" : ""}" type="button" data-strategy="dividend-growth"${current(activeStrategy === "dividend-growth")}>300红利 / 300成长（累计收益率）</button>` : `<a class="strategy-item sidebar-feature" href="./index.html?strategy=dividend-growth">300红利 / 300成长（累计收益率）</a>`}
      ${activeSection === "rotation" ? `<button class="strategy-item sidebar-feature${activeStrategy !== "dividend-growth" ? " active" : ""}" type="button" data-strategy="prism" data-broad-prism-entry${current(activeStrategy !== "dividend-growth")}>风格轮动三棱镜</button>` : `<a class="strategy-item sidebar-feature" href="./index.html?strategy=prism">风格轮动三棱镜</a>`}
      <section class="sidebar-section">
        <button class="sidebar-section-toggle" type="button" data-sidebar-toggle="industry-items" aria-controls="industry-items" aria-expanded="${industryOpen}">
          <span class="sidebar-chevron" aria-hidden="true">${industryOpen ? "⌄" : "›"}</span><span>行业轮动</span>
        </button>
        <div id="industry-items" class="sidebar-section-items"${industryOpen ? "" : " hidden"}>
          <a class="strategy-item${activeSection === "industry-rotation" ? " active" : ""}" href="./industry-rotation.html"${current(activeSection === "industry-rotation")}>行业三棱镜</a>
          <a class="strategy-item${activeSection === "industry-strength" ? " active" : ""}" href="./industry-strength.html"${current(activeSection === "industry-strength")}>行业强弱 RS</a>
        </div>
      </section>
      <a class="sidebar-standalone${activeSection === "nasdaq-premium" ? " active" : ""}" href="./nasdaq-premium.html"${current(activeSection === "nasdaq-premium")}>纳指100 ETF 溢价率</a>
      <a class="sidebar-standalone${activeSection === "anchor" ? " active" : ""}" href="./anchor.html"${current(activeSection === "anchor")}>五年之锚</a>
      <a class="sidebar-standalone fund-flow-link${activeSection === "fund-flow" ? " active" : ""}" href="./fund-flow.html"${current(activeSection === "fund-flow")}>${flowIcon}<span>沪深300 ETF资金流向</span></a>
      <div class="sidebar-divider"></div>
      <p class="sidebar-group-label">红利研究</p>
      <a class="sidebar-standalone${activeSection === "research" ? " active" : ""}" href="./dividend-research.html"${current(activeSection === "research")}>中证红利与国债</a>
      <a class="sidebar-standalone${activeSection === "bond-value" ? " active" : ""}" href="./bond-value.html"${current(activeSection === "bond-value")}>沪深300与国债</a>
      <div class="sidebar-divider"></div>
      <a class="sidebar-standalone${activeSection === "settings" ? " active" : ""}" href="./settings.html"${current(activeSection === "settings")}>设置</a>
      </nav>`;
  }

  const mainContent = document.querySelector(".dashboard-content");
  if (mainContent) {
    mainContent.id ||= "dashboard-main";
    mainContent.setAttribute("tabindex", "-1");
    if (!document.querySelector(".skip-link")) document.querySelector("main")?.insertAdjacentHTML("beforebegin", '<a class="skip-link" href="#dashboard-main">跳转到主要内容</a>');
  }
  document.querySelectorAll("[data-dashboard-navigation]").forEach(renderNavigation);
  const topbar = document.createElement("header");
  topbar.className = "app-topbar";
  document.body.prepend(topbar);
  const section = document.querySelector("[data-dashboard-navigation]")?.dataset.activeSection;
  const dependencies = {
    rotation: ["etf_prices"],
    overview: ["etf_prices", "index_prices"],
    "fund-flow": ["fund_flow"], anchor: ["index_prices"],
    research: ["index_prices"], "bond-value": ["index_prices", "bond_value"]
  };
  // Pages with a live, source-specific status render it themselves; keep one status strip.
  if (mainContent && dependencies[section] && !mainContent.querySelector('#data-status, #status')) {
    const summary = document.createElement("div");summary.className="data-summary";summary.setAttribute("role","status");summary.textContent="正在核对数据状态…";
    const heading = mainContent.querySelector(".page-hero");
    if (heading) heading.insertAdjacentElement("afterend",summary);else mainContent.prepend(summary);
    const loadSummary=()=>fetch("/api/data-center").then(response=>{if(!response.ok)throw Error("unavailable");return response.json()}).then(data=>{
      summary.replaceChildren();
      const currentStrategy=new URLSearchParams(location.search).get("strategy")||"dividend-growth";
      const ids=section==="rotation"?[currentStrategy==="dividend-growth"?"etf_prices":"index_prices"]:dependencies[section];
      for(const id of ids){
        const item=(data.datasets||[]).find(row=>row.id===id);if(!item)continue;
        const span=document.createElement("span");span.className="data-summary-item";
        const state=item.using_previous_release||item.freshness_status==="STALE"?"stale":item.publication_status==="FAILED"||item.validation_status==="FAILED"?"error":item.freshness_status==="CURRENT"&&item.validation_status==="VERIFIED"?"current":"review";
        span.dataset.state=state;
        const badge=document.createElement("strong");badge.className="status-badge";badge.textContent=STATUS_LABELS[state];
        const name=document.createElement("span");name.textContent=`${item.name} · 截至 ${item.latest_trade_date||"未知"}`;
        const link=document.createElement("a");link.href=`/web/data-center.html#dataset-${encodeURIComponent(id)}`;link.textContent="详情";
        span.append(badge,name,link);summary.append(span);
      }
      if(!summary.children.length)renderStatus(summary,{state:"review",summary:"数据状态尚未登记"});
    }).catch(()=>renderStatus(summary,{state:"error",summary:"数据状态暂不可读"}));
    loadSummary();window.addEventListener("dashboard:strategy-changed",loadSummary);
    if(section==="rotation")document.querySelectorAll("button[data-strategy]").forEach(button=>button.addEventListener("click",()=>setTimeout(loadSummary,0)));
  }
  document.querySelectorAll("[data-sidebar-toggle]").forEach(toggle => {
    toggle.addEventListener("click", () => {
      const target = document.getElementById(toggle.dataset.sidebarToggle);
      const expanded = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", String(!expanded));
      toggle.querySelector(".sidebar-chevron").textContent = expanded ? "›" : "⌄";
      target.hidden = expanded;
      const stateKey = {"rotation-items":"rotationItems", "industry-items":"industryItems"}[toggle.dataset.sidebarToggle];
      if (stateKey) saveState(stateKey, !expanded);
    });
  });
  document.querySelectorAll(".mobile-nav-toggle").forEach(toggle => {
    toggle.addEventListener("click", () => {
      const root = toggle.closest("[data-dashboard-navigation]");
      const expanded = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", String(!expanded));
      root.classList.toggle("mobile-nav-open", !expanded);
    });
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    document.querySelectorAll("[data-dashboard-navigation].mobile-nav-open").forEach(root => {
      root.classList.remove("mobile-nav-open");
      const toggle = root.querySelector(".mobile-nav-toggle");
      toggle?.setAttribute("aria-expanded", "false");
      toggle?.focus();
    });
  });
  document.querySelectorAll("[data-dashboard-navigation] .strategy-item").forEach(item => {
    item.addEventListener("click", () => {
      const root = item.closest("[data-dashboard-navigation]");
      if (item.matches("button[data-strategy]")) root.querySelectorAll("button[data-strategy]").forEach(button => {
        if (button === item) button.setAttribute("aria-current", "page");
        else button.removeAttribute("aria-current");
      });
      const toggle = root.querySelector(".mobile-nav-toggle");
      toggle?.setAttribute("aria-expanded", "false");
      root.classList.remove("mobile-nav-open");
    });
  });

  // The sidebar owns product navigation; the fixed header owns this page's controls.
  const sidebar = document.querySelector("[data-dashboard-navigation]");
  if (!sidebar || !mainContent) return;
  document.body.classList.add("dashboard-shell");
  const narrow = window.matchMedia("(max-width: 700px)");
  let desktopCollapsed = loadState().collapsed === true;
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "shell-sidebar-toggle";
  toggle.setAttribute("aria-controls", "dashboard-nav-content");
  toggle.innerHTML = icon('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>');
  topbar.append(toggle);

  const brand = sidebar.querySelector(".sidebar-brand");
  brand.innerHTML = '<a class="shell-brand-mark" href="./overview.html" aria-label="投资分析看板首页">EQ</a><span><small class="sidebar-kicker">A股 ETF</small><strong>投资分析看板</strong></span>';
  sidebar.prepend(brand);
  const scrim = document.createElement("button");
  scrim.type = "button";
  scrim.className = "shell-sidebar-scrim";
  scrim.setAttribute("aria-label", "收起菜单");
  scrim.tabIndex = -1;
  document.body.append(scrim);

  function setCollapsed(collapsed, persist = false) {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    document.documentElement.dataset.uiSidebarCollapsed=String(collapsed);
    document.body.classList.toggle("sidebar-overlay-open", narrow.matches && !collapsed);
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.setAttribute("aria-label", collapsed ? "展开侧边栏" : "收起侧边栏");
    toggle.title = collapsed ? "展开侧边栏" : "收起侧边栏";
    sidebar.querySelectorAll('[data-sidebar-toggle]').forEach(group => {
      const target = document.getElementById(group.dataset.sidebarToggle);
      const expanded = !collapsed && !target.hidden;
      group.setAttribute('aria-controls', target.id);
      group.setAttribute('aria-expanded', String(expanded));
      group.querySelector('.sidebar-chevron').textContent = expanded ? '⌄' : '›';
    });
    if (persist && !narrow.matches) {
      desktopCollapsed = collapsed;
      saveState("collapsed", collapsed);
    }
  }
  toggle.addEventListener("click", () => setCollapsed(!document.body.classList.contains("sidebar-collapsed"), true));
  scrim.addEventListener("click", () => setCollapsed(true));
  narrow.addEventListener("change", () => setCollapsed(narrow.matches || desktopCollapsed));
  setCollapsed(narrow.matches || desktopCollapsed);

  const paths = {
    overview: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
    'data-center': 'M4 5h16v14H4z M4 10h16 M10 10v9',
    'nasdaq-premium': 'M5 18L19 6 M7 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4 M17 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4',
    anchor: 'M12 3v16 M8 6h8 M4 13v3c0 6 16 6 16 0v-3 M2 15l2-2 2 2 M18 15l2-2 2 2',
    settings: 'M4 6h16 M4 12h16 M4 18h16 M8 3v6 M16 9v6 M10 15v6',
    'rotation-items': 'M3 19L12 4l9 15H3z',
    'industry-items': 'M4 20h16 M7 16v-5 M12 16V5 M17 16V8'
  };
  sidebar.querySelectorAll('.sidebar-standalone, .sidebar-feature, .sidebar-section-toggle').forEach(item => {
    const label = item.textContent.replace(/[⌄›]/g, '').trim();
    item.setAttribute('aria-label', label);
    item.title = label;
    const existingIcon = item.querySelector('svg');
    const chevron = item.querySelector('.sidebar-chevron');
    const text = document.createElement('span');
    text.className = 'sidebar-label';
    text.textContent = label;
    const key = item.dataset.sidebarToggle || item.getAttribute('href')?.match(/([\w-]+)\.html/)?.[1];
    item.replaceChildren();
    if (existingIcon) item.append(existingIcon);
    else item.insertAdjacentHTML('beforeend', icon(`<path d="${paths[key] || 'M4 7h16 M4 17h16 M8 4l-4 3 4 3 M16 14l4 3-4 3'}"/>`));
    item.append(text);
    if (chevron) item.append(chevron);
    if (item.dataset.sidebarToggle) {
      item.addEventListener('click', () => {
        if (document.body.classList.contains('sidebar-collapsed')) {
          setCollapsed(false, true);
          // The normal group handler runs after this capture listener.
          item.setAttribute('aria-expanded', 'false');
        }
      }, {capture: true});
    }
  });
  sidebar.addEventListener('click', event => {
    if (narrow.matches && event.target.closest('a, button[data-strategy]')) setCollapsed(true);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && document.body.classList.contains('sidebar-overlay-open')) {
      setCollapsed(true);
      toggle.focus();
    }
  });

  if (section !== 'anchor') {
    const header = mainContent.querySelector('.page-hero, .flow-heading');
    if (header) {
      // Keep the actual title and control nodes so page listeners and live titles work.
      const context = document.createElement('div');
      context.className = 'shell-page-context';
      header.querySelectorAll('.page-heading > p:not(.eyebrow)').forEach(node => context.append(node));
      if (context.childElementCount) header.before(context);
      header.classList.add('shell-page-header');
      topbar.append(header);
      if (section === 'fund-flow') header.append(mainContent.querySelector('.flow-toolbar'));
      if (section === 'dividend') header.append(mainContent.querySelector('.dividend-table .ui-panel-heading > div'));
    } else {
      const title = document.createElement('h1');
      title.className = 'shell-page-title';
      title.textContent = '信息总览';
      topbar.append(title);
      const overviewActions = mainContent.querySelector('.overview-update-actions');
      if (overviewActions) topbar.append(overviewActions);
    }
  }

  let lastHeaderHeight = 0;
  const measureHeader = () => {
    const height = Math.ceil(topbar.getBoundingClientRect().height);
    if (height === lastHeaderHeight) return;
    lastHeaderHeight = height;
    document.documentElement.style.setProperty('--app-header-height', `${height}px`);
  };
  new ResizeObserver(measureHeader).observe(topbar);
  measureHeader();
  // Existing ECharts views listen for resize, including when the sidebar changes width.
  let lastContentWidth = 0, contentResizeFrame = 0;
  new ResizeObserver(entries => {
    const width = Math.round(entries[0].contentRect.width);
    if (width === lastContentWidth) return;
    lastContentWidth = width;
    cancelAnimationFrame(contentResizeFrame);
    contentResizeFrame=requestAnimationFrame(()=>window.dispatchEvent(new Event('resize')));
  }).observe(mainContent);
})();
