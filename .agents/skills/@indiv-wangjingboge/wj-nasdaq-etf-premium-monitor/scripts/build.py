# -*- coding: utf-8 -*-
"""纳指ETF实时溢价率看板（望京博格版）生成器。

输入：data/history_monthly.json（五年月频）、data/quotes.json（实时快照）
输出：out/index.html（单文件看板）、out/data.json（供页面异步刷新）

口径：
  实时溢价率 = 最新成交价 / IOPV - 1
  历史溢价率 = 收盘价 / 当日单位净值 - 1（Wind「升贴水率」）
  两者差异通常在 0.1~0.3 个百分点，同向可比。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from config import FUNDS, SECTORS, CODE_MAP  # noqa: E402


def load(name):
    with open(os.path.join(BASE, "data", name), "r", encoding="utf-8") as f:
        return json.load(f)


def pct_rank(values, x):
    """x 在 values 中的百分位（含等于），返回 0-100。"""
    if not values or x is None:
        return None
    n = len(values)
    c = sum(1 for v in values if v <= x)
    return round(c * 100.0 / n, 1)


def fmt_scale(v):
    return round(v / 1e8, 1) if v else None


def build():
    monthly_doc = load("history_monthly.json")
    qu = load("quotes.json")

    monthly = monthly_doc["series"]
    quotes = qu["quotes"]
    trade_date = qu["meta"]["trade_date"]
    cur_month = trade_date[:7]

    rows = []
    for f in FUNDS:
        code = f["code"]
        q = quotes.get(code)
        # 当月值视为未完成，不计入分位基线（否则当前值会和自己比一次）
        hist = {k: v for k, v in monthly.get(code, {}).items() if k < cur_month}
        vals = sorted(hist.values())

        premium = None
        if q and q.get("iopv"):
            premium = round((q["price"] / q["iopv"] - 1) * 100, 2)

        rank = pct_rank(vals, premium)
        last_hist = None
        if hist:
            last_key = max(hist)
            last_hist = hist[last_key]

        rows.append({
            "code": code,
            "name": f["name"],
            "sector": f["sector"],
            "premium": premium,
            "rank": rank,
            "pct": q["pct"] if q else None,
            "price": q["price"] if q else None,
            "iopv": q["iopv"] if q else None,
            "amount": fmt_scale(q["amount"]) if q else None,
            "scale": fmt_scale(q["scale"]) if q else None,
            "hist_n": len(vals),
            "hist_last": last_hist,
            "time": q["time"] if q else None,
        })

    # 大类聚合：月度等权平均序列
    sectors = {}
    for sec, label in SECTORS.items():
        codes = [f["code"] for f in FUNDS if f["sector"] == sec]
        months = sorted({m for c in codes for m in monthly.get(c, {}) if m < cur_month})
        series = []
        for m in months:
            vs = [monthly[c][m] for c in codes if m in monthly.get(c, {})]
            if vs:
                series.append({"ym": m, "avg": round(sum(vs) / len(vs), 2), "n": len(vs)})

        cur_vals = [r["premium"] for r in rows if r["sector"] == sec and r["premium"] is not None]
        cur_avg = round(sum(cur_vals) / len(cur_vals), 2) if cur_vals else None
        hist_avgs = sorted(s["avg"] for s in series)

        sectors[sec] = {
            "key": sec,
            "label": label,
            "count": len(cur_vals),
            "curAvg": cur_avg,
            "max": max(cur_vals) if cur_vals else None,
            "min": min(cur_vals) if cur_vals else None,
            "rank": pct_rank(hist_avgs, cur_avg),
            "histMax": max(hist_avgs) if hist_avgs else None,
            "histMin": min(hist_avgs) if hist_avgs else None,
            "histMean": round(sum(hist_avgs) / len(hist_avgs), 2) if hist_avgs else None,
            "p20": sorted(hist_avgs)[int(len(hist_avgs) * 0.2)] if hist_avgs else None,
            "p50": sorted(hist_avgs)[int(len(hist_avgs) * 0.5)] if hist_avgs else None,
            "p80": sorted(hist_avgs)[int(len(hist_avgs) * 0.8)] if hist_avgs else None,
            "series": series,
            "points": len(hist_avgs),
        }

    # 按大类、溢价率降序
    order = {k: i for i, k in enumerate(SECTORS)}
    rows.sort(key=lambda r: (order[r["sector"]], -(r["premium"] or -999)))

    payload = {
        "meta": {
            "tradeDate": trade_date,
            "fetchedAt": qu["meta"]["fetched_at"],
            "curMonth": cur_month,
            "monthly": monthly_doc["meta"],
            "sectorLabels": SECTORS,
        },
        "rows": rows,
        "sectors": sectors,
        "monthly": monthly,
    }
    return payload


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>纳指ETF与标普ETF实时溢价率</title>
<style>
:root{
  --bg:#F5F4F0; --card:#FFFFFF; --line:#E4E1D9; --ink:#1D2125; --mute:#6B7280;
  --red:#B3261E; --orange:#C2410C; --amber:#9A6700; --green:#1A7F37; --blue:#0B6BCB;
}
*{box-sizing:border-box;margin:0;padding:0}
body{
  background:var(--bg); color:var(--ink);
  font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Segoe UI",sans-serif;
  font-size:14px; line-height:1.55; -webkit-font-smoothing:antialiased;
}
.wrap{max-width:1200px;margin:0 auto;padding:0 24px}
header.top{background:linear-gradient(180deg,#FFF 0%,#FCFBF8 100%);border-bottom:1px solid var(--line);padding:22px 0 18px}
.head-flex{display:flex;justify-content:space-between;align-items:flex-end;gap:20px;flex-wrap:wrap}
h1{font-size:32px;font-weight:800;letter-spacing:-.6px;line-height:1.25;color:var(--red)}
h1 span{color:#8C1B15}
.sub{color:var(--mute);font-size:12.5px;margin-top:7px}
.status{display:flex;align-items:center;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--mute)}
.status b{color:var(--ink);font-variant-numeric:tabular-nums;font-weight:600}
.dot{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--green);margin-right:5px;vertical-align:1px}
.btn{border:1px solid var(--line);background:#FFF;border-radius:8px;padding:6px 14px;font-size:12.5px;cursor:pointer;color:var(--ink);transition:.15s}
.btn:hover{background:#F3F2EE;border-color:#CFCBC1}
.btn.primary{background:var(--ink);color:#FFF;border-color:var(--ink)}
.btn.primary:hover{background:#33383D}
.btn-refresh{
  display:inline-flex;align-items:center;gap:7px;
  background:linear-gradient(180deg,#C7332A 0%,#B3261E 55%,#9C1E17 100%);
  color:#FFF;border:none;border-radius:11px;
  padding:11px 26px;font-size:15px;font-weight:700;letter-spacing:.3px;
  margin-left:6px;
  cursor:pointer;font-family:inherit;
  box-shadow:0 4px 14px rgba(179,38,30,.34),inset 0 1px 0 rgba(255,255,255,.22);
  transition:transform .12s,box-shadow .15s,filter .15s;
}
.btn-refresh:hover{filter:brightness(1.07);box-shadow:0 6px 20px rgba(179,38,30,.46),inset 0 1px 0 rgba(255,255,255,.25);transform:translateY(-1px)}
.btn-refresh:active{transform:translateY(0);box-shadow:0 2px 8px rgba(179,38,30,.4)}
.btn-refresh:disabled{opacity:.62;cursor:default;transform:none;filter:none}
.btn-refresh .ico{font-size:17px;line-height:1;display:inline-block}
.btn-refresh.spin .ico{animation:spin .9s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.chk{display:flex;align-items:center;gap:5px;cursor:pointer;user-select:none}
main{padding:24px 0 60px}
section{margin-bottom:26px}
.grid4{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:13px;padding:17px 18px}
.sector-card{cursor:pointer;transition:.15s;position:relative;overflow:hidden}
.sector-card:hover{box-shadow:0 2px 12px rgba(0,0,0,.06);transform:translateY(-1px)}
.sector-card.on{border-color:var(--ink);box-shadow:0 0 0 1px var(--ink) inset}
.sc-top{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px}
.sc-name{font-size:13px;font-weight:600;color:var(--mute)}
.sc-n{font-size:11px;color:#9CA3AF}
.sc-val{font-size:31px;font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:-1px;line-height:1.1}
.sc-unit{font-size:15px;font-weight:600;margin-left:2px}
.sc-meta{display:flex;justify-content:space-between;margin-top:9px;font-size:11.5px;color:var(--mute)}
.sc-rank{font-weight:600}
.bar{height:4px;background:#EDEBE5;border-radius:2px;margin-top:9px;overflow:hidden}
.bar>i{display:block;height:100%;border-radius:2px;transition:width .4s}
.panel{background:var(--card);border:1px solid var(--line);border-radius:13px;overflow:hidden}
.panel-hd{display:flex;justify-content:space-between;align-items:center;padding:15px 18px;border-bottom:1px solid var(--line);gap:12px;flex-wrap:wrap}
.panel-hd h2{font-size:14.5px;font-weight:700}
.panel-hd .hint{font-size:11.5px;color:var(--mute)}
.tabs{display:flex;gap:6px;flex-wrap:wrap}
.tab{border:1px solid var(--line);background:#FFF;border-radius:7px;padding:4px 11px;font-size:12px;cursor:pointer;color:var(--mute)}
.tab.on{background:var(--ink);color:#FFF;border-color:var(--ink)}
.chart-box{padding:6px 10px 4px}
#chart{width:100%;height:auto;aspect-ratio:1160/430;display:block}
.legend{display:flex;gap:22px;padding:2px 20px 16px;font-size:13px;color:var(--mute);flex-wrap:wrap}
.legend i{display:inline-block;width:16px;height:0;border-top-width:2px;border-top-style:solid;vertical-align:3px;margin-right:5px}
table{width:100%;border-collapse:collapse;font-size:17px}
thead th{
  text-align:right;font-weight:600;font-size:14.5px;color:var(--mute);
  padding:12px 14px;border-bottom:1px solid var(--line);white-space:nowrap;background:#FCFBF8;
}
thead th:first-child{text-align:left}
.th-note{display:block;font-size:12px;font-weight:400;color:#9CA3AF;margin-top:2px;letter-spacing:0}
.hm{display:none}
tbody td{padding:14px 14px;border-bottom:1px solid #F1EFE9;text-align:right;font-variant-numeric:tabular-nums}
tbody td:first-child{text-align:left;font-variant-numeric:normal}
tbody tr:hover{background:#FBFAF6}
tbody tr:last-child td{border-bottom:none}
.nm{font-weight:600;font-size:17px}
.cd{color:#9CA3AF;font-size:13px;margin-left:7px}
.tag{display:inline-block;font-size:10.5px;padding:1px 6px;border-radius:4px;background:#F0EEE8;color:var(--mute);font-weight:500}
.pill{display:inline-block;padding:3px 10px;border-radius:6px;font-weight:700;font-size:17px;font-variant-numeric:tabular-nums}
.p-red{background:#FCECEA;color:var(--red)}
.p-orange{background:#FDF0E6;color:var(--orange)}
.p-amber{background:#FBF3DE;color:var(--amber)}
.p-gray{background:#F1F0EC;color:#57606A}
.p-green{background:#EAF5EC;color:var(--green)}
.rk{display:flex;align-items:center;gap:7px;justify-content:flex-end}
.rk-bar{width:46px;height:4px;background:#EDEBE5;border-radius:2px;overflow:hidden;flex:none}
.rk-bar>i{display:block;height:100%}
.rk-num{font-size:14px;color:var(--mute);min-width:40px}
.up{color:var(--red)}
.down{color:var(--green)}
footer{border-top:1px solid var(--line);padding:20px 0 40px;color:var(--mute);font-size:11.5px;line-height:1.9}
footer b{color:#4B5058}
@media(max-width:900px){
  .grid4{grid-template-columns:repeat(2,1fr)}
  .wrap{padding:0 14px}
  h1{font-size:22px}
  .chart-box{overflow-x:auto;padding:6px 8px 2px}
  #chart{min-width:760px}
  .legend{font-size:12px;gap:14px}
  table{font-size:14px;table-layout:fixed}
  thead th{font-size:12px}
  thead th:nth-child(1){width:36%}
  thead th:nth-child(4){width:14%}
  thead th:nth-child(5){width:16%}
  thead th:nth-child(6){width:17%}
  thead th:nth-child(7){width:17%}
  .hd{display:none}
  .hm{display:inline}
  .nm{font-size:14px;white-space:normal;line-height:1.3}
  .cd{display:none}
  thead th,tbody td{padding:10px 5px}
  .pill{font-size:14px;padding:2px 6px}
  .rk{gap:5px}
  .rk-bar{width:26px}
  .rk-num{font-size:13px;min-width:34px}
  thead th:nth-child(2),tbody td:nth-child(2),
  thead th:nth-child(3),tbody td:nth-child(3),
  thead th:nth-child(8),tbody td:nth-child(8){display:none}
}
</style>
</head>
<body>
<header class="top">
  <div class="wrap head-flex">
    <div class="brand">
      <h1>纳指ETF与标普ETF <span>实时溢价率</span></h1>
      <p class="sub">纳指100 · 标普500 · 纳指科技 · 纳指生物 ｜ 境内 QDII ETF 溢价率与近五年分位（收盘口径，盘中运行时即为实时）</p>
    </div>
    <div class="status">
      <span><span class="dot"></span>行情日 <b id="mTrade"></b></span>
      <span>抓取 <b id="mFetch"></b></span>
      <button class="btn-refresh" id="btnRefresh"><span class="ico">⟳</span>刷新数据</button>
      <label class="chk"><input type="checkbox" id="autoRefresh"> 30s 自动刷新</label>
    </div>
  </div>
</header>

<main class="wrap">
  <section class="panel">
    <div class="panel-hd">
      <h2>实时溢价率明细</h2>
      <span class="hint">分位 = 当前溢价率在自身近五年月频样本中的位置，越高代表当前越贵、回撤风险越大</span>
    </div>
    <div style="overflow-x:auto"><table id="tbl"><thead><tr>
      <th>基金</th><th>交易价格</th><th>盘中净值</th><th><span class="hd">最新规模(亿)</span><span class="hm">规模(亿)</span></th><th>当日涨跌幅</th><th>溢价率</th>
      <th><span class="hd">溢价率五年分位<i class="th-note">越高风险越大</i></span><span class="hm">分位</span></th><th>成交额(亿)</th>
    </tr></thead><tbody></tbody></table></div>
  </section>

  <section>
    <div class="grid4" id="sectorCards"></div>
  </section>

  <section class="panel">
    <div class="panel-hd">
      <h2>近五年平均溢价率走势</h2>
      <div class="tabs" id="chartTabs"></div>
    </div>
    <div class="chart-box"><svg id="chart" viewBox="0 0 1160 430" preserveAspectRatio="xMidYMid meet"></svg></div>
    <div class="legend">
      <span><i style="border-color:#1D2125"></i>同类 ETF 等权平均</span>
      <span><i style="border-color:#B3261E;border-top-style:dashed"></i>80 分位</span>
      <span><i style="border-color:#9CA3AF;border-top-style:dashed"></i>50 分位（中位）</span>
      <span><i style="border-color:#1A7F37;border-top-style:dashed"></i>20 分位</span>
    </div>
  </section>

  <footer>
    <b>口径说明</b><br>
    1. 实时溢价率 = 交易价格 ÷ 盘中净值（IOPV）− 1；盘中净值为基金公司盘中实时估算净值。停牌、集合竞价或个别代码快照滞后时会有偏差。<br>
    2. 历史溢价率 = 收盘价 ÷ 当日单位净值 − 1（Wind「升贴水率」口径），与实时口径差约 0.1~0.3pp，同向可比。<br>
    3. 分位 = 当前值在近五年月度样本中的百分位；样本仅含该基金已上市期间，因此新基金样本更短。<br>
    4. 若基金发生份额折算 / 拆分，折算日溢价率会失真，已按 ±50% 外剔除。<br>
    5. 数据来源 Wind。QDII ETF 溢价率主要由外汇额度与场内供需驱动，高溢价意味着买入成本高于净值，赎回套利受限。<br>
    <span id="footMeta"></span>
  </footer>
</main>

<script>
const D = __PAYLOAD__;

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
$('#mTrade').textContent = D.meta.tradeDate;
$('#mFetch').textContent = (D.meta.fetchedAt || '').slice(5, 16).replace('T', ' ');

/* ---------- 大类卡片 ---------- */
let activeSector = 'NDX100';
function renderCards() {
  const wrap = $('#sectorCards');
  wrap.innerHTML = Object.values(D.sectors).map(s => {
    const c = hexColor(s.curAvg);
    return `<div class="card sector-card ${s.key === activeSector ? 'on' : ''}" data-k="${s.key}">
      <div class="sc-top"><span class="sc-name">${s.label}</span><span class="sc-n">${s.count} 只</span></div>
      <div class="sc-val" style="color:${c}">${num(s.curAvg)}<span class="sc-unit">%</span></div>
      <div class="sc-meta">
        <span>${s.count > 1 ? '区间 ' + num(s.min) + '% ~ ' + num(s.max) + '%' : '单只标的'}</span>
        <span class="sc-rank" style="color:${c}">五年分位 ${num(s.rank, 0)}%</span>
      </div>
      <div class="bar"><i style="width:${Math.max(2, s.rank)}%;background:${c}"></i></div>
    </div>`;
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
    `<button class="tab ${s.key === activeSector ? 'on' : ''}" data-k="${s.key}">${s.label}</button>`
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
      <td><span class="nm">${r.name}</span><span class="cd">${r.code}</span></td>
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

/* ---------- 刷新 ---------- */
const BTN_HTML = '<span class="ico">⟳</span>刷新数据';

async function refreshData() {
  const btn = $('#btnRefresh');
  btn.disabled = true;
  btn.classList.add('spin');
  btn.innerHTML = '<span class="ico">⟳</span>刷新中…';
  try {
    const res = await fetch('data.json?t=' + Date.now());
    if (!res.ok) throw new Error('no');
    const nd = await res.json();
    Object.assign(D, nd);
    boot();
  } catch (e) {
    btn.disabled = false;
    btn.classList.remove('spin');
    btn.innerHTML = '<span class="ico">⟳</span>重新载入页面';
    btn.title = '本地直开时无法异步取数，点此重载页面';
    setTimeout(() => location.reload(), 120);
    return;
  }
  btn.disabled = false;
  btn.classList.remove('spin');
  btn.innerHTML = BTN_HTML;
}

let timer = null;
function setAuto(on) {
  if (timer) { clearInterval(timer); timer = null; }
  if (on) timer = setInterval(refreshData, 30000);
}

/* ---------- 启动 ---------- */
function boot() {
  $('#mTrade').textContent = D.meta.tradeDate;
  $('#mFetch').textContent = (D.meta.fetchedAt || '').slice(5, 16).replace('T', ' ');
  renderCards(); renderTabs(); drawChart(activeSector); renderTable();
  const libAt = String((D.meta.monthly || {}).updated_at || (D.meta.monthly || {}).built_at || '').replace('T', ' ').slice(0, 16);
  $('#footMeta').innerHTML = `样本：${Object.keys(D.monthly).length} 只基金近五年月度观测，历史库本地存档（最近更新 ${libAt || '—'}），每次刷新只补新增月份。本页生成于 ${new Date().toLocaleString('zh-CN', { hour12: false })}。`;
}

$('#btnRefresh').addEventListener('click', refreshData);
$('#autoRefresh').addEventListener('change', e => {
  setAuto(e.target.checked);
  localStorage.setItem('etfAutoRefresh', e.target.checked ? '1' : '0');
});
if (localStorage.getItem('etfAutoRefresh') === '1') {
  $('#autoRefresh').checked = true;
  setAuto(true);
}
boot();
</script>
</body>
</html>
"""


def main():
    payload = build()
    outdir = os.path.join(BASE, "out")
    os.makedirs(outdir, exist_ok=True)

    js = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    html = HTML.replace("__PAYLOAD__", js)
    with open(os.path.join(outdir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    with open(os.path.join(outdir, "data.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

    print("OK out/index.html  %.1f KB" % (os.path.getsize(os.path.join(outdir, "index.html")) / 1024))
    for sec, s in payload["sectors"].items():
        print("  %-9s 当前 %6.2f%%  五年分位 %5.1f%%  样本 %d" % (
            s["label"], s["curAvg"], s["rank"], s["points"]))
    nulls = [r["name"] for r in payload["rows"] if r["premium"] is None]
    if nulls:
        print("  溢价率缺失：", "、".join(nulls))


if __name__ == "__main__":
    main()
