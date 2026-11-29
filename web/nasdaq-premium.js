/* Adapted from wj-nasdaq-etf-premium-monitor; calculations remain in the skill output. */
(() => {
'use strict';

let D = null;

/* ---------- 工具 ---------- */
const $ = s => document.querySelector(s);
const pctColor = v => {
  if (v === null || v === undefined) return 'p-gray';
  if (v >= 20) return 'p-red';
  if (v >= 10) return 'p-orange';
  if (v >= 3) return 'p-amber';
  if (v >= 0) return 'p-gray';
  return 'p-green';
};
const hexColor = v => {
  if (v === null || v === undefined) return '#9CA3AF';
  if (v >= 20) return '#B3261E';
  if (v >= 10) return '#C2410C';
  if (v >= 3) return '#9A6700';
  if (v >= 0) return '#57606A';
  return '#1A7F37';
};
const num = (v, d = 2) => (v === null || v === undefined) ? '—' : Number(v).toFixed(d);
const signed = (v, d = 2) => (v === null || v === undefined) ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(d);

/* ---------- 头部 ---------- */


/* ---------- 大类卡片 ---------- */
let activeSector = 'NDX100';
function renderCards() {
  const wrap = $('#sectorCards');
  wrap.innerHTML = Object.values(D.sectors).map(s => {
    const c = hexColor(s.curAvg);
    return `<button type="button" aria-pressed="${s.key === activeSector}" class="card sector-card ${s.key === activeSector ? 'on' : ''}" data-k="${s.key}">
      <div class="sc-top"><span class="sc-name">${s.label}</span><span class="sc-n">${s.count} 只</span></div>
      <div class="sc-val" style="color:${c}">${num(s.curAvg)}<span class="sc-unit">%</span></div>
      <div class="sc-meta">
        <span>${s.count > 1 ? '区间 ' + num(s.min) + '% ~ ' + num(s.max) + '%' : '单只标的'}</span>
        <span class="sc-rank" style="color:${c}">五年分位 ${num(s.rank, 0)}%</span>
      </div>
      <div class="bar"><i style="width:${Math.max(2, s.rank)}%;background:${c}"></i></div>
    </button>`;
  }).join('');
  wrap.querySelectorAll('.sector-card').forEach(el => {
    el.addEventListener('click', () => {
      activeSector = el.dataset.k;
      renderCards();
      renderTabs();
      drawChart(activeSector);
    });
  });
}

/* ---------- 图表 ---------- */
function renderTabs() {
  $('#chartTabs').innerHTML = Object.values(D.sectors).map(s =>
    `<button type="button" aria-pressed="${s.key === activeSector}" class="tab ${s.key === activeSector ? 'on' : ''}" data-k="${s.key}">${s.label}</button>`
  ).join('');
  $('#chartTabs').querySelectorAll('.tab').forEach(b => {
    b.addEventListener('click', () => {
      activeSector = b.dataset.k;
      renderCards(); renderTabs(); drawChart(activeSector);
    });
  });
}

function drawChart(key) {
  const s = D.sectors[key];
  const svg = $('#chart');
  svg.setAttribute('aria-label', s.label + '近五年平均溢价率走势，当前' + num(s.curAvg) + '%');
  const W = 1160, H = 430, L = 66, R = 106, T = 42, B = 54;
  const pts = s.series.map(p => ({ ym: p.ym, v: p.avg, n: p.n }));
  if (s.curAvg !== null) {
    // 月频库里若已含当月（增量合并进来的临时值），用实时均值就地替换，避免同月两个点
    const last = pts[pts.length - 1];
    if (last && last.ym === D.meta.curMonth) { last.v = s.curAvg; last.n = s.count; last.cur = true; }
    else pts.push({ ym: D.meta.curMonth, v: s.curAvg, n: s.count, cur: true });
  }
  if (!pts.length) { svg.innerHTML = '<text x="580" y="200" text-anchor="middle" font-size="15" fill="#9CA3AF">无数据</text>'; return; }

  const vals = pts.map(p => p.v);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (s.p20 !== null) { lo = Math.min(lo, s.p20); hi = Math.max(hi, s.p80); }
  const pad = Math.max(1.5, (hi - lo) * 0.12);
  lo -= pad; hi += pad;
  const iw = W - L - R, ih = H - T - B;
  const x = i => L + (pts.length === 1 ? iw / 2 : i * iw / (pts.length - 1));
  const y = v => T + ih - (v - lo) / (hi - lo) * ih;

  let out = '';
  // 反白底板，避免网格线穿过文字
  out += `<rect x="0" y="0" width="${W}" height="${H}" fill="#FFF"/>`;

  // 水平网格 + y 轴标签（整步长）
  const span0 = hi - lo;
  const rawStep = span0 / 4;
  const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const nz = rawStep / mag;
  const step = mag * (nz <= 1.5 ? 1 : nz <= 3 ? 2 : nz <= 7 ? 5 : 10);
  let firstTick = true;
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    const yy = y(v);
    out += `<line x1="${L}" y1="${yy}" x2="${W - R}" y2="${yy}" stroke="#EFEDE7" stroke-width="1"/>`;
    out += `<text x="${L - 14}" y="${yy + 5}" text-anchor="end" font-size="14" fill="#8A9099" font-variant-numeric="tabular-nums">${v.toFixed(0)}%</text>`;
    firstTick = false;
  }
  // y 轴单位说明
  out += `<text x="${L - 14}" y="${T - 16}" text-anchor="end" font-size="13" fill="#A8ADB4">溢价率</text>`;

  // 分位线（标签避让）
  const usedY = [];
  const pline = (v, c, txt) => {
    if (v === null || v === undefined) return '';
    const ly = y(v);
    if (ly < T || ly > T + ih) return '';
    let ty = ly;
    usedY.forEach(u => { if (Math.abs(ty - u) < 20) ty = u + 20; });
    usedY.push(ty);
    return `<line x1="${L}" y1="${ly}" x2="${W - R}" y2="${ly}" stroke="${c}" stroke-width="1.3" stroke-dasharray="6 5" opacity=".6"/>` +
      `<line x1="${W - R + 4}" y1="${ty}" x2="${W - R + 14}" y2="${ty}" stroke="${c}" stroke-width="2"/>` +
      `<text x="${W - R + 20}" y="${ty + 5}" font-size="14" font-weight="600" fill="${c}" font-variant-numeric="tabular-nums">${txt} ${v.toFixed(1)}</text>`;
  };
  out += pline(s.p80, '#B3261E', 'P80');
  out += pline(s.p50, '#9CA3AF', 'P50');
  out += pline(s.p20, '#1A7F37', 'P20');

  // 面积 + 折线
  const line = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join(' ');
  out += `<defs><linearGradient id="g1" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="#1D2125" stop-opacity=".17"/>
    <stop offset="100%" stop-color="#1D2125" stop-opacity="0"/>
  </linearGradient></defs>`;
  out += `<path d="${line} L${x(pts.length - 1).toFixed(1)},${T + ih} L${L},${T + ih} Z" fill="url(#g1)"/>`;
  out += `<path d="${line}" fill="none" stroke="#1D2125" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>`;

  // 底部基线
  out += `<line x1="${L}" y1="${T + ih}" x2="${W - R}" y2="${T + ih}" stroke="#D8D3C8" stroke-width="1.2"/>`;

  // x 轴年份刻度（间距不足则跳过）
  let lastYear = pts[0].ym.slice(0, 4);
  let lastX = -999;
  pts.forEach((p, i) => {
    const yr = p.ym.slice(0, 4);
    if (yr !== lastYear) {
      lastYear = yr;
      const px = x(i);
      if (px - lastX < 64) return;
      lastX = px;
      out += `<line x1="${px}" y1="${T + ih}" x2="${px}" y2="${T + ih + 6}" stroke="#CFCBC1" stroke-width="1.2"/>`;
      out += `<text x="${px}" y="${H - 22}" text-anchor="middle" font-size="14" fill="#8A9099" font-variant-numeric="tabular-nums">${yr}</text>`;
    }
  });

  // 当前点 + 数值标签（带白底，避免压线）
  const lp = pts[pts.length - 1];
  const cx = x(pts.length - 1), cy = y(lp.v);
  const col = hexColor(lp.v);
  const label = `${lp.v.toFixed(1)}%`;
  const tw = label.length * 9.8;
  let ly2 = cy - 18;
  if (ly2 - 20 < T - 4) ly2 = cy + 36;
  out += `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${T + ih}" stroke="${col}" stroke-width="1.2" stroke-dasharray="4 4" opacity=".45"/>`;
  out += `<rect x="${cx - 20 - tw - 10}" y="${ly2 - 19}" width="${tw + 18}" height="27" rx="7" fill="#FFF" stroke="${col}" stroke-opacity=".4"/>`;
  out += `<text x="${cx - 20}" y="${ly2}" text-anchor="end" font-size="16" font-weight="700" fill="${col}" font-variant-numeric="tabular-nums">${label}</text>`;
  out += `<circle cx="${cx}" cy="${cy}" r="5.5" fill="#FFF" stroke="${col}" stroke-width="3"/>`;

  svg.innerHTML = out;
}

/* ---------- 明细表 ---------- */
function renderTable() {
  const tb = $('#tbl tbody');
  tb.innerHTML = D.rows.map(r => {
    const pc = pctColor(r.premium);
    const rk = r.rank === null ? '—' : num(r.rank, 0) + '%';
    const rkc = r.rank === null ? '#9CA3AF' : hexColor(r.premium);
    return `<tr>
      <td><span class="nm">${r.name}</span><span class="cd">${r.code}</span><span class="quote-time">${r.time ? `<time datetime="${r.time}" title="${r.time}"><span class="quote-date">${r.time.slice(0,10)} </span>${r.time.slice(11,19)}</time>` : "源时间未知"}${D.meta.tradingStatus?.[r.code] ? `<span class="quote-status" title="${D.meta.tradingStatus[r.code]}"> · ${D.meta.tradingStatus[r.code].split("（")[0]}</span>` : ""}</span></td>
      <td>${num(r.price, 3)}</td>
      <td>${num(r.iopv, 4)}</td>
      <td>${num(r.scale, 1)}</td>
      <td class="${r.pct === null || r.pct >= 0 ? 'up' : 'down'}">${signed(r.pct)}%</td>
      <td><span class="pill ${pc}">${signed(r.premium)}%</span></td>
      <td><div class="rk"><span class="rk-bar"><i style="width:${Math.max(2, r.rank || 0)}%;background:${rkc}"></i></span><span class="rk-num">${rk}</span></div></td>
      <td>${num(r.amount, 2)}</td>
    </tr>`;
  }).join('');
}


/* Read the skill artifact on every reload. Keep the last successful view on error. */
async function refreshData() {
  const btn = $('#btnRefresh');
  if (btn.disabled) return;
  const status = $('#snapshotStatus');
  btn.disabled = true;
  btn.textContent = '读取中…';
  status.textContent = D ? '正在读取最新计算快照…' : '正在读取技能计算快照…';
  status.dataset.state = 'loading';
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const res = await fetch('/api/nasdaq-premium/dashboard', {cache:'no-store', signal:controller.signal});
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const next = await res.json();
    if (!next.meta?.tradeDate || !Array.isArray(next.rows) || !next.rows.length || !next.sectors?.NDX100 || !next.monthly) throw new Error('快照格式无效');
    D = next;
    boot();
    status.textContent = `已载入 ${D.rows.length} 只ETF的计算快照。重新载入仅读取已计算结果；新的Wind行情需运行技能更新。`;
    status.dataset.state = 'ready';
  } catch (error) {
    status.textContent = `快照读取失败（${error.name === 'AbortError' ? '请求超时' : error.message}）。${D ? '仍显示上次成功读取的 ' + D.meta.tradeDate + ' 快照，可重试。' : '请确认项目服务已启动且技能已生成看板，然后重试。'}`;
    status.dataset.state = 'error';
  } finally {
    clearTimeout(timeout);
    btn.disabled = false;
    btn.textContent = '重新载入快照';
  }
}
let timer = null;
function setAuto(on) {
  if (timer) clearInterval(timer);
  timer = on ? setInterval(refreshData,30000) : null;
}
function boot() {
  $('#mTrade').textContent = D.meta.tradeDate;
  $('#mFetch').textContent = (D.meta.fetchedAt || '—').replace('T',' ').slice(0,19);
  $('#snapshotContent').hidden = false;
  renderCards(); renderTabs(); drawChart(activeSector); renderTable();
  const note = $('#snapshotNote');
  note.replaceChildren();
  for (const text of D.meta.snapshotNotes || ['溢价率按交易价格 ÷ IOPV − 1计算；行情源时间见基金明细。']) {
    if (text.includes('页面刷新')) continue;
    const p = document.createElement('p'); p.textContent = text; note.append(p);
  }
  note.hidden = !note.children.length;
  const months = Object.values(D.monthly).flatMap(bucket => Object.keys(bucket)).filter(m => m < D.meta.curMonth).sort();
  $('#historyNotes').textContent = `6. 历史基线为已完成月份，截至 ${months.at(-1) || '—'}。159509采用月初观测，与其他基金月末点存在时间差；159612的2025-01缺值保留为空。`;
  $('#footMeta').textContent = `样本：${Object.keys(D.monthly).length}只基金，各基金样本仅包含上市后的可用月份。数据来源于万得 Wind 金融数据服务。`;
}
$('#btnRefresh').addEventListener('click',refreshData);
$('#autoRefresh').addEventListener('change',e=> {
  setAuto(e.target.checked);
  try { localStorage.setItem('nasdaqSkillAutoRefresh',e.target.checked ? '1' : '0'); } catch {}
});
try {
  if (localStorage.getItem('nasdaqSkillAutoRefresh') === '1') {
    $('#autoRefresh').checked = true; setAuto(true);
  }
} catch {}
window.addEventListener('pagehide',()=>setAuto(false),{once:true});
refreshData();

})();
