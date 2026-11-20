# 批次 B 第一轮：Provider 能力矩阵与设计

日期：2026-11-20。范围：候选数据获取合同、能力登记与旧函数兼容包装。现有采集调度、质量核验、原始证据与正式发布均未改动。

## 身份与口径

`Dataset ID` 表示数据集及其口径；`Instrument ID` 是稳定标的身份，不能单凭代码字符推断收益类型。同一标的可属于多个数据集，例如 `INDEX:CSI:H20180` 同时存在于主指数和行业全收益目录。`Provider ID` 指程序适配器；`upstream` 指实际数据来源，二者分列。AkShare 是客户端库，不是东方财富、新浪、中证或国证的同义词。`Provider Symbol` 是发给上游的代码，可能不同于本地 Instrument ID。

统一请求 `DataRequest` 包含 dataset、instrument、market、起止日期、adjustment、return_type、currency、unit、calendar、as_of。旧 ETF 调用保持原签名，其他数据集必须传显式 market。`FetchResult` 保持原有 rows、provider、upstream、request、raw_bytes、price_basis 等字段。`ProviderCapability` 显式列出 dataset、instrument、provider symbol、upstream。注册表在调用前拒绝不支持的数据集、标的、市场、日历、单位和收益口径；在返回后检查已知行情行的标的代码及明确声明的收益口径。它只返回候选，不写 SQLite、Manifest 或正式快照。

```text
DataRequest → Dataset/Instrument/Provider Registry → 旧函数兼容 Adapter → FetchResult 候选
                                                                      ↓
      现有采集调度 → 原始证据保存 → 现有数据集核验/放行规则 → 原有正式发布路径
```

第一轮的 `build_legacy_provider_registry()` 注册可直接产生 `FetchResult` 的既有 ETF、主指数、行业指数历史函数；`LegacyHistoryAdapter` 原样返回上游对象。新增同类来源只需新增 Adapter、capability 登记与测试；主采集调度算法无须增加分支。注册表目前是独立能力入口，不擅自接管正式每日调度。iFinD 仅在提供明确上游代码时通过 `register_ifind_candidates()` 注册到 `index_close_unverified`，保持原有 `UNKNOWN` 收益口径，不能冒充全收益。Wind MCP 的当前函数返回原始 envelope 字节，ETF 份额及 NAV 返回专有记录类型；为了不改变原始输出语义，这几类仅进入能力盘点，等待各自专用候选适配与质量核验。

## 市场行情能力矩阵

表内主指数：`Dataset ID=index_daily_close`，`return_type=total_return`，`unit=INDEX_POINT`，`currency=CNY`，`adjustment=none`。全部走 `scripts.update_data`，标准化为 `tradeDate/indexCode/closeValue`，保留 raw payload、provider 和 upstream；发布路径为 `index_prices → release snapshot → Manifest`。官方 `Provider ID=official_index_http`，上游分别为 CNI/CSI；备用 `etfirst_index`（上游未披露）、`akshare_cni_index`（上游 CNI）或 `akshare_csi_index`（上游 CSI）。后备均受 `gate_index_candidates` 的逐指数身份、原始官方响应、日历和差异容差门禁约束；CNI 同源路由还需登记审核证据。成功获取绝不自动放行。

| Instrument ID | 名称 | 官方 Provider / 实际上游 | Provider Symbol | 备用路径 |
|---|---|---|---|---|
| INDEX:CNI:480080 | 成长100R | official_index_http / 国证 CNI | 480080 | ETFirst；AkShare→CNI |
| INDEX:CNI:480081 | 价值100R | official_index_http / 国证 CNI | 480081 | ETFirst；AkShare→CNI |
| INDEX:CSI:H00821 | 沪深300红利 | official_index_http / 中证 CSI | H00821 | ETFirst；AkShare→CSI |
| INDEX:CSI:H00300 | 沪深300 | official_index_http / 中证 CSI | H00300 | ETFirst；AkShare→CSI |
| INDEX:CSI:H00918 | 沪深300成长 | official_index_http / 中证 CSI | H00918 | ETFirst；AkShare→CSI |
| INDEX:CSI:H00919 | 沪深300价值 | official_index_http / 中证 CSI | H00919 | ETFirst；AkShare→CSI |
| INDEX:CSI:932000CNY010 | 中证2000 | official_index_http / 中证 CSI | 932000CNY010 | ETFirst；AkShare→CSI |
| INDEX:CSI:H00811 | 中证细分有色 | official_index_http / 中证 CSI | H00811 | ETFirst；AkShare→CSI |
| INDEX:CSI:H00813 | 中证细分化工 | official_index_http / 中证 CSI | H00813 | ETFirst；AkShare→CSI |
| INDEX:CSI:H20180 | 中证银行 | official_index_http / 中证 CSI | H20180 | ETFirst；AkShare→CSI |
| INDEX:CSI:H20035 | 沪深300非银金融 | official_index_http / 中证 CSI | H20035 | ETFirst；AkShare→CSI |
| INDEX:CSI:H00922 | 中证红利 | official_index_http / 中证 CSI | H00922 | AkShare→CSI 优先备用；其他仍需门禁 |
| INDEX:CSI:H20903 | 中证A股 | official_index_http / 中证 CSI | H20903 | ETFirst；AkShare→CSI |
| INDEX:CSI:H20915 | 港股通高股息人民币全收益 | official_index_http / 中证 CSI | H20915 | ETFirst；AkShare→CSI；日历 CSI_NATIVE |

ETF 行情：`Dataset ID=etf_daily_close`，`return_type=price`，`adjustment=none`，`unit=CNY_PER_SHARE`，`currency=CNY`。主适配器 `akshare_etf_history` 调用 AkShare `fund_etf_hist_em`，实际上游东方财富、Provider Symbol 为 6 位基金代码；失败时同一函数可能调用 AkShare `fund_etf_hist_sina`，实际上游新浪。`FetchResult.upstream` 保留实际路径。采集入口 `scripts.update_data`；标准化 `tradeDate/productCode/closePrice`；核验有效日期、正价格、未复权口径和证据。新浪候选只有在源策略、主源重叠、华泰柏瑞独立对照或经批准的证据满足既有规则后才能发布。正式路径 `etf_prices → release snapshot → Manifest`。

| Instrument ID | 名称 | Provider Symbol | 市场日历 |
|---|---|---|---|
| ETF:SH:512530 | 建信沪深300红利ETF | 512530 | SH |
| ETF:SH:562310 | 银华沪深300成长ETF | 562310 | SH |
| ETF:SH:510330 | 华夏沪深300ETF | 510330 | SH |

行业全收益：`Dataset ID=industry_total_return`，`return_type=total_return`，`unit=INDEX_POINT`，`currency=CNY`。`Provider ID=official_industry_http`，实际上游中证 CSI，Provider Symbol 为下表指数代码。采集入口 `scripts.industry_total_return_sync.sync`，标准化 `tradeDate/indexCode/closeValue`，核验官方原始响应、`Total Return` 身份、正值、交易日、去重和完整区间；任一行业失败则整批不落库。正式路径为独立 SQLite `industry_total_return_batches / industry_total_return_prices`，不写市场 Manifest。当前没有获准自动替换的备用来源。

| Instrument ID | 行业 | Provider Symbol | Instrument ID | 行业 | Provider Symbol |
|---|---|---|---|---|---|
| INDEX:CSI:H20596 | 煤炭 | H20596 | INDEX:CSI:H00819 | 有色金属 | H00819 |
| INDEX:CSI:H20229 | 军工 | H20229 | INDEX:CSI:H20522 | 新能源汽车 | H20522 |
| INDEX:CSI:H20539 | 白酒 | H20539 | INDEX:CSI:H00807 | 食品饮料 | H00807 |
| INDEX:CSI:H20451 | 医疗 | H20451 | INDEX:CSI:H21152 | 创新药 | H21152 |
| INDEX:CSI:H20180 | 银行 | H20180 | INDEX:CSI:H20168 | 证券 | H20168 |
| INDEX:CSI:H20595 | 保险 | H20595 | INDEX:CSI:H20025 | 地产 | H20025 |
| INDEX:CSI:H20184 | 半导体 | H20184 | INDEX:CSI:H20651 | 计算机 | H20651 |
| INDEX:CSI:H21071 | 人工智能 | H21071 | INDEX:CSI:H21151 | 光伏 | H21151 |
| INDEX:CSI:H00941 | 新能源 | H00941 | | | |

万得全A：`Dataset ID=wind_alla_daily_close`，`Instrument ID=INDEX:WIND:881001.WI`，`Provider ID=wind_mcp_index_kline`，实际上游 Wind MCP `index_data.get_index_kline`，`Provider Symbol=881001.WI`。现有采集入口 `scripts.wind_alla_incremental.incremental_update`，读取 `MATCH` 为 close，另存 OHLC、量额及原始 envelope；单位指数点。**该目录暂标 `return_type=unverified`，因为现有响应和代码没有足够依据宣称全收益口径**。核验 Wind 元数据、行数、正值、独立新浪交易日历及完整区间。正式路径仅为独立 SQLite `wind_index_kline_batches / wind_index_daily_prices`；不写市场 Manifest。缺凭证跳过，失败保留旧值；当前无获准备用来源。

iFinD：`Provider ID=ifind_index_unverified`，实际上游同花顺，需显式提供 `Provider Symbol`（形如 `H00922.CSI`，示例不代表已核实映射）；对应 `Dataset ID=index_close_unverified`、`return_type=UNKNOWN`、`unit=INDEX_POINT`。现有 `scripts.ifind.fetch_index_history` 保留原始响应与 `UNKNOWN` 声明；仅可作为参考候选，没有自动发布路径。只有独立核实代码、收益口径并通过现有指数门禁后，才可能进入正式指数候选链。缺乏已批准映射时不注册该来源。

## ETF 份额及资金流接口盘点（业务逻辑不变）

六个标的：`ETF:SH:510300`、`ETF:SH:510310`、`ETF:SH:510320`、`ETF:SH:510330`、`ETF:SH:510350`、`ETF:SZ:159919`。前四个（510300、510310、510330、159919）属于默认 `core_four` 视图。标的身份和份额/NAV 数据集分别注册；资金流是由份额差与 NAV 计算的指标，**没有独立行情 Provider**。

| Dataset ID / Instrument ID | Provider ID / 实际上游 | Provider Symbol、口径及单位 | 当前入口、标准化与核验 | 写入及备用条件 |
|---|---|---|---|---|
| etf_shares / 上述五只 SH | akshare_sse_shares / 上交所 SSE 官方 | 六位代码；原始份额带 `share_unit/share_scope/share_date_basis`，标准化为万份 | `fund_flow.api.fund_flow_sync` → `AkshareSSEProvider.fetch`；有效代码、数值、份额范围和日期 | `fund_flow_etf_daily_raw → clean → metrics`；AkShare 解码失败时解析同一上交所官方响应，不视为独立来源 |
| etf_shares / 159919.SZ | akshare_szse_shares / 深交所 SZSE 官方 | 159919；原始份额及单位，标准化为万份 | 同上 → `AkshareSZSEProvider.fetch`；同类质量校验 | 同上；旧 openpyxl 不兼容时解析同一深交所官方工作簿 |
| etf_nav / 全部六只 | akshare_eastmoney_nav / 东方财富；内置直连备路仍为东方财富 | 六位代码；单位净值元/份 | 同上 → `AkshareNavProvider.fetch_nav`；正值、日期、源记录身份 | `fund_flow_nav_daily_raw → clean → metrics`；直连仅在 AkShare 包装失败时使用 |
| etf_shares / 用户提交的 CSV | csv_import / 用户文件，具体上游由 `source_id` 声明 | 文件代码；份额单位需解析 | `/api/fund-flow/import/preview` → `commit`，预览字段映射与错误 | 原始表；必须显式提交，不能自动顶替官方记录 |
| etf_shares / 可选 Tushare | tushare_etf_share_size / Tushare | 交易所代码；单位需按独立合同核实 | `TushareProvider.fetch`；缺 Token 或库即不可用；当前正式同步未使用 | 未授权进入正式同步，不因返回成功就发布 |
| etf_net_flow / 全部六只（派生） | 无上游 Provider | 份额差 × NAV，单位亿元 | `fund_flow.services.flows`；公司行为、缺值、BLOCKED/INCOMPLETE 规则 | `fund_flow_etf_daily_metrics`；不在本批次修改 |

## 后续来源调度与质量闭环建议

1. 为注册表增加显式的来源优先级和权限策略配置，先跑影子候选；由现有各数据集门禁作唯一放行决策，不从 `capabilities` 推导发布权限。
2. 将 Wind MCP 原始 envelope、iFinD 已核实的代码和收益口径、ETF 份额/NAV 专有记录分别包装为有证据的候选结果；不能用 `UNKNOWN` 冒充全收益。
3. 将候选、核验、发布三段结果与原始证据 hash 串联，并针对来源不可用、身份冲突、同源包装、重复交易日和回滚做隔离集成测试。
4. 在不改变现有差异化规则的前提下，逐数据集迁移调度；先 ETF/主指数影子比对，再行业/Wind，最后盘点范围内的资金流接口。
