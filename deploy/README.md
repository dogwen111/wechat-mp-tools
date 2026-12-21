# 公众号 + RSS 部署

## 浏览器依赖


实测影响：

| 能力 | 精简版 | 说明 |
|---|---|---|
| 公众号文章抓取 | ✅ 正常 | 实测抓到 3.5 MB HTML，`js_content` 完整 |
| 图片 / 视频资源下载 | ✅ 正常 | 走 `requests` 流式 |
| RSS 订阅 | ✅ 正常 | 验证脚本全绿 |
| PDF 导出 | ❌ | `export_html_to_pdf()` 返回 `False`，不报错 |
| 风控兜底 | ❌ | 命中验证码时返回「浏览器兜底抓取异常」，不崩 |

需要 PDF 归档时再单独打开：

```ini
INSTALL_BROWSERS=1
```

## 四、快速开始

```bash
cd deploy/docker
cp .env.example .env
mkdir -p data

docker compose up -d --build
docker compose logs -f
```

访问 `http://<服务器IP>:5200`。默认只绑 `127.0.0.1`，局域网直连把 `BIND_ADDR` 改成 `0.0.0.0`。

默认构建的就是 精简版（无 Chromium / 无 playwright）。需要 PDF 导出时：

```bash
# .env 里 INSTALL_BROWSERS=1，然后
docker compose up -d --build
```

## 五、接口

| 路径 | 说明 |
|---|---|
| `GET /healthz` | 健康检查，返回版本与形态 |
| `GET /api/capabilities` | 公众号服务能力清单 |
| `GET /api/articles/rss` | 所有已启用自动订阅的公众号 |
| `GET /api/articles/rss/<公众号名>` | 单账号订阅源，退订后返回空列表 |
| `GET /api/settings` | 应用设置 |
| `GET/POST /api/articles/content-filter` | 内容过滤规则读写 |
| `POST /api/articles/content-filter/apply-existing` | 对已下载文章重跑过滤 |

RSS 支持 `?limit=` `?offset=` `?full=0` `?token=`，响应带 `ETag` / `Cache-Control`，命中 `If-None-Match` 返回 304。

## 八、数据与持久化

只有 `/app/data` 需要持久化：

| 文件 | 内容 |
|---|---|
| `app_settings.json` | 应用设置（下载目录、RSS 参数等） |
| `accounts.json` / `account_pool.json` | 公众号账号与凭证池 |
| `download_history.json` | 手动与订阅采集共用的文章历史和上传状态 |
| `rss_subscriptions.json` / `rss_articles.json` | RSS 订阅配置与旧版只读缓存 |
| `wechat_tools.db` | 默认 SQLite 数据库，含文章列表缓存和封面原始 URL。使用 MySQL 时应另外备份数据库 |
| `articles_full/` | 已下载文章（HTML / Markdown / PDF / 图片） |

`data/` 里有 cookie 和 token，根目录 `.dockerignore` 已把整个目录排除，不会被 `COPY` 进镜像。

想把文章落到独立磁盘：把设置里的 `download_dir` 改成 `/downloads`，再启用 compose 里注释掉的挂载。

## 九、容器里的「打开」与路径

桌面版这三个按钮调的是系统程序（`open` / `explorer` / `xdg-open`），容器里没有桌面，直接调会报
`[Errno 2] No such file or directory: 'xdg-open'`。现在改成按环境自动降级：

| 按钮 | 桌面版 | 容器版 |
|---|---|---|
| 打开 MD / PDF / 文章 | 系统默认程序 | 返回 `serve-file` 链接，浏览器新标签页打开 |
| 打开文件夹 / 所在目录 | 文件管理器 | 返回 501 + 宿主机路径提示，如「请在宿主机打开：./data/articles_full/潇湘晨报」 |

判断依据是 `backend/runtime.desktop_available()`：macOS/Windows 直接可用；Linux 看 `DISPLAY`/`xdg-open`；有 `/.dockerenv` 视为容器。可用 `WECHAT_MP_DESKTOP=1` 强制覆盖。

提示里的路径前缀由 `HOST_DATA_DIR` 决定，默认 `./data`（相对 compose 目录）。

### 迁移旧数据时的路径

`download_history.json` 里存的是**绝对路径**，从桌面版搬到容器后会全部失效。现在的处理：

1. 把整个 `data/` 拷到 `deploy/docker/data/`
2. `.env` 里设 `DOWNLOAD_DIR=/app/data/articles_full`（可选，用于兜底下载目录）
3. 历史里的 `/Users/xxx/.../articles_full/公众号/文章` 会按 `articles_full` 之后的部分**自动重定位**到当前下载目录——前提是文件确实拷过来了
4. 界面显示宿主机路径（`./data/...`），点「打开」走浏览器

没有拷贝文件、只拷了 JSON 时，路径保持原样不报错，只是点开会提示文件不存在。

## 十、反向代理

`nginx/wechat-mp-tools.conf` 的关键点：

- `X-Forwarded-Proto` / `X-Forwarded-Host`：RSS 链接靠它生成，不传会变成 `http://内网IP/...`
- `proxy_read_timeout 300s`：抓取接口跑得久，默认 60s 会掐断
- `gzip_types application/xml`：RSS 是纯文本，压缩率很高
- Basic Auth 只保护 UI，RSS 路径 `auth_basic off`

配好反代后建议在 `.env` 里显式写 `RSS_BASE_URL=https://你的域名/`。

## 十一、备份与升级

```bash
./scripts/backup.sh                    # 只备配置与索引
BACKUP_ARTICLES=1 ./scripts/backup.sh  # 连已下载文章一起备
```

升级：

```bash
./scripts/backup.sh
git pull
docker compose up -d --build
```

## 十二、排障

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面 502 / 起不来 | 初始化慢或端口冲突 | `docker compose logs -f`，确认 5200 未被占用 |
| `/app/data` 不可写 | 挂载目录属主不符 | `sudo chown -R 1000:1000 ./data`，或保持默认 root 运行 |
| 点「打开文件夹」报 `xdg-open` 不存在 | 旧版本未做降级 | 升级后会自动返回宿主机路径提示，不再报错 |
| 历史里的路径点不开 | 只拷了 JSON、没拷文章文件 | 把 `articles_full/` 一起拷过来，路径会自动重定位 |
| PDF 导出没有 .pdf | 默认精简镜像不含 Chromium | `.env` 里 `INSTALL_BROWSERS=1` 重建；日志看 `[entrypoint] Chrome:` 是否有输出 |
| RSS 链接指向内网 IP | 没设 `RSS_BASE_URL`，反代没传 `X-Forwarded-*` | 二选一补上 |
| RSS 条数被截断 | `.env` 里设了 `RSS_MAX_ITEMS` | 改成 `0` 恢复全部，或用 `?limit=` 单次指定 |
| RSS 内容不更新 | 缓存 5 分钟 | 调小 `RSS_CACHE_TTL` |
| 时间差 8 小时 | 时区 | 确认 `TZ=Asia/Shanghai`，重启容器 |

## 十四、内容过滤（屏蔽图片小节标题）

部分公众号喜欢用图片当小节标题，正文 HTML 里塞满横幅图，RSS 和本地阅读都很碎。

`backend/content_filter.py` 在**正文抓取之后、落盘之前**做过滤，四个产物一起干净：
`.html`、`content.txt`（RSS 正文）、`.md`、PDF。`_raw.html` 和 `data.json` 保留原始正文，方便回头重跑。

### 界面上怎么改

「网址下载」页面下方有一张**内容过滤**卡片：开关、宽高比阈值、最小宽度、图片关键词、文本关键词都能直接改，保存后立即生效（不需要重启，也不需要改 JSON）。

旁边的「应用到已下载文章」会先做一次预演，告诉你扫描多少篇、会改写多少篇，确认后才真正改写（原文备份为 `.html.bak`）。

### 识别规则

配置在 `data/content_filter.json`，改完即生效（按 mtime 缓存，不用重启）：

| 规则 | 作用 | 默认值 |
|---|---|---|
| `remove_selectors` | CSS 选择器精确摘除 | 二维码、赞赏、广告区块 |
| `remove_text_keywords` | 短文本块（≤200 字）命中即删 | 点击上方蓝字 / 扫码关注 等 |
| `remove_image_keywords` | 图片 alt/title/src 命中即删 | 分割线 / 小节标题 / 二维码 |
| `banner_images` | 宽高比 ≤ `max_ratio` 且宽 ≥ `min_width` 的图 | 0.22 / 500px，开启 |
| `remove_empty_blocks` | 过滤后变空的段落一并清掉 | 开启 |
| `enabled` | 总开关 | 开启 |

横幅图那条是核心：微信编辑器会给图片写入 `data-ratio`（高/宽）和 `data-w`，
当小节标题的图通常「很宽很扁」（0.1~0.2），正文配图不会这么极端。实测真实文章里
2 张正文配图全部保留，只清掉了空段落。

### 接口

```bash
# 查看规则
curl http://localhost:5200/api/articles/content-filter

# 改规则（合并写入，只传要改的字段）
curl -X POST http://localhost:5200/api/articles/content-filter \
  -H 'Content-Type: application/json' \
  -d '{"rules":{"banner_images":{"max_ratio":0.18},"remove_image_keywords":["分割线","二维码","小节"]}}'

# 对已下载文章重跑（先 dry-run 看会影响多少篇）
curl -X POST http://localhost:5200/api/articles/content-filter/apply-existing \
  -H 'Content-Type: application/json' -d '{}'

# 确认后真正改写
curl -X POST http://localhost:5200/api/articles/content-filter/apply-existing \
  -H 'Content-Type: application/json' -d '{"dry_run":false}'
```

重跑只动「清洗后」的 `<标题>.html`，改写前备份成 `.html.bak`，并重算 `content.txt`。
`_raw.html` 不动。html 没变化但想重算正文时加 `"force": true`。

RSS 输出缓存 5 分钟（`RSS_CACHE_TTL`），重跑后最多等一个周期就能看到效果。

### 依赖

过滤用 `beautifulsoup4` 解析 HTML（正则改 HTML 太容易出错）。它已加入
`requirements.txt` 和 `requirements-mp.txt`；没装时会打印警告并跳过过滤，不影响抓取。
