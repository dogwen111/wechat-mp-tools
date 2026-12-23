"""Shared original pages. A cache hit never counts as a completed download."""
from contextlib import nullcontext
import hashlib
import html
import json
import logging
import os
import re
from urllib.parse import urlsplit
from pathlib import Path
import tempfile
import threading
import time

from bs4 import BeautifulSoup

from backend import config

log = logging.getLogger(__name__)
_locks = [threading.Lock() for _ in range(128)]
_files = threading.RLock()


MEDIA_HOSTS = {"mmbiz.qpic.cn", "mmbiz.qlogo.cn", "mmbiz.qpic.com", "wx.qlogo.cn",
               "mpvideo.qpic.cn", "mpvideo.weixin.qq.com", "res.wx.qq.com",
               "wxsnsdy.wxs.qq.com", "wxsnsdythumb.wxs.qq.com"}


def allowed(url, article=False):
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc != parts.hostname or "\\" in url:
            return False
        if article:
            return parts.hostname == "mp.weixin.qq.com" and bool(
                parts.path == "/s" or re.fullmatch(r"/s/[\w~-]+", parts.path))
        if parts.hostname == "mp.weixin.qq.com":
            return parts.path in ("/mp/voice",)
        return parts.hostname in MEDIA_HOSTS
    except ValueError:
        return False


def root():
    return config.DATA_DIR / "article_content_cache"


def identifier(key):
    return hashlib.sha256(key.encode()).hexdigest()


def paths(key):
    name = identifier(key)
    page = root() / name[:2] / (name + ".html")
    return page, page.with_suffix(".json")


def present(key):
    page, meta = paths(key)
    try:
        size = page.stat().st_size
        info = config.load_json(meta, {})
        return isinstance(info, dict) and info.get("key") == key and size == info.get("size")
    except OSError:
        return False


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def manage(clear=False):
    count = size = 0
    with _files:
        for p in root().glob("[0-9a-f][0-9a-f]/*"):
            if p.parent.is_symlink() or p.suffix not in (".html", ".json") or not p.is_file():
                continue
            if clear:
                p.unlink(missing_ok=True)
            else:
                count += int(p.suffix == ".html")
                size += p.stat().st_size
        for sheet in (root() / "styles").glob("*.css"):
            if clear:
                sheet.unlink(missing_ok=True)
            else:
                size += sheet.stat().st_size
    return {"count": count, "bytes": size}


def valid(raw):
    if not raw:
        return False
    soup = BeautifulSoup(raw, "html.parser")
    if soup.find(id="js_verify") or (soup.title and soup.title.get_text(strip=True) in
            {"环境异常", "系统出错", "安全验证", "微信公众平台验证"}):
        return False
    body = soup.find(id="js_content")
    if body and (body.get_text(strip=True) or body.find(["img", "video", "audio", "iframe", "mpvoice"])):
        return True
    if "picture_page_info_list" in raw:
        from backend.downloader import try_extract_gallery_article
        return bool(try_extract_gallery_article(raw))
    return False


def read(key):
    page, meta = paths(key)
    try:
        info = json.loads(meta.read_bytes())
        data = page.read_bytes()
        if info["key"] == key and info["sha256"] == hashlib.sha256(data).hexdigest():
            return data.decode(), info["url"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "", ""


def saved_page(directory, offline=False):
    if not directory:
        return ""
    folder = Path(directory)
    for file in folder.glob("*.html"):
        if file.name.endswith("_raw.html") == offline or file.is_symlink():
            continue
        try:
            raw = file.read_text(encoding="utf8")
            if valid(raw):
                return raw
        except (OSError, ValueError):
            continue
    return ""


def acquire(key, url, fetch, *, directory=None, reading=False, refresh=False):
    """fetch returns (html, final_url, error), as does the existing downloader."""
    with (_locks[int(identifier(key)[:4], 16) % len(_locks)] if fetch is not None else nullcontext()):
        if not refresh:
            # Exported *_raw.html is a wrapper around the extracted body. Prefer
            # the original network response when available (it has video metadata).
            raw, final = read(key)
            if raw:
                return raw, final, ""
            original = saved_page(directory)
            if original:
                return original, url, ""
            if directory:
                original_body = config.load_json(Path(directory) / "data.json", {}).get("content")
                if original_body:
                    from backend.downloader import _wrap_article_html
                    title = config.load_json(Path(directory) / "metadata.json", {}).get("title", "")
                    wrapper = _wrap_article_html(html.escape(title), original_body)
                    if valid(wrapper):
                        return wrapper, url, ""
            local = saved_page(directory, offline=True)
            if local:
                if reading:
                    return local, url, ""
                # Localized HTML is only sufficient when all needed references
                # are still recoverable.
                mapping = media_index(directory)
                for remote, relative in mapping.items():
                    local = local.replace('"' + relative + '"', '"' + remote.replace('"', '%22') + '"')
                if '="media/' not in local and not config.load_json(Path(directory) / "metadata.json", {}).get("leftover_urls"):
                    return local, url, ""
        if fetch is None:
            return "", url, ""
        raw, final, error = fetch()
        if valid(raw):
            data = raw.encode()
            page, meta = paths(key)
            info = {"key": key, "url": url, "cached_at": time.time(),
                    "source": "rss_read" if reading else "download",
                    "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            try:
                with _files:
                    atomic_write(page, data)
                    atomic_write(meta, json.dumps(info, ensure_ascii=False).encode())
                    from backend.article_cache_queue import changed
                    changed()
            except OSError:
                log.warning("正文缓存写入失败", exc_info=True)
        elif reading:
            return "", url, "微信未返回有效正文"
        return raw, final, error


def media_index(directory):
    if not directory:
        return {}
    folder = Path(directory)
    meta = config.load_json(folder / "metadata.json", {})
    mapping = meta.get("media_map", {})
    # Older exports may have only an original and a localized HTML document.
    if "media_map" not in meta:
        local = saved_page(folder, offline=True)
        if local:
            raw = saved_page(folder) or config.load_json(folder / "data.json", {}).get("content", "")
            if raw:
                from backend.content_filter import filter_article_html
                from backend.downloader import normalize_url
                original = BeautifulSoup(filter_article_html(raw), "html.parser")
                localized = BeautifulSoup(local, "html.parser")
                for tag in ("img", "video", "audio", "source"):
                    a = original.find_all(tag)
                    b = localized.find_all(tag)
                    if len(a) == len(b):
                        for src, dst in zip(a, b):
                            remote = src.get("data-src") or src.get("src")
                            if remote and dst.get("src", "").startswith("media/"):
                                mapping[normalize_url(remote)] = dst["src"]
    return mapping


def media_file(directory, relative):
    if not directory or not relative:
        return None
    try:
        folder = Path(directory).resolve()
        path = (folder / relative).resolve()
        if (path.is_relative_to(folder / "media") and path.is_file()
                and path.stat().st_size > 0):
            return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def needs_repair(entry, settings):
    if not entry or not entry.get("path"):
        return False
    folder = Path(entry["path"])
    meta = config.load_json(folder / "metadata.json", {})
    if not meta:
        return False
    if settings.get("auto_save_images", True) and meta.get("requested_images") is False:
        return True
    if settings.get("auto_save_videos") and meta.get("requested_videos") is False:
        return True
    for option, field, default in (("save_html", "html_file", True),
                                   ("save_markdown", "markdown_file", True),
                                   ("save_pdf", "pdf_file", False),
                                   ("save_raw_html", "raw_html_file", False),
                                   ("save_text", "clean_text_file", False)):
        if settings.get(option, default) and not (folder / meta.get(field, "")).is_file():
            return True
    if settings.get("auto_save_images", True) and meta.get("images", {}).get("failed"):
        return True
    if settings.get("auto_save_videos") and meta.get("videos_failed"):
        return True
    for rel in set(media_index(folder).values()):
        is_video = rel.startswith(("media/video_", "media/audio_")) and not rel.startswith("media/video_cover")
        if not (settings.get("auto_save_videos") if is_video else settings.get("auto_save_images", True)):
            continue
        file = media_file(folder, rel)
        if not file:
            return True
        try:
            if rel in meta.get("media_sizes", {}) and file.stat().st_size != meta["media_sizes"][rel]:
                return True
        except OSError:
            return True
    return False
