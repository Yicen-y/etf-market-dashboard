# 申万行业准入与 RS 发布

## 数据链路

`sw2021_wind_daily`（Wind 主源）与 `sw2021_daily`（AkShare 辅源）保留原始值和修订记录。`sw2021_admissions` 按行业和交易日记录两源值、批次、版本哈希、QC、差异、候选和准入状态。相对误差阈值沿用 `0.0001`。两源有效且一致时自动采用 Wind。根据用户 2026-11-22 的申万一级行业专属授权，分类启用后的 Wind 单源记录若代码身份、交易日、价格和 OHLC QC 通过且无独立警告，可标记 `POLICY_APPROVED_WIND` 并进入正式计算；该状态不表示双源核验。AkShare 单源、双源冲突、来源或日历警告仍进入人工队列。相邻观察值或换源时超过 30% 的变化只触发人工复核，不自动判定市场涨跌无效。`sw2021_admission_policy_events` 记录政策授权；`sw2021_admission_reviews` 保存人工操作、理由、证据、版本和前后状态。

`sw2021_candidate_daily` 供研究排名使用，排除人工拒绝和来源已修订的旧候选；`sw2021_admitted_daily` 包含双源自动核验、当前版本人工批准及 Wind 单源政策准入的记录。`sw2021_strength_release` 分 `CANDIDATE` 与 `OFFICIAL` 保存 31 行业、完整 60 交易日窗口的 RS。公式调用原 `industry_strength.calculate`，保持 20/40/60 日收益率、横截面百分位和并列规则。每个结果保留输入摘要、计算、核验和决策状态，核验状态区分双源、人工与 Wind 单源政策。原 `sw2021_industry_strength` 与来源状态仍保留，作为旧口径历史。

来源数据发生新增、修改或删除时，数据库触发器立即撤销该观察值的准入并撤下从修订日开始的物化新排名；下一次 `sw2021_admission.sync` 与 `industry_strength_release.refresh` 按新版本重算。常规首页增量更新流程执行这两步，不再自动重算旧历史 RS 表。GET 接口只读取物化结果，不重新采集、计算或写库。

## 人工审核

数据中心的“申万行业数据准入”展示统计、按日期与原因分组的队列、两源值、差异、QC、批次和版本。选择记录后填写审核理由、证据编号或说明，批准时指定 Wind 或 AkShare；也可拒绝或暂缓。发生来源修订时先运行增量更新或准入同步，再审核新版本。

同一交易日的批量预览仅列出 QC 通过、原因相同、无独立警告的单源记录。界面展示所有行业与数量，提交时逐条校验版本并在一个事务中记录审批。冲突、异常跳变、日历待核等必须单独判断。审核不证明历史实时可交易资格，`PRE_SW2021_REVIEW` 与 `RETROSPECTIVE_ONLY` 分类仍保留。

## 首页三棱镜

首页默认展示最新正式排名，允许切换候选；无正式结果时明确提示。只取实际前三，不因缺少映射补位。明确映射仅有银行 `801780→H20180`、食品饮料 `801120→H00807`、有色金属 `801050→H00819`、煤炭 `801950→H20596`、计算机 `801750→H20651`。三棱镜只读取 RS 观察日的相关中证全收益指数与万得全A；偏离度为 `ratio / ratioMa242 - 1`。同日缺值或 242 日窗口不足时显示原因，不借用邻近日期。

## 迁移与复核

生产库迁移前需先备份。只读影响预览可运行：

```powershell
python -c "from scripts.sw2021_admission import preview; from scripts.config import DATABASE_PATH; p=preview(DATABASE_PATH); print(p['counts'],p['legacyRsDates'],p['fullyAdmittedDates'])"
```

首次物化或来源导入后运行：

```powershell
python -c "from scripts.sw2021_admission import sync; from scripts.industry_strength_release import refresh; from scripts.config import DATABASE_PATH; print(sync(DATABASE_PATH)); print(refresh(DATABASE_PATH))"
```

`/api/sw2021/admission/preview`、`/queue`、`/batch-preview` 与 `/api/overview/industry-top3` 均为只读。审核 POST 仅接受本机同源调用。Wind MCP 会话不由 FastAPI 自动访问。2026-11-25起，总览和行业RS更新通过已安装的 Wind CLI 自动获取31个行业的缺失日期，复用原 `import_wind` 原始回执存档、OHLC QC与核验，再执行准入和RS物化；离线导入继续可用。CLI目录默认 `~/.agents/skills/wind-mcp-skill`，可用 `WIND_MCP_SKILL_DIR` 指定。认证、网络或后端错误停止批次；单个代码的空数据或QC拒绝明确记录，不冒充通过、不阻止其他代码。历史Wind单源和双源核验保持区分，正式排名仍受31行业完整窗口门控。

自动更新先检查并通过原 `load_calendar` 刷新交易日历，避免真实双源匹配的新日期因日历停留在旧日而进入 `CALENDAR_REVIEW`。取数按连续缺失交易日片段拆窗，每窗最多90个自然日，不重取已QC通过的Wind日期，不改写它们的来源批次。进度中的 `WIND_SINGLE_SOURCE_HISTORY` 表示重叠窗口内仍有历史Wind单源记录，不能解释成Wind尚未下载；新日期的双源核验、准入与正式RS日期分别按实际结果报告。
