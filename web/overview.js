(() => {
  const get = id => document.getElementById(id);
  const meta = get("overview-meta");
  const retry = get("overview-retry");
  const content = get("overview-content");
  const updateButton = get("overview-update");
  const updateStatus = get("overview-update-status");
  let overview;
  let updateJob = sessionStorage.getItem("overview-update-job");
  let updatePoll;
  let returnIndexState = "loading";
  let returnRequestSerial = 0;
  let returnValues = {};
  let allStrategies = false;

  function showUpdate(message, state = "running") {
    updateStatus.classList.remove("hidden");
    updateStatus.dataset.state = state;
    updateStatus.textContent = message;
  }

  async function pollUpdate() {
    if (!updateJob) return;
    try {
      const job = await fetchJson(`/api/jobs/${encodeURIComponent(updateJob)}/details`);
      window.OverviewUpdateProgress?.render(job);
      const done = ["SUCCEEDED", "PARTIAL", "FAILED"].includes(job.state);
      updateButton.disabled = !done;
      if (!done) {
        showUpdate(`正在增量更新 ETF、指数、行业、份额和资金流 · ${job.stage || "准备中"}。研究专题数据请在对应研究页刷新。`);
        updatePoll = setTimeout(pollUpdate, 2500);
        return;
      }
      const datasets = job.datasets || [];
      const failed = datasets.filter(row => !["PUBLISHED", "UPDATED", "NO_NEW_ROWS"].includes(row.state));
      const rs = datasets.find(row => row.dataset_id === "industry_strength");
      const rsMessage = rs?.state === "PUBLISHED" ? `行业 RS 已更新 ${rs.records_added ?? 0} 条`
        : rs?.state === "NO_NEW_ROWS" ? "行业 RS 无新增数据" : "行业 RS 未完成";
      const warning = failed.length || job.state !== "SUCCEEDED" || !rs || !["PUBLISHED", "NO_NEW_ROWS"].includes(rs.state);
      const label = warning ? "部分数据未完成" : "更新完成";
      showUpdate(`${label}：${datasets.length} 项有结果，${failed.length} 项需查看；${rsMessage}。研究专题数据请在对应研究页刷新。`,
                 warning ? "warning" : "ready");
      sessionStorage.removeItem("overview-update-job");
      updateJob = null;
      await load();
    } catch (error) {
      updateButton.disabled = false;
      window.OverviewUpdateProgress?.error(error.message);
      showUpdate(`更新状态读取失败：${error.message}。可到数据中心查看任务。`, "error");
    }
  }

  async function startUpdate() {
    updateButton.disabled = true;
    window.OverviewUpdateProgress?.starting();
    showUpdate("正在创建增量更新任务…");
    try {
      const response = await fetch("/api/jobs/overview-update", {method: "POST", cache: "no-store"});
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
      updateJob = payload.job_id;
      sessionStorage.setItem("overview-update-job", updateJob);
      clearTimeout(updatePoll);
      await pollUpdate();
    } catch (error) {
      updateButton.disabled = false;
      window.OverviewUpdateProgress?.error(error.message);
      showUpdate(`无法启动更新：${error.message}`, "error");
    }
  }

  const fallbackNames = {
    "480080": "成长100R", "480081": "价值100R", "H00821": "沪深300红利",
    "H00300": "沪深300", "H00918": "沪深300成长", "H00919": "沪深300价值",
    "932000CNY010": "中证2000", "H00811": "中证细分有色", "H00813": "中证细分化工",
    "H20180": "中证银行", "H20035": "沪深300非银金融", "H00922": "中证红利",
    "H20903": "中证A股", "H20915": "港股通高股息投资人民币全收益"
  };

  const date = value => {
    if (!value) return "—";
    const compact = String(value).match(/^(\d{4})(\d{2})(\d{2})$/);
    return compact ? `${compact[1]}-${compact[2]}-${compact[3]}` : String(value);
  };
  const number = (value, digits = 2) => value == null || value === "" || !Number.isFinite(Number(value)) ? "—" : Number(value).toFixed(digits);
  const percent = (value, digits = 2) => {
    if (value == null || value === "" || !Number.isFinite(Number(value))) return "—";
    const scaled = Number(value) * 100;
    return `${scaled > 0 ? "+" : ""}${scaled.toFixed(digits)}%`;
  };
  const percentagePoints = (value, digits = 2) => {
    if (value == null || value === "" || !Number.isFinite(Number(value))) return "—";
    const scaled = Number(value) * 100;
    return `${scaled > 0 ? "+" : ""}${scaled.toFixed(digits)} pp`;
  };

  function append(parent, tag, text) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    parent.append(node);
    return node;
  }

  function makeLink(parent, href, label) {
    const anchor = append(parent, "a", label);
    anchor.href = href;
    return anchor;
  }

  function strategyLink(parent, strategy, day, label) {
    const params = new URLSearchParams({strategy, snapshot_id:overview.snapshot_id});
    if (day) params.set("observed_date", day);
    return makeLink(parent, "./index.html?" + params, label);
  }

  function contextHref(path, values) {
    const params = new URLSearchParams(Object.entries(values).filter(([, value]) => value != null && value !== ""));
    return `${path}?${params}`;
  }

  async function fetchJson(path) {
    const response = await fetch(path, {cache: "no-cache"});
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
    return payload;
  }

  function visibleGroups() {
    const filter = get("overview-filter").value;
    return overview.groups.filter(group =>
      filter === "latest" ? group.events.some(event => event.date === overview.observation_date) :
      filter === "recent" ? group.events.length > 0 :
      filter === "quality" ? group.quality !== "完整" : true
    );
  }

  function renderStrategyCards() {
    const grid = get("overview-rows");
    const moreWrap = get("overview-strategy-more");
    const rankedGroups = visibleGroups().sort((a, b) => {
      const priority = group => group.events.some(event => event.date === overview.observation_date) ? 0 :
        group.events.length ? 1 : group.quality !== "完整" ? 2 : 3;
      return priority(a) - priority(b);
    });
    const groups = allStrategies ? rankedGroups : rankedGroups.slice(0, 6);
    grid.replaceChildren();
    moreWrap.replaceChildren();
    get("overview-group-count").textContent = `· ${overview.groups.length}组`;
    if (!groups.length) {
      append(grid, "p", "该筛选下没有匹配策略。").className = "overview-empty";
      return;
    }

    for (const group of groups) {
      const card = append(grid, "article");
      card.className = "overview-strategy-card";
      card.dataset.quality = group.quality === "完整" ? "complete" : "warning";

      const header = append(card, "div");
      header.className = "overview-strategy-head";
      const label = group.data_date;
      strategyLink(header, group.id, label, group.name).className = "overview-strategy-name";
      const quality = append(header, "span", group.quality === "完整" ? "完整" : "需核验");
      quality.className = "overview-quality";
      quality.dataset.state = group.quality === "完整" ? "complete" : "warning";

      const leader = group.spread == null ? "强弱暂不可用" : group.spread > 0 ?
        `${group.a_name || fallbackNames[group.a] || group.a}较强` : group.spread < 0 ?
          `${group.b_name || fallbackNames[group.b] || group.b}较强` : "近40日表现接近";
      append(card, "strong", leader).className = "overview-strategy-leader";

      const metrics = append(card, "div");
      metrics.className = "overview-strategy-metrics";
      const spread = append(metrics, "div");
      append(spread, "span", "40日收益差");
      const spreadValue = append(spread, "strong", percentagePoints(group.spread));
      spreadValue.dataset.polarity = group.spread > 0 ? "positive" : group.spread < 0 ? "negative" : "neutral";
      const distance = append(metrics, "div");
      append(distance, "span", "距MA242");
      append(distance, "strong", percent(group.distance));
      const rsi = append(metrics, "div");
      append(rsi, "span", "RSI14");
      append(rsi, "strong", number(group.rsi, 1));

      const stateLine = append(card, "div");
      stateLine.className = "overview-strategy-state-line";
      const triggeredToday = group.events.some(event => event.date === overview.observation_date);
      const state = group.events.length ? triggeredToday ? "当日触发" : "有历史触发" : "暂无触发记录";
      append(stateLine, "span", state).className = triggeredToday ? "is-triggered" : "";
      append(stateLine, "time", `数据日 ${date(group.data_date)}`).className = "overview-strategy-date";
    }

    if (rankedGroups.length > 6) {
      const more = append(moreWrap, "button", allStrategies ? "收起策略" : `展开全部${rankedGroups.length}组策略`);
      more.type = "button"; more.setAttribute("aria-expanded",String(allStrategies));
      more.className = "overview-strategy-more";
      more.addEventListener("click",()=>{allStrategies=!allStrategies;renderStrategyCards();});
    }
  }

  function renderReturnComparison() {
    const container=get("overview-etf");container.replaceChildren();
    const valid=value=>typeof value==="number"&&Number.isFinite(value);
    const limit=Math.max(.05,Math.ceil(Math.max(...Object.values(returnValues).flat().filter(valid).map(Math.abs),.01)/.05)*.05);
    for(const basis of ["etf","index"]) {
      const box=append(container,"section");box.className="overview-return-box";box.dataset.returnPanel=basis;
      box.dataset.state=basis==="index"?returnIndexState:"ready";
      const heading=append(box,"h3",basis==="etf"?"ETF 价格收益":"全收益指数收益");heading.id=`overview-return-${basis}`;box.setAttribute("aria-labelledby",heading.id);
      const values=returnValues[basis] || [null,null];
      const ready=values.every(valid), difference=ready?(values[1]-values[0])*100:null;
      const headline=append(box,"div");headline.className="briefing-return-difference";
      append(headline,"strong",ready?Math.abs(difference).toFixed(2):"—");
      append(headline,"span","个百分点");
      append(box,"p",!ready?(basis==="index"&&returnIndexState==="loading"?"正在读取指数数据…":basis==="index"&&returnIndexState==="unavailable"?"指数数据暂不可用":"该口径数据不足，暂不比较"):difference>0?"区间内红利领先成长":difference<0?"区间内成长领先红利":"区间内成长与红利收益持平").className="briefing-return-direction";
      const chart=append(box,"div");chart.className="briefing-return-chart";
      for(const [i,name] of ["成长","红利"].entries()) {
        const row=append(chart,"div");row.className="briefing-return-row";
        append(row,"span",name);
        const track=append(row,"div");track.className="briefing-return-track";
        const value=values[i];
        if(valid(value)) {const bar=append(track,"span");bar.className="briefing-return-bar";bar.style.width=`${Math.abs(value)/limit*50}%`;bar.style.left=`${value<0?50+value/limit*50:50}%`;bar.dataset.polarity=value>0?"positive":value<0?"negative":"neutral";}
        const output=append(row,"strong",percent(value));output.dataset.polarity=value>0?"positive":value<0?"negative":"neutral";
      }
      const axis=append(chart,"div");axis.className="briefing-return-axis";
      for(const label of [`−${(limit*100).toFixed(0)}%`,"0",`+${(limit*100).toFixed(0)}%`])append(axis,"span",label);
      append(box,"p",basis==="etf"?"ETF 按未复权收盘价计算，不含分红再投资。":"全收益指数按共同起止日点位计算，包含分红再投资。").className="overview-footnote";
    }
  }

  async function renderSourceStatus() {
    const state=get("briefing-source-state"),host=get("data-status");
    try {
      const payload=await fetchJson("/api/data-center");host.replaceChildren();
      const rows=["etf_prices","index_prices"].map(id=>(payload.datasets||[]).find(row=>row.id===id));
      let pending=0;
      for(const [i,row] of rows.entries()) {
        const verified=row&&!row.using_previous_release&&row.freshness_status==="CURRENT"&&row.validation_status==="VERIFIED";
        if(!verified)pending++;
        const item=append(host,"p");
        makeLink(item,`./data-center.html#dataset-${["etf_prices","index_prices"][i]}`,`${row?.name||["ETF 日收盘","指数日点位"][i]} · 数据日 ${date(row?.latest_trade_date)} · ${verified?"来源已核验":row?.using_previous_release||row?.freshness_status==="STALE"?"沿用旧版，需核验":row?.validation_status==="FAILED"||row?.publication_status==="FAILED"?"核验或发布失败":"来源待核验"}`);
      }
      state.textContent=pending?`${pending} 项来源待核验`:"2 项来源已核验";state.dataset.state=pending?"warning":"complete";
    } catch(error) {state.textContent="来源状态暂不可用";state.dataset.state="warning";host.textContent="来源状态读取失败，可进入数据中心查看。";}
  }

  async function renderReturns() {
    const serial=++returnRequestSerial, currentOverview=overview;
    returnIndexState="loading";
    const container = get("overview-etf");
    container.replaceChildren();
    const returns = overview.etf.returns || {};
    const growthEtf = returns["562310"];
    const dividendEtf = returns["512530"];
    const baseDate = overview.etf.base_date;
    const endDate = overview.etf.data_date;
    returnValues={etf:[growthEtf?.value??null,dividendEtf?.value??null],index:[null,null]};
    renderReturnComparison();
    get("etf-dates").textContent = `共同区间 ${date(baseDate)} 至 ${date(endDate)}`;

    try {
      const query = new URLSearchParams({
        codes: "H00821,H00918", start: baseDate, end: endDate,
        snapshot_id: overview.snapshot_id
      });
      const payload = await fetchJson(`/api/snapshot/index-view?${query}`);
      if(serial!==returnRequestSerial)return;
      if (payload.snapshot_id !== currentOverview.snapshot_id) throw new Error("快照日期已变化");
      const start = payload.records.find(row => row.tradeDate === baseDate);
      const end = payload.records.find(row => row.tradeDate === endDate);
      const totalReturn = code => {
        const role = payload.indexes?.[code]?.role;
        if (start?.values?.[code] == null || end?.values?.[code] == null) return null;
        const a = Number(start?.values?.[code]);
        const b = Number(end?.values?.[code]);
        if (!role?.includes("total_return") || !Number.isFinite(a) || !Number.isFinite(b) || !a) return null;
        return b / a - 1;
      };
      const growthReturn = totalReturn("H00918");
      const dividendReturn = totalReturn("H00821");
      returnIndexState="ready";
      returnValues.index=[growthReturn,dividendReturn];
      renderReturnComparison();
    } catch (error) {
      if(serial!==returnRequestSerial)return;
      returnIndexState="unavailable";
      renderReturnComparison();
      get("etf-dates").textContent = `共同区间 ${date(baseDate)} 至 ${date(endDate)} · 指数数据暂不可用`;
      console.warn("Overview index returns unavailable:", error);
    }
  }

  let industryRenderSerial = 0;
  async function renderIndustrySummary() {
    const serial = ++industryRenderSerial;
    const list = get("industry-rs-list");
    const ranking = get("industry-rs-type").value;
    try {
      const payload = await fetchJson(`/api/overview/industry-top3?ranking=${ranking}`);
      if (serial !== industryRenderSerial) return;
      const latestTradingDate = payload.latestTradingDate;
      const isCurrent = payload.observationDate && payload.observationDate === latestTradingDate;
      get("industry-rs-date").textContent = latestTradingDate ? `最近交易日 ${date(latestTradingDate)}` : "暂无交易日";
      const verification = payload.verificationStatus || "";
      get("industry-rs-status").textContent = !isCurrent ? (ranking === "OFFICIAL" ? "正式排名待更新" : "候选排名待更新") : ranking === "OFFICIAL"
        ? `正式排名 · ${verification.includes("WIND_POLICY") ? "含Wind单源政策准入" : verification.includes("MANUAL") ? "含人工批准" : "双源核验"}`
        : `候选排名 · ${verification === "PENDING_ADMISSION" ? "待人工核验 · " : "输入已准入 · "}仅供研究`;
      const leaders = isCurrent ? (payload.industries || []).slice(0, 3) : [];
      list.replaceChildren();
      if (!leaders.length) {
        const item = append(list, "li", ranking === "OFFICIAL" ? "最近交易日尚无正式排名；可切换查看候选排名" : "最近交易日暂无可计算候选排名");
        item.className = "overview-rs-empty";
        return;
      }
      get("overview-industry-strength-link").href = contextHref("./industry-strength.html", {code:leaders[0].swCode, observed_date:payload.observationDate, ranking:payload.rankingType, input_digest:leaders[0].inputDigest});
      for (const item of leaders) {
        const row = append(list, "li");
        row.className = "overview-rs-item";
        const heading = append(row, "div");
        heading.className = "overview-rs-heading";
        append(heading, "span", String(item.rank).padStart(2, "0")).className = "overview-rs-rank";
        append(heading, "strong", item.name);
        append(heading, "span", `RS ${number(item.rs, 1)}`).className = "overview-rs-value";
        const detail = append(row, "div");
        detail.className = "overview-rs-prism";
        if (item.prismStatus === "AVAILABLE") {
          const values = [["比值",number(item.ratio,3)],["MA242",number(item.ma242,3)],
                          ["偏离MA242",`${item.deviation >= 0 ? "+" : ""}${(item.deviation*100).toFixed(2)}%`]];
          for (const [label,value] of values) {
            const metric = append(detail,"span");
            append(metric,"small",label);
            append(metric,"strong",value);
          }
          const link = append(detail,"a","查看三棱镜 →");
          link.href = contextHref("./industry-rotation.html",{code:item.prismCode,observed_date:payload.observationDate});
          link.setAttribute("aria-label",`查看${item.name}对应中证指数的三棱镜`);
        } else {
          const reasons = {NO_MAPPING:"暂无对应的行业三棱镜",MAPPING_UNAVAILABLE:"映射指数尚未核实",
            SAME_DAY_MISSING:"同日三棱镜数据不可用",MA242_UNAVAILABLE:"MA242 尚未形成或历史数据缺失",QUALITY_BLOCKED:"三棱镜数据质量待核查"};
          append(detail,"span",reasons[item.prismStatus] || "三棱镜数据不可用").className = "overview-rs-unavailable";
        }
      }
    } catch (error) {
      if (serial !== industryRenderSerial) return;
      list.replaceChildren();
      append(list, "li", `行业排名暂不可用 · ${error.message}`);
      console.warn("Overview industry summary unavailable:", error);
    }
  }

  get("industry-rs-type").addEventListener("change", renderIndustrySummary);

  async function renderTopicSummaries() {
    await Promise.allSettled([renderIndustrySummary(), window.OverviewFlow.load(overview.observation_date)]);
  }

  async function load() {
    retry.classList.add("hidden");
    content.classList.add("hidden");
    meta.parentElement.dataset.state = "loading";
    meta.textContent = "正在读取已发布快照…";
    try {
      const payload = await fetchJson("/api/rotation/overview");
      overview = payload;
      overview.groups = Array.isArray(overview.groups) ? overview.groups : [];
      overview.etf = overview.etf || {};
      overview.groups.forEach(group=>{group.events=group.events||[];});
      const observationDate = date(overview.observation_date);
      get("overview-flow-link").href = contextHref("./fund-flow.html", {preset: "core_four", observed_date: observationDate});
      const incomplete = overview.groups.filter(group => group.quality !== "完整").length;
      get("overview-observation").textContent = date(overview.observation_date).replaceAll("-"," / ");
      get("briefing-weekday").textContent = /^\d{4}-\d{2}-\d{2}$/.test(observationDate) ? `${new Intl.DateTimeFormat("zh-CN",{weekday:"long"}).format(new Date(`${observationDate}T12:00:00`))} · 收盘` : "交易日待确认";
      get("overview-complete").textContent = overview.groups.length ? `${overview.groups.length - incomplete}/${overview.groups.length}` : "—";
      meta.textContent = `快照 ${overview.snapshot_id} · 指数观察日 ${date(overview.observation_date)}`;
      meta.parentElement.dataset.state = "ready";
      get("overview-snapshot").textContent = `快照 ${overview.snapshot_id} · 指标版本 ${overview.formula_version || "未记录"} · 事件规则 ${overview.rule_version || "未记录"}。指数策略使用各组有效交易日；ETF价格收益使用未复权收盘价。`;
      renderStrategyCards();
      content.classList.remove("hidden");
      await Promise.allSettled([renderReturns(), renderTopicSummaries(),renderSourceStatus(),window.OverviewMonitor.render(overview)]);
    } catch (error) {
      meta.textContent = `信息总览加载失败：${error.message}`;
      meta.parentElement.dataset.state = "error";
      retry.classList.remove("hidden");
    }
  }

  retry.addEventListener("click", load);
  updateButton.addEventListener("click", startUpdate);
  get("overview-filter").addEventListener("change", renderStrategyCards);
  get("briefing-source-state").addEventListener("click",()=>{get("briefing-sources").open=true;});
  get("industry-detail-toggle").addEventListener("click",event=>{const open=get("industry-rs-list").classList.toggle("show-prism");event.currentTarget.setAttribute("aria-expanded",String(open));});
  load();
  if (updateJob) pollUpdate();
})();
