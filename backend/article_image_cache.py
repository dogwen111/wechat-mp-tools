"""Images are indexed only after a reader opens an article. Media streams never enter here."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import logging
import shutil
import threading

from PIL import Image
import requests

from backend import article_content as content, config

log = logging.getLogger(__name__)
IMAGE_LIMIT = 20 * 1024 * 1024
ARTICLE_LIMIT = 200 * 1024 * 1024
_formats = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif", "AVIF": ".avif"}
_workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="rss-image")
_slots = threading.BoundedSemaphore(4)
_lock = threading.RLock()
_pending = set()
_generation = 0
_url_locks = [threading.Lock() for _ in range(127)]


def root():
    return content.root() / "images"


def _index(ident):
    return root() / "articles" / (ident + ".json")


def _digest(url):
    return content.identifier(url)


def _path(url):
    key = _digest(url)
    return root() / key[:2] / key


def _existing(url):
    stem = _path(url)
    for ext in _formats.values():
        path = stem.with_suffix(ext)
        try:
            if path.is_file() and path.stat().st_size:
                return path
        except OSError:
            continue
    return None


def _validate(data):
    with Image.open(BytesIO(data)) as image:
        ext = _formats.get(image.format)
        if not ext:
            return None
        info = {"width": image.width, "height": image.height, "size": len(data), "ext": ext}
        image.verify()
    return info


def _download(url, opener):
    for attempt in range(3):
        try:
            with opener(url, extra={"Accept": "image/*", "Accept-Encoding": "identity"}) as response:
                if response.status_code >= 500:
                    continue
                if response.status_code != 200 or not response.headers.get("Content-Type", "").lower().startswith("image/"):
                    return None
                if int(response.headers.get("Content-Length") or 0) > IMAGE_LIMIT:
                    return None
                data = bytearray()
                for chunk in response.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > IMAGE_LIMIT:
                        return None
                return data
        except (requests.RequestException, OSError, ValueError):
            if attempt == 2:
                return None


def _recorded(url, info):
    if not info or info.get("ext") not in _formats.values():
        return None
    path = _path(url).with_suffix(info["ext"])
    try:
        if path.stat().st_size == info["size"]:
            return path
    except OSError:
        pass
    return None


def _ensure(ident, url, opener, epoch, local=None):
    with _url_locks[int(_digest(url)[:4], 16) % len(_url_locks)]:
        with _lock:
            if epoch != _generation:
                return None
            records = config.load_json(_index(ident), {})
            if url not in records:
                return None
            hit = _recorded(url, records[url])
            if hit:
                return hit
            existing = _existing(url)
        try:
            info = None
            for source in (existing, local):
                if not source:
                    continue
                try:
                    if source.stat().st_size <= IMAGE_LIMIT:
                        data = source.read_bytes()
                        info = _validate(data)
                        if info:
                            break
                except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                    pass
                if source == existing:
                    existing = None
            if not info:
                with _slots:
                    data = _download(url, opener)
                info = _validate(data) if data else None
            if not info:
                return None
            with _lock:
                if epoch != _generation:
                    return None
                records = config.load_json(_index(ident), {})
                if url not in records:
                    return None
                used = sum(v["size"] for k, v in records.items() if v and k != url)
                if used + len(data) > ARTICLE_LIMIT:
                    return None
                path = _path(url).with_suffix(info["ext"])
                if not existing:
                    content.atomic_write(path, data)
                records[url] = info
                config.save_json(_index(ident), records)
                return path
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            return None


def _background(job, opener, local):
    epoch, ident, url = job
    try:
        _ensure(ident, url, opener, epoch, local)
    except Exception:
        log.warning("图片缓存失败", exc_info=True)
    finally:
        with _lock:
            _pending.discard(job)


def schedule(ident, sources, opener):
    """sources maps each original image URL to an optional formal download."""
    with _lock:
        path = _index(ident)
        old = config.load_json(path, {})
        records = {url: old.get(url) for url in sources if content.allowed(url)}
        if records != old or not path.exists():
            config.save_json(path, records)
        for url, info in records.items():
            job = (_generation, ident, url)
            if job not in _pending and not _recorded(url, info):
                _pending.add(job)
                _workers.submit(_background, job, opener, sources[url])


def for_reader(ident, url, opener):
    # No manifest means that the feed cover was requested before opening the article.
    if not _index(ident).is_file():
        return None
    return _ensure(ident, url, opener, _generation)


def copy_to(url, target):
    """A formal export owns its files independently of cache cleanup."""
    if url.startswith("http://"):
        url = "https://" + url[7:]
    with _url_locks[int(_digest(url)[:4], 16) % len(_url_locks)]:
        try:
            path = _existing(url)
            if path:
                with Image.open(path) as img:
                    img.verify()
                dest = target.with_suffix(path.suffix)
                shutil.copyfile(path, dest)
                return dest.name
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            pass
    return None


def progress(key, has_body):
    ident = content.identifier(key)
    path = _index(ident)
    if not path.is_file():
        return {"state": "partial" if has_body else "none", "saved": 0, "total": 0}
    records = config.load_json(path, {})
    saved = sum(bool(_recorded(k, v)) for k, v in records.items())
    with _lock:
        active = any((_generation, ident, u) in _pending for u in records)
    state = "complete" if saved == len(records) else "loading" if active else "partial"
    return {"state": state, "saved": saved, "total": len(records)}


def manage(clear=False):
    global _generation
    with _lock:
        if clear:
            _generation += 1
            if root().exists():
                shutil.rmtree(root())
        count = size = complete = partial = 0
        for path in root().glob("[a-f0-9][a-f0-9]/*"):
            if path.suffix in _formats.values():
                count += 1
                size += path.stat().st_size
        indexed = set()
        for index in (root() / "articles").glob("*.json"):
            indexed.add(index.stem)
            records = config.load_json(index, {})
            if all(_recorded(k, v) for k, v in records.items()):
                complete += 1
            else:
                partial += 1
        partial += sum(p.stem not in indexed for p in content.root().glob("[a-f0-9][a-f0-9]/*.html"))
        return {"images": count, "image_bytes": size, "complete": complete, "partial": partial}
