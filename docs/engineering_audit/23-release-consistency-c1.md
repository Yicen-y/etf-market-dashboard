# C1：ETF／主指数发布一致性与恢复

日期：2026-11-20。范围：`scripts/update_data.py` 的 ETF 与主指数联合正式快照，以及 B3 的隔离发布器。所有故障注入均在临时 SQLite 和临时目录进行；本轮没有在线采集、生产发布、远程推送或部署。

## 现状与真实风险

改造前的调用链为 `update_dataset` → 原有质量门禁 → `publish_snapshot(activate=False)` → `commit_market_release`（价格、原始证据、canonical 与 `prepared` 行同一 SQLite 事务）→ `activate_snapshot`（`os.replace` 切换 `current_manifest.json`）→ `record_release_manifest(published)`。`_exclusive_update` 用数据目录下的 `.update.lock` 排斥并行更新。服务的行情快照路由通过 Manifest 读取 JSON，但数据中心／溯源等路由读 SQLite。

Manifest 是 ETF／主指数快照的正式版本指针。SQLite 提交后、Manifest 切换前，SQLite 已经是新行情而快照仍是旧行情。改造前的重启恢复在指针已经切换时可以仅凭指针认定发布完成；对待发布文件、门禁证据和数据库全量一致性的证明不足。服务在该窗口可能对不同路由返回不同版本。成功切换指针而最终状态写入失败，会留下 `prepared` 行和失败任务。

ETF／主指数以外的数据集有不同的持久化路径。C1 没有给行业指数、万得全 A 或 ETF 份额强加此 Manifest；这些路径需要各自的故障审计。

## 改造后的调用链与状态

正式入口（网页、CLI、每日更新均调用 `update_dataset`）在锁内先运行恢复及 `inspect_release`，再执行原有数据源、身份、日历和指数参考核验。数据无变化时沿用已有快照。发生变化时，预先比较候选快照与计划提交后的 SQLite *全部键和值*，随后保存门禁摘要，暂存 JSON 和 Manifest，再依次记录 `staged`、事务内 `prepared`、原子激活 Manifest、`published`。

| 持久状态 | 进入条件 | 下一步及失败处理 |
| --- | --- | --- |
| `staged` | 候选通过门禁；文件、哈希和审计行已写入，SQLite 行情未提交 | 对比提交前指纹；未提交则标记 `failed`，允许重试；指纹变化则阻断 |
| `prepared` | 行情、证据、canonical、审计行同一 SQLite 事务提交 | 核验门禁报告哈希、文件哈希、父版本、完整 SQLite 行情和既有指数参考门禁，才激活 Manifest；不确定则保留此状态并阻断 |
| `published` | Manifest 已原子切换，完成记录写入 | 终态；再次检查不生成新快照 |
| `failed`／`aborted` | 未提交前失败或能证明已安全撤销 | 保留失败阶段、异常类别、恢复动作，允许同一候选的新尝试 |

`VALIDATED` 和 `MANIFEST_ACTIVATED` 是门禁报告／Manifest 指针事实，`DB_COMMITTED` 对应 `prepared` 记录；没有第二个独立的正式版本指针。审计写入会校验状态转换，`published` 不能退回 `prepared`。审计记录保存 publication ID、batch ID、数据集范围、父快照、门禁结果、阶段时间、文件哈希、失败阶段及恢复动作。失败原因仅写异常类型，避免凭据进入审计表。

publication ID 由父快照 ID 和变更后的 ETF／指数交易日、标的、价格生成稳定摘要。原有 `same_published_market` 保持无变化幂等；审计表对未结束及已发布 publication ID 建立唯一索引。现有更新锁序列化任务，激活处另用 Manifest 锁和父版本比较，防止两个候选覆盖同一个旧指针。

## 恢复规则与读取保护

- 提交前失败：旧 SQLite 行情及 Manifest 均有效。重启时仅在提交前市场指纹相符时把孤立 `staged` 任务标为失败；否则阻断。
- SQLite 已提交、Manifest 未激活：核对 `prepared` 行、门禁报告及其哈希、暂存 Manifest 哈希、ETF／指数文件哈希、父版本、完整 SQLite 行情和既有指数差异化参考门禁，再通过原子替换激活。不能证明时不激活。
- Manifest 激活期间：暂存 Manifest 必须存在且与激活参数完全相同；数据文件先按哈希读取，父版本在锁内重新比较，最终指针用 `os.replace` 替换。
- Manifest 已激活而状态未完成：若指针和暂存版本相同且 SQLite／门禁重新核对通过，将原任务记为 `published`，不再次切换指针。
- 恢复再次失败：保留 `prepared` 和阻断证据；下一次运行可再核验。未跟踪的 SQLite 变化直接阻断正式更新。

`GET /api/data-center`、`/api/provenance`、`/api/research` 在响应前后检查待发布任务和 Manifest ID，若跨版本则返回 503。快照路由继续以 Manifest 为准。`/api/ready` 每次重新诊断 SQLite 与正式快照的键和值、文件和哈希，不能依赖曾经健康的缓存。数据目录中的旧 JSON 仅是兼容文件，不是正式指针。

只读诊断：`python -m scripts.release_diagnostics --data-root <目录> --database <SQLite>`。隔离环境中的显式恢复命令增加 `--recover`；该操作受更新锁保护。返回 `CONSISTENT`、`RECOVERY_REQUIRED` 或 `BLOCKED`，退出码分别为 0 或 2。正式环境运行 `--recover` 会写审计状态及可能激活发布，本轮未执行。

## 故障注入与兼容性验证

`tests/test_release_consistency_c1.py` 使用临时目录、临时 SQLite 和子进程 `os._exit(23)` 模拟 SQLite 提交后无 `finally` 的进程死亡。覆盖：缺少门禁证据、暂存 Manifest 篡改或缺失、质量门禁重新核对失败、旧指针变化、数据库不一致、孤立暂存、Manifest 切换失败及重试、已激活后重入、并行激活、HTTP 读取竞态、正式入口预检、旧审计表迁移、只读诊断、稳定 publication ID。B3 候选仍仅允许带 `.b3-isolated` 标记的隔离目录发布。原有 A/B 门禁测试与全量回归另行运行。

本轮最终全量测试：`671 passed, 24 skipped, 1 failed`。24 项均是在线指数验证的显式跳过：14 项需要 `RUN_INDEX_ONLINE=1` 和目标日期，另 10 项需要 `RUN_INDEX_ONLINE=1`。失败项 `test_fund_flow_workflow.py::test_daily_flow_uses_zero_axis_bars_with_signed_flow_values` 在本轮基线 HEAD 中已存在：断言要求五参数调用，HEAD 的页面调用还有第六个 `payload.codes` 参数；对应页面及测试在 C1 中无差异。风险为低，不涉及 C1 发布路径；按工作边界未修改资金流。

正式数据只执行只读检查：`release_diagnostics` 返回 `CONSISTENT`，正式快照 ID 为 `20261119T080207-bb22de18`，无待恢复任务。正式 SQLite SHA-256 为 `14a76d6d60964565267ce0f3bf42f494d4a1a747690fd2d2484db89dc2adcd63`，Manifest SHA-256 为 `6d3a15dcb6f2559f12c536b53be08950ba0f652b716f80958583074d715d3e64`，与本轮开始记录一致。

正式恢复只接受 `FORMAL` 门禁报告，并重新执行现有 `gate_index_candidates`；ETF 门禁以已存的通过报告及其哈希证明先前已执行，不重新发起在线采集。`ISOLATED_TEST` 仅在显式标记的非生产目录可恢复。收益口径、金融指标、Provider 优先级和指数差异化放行规则均未更改。

## 限制与下一步

1. 旧版发布没有 C1 门禁报告／暂存 Manifest 审计哈希，无法凭旧记录自动补证；遇到不确定状态需人工核对。正式环境首次启动会迁移审计表结构，但本次工作没有触碰正式库。
2. 直接绕开发布器修改 SQLite、Manifest 或快照文件会使诊断阻断；自动恢复不修复这类未经审计的修改。`jobs.db` 的执行任务状态与行情审计分开，响应丢失可能留下失败任务，正式版本以 Manifest 和发布审计为准。
3. 本轮没有验证在线 Wind／iFinD、网络文件系统或生产 Linux 故障。Windows 的文件替换已在隔离测试验证；跨主机并发和远端共享目录不在支持范围。
4. C2 建议逐数据集梳理各自权威版本、写入事务和读取边界；先为行业全收益与万得全 A 的 SQLite 增量更新补同级审计和故障注入，再评估 ETF 份额与资金流。C3 建议将发布任务与 `jobs.db` 对账，统一任务结果和正式版本的可观测性，并补生产只读巡检、恢复演练与人工处置手册。两者均未实施。
