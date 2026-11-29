# 纳指溢价率看板接入

**Goal:** 将用户已确认的18只ETF技能看板替换到项目原纳指溢价率入口，保留侧栏、顶部栏与既有URL。

**Architecture:** 原生移植现有看板的明细、四类卡片、SVG走势和口径说明。新增只读API直接读取项目内技能的out/data.json，每次请求读取最新文件，不使用旧候选溢价率库，不复制一份行情作为项目数据源。读取按钮明确表示载入已计算快照，不触发旧数据更新流程。

**Tech Stack:** FastAPI、原生HTML/CSS/JavaScript、SVG、pytest、Playwright（Browser plugin not available）。

## 接入与校验

- [x] 新增API测试：读取技能输出、文件更新后再次请求能读到新值、缺失/损坏时503。先运行确认新端点尚不存在。
- [x] server.py新增/api/nasdaq-premium/dashboard，只读技能输出，禁止缓存，失败不回退旧候选数据。
- [x] 替换web/nasdaq-premium.html/css/js，保留导航入口；移植技能已有可视内容；载入/失败/保留旧快照状态可见；卡片可键盘切换；每行显示源报价时间及停牌状态。
- [x] API测试通过后重启已识别的本项目服务，浏览器从侧栏进入原URL核对18只ETF、4类均值、4种走势、刷新和失败状态、侧栏折叠、手机无页面溢出。
- [x] 验证原数据源等于页面显示的数据，检查相邻页面导航正常，记录结果并完成目标。

## 决策

用户已指定现成设计及替换位置，无新增视觉设计审批；沿用当前checkout以保留已有项目修改；不提交用户其他工作。旧历史API仍保留兼容性，但本页面不再调用。重新载入仅读取技能产物；新Wind行情依然由技能更新流程生成。

## 验证记录

- pytest tests/test_nasdaq_skill_dashboard.py tests/test_nasdaq_premium_view.py -q：6 passed。
- node --test tests/dashboard_update.cjs：6 passed。
- node tests/nasdaq_skill_integration.cjs：原侧栏入口、技能输出一致性、18只基金、4类SVG曲线、键盘选择、刷新失败保留快照/重试恢复、首屏失败、侧栏折叠及390px手机布局均通过，页面脚本错误为0。
- 手机与桌面截图已人工查看；现有8001服务已重启，新快照接口返回200。
- 旧候选库与历史API保留，但新页面无旧候选接口请求；新Wind行情依然需要运行技能，不将读取文件说成实时取行情。
