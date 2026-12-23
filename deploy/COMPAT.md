# 桌面端兼容性核对

## RSS 条数

新配置默认 50 条，0 表示不限。显式设置 RSS_MAX_ITEMS 会覆盖界面配置。正文和主链接模式不改变 GUID。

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
