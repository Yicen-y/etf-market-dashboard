# 批次 B2 隔离验收：来源调度与影子比对

日期：2026-11-20。B1 基线提交 `5fece155e4f3372246b0711d04356794d83948f1`。B2 代码仅新增来源选择、影子比对、离线归档适配器及独立 CLI，未接入正式更新分支。

## 实际离线试点

标的 `INDEX:CSI:H00922`，数据集 `index_daily_close`（中证红利全收益），范围 `2019-01-02`～`2019-12-31`。基准是正式 `data/etf_market.db` 的 `index_prices`，通过 SQLite `mode=ro` 读取。候选是本地已归档 AkShare→CSI 原始响应 `index-H00922-20190102-20191231-f990b2becb3a26aa.bin`，未发起网络请求。该响应 SHA-256 为 `f990b2becb3a26aa153b323c7f49580d36f1511ed7f188ff62f8608961925a24`，影子证据库存储 108,679 字节原始响应及相同哈希；响应内标的代码与英文 `Total Return Index` 名称已核对。策略配置在 [`b2_h00922_shadow_policy.json`](b2_h00922_shadow_policy.json)。

| 指标 | 结果 |
|---|---:|
| 正式/影子覆盖 | 均为 2019-01-02～2019-12-31 |
| 共同有效交易日 | 244 |
| 逐日匹配 | 244 |
| 缺失、无效、历史修订、异常跳变 | 均为 0 |
| 最大绝对点位差 / 最大相对差 | 0 / 0 |
| 数据滞后 | 0 日 |
| 比对状态 | MATCH |

证据 SQLite 位于系统临时目录 `etf-b2-shadow-2019-05212d0e1ef34a2f82753389328259f7.sqlite`（本机临时文件，不纳入 Git）。其中 `shadow_runs` 1 行、`shadow_comparisons` 244 行、`provider_attempts` 1 行。试点仅证明这份归档候选与当前已发布历史一致；AkShare 包装与中证同属 CSI 上游，不构成独立来源验证，也不产生发布授权。

运行前后 SHA-256 检查：正式 `etf_market.db`、`current_manifest.json`、当前 `index_prices.json`、发布版本 `20261119T080207-bb22de18/index_prices.json` **全部不变**。自动测试也对每个失败场景检查这些类型的隔离样本文件不变。

复现时将下面的归档路径与哈希换成对应本机归档文件，并将证据库放在独立临时目录：

```powershell
D:\Anaconda3\envs\QuaTra\python.exe -m scripts.provider_shadow_cli offline `
  --baseline data/etf_market.db `
  --evidence "$env:TEMP\etf-b2-shadow-replay.sqlite" `
  --policy docs/engineering_audit/b2_h00922_shadow_policy.json `
  --archive 'data/raw/market/59a16891fcf647fbb99c7001ca8a91f1/index-H00922-20190102-20191231-f990b2becb3a26aa.bin' `
  --archive-sha256 f990b2becb3a26aa153b323c7f49580d36f1511ed7f188ff62f8608961925a24 `
  --provider-symbol H00922 --instrument INDEX:CSI:H00922 `
  --start 20190102 --end 20191231
```

## 测试与边界

`tests/test_provider_shadow.py` 覆盖：一致、主源失败、影子失败、缺失/滞后、历史修订、代码映射错误、收益口径冲突、超时、结构变化、重复任务、受保护文件哈希、凭据不入日志、隔离证据库、在线默认不触发。异常分类含 `TIMEOUT`、`RATE_LIMIT`、`AUTH`、`NETWORK`、`SCHEMA_CHANGED`、`IDENTITY_CONFLICT`、`BASIS_CONFLICT`、`VALIDATION`、`CONFIG`；仅对 `TIMEOUT`、`RATE_LIMIT`、`NETWORK` 按显式次数有限重试。质量报告按逻辑请求计算成功率，另列重试次数、错误类别和历史比对状态。B2/Provider/来源策略专项 **41 passed**；A1～A3 关键回归 **147 passed**。本轮未运行全量在线测试，亦未修改旧资金流断言。

残余风险：已确认映射与口径证据目前由显式策略配置和归档响应校验承载，尚无通用证据审批流程；大陆交易日只核对周末与正式基准日期，交易所节假日仍需独立日历核验；Wind/iFinD/ETF 份额等不同返回结构尚未进入影子标准化。B3 可逐数据集增加证据审批、交易日历与独立来源性核验，再以影子结果为输入接入原有差异化质量门禁；不得以来源优先级或成功率直接授权发布。
