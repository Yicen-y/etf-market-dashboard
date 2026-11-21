# D1 策略规则基线与参数分类

基线：Git `99892bbe067ed216a2770e5238a85f112c3c70cb`，2026-11-21。规则配置不得改变行情身份、收益口径、质量门禁、正式快照或来源资格。以下数值来自代码，不把文档中的案例价格当作默认交易阈值。

## 三个家族与实际调用链

| 家族 | 标的与发布数据 | 后端、前端 | 状态机 |
| --- | --- | --- | --- |
| 五年之锚 | `H20903`、`H00922`；另有 `NKY225_TEMP` 临时价格指数观察。主指数来自正式 Manifest 指向的指数快照，未解决 `BLOCKED` 质量问题从本地 SQLite 读取 | `scripts/anchor/api.py` → `domain.indicators` → `strategy.dca_states/rebalance_events` → 可选 `backtest.run_backtest`；`web/anchor.js` 请求 `/api/anchor/metrics`、`/events`、`/backtest` | 定投 `NORMAL → WAIT_RETURN_TO_MA → NORMAL`，数据缺口后 `BLOCKED_DATA`；事件确认后下一交易日或更晚执行。日经仅显示指标，不产生交易事件 |
| 普通三棱镜 | 成长100R/价值100R及 `scripts/config.py:53-62` 的 8 组策略；后端 `update_data.py:758-779` 在正式发布前计算并保存历史指标 | `prism_metrics.calculate_prism_metrics` → 指数快照 `records/strategyMetrics` → `web/app.js` 只消费后端指标。`rotation_overview.py` 从快照计算最近交叉提示 | 无交易状态机；总览仅记录上/下穿方向及持续天数，不产生订单 |
| 行业三棱镜 | `industry_total_return_sync.INDICES` 的 17 条及 H00922 相对 `881001.WI`；Wind 只取 `verification_status='PASS'` 的点位 | `industry_rotation.prism` 读 SQLite 并调用同一个 `calculate_prism_metrics`；`web/industry-rotation.js` 展示四图及相对观察文案 | 无交易状态机或回测；行业逐日缺口保留，不插值。首日以万得全A与行业共同覆盖区间为准 |

## 参数矩阵

| 家族 | 类别 | 现值与公式/行为 | 代码定位 |
| --- | --- | --- | --- |
| 五年之锚 | 指标计算 | MA 窗口 1250 交易日；上/下轨为 MA×(1±0.15)；偏离率 `P/MA−1`；RSI 90，以 90 个涨跌差初始化后 Wilder 平滑。缺失日不补值，窗口重新预热；0 涨 0 跌 RSI=50 | `scripts/anchor/domain.py:7-49`; `scripts/anchor/api.py:129-158` |
| 五年之锚 | 策略执行 | 偏离率严格 `>0.15` 暂停定投，`≤0` 恢复；下轨 `−0.15` 下穿及 MA 下穿、RSI 向上穿 57/70 产生再平衡事件。同日事件合并；信号后下一交易日或更晚成交。四方案 `DCA_ALWAYS/DCA_ANCHOR/REBAL_CALENDAR/REBAL_ANCHOR`；月首交易日定投，年或季首交易日定期再平衡；理论防守资产为零收益现金 | `scripts/anchor/strategy.py:5-65`; `scripts/anchor/backtest.py:35-149`; `scripts/anchor/api.py:165-198` |
| 五年之锚 | 观察告警 | 日经单日绝对涨跌 `>10%` 提示核验；质量冲突 `BLOCKED` 阻断受影响窗口。研究扩展：固定阈值试验 10/15/20/25/30%，滚动分位窗口 756、分位 0.8，训练 500／测试 242 交易日；这些不替代默认执行阈值 | `scripts/anchor/api.py:26-125,240-289`; `scripts/anchor/research.py:8-56` |
| 普通三棱镜 | 指标计算 | `A/B`；比值 242 日均线及样本标准差 `ddof=1`、布林带 ±2σ；40 交易日 A/B 收益差及 242 日均线；比值变化的 RSI14（Wilder）及 242 日均线。完整窗口才出值；交易日缺失保留空值，不前值填充 | `scripts/prism_metrics.py:50-128`; `scripts/update_data.py:758-779` |
| 普通三棱镜 | 策略执行 | **未实现**自动买卖/仓位/止损或正式交易状态机；无可确认的执行阈值 | `scripts/prism_metrics.py`; `scripts/rotation_overview.py` |
| 普通三棱镜 | 观察告警 | 总览八组交叉：比值穿 MA/上轨/下轨，40 日收益差穿 0/均线，RSI14 穿 50/30/70；最近 5 个交易日事件，等值方向 0，不生成买卖指令 | `scripts/rotation_overview.py:4-86`；五种图形用法见 `docs/1.三棱镜策略的用法说明.md`，均是观察解释 |
| 行业三棱镜 | 指标计算 | 与普通三棱镜共享上述公式和 242/40/14/2 参数；行业 `code/881001.WI`，H00922 使用原主指数价格表；仅使用 Wind 已标记 `PASS` 的日期，首尾行业有效点之间的缺口保留 | `scripts/industry_rotation.py:8-57`; `scripts/prism_metrics.py` |
| 行业三棱镜 | 策略执行 | **未实现**行业自动轮动、调仓或交易状态机；不设置行业统一买卖阈值 | `scripts/industry_rotation.py`; `web/industry-rotation.js` |
| 行业三棱镜 | 观察告警 | 40 日收益差大于／小于 0 的相对占优文案；图中布林、均线、RSI 50 为观察辅助。文档提到中证红利收益差 −10% 买入只是案例，**不是代码默认规则，待确认** | `web/industry-rotation.js:64-92,190-205`; `docs/1.三棱镜策略的用法说明.md` |

指标计算参数、策略执行参数和观察告警参数分别存储、校验与展示。五年之锚的现有 API 同时把 `upper_pct/lower_pct` 用于指标带和执行触发，基线模板显式保留这项绑定；未来若解除绑定须另行确认并重新做 Golden Baseline。回测金额、权重、佣金、滑点、日期和账户模式属于回测请求假设，不是三大家族的默认金融指标参数；研究阈值试验不是正式策略阈值。

回测请求现值：月投入 1000、初始现金 10000、权益目标权重 0.6、再平衡频率 `yearly`（可选 `quarterly`），佣金与滑点**必须显式传入**；可交易资产模式因缺少验证资料拒绝执行。这些均在 `scripts/anchor/api.py:163-183`，回测交易/估值在 `scripts/anchor/backtest.py:35-175`。研究窗口参数和固定阈值候选见 `scripts/anchor/api.py:239-289`；它们被模板归为观察研究，不能直接写成执行阈值。

## 数据资格与待确认规则

H00922 的 `PENDING_EVIDENCE`、Wind 881001.WI 响应中的收益口径 `UNCONFIRMED_IN_RESPONSE` 原样保留。规则版本只改变解释配置，不签发数据质量通过资格。行业或普通三棱镜的买卖、仓位、止损规则，及文档中红利 −10% 案例是否要转为告警，当前代码无法确认，D1 不设默认值。

## D1 版本语义与 D2 建议

三个家族各有默认模板 v0；策略 ID 为五年之锚的 `指数代码:回测模式`（2×4=8）、普通三棱镜 9 组、行业视图 17 条加 H00922。首次写入时把 v0 和每一后续版本的**完整有效值**固定到独立 SQLite。`scripts/strategy_rules.py` 提供 `catalog()`、`resolve_rules(path,family,strategy_id,version=None)`、`save_override(...,expected_version=)`、`history(...)`、`restore_version(...,source_version,expected_version=)`。仅可覆盖已登记参数；拒绝布尔值冒充数字、非有限值、越界值、数据身份和质量门禁字段。SQLite `BEGIN IMMEDIATE` 加预期版本检查防止并发覆盖。恢复通过复制旧版到**新版本**，不改写历史；即使代码模板以后变化，已保存的旧版有效值仍保持不变。只读解析不创建数据库，所有写入都必须显式提供 SQLite 路径。

**D1 配置版本是后端规则草案，尚未绑定现有正式计算与发布入口。**当前 API 的查询参数和已发布指标仍按原逻辑运行；非默认覆盖可解析、审阅、恢复，但不会暗中重算快照或改变页面信号。D2 接入时，应分别提供模板/有效值/历史只读接口与受保护的版本写入接口，并要求预期版本号；在展示三类参数差异、配置生效范围、Golden Baseline 和 H00922/Wind 证据状态后，才允许显式启用规则。改变金融指标窗口时须先解决已发布指标字段名 `*242` 与实际窗口不符的问题，不能让自定义窗口伪装成正式 242 日指标。

同一五年之锚家族模板包含完整规则词汇，但 `DCA_ALWAYS` 不使用暂停阈值，`REBAL_CALENDAR` 不使用事件阈值。D2 应按模式显示适用项，不能因参数在模板中存在就声称该模式已经使用它。

## Golden Baseline 与验收

`tests/fixtures/d1_golden_baseline.json` 在修改计算代码之前，从当前正式 Manifest 快照和数据库读取生成，固定快照 `20261120T214711-75d828f6` 的数据文件 SHA-256、数据库 SHA-256，并分别保存 9 组普通三棱镜（8 个已配置策略及成长100R/价值100R）、2 条五年之锚、17 条行业加 H00922 相对万得全A视图的全历史指标摘要。每组含首末日期、记录数、逐字段空值数量和完整行 SHA-256；五年之锚另固定质量状态、定投状态转换、再平衡事件和原始 provenance 摘要。两条指数各自四种回测模式在 2019-01-01 至 2021-12-31 的完整结果也固定为 8 个 SHA-256，并记录成交、信号和估值日数量。

`tests/test_strategy_rules_d1.py` 在临时目录复制正式指数快照与 SQLite，按默认模板重新调用现有计算函数，逐组对比这些固定摘要；还测试策略覆盖隔离、非法/跨类别参数、版本冲突、旧版本恢复和模板代码变更后历史有效值不漂移。基线输入将来变化时明确跳过该固定快照测试并要求人工刷新，不把历史期望悄悄重算。本轮 D1 专项 **8 项通过**；五年之锚、普通三棱镜、行业轮动及前端合同的相关隔离回归合计 **66 项通过**。未运行在线来源测试，也未运行全量测试。

正式 `data/etf_market.db` SHA-256 仍为 `4c7b3360af3c6078c06efa577c923a7e613b3fa7847f957328eb7f91da4a9276`；`data/current_manifest.json` 仍为 `722945072d90ef489a5d1870df04c47218e338b002a5a40dd816302879f8a1b2`。测试设置独立 `ETF_DATA_DIR`，规则版本只写入 `tmp_path/rules.db`；没有向正式 `jobs.db` 写入任务。

## D2 具体实施顺序（本轮未实施）

1. 增加受保护的读取接口：家族/策略清单、默认模板、当前有效配置、历史版本及两版差异；界面按指标计算、策略执行、观察告警三栏展示，逐项标注适用模式和数据证据状态。
2. 增加带 `expected_version` 的写入与恢复接口；先返回服务端校验及差异预览，再执行持久化。未经明确启用的版本仍为草案；版本号不代替数据快照 ID。
3. 为五年之锚的现有可调参数设计显式绑定；普通及行业三棱镜若允许改 242/40/14 等窗口，先设计不冒用旧字段名的新结果合同与隔离重算。观察告警由后端读取配置，不能通过前端自行引入交易信号。
4. 每个启用动作固定规则版本、数据快照/SQLite 证据、公式版本并重跑 Golden Baseline；H00922 `PENDING_EVIDENCE` 和 Wind 口径未确认状态维持原门禁。给配置界面和写入接口补权限、审计及并发测试后再考虑启用。
