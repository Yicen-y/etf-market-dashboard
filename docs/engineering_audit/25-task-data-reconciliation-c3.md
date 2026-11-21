# C3：任务状态与有效数据版本对账／数据基础设施收口

日期：2026-11-21。基线：C2 `a738adfe73c324a684c34b6fb7f0ca17d8770c6f`。本轮只增加任务与既有正式数据证据的关联、只读对账和受限的任务状态恢复。Manifest、行业／Wind SQLite 行情仍各自决定有效数据；`jobs.db` 不是行情版本指针。未开发 D。

## 正式入口与实际调用链

| 入口 | 任务记录及采集／核验／发布 | 有效事实与中断处理 |
| --- | --- | --- |
| 网页后台 `POST /api/jobs/update` | `server.queue_update` → `jobs.claim_job` → `_run_update_job` → `daily_verified.run_daily(publish=False)` → `update_data.update_dataset(task_id=...)` → C1 原门禁／发布器 → `update_orchestration.run_supplemental(task_id=...)` → `jobs.record_dataset_rows`、`set_job` | `jobs.db` 保存总任务及四类数据集结果、行业逐指数结果。主行情读 Manifest 和 C1 `release_manifest`；行业／Wind 读 C2 审计及行情表。中断后的旧任务由只读对账辨别，只有已证明生效时才修复任务状态。 |
| 旧网页 `POST /api/update` | `server.update` 现先领持久 Task ID，再执行原有正式门禁／补充更新；同样记录逐数据集结果 | 与后台入口共用原发布器；发生报错后保留分类任务记录。并行同窗口任务由既有 `claim_job` 拒绝。 |
| 主行情 CLI `python -m scripts.update_data` | `update_data.main` → `claim_job` → `update_dataset(task_id=...)` → C1 发布 → `market_results`、任务落库 | 仅含 ETF／主指数；`--index-only` 只记录指数。输出 Task ID，Manifest 仍为主行情权威版本。 |
| 每日 CLI `python -m scripts.daily_verified` | `daily_verified.main` → `claim_job` → 原有核验／发布 → `run_supplemental(task_id=...)` → 每日 JSON 及 `jobs.db` | JSON 仍是运行报告，不是正式版本。`--verify-only` 不创建发布任务。 |
| 行业独立 CLI、Wind 独立 CLI | 各自 `main` → `claim_job` → 原有 `sync`／`incremental_update` → C2 attempts／价格事务 → `jobs.db` | 行业按 17 个标的独立提交并记录部分成功；Wind 保留原日历与历史修订阻断。`attempt_id` 使用 `TaskID:UUID`，旧 attempts 不补造任务归属。 |
| ETF 份额／资金流 API 和 CLI | `fund_flow.api`／`fund_flow_sync` → `sync_recent` → 原始、清洗及指标表；已有 `SyncReport`／导入任务记录 | 本轮只读审阅。份额来源及有效清洗状态沿用 C2 诊断；旧同步记录没有与 C3 Task ID 唯一关联的证据，跨任务对账标记无法确认。未修改资金流公式。 |

程序直接调用 `update_dataset`／`sync` 而不经过上述正式入口时，保留旧接口兼容；若调用方未传 Task ID，不声称能追溯到某个 `jobs.db` 任务。请求真实起止日可从行业／Wind attempts 取得；主行情旧任务若没有保存逐来源窗口，只显示任务窗口，不推测请求起点。

## 状态与对账依据

任务结果为 `SUCCESS`、`NO_NEW_DATA`、`PARTIAL_SUCCESS`、`FAILED`、`PENDING_VERIFICATION`、`RECONCILIATION_REQUIRED`、`SKIPPED`。`jobs.db` 继续保留既有 `SUCCEEDED/PARTIAL/FAILED` 执行状态；只读对账另返回任务结果和逐数据集 `reconciliation`，因此最近任务失败不会把上一版有效行情误标为失效。`NO_NEW_DATA` 来自原有交易日历／发布规则及采集审计，不以自然日差计算滞后；没有已核实发布时间表时仍报告 `NOT_ASSESSED`。

- **ETF 与 14 条主指数**：`storage.inspect_release` 必须为 `CONSISTENT`；当前 Manifest 文件及 SQLite 全量值／哈希吻合；`release_manifest` 为 `published`；原有正式质量门禁报告包含 `FORMAL`、指数及 ETF `PASS`、参考核验要求和候选批次，且报告哈希与 Manifest、审计行一致。新发布把 Task ID 放进这份既有报告，使状态回写失败后仍能定位发布；缺少门禁证据或旧任务无法唯一关联时为 `UNCONFIRMABLE`。主行情当前最新日从正式快照读取。
- **17 条行业全收益**：逐条读取 C2 attempt ID、Provider／上游、请求区间、原始响应 SHA、确定性批次 ID、正式价格行及后续修订链。即使最新交易日不变，只要旧值／新值修订已合法提交，仍是 `SUCCESS`；后续合法修订会显示 `MATCH_SUPERSEDED`，不把原任务误报失败。并发同候选在 SQLite `BEGIN IMMEDIATE` 内重新计算实际新增／修订数，只允许一个任务声称完成写入。
- **万得全A**：attempt ID 关联请求和来源证据；成功时核对 Wind 批次原始哈希、实际价格行、`PASS` 交易日历及新增数。失败候选不代表旧有效数据失效。Wind 响应仍未自行证明分红再投口径，本轮没有把 `unverified` 升格为全收益证据。
- **ETF 份额／NAV／资金流**：C2 `dataset_health` 只读展示最新清洗日、来源、核验与原始证据缺口。没有逐同步任务的可靠写入血缘，不能把这些旧记录强行关联到某个 C3 Task ID。

`COMMITTED_REPORT_MISSING/FAILED` 仅在上述实际发布证据成立时出现；`RECONCILIATION_REQUIRED` 表示任务声明与有效事实冲突，`UNCONFIRMABLE` 表示旧任务或缺失尝试没有足够血缘。主行情 `PARTIAL` 即使快照一致，也保留未完成候选的状态；行业 `PENDING_VERIFICATION` 不会汇总为成功。任务报告成功而行情或快照不存在时，诊断为对账异常，不自动构造有效版本。

## 诊断、恢复及兼容性

只读命令：`python -m scripts.storage_audit --dataset-health --root <数据目录> --database <SQLite> --task-id <Task ID>`；或 `python -m scripts.task_reconciliation <Task ID> --data-root <数据目录> --database <SQLite>`。网页只读接口为 `GET /api/jobs/{job_id}/reconciliation`。输出逐数据集最新有效日、最近采集／成功核验／有效变化时间、最后失败、候选批次、当前版本证据及对账结论。异常详情只暴露分类，不回传可能含凭据的原始错误文本。

显式恢复：`python -m scripts.task_reconciliation <Task ID> --data-root <数据目录> --database <SQLite> --repair`。它只修改原 `jobs.db` 的结果和任务状态，不写行情、快照或 Manifest。主行情缺少正式门禁哈希或仍有 C1 待恢复发布时拒绝修复；行业／Wind 缺少原始哈希、价格行或日历合格证据时拒绝修复。主行情已生效但补充数据未知时，只修复已证明的主行情并将总任务标为 `PARTIAL`。同一恢复重试及恢复时任务结果回写再次故障均幂等。旧任务无唯一证据时保留原状态供人工处理，不补造血缘。

没有新增正式版本表或新的 Provider／Quality Gate／Publisher。既有 `jobs.db` 表结构无需迁移；新 attempts 的 ID 只是包含 Task ID 前缀，旧 ID 与旧任务仍可读取。代码回滚可 `git revert <本次 C3 提交>`，此前任务表与审计行仍可保留，不默认删除历史证据。

## 隔离测试与真实数据核对

C3 专项 `tests/test_task_reconciliation_c3.py`：29 项通过，覆盖全部成功／部分成功、上游失败／候选待核验、无新数据、主行情已发布但回写失败、报告成功而正式快照缺失、合法历史修订、重复与并发同候选、子进程 `os._exit(23)`、恢复再次写失败、只读诊断、旧入口和各 CLI。A～C2 及 Provider／C1 关键回归：181 项通过。全量隔离回归：722 通过、24 跳过、1 项既有资金流断言失败；24 项是需显式在线目标日期或 `RUN_INDEX_ONLINE` 的测试，未当作在线通过。唯一失败 `tests/test_fund_flow_workflow.py::test_daily_flow_uses_zero_axis_bars_with_signed_flow_values` 在 C1 基线中已存在，本轮未改对应页面／公式。

所有全量测试使用 `ETF_DATA_DIR` 指向临时 SQLite、jobs、Manifest 与快照副本。正式 `data/etf_market.db` SHA-256 验收前后均为 `4c7b3360af3c6078c06efa577c923a7e613b3fa7847f957328eb7f91da4a9276`；`data/current_manifest.json` 均为 `722945072d90ef489a5d1870df04c47218e338b002a5a40dd816302879f8a1b2`。只读 C1 诊断为 `CONSISTENT`，当前快照 `20261120T214711-75d828f6`，无待恢复快照；行业 17 条最新日均为 20261117，Wind 为 2026-11-17，ETF 份额 6 只存在。未执行在线 CSI／Wind／ETF 采集。

隔离检查时发现两项旧 CLI 测试仍沿用默认 `DATA_ROOT`；新增任务日志使它们产生了 10 条测试任务。已改为临时目录，并按精确 Task ID 清理了这些记录及 14 条子结果；随后确认正式 `jobs.db` 最近任务列表恢复为原有记录。`jobs.db` 因这次清理发生过文件写入，不能宣称其字节哈希从未改变；行情 SQLite、Manifest 和快照没有被测试写入。

## A～C3 完成度与进入 D 的条件

核心链路达到**可验收的工程基线**：A 的指标／门禁、B 的候选来源与影子验证、C1 的正式发布恢复、C2 的逐数据集证据与部分成功、C3 的任务对账和安全状态修复均有隔离测试。此结论不包含在线 Provider 可用性和生产 Linux 故障演练。C3 完成后停止数据基础设施连续改造，不启动 D。

| 等级 | 遗留问题与依据 | 对 D 的影响 |
| --- | --- | --- |
| BLOCKER | 无已知阻断**策略规则配置中心开发**的问题；C1 正式快照诊断 `CONSISTENT`，本轮故障注入未发现未经门禁发布。 | 可以开始 D 的设计；不表示所有来源已适合自动执行策略。 |
| P1 | Wind 881001.WI 响应未自证标的及分红再投收益口径（C2 诊断 `UNCONFIRMED_IN_RESPONSE`）；H00922 的 B3 `PENDING_EVIDENCE` 仍在。 | D 若引用它们，必须延续待核验限制，不能因数值接近自动启用正式规则。 |
| P2 | ETF 份额同键历史修订、来源切换、原始／清洗分步提交仍缺完整任务血缘；旧任务缺 Task ID 时无法安全补造；可靠来源发布时间表不足，不能自动判 `STALE`。 | 可作为专项待办；在规则配置中展示证据与日期，避免把自然日差当滞后。 |
| P2 | 一项既有资金流前端测试断言不符，C1 Git 基线已证明；在线测试 24 项未执行。 | 与 C3 发布／对账无关，进入相关功能改造前应修复并在线验收。 |
| P3 | 直接调用底层 Python 函数且不传 Task ID 的非正式脚本、旧批次和部分 ETF 来源缺少完整请求窗口或原始哈希。 | 只读诊断保持 `UNCONFIRMABLE`，以后按来源专项补证，不追填历史。 |

进入 D 时，策略规则必须继续读取已证明有效的正式数据及其价格日期；规则配置不应自行改变来源门禁、收益口径或自动切源。关于更广泛的任务／行情跨数据库原子性，本轮采用对账与受限恢复，不宣称存在分布式事务。
