# 信息总览网格化重组实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 重排 ETF 看板总览页，让用户先看数据状态和近期变化，再扫收益、策略与专题摘要，并产出实际页面效果图。

**Architecture:** 保持静态 HTML、页面专属 CSS/JS 和现有后端 API。复用 `/api/rotation/overview` 的日期、ETF收益、触发和策略数据；用 `/api/snapshot/index-view` 的全收益指数点位按共同区间计算指数收益，并读取行业强弱、资金流和五年之锚现有只读接口。布局通过语义分区和响应式网格重构，不改后端接口或导航。

**Tech Stack:** HTML, CSS, Vanilla JavaScript, FastAPI existing API, browser screenshot.

## Global Constraints

- 保留深蓝导航、蓝色操作、浅蓝灰背景和中国市场红涨绿跌。
- 不更改后端接口、金融计算、数据源、导航和事实内容。
- 缺失的全收益指数点位或专题摘要必须明确显示不可用并链接详情；指数收益只以共同区间的两端已发布点位计算，不补齐或编造。
- 删除重复说明，但保留数据日期、区间、来源、计算口径和数据状态。
- 不改动工作区内其他未提交文件。

---

### Task 1: 确认总览数据契约与可用展示值

**Files:**
- Read: `web/overview.js`
- Read: `web/industry-strength.js`
- Read: `server.py`

- [ ] 使用 `/api/rotation/overview` 获取 ETF `512530`、`562310` 区间收益及日期；使用 `/api/snapshot/index-view?codes=H00821,H00918&start=<base>&end=<latest>` 获取 `dividend_total_return`、`growth_total_return` 指数点位，匹配基准日和共同结束日后计算 `(end / base - 1) × 100%`。
- [ ] 使用 `/api/industry-strength/overview` 展示最新 RS 排名和日期；用 `/api/industry-rotation/catalog` 按行业名称匹配三棱镜代码，再查询 `/api/industry-rotation/prism?code=<catalog-code>`，若序列不可用则显示明确缺失说明。
- [ ] 使用 `/api/fund-flow/overview?preset=core_four` 的最新交易日记录计算完整覆盖下的四只沪深300 ETF估算净申赎；使用 `/api/anchor/metrics?index_code=H20903&ma_window=1250&base_date=20200101&upper_pct=0.15&lower_pct=0.15` 展示最近有效偏离率和质量状态。
- [ ] 对照专题路径 `industry-strength.html`、`fund-flow.html`、`anchor.html`；各摘要提供准确详情入口。

### Task 2: 重建总览页语义分区

**Files:**
- Modify: `web/overview.html`

- [ ] 将页头改为紧凑标题与最新交易日状态，移除重复 eyebrow 和用途副标题。
- [ ] 调整顺序为：数据状态/近期变化、成长与红利收益、三棱镜策略、行业轮动、资金流向、五年之锚、可展开的数据口径。
- [ ] 为新结构保留脚本依赖的事件筛选、策略筛选、数据状态、总览数据和重试 DOM id；不可见或不再使用的快捷入口移除。
- [ ] 继续使用现有专题的真实链接和语义标题。

### Task 3: 适配现有数据并呈现摘要

**Files:**
- Modify: `web/overview.js`

- [ ] 把现有 ETF 收益渲染改为成长与红利分组，显示各自 ETF 价格收益和全收益指数收益、共同基准日和数据日；总收益率只从上文现有接口的配对真实点位计算。
- [ ] 若两端指数点位缺失、基准日不匹配或结束日期不一致，显示“数据不可用”并链接现有指数专题，不展示占位百分数。
- [ ] 将策略组的当前较强标的、40 日收益差、MA242 距离、RSI14、最近事件和数据质量放入统一紧凑结构；保留筛选和详情链接。
- [ ] 添加行业 RS / 三棱镜、资金流向和五年之锚摘要；按本计划已确认的只读接口字段显示数值与数据状态，缺失时用明确说明和专题链接。
- [ ] 区分数据覆盖完整状态和来源核验状态，避免用“完整”暗示“已核验”。

### Task 4: 建立网格层级和窄屏顺序

**Files:**
- Modify: `web/overview.css`

- [ ] 缩小 h1 和页头高度，减少重复眉题与分散的说明文字。
- [ ] 使用现有设计令牌构建主次网格；取消策略表的固定高度与纵向内部滚动，避免双滚动。
- [ ] 在 1100px 和 700px 断点重排为单列或双列，确保 390px 宽度没有页面级横向溢出。
- [ ] 收益状态沿用红涨绿跌，非颜色文本仍能表达方向；空值、缺失和加载状态清楚可辨。

### Task 5: 渲染并检查效果图

**Files:**
- Visual evidence: current overview route at desktop and phone sizes.

- [ ] 在现有 FastAPI 服务中打开总览页，等待异步数据加载完成后截图，检查 1440×1000 桌面布局。
- [ ] 检查 390×844 手机布局：标题、状态、卡片重排、横向溢出和触控入口。
- [ ] 根据实际渲染修正阻塞阅读或信息被裁切的问题，并重新截图供用户查看。
- [ ] 不运行自动化测试；本任务的验证仅限用户要求的实际页面视觉效果检查。
