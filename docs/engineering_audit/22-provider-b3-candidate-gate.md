# B3 Provider 候选门禁与隔离发布验收（2026-11-20）

## 范围与结论

本轮在 B1 Registry 和 B2 Source Selection Policy 之上增加候选审核入口。仅 H00922 主指数完成端到端试点。真实归档候选的审核结果是 **PENDING_EVIDENCE**；Mock 候选仅证明隔离发布链路可以工作。正式运行入口、来源优先级、金融计算、正式数据库、快照和 Manifest 均未改动；没有自动切换主源。

## 调用链与模块职责

改造前：

```text
update_data.update_dataset
  → 既有 ETF/指数获取函数
  → ETF 备用源政策 / index_verification.gate_index_candidates
  → storage.publish_snapshot(activate=False)
  → storage.commit_market_release
  → storage.activate_snapshot → record_release_manifest

B1 ProviderRegistry.fetch → FetchResult（仅候选）
B2 SourceSelectionPolicy.select → ShadowRunner（只比对）
```

新增的 **隔离试点链路**：

```text
DataRequest → Dataset/Instrument Registry → SourceSelectionPolicy.select
  → ProviderRegistry.fetch → CandidateAuditService.review
  → 身份、口径、来源证据、交易日检查
  → 原有 index_verification.gate_index_candidates
  → APPROVED / REJECTED / PENDING_EVIDENCE
  → 仅 APPROVED + ISOLATED_TEST grant + .b3-isolated 标记
  → IsolatedCandidatePublisher → 原有 publish_snapshot / commit_market_release /
     activate_snapshot / record_release_manifest
```

`ProviderRegistry` 仅获取并标准化候选；`SourceSelectionPolicy` 仅确定采集角色和顺序；`CandidateAuditService` 保存审核证据并调用现有门禁；`IsolatedCandidatePublisher` 只对 H00922 测试夹具开放。主采集调度算法没有调用 B3 模块，因此未配置 Provider 不会额外发起在线请求。

## 原有数据集门禁与发布映射

| 数据集 | 当前采集入口 | 已有质量门禁 | 正式发布路径 | B3 范围 |
| --- | --- | --- | --- | --- |
| ETF 日行情 | `update_data.update_dataset` → `LegacyEtfAdapter(fetch_product_history)` | `validate_fetch_result`、`validate_records`；非东方财富数据走 `source_policy.compare_backup`、已归档主源重叠、华泰柏瑞独立核验或手工证据 | `publish_snapshot` → `commit_market_release` → `activate_snapshot` | 门禁保持原样，未接入 B3 发布 |
| 14 条主指数 | `update_data.update_dataset` → 官方 HTTP、首趋 E 指、AkShare 备用路径 | `validate_index_records`；`index_verification.gate_index_candidates` 按官方参考身份、原始哈希、逐日点位与指数专属容差放行 | 同一 ETF/指数双数据集快照和 SQLite release | H00922 隔离试点复用原门禁 |
| 17 条行业全收益 | `industry_total_return_sync.sync` → CSI 官方 HTTP | `industry_total_return_sync.validate` 校验官方原始响应、英文全收益名称、指数代码、正值、交易日和区间完整性 | `industry_total_return_prices` / `industry_total_return_batches`，独立事务 | 仅盘点，未接入 B3 |
| 万得全A | `wind_alla_incremental.incremental_update` → Wind MCP `index_data.get_index_kline` | Wind 工具/字段身份、正值、日期去重、缺日、历史修订、`verify_calendar` | `wind_index_daily_prices` / `wind_index_kline_batches`，独立事务 | 仅盘点，未接入 B3 |

行业全收益和万得全A使用独立表与发布机制，不能套用主指数快照门禁。B3 对其他 Dataset 的审核会返回 `DATASET_GATE_UNAVAILABLE`，不会发布。

## 候选审核合同

`CandidateAuditService.review(request, provider_id, role, candidate_batch_id, grant, trading_dates)` 输出结构化记录，包含数据集/标的、Provider/上游/符号、区间、口径、来源规则与证据、原始响应 SHA256、解析器版本、官方门禁及逐日失败、最终状态和原因。审核库为**独立的临时** `provider_candidate_audit.sqlite`，候选原始响应存于 `candidate_evidence/`。记录使用批次 ID 幂等，同一 ID 搭配不同请求会拒绝；不写正式价格表。

三个判断彼此独立：

- `identity_verified`：所选路由、符号、候选原始数据及已声明口径通过检查；不能由数值相似反推。
- `numeric_matched`：要求完整交易日范围，并通过原有主指数参考门禁；无参考、缺日、异常值均不能成立。
- `publication_eligible`：还要求候选角色及明确的隔离授权。B3 没有任何生产授权机制，不能把此字段解释为真实来源取得生产发布资格。

上游独立性单独记录。不同 Provider ID 或不同声明的 Upstream ID 本身都不能证明独立原始来源；本轮未验证独立原始来源，`independent_upstream=false`。授权凭据 `CandidateGrant` 仅支持 `ISOLATED_TEST`，发布器还检查临时目录 `.b3-isolated` 标记、审核库、原始响应哈希、授权哈希和快照夹具标记。凭据或证据更改后拒绝发布。

## H00922 真实离线试点

使用 B2 的 2019 年 AkShare/CSI 归档响应（原始 SHA256：`f990b2becb3a26aa153b323c7f49580d36f1511ed7f188ff62f8608961925a24`）。将正式 SQLite 只读备份到临时目录，复制并校验两批官方参考原始文件，然后在副本执行审核。没有在线请求。完整交易日为 2019-01-02 至 2019-12-31，共 244 日。

| 项目 | 结果 |
| --- | --- |
| Dataset / Instrument | `index_daily_close` / `INDEX:CSI:H00922` |
| Provider / 实际上游 / 符号 | `archived_akshare_csi` / CSI / `H00922` |
| 收益口径 | CSI Total Return、INDEX_POINT、CNY、MAINLAND；归档英文名称含 `Total Return` |
| 官方参考证据 | 两批 CSI 官方原始文件哈希校验通过；244 个交易日覆盖 |
| 既有门禁 | `index_verification.gate_index_candidates`：244/244 通过，失败 0 |
| 来源独立性 | AkShare 通道与官方 HTTP 均取自 CSI，不是独立原始发布方 |
| 三个状态 | `identity_verified=true`，`numeric_matched=true`，`publication_eligible=false` |
| 最终审核 | `PENDING_EVIDENCE`：`SOURCE_ROLE_NOT_CANDIDATE`、`NO_CANDIDATE_GRANT` |
| 发布 | 未尝试 |

审核前后正式 SQLite 的 SHA256 均为 `14a76d6d60964565267ce0f3bf42f494d4a1a747690fd2d2484db89dc2adcd63`；正式 Manifest 的 SHA256 前后均为 `6d3a15dcb6f2559f12c536b53be08950ba0f652b716f80958583074d715d3e64`。复现命令：

```powershell
python -m scripts.provider_candidate_b3_cli --database data/etf_market.db `
  --archive data/raw/market/59a16891fcf647fbb99c7001ca8a91f1/index-H00922-20190102-20191231-f990b2becb3a26aa.bin `
  --archive-sha256 f990b2becb3a26aa153b323c7f49580d36f1511ed7f188ff62f8608961925a24 `
  --policy docs/engineering_audit/b2_h00922_shadow_policy.json
```

默认在系统临时目录执行并退出后清理副本；指定 `--evidence <空目录>` 可保留审核 SQLite、复制的官方原始文件、候选响应和 `review-result.json`。CLI 只接受离线归档，没有在线模式。

## Mock 隔离发布与失败验证

测试夹具提供两日 H00922 候选、带 SHA256 的原始字节、官方参考、准确交易日和 `ISOLATED_TEST` 授权。`CandidateAuditService` 调用现有门禁后得到 `APPROVED`。`IsolatedCandidatePublisher` 使用旧发布器暂存 ETF/指数双快照，写入临时 SQLite 原始观察、canonical 与两条历史修订，最后激活临时 Manifest；测试断言 Manifest 为新版本、指数快照与 SQLite 最新点位一致。Mock 上游 `MOCK_TEST` 仅为技术夹具，不是经认证的金融数据源。

不合格案例覆盖符号错、指数身份错、价格/全收益混用、`UNKNOWN`、超容差、无官方参考、官方身份缺失、官方原始哈希错误、缺日、重复日期、无候选资格、主源失败后备用源仅进入审核、Shadow 不得发布、候选原始证据变更。拒绝或待核验时，临时价格和 Manifest 保持旧值。重复提交同一候选批次只审核一次；重复发布已成功批次返回原 Manifest，不制造第二版。快照暂存失败、SQLite 事务失败均保留旧有效版本和旧 Manifest。

原发布器在**SQLite 已提交、Manifest 激活失败**的窗口仍依赖既有 prepared release 恢复机制；B3 未重写此事务边界，下一阶段应专门做故障注入和恢复审计。

## 迁移清单与风险

1. ETF：将 `source_policy` 的东方财富/Sina/华泰柏瑞及手工放行凭据映射为候选证据，但仍调用原备用源门禁；保留未复权收盘口径。
2. 其余主指数：逐条登记 CNI/CSI 身份、原始参考证据、特别交易日与各自容差；先影子后候选。
3. 行业全收益：包装原官方 HTTP fetch 和 `industry_total_return_sync.validate`，保持 17 条完整区间事务发布。
4. 万得全A：包装 Wind MCP 响应和既有增量修订/日历门禁，不能把 `unverified` 口径直接提升为正式授权。
5. iFinD：`UNKNOWN` 收益类型需官方符号映射及收益口径证明；相似点位不够。
6. ETF 份额/NAV：先完成 Provider 输出合同和质量规则盘点；本轮没有接入。

批次 C 前仍需处理独立上游来源证明、交易日历证据版本、Wind/iFinD 标准化、ETF 份额/NAV、历史修订审计和异常状态展示。本轮不实施这些改造。

## 测试记录

```powershell
python -m pytest -q tests/test_provider_candidate_b3.py
python -m pytest -q tests/test_provider_registry.py tests/test_provider_shadow.py `
  tests/test_source_policy.py tests/test_providers_v2.py tests/test_index_verification.py `
  tests/test_release_entry_guard.py tests/test_release_recovery.py `
  tests/test_update_orchestration.py tests/test_industry_total_return_sync.py `
  tests/test_wind_alla_incremental.py
python -m pytest -q -rs --disable-warnings
```

B3 专项 22 项通过。B1/B2/关键质量门禁回归连同 B3 共 118 项通过。全量回归 639 项通过、24 项跳过、1 项失败。跳过的 14 项需显式在线目标交易日；另 10 项为 `RUN_INDEX_ONLINE=1` 才运行的在线 Provider 测试，均未执行。唯一失败是 `tests/test_fund_flow_workflow.py::test_daily_flow_uses_zero_axis_bars_with_signed_flow_values`：测试要求 `renderChart(..., "bar")`，而 Git 基线的 `web/fund-flow.js` 已使用 `renderChart(..., "bar", payload.codes)`。这两个文件对 B2 HEAD 均无差异，故该断言属于本轮之前的失败，风险限于资金流 UI 字符串断言，B3 不改动。
