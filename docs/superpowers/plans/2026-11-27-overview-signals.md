# 信息总览信号框 Implementation Plan

> **For agentic workers:** Use executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 实现已确认的统一信号总框与三指数锚对照。

**Architecture:** 新增总览专用控制器负责统一事件和三指数读数；保留 overview.js 的更新、收益、RS、资金流及策略卡。仅消费现有 API，不增加信号计算。

**Tech Stack:** 原生 HTML/CSS/JavaScript，Playwright/Chrome。

## Global Constraints

- 新增三类规则待配置，不参与触发计数。持续状态未接入，不推断。
- 保留全部现有未提交改动，沿用当前工作区；不提交或推送。
- 三指数默认通道沿用现有五年之锚，警报阈值独立。
- 日期截断、缺失与来源状态必须真实；不改后端计算。

### Task 1: 统一信号与锚展示

Files: `web/overview.html`, `web/overview.js`, new `web/overview-monitor.js`, new `web/overview-monitor.css`.

- [x] 新增 `tests/overview_monitor.cjs`，先验证新面板与三指数存在，运行确认旧页面失败。
- [x] 合并原头条和触发面板，新增模块筛选、统计、规则接入说明和四组展开。
- [x] 由新控制器 `OverviewMonitor.render(overview)` 消费现有快照并并行加载三项 `/api/anchor/metrics`；独立失败、共享标尺、真实日期、详情链接。
- [x] 修改原控制器调用新控制器，移除旧重复渲染与单指数请求，更新资源版本。
- [x] 只读复核发现详情可能恢复不同参数；先补断言复现，再添加临时入口参数。验证保存参数、日期/区间变更、刷新及显式编辑不会混淆。

### Task 2: 验证及交付

Files: `tests/overview_monitor.cjs`, `tests/overview_briefing.cjs`, `DESIGN.md`.

- [x] 浏览器检查真实 API、fixture 边界、模块筛选、展开、链接、重试、320/390/768/1280/1440px 与放大。
- [x] 更新受布局影响的旧总览验证，检查 ETF、RS、来源、策略与更新进度回归。
- [x] 查看桌面和手机截图，修正视觉问题，运行 JS 语法和 diff 检查。
- [x] 记录验证结果和后续规则配置边界，交付截图与简要说明。

## 验证结果

Browser plugin not available；使用本机已安装 Playwright/Chrome，没有安装依赖。

- `node tests/overview_monitor.cjs`：真实快照、5种屏宽与200%布局、模块筛选、同日聚合、范围切换、键盘展开与焦点、未配置规则、零值／缺失／未来记录／落后日期／单项失败及重试通过。总览详情参数、已保存参数保留、刷新、区间变更与主动修改参数通过。
- `node tests/overview_briefing.cjs`：ETF两种收益口径、策略展开及筛选、RS概况、窄屏侧栏与Escape、来源说明、5种屏宽及4种异常状态通过；无页面运行错误。
- `node tests/overview_progress.cjs`：进行中／部分完成／失败／未返回状态、日期、重试、刷新恢复及手机布局通过。更新请求被fixture拦截，没有执行真实更新。
- `node tests/ui_reading.cjs`：已有锚参数、三棱镜披露、表格分页搜索、资金流交互回归通过。
- `python -m pytest tests/test_rotation_overview.py tests/test_ui_foundation.py -q`：正常本机权限下9项通过。现有numexpr/bottleneck版本提示2项；未修改依赖。沙箱内API测试曾阻塞，停止该测试进程后在本机权限重跑通过。
- 修改的6个JS文件语法检查与 `git diff --check` 通过；后者仅有既有LF/CRLF提示。
- 桌面、390px手机截图已目视检查；标尺使用实际宽度以维持12px注释，窄于1120px纵排，三列有效标尺宽度一致。

预览证据：`C:/Users/Yicen/AppData/Local/Temp/codex-overview-monitor/overview-preview.png`；更多完整屏截图同目录及 `codex-overview-briefing`。

后续由用户确定新增规则的阈值、周期、方向及缺失数据处理后再启用。本轮展示框架完成，不以示例条件计算信号。
