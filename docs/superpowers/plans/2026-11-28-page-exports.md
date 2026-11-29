# 全页面导出实施计划

依据已确认的方案实施：13个共享导航页面提供报告PNG/PDF直接下载，当前视图全部主要图表与指标、必要来源说明，不默认包含原始历史表。

- [x] 独立本地导出API、单任务队列、PNG/PDF浏览器渲染、30分钟清理、安全约束及测试。
- [x] 前端冻结报告、当前参数和图表、延迟图表导出接口，保持原页面状态。
- [x] 全部13页面统一入口、进度、失败重试和下载。
- [x] 验证所有页面与关键模式，检查PNG/PDF实际产物和回归；补依赖与部署文档。

接口：POST `/api/exports` 接收 `page_id/title/format/html`；GET `/api/exports/{id}` 状态；GET `/api/exports/{id}/download` 文件。前端报告为无活动脚本的冻结内容，后端禁止外部请求和任意页面导航。报告宽1200px，PNG2x/64MP上限，PDF A4横向。后台任务不使用行情更新队列。

协作分工：page_exports.py由后端任务实现，report-capture.js由内容任务实现；根任务负责共享入口、图表接口、集成、全页验证。保留当前工作区所有既有改动，不提交或推送。

## 完成验证

- `tests/page_exports.cjs`：13个页面、主策略两个模式共14条真实路由均生成PNG/PDF；检查原URL、输入选择、折叠和滚动未改变；320/390/1440宽度无整页溢出；实际菜单触发下载及Escape关闭通过。
- `tests/report_capture.cjs`：折叠下的延迟图表、带引号字体、业务成员读数及表格标签、来源、原始表排除、凭证排除通过。
- `tests/report_readiness.cjs`：实际股息率及数据中心API暂停时阻止空报告；已应用筛选保留、表格工具排除；设置页普通查询条件保留且凭证排除通过。
- Python导出/共享UI/总览测试14项通过；既有numexpr与bottleneck版本提示2项，未改动相关依赖。
- `tests/ui_cohesion.cjs`、`tests/ui_reading.cjs`、`tests/overview_returns.cjs`、`tests/overview_flow.cjs`回归通过。
- 实际浏览器验证6400万像素保护：超长PNG任务失败并提示使用PDF，不输出裁切文件。
- 实际PDF用Poppler渲染目视检查，修复大块留白、标题与图表分离；高图采用完整缩放。总览与RS等报告中文、图表正常。
- 独立只读复核发现并修复：慢页面缺少加载标记、惰性清理、设置页普通查询条件遗漏、工具选择器错误、泛化100行表格排除。

产物：系统临时目录 `codex-page-exports`，包含14条路由PNG/PDF、PDF页面渲染、菜单截图与 `results.json`。Browser plugin not available，使用既有Playwright/Chrome；没有安装额外测试依赖。正式依赖增加Playwright1.60.0（本机已具备），独立测试服务在127.0.0.1:8003运行。
