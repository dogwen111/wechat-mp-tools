"""跨入口回归测试，全部文章和数据库均使用临时目录。"""
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from backend import articles, config, db, downloader, request_profile, rss_feed, rss_scheduler
from backend.article_service import ArticleService, article_key


LINK = "https://mp.weixin.qq.com/s/abcdefghijklmnop"
ARTICLE = {"title": "同名", "link": LINK, "update_time": 100}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    history = tmp_path / "download_history.json"
    legacy = tmp_path / "rss_articles.json"
    for mod in (config, articles, db, rss_feed):
        monkeypatch.setattr(mod, "DOWNLOAD_HISTORY_FILE", history)
    for mod in (rss_feed, rss_scheduler):
        monkeypatch.setattr(mod, "RSS_ARTICLES_FILE", legacy)
    monkeypatch.setattr(rss_scheduler, "RSS_SUBSCRIPTIONS_FILE", tmp_path / "subs.json")
    monkeypatch.setattr(rss_feed, "ACCOUNTS_FILE", tmp_path / "accounts.json")
    config.save_json(rss_scheduler.RSS_SUBSCRIPTIONS_FILE, [
        {"fakeid": "fake", "nickname": "公众号", "enabled": True}
    ])
    monkeypatch.setattr(config, "APP_SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(db, "ACCOUNTS_FILE", tmp_path / "accounts.json")
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setenv("DB_TYPE", "sqlite")
    monkeypatch.setenv("DB_SQLITE_PATH", str(tmp_path / "test.db"))
    config.save_json(config.APP_SETTINGS_FILE, {
        "download_dir": str(tmp_path), "max_retries": 2, "rss_upload_enabled": False, "rss_auto_download": True, "rss_article_link_mode": "proxy",
    })
    assert db.init_db()
    monkeypatch.setattr(request_profile, "sleep_throttled", lambda *a, **kw: None)
    monkeypatch.setattr(request_profile, "sleep_backoff", lambda *a, **kw: None)
    monkeypatch.setattr(rss_scheduler.time, "sleep", lambda *_: None)
    monkeypatch.setattr(articles, "release_memory", lambda: None)
    monkeypatch.setattr(articles, "_fetch_articles_page", Mock(return_value=([ARTICLE], 1, False)))
    monkeypatch.setattr(articles, "_download_tasks", {
        "task": dict(status="running", results=[], total=1, completed=0, failed=0, scanned=0),
    })
    mock = Mock(return_value={"success": True, "path": str(tmp_path), "source": "公众号"})
    monkeypatch.setattr(downloader, "download_single_article", mock)
    return mock


def service():
    return ArticleService(config.get_settings(), config.DOWNLOAD_HISTORY_FILE, articles._fetch_articles_page)


def rows():
    return json.loads(config.DOWNLOAD_HISTORY_FILE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("rss_first", [False, True])
def test_shared_history_in_both_directions(env, rss_first):
    scheduler = rss_scheduler.RssScheduler()
    sub = scheduler.subscribe("fake", nickname="公众号")
    manual = lambda: articles._do_batch_download("task", [dict(ARTICLE, link=LINK + "?scene=2")], "url_download")
    auto = lambda: scheduler._fetch_for_account(sub)
    for run in ([auto, manual] if rss_first else [manual, auto]):
        run()
    assert env.call_count == 1
    assert len(rows()) == len(rss_feed.collect_items("公众号")) == 1
    assert rows()[0]["link"] == LINK
    assert not rss_scheduler.RSS_ARTICLES_FILE.exists()
    assert scheduler.get_subscription("fake")["last_fetch_count"] == int(rss_first)
    assert articles._download_tasks["task"]["completed"] == 1


def test_concurrent_collection_and_merge(env, tmp_path):
    barrier = threading.Barrier(2)
    def download(*args, **kwargs):
        barrier.wait(timeout=3)
        return {"success": True, "path": str(tmp_path)}
    env.side_effect = download
    other = dict(ARTICLE, link=LINK + "2")
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(service().collect, a, "公众号") for a in (ARTICLE, ARTICLE, other)]
        results = [job.result(timeout=5) for job in jobs]
    assert sum(bool(r.get("skipped")) for r in results) == 1
    assert env.call_count == len(rows()) == 2
    assert {row["link"] for row in rows()} == {LINK, LINK + "2"}


def test_retry_upload_state_and_forced_failure(env, tmp_path):
    article = dict(ARTICLE, original_url="https://mp.weixin.qq.com/s?__biz=b&mid=1&idx=1")
    env.side_effect = [TimeoutError(), {"success": True, "path": str(tmp_path)}]
    svc = service()
    assert svc.collect(article, "公众号")["success"]
    assert svc.collect(dict(ARTICLE, link=article["original_url"]), "公众号")["skipped"]
    assert env.call_count == 2
    config.save_json(config.DOWNLOAD_HISTORY_FILE, [dict(rows()[0], uploaded=True)])
    env.side_effect = None
    env.return_value = {"success": False, "is_permanent": True, "error": "已删除"}
    assert not svc.collect(ARTICLE, "公众号", skip_existing=False)["success"]
    assert rows()[0]["success"] and rows()[0]["uploaded"]
    env.return_value = {"success": True, "path": str(tmp_path)}
    svc.collect(ARTICLE, "公众号", skip_existing=False)
    assert len(rows()) == 1 and rows()[0]["uploaded"]
    with sqlite3.connect(tmp_path / "test.db") as conn:
        assert conn.execute("SELECT link, success FROM download_history").fetchall() == [(LINK, 1)]


def test_transient_permanent_and_missing_files(env, tmp_path):
    svc = service()
    env.return_value = {"success": False, "error": "临时错误"}
    svc.collect(ARTICLE, "公众号")
    assert env.call_count == 2
    env.return_value = {"success": True, "path": str(tmp_path / "missing")}
    svc.collect(ARTICLE, "公众号")
    env.return_value = {"success": False, "is_permanent": True}
    svc.collect(ARTICLE, "公众号")
    assert svc.collect(ARTICLE, "公众号")["skipped"]
    assert env.call_count == 4 and len(rows()) == 1
    assert not rss_feed.collect_items()


def test_upload_does_not_replace_concurrent_history(env, monkeypatch):
    svc = service()
    svc.collect(ARTICLE, "公众号")
    scheduler = rss_scheduler.RssScheduler()
    def upload(history, **kwargs):
        svc.collect(dict(ARTICLE, link=LINK + "2"), "公众号")
        history[0]["uploaded"] = True
        return {"success": True}
    monkeypatch.setattr(scheduler, "_run_upload", upload)
    scheduler.upload_all_pending()
    assert len(rows()) == 2 and rows()[0]["uploaded"] and not rows()[1].get("uploaded")


def test_date_range_latest_and_cancel(env):
    articles._fetch_articles_page.return_value = ([ARTICLE, ARTICLE, dict(ARTICLE, link=LINK + "2", update_time=50)], 3, False)
    task = articles._download_tasks["task"]
    task["total"] = 0
    articles._do_range_download("task", "fake", "公众号", 90, 110, "", 10)
    assert (task["scanned"], task["completed"], env.call_count) == (3, 1, 1)
    task.update(status="running", results=[], completed=0, total=0, scanned=0)
    articles._do_collect_latest("task", [{"fakeid": "fake", "name": "公众号"}])
    assert task["results"][0]["skipped"]
    assert task["completed"] == env.call_count == 2
    task.update(status="cancelling", cancel_requested=True)
    articles._do_batch_download("task", [dict(ARTICLE, link=LINK + "3")], "公众号")
    assert task["status"] == "cancelled" and env.call_count == 2


def test_key_normalizes_review_id_and_tracking_parameters():
    assert article_key({"link": LINK + "?scene=1#fragment"}) == LINK
    assert article_key({"id": "MP_WXS_5_abcdefghijklmnop"}) == LINK
    assert article_key(dict(ARTICLE, link=LINK + "A")) != article_key(dict(ARTICLE, link=LINK + "a"))


def test_recover_legacy_feed_without_rewriting_cache(env, tmp_path):
    old = {"公众号": [dict(ARTICLE, path=str(tmp_path))]}
    config.save_json(rss_scheduler.RSS_ARTICLES_FILE, old)
    svc = service()
    assert svc.collect(ARTICLE, "公众号")["skipped"]
    assert not env.called
    assert list(svc.discover("fake", "公众号", incremental=True)) == []
    svc.collect(ARTICLE, "公众号", skip_existing=False)
    assert len(rss_feed.collect_items()) == 1
    assert config.load_json(rss_scheduler.RSS_ARTICLES_FILE) == old


def test_forced_retry_failure_preserves_existing_files(tmp_path, monkeypatch):
    saved = tmp_path / "同名"
    saved.mkdir()
    content = saved / "content.txt"
    content.write_text("已保存的文章", encoding="utf-8")
    monkeypatch.setattr(downloader, "get_settings", lambda: {})
    monkeypatch.setattr(downloader, "get_proxies_dict", lambda: {})
    monkeypatch.setattr(downloader, "fetch_wechat_article_html", lambda *a, **kw: ("", LINK, "失败"))
    assert not downloader.download_single_article(LINK, tmp_path, "同名")["success"]
    assert content.read_text(encoding="utf-8") == "已保存的文章"


def test_delete_then_recollect_updates_sql_and_feed(env, tmp_path):
    from flask import Flask
    app = Flask(__name__)
    app.register_blueprint(articles.articles_bp)
    folder = tmp_path / "article"
    folder.mkdir()
    env.return_value = {"success": True, "path": str(folder)}
    svc = service()
    svc.collect(ARTICLE, "公众号")
    assert app.test_client().delete("/api/articles/history/0").status_code == 200
    assert not folder.exists() and not rows() and not rss_feed.collect_items()
    with sqlite3.connect(tmp_path / "test.db") as conn:
        assert conn.execute("SELECT count(*) FROM download_history").fetchone()[0] == 0
    folder.mkdir()
    svc.collect(ARTICLE, "公众号")
    assert env.call_count == 2 and len(rows()) == 1


COVER = "https://mmbiz.qpic.cn/mmbiz_jpg/pic/640?wx_fmt=jpeg&wxfrom=5"


@pytest.fixture
def feed_client(env, monkeypatch, request):
    # Existing proxy tests use non-image placeholder bytes. Keep them offline.
    if "image_server" not in request.fixturenames:
        from backend import article_image_cache
        monkeypatch.setattr(article_image_cache, "schedule", lambda *args: None)
    from flask import Flask

    rss_feed.clear_rss_cache()
    monkeypatch.setattr(rss_feed, "article_avatar", lambda *a: pytest.fail("不应访问文章"))
    monkeypatch.setattr(rss_feed, "cache_avatar", lambda *a: pytest.fail("不应缓存封面"))
    app = Flask(__name__)
    app.register_blueprint(articles.articles_bp)
    return app.test_client()


def test_cached_cover_fulltext_and_stable_guid(feed_client, env, tmp_path):
    import xml.etree.ElementTree as ET

    row = dict(ARTICLE, title="列表标题", digest="列表摘要", cover=COVER, author="列表作者")
    assert db.save_article_list_cache("fake", "", articles=[row])
    url = "/api/articles/rss/公众号"
    cached = feed_client.get(url)
    item = ET.fromstring(cached.data).find("channel/item")
    assert item.findtext("title") == "列表标题"
    assert "/rss/read/" in item.findtext("link")
    cover = item.find("enclosure").get("url")
    assert "/rss/resource/" in cover
    media = item.find("{http://search.yahoo.com/mrss/}content")
    assert media.get("medium") == "image" and media.get("url") == cover
    assert item.find("{http://search.yahoo.com/mrss/}thumbnail").get("url") == cover
    from bs4 import BeautifulSoup
    summary = item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
    assert BeautifulSoup(summary, "html.parser").img["src"] == cover
    assert not env.called and not config.DOWNLOAD_HISTORY_FILE.exists()

    local = tmp_path / "公众号" / "同名"
    local.mkdir(parents=True)
    (local / "同名.html").write_text('<div id="js_content"><p>已下载正文</p><img src="body.jpg"></div>', encoding="utf8")
    env.return_value = dict(success=True, title="下载标题", path=str(local),
                            cover_url="https://mmbiz.qpic.cn/body.jpg", digest="正文摘要")
    service().collect(ARTICLE, "公众号")
    full = feed_client.get(url, headers={"If-None-Match": cached.headers["ETag"]})
    assert full.status_code == 200
    full = feed_client.get(url)
    assert "已下载正文" in full.get_data(as_text=True)
    assert "已下载正文" in feed_client.get(item.findtext("link")).get_data(as_text=True)
    entries = ET.fromstring(full.data).findall("channel/item")
    assert len(entries) == 1
    assert entries[0].findtext("guid") == item.findtext("guid")
    assert entries[0].find("enclosure").get("url") == item.find("enclosure").get("url")
    assert entries[0].findtext("link") == item.findtext("link")
    data = feed_client.get(url + "?format=json").json["items"][0]
    assert data["id"] == item.findtext("guid")
    assert data["image"] == item.find("enclosure").get("url") and data["summary"] == "列表摘要"
    assert data["title"] == "列表标题" and data["authors"][0]["name"] == "列表作者"
    assert "阅读微信原文" in data["content_html"]


def test_no_body_or_legacy_cover_fallback(feed_client):
    config.save_json(config.DOWNLOAD_HISTORY_FILE, [
        dict(ARTICLE, account="公众号", success=True, cover_url=COVER, cover=COVER),
    ])
    config.save_json(rss_feed.RSS_ARTICLES_FILE, {"公众号": [dict(ARTICLE, cover=COVER)]})
    db.save_article_list_cache("fake", "", articles=[dict(ARTICLE, cover="")])
    assert b"<enclosure" not in feed_client.get("/api/articles/rss").data
    assert "image" not in feed_client.get("/api/articles/rss?format=json").json["items"][0]


def test_subscription_scope_and_cache_invalidation(feed_client, env):
    config.save_json(rss_scheduler.RSS_SUBSCRIPTIONS_FILE, [
        {"fakeid": "fake", "nickname": "公众号", "enabled": True},
        {"fakeid": "off", "nickname": "停用", "enabled": False},
    ])
    config.save_json(rss_feed.ACCOUNTS_FILE, [
        {"fakeid": "fake", "nickname": "公众号"}, {"fakeid": "other", "nickname": "公众号"},
    ])
    config.save_json(config.DOWNLOAD_HISTORY_FILE, [
        dict(ARTICLE, account="公众号", fakeid="other", success=True, link=LINK + "other"),
        dict(ARTICLE, account="公众号", success=True, link=LINK + "ambiguous"),
        dict(ARTICLE, account="停用", success=True, link=LINK + "off"),
    ])
    config.save_json(rss_feed.RSS_ARTICLES_FILE, {"停用": [ARTICLE]})
    for fid in ("other", "off", "fake"):
        db.save_article_list_cache(fid, "", articles=[dict(ARTICLE, link=LINK + fid)])
    url = "/api/articles/rss?format=json"
    before = feed_client.get(url)
    assert [i["id"] for i in before.json["items"]] == [LINK + "fake"]
    assert not feed_client.get("/api/articles/rss/停用?format=json").json["items"]
    assert feed_client.get(url, headers={"If-None-Match": before.headers["ETag"]}).status_code == 304
    db.save_article_list_cache("fake", "关键词", articles=[
        dict(ARTICLE, link=LINK + "fake"), dict(ARTICLE, link=LINK + "new", update_time=200)
    ])
    changed = feed_client.get(url, headers={"If-None-Match": before.headers["ETag"]})
    assert [i["id"] for i in changed.json["items"]] == [LINK + "new", LINK + "fake"]
    assert feed_client.get(url + "&limit=1&offset=1").json["items"][0]["id"] == LINK + "fake"
    scheduler = rss_scheduler.RssScheduler()
    assert scheduler.unsubscribe("fake")
    assert not feed_client.get(url).json["items"]
    assert not feed_client.get("/api/articles/rss/公众号?format=json").json["items"]
    assert len(rows()) == 3
    scheduler.subscribe("fake", nickname="公众号")
    assert len(feed_client.get(url).json["items"]) == 2
    assert not env.called


def test_include_cached_switch_preserves_downloaded_cover(feed_client):
    db.save_article_list_cache("fake", "", articles=[dict(ARTICLE, cover=COVER), dict(ARTICLE, link=LINK + "2")])
    config.save_json(config.DOWNLOAD_HISTORY_FILE, [dict(ARTICLE, account="公众号", success=True)])
    url = "/api/articles/rss?format=json"
    assert len(feed_client.get(url).json["items"]) == 2
    config.save_json(config.APP_SETTINGS_FILE, {"rss_include_cached": False})
    items = feed_client.get(url).json["items"]
    assert len(items) == 1 and "/rss/resource/" in items[0]["image"]


def test_scheduler_merges_list_without_historical_backfill(env):
    old = dict(ARTICLE, link=LINK + "old", update_time=1)
    db.save_article_list_cache("fake", "", articles=[ARTICLE, old], buffer_can_continue=True)
    scheduler = rss_scheduler.RssScheduler()
    sub = scheduler.subscribe("fake", nickname="公众号")
    new = dict(ARTICLE, link=LINK + "new", cover=COVER, update_time=300)
    articles._fetch_articles_page.return_value = ([new, dict(ARTICLE, cover=COVER)], 2, False)
    scheduler._fetch_for_account(sub)
    assert env.call_count == 1 and env.call_args.args[0] == new["link"]
    cache = db.get_article_list_cache("fake")
    assert cache["buffer_can_continue"]
    assert [r["link"] for r in cache["articles"]] == [new["link"], LINK, old["link"]]
    assert len(rss_feed.collect_items()) == 3
    assert len(rows()) == 1 and rows()[0]["fakeid"] == "fake"
    assert service().collect(ARTICLE, "公众号")["success"]
    assert env.call_count == 2


real_download = downloader.download_single_article
BODY_IMAGE = "https://mmbiz.qpic.cn/mmbiz_png/body/640"
PAGE = f'''<title>正文测试</title><div id="js_content"><p>缓存正文</p>
<script>bad()</script><img data-src="{BODY_IMAGE}" onerror="bad()">
<img src="{COVER.replace('&', '&amp;')}"><audio src="https://mp.weixin.qq.com/mp/voice?voice_id=1"></audio>
<video src="https://mpvideo.qpic.cn/video.mp4"></video></div>'''


def proxy_entry(client):
    db.save_article_list_cache("fake", "", articles=[dict(ARTICLE, cover=COVER)])
    return client.get("/api/articles/rss?format=json").json["items"][0]


def test_proxy_on_demand_shared_download_repair_and_clear(feed_client, monkeypatch):
    from pathlib import Path
    from PIL import Image
    from backend import article_content, rss_proxy

    fetch = Mock(return_value=(PAGE, LINK, ""))
    monkeypatch.setattr(rss_proxy, "fetch_page", fetch)
    entry = proxy_entry(feed_client)
    assert not fetch.called
    assert feed_client.head(entry["url"]).status_code == 200
    assert not fetch.called
    for _ in range(2):
        result = feed_client.get(entry["url"])
        assert result.status_code == 200
        assert "缓存正文" in result.text and "bad()" not in result.text
        assert result.text.count("/rss/resource/") == 4
    fetch.assert_called_once_with(LINK)
    assert not config.DOWNLOAD_HISTORY_FILE.exists()
    assert article_content.manage()["count"] == 1
    assert feed_client.get("/api/articles/content-cache").json["count"] == 1
    assert not list(article_content.root().rglob("*.png"))

    monkeypatch.setattr(downloader, "download_single_article", real_download)
    monkeypatch.setattr(downloader, "fetch_wechat_article_html", lambda *a, **kw: pytest.fail("重复获取正文"))
    monkeypatch.setenv("WX_DOWNLOAD_IMAGE_FILTER", "0")
    config.save_json(config.APP_SETTINGS_FILE, dict(config.get_settings(), auto_save_videos=True))
    requested = []

    def download(url, target, **kw):
        requested.append(url)
        if target.name.startswith("img_"):
            Image.new("RGB", (400, 400), "blue").save(target, format="PNG")
        else:
            target.write_bytes(b"media")
        return target.name

    monkeypatch.setattr(downloader, "download_resource", download)
    svc = service()
    first = svc.collect(ARTICLE, "公众号")
    assert first["success"], first
    assert len(requested) == 4
    assert svc.collect(ARTICLE, "公众号")["skipped"]
    folder = Path(first["path"])
    media = config.load_json(folder / "metadata.json")["media_map"]
    preserved = folder / media[COVER]
    original_stat = preserved.stat()
    (folder / media[BODY_IMAGE]).unlink()
    requested.clear()
    repaired = svc.collect(ARTICLE, "公众号")
    assert repaired["success"] and requested == [BODY_IMAGE]
    assert repaired["path"] == first["path"]
    assert preserved.stat().st_mtime_ns == original_stat.st_mtime_ns
    assert (folder / media[BODY_IMAGE]).is_file()
    assert len(rows()) == 1
    assert feed_client.delete("/api/articles/content-cache").json["count"] == 0
    assert not article_content.present(LINK)
    assert Path(repaired["path"]).is_dir()
    assert "缓存正文" in feed_client.get(entry["url"]).text
    assert fetch.call_count == 1


def test_proxy_signature_scope_and_streaming(feed_client, monkeypatch):
    from backend import rss_proxy
    from unittest.mock import MagicMock

    entry = proxy_entry(feed_client)
    calls = []

    def remote(url, **kwargs):
        calls.append((url, kwargs))
        resp = MagicMock()
        resp.__enter__.return_value = resp
        resp.status_code = 200
        resp.headers = {"Content-Type": "image/jpeg"}
        resp.iter_content.return_value = iter([PAGE.encode() if url == LINK else b"image"])
        return resp

    monkeypatch.setattr(rss_proxy.requests, "get", remote)
    assert feed_client.get(entry["url"] + "x").status_code == 403
    assert feed_client.get(entry["image"] + "x").status_code == 403
    assert not calls
    assert "缓存正文" in feed_client.get(entry["url"]).text
    for _ in range(2):
        with feed_client.get(entry["image"]) as result:
            assert result.data == b"image"
            assert "no-store" in result.headers["Cache-Control"]
    assert [url for url, _ in calls] == [LINK, COVER, COVER]
    for _, options in calls:
        assert "Chrome/" in options["headers"]["User-Agent"]
        assert options["headers"]["Referer"] == "https://mp.weixin.qq.com/"
        assert not options["allow_redirects"]
    assert rss_scheduler.RssScheduler().unsubscribe("fake")
    assert feed_client.get(entry["url"]).status_code == 404
    assert feed_client.get(entry["image"]).status_code == 404
    assert not rss_proxy.allowed("https://mmbiz.qpic.cn.evil.example/a.jpg")
    assert not rss_proxy.allowed("https://127.0.0.1/")


def test_shared_content_concurrent_and_corrupt(env):
    from backend import article_content as cache

    fetch = Mock(return_value=(PAGE, LINK, ""))
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda i: cache.acquire(LINK, LINK, fetch, reading=bool(i % 2)), range(12)))
    assert all(raw == PAGE for raw, _, _ in results)
    assert fetch.call_count == 1
    cache.paths(LINK)[0].write_text("损坏", encoding="utf8")
    assert cache.acquire(LINK, LINK, fetch)[0] == PAGE
    assert fetch.call_count == 2
    cache.manage(clear=True)
    assert not cache.acquire(LINK, LINK, lambda: ("<title>验证</title>", LINK, ""), reading=True)[0]
    assert not cache.present(LINK)


def test_stream_range_refreshes_expired_video_without_caching_media(feed_client, monkeypatch):
    from backend import rss_proxy, article_content
    from bs4 import BeautifulSoup
    from unittest.mock import MagicMock
    entry = proxy_entry(feed_client)
    fresh = PAGE.replace("video.mp4", "video.mp4?expires=999")
    fetch = Mock(side_effect=[(PAGE, LINK, ""), (fresh, LINK, "")])
    monkeypatch.setattr(rss_proxy, "fetch_page", fetch)
    html = feed_client.get(entry["url"]).text
    video = BeautifulSoup(html, "html.parser").video["src"]
    calls = []

    def remote(url, **kwargs):
        calls.append(url)
        assert kwargs["headers"]["Range"] == "bytes=10-12"
        result = MagicMock()
        result.status_code = 206 if "expires" in url else 403
        result.headers = {"Content-Type": "video/mp4", "Content-Range": "bytes 10-12/50"}
        result.iter_content.return_value = iter([b"123"])
        return result

    monkeypatch.setattr(rss_proxy.requests, "get", remote)
    with feed_client.get(video, headers={"Range": "bytes=10-12"}) as result:
        assert result.status_code == 206
        assert result.headers["Content-Range"] == "bytes 10-12/50"
        assert result.data == b"123"
    assert len(calls) == 2
    assert article_content.read(LINK)[0] == fresh
    assert not list(article_content.root().rglob("*.mp4"))


@pytest.fixture
def image_server(monkeypatch):
    from io import BytesIO
    from PIL import Image
    from unittest.mock import MagicMock
    from backend import rss_proxy, article_image_cache as images

    buf = BytesIO()
    Image.new("RGB", (40, 30), "purple").save(buf, format="PNG")
    payload = buf.getvalue()
    calls = []
    failed = set()

    def serve(url, **kw):
        calls.append(url)
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = 503 if url in failed else 200
        response.headers = {"Content-Type": "image/png"}
        response.iter_content.return_value = iter([payload])
        return response

    monkeypatch.setattr(rss_proxy, "_open", serve)
    with ThreadPoolExecutor(max_workers=4) as pool:
        monkeypatch.setattr(images, "_workers", pool)
        yield calls, failed, payload


def wait_images():
    from backend import article_image_cache as images
    from threading import Event
    for _ in range(200):
        if not images._pending:
            return
        Event().wait(.01)
    pytest.fail("后台缓存未结束")


def test_image_server_layout_cache_download_and_cleanup(feed_client, image_server, monkeypatch):
    from pathlib import Path
    from bs4 import BeautifulSoup
    from backend import rss_proxy, article_image_cache as images
    calls, _, payload = image_server
    background = "https://mmbiz.qpic.cn/bg.png"
    poster = "https://mmbiz.qpic.cn/poster.jpg"
    raw = PAGE.replace('<p>缓存正文</p>', f'''<section style="display:flex;padding:15px;background-image:url({background});position:fixed">
        <img data-ratio="0.5" data-w="600" data-src="{BODY_IMAGE}" style="width:45%">
        <svg viewBox="0 0 12 12"><path d="M1 1" onload="bad()"/></svg></section>''').replace('<video ', f'<video poster="{poster}" ')
    fetch = Mock(return_value=(raw, LINK, ""))
    monkeypatch.setattr(rss_proxy, "fetch_page", fetch)
    entry = proxy_entry(feed_client)
    assert not calls and not fetch.called
    with feed_client.get(entry["image"]) as response:
        assert response.data == payload
    assert images.manage()["images"] == 0
    calls.clear()
    body = BeautifulSoup(feed_client.get(entry["url"]).text, "html.parser")
    assert "display:flex" in body.section["style"] and "position:fixed" not in body.section["style"]
    assert "/rss/resource/" in body.section["style"] and body.svg.path["d"] == "M1 1"
    assert body.img["height"] == "300" and "width:45%" in body.img["style"]
    assert "onload" not in body.svg.path.attrs
    with feed_client.get(body.img["src"]) as response:
        assert response.data == payload
    wait_images()
    assert sorted(calls) == sorted([COVER, BODY_IMAGE, background, poster])
    assert images.progress(LINK, True) == {"state": "complete", "saved": 4, "total": 4}
    calls.clear()
    with feed_client.get(entry["image"]) as response:
        assert response.data == payload and response.mimetype == "image/png"
    assert feed_client.get(entry["url"]).status_code == 200
    assert not calls and fetch.call_count == 1
    monkeypatch.setattr(downloader, "download_single_article", real_download)
    monkeypatch.setenv("WX_DOWNLOAD_IMAGE_FILTER", "0")
    monkeypatch.setattr(downloader, "download_resource", lambda *a, **kw: pytest.fail("重复请求已有图片"))
    monkeypatch.setattr(downloader, "fetch_wechat_article_html", lambda *a, **kw: pytest.fail("重复请求正文"))
    result = service().collect(ARTICLE, "公众号")
    assert result["success"]
    folder = Path(result["path"])
    saved = config.load_json(folder / "metadata.json")["media_map"][BODY_IMAGE]
    stats = feed_client.delete("/api/articles/content-cache?scope=images").json
    assert stats["count"] == 1 and stats["images"] == 0
    assert (folder / saved).read_bytes() == payload
    assert feed_client.delete("/api/articles/content-cache").json["count"] == 0
    assert (folder / saved).read_bytes() == payload


def test_image_server_partial_retry_and_dedup(feed_client, image_server, monkeypatch):
    from backend import rss_proxy, article_image_cache as images
    calls, failed, _ = image_server
    monkeypatch.setattr(rss_proxy, "fetch_page", lambda url: (PAGE, url, ""))
    entry = proxy_entry(feed_client)
    failed.add(BODY_IMAGE)
    feed_client.get(entry["url"])
    wait_images()
    assert calls.count(BODY_IMAGE) == 3
    assert images.progress(LINK, True)["state"] == "partial"
    failed.clear()
    calls.clear()
    feed_client.get(entry["url"])
    wait_images()
    assert calls == [BODY_IMAGE]
    db.save_article_list_cache("fake", "", articles=[dict(ARTICLE, link=LINK + "new", cover=COVER)])
    feed_client.get(feed_client.get("/api/articles/rss?format=json").json["items"][0]["url"])
    wait_images()
    assert calls == [BODY_IMAGE]
    assert images.manage()["images"] == 2 and images.manage()["complete"] == 2


@pytest.mark.parametrize("root_style, expected_display", [
    ("opacity:0", "block"),
    ("opacity:0.0;visibility:hidden;display:None;height:0px;overflow:hidden", "block"),
    ("display:flex;height:120px", "flex"),
])
def test_rss_root_visible_without_wechat_scripts(feed_client, monkeypatch, root_style, expected_display):
    from bs4 import BeautifulSoup
    from backend import rss_proxy

    images = "".join(f'<img data-src="{BODY_IMAGE}?index={i}" style="width:80%">' for i in range(5))
    raw = (f'<div id="js_content" style="{root_style};color:#333;padding:12px;background:#111">'
           f'<section style="opacity:0.6;background-color:#fed">{images}</section><p style="display:none">隐藏</p></div>')
    fetch = Mock(return_value=(raw, LINK, ""))
    monkeypatch.setattr(rss_proxy, "fetch_page", fetch)
    entry = proxy_entry(feed_client)
    for _ in range(2):  # 首次获取和读取原始 HTML 缓存都要恢复可见性
        page = BeautifulSoup(feed_client.get(entry["url"]).text, "html.parser")
        root = page.select_one("article > div")
        styles = dict(pair.split(":", 1) for pair in root["style"].split(";"))
        assert styles["opacity"] == "1"
        assert styles["visibility"] == "visible"
        assert styles["display"] == expected_display
        assert styles.get("height") == ("120px" if expected_display == "flex" else None)
        assert "overflow" not in styles
        assert styles["color"] == "#333" and styles["padding"] == "12px"
        assert "html,body,article{background-color:#fff}" in page.style.string
        assert styles["background-color"] == "#fff"
        assert root.section["style"] == "opacity:0.6;background-color:#fed"
        assert root.p["style"] == "display:none"
        assert len(root.select('img[src*="/rss/resource/"][style*="width:80%"]')) == 5
    fetch.assert_called_once_with(LINK)


@pytest.fixture
def auto_queue(feed_client, monkeypatch):
    from backend import article_cache_queue as queue
    for field, value in (("_jobs", {}), ("_items", {}), ("_revision", None), ("_worker", None)):
        monkeypatch.setattr(queue, field, value)
    config.save_json(config.APP_SETTINGS_FILE, {"rss_auto_cache_scope": "all"})
    db.save_article_list_cache("fake", "", articles=[dict(ARTICLE, cover=COVER)])
    queue.scan()
    return queue


def test_auto_publish_full_content_and_original_footer(auto_queue, feed_client, monkeypatch, image_server):
    import xml.etree.ElementTree as ET
    from backend import rss_proxy
    from bs4 import BeautifulSoup
    raw = PAGE.replace('<p>缓存正文', '<style>.track{overflow-x:auto;display:flex}</style><p class="track">缓存正文')
    fetch = Mock(return_value=(raw, LINK, ""))
    monkeypatch.setattr(rss_proxy, "fetch_page", fetch)
    url = "/api/articles/rss"
    before = feed_client.get(url)
    assert not ET.fromstring(before.data).findall("channel/item") and not fetch.called
    assert auto_queue.process(threading.Event())
    assert auto_queue.stats()["done"] == 1
    assert not config.DOWNLOAD_HISTORY_FILE.exists()
    response = feed_client.get(url, headers={"If-None-Match": before.headers["ETag"]})
    assert response.status_code == 200
    item = ET.fromstring(response.data).find("channel/item")
    assert item.findtext("link") == LINK
    body = BeautifulSoup(item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded"), "html.parser")
    assert "缓存正文" in body.text and not body.script
    assert "overflow-x:auto" in body.p["style"]
    assert [a["href"] for a in body.select("a")] == [LINK]
    assert len(body.select("img")) == 2
    data = feed_client.get(url+"?format=json").json["items"][0]
    assert data["url"] == LINK and "缓存正文" in data["content_html"]
    assert "缓存正文" not in feed_client.get(url+"?full=0").text
    sub = rss_scheduler.rss_scheduler.get_subscription("fake")
    config.save_json(rss_scheduler.RSS_SUBSCRIPTIONS_FILE,
                     [dict(sub, article_link_mode="proxy", content_output="summary")])
    changed = feed_client.get(url+"?format=json").json["items"][0]
    assert "/rss/read/" in changed["url"] and changed["id"] == data["id"]
    assert "缓存正文" not in changed["content_html"] and LINK in changed["content_html"]
    fetch.assert_called_once()


def test_queue_latest_failed_retry_timeout_and_unsubscribe(auto_queue, feed_client, monkeypatch):
    from backend import rss_proxy
    config.save_json(config.APP_SETTINGS_FILE, {"rss_auto_cache_scope": "latest", "rss_auto_cache_limit": 1})
    db.save_article_list_cache("fake", "", articles=[ARTICLE, dict(ARTICLE, link=LINK+"2", update_time=200)])
    auto_queue.scan()
    assert list(auto_queue._jobs) == [LINK+"2"]
    auto_queue._jobs[LINK+"2"]["since"] -= 181
    assert len(feed_client.get("/api/articles/rss?format=json").json["items"]) == 2
    monkeypatch.setattr(rss_proxy, "fetch_page", lambda url: ("", url, "失败"))
    for _ in range(3):
        auto_queue.process(threading.Event())
    assert auto_queue.stats()["failed"] == 1
    assert feed_client.post("/api/articles/content-cache/jobs",json={"action":"retry"}).json["waiting"] == 1
    rss_scheduler.rss_scheduler.unsubscribe("fake")
    auto_queue.scan()
    assert not auto_queue._jobs


def test_new_scope_no_formal_download_and_manual_backfill(auto_queue, feed_client, monkeypatch, env):
    from backend import rss_proxy
    config.save_json(config.APP_SETTINGS_FILE, {})
    config.save_json(rss_scheduler.RSS_SUBSCRIPTIONS_FILE, [
        dict(fakeid="fake", nickname="公众号", enabled=True, enabled_at=150)
    ])
    rows = [dict(ARTICLE, link=LINK+"2", update_time=200), ARTICLE]
    articles._fetch_articles_page.return_value = (rows, 2, False)
    scheduler = rss_scheduler.RssScheduler()
    scheduler._fetch_for_account(scheduler.get_subscription("fake"))
    assert not env.called
    auto_queue.scan()
    assert list(auto_queue._jobs) == [LINK+"2"]
    assert feed_client.post("/api/articles/content-cache/jobs", json={"action":"all","fakeid":"fake"}).json["waiting"] == 2
    assert not config.load_json(config.DOWNLOAD_HISTORY_FILE, [])
