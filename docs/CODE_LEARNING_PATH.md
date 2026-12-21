# 程序员学习路径


配套视图：

- [软件架构图](docs/diagrams/software-architecture.mmd)
- [应用与请求流图](docs/diagrams/application-flow.mmd)
- [构建流图](docs/diagrams/build-flow.mmd)

## 阅读策略

- 新 contributor 先读 `main.py`、`app.py`、`frontend/js/router.js`、`frontend/js/api.js`，不要从 vendored 代码开始。
- 功能开发者再读目标平台模块和 `backend/config.py`、`backend/runtime.py`。
- 调试者优先定位症状到 UI、蓝图、共享服务、存储或打包层。
- 架构调整者最后比较 `wechat_mp_tools.spec`、`.github/workflows/build.yml` 和 `docs/diagrams/build-flow.mmd`。

## 练习 1：建立目录与组件地图

目标：把 跟踪文件压缩成少数几个真实架构边界，并确认没有把 vendored 代码当作第一方教学材料。

```bash
git ls-files | wc -l
printf '\nTop-level groups:\n'
git ls-files | cut -d/ -f1 | sort | uniq -c | sort -nr
printf '\nFirst-party backend files:\n'
git ls-files 'backend/*.py' | sort
printf '\nFrontend entry and components:\n'
git ls-files 'frontend/js/*.js' 'frontend/js/components/*.js' | sort
```

**预期观察**：后端模块集中在 `backend/`，前端页面集中在 `frontend/js/components/`。


## 练习 2：跟踪两种启动流

目标：理解 `main.py` 与 `app.py` 的分工，以及导入 `app.py` 时会启动哪些后台循环。

```bash
printf '%s\n' '--- main startup chain ---'
grep -nE 'freeze_support|configure_runtime|find_free_port|start_flask|wait_for_server|create_window|events.closing' main.py
printf '%s\n' '--- app import side effects ---'
grep -nE 'configure_runtime|register_blueprint|migrate_legacy_config|rss_scheduler.start|serve_index|def main' app.py
printf '%s\n' '--- runtime writable locations ---'
grep -nE 'def (resource_dir|app_dir|log_file|configure_runtime)|Application Support|Path.sys.executable' backend/runtime.py
```

**预期观察**：`main.py` 负责 frozen 适配、端口探测、Flask daemon thread、就绪轮询和 pywebview；`app.py` 负责蓝图、静态 SPA、RSS 启动和浏览器模式。`backend/runtime.py::app_dir()` 显示源码模式在仓库根，macOS frozen 模式在 `Application Support/WeChat MP Tools`，Windows frozen 模式在可执行文件旁。

可选本地验证（另开一个终端执行 curl）：

```bash
python3 app.py --host 127.0.0.1 --port 5210 --no-browser
```

```bash
curl -i http://127.0.0.1:5210/
curl -i http://127.0.0.1:5210/api/settings
```


**预期观察**：首页返回 HTML，设置接口返回 JSON。

## 练习 3：走通 SPA 请求链

目标：能从导航 hash 追到页面组件，再追到 Flask 蓝图。

```bash
printf '%s\n' '--- app boot and periodic checks ---'
grep -nE 'DOMContentLoaded|async init|checkAuthStatus|Router.init|setInterval|checkForUpdates' frontend/js/app.js
printf '%s\n' '--- route registration ---'
grep -nE "'login'|'articles'|'download'|'settings'|'history'|handleRouting|pageCache|updateNavUI" frontend/js/router.js
printf '%s\n' '--- API wrapper and route client ---'
sed -n '1,70p' frontend/js/api.js
grep -nE 'articles:|accountPool:|channels:|bili:' frontend/js/api.js
printf '%s\n' '--- Flask blueprint prefixes ---'
grep -RhoE 'Blueprint\("[^"]+", __name__, url_prefix="[^"]+"\)' backend/*.py | sort
```

**预期观察**：`frontend/js/app.js` 在 DOMContentLoaded 后初始化并每 30 秒检查登录态；`frontend/js/router.js` 的 hash key 与页面全局对象对应；`frontend/js/api.js::request()` 是所有 fetch 的公共错误边界；蓝图 prefix 与前端 URL 前缀一一对应，例如 `/api/articles`、`/api/account-pool`、`/api/channels`。

调试方法：浏览器 DevTools Network 中先确认状态码和响应 Content-Type。若响应是 HTML，多半是 URL 拼错后被 `app.py::serve_static()` 回退到 SPA；若 fetch TypeError，则先检查本地 Flask 是否仍在监听。

## 练习 4：解剖微信公众号文章下载与 RSS

目标：把账号、列表、任务、文件、历史和上传串成一条可调试链路。

```bash
printf '%s\n' '--- account pool transitions ---'
grep -nE 'COOLDOWN_SECONDS|RISK_KICK_THRESHOLD|def acquire|def report|def start_keepalive|def _run_keepalive_round|def borrow_session' backend/account_pool.py
printf '%s\n' '--- article list retries ---'
sed -n '59,150p' backend/articles.py
printf '%s\n' '--- download task lifecycle ---'
grep -nE 'def start_download|def cancel_download|def get_download_status|def _do_batch_download|def _collect_manual' backend/articles.py
grep -nE 'def article_key|def discover|def collect|def _commit' backend/article_service.py
printf '%s\n' '--- downloader outputs ---'
grep -nE 'def download_single_article|def download_resource|raw_full_html|data.json|content.txt|metadata.json' backend/downloader.py
printf '%s\n' '--- scheduler timing ---'
grep -nE 'MAX_FETCH_WORKERS|GLOBAL_UPLOAD_SWEEP_MINUTES|def submit_fetch|def _fetch_for_account|def _tick|def start' backend/rss_scheduler.py
```

**预期观察**：`backend/account_pool.py::acquire()` 选 active 且失败少、久未用的账号；`report()` 会把 401 标 invalid、429/200013 先 cooldown，累计风控后 banned。`backend/articles.py` 下载路由立即返回 task id；采集服务统一调用并重试 `backend/downloader.py::download_single_article()`；`backend/downloader.py` 输出本地 HTML、raw HTML、media、`data.json`、`content.txt` 和 `metadata.json`；`backend/rss_scheduler.py` 每 30 秒 tick，抓取最多 8 并发，上传最多每批 100 且单篇失败三次隔离。

排查顺序：先看 `data/account_pool.json` 是否有 active 账号，再看任务 status/results，再看文章目录 metadata，最后看 `data/rss_upload_log.json`。网络异常还要回到 `backend/config.py::report_proxy_status()`。

## 练习 5：验证打包架构

目标：掌握本地子进程、PyInstaller datas 和 CI 产物的验证方式。

```bash
printf '%s\n' '--- PyInstaller inputs ---'
sed -n '1,60p' wechat_mp_tools.spec
grep -nE 'Analysis\(|datas=|name=.WeChat MP Tools.|console=False' wechat_mp_tools.spec
printf '%s\n' '--- workflow variants ---'
grep -nE 'runs-on:|matrix:|pyinstaller_arch|platform_machine|WECHAT_MP_TOOLS_TARGET_ARCH|verify_macos_bundle|WECHAT_MP_TOOLS_BUNDLE_BROWSER|pyinstaller|codesign|ditto|artifact' .github/workflows/build.yml
printf '%s\n' '--- intended mac architecture branches ---'
grep -nE 'macOS ARM64|macOS x86_64|architecture is (arm64|x86_64)|architecture check' docs/diagrams/build-flow.mmd
printf '%s\n' '--- repository documentation tests ---'
python3 -m pytest tests/test_architecture_docs.py tests/test_architecture_diagrams.py -q
```


**预期观察**：PyInstaller 收集前端和后端模块，Full 构建包含 Chromium。

## 验收清单

```bash
python3 -m pytest tests -q
git diff --check
```

**预期观察**：全部测试通过，`git diff --check` 没有输出。提交前确认架构论断仍有源码证据；如果改了 Mermaid 源文件，重新渲染对应 SVG，并重跑相关的架构、workflow 和 verifier 测试。
