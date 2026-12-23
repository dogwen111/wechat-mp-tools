"""公众号采集：分页、判重、重试和按篇提交。下载历史是唯一可写的文章目录。"""
from __future__ import annotations

import logging
import random
import re
import threading
import time
from concurrent.futures import Future
from functools import wraps
from pathlib import Path

from backend import article_content, config, db, downloader, request_profile
from backend.wechat_url import normalize_wechat_short_url, short_id_from_review_id

logger = logging.getLogger(__name__)
history_lock = threading.RLock()
_inflight = {}


def downloads_active():
    with history_lock:
        return bool(_inflight)


def serialized_history(func):
    """串行化历史扫描和删除等读改写操作。"""
    @wraps(func)
    def wrapped(*args, **kwargs):
        with history_lock:
            return func(*args, **kwargs)
    return wrapped


def article_key(article: dict, account: str = "") -> str:
    """短链、阅读 ID 和长链均可定位文章。只有缺少标识的旧记录才使用标题。"""
    link = article.get("link") or article.get("url") or ""
    if not isinstance(link, str):
        link = ""
    # 已规范化的短链占绝大多数，避免逐条重复解析 URL 查询参数。
    if re.fullmatch(r"https://mp\.weixin\.qq\.com/s/[\w-]+", link):
        return link
    link = config.normalize_wechat_url(link)
    match = re.match(r"^https?://mp\.weixin\.qq\.com/s/([\w~-]+)(?:[?#]|$)", link)
    if match:
        return "https://mp.weixin.qq.com/s/" + match[1].replace("~", "_")
    rid = article.get("review_id") or article.get("id") or article.get("aid")
    sid = short_id_from_review_id(rid)
    if sid:
        return "https://mp.weixin.qq.com/s/" + sid
    if link:
        return link
    name = article.get("account") or article.get("account_name") or account
    return f"{name}\0{rid or article.get('title', '')}"


def article_keys(item):
    """同一篇文章的首选标识及可用于关联旧记录的原始链接。"""
    key = article_key(item)
    yield key
    for field in ("link", "original_url"):
        url = item.get(field)
        if url and url != key:
            alias = article_key({"link": url})
            if alias != key:
                yield alias


def _available(item):
    return bool(item.get("success") and item.get("path") and Path(item["path"]).exists())


def _index(history):
    index = {}
    for item in history:
        if isinstance(item, dict):
            for key in article_keys(item):
                if key not in index or (item.get("success") and not _available(index[key])):
                    index[key] = item
    return index


def _known(item):
    return bool(item and (_available(item) or item.get("is_permanent")))


def save_list_metadata(articles, account, fakeid):
    """桌面列表同步只补充索引，不把未下载的列表项当成成功下载。"""
    with history_lock:
        history = config.load_json(config.DOWNLOAD_HISTORY_FILE, [])
        seen = set(_index(history))
        added = 0
        for article in articles:
            key = article_key(article, account)
            if not article.get("title") or key in seen:
                continue
            seen.add(key)
            history.append({
                "title": article["title"], "link": article.get("link") or article.get("url", ""),
                "account": account, "account_name": account, "fakeid": fakeid,
                "cover_url": article.get("cover", ""), "digest": article.get("digest", ""),
                "author": article.get("author") or account, "status": "synced",
                "publish_time": article.get("update_time") or article.get("create_time")
                                or article.get("publish_time") or int(time.time()),
            })
            added += 1
        if added:
            config.save_json(config.DOWNLOAD_HISTORY_FILE, history)
        return added


@db.serialize_article_cache
def merge_list_pages(fakeid, account, pages, more):
    """把调度器刚看到的列表写回主缓存；保留历史尾部及后续翻页能力。"""
    if not pages:
        return
    old = db.get_article_list_cache(fakeid, "") or {}
    previous = old.get("articles", [])
    merged = {}
    for row in [*pages, *previous]:
        if not isinstance(row, dict):
            continue
        key = article_key(row, account)
        if key not in merged:
            merged[key] = row.copy()
        else:
            for field in ("cover", "digest", "author", "link", "id", "update_time"):
                if not merged[key].get(field) and row.get(field):
                    merged[key][field] = row[field]
    rows = list(merged.values())
    # 已有缓存可能比这次扫描长，不能用本次扫描的末页状态截断旧缓存。
    fresh_keys = {article_key(row, account) for row in pages}
    overlap = any(article_key(row, account) in fresh_keys for row in previous if isinstance(row, dict))
    can_continue = old.get("buffer_can_continue", False) if overlap else more
    if old and rows == previous and bool(can_continue) == old.get("buffer_can_continue"):
        return
    if not db.save_article_list_cache(
        fakeid, "", articles=rows, account_name=account, buffer_begin=0,
        total=len(rows) + (100 if can_continue else 0),
        buffer_can_continue=bool(can_continue), source="upstream",
    ):
        logger.warning("RSS 文章列表未能写入缓存 [%s]", account)


class ArticleService:
    def __init__(self, settings, history_file, fetch_page, *, legacy_file=None):
        self.settings = settings
        self.history_file = history_file
        self.fetch_page = fetch_page
        self.legacy_file = legacy_file or history_file.with_name("rss_articles.json")
        self._legacy = None
        self._revision = object()
        self._records = {}
        self._history = []

    def _refresh(self):
        # 整批跳过时只解析一次历史；其他任务原子替换文件后重建索引。
        revision = self._revision_on_disk()
        if revision != self._revision:
            self._history = config.load_json(self.history_file, [])
            self._records = _index(self._history)
            self._revision = revision

    def _revision_on_disk(self):
        try:
            stat = self.history_file.stat()
        except FileNotFoundError:
            return None
        return stat.st_ino, stat.st_mtime_ns, stat.st_size

    def _lookup(self, article):
        with history_lock:
            self._refresh()
            return next((self._records[k] for k in article_keys(article) if k in self._records), None)

    def _existing(self, article, *, include_legacy_metadata=False):
        existing = self._lookup(article)
        if existing is not None:
            return existing if _known(existing) else None
        # 旧缓存中只有标题和链接的记录只用于 RSS 翻页；手动下载仍需真实文件。
        if self._legacy is None:
            data = config.load_json(self.legacy_file, {})
            self._legacy = _index(
                dict(row, account=name, success=True)
                for name, rows in (data.items() if isinstance(data, dict) else [])
                if isinstance(rows, list) for row in rows if isinstance(row, dict)
            )
        for key in article_keys(article):
            row = self._legacy.get(key)
            if row and (_available(row) or (include_legacy_metadata and not row.get("path"))):
                return row
        return None

    def _commit(self, entry):
        """下载后重新检查磁盘版本，避免把别的任务刚写入的历史或上传标记覆盖掉。"""
        with history_lock:
            current = self._lookup(entry)
            if current and not entry["success"] and _available(current):
                return
            if current is None:
                current = entry.copy()
                self._history.append(current)
            else:
                if entry.get("link") == current.get("original_url") and current.get("link"):
                    entry["link"] = current["link"]
                current.update(entry)
                current.pop("status", None)
            for key in article_keys(current):
                self._records[key] = current
            try:
                config.save_json(self.history_file, self._history)
            except Exception:
                self._revision = object()  # 下次使用前丢弃未提交的内存状态
                raise
            self._revision = self._revision_on_disk()
            try:
                db.record_history(current)
            except Exception:
                logger.exception("数据库历史同步失败，已保存 JSON")

    def discover(self, fakeid, account, *, page_size=10, limit=None, keyword="",
                 start=0, end=0, incremental=False, on_page=None, cancelled=None, historical=()):
        """遍历唯一文章。RSS 在增量边界停下，日期范围按整页时间判断。"""
        if page_size <= 0 or (limit is not None and limit <= 0):
            return
        seen = set()
        begin = 0
        emitted = 0
        while not incremental or begin < 5 * page_size:
            if cancelled and cancelled():
                return
            page, _, more = self.fetch_page(
                fakeid, begin=begin, count=page_size, keyword=keyword, account_name=account,
                allow_cover_fallback=False, wait_on_rate_limit=True,
            )[:3]
            if on_page:
                on_page(begin, page, more)
            if not page:
                return
            previous_size = len(seen)
            duplicates = 0
            last_known = False
            for article in page:
                if cancelled and cancelled():
                    return
                key = article_key(article, account)
                if key in seen:
                    continue
                seen.add(key)
                timestamp = article.get("update_time") or 0
                if (start or end) and (not timestamp or timestamp < start or (end and timestamp > end)):
                    continue
                if incremental:
                    existing = self._existing(article, include_legacy_metadata=True)
                    last_known = existing is not None and not article_content.needs_repair(existing, self.settings)
                    if key in historical and self._lookup(article) is None:
                        # 启用订阅前已有的链接只进 Feed，不触发历史正文回填。
                        last_known = True
                    if last_known:
                        duplicates += 1
                        continue
                yield dict(article, fakeid=fakeid)
                emitted += 1
                if limit is not None and emitted >= limit:
                    return
            dates = [a["update_time"] for a in page if a.get("update_time")]
            if not more or previous_size == len(seen) or (start and dates and max(dates) < start):
                return
            if incremental and (last_known or duplicates >= 2):
                return
            begin += page_size
            time.sleep(random.uniform(2, 4.5) if incremental else random.uniform(0.5, 0.9))

    def discover_subscription(self, sub):
        """读取增量边界，缓存扫描到的完整列表，返回需要采集正文的文章。"""
        fid, name = sub["fakeid"], sub["nickname"]
        cutoff = max(float(sub.get("enabled_at") or 0), float(sub.get("last_fetch_time") or 0)) or time.time()

        def historical_row(row):
            try:
                return float(row.get("update_time") or row.get("publish_time") or 0) <= cutoff
            except (TypeError, ValueError):
                return True

        historical = {
            article_key(row, name) for row in db.list_cached_articles([fid]).get(fid, [])
            if historical_row(row)
        }
        pages = []
        has_more = True

        def remember(begin, page, more):
            nonlocal has_more
            pages.extend(page)
            has_more = more

        try:
            return list(self.discover(fid, name, incremental=True, on_page=remember, historical=historical))
        finally:
            merge_list_pages(fid, name, pages, has_more)

    def collect(self, article, account, *, skip_existing=True):
        """同一进程内相同链接共享一次下载，网络请求不占用历史锁。"""
        link = normalize_wechat_short_url(article.get("link") or article.get("url") or "")
        if not link:
            return {"title": article.get("title", ""), "success": False, "error": "无链接"}
        keys = {(self.history_file, key) for key in article_keys(article)}
        with history_lock:
            pending = next((_inflight[k] for k in keys if k in _inflight), None)
            if pending is None:
                previous = self._existing(article) if skip_existing else None
                if previous and not article_content.needs_repair(previous, self.settings):
                    return dict(previous, skipped=True)
                future = Future()
                for key in keys:
                    _inflight[key] = future
        if pending is not None:
            return dict(pending.result(), skipped=True)
        try:
            entry = self._download(article, account, link, repair=bool(previous))
            self._commit(entry)
            future.set_result(entry)
            return entry
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with history_lock:
                for key in keys:
                    del _inflight[key]

    def _download(self, article, account, link, *, repair=False):
        dirname = re.sub(r'[\\/*?:"<>|]', "_", str(account or "").strip()).strip(". ") or "unknown"
        directory = Path(self.settings.get("download_dir") or config.OUTPUT_DIR) / dirname
        directory.mkdir(parents=True, exist_ok=True)
        title = article.get("title") or "article"
        rid = article.get("id") or article.get("aid") or article.get("review_id") or ""
        attempts = max(1, int(self.settings.get("max_retries", 3)))
        for attempt in range(1, attempts + 1):
            try:
                prior = self._lookup(article)
                options = {}
                if prior and prior.get("path"):
                    options["previous_dir"] = prior["path"]
                    options["repair"] = repair
                result = downloader.download_single_article(link, directory, title, review_id=rid, **options)
            except Exception as exc:
                result = {"success": False, "error": f"{type(exc).__name__}: {exc}"}
            if result.get("success") or result.get("is_permanent"):
                break
            if attempt < attempts:
                request_profile.sleep_backoff(attempt, base=1.0, cap=8.0)

        success = bool(result.get("success"))
        if account in ("url_download", "unknown", ""):
            account = result.get("source") or account
            if account == "url_download":
                account = "链接下载"
        entry = {
            "link": article_key(article), "review_id": rid,
            "account": account, "author": result.get("author") or article.get("author", ""),
            "title": result.get("title") or title, "time": time.time(),
            "success": success, "is_permanent": bool(result.get("is_permanent")),
            "error": None if success else result.get("error") or "未知错误",
            "path": result.get("path") if success else None,
            "cover_url": result.get("cover_url") or article.get("cover", ""),
            "digest": result.get("digest") or article.get("digest", ""),
            "publish_time": result.get("publish_time") or article.get("update_time") or int(time.time()),
            "has_html": result.get("has_html", success),
            "has_markdown": result.get("has_markdown", False),
            "has_pdf": result.get("has_pdf", False),
        }
        if article.get("fakeid"):
            entry["fakeid"] = article["fakeid"]
        original = config.normalize_wechat_url(article.get("original_url") or link)
        if original != entry["link"]:
            entry["original_url"] = original
        return entry

    def throttle(self):
        delay = max(1.0, self.settings.get("request_delay", 0.8))
        request_profile.sleep_throttled(delay + 0.75, min_delay=1.3)
