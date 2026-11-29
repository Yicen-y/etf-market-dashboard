# 页面报告导出

全部共享导航页面的右上角提供“导出 / 分享”。选择PNG或PDF后直接下载文件。报告整理当前视图的主要图表、读数、日期、所选条件和来源说明，默认不包含原始历史明细；不会触发行情更新。

## 运行环境

安装项目依赖后检查本机浏览器：

```powershell
python -m pip install -r requirements.txt
python -m scripts.page_exports --check
```

导出优先使用本机Chrome；没有Chrome时安装Playwright管理的Chromium：

```powershell
python -m playwright install chromium
```

Linux部署可用 `python -m playwright install --with-deps chromium` 准备浏览器及系统库，同时安装能覆盖中文的字体。新增依赖和导出路由后需要重启看板服务；普通页面导出不需要重新启动浏览器。

## 行为

- 报告宽1200px；PNG为2倍像素，超过6400万像素提示使用PDF，不裁切。PDF采用A4横向分页。
- 内容先在当前浏览器固化；SVG/Canvas图表转换为报告图像，再交本机独立浏览器渲染。报告不重新请求行情，不向外部服务上传。
- 原页面的选项、滚动位置及折叠状态保持不变。尚在加载的主要内容需要等待完成后再导出；数据缺失及来源异常会保留在报告里。
- 设置页排除凭证输入；报告排除导航、更新按钮、菜单和原始明细。
- 导出API只允许本机访问，页面名称限定为已登记页面；HTML去除活动内容，渲染浏览器禁用脚本和外部请求。
- 任务使用独立串行队列，文件保存在系统临时目录 `etf-dashboard-exports`，生成完成30分钟后过期，由每分钟清理任务回收；重试会创建新任务。

## 验证

后端测试：`python -m pytest tests/test_page_exports.py -q`。

浏览器集成：在独立本地测试服务启动后，通过 `UI_BASE_URL` 指定地址，运行 `node tests/page_exports.cjs`。产物写入系统临时目录 `codex-page-exports`，不进入代码部署包。

`node tests/report_readiness.cjs` 检查慢响应页面、表格菜单排除及设置页普通查询条件与凭证的区分。`node tests/report_capture.cjs` 检查延迟图表和快照完整性。
