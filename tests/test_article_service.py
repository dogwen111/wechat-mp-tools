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
        "download_dir": str(tmp_path), "max_retries": 2, "rss_upload_enabled": False,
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
