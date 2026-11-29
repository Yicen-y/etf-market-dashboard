# 2026-11-19 批次 A 整改验收

范围：仅 A1、A2、A3。基线见 `17_20261119_remediation_baseline.md`。现有金融公式、数据源选择规则、差异化指数放行标准、生产数据和股息率功能均未改动；B～G 仅列计划。

## 执行结论

| 项目 | 状态 | 风险 | 现场操作 |
|---|---|---|---|
| A1 三棱镜后端指标权威消费 | 已完成 | 低 | 无；浏览器现场交互复核尚未执行 |
| A2 四类数据统一更新结果 | 已完成，真实上游待现场验证 | 中 | Wind 凭证和 CSI/Wind 连通性验证需在本机完成 |
| A3 正式行情发布强制原核验门禁 | 已完成，隔离全流程演练待现场复核 | 中 | 无需为代码检查配置凭证；正式刷新尚未执行 |

## 变更与数据边界

- `web/app.js`：`buildConfiguredPrismRows` 只读取已发布 `strategyMetrics`，前端仅做截止日筛选和累计收益展示归一化；移除 6 条旧的前端重算和覆盖路径。缺少已发布指标时显式报错。四图及复合图交互未改。
- `scripts/update_orchestration.py`：四类数据集共享标识与结果结构。行业全收益和 Wind 全A分别调用既有同步函数并独立报告；不新建 Provider、不绕过原校验。各自保留交易日作为版本，ETF/主指数保留快照 ID。
- `scripts/daily_verified.py`、`server.py`：日更、异步手动刷新及兼容同步入口 `/api/update` 使用相同的补充数据任务和状态字段。Wind 凭证缺失明确记录 `SKIPPED_MISSING_CREDENTIAL`；主行情失败时补充数据继续执行。异步任务锁、任务 ID、同日重试、心跳和原有错误语义保留。
- `scripts/jobs.py`、`web/job-detail.html`、`web/job-detail.js`：逐数据集结果新增采集、核验、生效状态、持续时间和版本字段；旧字段保留，旧库以新增列迁移，旧任务保留“历史详情不完整”提示。
- `scripts/update_data.py`：`update_dataset` 和 `_update_dataset` 默认要求参考核验，显式 `False` 在加锁、恢复、采集及发布前立即拒绝；CLI 的普通、`--index-only`、`--h00922-only` 正式更新一律传 `True`。被拒候选在“快照无新变化”路径仍保存原始记录和质量问题，结果会标出被拦截原因。原 `gate_index_candidates` 及 ETF 来源策略未改。
- 新增测试：`tests/test_prism_frontend_authority.py`、`tests/prism_frontend_contract.cjs`、`tests/prism_snapshot_audit.cjs`、`tests/test_update_orchestration.py`、`tests/test_release_entry_guard.py`；少量现有测试更新以模拟补充数据任务和新的 CLI 结果结构。

本次没有调用真实更新器写入默认 `data/`，没有改变正式 SQLite、`current_manifest.json`、`releases/`、`raw/`。所有写入测试使用 pytest 临时目录；已发布 `index_prices.json` 先复制到临时目录再做只读对照。没有 Git 提交、推送或部署。

## A1：修复前后逐日证据

基线发现旧的前端计算函数确实存在，但正常快照已有 `strategyMetrics` 时，后置覆盖通常直接返回后端字段，因此**不能声称线上首日已发生二次预热**。修复前的正常快照首个有效日与修复后相同；修复掉的是后端字段缺失时的重算回退及重复路径。缺字段的先红后绿测试先观察到前端重算，再确认现在报错。

用已发布快照副本对八组策略所有记录的 8 个指标逐日核对，日期顺序、空值位置完全相同，数值误差上限为 `1e-10`；实际比较均为零差。合计 **24,008 个交易日 × 8 字段 = 192,064 个字段**。另用合成黄金样本覆盖预热、缺口恢复、末日、策略切换和结束日期缩短。

| 策略 ID | 行数 | 修复前正常快照首个有效日 | 修复后首个有效日 | 末日 |
|---|---:|---|---|---|
| dividend-hs300 | 3,087 | 2014-03-10 | 2014-03-10 | 2026-11-17 |
| growth-value-300 | 3,087 | 2014-03-10 | 2014-03-10 | 2026-11-17 |
| csi2000-hs300 | 2,849 | 2015-03-02 | 2015-03-02 | 2026-11-17 |
| nonferrous-chemical | 3,087 | 2014-03-10 | 2014-03-10 | 2026-11-17 |
| banks-exbank-financial | 3,087 | 2014-03-10 | 2014-03-10 | 2026-11-17 |
| dividend-growth-300 | 3,087 | 2014-03-10 | 2014-03-10 | 2026-11-17 |
| dividend-a-share | 3,087 | 2014-03-10 | 2014-03-10 | 2026-11-17 |
| dividend-a-hk | 2,637 | 2016-01-07 | 2016-01-07 | 2026-11-17 |

快照已按分析就绪日起始裁剪，因此这 8 个字段在各策略首行均非空；合成序列额外验证预热期和中间缺口。前后首日相同是审计结果，不将其伪装成日期修复。

## A2：结果模型与失败隔离

共同字段：`dataset_id`、`state`、`fetch_status`、`verification_status`、`publication_status`、`latest_date`、`provider`、`reason_code`、`error_type`、`duration_ms`、`version`、新增/复核行数。`snapshot_id` 是 ETF/主指数版本；行业全收益与 Wind 全A是独立 SQLite 数据集，其 `version` 为该数据集最近有效日。手动任务 `SUCCEEDED` 只有四类数据均完成或无新行；任一补充项失败/跳过时为 `PARTIAL`。日更报告增加独立的 `overall_state`，原 `publication.status` 仍只描述主行情快照，避免把两者混同。

| 离线场景 | 核验结果 |
|---|---|
| 行业与 Wind 都成功 | 两项均 `PUBLISHED`；主行情成功时手动任务有四项结果 |
| 主行情超时 | ETF、主指数分别 `FAILED`；行业仍可 `PUBLISHED`；旧行情由原发布事务保护 |
| 行业上游超时/单项失败 | 行业 `FAILED/UPSTREAM_TIMEOUT`；Wind 可独立 `PUBLISHED`；行业旧 SQLite 行不变 |
| Wind 无凭证 | Wind `SKIPPED/SKIPPED_MISSING_CREDENTIAL`，不触发 Wind 网络调用；行业可更新；手动任务为 `PARTIAL` |
| 无新交易日及同日重复 | `NO_NEW_ROWS`，版本不变 |
| 拒绝单个指数候选 | 主指数数据集 `PARTIAL`，具体标的 `FAILED` 并列出 `REFERENCE_GATE_*`；其它合格数据集可完成 |
| 中断、互斥和同日人工重试 | 原任务测试覆盖孤儿任务回收、原子认领和重试 |

行业同步仍保持既有 17 标的一批校验、一次事务提交：单标的无效将使行业数据集失败并保留行业旧版，Wind/主行情不受影响。逐行业失败隔离列入批次 C，不能在本批次改变既有发布口径。真实 CSI/Wind 访问、Windows 凭证读取与页面浏览器交互未现场执行，需本机部署后复核。

## A3：入口与门禁证据

| 正式入口 | 核验传递 | 发布保护 |
|---|---|---|
| `/api/jobs/update` 与指数单独回退 | 显式 `True` | 同一 `update_dataset` 加锁及门禁；任务测试验证调用 |
| 兼容 `/api/update` | 显式 `True` | 同一 `update_dataset`；补充任务另有结果 |
| `daily_verified.run_daily` / CLI | 显式 `True` | 同一 `update_dataset`；日更测试验证调用 |
| `python -m scripts.update_data` 普通、`--index-only`、`--h00922-only` | CLI 强制 `True` | 入口测试验证全部模式 |
| 直接调用 `update_dataset` / `_update_dataset` | 默认 `True`；显式 `False` 抛错 | 在加锁、恢复、采集、canonical、Manifest 前拒绝 |

`storage.publish_snapshot`、`activate_snapshot` 是原有内部发布原语；`windows_local_release.rollback` 是停机备份恢复，不是行情候选采集入口。正式行情路径只由 `update_data.py` 组合它们，顺序为：保存原始候选/核验证据 → 按指数门禁检查变动点位 → 准备快照 → 写 canonical → 激活 Manifest。新增参数化离线测试分别注入缺参考、身份冲突、超容差候选；还用 660 日合成历史运行实际 `update_dataset` 主循环，确认原始候选和拒绝原因留证、旧正式价格与 Manifest 不变、未调用 `publish_snapshot`。这个离线循环对“已发布市场内容未变”比较器使用固定旧版测试替身，比较器本身另由现有测试验证。既有测试确认合法 AkShare 独立原始证据且偏差低于五分、国证同日路线审批仍按原规则放行。`False` 入口拒绝测试也在临时目录验证旧 Manifest 不变。未执行真实来源驱动的端到端正式发布注入，仍需隔离副本演练，不可把单元测试说成现场演练。

## 测试与 QA

| 命令 | 本次结果 |
|---|---|
| 基线 `python -m pytest` 指定 9 个相关文件（见基线） | 83 passed，0 failed，0 skipped |
| `D:\Anaconda3\envs\QuaTra\python.exe -m pytest tests/test_prism_metrics.py tests/test_prism_frontend_authority.py tests/test_prism_ui.py tests/test_update_data.py tests/test_update_orchestration.py tests/test_daily_verified.py tests/test_daily_reliability.py tests/test_index_verification.py tests/test_index_convergence.py tests/test_source_policy.py tests/test_release_entry_guard.py tests/test_industry_total_return_sync.py tests/test_wind_alla_incremental.py tests/test_jobs_v2.py tests/test_job_detail.py -q` | 最终 137 passed，0 failed，0 skipped |
| `D:\Anaconda3\envs\QuaTra\python.exe -m pytest tests -q` | 570 passed，1 failed，24 skipped；此时尚未添加最后 1 个兼容入口用例 |
| `D:\Anaconda3\envs\QuaTra\python.exe -m pytest tests -q -k 'not test_daily_flow_uses_zero_axis_bars_with_signed_flow_values'` | 最终 581 passed，24 skipped，1 deselected，0 failed |
| `node --check web/app.js` 与 `node --check web/job-detail.js` | 两项通过 |
| `python -m py_compile server.py scripts/update_data.py scripts/daily_verified.py scripts/update_orchestration.py scripts/jobs.py` | 通过 |
| `git diff --check` | 无空白错误；Windows 工作区给出既有 LF→CRLF 提示 |

全量测试中唯一失败项 `tests/test_fund_flow_workflow.py::test_daily_flow_uses_zero_axis_bars_with_signed_flow_values` 是旧断言只接受六参 `renderChart(...,"bar")`，而 `HEAD` 中未改动的 `web/fund-flow.js` 已传第七参 `payload.codes`。本批次未修改这两个文件；该失败并非本批次回归。24 项跳过为测试自身的环境/在线条件跳过，不能计为通过。未做浏览器现场检查、真实上游更新、生产发布或服务器部署。

三轮自查：①八组已发布指标逐日一致，金融公式未改；②无凭证、上游失败与显式关闭核验均不能伪装成成功，原差异化门禁仍在；③旧 API 字段、任务锁与重试保留，测试只写临时目录。回滚时应**按本报告列出的批次 A 代码片段逐项撤销**，不要对已有未提交修改的 `server.py`、`web/navigation.js`、申万行业文件或文档执行整文件 `git restore`；无需回滚生产数据。

## B～G 后续实施顺序（未实施）

| 批次 | 目标和预计模块 | 验收重点 |
|---|---|---|
| B | Provider 能力、Dataset/Instrument 注册与候选层；封装 `providers.py`、`fetch_data.py`、行业和 Wind 适配器 | 新 Provider 默认仅参考，不自动获得正式发布资格 |
| C | 来源身份、原始证据、失败分类和逐行业隔离；扩展核验与质量记录模块 | 已发布点位可追溯，历史问题留证，故障不隐式切源 |
| D | 三类策略独立规则模板、版本与变更审计；SQLite 配置层 | 默认历史结果不变，修改一类不波及另一类，可回退 |
| E | 信号状态与新事件、逐日回放；基于现有指标和规则版本 | 无未来函数，缺数据返回不可判定，可重复重放 |
| F | 首屏策略监控总览；新增页面/API，复用现有图表 | 数据健康、新事件、持续状态和详情可追溯 |
| G | 阈值敏感性、样本外验证、性能基准、缓存与交付整理 | 金融序列不变，真实 P50/P95 基准，缓存按版本失效 |

下一批开始前唯一需要用户决策的是 B 批候选 Provider 的升级审批人和审批记录形式；本轮没有据此改变任何来源资格。
