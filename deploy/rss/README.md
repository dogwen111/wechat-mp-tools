# RSS 订阅优化

仅当公众号启用 RSS 自动订阅时，聚合源和对应单号源才会收录其文章。退订只改变输出范围，保留本地缓存、下载记录和文件。

## 收录与封面

- 已启用订阅的历史、搜索和新增列表条目默认收录。刷新只生成摘要和稳定的阅读链接，不批量获取正文。XML 与 JSON Feed 使用相同的签名链接和文章标识。
- 首次打开文章时复用共享正文或已有下载文件。没有可用内容时才请求微信，校验后将原始 HTML 和校验信息保存在 `data/article_content_cache/`。同一进程中相同文章的并发访问共用正文。阅读不写下载历史。
- 手动下载和定时采集优先复用正文、可用的本地媒体，并按设置补齐缺失文件。系统设置可查看和清理共享正文，下载文件和列表缓存保留。
- 封面只取文章列表的 `cover`，缺图时省略。为兼容 Fluent Reader 等阅读器，同一代理链接写入 `media:content`（`medium="image"`）、`media:thumbnail`、`enclosure` 和摘要首图。JSON Feed 使用 `image`。已收录的旧条目可能需要阅读器重新解析，GUID 保持不变。
- 仅读取订阅或请求独立封面不会触发图文缓存。首次请求阅读页时启动后台图片缓存，包含封面、插图、背景图和视频封面。阅读器预取阅读链接也会触发缓存。图片保留原格式，相同 URL 跨文章共享。保存位置为 `data/article_content_cache/images/`。
- 后台并发上限 4，连接和读取超时分别为 5 秒和 15 秒。网络异常或上游 5xx 最多重试两次。单张限 20 MiB，每篇限 200 MiB，超限图片仅代理。再次阅读会补充缺图。后台缓存不执行正式下载的装饰图过滤。
- 代理使用固定 Windows Chrome 桌面版 UA 和微信 Referer。远程音视频仅流式转发，支持 Range。正式下载优先使用已有文件，其次复制共享图片，保留下载设置中的媒体选项及图片过滤。
- 在「系统设置 → 文章内容缓存」查看数量与占用。可单独清理图片，或清理全部共享图文。正文和图片长期保留，正式下载文件独立存放。
- 微信验证、删除、客户端专属播放器和受限资源可能影响阅读。代理失败不会跳转到微信。仅缓存正文不能保证远程媒体永久可用。
- 对外部署需将 `/api/articles/rss/` 整个前缀转发给应用，保留查询参数和 Range 请求头。设置阅读器可访问的 `rss_base_url`。阅读及资源链接带独立签名，持有链接即可访问，请勿公开分享。退订后访问失效。迁移时保留 `data/.rss_signing_key`，避免旧链接失效。

## 配置

优先级：`app_settings.json` → 环境变量 → 代码默认值。容器部署用环境变量最省事。

| 键 | 环境变量 | 默认 | 说明 |
|---|---|---|---|
| `rss_include_cached` | 无 | true | 收录缓存链接，关闭后只展示已下载文章 |
| `rss_max_items` | `RSS_MAX_ITEMS` | 0 | 默认不限数量，显式指定 limit 时最大 500 |
| `rss_cache_ttl` | `RSS_CACHE_TTL` | 300 | 缓存时长（秒） |
| `rss_token` | `RSS_TOKEN` | 空 | 空 = 公开可读 |
| `rss_base_url` | `RSS_BASE_URL` | 空 | 如 `https://rss.example.com/`，反代时必填 |

改桌面版：编辑 `data/app_settings.json`，加进去即可，重启生效。

## 接口

| 路径 | 说明 |
|---|---|
| `GET /api/articles/rss` | 已启用自动订阅的公众号 |
| `GET /api/articles/rss/<公众号名>` | 单账号，名字需 URL 编码 |
| `?limit=100` | 显式指定条数，上限 500 |
| `?offset=100` | 翻页 |
| `?format=json` | 输出 JSON Feed |
| `?full=0` | 省略摘要内的阅读按钮，条目链接仍可打开全文 |
| `?token=xxx` | 配置了 `rss_token` 时必填 |

响应头：`ETag`、`Cache-Control: public, max-age=<ttl>`、`Last-Modified`。

## 验证

```bash
BASE=http://127.0.0.1:5200 ACCOUNT=新华社 ./verify.sh
```

检查：200、XML 合法、倒序、每条有 link、ETag、304、Cache-Control、缓存提速、双斜杠、单账号、令牌 401。
