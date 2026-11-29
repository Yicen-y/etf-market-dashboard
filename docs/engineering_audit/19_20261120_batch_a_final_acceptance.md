# 批次 A 最终验收（2026-11-20）

基线：当前工作区 `main`，起点 `3df2f638fc9ada175a1ac1e6f99177b3aef03e12`。本报告重新运行检查；不沿用前次测试结论。正式 `data/` 仅读取，浏览器使用 Manifest、发布文件和 SQLite 的临时副本。申万行业强弱等进入本轮前已有的未提交改动不属于批次 A。

## 结论

| 项目 | 结论 | 本轮独立证据 |
|---|---|---|
| A1 后端指标权威消费 | 通过 | 八组实际浏览器图表与发布快照逐日对照，192,128 个字段一致；时间窗口、结束日、策略切换正常 |
| A2 四类数据更新 | 通过（离线验收） | 四类子结果、失败隔离、缺凭证、Wind 连接/核验失败、单行业失败、无新数据、同日重试与任务恢复均由临时库测试覆盖 |
| A3 正式发布门禁 | 通过（离线验收） | 网页、CLI、日更入口均强制原参考核验；合成历史注入缺参考、身份冲突、点位超容差后旧价格及 Manifest 保留，候选留证 |

真实 CSI/Wind 上游和凭证现场联调未执行，不能把离线验收解释为实时数据源可用证明。现有差异化核验和来源审批仍由原模块决定，批次 A 未更改金融公式或放行阈值。

## A1：页面和历史序列

检查 `web/app.js`：配置三棱镜只从 `strategyMetrics` 取指标；前端只计算基准日累计收益用于展示。没有 `calculateConfiguredRows` 的 RSI、242 日均线、40 日收益差重算路径。缺少后端指标会明确报错。其余三棱镜与行业四图仍按原路径运行。

命令：`D:\Anaconda3\envs\QuaTra\python.exe tests/accept_batch_a_browser.py`。脚本复制当时已发布版本 `20261119T080207-bb22de18` 到临时目录，启动本机临时 API/Chrome；八组页面实际绘图行与发布指标全部日期、八字段、空值位置逐项一致（`1e-10`），合计 24,016 行、192,128 字段。四张图日期轴一致。逐组验证首日/末日、6M 快选、结束日截断，另验证从一组策略切到另一组后的日期序列。首日分别为六组 `2014-03-10`、中证2000组 `2015-03-02`、港股高股息组 `2016-01-07`；八组末日均为 `2026-11-18`。合成测试另外覆盖预热及中间缺口恢复。

## A2：独立任务矩阵

| 场景 | 预期和实际结果 |
|---|---|
| 全部正常 | ETF、主指数和两个补充数据集均报告成功/版本；Mock Wind 与行业均 `PUBLISHED` |
| 主行情源超时 | ETF/主指数 `FAILED`，行业可继续 `PUBLISHED`；原正式价格不被失败候选替换 |
| Wind MCP 断连 | Wind `FAILED/SOURCE_UNAVAILABLE`，行业仍可更新，Wind 旧日价格保留 |
| Wind 有数据但日历核验失败 | Wind `FAILED/VALIDATION_FAILED`，行业不回滚，Wind 旧价格保留 |
| 一个行业指数超时 | 现有行业同步维持 17 标的一批校验与一次事务提交；行业旧批次不变，Wind 不受影响 |
| 无新交易日、同日重复 | `NO_NEW_ROWS`，版本不变；人工重试与互斥由任务测试覆盖 |
| 缺 Wind 凭证 | `SKIPPED_MISSING_CREDENTIAL`，不伪装为成功且不调用 Wind 网络 |

手动异步入口 `/api/jobs/update`、兼容 `/api/update`、日更 `run_daily` 共享数据集及结果模型。每项保存采集、核验、生效状态、最近有效日、来源、错误码、耗时和各自版本。主行情快照与行业/Wind 的 SQLite 版本分开陈列。主任务 `SUCCEEDED` 与日更 `overall_state` 都不会把跳过或失败说成全部完成。

## A3：正式发布与来源门禁

- `/api/jobs/update`、`/api/update`、日更及 `scripts.update_data` CLI 调用均传 `require_reference_verification=True`；公开 `update_dataset` 和内部 `_update_dataset` 对显式 `False` 在采集/恢复/发布前拒绝。
- 660 日合成历史通过实际更新主循环分别送入无参考、价格指数身份冲突、超容差候选；三次均未执行 `publish_snapshot`，旧 Manifest/正式价格保持，原始候选与 `REFERENCE_GATE_*` 原因留证。已发布市场内容比较器使用固定旧版测试替身；比较器另有独立测试。
- 原合法例外测试仍通过：AkShare 独立证据且偏差低于五分、国证同日路线批准、港股原交易日历例外。未授权 Sina 备用 ETF 候选成功获取也被隔离，不能直接写正式价。

## 全量测试与已知问题

本轮命令：

1. `D:\Anaconda3\envs\QuaTra\python.exe -m pytest tests/test_prism_metrics.py tests/test_prism_frontend_authority.py tests/test_prism_ui.py tests/test_ui_interactions.py tests/test_update_data.py tests/test_update_orchestration.py tests/test_daily_verified.py tests/test_daily_reliability.py tests/test_index_verification.py tests/test_index_convergence.py tests/test_source_policy.py tests/test_release_entry_guard.py tests/test_fallback_quarantine.py tests/test_industry_total_return_sync.py tests/test_wind_alla_incremental.py tests/test_jobs_v2.py tests/test_job_detail.py -q` → **147 passed**。
2. `D:\Anaconda3\envs\QuaTra\python.exe -m pytest tests -q -rs` → **584 passed，1 failed，24 skipped**。
3. `D:\Anaconda3\envs\QuaTra\python.exe tests/accept_batch_a_browser.py` → 八组 Chrome 浏览器验收通过。

24 项跳过均有显式在线开关：`test_index_latest_online.py` 的 14 项需要 `RUN_INDEX_ONLINE=1` 加目标日期；`test_index_verification_online.py` 的 10 项需要 `RUN_INDEX_ONLINE=1`。它们核验真实上游当前可达性，离线 A1～A3 的逻辑验收不依赖它们；真实源运行风险仍存在。没有发现 A 核心测试被标为 `xfail` 或静态跳过。另有一处旧锚点黄金样本的条件 `pytest.skip`，本轮未触发；属五年之锚模块，不计入这 24 项。

唯一失败：`tests/test_fund_flow_workflow.py::test_daily_flow_uses_zero_axis_bars_with_signed_flow_values`，**P2，旧测试断言过时**。`git blame HEAD -- web/fund-flow.js` 显示第 179 行在 `b1a1893c`（2026-11-19 07:45:44 +0800）已加入第七参 `payload.codes`；`git blame HEAD -- tests/test_fund_flow_workflow.py` 显示第 30 行六参断言来自 `602a1eb2`（2026-11-01）。两文件在当前批次 A 的 `git diff` 中均无改动。此失败在 A 工作开始前已存在，且不影响 A1～A3 行为；按本轮边界不改资金流业务。

## Git、兼容与回滚

批次 A 可作为独立提交；提交时必须用选择性暂存排除已有的申万行业强弱/文档改动，尤其 `server.py` 中的行业强弱路由。旧 API 字段不删除，任务结果只加列；本轮不做生产库迁移操作。若需回滚，在确认没有与后续 B 提交交织后使用提交的反向补丁，保留现存数据目录和历史证据；若 B 已提交，先单独回退 B，再回退 A。未推送、未部署。
