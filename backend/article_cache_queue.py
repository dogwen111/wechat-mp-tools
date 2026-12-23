"""Persistent single-consumer queue. Feed requests only inspect local state."""
import logging
import random
import threading
import time

from backend import article_content as cache, article_image_cache as images, config

log = logging.getLogger(__name__)
_lock = threading.RLock()
_worker = None
_revision = None
_started = time.time()
_jobs = {}
_items = {}
generation = 0


def policy(settings, sub):
    return {k: sub.get(k) if sub.get(k) is not None else settings.get("rss_" + k, default)
            for k, default in (("auto_cache_scope", "new"), ("auto_cache_limit", 50),
                               ("content_output", "full"), ("article_link_mode", "original"),
                               ("auto_download", False))}


def changed():
    global generation
    generation = time.time_ns()


def _save():
    config.save_json(config.DATA_DIR / "rss_cache_jobs.json", _jobs)
    changed()


def scan(action="", account=""):
    from backend import rss_feed
    global _revision, _items
    with _lock:
        settings = config.get_settings()
        revision = (rss_feed._file_mtimes(), tuple(policy(settings, {}).values()))
        if not action and revision == _revision:
            return
        subs = rss_feed.subscription_index()
        rows = rss_feed.collect_items(include_cached=True)
        _items = {r["guid"]: r for r in rows}
        now = time.time()
        dirty = False
        counts = {}
        for key, item in _items.items():
            fid = item["fakeid"]
            sub = subs.get(fid)
            if not sub:
                continue
            fid = sub["fakeid"]
            counts[fid] = counts.get(fid, 0) + 1
            opts = policy(settings, sub)
            scope = opts["auto_cache_scope"]
            job = _jobs.get(key)
            force = action and (not account or account == fid)
            if force and (action == "all" or (job and job["state"] == "failed")):
                if images.progress(key, cache.present(key))["state"] != "complete":
                    _jobs[key] = dict(state="waiting", since=0, tries=0, manual=True)
                    dirty = True
                continue
            eligible = (scope == "all" or
                        (scope == "latest" and counts[fid] <= int(opts["auto_cache_limit"])) or
                        (scope == "new" and item["published"] >= float(sub.get("enabled_at") or _started)))
            if not job and eligible:
                complete = cache.present(key) and images.progress(key, True)["state"] == "complete"
                _jobs[key] = dict(state="done" if complete else "waiting", since=now, tries=0)
                dirty = True
            elif job and not eligible and not job.get("manual") and job["state"] == "waiting":
                del _jobs[key]
                dirty = True
        for key in list(_jobs):
            if key not in _items:
                del _jobs[key]
                dirty = True
        if dirty:
            _save()
        _revision = revision


def visible(item):
    job = _jobs.get(item["guid"])
    return not job or job["state"] != "waiting" or time.time() >= job["since"] + 180


def stats():
    with _lock:
        return {state: sum(j["state"] == state for j in _jobs.values())
                for state in ("waiting", "failed", "done")}


def process(stop):
    from backend import rss_proxy, downloader
    with _lock:
        key = next((k for k in _items if _jobs.get(k, {}).get("state") == "waiting"), None)
        if not key:
            return False
        item, job = _items[key], _jobs[key]
    state = "failed"
    try:
        url = downloader.clean_wechat_article_url(item["link"])
        if url.startswith("http://mp.weixin.qq.com/"):
            url = "https://" + url[7:]
        raw, _, error = cache.acquire(key, url, lambda: rss_proxy.fetch_page(url),
                                     directory=item.get("path"), reading=True)
        if not raw or not (cache.present(key) or item.get("path")):
            raise ValueError(error)
        rss_proxy.render_body(raw, item, [], "/", cache.identifier(key))
        while images.progress(key, True)["state"] == "loading":
            if stop.wait(.3):
                return False
        if images.progress(key, True)["state"] == "complete":
            state = "done"
    except Exception as exc:
        log.warning("文章缓存失败 %s: %s", cache.identifier(key)[:10], type(exc).__name__)
    with _lock:
        if _jobs.get(key) is job:
            job["tries"] += 1
            if state == "done" or job["tries"] >= 3:
                job["state"] = state
            _save()
    return True


def start(stop):
    global _worker, _jobs, _revision
    if _worker and _worker.is_alive():
        return
    global _started
    baseline = config.DATA_DIR / "rss_cache_start.json"
    _started = config.load_json(baseline, {}).get("since", time.time())
    if not baseline.exists():
        config.save_json(baseline, {"since": _started})
    _jobs = config.load_json(config.DATA_DIR / "rss_cache_jobs.json", {})
    _revision = None

    def run():
        while not stop.is_set():
            try:
                scan()
                busy = process(stop)
            except Exception:
                log.exception("读取缓存任务失败")
                busy = False
            stop.wait(random.uniform(3, 8) if busy else 2)

    _worker = threading.Thread(target=run, daemon=True, name="rss-content")
    _worker.start()


def sync():
    if _worker and _worker.is_alive():
        scan()
