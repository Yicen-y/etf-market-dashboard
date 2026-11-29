# 项目知识

更新日期：2026-11-28（Asia/Shanghai）。维护要求见 [AGENT.md](../AGENT.md)，执行记录见 [build_log.md](build_log.md)。

## 项目资料入口

- 项目介绍、本地运行方式和数据更新流程：[README.md](../README.md)。
- 部署说明：[docs/engineering-v2/04-deployment.md](../docs/engineering-v2/04-deployment.md)。

## 已确认的文档约定

- 2026-11-28：按用户要求，项目知识统一维护于 `context/context.md`，项目执行日志维护于现有的 `context/build_log.md`。
- 规则正文维护于根目录 `AGENT.md`；`AGENTS.md` 作为 Codex 默认识别的入口，指向规则正文。官方依据与适用边界见 [AGENT.md](../AGENT.md)。

## 纳指 ETF 溢价率的数据与页面边界

- 2026-11-29续跑进度：Wind曾恢复可取数，本轮新增3,610条逐日IOPV复算，累计6,781条全部在0.01个百分点内吻合，尚有8,478条分母证据不足。134/307个窗口已尝试（121可解析、12无数据、1额度不足），173个尚未请求；再次收到积分不足后停止外部调用。12个窄字段补查请求已保存为审计目录的 `iopv-only-retry-tasks.json`，完整核验仍未完成，详见同目录README及full-audit.json。
- 用户确认的统计口径（2026-11-28）：纳指ETF溢价率统计统一采用 IOPV（用户所写 IPOV 按 IOPV 理解），公式为 `(同一交易日 ETF 未复权收盘价 / 同一交易日 IOPV - 1) × 100%`。单位、基金代码和交易日期必须匹配；不可用 NAV、复权收盘价、跨日 IOPV 或供应商定义不明的“折溢价率”替代。聚合、分位和趋势图只纳入日期与分母证据齐全的 IOPV 序列，披露样本数及缺失范围。
- 该选择定义本项目的目标口径，不代表旧记录或技能数据已经满足。完成历史逐日复算并说明缺口前，`UNKNOWN` / `PENDING_BASIS` 候选和声称使用 NAV 的技能月频序列不能直接作为 IOPV 统计真源；仪表板现有月频类别走势因此需要按该口径重建或明确标注旧口径。
- 核实日期：2026-11-28；状态：已核实（代码及本地文件、数据库只读查询）。
- 当前页面读取技能生成的 `out/data.json`，展示纳指100、标普500、纳指科技、纳指生物四类的月度等权平均走势；尚无单只 ETF 历史曲线切换或多只叠加交互。入口依据：[server.py](../server.py)、[web/nasdaq-premium.js](../web/nasdaq-premium.js)。
- 技能单只 ETF 的月频、近端日频历史分别保存于 `.agents/skills/@indiv-wangjingboge/wj-nasdaq-etf-premium-monitor/data/history_monthly.json` 和同目录 `history_daily.json`；当前均含18只基金。技能使用 JSON 文件维护历史，没有将这套历史直接写入 SQLite。机制依据：[技能说明](../.agents/skills/@indiv-wangjingboge/wj-nasdaq-etf-premium-monitor/SKILL.md)。
- 另有独立的 SQLite 历史采集链路，保存12只纳指100 ETF 的原始历史候选值，表为 `nasdaq_wind_premium_candidates`，接口为 `/api/nasdaq-premium/series?code=513100.SH`；当前技能页面不使用该接口。这些记录的分母口径仍标注 `UNKNOWN` / `PENDING_BASIS`，不能视为与技能历史已统一口径。依据：[采集代码](../scripts/nasdaq_wind_premium.py)、[查询代码](../scripts/nasdaq_premium_view.py)。
- 2026-11-28重新核验：全部15,259条旧记录的307份原始响应通过哈希和重解析检查；12只ETF的2026-11-20样本均匹配收盘价/IOPV，与同日NAV口径明显不同。批量历史窗口已取得3,171个可复算点，均在0.01个百分点内吻合IOPV公式；仍有12,088条未取得充分分母证据，Wind返回账户积分不足后已停止外部请求。不能把局部结果推广为全历史分母已确认，旧库状态保持原样。
- 技能的“历史=收盘价/当日单位净值”说明不能作为旧库分母的直接证据：303个非临时日频重叠点仅1点与旧库一致，546个月末对应点仅7点一致。尚未独立证明整套技能历史正确或错误，不自动覆盖旧值。核验依据、原始取数响应、逐日明细及断点续跑方法见[审计报告](../reports/nasdaq-premium-audit/2026-11-28/README.md)。

## 项目架构与物理实现流程

- 核实日期：2026-11-28；状态：已核实（当前工作区源码、SQLite只读元数据、只读运行观察）。
- 完整审阅材料：[资料入口](../docs/review/2026-11-28-implementation/README.md)、[HTML审阅版](../docs/review/2026-11-28-implementation/实现流程与架构审阅报告.html)、[PDF版](../docs/review/2026-11-28-implementation/实现流程与架构审阅报告.pdf)。报告覆盖物理部署、信息流、业务计算、13页面与接口、导出、状态和变更依赖；含6幅流程图、源码定位及机器依赖清单。
- 主行情正式读取以 `current_manifest.json` 指向的ETF/指数版本JSON为准；数据库提交、Manifest切换和发布登记依靠可恢复协议协调，不是跨文件系统与SQLite的单一ACID事务。来源：[snapshot.py](../scripts/snapshot.py)、[storage.py](../scripts/storage.py)。
- 专题并不全部进入这个快照：行业/万得全A、SW RS、资金流、分红与研究有独立SQLite链；股债有独立研究JSON；纳指当前页面有技能输出JSON。总览汇合这些读数时仍需保留各自实际日期和来源质量。来源：[报告第3、6、7章](../docs/review/2026-11-28-implementation/实现流程与架构审阅报告.md)。
- 更新任务记录在 `jobs.db`，执行仍在HTTP进程内；报告导出任务描述则在进程内存、文件位于系统Temp并有过期清理。任务状态、数据新鲜度、来源核验、准入、指标质量和发布状态不能互相替代。来源：[jobs.py](../scripts/jobs.py)、[page_exports.py](../scripts/page_exports.py)。
- 当前总览锚/RS/行业Prism新增规则待配置；D1模板有存储但无发布权，不等于统一告警已接入。来源：[overview-monitor.js](../web/overview-monitor.js)、[strategy_rules.py](../scripts/strategy_rules.py)。
- 启动脚本端口检查与启动端口不一致、技能产物不在当前代码包内，以及CLI任务状态/心跳等静态差异见报告R1—R9。本次仅列为审阅事项，未修改业务，也未将它们推断为某个历史PARTIAL任务的原因。


## 三棱镜零线样式
- 40日收益差零线使用深琥珀色 #b45309、2px 实线与文字标注；行业和宽基共用 web/prism-workspace.js，观察日更新必须保留零线。
- 来源：用户要求及 web/prism-workspace.js；核实日期：2026-11-28，状态：已核实。

- 2026-11-28 用户要求：行业与宽基比值RSI的50基准线使用深琥珀色 #b45309、2px实线，图例同步；默认成长/价值视图原本缺少此线，现由共享绘图层按数据长度补齐。来源：web/prism-workspace.js；已核实。

## 风格轮动三棱镜导航
- 2026-11-28 用户决定：侧栏仅保留风格轮动三棱镜单入口，九个组合统一通过顶部切换器选择，不再渲染侧栏子菜单。策略清单位于 window.DashboardNavigation.strategies；切换统一走 app.js 的 switchDashboard，顶部选择器不再依赖侧栏按钮。来源：web/navigation.js、web/app.js、web/prism-research.js；已核实。


## 五年之锚可选全收益指数

- 2026-11-28新增5个既有序列：沪深300红利H00821、沪深300成长H00918、中证2000全收益932000CNY010、中证银行H20180、沪深300非银金融H20035。用户所说“非银金融”按项目既有H20035接入，没有替换成其他非银指数。
- 数据来自Manifest发布的指数快照，新增序列在本次核对时均截至2026-11-27；不复制行情、不外部取数。沿用1250交易日均线、固定百分比/标准差通道、偏离率与RSI90计算及既有缺失/质量门控，不能把全收益类别与历史来源已独立核验混为一谈。
- 单指数、历年对照和多指数对比统一由web/anchor-suite.js的INDEXES名录生成，各指数参数独立保存；当前共9个可选指数。后端scripts/anchor/api.py名录支持新增5项；旧index_code=all保留原中证A股/中证红利二指数比较约定，新多指数对比按代码分别请求metrics接口。
- 来源：scripts/anchor/api.py、web/anchor-suite.js、scripts/config.py、正式指数快照及tests/anchor/test_additional_indexes.py；核实日期：2026-11-28，状态：已核实。验证记录见build_log.md。

- 2026-11-29 用户决定：模块名称由原名称统一改为「风格轮动三棱镜」，适用于侧栏、页面初始标题/切换标题、顶部组合菜单无障碍名称及导出报告标题；策略ID及既有URL保持兼容。来源：web/navigation.js、web/app.js、web/ui-bootstrap.js、web/prism-research.js、web/report-capture.js；已核实。

- 2026-11-29 用户要求：三棱镜策略说明开头新增原文强调语（242日布林线、40日收益差242日均线过零），风格与行业说明共享，20px加粗；此为说明文案，现行242日指标参数保持不变。来源：web/strategy-guides.json、web/app.js、web/industry-rotation.js、web/ui-cohesion.css；已核实。

## 红利研究导航与退役监测入口
- 2026-11-29 用户决定：红利研究分组仅保留「中证红利与国债」（dividend-research.html）、「沪深300与国债」（bond-value.html），直达展示，不依赖旧 dividendItems 折叠偏好。
- 独立ETF/股票股息率监测界面已撤下；dividend.html 为兼容旧收藏的迁移页，不加载 dividend.js，不调用旧监测API。历史数据和后台服务保留，不删除数据库或研究依赖。
- 中证红利官方股息率和国债收益率来自 research_series，非旧 dividend_events；导航研究依赖与数据中心影响范围已纠正，旧股息表仅标注历史退役数据。两张研究页标题及报告标题同步为新名称，原图表/研究计算保留。
- 来源：web/navigation.js、web/dividend.html、web/dividend-research.html、web/bond-value.html、scripts/dividend/research_api.py、scripts/data_center.py、scripts/data_center_detail.py；已核实，验证详见构建日志。
