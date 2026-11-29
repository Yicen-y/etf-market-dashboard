# C2：逐数据集质量与故障审计

日期：2026-11-20。代码基线：C1 `e2e4ee1a968d7b92e2e1dcaf535d4eccc1f5816b`。T 表示隔离测试验证，R 表示代码审查确认，U 表示仍未验证。此文档描述 C2 的独立 SQLite 路径，不改变 C1 的 ETF／主指数 Manifest 机制。

## 实际链路与审计矩阵

| 数据集与标的 | Provider／真实上游；口径及单位 | 入口、标准化、原始证据 | 质量门禁、事务、有效版本、恢复与修订 | 证据等级和风险 |
| --- | --- | --- | --- | --- |
| `etf_daily_close`、`index_daily_close`；ETF 及 14 条主指数 | 原有多 Provider／各自上游；ETF 既有复权口径、指数原有收益口径 | `update_dataset` → 原有采集／核验 → `raw_observations`、JSON 快照；详见 C1 | 原有差异化门禁，ETF／主指数联合 SQLite 事务，Manifest 是正式快照指针；C1 审计、幂等恢复及故障注入保持不变 | T：C1 回归；本轮未改变映射、公式或发布器 |
| `industry_total_return`；下列 17 条 `INDEX:CSI:<代码>` | `official_industry_http`／中证指数 CSI；`total_return`，点位 | `industry_total_return_sync.sync` → 官方 `_fetch` → `tradeDate/indexCode/closeValue`；`industry_total_return_batches` 保存原始字节与 SHA-256，新增逐条 attempt 记录；Provider Symbol 为 `<代码>.CSI` | 中证返回身份、英文全收益名称、原始哈希、正有限值、去重、交易日及区间完整性；每条指数独立 SQLite 事务，价格表当前行即有效值；失败保留该条旧行情，其余继续；修订记录旧／新值与批次 | T：部分成功、故障、修订、重复、强制进程中断；U：在线 CSI 和官方发布时间表。既有历史没有 C2 attempt，不补造 |
| `wind_alla_daily_close`（任务别名 `wind_all_a`）；`INDEX:WIND:881001.WI` | `wind_mcp_index_kline`／Wind MCP `index_data.get_index_kline`；`return_type=unverified`、指数点位 | `wind_alla_incremental.incremental_update` → Wind CLI → K 线字段；`wind_index_kline_batches` 存请求、原始字节及 SHA-256；新增 attempt／修订候选 | 原有请求工具、字段、正值、实际交易日历及历史一致性门禁；单 SQLite 事务，`wind_index_daily_prices` 当前行有效；历史修订继续阻断并留候选证据，失败不改价格；重复无新日记录 `NO_NEW_DATA` | T：隔离超时、修订、结构／身份、缺日、提交失败；U：在线 Wind。Wind K 线响应未直接携带 881001.WI 和分红再投口径声明，诊断标识 `UNCONFIRMED_IN_RESPONSE`，不能仅凭数值推定身份或分红再投口径 |
| `etf_shares`、`etf_nav`、资金流；6 只 ETF | `akshare_sse_shares`／上交所 SSE；`akshare_szse_shares`／深交所 SZSE；`akshare_nav`／东方财富净值。AkShare 是适配库，同一交易所的直连回退不算独立上游 | `fund_flow_sync` → `sync_recent` → 原始份额／NAV 表 → `rebuild_materialized`；份额换算为万份，NAV 为元／份。来源表记录 URL、时间和版本，但大部分原始文件／哈希缺失 | `RawETFRecord` 身份、非负值与份额范围，按有效交易日对齐 NAV；公司行为仅在依据核验后调整；清洗表 `PASS/WARNING/BLOCKED`，指标表存计算版本。原始行按复合键 `INSERT OR REPLACE`，清洗重建另一步提交；无 Manifest | R：既有质量与公司行为规则；T：原有相关单元测试、只读诊断；U：官方在线来源、原始响应重放、份额同键修订与跨两步崩溃恢复。C2 未修改计算及页面 |

17 个行业映射（均为 `INDEX:CSI:<代码>`／`<代码>.CSI`）：煤炭 H20596、有色金属 H00819、军工 H20229、新能源汽车 H20522、白酒 H20539、食品饮料 H00807、医疗 H20451、创新药 H21152、银行 H20180、证券 H20168、保险 H20595、地产 H20025、半导体 H20184、计算机 H20651、人工智能 H21071、光伏 H21151、新能源 H00941。ETF 份额标的：`ETF:SH:510300`、`ETF:SH:510310`、`ETF:SH:510330`、`ETF:SH:510320`、`ETF:SH:510350`、`ETF:SZ:159919`；五只 `.SH` 份额来自 SSE，159919.SZ 来自 SZSE。NAV 由东方财富接口取得。主指数与 ETF 日行情逐标的映射及备用条件见 B1 矩阵 `20_20261120_provider_catalog_and_design.md`；C2 未改变其身份。

## C2 改动与证据规则

行业更新现在逐条获取、核验并提交。每条指数的 `SUCCESS`、`NO_NEW_DATA`、`FAILED`、`PENDING_VERIFICATION` 分开记录；一个失败不会回滚另一条已合格指数。成功时价格、原始批次、修订和 attempt 在同一事务。身份、全收益名称、哈希、缺失交易日或结构不合格时只存候选审计，不写正式价格。重复相同响应可复用稳定原始批次 ID；历史修订沿用原有校验规则，记录旧值、新值、时间和两个批次。`run_supplemental` 保留逐条结果，部分成功不再标为全部发布。行业与万得全 A 之间仍独立执行。

Wind 更新保留原有拒绝历史修订的规则；失败回滚后用同一 SQLite 的新增审计表保存分类与原始响应哈希／候选字节。请求成功但工具、字段、日历或旧值冲突时记 `PENDING_VERIFICATION`。新交易日数据与 `SUCCESS` 审计同一事务，无新交易日记 `NO_NEW_DATA`。未运行 Wind 在线请求。旧历史缺少 C2 attempt，不反向生成成功记录。

只读诊断沿用 `scripts.storage_audit`：`python -m scripts.storage_audit --dataset-health --root <数据目录> --database <SQLite>`。每条行业、Wind、6 只 ETF 显示最近有效日、来源、最近采集与失败、核验结果、原始证据、修订次数及最大已观察日变动。该变动只用于人工查看，不设通用涨跌幅发布阈值。没有可靠来源发布时间表时输出 `freshness=NOT_ASSESSED`，不会按自然日自动判 `STALE`。正式库只读检查显示：C1 市场 `CONSISTENT`；17 条行业最新日均为 20261117，原始批次哈希可核对，但旧批次无 C2 attempt；Wind 最新日 2026-11-17、日历 `PASS`、原始哈希可核对，响应内收益口径未确认；ETF 份额 6 只最新清洗日均为 2026-11-18，来源原始文件哈希不足。历史缺失证据不补造。

ETF 份额链路仅审阅。既有来源表可报告最近来源，但 `sync_recent` 对相同复合键使用 `INSERT OR REPLACE`，没有旧／新份额修订表；清洗重建按原始行 `rowid` 选同日最后一条，来源切换可能改变当前有效值而缺少显式审批证据；提供方失败主要留在本次 `SyncReport`，未必有持久失败行；原始份额和清洗／指标分两步提交，进程中断可能保留原始行而未重建指标。公司行为处理只在 `basis_verified/applied` 且首个调整后记录日已确认时执行；无依据的份额跳变仅形成候选。NAV 采用相同 ETF、有效交易日匹配。以上为 C3 之前的风险，C2 未改资金流公式。

## 故障与测试证据

隔离测试覆盖行业正常增量、单条超时、跨数据集部分成功、无新数据、旧值修订、身份／收益口径／哈希冲突、非交易日与缺失交易日、SQLite 触发器中断、重复写入及子进程 `os._exit(23)` 后重跑。Wind 覆盖超时、错误工具、缺交易日、无新日、旧值修订和数据库提交失败，核对审计与价格表一致。只读诊断检查调用前后 SQLite 哈希不变。C2 与行业／编排专项共 42 项通过；C2、A～C1 与 Provider 关键回归共 150 项通过；隔离全量回归共 693 项通过、24 项跳过、1 项失败。24 项分别为 14 项需显式目标日期的在线／场景测试、10 项需 `RUN_INDEX_ONLINE` 的在线测试，本轮均未运行。唯一失败为既有 `tests/test_fund_flow_workflow.py::test_daily_flow_uses_zero_axis_bars_with_signed_flow_values`：断言期待五参数 `renderChart`，C1 基线页面脚本已使用六参数调用；本轮未改该脚本或资金流业务。在线 CSI、Wind、ETF 来源均未执行。正式 `data/etf_market.db` SHA-256 测试前后均为 `14a76d6d60964565267ce0f3bf42f494d4a1a747690fd2d2484db89dc2adcd63`；`data/current_manifest.json` 均为 `6d3a15dcb6f2559f12c536b53be08950ba0f652b716f80958583074d715d3e64`。全量测试设置 `ETF_DATA_DIR` 指向临时数据副本，原目录未参与测试写入。

## 迁移、遗留问题与 C3

迁移仅以 `CREATE TABLE IF NOT EXISTS` 在原 SQLite 新增行业 attempts／revisions、Wind attempts／revisions，无新数据库、无历史补写或口径变更。回滚代码可 `git revert <C2 提交>`；新审计表保留作为历史证据，不默认删除。回滚前需保护工作区已有的行业强弱改动。

优先级：P1 为 ETF 份额同键历史修订无旧值审计、来源切换未显式审核及原始／清洗双步中断窗口；P1 为 Wind 响应自身缺少标的和收益口径声明，尚依赖请求合同与既有本地映射；P2 为行业及 Wind 旧批次无 C2 attempt；P2 为来源发布时间表缺失，不能自动判定 `STALE`。H00922 在 B3 的 `PENDING_EVIDENCE` 保持原状，同一发布机构的不同接口不提升为独立权威来源。

C3 建议以现有 `jobs.db`、本轮 attempts 和 C1 release audit 做对账，重点识别任务报告成功但数据库无新增、任务报告失败但数据已经提交、部分成功却只呈现整体状态、重启后状态未完成等情况；为任务结果建立与正式数据版本的可核对关联。C3 不在本轮实施。
