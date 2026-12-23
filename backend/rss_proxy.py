"""Signed, subscription-scoped reading links. Only original article HTML is cached."""
from datetime import datetime
import functools
import html
import hmac
import os
import re
import secrets
import threading
from urllib.parse import urlencode, urlsplit

import requests
from bs4 import BeautifulSoup, Comment
from flask import Response, abort, request, send_file

from backend import article_content as cache, config, downloader
from backend.article_content import allowed
from backend import article_image_cache as images, article_renderer

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://mp.weixin.qq.com/",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer"}
_pages = threading.BoundedSemaphore(3)
_streams = threading.BoundedSemaphore(8)
_secret_lock = threading.Lock()


@functools.lru_cache(maxsize=4)
def _secret(folder):
    path = folder / ".rss_signing_key"
    with _secret_lock:
        folder.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            tmp = folder / (".rss_key_" + secrets.token_hex(8))
            try:
                with open(tmp, "xb") as f:
                    os.chmod(tmp, 0o600)
                    f.write(secrets.token_bytes(32))
                try:
                    os.link(tmp, path)
                except FileExistsError:
                    pass
            finally:
                tmp.unlink(missing_ok=True)
        value = path.read_bytes()
        if len(value) != 32:
            raise RuntimeError("RSS 签名密钥损坏")
        return value


def signature(kind, ident, target):
    message = urlencode({"kind": kind, "id": ident, "target": target}).encode()
    return hmac.digest(_secret(config.DATA_DIR), message, "sha256").hex()


def _link(base, kind, ident, target=""):
    params = {"sig": signature(kind, ident, target)}
    if target:
        params["url"] = target
    return f"{base}api/articles/rss/{kind}/{ident}?" + urlencode(params)


def _remote(url):
    if not url:
        return ""
    url = downloader.normalize_url(url.strip())
    if url.startswith("http://"):
        url = "https://" + url[7:]
    return url if allowed(url) else ""


def media_link(base, ident, url):
    url = _remote(url)
    return _link(base, "resource", ident, url) if url else ""


def feed_links(item, base):
    ident = cache.identifier(item["guid"])
    return _link(base, "read", ident), media_link(base, ident, item.get("cover"))


@functools.lru_cache(maxsize=1)
def _index(revision, include_cached, folder):
    from backend import rss_feed
    items = rss_feed.collect_items(include_cached=include_cached)
    return {cache.identifier(i["guid"]): i for i in items}


def _lookup(kind, ident):
    from backend import rss_feed
    target = request.args.get("url", "")
    sig = request.args.get("sig", "")
    if not re.fullmatch("[0-9a-f]{64}", sig) or not hmac.compare_digest(sig, signature(kind, ident, target)):
        abort(403)
    from backend import article_cache_queue as queue
    items = _index(rss_feed._file_mtimes() + (queue.generation,), config.get_settings().get("rss_include_cached", True), config.DATA_DIR)
    item = items.get(ident)
    if not item:
        abort(404)
    return item, target, items.values()


def _open(url, article=False, extra=None):
    if not allowed(url, article):
        abort(400)
    return requests.get(url, timeout=(5, 15), stream=True, allow_redirects=False,
                        headers={**HEADERS, **(extra or {})})


def fetch_page(url):
    with _pages:
        with _open(url, True, {"Accept": "text/html,application/xhtml+xml"}) as response:
            if response.status_code != 200:
                abort(404 if response.status_code == 404 else 502)
            data = bytearray()
            for block in response.iter_content(65536):
                data.extend(block)
                if len(data) > 5 * 1024 * 1024:
                    abort(413)
            return data.decode("utf-8", "replace"), url, ""


TAGS = set("p div section span br hr strong b i em ul ol li h1 h2 h3 h4 h5 h6 table thead tbody tr th td blockquote pre code figure figcaption details summary small sup sub u s a img video audio source".split())


def render_body(raw, item, items, base, ident, *, schedule=True):
    soup = BeautifulSoup(raw, "html.parser")
    body = soup.find(id="js_content")
    if not body or not (body.get_text(strip=True) or body.find(["img", "video", "iframe", "audio", "mpvoice"])):
        body = BeautifulSoup(downloader.try_extract_gallery_article(raw) or "", "html.parser")
    folder = item.get("path")
    mapping = cache.media_index(folder)
    known = {i["link"]: i for i in items} if body.find("a") else {}

    sources = {}

    def source(url, picture=True):
        if not url:
            return ""
        rel = mapping.get(downloader.normalize_url(url), url)
        local = cache.media_file(folder, rel) if rel.startswith("media/") else None
        remote = _remote(url)
        if remote and picture:
            sources[remote] = local
        if local and not (remote and picture):
            return _link(base, "resource", ident, rel)
        return _link(base, "resource", ident, remote) if remote else ""

    source(item.get("cover"))

    article_renderer.inline_rules(soup, body, _open if schedule else None)
    videos = iter(downloader._group_video_urls(downloader._extract_video_urls(raw)))
    for tag in body.find_all(["script", "style", "object", "embed", "template", "form", "noscript"]):
        tag.decompose()
    for text in body.find_all(string=lambda x: isinstance(x, Comment)):
        text.extract()
    for tag in list(body.find_all(True)):
        if tag.parent is None:
            continue
        attrs, tag.attrs = tag.attrs, {}
        src = attrs.get("data-src") or attrs.get("src", "")
        if not src and (attrs.get("data-srcset") or attrs.get("srcset")):
            src = (attrs.get("data-srcset") or attrs["srcset"]).split(",")[0].strip().split(" ")[0]
        if tag.name == "iframe":
            if "video_iframe" not in attrs.get("class", []):
                tag.decompose()
                continue
            tag.name = "video"
            src = downloader._choose_video_url(next(videos, [])) or src
        elif tag.name == "mpvoice":
            tag.name = "audio"
            src = "https://mp.weixin.qq.com/mp/voice?" + urlencode({"voice_id": attrs.get("voice_encode_fileid", "")})
        if "swiper-wrapper" in attrs.get("class", []) or "carousel-track" in attrs.get("class", []):
            tag["data-gallery"] = "auto" if attrs.get("data-autoplay") in ("true", "1") else "manual"
        if tag.name not in TAGS and tag.name not in article_renderer.SVG_TAGS:
            tag.unwrap()
            continue
        if tag.name in ("img", "audio", "video", "source"):
            link = source(src, picture=tag.name == "img")
            if link:
                tag["src"] = link
            elif not tag.find("source"):
                tag.replace_with("（媒体暂不可用）")
                continue
            if tag.name in ("audio", "video"):
                tag["controls"] = ""
                tag["preload"] = "none"
                poster = source(attrs.get("poster") or attrs.get("data-cover"))
                if poster:
                    tag["poster"] = poster
            if tag.name == "img":
                tag["alt"] = attrs.get("alt", "")
                tag["loading"] = "lazy"
        elif tag.name == "a":
            dest = attrs.get("href", "")
            if dest in known:
                tag["href"] = feed_links(known[dest], base)[0]
            elif dest.startswith("https://") and not dest.startswith("https://mp.weixin.qq.com"):
                tag["href"] = dest
                tag["rel"] = "noopener noreferrer"
        article_renderer.layout(tag, attrs, source)
    wrapper = soup.new_tag("div")
    article_renderer.layout(wrapper, body.attrs, source, article_root=True)
    try:
        if schedule:
            images.schedule(ident, sources, _open)
    except OSError:
        # A read-only or full cache volume must not prevent reading.
        pass
    for child in list(body.contents):
        wrapper.append(child.extract())
    return str(wrapper)


def read_article(ident):
    from backend import rss_feed
    item, _, items = _lookup("read", ident)
    if request.method == "HEAD":
        return Response(headers=PRIVATE)
    url = downloader.clean_wechat_article_url(item["link"])
    if url.startswith("http://mp.weixin.qq.com/"):
        url = "https://" + url[7:]
    try:
        raw, _, error = cache.acquire(item["guid"], url, lambda: fetch_page(url),
                                      directory=item.get("path"), reading=True)
    except requests.RequestException:
        return Response("微信正文获取失败，请稍后重试", 502, headers=PRIVATE)
    if not raw:
        return Response(error, 502, headers=PRIVATE)
    base = rss_feed._resolve_base_url(request, config.get_settings())
    content = render_body(raw, item, items, base, ident)
    title = html.escape(item["title"])
    author = html.escape(item.get("author") or item["account"])
    try:
        published = datetime.fromtimestamp(item["published"]).strftime(" · %Y-%m-%d") if item["published"] else ""
    except (OverflowError, ValueError, OSError):
        published = ""
    from backend.runtime import resource_dir
    runtime = (resource_dir() / "frontend/js/rss-reader.js").read_text(encoding="utf8")
    nonce = secrets.token_hex(16)
    page = f"""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>html{{color-scheme:only light}}html,body,article{{background-color:#fff}}
body{{color:#222;max-width:720px;margin:auto;padding:1rem;line-height:1.8;overflow-wrap:anywhere}}
img,video,audio{{max-width:100%;height:auto}}pre{{white-space:pre-wrap}}</style>
<article><h1>{title}</h1><small>{author}{published}</small>{content}</article><script nonce="{nonce}">{runtime}</script></html>"""
    policy = f"script-src 'nonce-{nonce}'; default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"
    return Response(page, headers={**PRIVATE, "Content-Security-Policy": policy})


def _renew_video(item, target):
    """A cached page may contain a playback URL whose signature has expired."""
    url = item["link"]

    def replacement(raw):
        return next((link for link in downloader._extract_video_urls(raw)
                     if link != target and urlsplit(link).path == urlsplit(target).path
                     and allowed(link)), "")

    raw, _ = cache.read(item["guid"])
    newer = replacement(raw)
    if newer:
        return newer
    raw, _, _ = cache.acquire(item["guid"], url, lambda: fetch_page(url), reading=True, refresh=True)
    return replacement(raw)


def resource(ident):
    item, target, _ = _lookup("resource", ident)
    if target.startswith("media/"):
        path = cache.media_file(item.get("path"), target)
        if not path:
            abort(404)
    else:
        path = images.for_reader(ident, target, _open)
        if not path and item.get("path"):
            path = cache.media_file(item["path"], cache.media_index(item["path"]).get(target))
    if path:
        result = send_file(path, conditional=True)
        if result.mimetype.split("/")[0] not in ("image", "audio", "video") or "svg" in result.mimetype:
            result.close()
            abort(415)
        result.headers.update(PRIVATE)
        return result
    extra = {"Accept": "image/*,audio/*,video/*", "Accept-Encoding": "identity"}
    if re.fullmatch(r"bytes=\d*-\d*", request.headers.get("Range", "")):
        extra["Range"] = request.headers["Range"]
    if not _streams.acquire(timeout=5):
        abort(503)
    upstream = None
    try:
        upstream = _open(target, extra=extra)
        if upstream.status_code in (403, 410) and target.startswith("https://mpvideo.qpic.cn/"):
            upstream.close()
            replacement = _renew_video(item, target)
            if replacement:
                upstream = _open(replacement, extra=extra)
        if upstream.status_code not in (200, 206):
            abort(upstream.status_code if upstream.status_code in (404, 416) else 502)
        mime = upstream.headers.get("Content-Type", "").split(";")[0].lower()
        if mime == "application/octet-stream":
            if target.startswith("https://mpvideo.qpic.cn/") and urlsplit(target).path.endswith(".mp4"):
                mime = "video/mp4"
            elif target.startswith("https://mp.weixin.qq.com/mp/voice?"):
                mime = "audio/mpeg"
        if not re.fullmatch("image/(jpeg|png|gif|webp|avif)|(?:video|audio)/[a-z0-9.+-]+", mime):
            abort(415)
        headers = {**PRIVATE, "X-Accel-Buffering": "no"}
        for key in ("Accept-Ranges", "Content-Range", "Content-Length"):
            if key in upstream.headers and not upstream.headers.get("Content-Encoding"):
                headers[key] = upstream.headers[key]

        def chunks():
            yield from upstream.iter_content(65536)

        result = Response(chunks(), upstream.status_code, headers, content_type=mime)
    except BaseException as exc:
        _streams.release()
        if upstream is not None:
            upstream.close()
        if isinstance(exc, requests.RequestException):
            abort(502)
        raise
    result.call_on_close(_streams.release)
    result.call_on_close(upstream.close)
    return result
