# 项目执行日志

按时间顺序追加实际活动与验证证据，维护要求见 [AGENT.md](../AGENT.md)。

## 2026-11-28 09:12 +08:00 — 建立项目知识与日志维护规则

- 状态：完成。
- 任务：参考 OpenAI 官方资料，在根目录 `AGENT.md` 中规定项目知识和项目日志的维护方式。
- 实际变更：新增 [AGENT.md](../AGENT.md) 规则正文及 [AGENTS.md](../AGENTS.md) 指令入口；初始化 [context.md](context.md) 和本日志。沿用已有的 `build_log.md` 文件名。
- 官方核对：实际查阅 OpenAI Cookbook 的 Context files、Build log 约定及 AGENTS.md 官方指南；来源链接与官方示例、本项目约定的边界已写入规则正文。
- 验证：人工核对职责、更新时机、证据真实性、历史更正与模板；通过 PowerShell 内联 Python 检查 `AGENT.md`、`AGENTS.md`、`context/context.md` 的 UTF-8 可读性、末尾换行、行尾空白、6 处本地链接、指令入口和两份 context 路径，退出码 0。
- 未执行项：应用测试与构建未运行，本次变更仅涉及文档。
- 阻塞与下一步：无阻塞；后续任务按规则增量维护知识与日志。

## 2026-11-28 09:20 +08:00 — 核实纳指溢价率历史展示与存储

- 状态：完成（现状核查）。
- 实际工作：阅读纳指溢价率技能、前端、服务接口与采集代码；只读检查技能 JSON 历史和 SQLite 分基金覆盖范围，将数据链路边界写入 [context.md](context.md)。
- 验证：内联 Python 解析技能文件，确认18只基金共有840个月频点、405个近端日频点；月频截至2026-10，日频最新至2026-11-27且存在缺口，2026-11-27标为临时快照值。SQLite 以 `mode=ro` 查询，12只纳指100 ETF 共15,259条候选记录，全部为 `UNKNOWN` / `PENDING_BASIS`。
- 证据：前端仅调用 `/api/nasdaq-premium/dashboard`；服务读取技能 `out/data.json`；单只 SQLite 查询接口仍独立保留，具体路径见 [context.md](context.md)。
- 未执行项：未刷新 Wind 数据、未运行页面交互测试；本次仅检查现有实现和本地数据，未修改应用代码或行情数据。
- 阻塞与下一步：无阻塞；当前页面仅切换类别平均走势，单只ETF曲线尚未接入页面。

## 2026-11-28 17:06 +08:00 — 启动12只纳指ETF历史分母核验

- 状态：进行中。
- 实际工作：按用户要求，通过 Wind 技能先探针后串行取数；全部15,259条原记录、307份原始响应的哈希与重解析校验已通过。12只ETF的2026-11-20样本均匹配收盘价/IOPV，且与收盘价/同日NAV明显不同；2026-11-27返回的NAV实际日期为26日，不能认定为27日同日NAV。
- 全量核验：已保存12只ETF全部历史不复权收盘价；正在按原307个成功请求窗口补取逐日IOPV及NAV证据，使用0.01个百分点容差比较旧值。原数据库保持只读，不将抽样结论推广为全历史已确认。
- 过程异常：技能CLI曾短暂缺失，中止后确认文件恢复并续跑；部分历史响应正文为“没找到数据”，已保留为 NO_RESULTS，不当作通过。
- 证据与复现：[审计目录](../reports/nasdaq-premium-audit/2026-11-28/)、其中 `fetch.ps1`、`full-tasks.json`、`audit.py`、`full_audit.py`。取数可重用已有成功响应；报告可在项目根目录运行 `python reports/nasdaq-premium-audit/2026-11-28/full_audit.py` 重建。
- 下一步：继续剩余窗口，复核异常、生成最终逐基金计数和证据清单，追加结论。

## 2026-11-28 17:08 +08:00 — 历史口径核验阶段结果与额度阻塞

- 状态：受阻（Wind 账户积分余额不足，`backend_error`）；完整历史分母核验尚未完成。
- 已完成：原始15,259条记录及307份响应全部通过哈希/重解析检查；12只ETF的两个单日样本及全部历史不复权价格已落盘；68/307个历史分母窗口已尝试，其中57个可解析、10个返回无数据、1个返回额度错误，239个尚未请求。
- 逐日批量结果：3,171条旧记录在0.01个百分点容差内与明确IOPV公式一致，12,088条保留证据不足。该计数不包含单日抽样；12只ETF在2026-11-20的单日样本均与IOPV口径一致，与同日NAV口径不同。
- 实际产物：[审计报告](../reports/nasdaq-premium-audit/2026-11-28/README.md)、全量审计明细、明确分母的IOPV重算CSV、异常清单及原始响应。原始行情数据库、应用页面和旧表质量状态未改写。知识文件与采集文档已链接新结论。
- 验证：重跑 `audit.py` 与 `full_audit.py` 均退出0；审计业务状态为 `BLOCKED_QUOTA`，退出0不代表分母核验全部通过。后续程序可从已保存成功响应续跑。
- 下一步：Wind积分恢复并由用户确认后，用审计目录的 `fetch.ps1`、`full-tasks.json` 及 `-RetryErrors` 续跑；10个无数据窗口需以更窄的IOPV字段单独复核。恢复前停止外部请求，不能将未核验记录标为通过。

## 2026-11-28 17:13 +08:00 — 确定纳指统计采用 IOPV 口径

- 状态：完成（统计口径决策已记录）；历史数据迁移仍待证据补齐。
- 用户决定：后续纳指ETF统计以 IOPV 为分母，使用同交易日未复权收盘价按 `(close / IOPV - 1) × 100%` 计算。用户写 IPOV，文档规范使用 Wind 字段术语 IOPV。
- 实际更新：[context/context.md](context.md)、[采集与质量说明](../docs/nasdaq-wind-premium-import.md) 和[核验报告](../reports/nasdaq-premium-audit/2026-11-28/README.md)已标明公式、入选条件及 NAV 分流规则。
- 边界：该决定指定目标口径，不认证旧值。未完成全历史逐日复算前，未知口径候选与技能当前声称 NAV 口径的月频数据不直接进入 IOPV 统计。当前仪表板迁移到 IOPV 仍待实施。
- 验证：本次只更新项目约定文档；未改数据库、行情记录或应用代码，未运行应用测试。
- 下一步：恢复 Wind 积分后完成缺失分母窗口核验，再将合格 IOPV 重算序列接入统计与页面。

## 2026-11-28 17:15 +08:00 — 三棱镜40日收益差零线突出显示
- 状态：完成。
- 实际变更：共享绘图层 web/prism-workspace.js 新增 y=0 深琥珀色2px实线与标注，兼容初次绘图和观察日竖线更新；两页脚本缓存版本同步更新。DESIGN.md 与 context.md 记录样式约定。
- 验证：node --check web/prism-workspace.js 通过；node tests/prism_clarity.cjs 三页回归通过（曲线选日、像素密度变化、累计收益、手机布局）；Playwright 实测行业、成长价值、红利沪深300三页均只有一条 y=0 基准线，颜色、线宽、标注正确。
- 过程：首次浏览器访问被沙箱网络限制；允许本地访问后发现行业观察日更新覆盖零线，已在共享 setOption 包装层修正并复测通过。
- 证据：artifacts/zero-industry-spread-chart-default.png、artifacts/zero-prism-spread-chart-default.png、artifacts/zero-prism-spread-chart-config.png。
- 阻塞与下一步：无。

## 2026-11-28 17:16 +08:00 — 项目实现流程与架构审阅报告

- 状态：完成（实现梳理与文档交付，业务问题待用户审阅）。
- 实际变更：新增 [审阅材料](../docs/review/2026-11-28-implementation/README.md)，包括Markdown/HTML/PDF、6幅SVG流程图、代码/路由/表结构清单、349条内部静态导入依赖、源码引用Hash、运行观察与文档检查结果；增量更新本知识文件的架构边界。未改业务代码或行情数据。
- 核查：读取当前源码而非沿用旧报告；Python AST扫描123个文件、82个路由声明；以mode=ro读取行情库76表及任务库2表的元数据；只读查看8001健康及进程，观察到主行情CURRENT与任务PARTIAL/健康DEGRADED同时存在。没有采集、发布、回滚或凭证操作。
- 引用与旁路：报告区分主快照、各专题表/缓存、技能JSON及独立审计产物；纳指分母审计结论引用已有报告，不冒充本次金融核验。辅助调研未形成可用成稿，最终文字均由主任务继续核对源码，未使用未交付结论作为验收证据。
- 修正过程：初次引用模板解析失败已修复；初稿PDF检查缺少显式“信息流”章节文字，已补齐；初稿强制章节分页留白较多，改为连续排版并重渲染。
- 文档验证：`build_report.py`与`render_report.py`退出0，最终PDF 22页、12章、6图、82处引用；目录锚点及SVG文字边界无异常，PDF关键术语与中文存在，引用Hash与当前文件一致。用Poppler渲染全PDF形成页面索引图并目视检查。详细证据：[document-checks.json](../docs/review/2026-11-28-implementation/document-checks.json)。
- 未执行项：未重跑全量应用/行情验收测试，本次为文档和结构分析；既有测试仅作为覆盖导航，不标成本次全套通过。
- 阻塞与下一步：交付无阻塞；用户可按报告R1—R9审阅后选择后续修正任务。本次不静默修复这些业务/工程差异。


## 2026-11-28 17:17 +08:00 — RSI 50基准线突出显示
- 状态：完成。
- 实际变更：web/prism-workspace.js 在行业与宽基三棱镜中统一将RSI 50基准线及图例改为深琥珀色 #b45309、2px实线；默认成长/价值视图缺少基准线时自动补齐。两页脚本缓存版本同步更新，DESIGN.md及context.md记录约定。
- 验证：node --check web/prism-workspace.js通过；node tests/prism_clarity.cjs三页回归通过；Playwright检查行业、默认宽基、红利沪深300三页的50线数据恒为50、线宽2、实线和颜色正确；截图已目视核验行业及默认宽基。
- 修正过程：初次检查发现默认宽基未生成50线，补齐后重跑验证通过。
- 证据：artifacts/rsi50-industry-rsi-chart-default.png、artifacts/rsi50-prism-rsi-chart-default.png、artifacts/rsi50-prism-rsi-chart-config.png。
- 阻塞与下一步：无。

## 2026-11-28 17:22 +08:00 — 精简宽基三棱镜侧栏
- 状态：完成。
- 实际变更：navigation.js 移除九个组合子菜单和展开按钮，保留宽基三棱镜单入口；共享策略清单供顶部切换器使用。app.js统一切换函数与URL参数校验，确保任意宽基策略下侧栏入口保持选中；prism-research.js改为直接调用切换函数。各HTML导航缓存版本及首页控制器缓存版本更新。
- 验证：三个修改脚本的node --check通过；Playwright实测顶部九个组合逐一切换、原策略直达、ETF与宽基入口往返、从行业页进入、390px手机宽度无横向溢出，页面错误为空。截图已目视核验侧栏无子列表。
- 证据：artifacts/prism-navigation-compact.png、artifacts/prism-navigation-mobile.png。
- 未执行项：未运行全量行情和后台测试；本次无数据及计算变更。
- 阻塞与下一步：无。


## 2026-11-28 17:27 +08:00 — 五年之锚新增5个全收益指数

- 状态：完成。
- 实际变更：scripts/anchor/api.py开放H00821、H00918、932000CNY010、H20180、H20035，原二指数all接口约定保留；web/anchor-suite.js扩充统一名录，web/anchor.html更新脚本缓存版本。未修改行情数据和指标公式。接入依据与边界已更新context.md。
- 数据核对：读取当前Manifest指数快照；除中证2000有3,138条点位外，其他4项各3,376条，全部截至2026-11-27。新增接口的末值和1250日均线与快照独立计算匹配，当前指标均为READY。
- 测试过程：tests/anchor/test_additional_indexes.py首次因不支持代码返回422，接入后通过；`python -m pytest tests/anchor -q`共43 passed。`node --check web/anchor-suite.js`及相关git diff --check通过。
- 浏览器实测：`node tests/anchor_five_indexes.cjs`通过；逐个切换5项并核对曲线末值/均线与接口一致；验证历年SVG、固定百分比与标准差参数、指数参数隔离与刷新恢复、5项平行/叠加/偏离标尺/共同基准对比、390px无整页横向溢出，页面脚本错误为0。会话无Browser插件，使用Playwright+Chrome。
- 证据：tests/anchor/test_additional_indexes.py、tests/anchor_five_indexes.cjs、docs/superpowers/plans/2026-11-28-anchor-five-indexes.md；截图存于系统Temp的anchor-five-single.png、anchor-five-compare.png并已目视检查，不重新向artifacts堆积截图。
- 运行：已核对并重启本项目8001服务，新指数接口返回200；未运行外部行情更新或全仓库其他专题测试。
- 阻塞与下一步：无。

## 2026-11-29 11:15 +08:00 — 恢复IOPV历史核验并再次遇到积分阻塞

- 状态：受阻，完整目标未完成；Wind恢复后本次实际完成了新增窗口取数。
- 结果：原始15,259条记录/307份响应再次通过哈希和重解析检查。累计6,781条逐日IOPV复算吻合（本次新增3,610条），8,478条待核验；覆盖全部12只ETF的部分历史。
- 请求覆盖：134/307窗口已尝试，121可解析、12无数据、1返回 backend_error 积分不足；173个未请求。进程收到额度错误后终止，未改用其他服务绕过。
- 产物：更新审计目录的full-audit.json、README、全量/异常CSV及iopv-recalculated.csv；新增iopv-only-retry-tasks.json准备对12个无数据窗口单独请求IOPV。旧响应保留，旧数据库原值和质量标记不改。
- 验证：audit.py与full_audit.py重跑退出0；业务状态BLOCKED_QUOTA，不能视作全量核验通过。逐日计算和证据日期、哈希另行检查。
- 后续：积分恢复后续跑full-tasks.json，再串行执行iopv-only-retry-tasks.json并重建报告；当前目标保持未完成。

## 2026-11-29 11:17 +08:00 — 复查Wind额度恢复状态

- 状态：受阻。仅重试上次失败的一个历史窗口，仍收到 backend_error：账户积分余额不足，未继续批量请求。
- 证据：审计目录 resume-quota-probe.json 及 denominator-8c37ea2ccc324f16bdecfca1d387c2fd-response.json；先前失败响应另存保留。
- 进度：累计6,781条IOPV复算吻合，8,478条待核验，本次未新增有效行情证据。需外部积分余额恢复。

## 2026-11-29 — 目标受阻审计

- 恢复探针仍返回 backend_error：账户积分余额不足。同一外部阻塞已连续出现在三个目标回合，目标标记为受阻并停止自动重试。
- 已完成6,781条IOPV逐日复算，剩余8,478条；原始响应、审计产物和续跑任务完整保留。需Wind余额恢复后再继续，不能声明全量完成。

## 2026-11-29 19:20 +08:00 — 更名为风格轮动三棱镜
- 状态：完成。
- 实际变更：navigation.js、app.js、ui-bootstrap.js、prism-research.js统一模块名与组合菜单无障碍名称；更新HTML资源版本避免旧文案缓存；更新项目当前知识。保留策略ID和URL兼容，不改数据计算。
- 关联测试：tests/ui_cohesion.cjs名称断言同步更新，原依赖已删除侧栏按钮的快速切换步骤改为调用实际共享切换入口。
- 验证：四个脚本node --check通过；UI_BASE_URL=http://127.0.0.1:8001 node tests/ui_cohesion.cjs通过，覆盖逐帧初始标题、快速切换、失败重试、320/390/768/1280/1440宽度等，页面错误为空。额外Playwright实测行业页导航入口、顶部组合菜单无障碍名称及DashboardReport.capture报告标题均为新名称，报告无旧名称。rg检查web/scripts/tests无旧模块名称。
- 证据：artifacts/style-prism-renamed.png；系统临时目录codex-ui-cohesion/result.json与prism-desktop.png。
- 未执行项：未重复生成PNG/PDF文件，已直接核验两种导出共用的capture结果；未跑全量后台测试，本次仅名称及关联测试调整。历史日志及历史审阅报告保留当时称谓。
- 阻塞与下一步：无。

## 2026-11-29 20:09 +08:00 — 三棱镜说明新增开头强调语
- 状态：完成。
- 实际变更：strategy-guides.json新增用户指定原文emphasis；app.js和industry-rotation.js在介绍前渲染加粗段落；ui-cohesion.css指定20px大字，正文仍14px；两页相关资源缓存版本更新。用户原文252日保留，现行242日计算未改。
- 验证：两个JS的node --check通过；Playwright实测风格/行业三棱镜说明均以原文开头、字号20px、strong计算字重900，390px无说明内容横向溢出；目视检查风格三棱镜截图通过。
- 证据：artifacts/prism-guide-emphasis-style.png、artifacts/prism-guide-emphasis-industry.png。
- 阻塞与下一步：无。

## 2026-11-29 21:48 +08:00 — 红利研究导航精简与监测界面退役
- 状态：完成（本次需求验收通过；扩大检查的两条静态测试失败另记如下）。
- 实际变更：navigation.js将红利与研究改为红利研究，下设中证红利与国债/沪深300与国债两个直达入口；移除旧监测子入口、折叠状态读取和图标配置。两张研究页title、h1及沪深300说明标题同步；共享报告自动使用新标题。dividend.html改为JS与meta双重迁移页，旧ETF/STOCK链接不再启动监测控制器。保留历史数据及后端API，不改研究计算。
- 关联影响：核对research_api实际读取research_series而非dividend_events，研究页依赖移除旧股息表；数据中心旧表标记历史退役且不再声称影响研究页，保留页影响范围名称同步。总览、五年之锚、行业RS及更新进度中的旧监测排除提示改为研究数据在对应页面刷新；HTML资源缓存版本更新；PRODUCT.md及context.md更新。
- 测试维护：旧导航断言换为两项直达、标题和迁移页断言；通用UI/导出/冒烟测试改以保留研究页覆盖，移除重复路由。
- 验证通过：node --check覆盖navigation/dashboard-update/overview/overview-progress/industry-strength脚本；导航/主题/基础界面12项pytest通过；交互测试中与本次相关4项通过。Playwright实测两页标题、侧栏选中、报告capture标题、390px无溢出；两类旧链接跳转成功且未发起旧监测请求；页面错误为空。report_readiness.cjs通过（研究页与数据中心加载期间阻止报告、设置秘密不导出）。
- 扩大检查：数据中心detail/v2、研究API/研究UI、股债API合计20通过、1失败；失败为未修改dividend-research.js的旧测试要求字面量MISSING_OFFICIAL。初次交互整组4通过、1失败，失败为未修改fund-flow.js的静态缩放字符串断言；未为通过这两条测试改变无关业务。受限环境API测试停滞后终止，升级为允许本地线程/文件访问后取得上述结果；首轮浏览器标题定位因h1被共享组件移至顶部栏失败，修正定位后复测通过。
- 证据：artifacts/research-nav-research.png、artifacts/research-nav-bond-value.png；tests/test_dividend_navigation.py。
- 未执行项：未重新生成PNG/PDF文件，已验证共用capture内容；未采集金融数据、未删除数据、未运行全量后台测试。数据中心Python标签改动需服务重新加载后生效，前端刷新即可生效。
- 阻塞与下一步：本次需求无阻塞；两条既有静态测试断言可另行维护。

## 2026-11-29 21:58 +08:00 — 工程瘦身盘点与三棱镜说明复核
- 按文件逻辑大小盘点，项目合计约 2.33 GiB。各级 Python 字节码缓存 4.28 MiB，pytest 缓存 0.09 MiB。嘉实修复前数据库 289.4 MiB、两份既有恢复备份合计 576.7 MiB，属于可移出工程的留档；未移动或删除文件。
- 只读执行 scripts.storage_audit.inventory 核对发布清单、回滚快照和原始证据，data 临时文件预览为空。保留依据见 artifacts/README.md、artifacts/backup-cleanup/verified.json。
- 复核 web/strategy-guides.json、风格与行业两处渲染入口和共享 CSS，用户指定的原文已位于说明首段，20px 加粗，未重复添加。手机端实测见本日 20:09 记录。

## 2026-11-29 22:03 +08:00 — 按用户要求删除盘点项并更正三棱镜说明
- 已删除项目 Python/pytest 缓存、.scratch 的 .log/.err、嘉实修复前数据库及 data/backups 两个 .db。此前删除盘点和备份清单仅作历史记录。共享策略说明中两处周期由 252 更正为 242，与计算参数一致。

## 2026-11-29 22:08 +08:00 — 准备看板界面与数据路径更新 PR
- 核对 origin/main 与本地 10 个待发布提交，选取工程源码、测试、技能与文档。执行 tests/test_evidence_archive.py 和 tests/test_dividend_navigation.py，10 项通过。
