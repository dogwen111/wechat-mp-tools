"""RSS 2.0 订阅输出

替代 backend/articles.py 里原来的 get_rss 内联实现。改动动机与效果见
deploy/rss/README.md，核心是四点：

1. 按启用的订阅合并列表缓存、下载历史和旧 rss_articles.json。
2. 单次输出有上限（limit / offset），按发布时间倒序。原实现把全部历史 + 全部
   订阅文章一次性塞进一个 feed，账号多了会生成几 MB 的 XML。
3. 进程内结果缓存 + ETag + 304。原实现每次轮询都要重新读文件、重新读
   订阅信息、重新拼字符串。
4. 反向代理下用 X-Forwarded-* 或显式 rss_base_url 生成链接。原实现用
   request.host_url，容器/反代后面会生成 http://内网地址 的订阅链接。
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from email.utils import formatdate
from pathlib import Path
from urllib.parse import quote, urlencode

from flask import Response

from backend import db, article_cache_queue as queue, article_content, rss_proxy
from backend.rss_proxy import feed_links
from backend.article_service import article_keys
from backend.avatar_cache import article_avatar, avatar_account_ids, cache_avatar
from backend.config import (
    ACCOUNTS_FILE,
    DATA_DIR,
    DOWNLOAD_HISTORY_FILE,
    get_settings,
    load_json,
    normalize_wechat_url,
)
from backend.wechat_url import normalize_wechat_short_url

RSS_ARTICLES_FILE = DATA_DIR / "rss_articles.json"

DEFAULT_LIMIT = 50
MAX_LIMIT = 500
DEFAULT_TTL = 300
MAX_CONTENT_CHARS = 300_000
EXCLUDED_ACCOUNTS = {"微信视频号"}

_cache: dict = {}
_cache_lock = threading.Lock()


# ---------------------------------------------------------------- 数据加载


def _file_mtimes() -> tuple:
    """订阅、列表缓存和历史记录变更均会使渲染缓存失效。"""
    from backend.rss_scheduler import RSS_SUBSCRIPTIONS_FILE
    out = [db.article_cache_updated_ns]
    for path in (DOWNLOAD_HISTORY_FILE, RSS_ARTICLES_FILE, ACCOUNTS_FILE, RSS_SUBSCRIPTIONS_FILE):
        try:
            out.append(path.stat().st_mtime_ns)
        except OSError:
            out.append(0)
    return tuple(out)


def get_account_avatar(account: str, items: list | None = None,
                       from_article: bool = True, *, allow_fetch=True) -> str:
    """仅使用能确认归属的头像；昵称有歧义时省略头像。"""
    accounts = load_json(ACCOUNTS_FILE, [])
    matches = [item for item in (accounts if isinstance(accounts, list) else [])
               if isinstance(item, dict) and item.get("nickname") == account]
    identities = [avatar_account_ids(item) for item in matches]
    account_ids = set().union(*identities)
    # 现有 RSS 地址以昵称定位，不能替同名的不同账号任意选一张头像。
    if len(account_ids) != 1 or any(ids != account_ids for ids in identities):
        return ""
    for item in matches:
        avatar = str(item.get("round_head_img") or "").strip()
        if avatar.startswith(("https://", "http://")):
            return avatar
    if not from_article:
        return ""
    account_id = next(iter(account_ids))
    candidates = []
    for item in items or []:
        item_ids = avatar_account_ids(item)
        if item.get("account") == account and (not item_ids or item_ids == {account_id}):
            candidates.append(item)
            if len(candidates) == 3:
                break
    for item in candidates:
        if not item.get("path"):
            continue
        metadata = load_json(Path(item["path"]) / "metadata.json", {})
        if (isinstance(metadata, dict) and avatar_account_ids(metadata) == {account_id}
                and (not metadata.get("source") or metadata["source"] == account)
                and (not metadata.get("url") or not item.get("link")
                     or normalize_wechat_url(metadata["url"]) == normalize_wechat_url(item["link"]))):
            avatar = str(metadata.get("round_head_img") or "").strip()
            if avatar.startswith(("https://", "http://")):
                return avatar
    if not allow_fetch:
        return ""
    for item in candidates:
        if item.get("link"):
            avatar = article_avatar(item["link"], account_id)
            if avatar:
                return avatar
    return ""


def _to_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _cfg(settings: dict, key: str, env: str, default):
    """环境变量优先，其次设置文件，最后默认值。

    环境变量只在部署时显式设置（Docker 的 .env），所以它代表部署级配置；
    桌面版不会设这些变量，自然走 app_settings.json。
    """
    env_val = os.environ.get(env)
    if env_val is not None and str(env_val).strip() != "":
        return env_val

    value = settings.get(key)
    if value not in (None, ""):
        return value
    return default


def _cfg_int(settings: dict, key: str, env: str, default: int) -> int:
    return int(_to_float(_cfg(settings, key, env, default), default))


def _cfg_bool(settings: dict, key: str, env: str, default: bool) -> bool:
    return str(_cfg(settings, key, env, default)).strip().lower() not in ("0", "false", "no", "off")


def _normalize_item(raw: dict, account: str) -> dict | None:
    """把下载历史条目或 RSS 缓存条目统一成内部结构。"""
    if not isinstance(raw, dict):
        return None
    link = raw.get("link") or raw.get("url") or ""
    link = normalize_wechat_short_url(str(link)) if link else ""
    title = raw.get("title") or ""
    if not link and not title:
        return None
    published = (
        raw.get("publish_time")
        or raw.get("update_time")
        or raw.get("time")
        or 0
    )
    # 公众号分组应优先使用准确的公众号名称（account 或 source），避免使用文章作者署名
    acc_name = account or str(raw.get("account") or raw.get("source") or "")
    if not acc_name:
        acc_name = str(raw.get("author") or "")

    # 文章署名作者单独保存（与公众号名称区分开）
    author = str(raw.get("author") or "")
    path = str(raw.get("path") or "")
    if not author and path:
        try:
            meta = load_json(Path(path) / "metadata.json", {})
            if isinstance(meta, dict):
                author = str(meta.get("author") or "")
        except Exception:
            pass

    return {
        "title": str(title),
        "link": str(link),
        "account": acc_name,
        "author": author,
        "published": _to_float(published),
        "digest": str(raw.get("digest") or ""),
        "cover": "",  # 只允许文章列表的 cover 作为封面
        "path": path,
    }


def subscription_index():
    from backend.rss_scheduler import rss_scheduler

    subs = {s["fakeid"]: s for s in rss_scheduler.get_subscriptions() if s.get("enabled")}
    for row in load_json(ACCOUNTS_FILE, []):
        if not isinstance(row, dict):
            continue
        fid, book = row.get("fakeid"), row.get("bookId")
        if fid and book:
            if fid in subs:
                subs.setdefault(book, subs[fid])
            elif book in subs:
                subs.setdefault(fid, subs[book])
    return subs


def _active_accounts(account=None):
    """以启用的 fakeid 为准。对没有 ID 的旧记录仅接受无歧义的昵称。"""
    from backend.rss_scheduler import rss_scheduler

    subscriptions = rss_scheduler.get_subscriptions()
    saved = load_json(ACCOUNTS_FILE, [])
    names = {}
    aliases = {}
    known = {}
    for row in saved if isinstance(saved, list) else []:
        if not isinstance(row, dict):
            continue
        fid = row.get("fakeid") or row.get("bookId")
        if fid:
            known.setdefault(row.get("nickname"), set()).add(fid)
            if row.get("bookId"):
                aliases[row["bookId"]] = fid
    for sub in subscriptions:
        name = sub.get("nickname")
        fid = aliases.get(sub["fakeid"], sub["fakeid"])
        known.setdefault(name, set()).add(fid)
        if sub.get("enabled") and name and name not in EXCLUDED_ACCOUNTS and (not account or name == account):
            names[fid] = name
    by_name = {name: fid for fid, name in names.items() if len(known[name]) == 1}
    for book_id, fid in aliases.items():
        if fid in names:
            names[book_id] = names[fid]
    return names, by_name


def collect_items(account: str | None = None, *, history_file=None, legacy_file=None,
                  include_cached=None, active=None) -> list:
    """列表提供展示字段和封面，成功下载记录提供本地路径。范围由自动订阅决定。"""
    names, by_name = active if active is not None else _active_accounts(account)
    if not names:
        return []
    if include_cached is None:
        include_cached = get_settings().get("rss_include_cached", True)
    history = load_json(history_file or DOWNLOAD_HISTORY_FILE, [])
    legacy = load_json(legacy_file or RSS_ARTICLES_FILE, {})
    merged = {}
    aliases = {}
    downloaded = set()

    def push(raw, name, *, cached=False, fid=None):
        if not name or not isinstance(raw, dict):
            return
        item = _normalize_item(dict(raw, path="") if cached else raw, name)
        if not item or not item["link"]:
            return
        keys = list(article_keys(raw))
        key = next((aliases[k] for k in keys if k in aliases), keys[0])
        for alias in keys:
            aliases[alias] = key
        if cached:
            cover = str(raw.get("cover") or "").strip()
            if cover.startswith(("https://", "http://")) and cover not in (
                raw.get("avatar"), raw.get("round_head_img")
            ):
                item["cover"] = cover
        elif raw.get("success"):
            downloaded.add(key)
        if key not in merged:
            item["fakeid"] = fid or by_name.get(name)
            item["guid"] = key
            merged[key] = item
            return
        current = merged[key]
        for field in ("title", "digest", "cover", "path", "author", "published"):
            if not current.get(field) and item.get(field):
                current[field] = item[field]

    for fid, rows in db.list_cached_articles(names).items():
        for raw in rows:
            push(raw, names.get(fid), cached=True, fid=fid)
    # 旧网址下载记录可能没有可用的公众号名称，只能用已订阅列表中存在的链接关联。
    cached_accounts = {alias: merged[key]["account"] for alias, key in aliases.items()}
    for raw in history if isinstance(history, list) else []:
        if not isinstance(raw, dict) or not raw.get("success"):
            continue
        fid = raw.get("fakeid")
        if not fid:
            fid = by_name.get(raw.get("account") or raw.get("account_name") or raw.get("source"))
        name = names.get(fid)
        if not name and not raw.get("fakeid") and raw.get("account") in (None, "", "链接下载", "url_download"):
            name = next((cached_accounts[k] for k in article_keys(raw) if k in cached_accounts), None)
        push(raw, name, fid=fid)
    if include_cached and isinstance(legacy, dict):
        for name, rows in legacy.items():
            if name in by_name and isinstance(rows, list):
                for raw in rows:
                    if isinstance(raw, dict) and (not raw.get("fakeid") or names.get(raw["fakeid"]) == name):
                        push(raw, name)

    items = [v for k, v in merged.items()
             if include_cached or k in downloaded or article_content.present(k)]
    items.sort(key=lambda x: x["published"], reverse=True)
    return items


# ---------------------------------------------------------------- XML 渲染


def _text(value: str) -> str:
    return html.escape(str(value or ""), quote=False)


def _attr(value: str) -> str:
    return html.escape(str(value or ""), quote=True)


def _cdata(value: str) -> str:
    # CDATA 内出现 ]]> 必须拆成 ]]]]><![CDATA[>
    return "<![CDATA[%s]]>" % str(value or "").replace("]]>", "]]]]><![CDATA[>")


_RSS_STRIP_BLOCKS = re.compile(r"<(script|style|iframe|noscript)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_RSS_EVENT_ATTRS = re.compile(r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_RSS_RELATIVE_URL = re.compile(r"""(\s(?:src|href|poster)\s*=\s*)(["'])(?!(?:[a-z][a-z0-9+.-]*:|//|#))([^"']+)\2""", re.IGNORECASE)
_RSS_RELATIVE_CSS_URL = re.compile(r"""(url\(\s*(?:&quot;|["'])?)(media/[^)"'&]+)""", re.IGNORECASE)


def _find_article_html(art_dir: Path) -> Path | None:
    """定位文章目录中实际保存的离线 HTML"""
    if not art_dir.is_dir():
        return None
    candidates = sorted(f for f in art_dir.glob("*.html") if not f.name.endswith(("_raw.html", ".bak")))
    for c in candidates:
        if c.stem == art_dir.name:
            return c
    return candidates[0] if candidates else None


def _rss_article_body(html_text: str, base_url: str) -> str:
    """提取离线 HTML 的 #js_content 正文，保留富文本格式与图片"""
    start = re.search(r'<div id="js_content"[^>]*>', html_text)
    if start:
        end = html_text.rfind("</div>")
        body = html_text[start.end():end if end > start.end() else None]
    else:
        m = re.search(r"<body[^>]*>(.*)</body>", html_text, re.IGNORECASE | re.DOTALL)
        body = m.group(1) if m else html_text
    body = _RSS_STRIP_BLOCKS.sub("", body)
    body = _RSS_EVENT_ATTRS.sub("", body)
    body = _RSS_RELATIVE_URL.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{base_url}{quote(m.group(3), safe='/%?=&;')}{m.group(2)}",
        body,
    )
    body = _RSS_RELATIVE_CSS_URL.sub(lambda m: f"{m.group(1)}{base_url}{quote(m.group(2))}", body)
    return body.strip()


def _read_content(item: dict, base_url: str) -> str:
    path = item.get("path") or ""
    if not path:
        return ""
    try:
        p = Path(path)
        if not p.exists():
            return ""

        # 优先读取离线 HTML，保留完整富文本与图片排版
        html_file = _find_article_html(p)
        if html_file:
            parent, name = p.parent.name, p.name
            art_base_url = "%sapi/articles/serve-file/%s/%s/" % (
                base_url,
                quote(parent, safe=""),
                quote(name, safe=""),
            )
            body = _rss_article_body(html_file.read_text(encoding="utf-8", errors="replace"), art_base_url)
            if body:
                if len(body) > MAX_CONTENT_CHARS:
                    body = body[:MAX_CONTENT_CHARS]
                return body

        # 回落方案：读取 content.txt 或 Markdown 并用段落包裹
        txt = p / "content.txt"
        if txt.is_file():
            text = txt.read_text(encoding="utf-8", errors="replace")
            lines = [f"<p>{html.escape(ln)}</p>" for ln in text.splitlines() if ln.strip()]
            body = "\n".join(lines)
            if len(body) > MAX_CONTENT_CHARS:
                body = body[:MAX_CONTENT_CHARS]
            return body

        md_files = sorted(p.glob("*.md"))
        if md_files:
            md_text = md_files[0].read_text(encoding="utf-8", errors="replace")
            lines = [f"<p>{html.escape(ln)}</p>" for ln in md_text.splitlines() if ln.strip()]
            body = "\n".join(lines)
            if len(body) > MAX_CONTENT_CHARS:
                body = body[:MAX_CONTENT_CHARS]
            return body
    except OSError:
        return ""
    return ""


def _output(item, base, full):
    proxy, cover = feed_links(item, base)
    original = item["link"]
    opts = item.get("policy", {})
    link = proxy if opts.get("article_link_mode") == "proxy" else original
    if full and opts.get("content_output", "full") == "full":
        key = item["guid"]
        raw, _, _ = article_content.acquire(key, original, None, directory=item.get("path"), reading=True)
        if raw:
            body = rss_proxy.render_body(raw, item, [], base, article_content.identifier(key), schedule=False)
            if body:
                return link, cover, body + f'<hr><p><a href="{_attr(original)}">阅读微信原文 ↗</a></p>'
    image = f'<img src="{_attr(cover)}" alt="文章封面">' if cover else ""
    return link, cover, f'{image}<p>{_text(item["digest"])}</p><p><a href="{_attr(original)}">阅读微信原文 ↗</a></p>'


def render_feed(items: list, title: str, description: str,
                base_url: str, fulltext: bool = True, image_url: str = "") -> str:
    xml_items = []
    for item in items:
        xml_link, cover, content = _output(item, base_url, fulltext)
        if not xml_link:
            continue

        pub_ts = item["published"]
        parts = [
            "    <item>",
            "      <title>%s</title>" % _text(item["title"]),
            "      <link>%s</link>" % _text(xml_link),
            "      <guid isPermaLink=\"false\">%s</guid>" % _text(item.get("guid") or item["link"] or xml_link),
            "      <description>%s</description>" % _text(item["digest"]),
        ]
        if pub_ts:
            parts.append("      <pubDate>%s</pubDate>" % formatdate(pub_ts, usegmt=True))
        if item.get("author"):
            parts.append("      <dc:creator>%s</dc:creator>" % _text(item["author"]))
        if cover:
            parts.append(f'      <media:content url="{_attr(cover)}" medium="image" type="image/jpeg"/>')
            parts.append(f'      <media:thumbnail url="{_attr(cover)}"/>')
            parts.append(
                '      <enclosure url="%s" type="image/jpeg" length="0"/>'
                % _attr(cover)
            )
        if fulltext and content:
            parts.append("      <content:encoded>%s</content:encoded>" % _cdata(content))
        parts.append("    </item>")
        xml_items.append("\n".join(parts))

    image_xml = ""
    if image_url:
        image_xml = (
            "    <image>\n"
            "      <url>%s</url>\n"
            "      <title>%s</title>\n"
            "      <link>%s</link>\n"
            "    </image>\n"
        ) % (_text(image_url), _text(title), _text(base_url))

    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        "  <channel>\n"
        "    <title>%s</title>\n"
        "    <link>%s</link>\n"
        "    <description>%s</description>\n"
        "%s"
        "    <language>zh-CN</language>\n"
        "    <generator>wechat-mp-tools</generator>\n"
        "    <lastBuildDate>%s</lastBuildDate>\n"
        "%s\n"
        "  </channel>\n"
        "</rss>"
    ) % (
        _text(title),
        _text(base_url),
        _text(description),
        image_xml,
        formatdate(time.time(), usegmt=True),
        "\n".join(xml_items),
    )


# ---------------------------------------------------------------- JSON Feed 渲染


def _rfc3339(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def render_json_feed(items: list, title: str, description: str, base_url: str,
                     feed_url: str, fulltext: bool = True, image_url: str = "") -> str:
    """JSON Feed 1.1，与 render_feed 共用同一份条目数据与链接/正文处理。"""
    json_items = []
    for item in items:
        url, cover, content = _output(item, base_url, fulltext)
        if not url:
            continue
        entry = {"id": item.get("guid") or item["link"] or url, "url": url}
        # if item["link"] and item["link"] != url:
        #     entry["external_url"] = item["link"]
        if item["title"]:
            entry["title"] = item["title"]
        if item["digest"]:
            entry["summary"] = item["digest"]
        if fulltext and content:
            entry["content_html"] = content
        else:
            # 规范要求 content_html / content_text 至少有一个
            entry["content_text"] = item["digest"]
        if cover:
            entry["image"] = cover
        if item["published"]:
            entry["date_published"] = _rfc3339(item["published"])
        if item.get("author"):
            entry["authors"] = [{"name": item["author"]}]
        json_items.append(entry)

    feed = {
        "version": "https://jsonfeed.org/version/1.1",
        "title": title,
        "home_page_url": base_url,
        "feed_url": feed_url,
        "description": description,
    }
    if image_url:
        feed["icon"] = image_url
        feed["favicon"] = image_url
    feed["language"] = "zh-CN"
    feed["items"] = json_items
    return json.dumps(feed, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 对外入口


def _resolve_base_url(request, settings: dict) -> str:
    explicit = str(_cfg(settings, "rss_base_url", "RSS_BASE_URL", "") or "").strip()
    if explicit:
        if not explicit.startswith(("http://", "https://")):
            explicit = "https://" + explicit
        return explicit.rstrip("/") + "/"
    proto = request.headers.get("X-Forwarded-Proto") or request.scheme or "http"
    host = request.headers.get("X-Forwarded-Host") or request.host
    return "%s://%s/" % (proto.split(",")[0].strip(), host)


def _check_token(request, settings: dict):
    expected = str(_cfg(settings, "rss_token", "RSS_TOKEN", "") or "").strip()
    if not expected:
        return None
    supplied = request.args.get("token") or ""
    if not supplied:
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
    if not supplied or not hmac.compare_digest(supplied, expected):
        return Response(
            "RSS access denied",
            status=401,
            mimetype="text/plain",
            headers={"WWW-Authenticate": 'Bearer realm="rss"'},
        )
    return None


def build_feed(account: str | None, limit: int, offset: int,
               fulltext: bool, base_url: str,
               fmt: str = "rss", feed_url: str = "") -> tuple[str, str]:
    """返回 (body, etag)，结果按 (参数 + 输出格式 + 文件 mtime) 缓存在进程内。"""
    settings = get_settings()
    ttl = _cfg_int(settings, "rss_cache_ttl", "RSS_CACHE_TTL", DEFAULT_TTL)
    local_avatar = _cfg_bool(settings, "rss_local_avatar", "RSS_LOCAL_AVATAR", True)
    from_article = _cfg_bool(settings, "rss_avatar_from_article", "RSS_AVATAR_FROM_ARTICLE", True)
    include_cached = settings.get("rss_include_cached", True)
    queue.sync()
    pending = queue.stats()["waiting"]
    current_mtimes = _file_mtimes() + (queue.generation, tuple(queue.policy(settings, {}).values()),
                                      int(time.time()) if pending else 0)
    key = (account or "", limit, offset, bool(fulltext), base_url,
           local_avatar, from_article, current_mtimes, fmt, feed_url, include_cached)

    now = time.time()
    with _cache_lock:
        # 主动清理过期或因底层文件更新而失效的旧缓存，防止全文字符串堆积导致内存泄漏
        stale_keys = [
            k for k, v in _cache.items()
            if (ttl > 0 and (now - v[0]) >= ttl) or (len(k) >= 8 and k[7] != current_mtimes)
        ]
        for k in stale_keys:
            _cache.pop(k, None)

        hit = _cache.get(key)
        if hit and (ttl <= 0 or now - hit[0] < ttl):
            return hit[1], hit[2]

    active = _active_accounts(account)
    items = collect_items(account, include_cached=include_cached, active=active)
    policies = {fid: queue.policy(settings, sub) for fid, sub in subscription_index().items()}
    items = [i for i in items if queue.visible(i)]
    for item in items:
        item["policy"] = policies.get(item["fakeid"], queue.policy(settings, {}))
    # limit <= 0 表示不限制，返回 offset 之后的全部
    window = items[offset:] if limit <= 0 else items[offset:offset + limit]

    if account:
        title = account
        description = f"{account}的微信公众号文章"
        image_url = ""
        if active[0]:
            downloaded = [item for item in items if item.get("path")]
            image_url = get_account_avatar(account, downloaded, from_article=from_article, allow_fetch=False)
        if image_url and local_avatar:
            filename = cache_avatar(image_url)
            if filename:
                image_url = f"{base_url}api/articles/avatars/{filename}"
    else:
        title = "微信公众号 RSS"
        description = "微信公众号文章订阅"
        image_url = ""

    if fmt == "json":
        xml = render_json_feed(window, title, description, base_url, feed_url,
                               fulltext=fulltext, image_url=image_url)
    else:
        xml = render_feed(window, title, description, base_url,
                          fulltext=fulltext, image_url=image_url)
    etag = 'W/"%s"' % hashlib.sha1(xml.encode("utf-8")).hexdigest()[:20]

    with _cache_lock:
        # 控制缓存容量在极小范围（至多保留最近 8 个），超限时淘汰一半
        if len(_cache) >= 8:
            oldest_keys = sorted(_cache.keys(), key=lambda k: _cache[k][0])[:4]
            for k in oldest_keys:
                _cache.pop(k, None)
        _cache[key] = (now, xml, etag)
    return xml, etag


def clear_rss_cache():
    """主动清空 RSS 渲染结果缓存"""
    with _cache_lock:
        _cache.clear()


def rss_response(request, account: str | None = None) -> Response:
    settings = get_settings()

    denied = _check_token(request, settings)
    if denied is not None:
        return denied

    raw_limit = request.args.get("limit")
    if raw_limit is not None and str(raw_limit).strip() != "":
        try:
            limit = max(1, min(int(raw_limit), MAX_LIMIT))
        except (TypeError, ValueError):
            limit = DEFAULT_LIMIT
    else:
        # 未显式指定时看配置：0 表示不限制，保持桌面版原有行为
        configured = _cfg_int(settings, "rss_max_items", "RSS_MAX_ITEMS", 50)
        limit = max(1, min(configured, MAX_LIMIT)) if configured > 0 else 0

    try:
        offset = max(0, int(request.args.get("offset") or 0))
    except (TypeError, ValueError):
        offset = 0

    fulltext = str(request.args.get("full", "1")).lower() not in ("0", "false", "no")
    fmt = "json" if str(request.args.get("format") or "").strip().lower() == "json" else "rss"

    base_url = _resolve_base_url(request, settings)
    feed_url = ""
    if fmt == "json":
        # 去掉 token，避免在输出中暴露访问凭据
        query = [(k, v) for k, v in request.args.items(multi=True) if k != "token"]
        feed_url = base_url + quote(request.path.lstrip("/"), safe="/")
        if query:
            feed_url += "?" + urlencode(query)
    xml, etag = build_feed(account, limit, offset, fulltext, base_url, fmt, feed_url)

    ttl = _cfg_int(settings, "rss_cache_ttl", "RSS_CACHE_TTL", DEFAULT_TTL)
    mtime_ns = max(*_file_mtimes(), queue.generation)
    if queue.stats()["waiting"]:
        ttl = 0
    headers = {
        "ETag": etag,
        "Cache-Control": ("public, max-age=%d" % ttl) if ttl > 0 else "no-cache",
        "Last-Modified": formatdate(mtime_ns / 1e9 if mtime_ns else time.time(), usegmt=True),
    }

    if request.headers.get("If-None-Match") == etag:
        return Response(status=304, headers=headers)

    if fmt == "json":
        return Response(xml, content_type="application/feed+json; charset=utf-8", headers=headers)
    return Response(xml, mimetype="application/xml", headers=headers)
