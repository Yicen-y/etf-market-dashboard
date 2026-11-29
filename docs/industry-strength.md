# 申万一级行业强弱 RS 看板

计算来源：`docs/2.行业强弱RS指标.md` 所引用的国盛证券行业 RS 计算方法。原文使用当时的 29 个一级行业；本项目使用现有的申万 2021 版 31 个一级行业。

## 计算口径

同一交易日，对每个行业的收盘点位计算过去 20、40、60 个交易日涨跌幅。对每个窗口的 31 个涨跌幅分别做升序横截面排名，最弱映射到 0，最强映射到 100，并列值使用平均名次。三个百分位得分的算术平均为行业 RS。历史数据从交易日历的第 61 个交易日开始有 RS；任一行业在 60 日窗口内缺失时，该日不可计算，不把缺口后的日期前移凑足窗口。页面展示 10、50、90 参考线。

计算使用 `sw2021_complete_daily` 的质量通过记录。优先采用 AKShare 已核验数据，缺口使用 Wind MCP 单源质量通过记录；`sourceStatus` 标明参与当前得分计算的四个收盘点位是否含 Wind 单源数据。申万 2021 分类发布前的历史仅可作为回溯观察。底层指数原始点位未确认为全收益口径。

## 数据和接口

- SQLite 表 `sw2021_industry_strength` 存储每个行业、交易日的三个涨跌幅、三个排名得分、综合 RS、名次及来源标记。
- `GET /api/industry-strength/overview` 返回最新 31 行业排名及全部行业的 RS 时间序列。
- `GET /api/industry-strength/series?code=801120` 返回单个行业的指数点位、RS 和分项得分。不可计算交易日保留日期与可用收盘点位，RS、分项得分和名次为 `null`，`sourceStatus=INCOMPLETE`；曲线在缺口处断开。
- API 按各交易日的源数据指纹发现新增、修订或删除，从最早变化日自动重算受影响的 RS。`qualityStatus=INCOMPLETE` 与 `uncomputableDates` 指出缺口造成的不可计算日期。若本地交易日历落后于源数据，晚于日历末日的源日期会暂时纳入计算，并通过 `sourceOnlyDates` 标出；日历同步后再次核对。需要强制全部重算时可执行：

```powershell
D:\Anaconda3\envs\QuaTra\python.exe -c "from scripts.industry_strength import refresh; print(refresh(rebuild=True))"
```

页面地址：`/web/industry-strength.html`，入口位于左侧策略看板导航的“行业强弱 RS”。

页面标题右侧的“增量更新（含行业 RS）”与信息总览的一键更新共用 `POST /api/jobs/overview-update`。该任务先独立采集申万 31 个行业的增量行情并执行原有核验，再由 `run_extras` 调用 `industry_strength.refresh()` 计算新增完整交易日的 RS。两个页面都会显示任务中的进度和结束后的 RS 结果；RS 页随后重新读取看板。该按钮启动的是全部数据的一键更新，股息率仍被排除；若部分行业采集或核验失败，任务会显示部分未完成，不能将其当作 RS 全量更新成功。

看板提供 6M、1Y、3Y、5Y、全部快捷区间，指数点位图下方的时间滑块可同步框选三张时间序列图。点击时间序列图或使用观察日输入框可锁定历史交易日；纵向柱状排名随观察日更新，默认显示最新交易日的 31 行业得分。点击柱子可切换所选行业，点击“返回最新”可解除锁定。
