---
name: wj-nasdaq-etf-premium-monitor
display_name: 纳指ETF实时溢价率望京博格版
display_name_en: NDX & S&P 500 ETF Real-time Premium (WJ Bogle Edition)
version: 2.0.0
author: 望京博格
description: 纳指ETF实时溢价率看板（望京博格版）。跟踪境内 18 只 QDII ETF（纳指100 12 只、标普500 4 只、纳指科技 159509、纳指生物 513290）的实时溢价率，配近五年平均溢价率走势与历史分位，产出单文件 HTML 看板。历史数据全部存在本地 data/，每次刷新只取新增的月份与当日快照，不重取五年历史。当用户要看纳指ETF/标普500ETF 溢价率、QDII 溢价分位、额度紧张导致的溢价、或要更新溢价率看板时使用。
description_zh: 纳指ETF实时溢价率看板（望京博格版）。跟踪境内 18 只 QDII ETF（纳指100 12 只、标普500 4 只、纳指科技 159509、纳指生物 513290）的实时溢价率，配近五年平均溢价率走势与历史分位，产出单文件 HTML 看板。历史全部本地存档，刷新只取新增月份+当日快照，约 1 次接口调用；跨月补 1 个月度序列约 4 次调用。当用户要看纳指ETF/标普500ETF 溢价率、QDII 溢价分位、限购与额度紧张导致的溢价时使用。
description_en: A single-file HTML dashboard tracking real-time premium (price/IOPV-1) of 18 China-listed QDII ETFs on Nasdaq-100, S&P 500, Nasdaq Tech and Nasdaq Biotech, with 5-year average premium trend and historical percentile. All history is stored locally under data/; refresh only fetches the new months plus today's snapshot instead of re-pulling five years.
agent_created: true
---

# 纳指ETF实时溢价率望京博格版

跟踪境内 **18 只 QDII ETF** 的实时溢价率，配五年平均走势与历史分位。历史全部落本地，刷新只取新增。

| 大类 | 只数 | 代码 |
|---|---|---|
| 纳指100 | 12 | 513100 / 159941 / 159632 / 513300 / 513110 / 513390 / 159501 / 159513 / 159696 / 159660 / 159659 / 513870 |
| 标普500 | 4 | 513500 / 513650 / 159612 / 159655 |
| 纳指科技 | 1 | 159509 |
| 纳指生物 | 1 | 513290 |

产出 `out/index.html` 单文件看板（无 CDN、无外部依赖）：实时溢价率明细表 → 四类汇总卡片 → 五年平均溢价率走势图 → 口径脚注。手机上自动收敛成 5 列。

## 一、日常刷新（绝大多数情况）

```bash
cd ~/.workbuddy/skills/wj-nasdaq-etf-premium-monitor

python scripts/update.py status      # ① 看本地到哪一天、缺什么
python scripts/update.py plan        # ② 生成取数计划，只列缺口
# ③ 按计划取数（agent 调 Wind MCP），结果落成 data/_incoming.json
python scripts/update.py all data/_incoming.json   # ④ 合并 + 重出页面
```

**调用量**：平日 1 次（只取快照）；跨月第一次 4 次（快照 + 月频 3 次）。全量建库是 20 次。

`plan` 会直接告诉你每次调用的入参和问法模板，例如：

```
[1] 实时快照 · 1 次调用
    mcp__wind-fund-data__get_fund_price_indicators
    windcode = 18 只
[2] 月频 · 无需取数
    本地已到最近一个完整月份；2026-12-01 起再补新月度数
[3] 日频 · 跳过（快照已自动沉淀当日溢价率）
    本次预计 1 次接口调用（此前全量建库是 20 次）
```

## 二、增量机制（为什么不会重取历史）

| 机制 | 做法 |
|---|---|
| 本地是真源 | `data/history_monthly.json` 存 5 年月频，`data/history_daily.json` 存近端日频 |
| 只补缺口 | `plan` 比对本地最后一期与今日，只生成差额窗口；已结束的月份才补，当月不补 |
| 当月点不占额度 | 页面当月点直接用实时快照均值，月频库因此不用每天重取未完成的月份 |
| 快照即历史 | 每次刷新把 `交易价格/盘中净值-1` 沉淀进日频库，标 `provisional`；日后 Wind 日频到货自动转正 |
| 滚动窗口 | 月频只留最近 61 个月，日频只留 420 天，文件不会无限膨胀 |
| 可回滚 | 每次写入前备份到 `data/backup/`，同名保留最新 8 份 |
| 可审计 | `data/update_log.jsonl` 记录每次合并了多少点、覆盖多少、跳过多少；`data/snapshots.jsonl` 一行一天留档全量快照 |

## 三、取数口径（踩过的坑，别重犯）

1. **溢价率必须自己算**：`最新成交价 / IOPV - 1`。
   快照接口里的「贴水率」字段口径不明——513500 实算 10.74% 它返 5.95，159509 实算 41.6% 它返 32.0，系统性偏低，**不能用**。
2. **历史序列用「升贴水率」**：Wind `get_fund_performance` 的升贴水率 = 收盘价 / 当日单位净值 - 1，与实时口径（除以 IOPV）差 0.1~0.3pp，同向可比。
3. **单次返回约 100 行上限**：直接问五年日频会在 2022-04 静默截断。所以走「月频 60 期 + 近端日频」组合，单次问法最多 6 只。
4. **月频问法有讲究**：`每月最后一个交易日` 有效，`每周最后一个交易日` 直接无数据。
5. **159509 景顺**：Wind 月频返回的是每月**首个**交易日，与其他基金的月末点错位约 1 个月，已在 `meta.notes` 备案。
6. **159612 国泰标普500**：2025-01 缺一个月，Wind 本身无数据，`verify` 里按备案放过。
7. **513100 国泰**：2022-01-13 做过份额折算（5.19 → 1.015），当日溢价率失真，已在建库时剔除。
8. **搜基金要限定境内**：`search_funds` 不问「中国境内（沪深交易所）」会返回 QQQ / TQQQ；513500 反而漏在结果外，需手工补。
9. **周末/长假**：`plan` 检测到缺口里没有工作日会直接跳过日频，不必空跑接口。

## 四、目录

```
SKILL.md
scripts/config.py          基金池（18 只）、口径常量、裁剪阈值
scripts/update.py          增量引擎：status / plan / apply / build / verify
scripts/build.py           计算 + 生成看板（唯一必跑）
scripts/serve.py           本地静态服务（页面异步刷新用）
scripts/seed_history.py    首次建库：5 年月频底稿
scripts/seed_daily.py      首次建库：近端日频底稿
data/history_monthly.json  月频序列，18 只 × 最多 61 期
data/history_daily.json    日频序列，最新 420 天
data/quotes.json           实时快照（每次刷新覆盖）
data/snapshots.jsonl       快照逐日归档（append-only）
data/update_log.jsonl      合并审计流水（append-only）
data/backup/               写前备份，同名留 8 份
out/index.html             成品看板
out/data.json              页面异步刷新用的数据
```

## 五、命令速查

| 命令 | 作用 |
|---|---|
| `python scripts/update.py status` | 本地覆盖区间、每只基金期数、待补项、预估调用次数 |
| `python scripts/update.py plan` | 生成取数计划（人读）；`--json` 机器读；`--with-daily` 连 Wind 日频口径一起补 |
| `python scripts/update.py apply <file>` | 只合并，不重出页面 |
| `python scripts/update.py all <file>` | 合并 + 重出页面 |
| `python scripts/update.py build` | 只重出页面（改了样式后用） |
| `python scripts/update.py verify` | 自检：缺月、异常值、滚动窗口是否超限 |
| `python scripts/serve.py 8765` | 起本地服务，页面按钮可异步刷新 |

`incoming.json` 两种写法都认：

```json
{ "trade_date": "2026-11-06",
  "quotes":  {"513100.SH": {"price": 2.159, "iopv": 1.7797, "pct": -3.14,
                            "amount": 411774658, "scale": 19765601284.11}},
  "monthly": {"513100.SH": {"2026-11": 16.63}},
  "daily":   {"513100.SH": {"2026-11-06": 21.20}} }
```

或者直接把 Wind 接口的原始返回丢进去（`{"data": {"columns": [...], "rows": [...]}}`），脚本会自动识别列名并转成 quotes。

## 六、页面

- **实时溢价率明细**：18 只按大类 + 溢价率降序，列序 基金 / 交易价格 / 盘中净值 / 最新规模(亿) / 当日涨跌幅 / 溢价率 / 溢价率五年分位 / 成交额(亿)。分位越高越贵。
- **四类卡片**：当前均值、区间、五年分位，点击切换下方走势图的大类。
- **五年走势图**：同类等权平均，带 P20/P50/P80 分位虚线与当前值标签。
- **口径脚注**：写明实时与历史两个口径的差异。

`out/index.html` 直接双击可看；想让右上角「刷新数据」真的拉 `data.json`（而不是重载），先 `python scripts/serve.py` 再访问 `http://127.0.0.1:8765/`。

## 七、常见问题

**Q：为什么某只基金的样本期数比别的少？**
新基金上市晚，样本只含上市后月份。159696 易方达 2023-11 才有月频。

**Q：当月数据怎么不进分位？**
当月未走完，Wind 给的也不是月末值。分位基线只用已结束的月份（`build.py` 里按 `m < cur_month` 过滤），当月点用实时均值单独画在曲线末端。

**Q：能加新的 ETF 吗？**
改 `scripts/config.py` 的 `FUNDS`，然后对该只跑一次全量补库（`plan` 会把它列进 `backfill`）。

**Q：本地数据坏了怎么办？**
`data/backup/` 里有最近 8 次写入前的快照，直接覆盖回去；`verify` 会先告诉你坏在哪。
