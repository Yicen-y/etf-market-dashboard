# 2026-11-19 批次 A 整改基线

本轮只实施 A1～A3；B～G 仅做路线图。技术栈、金融公式、指数差异化放行规则及现有生产数据保持不变。

## 工作区

分支 `main`。开始时工作区已有未提交改动：`scripts/sw2021.py`、`tests/test_sw2021.py`、`docs/sw2021-data-engineering.md`、`server.py`、`web/navigation.js`，若干文档重命名，以及未跟踪的行业强弱看板文件。它们来自前序任务；本轮不覆盖、不清理、不提交、不推送这些改动。`data/` 中的正式 SQLite、Manifest、发布目录和原始证据仅可读取；所有新测试使用临时目录。

## 当前调用链

| 入口 | 候选、核验与发布 | 状态/UI |
|---|---|---|
| 网页 `/api/jobs/update` | `server._run_update_job` → `run_daily(publish=False)` 参考核验 → `update_dataset(require_reference_verification=True)` → ETF Provider / 指数 Provider → `gate_index_candidates` 与 ETF 来源策略 → `publish_snapshot(activate=False)` → `commit_market_release` → `activate_snapshot` | `jobs.db` 任务和数据集结果 → `/api/jobs/{id}` → 前端反馈；当前仅覆盖 ETF、主指数、日经锚点 |
| CLI 日更 | `daily_verified.run_daily(publish=True)` → 同一 `update_dataset`；`daily_verified.main` 另外调用 `industry_total_return_sync.sync` | 日更 JSON 报告及 CLI 输出；Wind 全A未纳入 |
| 独立行业全收益 | `industry_total_return_sync.sync` → CSI 官方候选 → 全收益身份/交易日/价格校验 → 独立 SQLite 表 | 与主市场快照不同版本 |
| 独立万得全A | `wind_alla_incremental.incremental_update` → Wind MCP 候选 → 身份/交易日/点位校验 → 独立 SQLite 表 | 与主市场快照不同版本 |
| 三棱镜 UI | `update_data.py` 生成 `strategyMetrics` → 快照 API → `web/app.js` | 8 组配置策略的图表、快照与日期范围 |

## 现行规则与问题定位

- A1：`web/app.js` 仍有 `calculateConfiguredRows` 前端算法和多次覆盖的 `renderConfiguredPrism`。正常快照带 `strategyMetrics` 时，后置覆盖返回后端指标，所以目前不能认定真实页面已经二次预热；若字段缺失，旧算法仍会重新计算。`buildConfiguredPrismRows` 还会再次调用该函数，存在可清除的绕行路径。
- A2：手动刷新只记录 ETF/主指数/日经结果；CLI 日更额外同步 17 个行业；万得全A仅有独立命令。现有 `job_dataset_results` 无采集/核验/生效三阶段、持续时间字段；总任务状态不能表达四类数据的各自版本。
- A3：`update_dataset` 和 `_update_dataset` 的 `require_reference_verification` 默认是 `False`；CLI 普通路径允许以 `False` 进入正式快照提交/激活。网页和 `run_daily` 显式传 `True`；必须防止任何未核验调用到达正式发布段。差异化规则位于 `gate_index_candidates` 及 ETF 来源策略，不可被全局宽松规则替代。

## 现有测试基线

命令：`D:\Anaconda3\envs\QuaTra\python.exe -m pytest tests/test_prism_metrics.py tests/test_update_data.py tests/test_daily_verified.py tests/test_index_verification.py tests/test_source_policy.py tests/test_industry_total_return_sync.py tests/test_wind_alla_incremental.py tests/test_jobs_v2.py tests/test_prism_ui.py -q`

结果：**83 passed，0 failed，0 skipped**（10.78 秒）。这是整改前离线相关测试；在线、生产数据写入和浏览器现场检查未运行，不能视为通过。

## 批次 A 复现与预期影响

| 问题 | 先红后绿测试设计 | 影响边界 |
|---|---|---|
| A1 | 用临时合成序列与后端 `calculate_prism_metrics` 生成 8 组逐日权威结果；执行实际 `buildConfiguredPrismRows`，比较全部字段、空值、首末有效日和缺口恢复；缺少后端指标时必须报错，不能前端重算 | 仅 8 组配置三棱镜的消费路径；原始成长/价值和行业四图不改 |
| A2 | 模拟主源超时、缺凭证、单行业失败、无新日期、重复执行和中断；手动与日更共享数据集定义和结果模型，检查独立失败不改变其他数据集结果 | 更新编排、任务结果模型及日更报告；不改变 Provider 和现有质量门禁 |
| A3 | 在临时数据根目录及测试数据库中验证无参考证据、身份冲突、超容差时，各正式入口拒绝发布且 Manifest/旧价格不变；合法例外仍按原规则放行 | `update_dataset` 入口与发布前保护，保留原分指数核验函数 |

## 回滚边界

本轮不得运行针对 `data/` 的真实刷新、迁移或重算。若代码回滚，只回退批次 A 的代码和测试改动；正式数据及历史证据无须回滚。
