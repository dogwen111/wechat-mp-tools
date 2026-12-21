# 桌面端兼容性核对
## 三、唯一的行为变化：RSS 条数

改动过程中我一度把 `rss_max_items` 默认设成 50，**这会让桌面版订阅源从「全部」变成「最近 50 条」**，属于功能退化，已改回：

- `rss_max_items` 默认 **0 = 不限制**（桌面版保持原行为）
- 环境变量 `RSS_MAX_ITEMS` 优先级高于设置文件（Docker 里设 50）

实测：

| 场景 | 条数 |
|---|---|
| 桌面，无参数 | 383（全部） |
| 桌面，`?limit=3` | 3 |
| 桌面，单账号无参数 | 130（全部） |
| 容器，`RSS_MAX_ITEMS=50` | 49（50 条里 1 条无 link 被跳过） |

其余 RSS 差异：按发布时间倒序（原来是写入顺序）、带 ETag/304、反代下链接正确。
这些是修复，不改变可用性；`guid`、`link`、`pubDate` 字段格式保持不变。

## 四、内容过滤对下载产物的影响

这是**新功能**，默认开启。它会让新下载的文章：

- `.html` / `content.txt` / `.md` / PDF 里少了广告块、二维码、横幅装饰图
- `_raw.html` 和 `data.json` **完全保留原始正文**

如果觉得默认规则不合适：

```json
// data/content_filter.json
{ "enabled": false }
```

或只调松横幅阈值：`"banner_images": { "max_ratio": 0.15 }`。

**安全阀**：过滤后正文字数减少超过 20%（`max_text_loss`）会整体放弃，返回原文。
本地 13 篇文章实测：0 篇文本损失、1 张图被删（`data-ratio=0.185` 的横幅）。

## 五、打包（PyInstaller）注意

`wechat_mp_tools.spec` 的 `hiddenimports` 是显式列表，已补：

- `backend.rss_feed`、`backend.content_filter`
- `bs4`、`soupsieve`（bs4 的 CSS 选择器依赖）

不补的话打包版会在运行时报 `ImportError`，被 `except` 吞掉后**静默跳过过滤**——功能失效但不崩。
CI 用的是 `pip install -r requirements.txt`，bs4 会自动带上。
