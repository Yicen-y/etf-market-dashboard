# B2 Provider 来源调度与影子比对设计

## 目标与边界

B2 延续 B1 的 `DataRequest`、`FetchResult` 与三个 Registry。来源策略只决定显式启用的候选获取顺序；发布权限仍由现有 ETF、指数、行业和 Wind 各自的门禁决定。Shadow Mode 不调用正式更新器，不修改 canonical 行情、发布快照或 Manifest。不得从数值相似度推定 iFinD `UNKNOWN` 序列为全收益。

## 模块和调用链

```text
显式 JSON SourceRule（数据集规则 / 标的覆盖规则）
  → SourceSelectionPolicy.select(DataRequest, role)
  → B1 ProviderRegistry.capabilities / supports / fetch
  → 现有 FetchResult 或离线归档适配器
  → ShadowRunner 只读查询正式 SQLite
  → 身份与口径预检 → 日期及数值比对
  → 独立 shadow SQLite：运行、逐日差异、Provider 尝试和原始响应
```

`SourceRule` 分开记录 Provider ID、角色、优先级、已确认的 Provider Symbol/Upstream、身份与口径证据；Provider Capability 则列明适配器可获取的实际标的和上游。标的规则覆盖相同 Provider 的数据集规则。优先级排序不会写入发布表，也不能让备用候选自动成为主源。注册而未配置的 Provider 不产生请求。

`ShadowRunner.run` 的正式基准只通过 SQLite `mode=ro` 查询；目前支持主指数、行业全收益和 ETF close 表。输出路径必须与基准不同，若已有文件不是 shadow 数据库则拒绝。相同任务 ID 与相同请求重复调用直接返回保存的结果；任务 ID 被不同日期或标的复用时拒绝。可选 `probe_primary` 只采集主源运行状态，主源失败不阻断影子比对。默认不探测主源。

## 可比较性与差异规则

比较前要求：请求与 B1 Dataset/Instrument/Capability 一致、来源映射证据存在、Provider Symbol 与 Upstream 等于明确确认值、收益类型/复权/单位/币种/日历与规则一致、响应没有相反声明。`UNKNOWN` 或 `unverified` 口径一律不可比较。中证红利试点的离线适配器还检查归档 SHA-256、响应内指数代码和英文全收益名称。身份或口径冲突记 `INCOMPARABLE`，不发布数值可靠结论。

对共同有效日期按原始点位比较，记录最大绝对/相对差、既有日期修订和相邻日期的相对涨跌差异常；另列基准缺口、影子新增日期、无效值、覆盖起止与日历日滞后。空值、零值、负值和非有限值不当作零点位；同日重复为不可比较。大陆周末记录为日历冲突。主指数绝对容差沿用现有正式指数门禁：CNI `0.00005`，CSI `0.005`；行业及 ETF 暂用零容差，不以通用默认值放宽；尚无明确合同的数据集不可比较。上述结果仅供观察，不是新发布放行规则。

## 运行质量与证据

独立证据库含 `shadow_runs`、`shadow_comparisons`、`provider_attempts`。保存 Provider ID、实际 Upstream、Symbol、请求的非敏感字段、获取时间、行数、原始响应及 SHA-256、解析器版本、比对摘要和逐日差异。异常只存类别，不存异常消息或凭据。超时、网络与 429 最多重试两次；鉴权、身份、口径、结构错误不重试。运行质量查询按逻辑请求（同一任务/来源/角色）统计成功率，把重试次数另列，并提供耗时、最新数据日期、异常类别、比对状态和最大滞后；质量指标不会自动决定正式主源。

## 入口

`python -m scripts.provider_shadow_cli offline` 要求显式策略 JSON、基准数据库、独立证据数据库、归档原始文件及其 SHA-256。`online` 是单独的显式子命令，只在策略中已启用对应 Shadow 角色时调用 B1 现有在线适配器；没有定时任务或默认在线请求。首个试点为 `INDEX:CSI:H00922` 2019 年 AkShare→CSI 归档响应与已发布 SQLite 基准。

## 暂留给 B3

逐数据集确认来源的收益口径证据、交易所完整日历、原始字段解析器和独立上游性，再决定是否将影子候选接入原有质量门禁。ETF 份额/NAV 和 Wind MCP 仍保持现有专有返回语义；iFinD 未确认收益口径不得提升。B2 不更改正式调度或发布流程。
