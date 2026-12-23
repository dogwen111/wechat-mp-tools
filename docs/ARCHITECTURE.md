# 仓库架构指南


## 架构视图

- 组件和依赖：[docs/diagrams/software-architecture.mmd](docs/diagrams/software-architecture.mmd)
- 启动、请求与任务生命周期：[docs/diagrams/application-flow.mmd](docs/diagrams/application-flow.mmd)
- Windows 与 macOS 打包流程：[docs/diagrams/build-flow.mmd](docs/diagrams/build-flow.mmd)

服务端入口 `app_mp.py` 与桌面入口共用公众号业务模块，容器不提供桌面更新功能。

## 心智模型

应用是一个“本地服务 + SPA UI + 公众号下载器”的组合：

1. `main.py` 把 Flask 放进本地线程，再用 pywebview 打开原生窗口。
2. `app.py` 也可以直接作为浏览器模式入口运行，二者共享同一组 Flask 蓝图和后台服务。
3. `frontend/js/router.js` 只切换页面对象；页面用 `frontend/js/api.js` 统一调用本地 REST API。
4. 公众号蓝图负责解析、任务状态和文件落盘；共享配置、代理、账号池和运行时助手由 `backend/config.py`、`backend/account_pool.py`、`backend/runtime.py` 提供。
5. 下载通常立即返回 task id，由 daemon thread 执行，前端轮询进度；RSS 和账号保活是独立循环线程。

## 模块地图

### 入口与应用层

| 模块 | 责任 | 关键接口与调用关系 |
|---|---|---|
| `main.py` | 桌面应用启动器 | `ensure_virtualenv()`、`find_free_port()`、`wait_for_server()`、`on_closing()`；导入 `app.py` 的 `app`，在 daemon thread 中 `app.run()`，再启动 pywebview |
| `app.py` | Flask 应用、静态 SPA、浏览器模式入口 | 注册 17 个蓝图；`/` 与 `/<path:path>` 返回 `frontend/index.html` 或静态文件；`main()` 解析 `--host/--port/--no-browser/--debug` 并 `app.run(threaded=True)` |
| `backend/runtime.py` | 源码与 PyInstaller 运行时差异适配 | `resource_dir()`、`app_dir()`、`log_file()`、`configure_runtime()`、`launch_chromium()`、`launch_persistent_context()`、`write_startup_error()`；修正 CA、Playwright 浏览器路径 |
| `backend/config.py` | 设置、存储路径和代理调度 | `DEFAULT_SETTINGS`、`ensure_dirs()`、`get_settings()/save_settings()`、`get_proxy_url()`、`report_proxy_status()`；所有主要 JSON 状态文件路径在此集中声明 |


### 共享领域服务

| 模块 | 责任 | 重要行为 |
|---|---|---|
| `backend/account_pool.py` | 微信读书凭证池 | `acquire()` 按 `(failures, last_used)` 选择 active 账号；`report()` 处理 401/429/200013 与普通失败；`start_keepalive()` 每 15 分钟心跳，超过 45 分钟做浏览器刷新；全局 `account_pool` 在模块导入时启动 |
| `backend/rss_scheduler.py` | 公众号订阅抓取与上传 | 全局 `rss_scheduler` daemon 循环每 30 秒 `_tick()`；`ThreadPoolExecutor(max_workers=8)` 执行 `_fetch_for_account()`；下载历史中未上传条目可批量 POST 到设置的上传网关 |
| `backend/downloader.py` | 微信公众号文章离线化 | `download_single_article()` 用 requests 拉文章、解析正文/封面/视频、把资源写到 `media/`，生成 `*.html`、`*_raw.html`、`data.json`、`content.txt`、`metadata.json` |

### 平台客户端

| 平台 | 第一方入口 | 架构特征 |
|---|---|---|
| 微信公众号/微信读书 | `backend/auth.py`、`backend/accounts.py`、`backend/articles.py`、`backend/downloader.py` | 扫码登录得到 token 并写入账号池；文章列表经 `WEREAD_PLATFORM_URL`，下载任务在 `backend/articles.py` 的字典中保存状态，实际文件生成委托给 `backend/downloader.py` |
### 前端

| 模块 | 责任 |
|---|---|
| `frontend/index.html` | 唯一 SPA 宿主，按顺序加载 toast/modal、API 客户端、页面组件、`frontend/js/router.js`、`frontend/js/app.js` |
| `frontend/js/app.js` | `App.init()` 初始化组件、认证状态、路由、侧栏和更新检查；每 30 秒刷新登录状态，3 秒后检查版本 |
| `frontend/js/router.js` | `routes` 把 hash key 映射到页面对象；`handleRouting()` 解析查询参数、处理缓存和 `onShow()`；未知路由重定向 `#login` |
| `frontend/js/api.js` | `API.request()` 统一 fetch、JSON 解析、错误 Toast 和网络错误；各命名空间暴露平台端点 |
| `frontend/js/components/` | 平台页面组件，页面对象提供 `render()/init()/onShow()/destroy()` 钩子 |

## 启动流

### 桌面模式

1. `main.py::ensure_virtualenv()` 在非 frozen 环境下优先切换本仓库 `venv312`。
2. `main.py` 调 `multiprocessing.freeze_support()` 和 `backend/runtime.py::configure_runtime()`，避免 PyInstaller/Playwright 多进程问题。
3. Windows 缺 WebView2 时，`main.py` 查找 `wechat_mp_tools.spec` 打包的 bootstrapper，可安装或降级浏览器模式。
4. `from app import app` 触发蓝图注册、`backend/account_pool.py` 保活线程启动、旧配置迁移和 `rss_scheduler.start()`。
5. `main.py::start_flask()` 在 daemon thread 中监听 `127.0.0.1:5200-5220` 的可用端口，`wait_for_server()` 轮询 `/`。
6. 成功后 pywebview 打开 SPA；失败时经 `backend/runtime.py::write_startup_error()` 写 `wechat_mp_tools.log`；窗口关闭回调结束进程。

### 浏览器模式

`python3 app.py` 直接执行 `app.py::main()`：同样先 `configure_runtime()`、导入所有蓝图和后台服务，`ensure_dirs()` 创建数据目录，可选线程打开浏览器，然后 `app.run(host, port, threaded=True)`。因此调试 API 时不需要 pywebview，但要注意导入阶段已经启动保活和 RSS 循环。

## 请求流

### SPA 到 Flask

`frontend/index.html` DOMContentLoaded → `frontend/js/app.js::App.init()` → `frontend/js/router.js::Router.handleRouting()` → 页面组件方法 → `frontend/js/api.js::API.request()` → `app.py` 蓝本路由 → 平台模块或共享服务。SPA fallback 由 `app.py::serve_static()` 保证，未知静态路径仍返回 `frontend/index.html`。

### 微信文章采集

手动任务由 `backend/articles.py` 管理进度和取消。订阅任务由 `backend/rss_scheduler.py` 管理执行时间、增量边界和上传。两种入口都使用 `backend/article_service.py` 的 `ArticleService`。

1. `discover()` 调用同一个列表接口，按文章标识过滤跨页重复项。范围下载按发布日期筛选，最新采集按数量停止，RSS 最多翻五页。选中下载和网址下载直接使用传入的文章。
2. `collect()` 优先按规范短链、阅读 ID 或长链识别文章。不同链接的同名文章分别保留。并发请求相同文章的任务共用一次下载，其他文章可同时执行。
3. 已有本地文件时默认跳过。临时失败允许重试，永久失败不再自动尝试。选中下载、网址下载和最新采集接口支持传入 `skip_existing=false` 强制重试。
4. `backend/downloader.py::download_single_article()` 生成离线文件。采集服务按篇提交结果，保留上传状态，失败不会覆盖仍可用的成功记录。
5. `ArticleService.discover_subscription()` 将发现的文章增量合并到 `article_list_cache`，包括封面和摘要。订阅前已经缓存的链接不会触发历史正文回填，手动下载仍然可用。
6. `backend/rss_feed.py::collect_items()` 只输出已启用订阅的公众号，按账号 ID 批量读取列表缓存，再合并下载历史和兼容缓存。封面只来自列表的 `cover` 字段，下载历史只补全缺失元数据和本地路径。上传期间不占用历史锁，结束后只合并同一版本文章的上传字段。

### 自动缓存和共享正文

`backend/article_cache_queue.py` 随调度器启动，按订阅设置检查已收录文章，持久化等待、完成和失败状态。正文和图片获取独立于正式下载。默认等待图文就绪后再发布，超过 180 秒则展示可用内容。RSS 渲染仅从本地读取正文，不执行外部脚本或同步下载资源。全局与单号可分别设置缓存范围、全文或摘要、主链接以及是否执行正式下载。

`backend/rss_proxy.py` 校验链接签名和有效订阅，打开文章时调用 `backend/article_content.py`。下载器调用同一个正文服务，读取通过校验的原始 HTML 或已有导出内容，缺失时使用各自的网络请求策略。正文缓存写入 `data/article_content_cache/`，不改变下载状态。阅读页面通过 `article_renderer.py` 保留安全布局属性并清理脚本。`article_image_cache.py` 维护按文章索引、按 URL 共享的原始图片文件，远程音视频只流式转发。下载器在 `metadata.json` 保存资源映射与大小，用于再次下载时检测缺失文件。

## 后台工作模型

| 后台机制 | 启动位置 | 线程/进程模型 | 结束行为 |
|---|---|---|---|
| Flask 桌面服务 | `main.py::start_flask()` | daemon thread，threaded server | 窗口关闭 `os._exit(0)` |
| 浏览器自动打开 | `app.py::open_browser()` | daemon thread 延迟 1 秒 | 一次性 |
| 微信读书保活 | `backend/account_pool.py` 导入全局单例 | daemon thread，15 秒后每 15 分钟 | 进程内守护，不独立持久化 |
| RSS 调度 | `app.py` 导入时 `rss_scheduler.start()` | daemon loop 每 30 秒 + 最多 8 worker 线程 | `stop()` 设置 Event 并 shutdown executor |
| 文章下载 | `backend/articles.py` | 每个任务一个 daemon thread，状态字典加锁 | completed/failed/cancelled |

这些线程都不跨进程共享状态。重启应用会重新读取 JSON 文件，但仍在执行中的下载和内存 task id 会消失；已完成的文件与历史 JSON 保留。

## 存储与配置

`backend/config.py` 在源码模式把 `DATA_DIR` 放在仓库根 `data/`；PyInstaller 后依赖 `backend/runtime.py::app_dir()`：macOS 使用 `~/Library/Application Support/WeChat MP Tools`，Windows/Linux 把数据放在可执行文件旁。`backend/runtime.py::log_file()` 统一返回启动日志路径。

| 位置 | 内容 | 主要写入者 |
|---|---|---|
| `data/app_settings.json`、`data/proxy_config.json` | 应用设置、代理节点与轮换配置 | `backend/config.py`、`backend/proxy.py` |
| `data/account_pool.json`、`data/wechat_mp_config.json` | 微信读书账号池与旧配置 | `backend/account_pool.py`、`backend/auth.py` |
| `data/accounts.json` | 收藏公众号与 RSS 订阅 | `backend/accounts.py` |
| `data/download_history.json` | 公众号文章和上传状态 | `backend/article_service.py`、`backend/rss_scheduler.py` |
| `data/articles_full/` | 文章目录、媒体、离线 HTML、纯文本和元数据 | `backend/downloader.py` |
| `data/rss_subscriptions.json`、`data/rss_upload_log.json` | RSS 订阅、上传审计 | `backend/rss_scheduler.py` |

`download_history.json` 是采集记录的主存储。SQLite 或 MySQL 保存下载结果的辅助副本，数据库不可用时仍可读取 JSON。旧版 `rss_articles.json` 只读兼容。锁和正在下载的任务表仅在同一进程内共享，请勿让多个服务进程同时写入同一数据目录。

## 构建与自动化

`wechat_mp_tools.spec` 是 PyInstaller 单一定义：打包 `frontend/`，Full 构建额外打包 `ms-playwright/`，Windows Full 还包含 WebView2 bootstrapper；macOS 生成 `.app`，Windows 生成无控制台可执行目录。

`.github/workflows/build.yml` 安装 Python 3.12 和 PyInstaller，为 Full 构建安装 Playwright Chromium，执行同一个 spec。当前流水线产出六个平台变体：Windows Full/Lite、macOS ARM64 Full/Lite、macOS x86_64 Full/Lite。macOS job 使用矩阵分别选择 `macos-latest`（ARM64）和 `macos-15-intel`（x86_64）原生 runner，先校验 `uname -m`，再为 Full/Lite 设置 `WECHAT_MP_TOOLS_TARGET_ARCH`；构建后运行 `scripts/verify_macos_bundle.py` 检查主程序与原生扩展，Full 构建还带 `--require-chromium` 强制确认内置 Chromium 的 Mach-O 架构，Lite 则不要求浏览器，最后用 ditto 打包并发布 artifact 或 tag release。也就是说，macOS 双架构不是通用二进制合并，而是 ARM64 与 x86_64 各自的可复测流水线。

## 扩展路径

### 添加一个 API

1. 在合适的 `backend/*.py` 蓝图内定义路由；新模块则创建 `Blueprint(...)` 并在 `app.py` import/register。
2. 如需文件输出，路径从 `backend/config.py::DATA_DIR` 派生，不要写死用户目录。
3. 长任务立即返回 task id，用锁保护状态字典，并提供 status/cancel 路由，参考 `backend/articles.py` 与 `backend/article_service.py`。
4. 在 `frontend/js/api.js` 增加命名空间方法，让错误和 JSON 解析继续走 `API.request()`。

### 添加一个页面

1. 在 `frontend/js/components/` 建页面对象，实现 `render()/init()`，可选 `onShow()/destroy()`。
2. 在 `frontend/index.html` 加导航项与 `<script>`，并保持 `frontend/js/router.js` 之后才加载 `frontend/js/app.js`。
3. 在 `frontend/js/router.js::routes` 注册 hash key；带动态参数时利用现有“有参数则重建缓存”的行为。

## Bug 路由表

| 症状 | 首先读 | 关键证据 |
|---|---|---|
| 桌面窗口白屏/无法启动 | `main.py`、`backend/runtime.py::log_file()` | `wechat_mp_tools.log`、端口 5200-5220 是否被占用、WebView2 状态 |
| 页面 404 或未知路由回登录页 | `frontend/index.html`、`frontend/js/router.js` | 组件 script 是否加载、`routes` key 是否存在 |
| API 返回 HTML 而不是 JSON | `app.py::serve_static()`、对应蓝图 | URL 是否漏 `/api/` 前缀、浏览器 Network 响应类型 |
| 认证失效或 401/429 | `backend/auth.py`、`backend/account_pool.py`、`backend/articles.py::_fetch_articles_page()` | `account_pool.json` 的 status/risk_hits/failures/last_error |
| 代理不稳定 | `backend/config.py`、`backend/proxy.py` | `proxy_config.json`、`report_proxy_status()` 冷却状态、目标平台模块回写点 |
| 文章资源缺失 | `backend/downloader.py`、`backend/articles.py` | 文章目录 `metadata.json` 的 `leftover_urls/resources_count`、任务 results |
| RSS 没抓取/没上传 | `backend/rss_scheduler.py`、`backend/accounts.py` | `rss_subscriptions.json` 的 next_fetch_time/enabled、`rss_upload_log.json` |
| 打包缺文件或浏览器不可用 | `wechat_mp_tools.spec`、`backend/runtime.py`、`.github/workflows/build.yml` | `frontend`/`ms-playwright` 是否进入 datas、运行时 PATH 与 PLAYWRIGHT_BROWSERS_PATH |
| mac 包在错误架构机器上运行 | `scripts/verify_macos_bundle.py`、`.github/workflows/build.yml` | 主程序/扩展/Chromium 架构 gate、ARM64/x86_64 原生 job 产物 |

调试原则：先确定请求已经到达哪一层，再看对应 JSON 状态文件；平台解析失败优先抓响应体，文件异常先看磁盘产物和 metadata，UI 状态异常再看 `frontend/js/api.js` 是否把错误吞掉或降级。
