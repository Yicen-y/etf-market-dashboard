# UI阅读减负 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement task-by-task. Track completion with checkboxes.

**Goal:** 实施用户已确认的全部10项整改，减少常驻小字、突出研究读数及异常，保持完整数据和功能可达。

**Architecture:** 在现有共享样式和表格增强器内完善文字层级、按需明细和分页；页面控制器继续负责事实与计算。增加轻量`DashboardReading`展示工具，只提供状态翻译、说明折叠与低频操作收纳，不接管数据请求。

**Tech Stack:** 本地FastAPI、原生HTML/CSS/JS、ECharts、Playwright/Chrome。

## Global Constraints

- 用户明确“确认全部”：先1–6项，再7–10项；无需再次询问实施授权。
- 保留所有金融公式、原始数据、CSV内容、模块能力、既有颜色角色与日期选择逻辑。
- 必要标签13–14px，操作14px，辅助文字12–13px；禁止通过缩小必要文字解决窄屏挤压。
- 正常计算与来源核验分开；来源待核验、缺口、实际日期、收益口径、共同基期和特殊轴方向不能被精简成误导性状态。
- 完整说明、完整指标和所有表格行仍可经明确入口查看；常用对象/观察日/回到最新直接可见。
- 在现有大量未提交变更上作增量修改；不清理、不覆盖无关文件，不提交或推送。
- 浏览器证据写系统临时目录，不新增依赖。

## Task 1：文字角色和首屏比例（1、8、10）

**Files:** `web/ui-cohesion.css`。

- [x] 将现有共享控件字号提升到14px，必要指标标签提升13px，正文14px，辅助12–13px；覆盖五年之锚的11px局部规则。
- [x] 总览标题调整为36–44px；收紧资金摘要卡及三棱镜摘要的重复留白，保持页面自身布局。
- [x] 为`.reading-details`、`.reading-more`、`.reading-exception`、`.ui-table-pagination`、`.ui-records`提供一致样式、focus和窄屏换行。
- [x] 验证1440/1280/768/390/320px、200%放大模拟及reduced-motion，无整页溢出或必要控件遮挡。

## Task 2：明细折叠和完整结果分页（9）

**Files:** `web/workbench-ui.js`；历史表格HTML标记由根代理集成。

**Interface:** `data-ui-disclosure="交易日明细" data-ui-page-size="20"`只启用被标记表格。使用原有搜索/排序/列选择和全量行模型。

- [x] 标记表格默认折叠，搜索和表格工具位于同一details内。
- [x] `apply(resetPage=true)`先对全量行筛选排序，再分页；翻页调用`apply(false)`，过滤后回第一页，数据重绘后页码合法。
- [x] 20/50/100/全部、上一页/下一页和可读总数；没有匹配记录时保留清除筛选入口。
- [x] 浏览器验证：第二页不同、跨页搜索能找到远端记录、排序覆盖所有行、列偏好不丢、数据刷新不重复包装；CSV仍全量。

## Task 3：业务文案与就地异常（2–5、7）

**Files:** `web/fund-flow.js`、`web/nasdaq-premium.js`、`web/dividend-research.js`、`web/industry-strength.js`。

**Interface:** `DashboardReading.status(code)`返回不夸大核验程度的中文状态；原始状态与导出数据保留。

- [x] 资金流向删除两处重复“点击行”教学，成员行提供“明细”动作；基期和缺口文字保持可见。
- [x] 纳指警示精简为“分母待核实，聚合统计暂停”；原始字段分类不合并；长图例采用唯一简称并在tooltip保留全名。
- [x] 红利研究将READY/UNVERIFIED_SOURCE等映射为业务状态；来源、日期和详细覆盖数进入明确详情；表格状态原始code可查，CSV不变。
- [x] 行业RS在主读数旁显示本日排名/得分不可用的原因；正常联动教学转入指标口径，不去掉阈值或当前对象。
- [x] 对真实接口、缺失数据fixture及CSV执行回归；不触发真实数据更新任务。

## Task 4：共享折叠、三棱镜摘要与参数收纳（2、3、6、7、10）

**Files:** 新建`web/reading-ui.js`；`web/prism-workspace.js`、`web/prism-research.js`、`web/anchor-toolbar.js`、`web/app.js`及13个页面HTML。

- [x] 在head同步提供`DashboardReading`API，DOMContentLoaded仅移动指定真实控件；不扫描或替换任意金融数值。
- [x] `DashboardReading.status(code)`映射`READY→数据可用`、`PASS→计算通过`、`UNVERIFIED_SOURCE→来源待核验`、`BLOCKED→计算受阻`，未知值原样保留。
- [x] `DashboardReading.fold(nodes,title)`保留节点ID和事件，使用原生details；`DashboardReading.actions(host,nodes)`使用details“更多”，Escape和外部关闭/回焦保留。
- [x] 两类三棱镜将完整指标组收入“完整指标”，观察日与回到最新在折叠之外；共享meta仅展示一次数据日，曲线联动读数不变。
- [x] 五年之锚参数默认收起；已应用参数摘要可查；不让断点变化自动覆盖用户主动打开状态。
- [x] 静态公式/来源说明集中到“指标口径”，警示摘要始终可见；工程细节不从数据中心删除。
- [x] 低频补齐/导出等移动到清楚的更多入口；常用对象、日期、返回最新不收起；同步更新脚本缓存版本。

## Task 5：综合验证和交付

- [x] 新增`tests/ui_reading.cjs`：先观察共享交互缺失及表格折叠缺失导致失败，再验证修复；不为纯样式写实现镜像单测。
- [x] `node tests/ui_reading.cjs`覆盖两类三棱镜、锚参数、明细分页/搜索、异常、更多菜单、手机和控制台。
- [x] `node tests/flow_model.cjs`、`node tests/flow_cumulative.cjs`、`node tests/ui_cohesion.cjs`、`node tests/etf_comparison.cjs`验证既有计算和切换。
- [x] 五年之锚与三棱镜颜色/阈值的既有浏览器回归；全站13页字号/布局复核。
- [x] JS语法、`git diff --check`和相关Python静态基础回归通过；审查本轮增量，不把原有未提交变更算成本轮工作。
- [x] 更新DESIGN.md本轮约定和此清单；完成后说明改动、验证及实际限制。

## 完成复核

- 全部10项按获批范围落地；股息率详情本身没有大型历史表，保留既有主自选列表与详情图，未新增无关表格。
- 两类三棱镜完整指标可展开，日期与最新操作在外；累计收益旁常驻共同基准日。锚参数默认收起，用户打开状态不因断点变化被覆盖。
- 明细20/50/100/全部分页，搜索、排序、显示列针对全量记录。移除A/H和纳指分页前的500行上限；CSV保留原始字段/状态并跟随筛选。红利全部显示显式请求历史起点，分位计算窗口仍为5y。
- 独立审查发现并修复：回归/估值/AH/回测分别防止旧响应及旧错误覆盖；缺失年化值显示—而真零仍是0.00%；原始状态/样本列和回测限制可用触屏与键盘查阅；成员明细开关正确交还焦点；纳指慢/失败状态无市场均值或采集成功的冲突声明。
- 更多操作使用视口约束浮层，不推移工具栏；完整说明使用原生details，原节点、ID和事件保留。
- tests/ui_reading.cjs、tests/reading_table.cjs、tests/reading_research.cjs、tests/flow_cumulative.cjs、tests/ui_cohesion.cjs通过。模型/ETF数学回归、11项Python基础回归、32个前端JS语法与diff空白检查通过。
- 原锚完整操作12组与三棱镜蓝色均线/RSI阈值回归通过。锚记录仅存在原有favicon404资源警告，页面脚本错误为0。
- 最终13类页面：1440/1280/768/390/320无整页横溢出；body zoom:2放大模拟无溢出；可见非SVG正文未发现小于12px文字。图表密集刻度按原角色保留。
- Chrome进行了390px触屏模拟的状态列操作；没有进行Safari/iOS真机验证。页面截图和JSON证据位于系统临时目录codex-ui-reading-final、codex-ui-reading-anchor、codex-ui-reading-colors。
- 保留既有工作区与无关未提交变更；本任务没有提交、推送或变更数据计算服务。
