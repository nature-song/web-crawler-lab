import csv
from pathlib import Path

import pytest

from crawler.config import CrawlConfig
from crawler.models import Page
from crawler.storage import Storage


@pytest.fixture
def store(tmp_path):
    storage = Storage(tmp_path / "test.db")
    yield storage
    storage.close()


def make_page(url="http://a.com/1", **overrides) -> Page:
    data = {
        "url": url,
        "title": "测试标题",
        "authors": "张三",
        "abstract": "这是摘要",
        "keywords": "关键词",
        "publish_date": "2025-03-14",
        "site": "a.com",
        "content_type": "text/html",
        "http_status": 200,
        "depth": 1,
        "parent_url": "http://a.com/",
        "fetched_at": "2025-11-25 10:00:00",
        "elapsed_ms": 120,
        "ok": True,
        "error": "",
    }
    data.update(overrides)
    return Page(**data)


def test_save_and_count(store):
    assert store.save(make_page()) is True
    assert store.count() == 1


def test_duplicate_url_is_ignored(store):
    store.save(make_page())
    assert store.save(make_page()) is False
    assert store.count() == 1


def test_fields_round_trip(store):
    store.save(make_page())
    row = store.query()[0]
    assert row["title"] == "测试标题"
    assert row["authors"] == "张三"
    assert row["publish_date"] == "2025-03-14"
    assert row["site"] == "a.com"
    assert row["elapsed_ms"] == 120


def test_failed_page_keeps_ok_zero(store):
    store.save(make_page(url="http://a.com/bad", ok=False, error="解析失败"))
    assert store.query()[0]["ok"] == 0


def test_save_pdf(store):
    assert store.save_pdf("http://a.com/a.pdf", found_on="http://a.com/", anchor="论文") is True
    assert store.save_pdf("http://a.com/a.pdf") is False
    assert store.count_pdf() == 1


def test_save_many(store):
    pages = [make_page(url=f"http://a.com/{i}") for i in range(25)]
    assert store.save_many(pages) == 25
    assert store.count() == 25


def test_query_filters(store):
    store.save(make_page(url="http://a.com/1", title="毕业论文开题"))
    store.save(make_page(url="http://b.com/2", site="b.com", title="别的站点"))
    store.save(make_page(url="http://a.com/3", ok=False))

    assert len(store.query()) == 3
    assert len(store.query(site="a.com")) == 2
    assert len(store.query(ok_only=True)) == 2
    assert len(store.query(keyword="毕业论文")) == 1
    assert len(store.query(limit=1)) == 1


def test_export_csv(store, tmp_path):
    store.save(make_page())
    target = tmp_path / "out" / "result.csv"
    assert store.export_csv(target) == 1

    assert target.read_bytes()[:3] == b"\xef\xbb\xbf"      # 带 BOM，Excel 才不乱码
    with target.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["title"] == "测试标题"


def test_clear(store):
    store.save(make_page())
    store.save_pdf("http://a.com/a.pdf")
    store.clear()
    assert store.count() == 0
    assert store.count_pdf() == 0


def test_context_manager(tmp_path):
    path = Path(tmp_path) / "ctx.db"
    with Storage(path) as storage:
        storage.save(make_page())
    with Storage(path) as storage:          # 重新打开，数据还在
        assert storage.count() == 1


def test_run_lifecycle(store):
    cfg = CrawlConfig(seeds=["http://a.com/"])
    run_id = store.start_run(cfg)
    assert run_id == 1
    assert store.latest_run_id() == 1

    store.finish_run(run_id, fetched=3, failed=1, dup=2, pdf=0, elapsed_ms=500)
    run = store.list_runs()[0]
    assert run["fetched"] == 3
    assert run["finished_at"]


def test_only_new_filters_by_run(store):
    cfg = CrawlConfig(seeds=["http://a.com/"])
    first = store.start_run(cfg)
    store.save(make_page("http://a.com/1", run_id=first))

    second = store.start_run(cfg)
    store.save(make_page("http://a.com/2", run_id=second))

    assert store.count_by_run(second) == 1
    assert [row["url"] for row in store.query(only_new=True)] == ["http://a.com/2"]


def test_sites_sorted_by_count(store):
    store.save(make_page("http://a.com/1", site="a.com"))
    store.save(make_page("http://a.com/2", site="a.com"))
    store.save(make_page("http://b.com/1", site="b.com"))
    assert store.sites() == ["a.com", "b.com"]


def test_migrates_database_created_before_run_id(tmp_path):
    """老版本建的库没有 run_id 列，打开时要能自动补上。"""
    import sqlite3

    from crawler.storage import PAGES_SCHEMA

    path = tmp_path / "old.db"
    old_schema = PAGES_SCHEMA.replace(",\n    run_id       INTEGER DEFAULT 0", "")
    conn = sqlite3.connect(path)
    conn.executescript(old_schema)
    conn.commit()
    conn.close()

    storage = Storage(path)
    try:
        columns = {row[1] for row in storage.conn.execute("PRAGMA table_info(pages)")}
        assert "run_id" in columns
        assert storage.count() == 0
    finally:
        storage.close()


def test_save_page_outcomes(store):
    assert store.save_page(make_page(content_hash="h1")) == "new"
    assert store.save_page(make_page(content_hash="h1")) == "unchanged"
    assert store.save_page(make_page(title="改过的标题", content_hash="h2")) == "changed"

    row = store.query()[0]
    assert row["title"] == "改过的标题"
    assert row["version"] == 2
    assert row["change_count"] == 1


def test_versions_are_recorded(store):
    store.save_page(make_page(content_hash="h1"))
    store.save_page(make_page(content_hash="h2"))

    versions = store.list_versions("http://a.com/1")
    assert [item["version"] for item in versions] == [2, 1]
    assert store.count_versions() == 2


def test_changed_only_filter(store):
    store.save_page(make_page("http://a.com/1", content_hash="h1"))
    store.save_page(make_page("http://a.com/2", content_hash="h1"))
    store.save_page(make_page("http://a.com/2", content_hash="h2"))

    assert len(store.query(changed_only=True)) == 1


def test_dashboard_empty_db(store):
    data = store.dashboard()
    assert data["total"] == 0
    assert data["success_rate"] == 0.0
    assert data["sites"] == []
    assert data["daily"] == []
    assert all(item["rate"] == 0.0 for item in data["completeness"])


def test_ai_summary_pending_and_cache(store):
    store.save_page(make_page("http://a.com/1", content_hash="h1"))
    pending = store.ai_pending(5)
    assert len(pending) == 1
    assert store.ai_pending_count() == 1

    assert store.save_ai_summary("http://a.com/1", "h1", "摘要A", "通知公告") is True
    assert store.ai_pending_count() == 0

    # 内容变了 -> 摘要过期，重新进入待总结
    store.save_page(make_page("http://a.com/1", content_hash="h2"))
    assert store.ai_pending_count() == 1
    # 用旧 hash 写回应被拒绝，避免把旧摘要配到新内容上
    assert store.save_ai_summary("http://a.com/1", "h1", "旧摘要", "其他") is False


def test_old_db_gets_ai_and_excerpt_columns(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE pages (id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL UNIQUE,"
        " url_hash TEXT NOT NULL, title TEXT DEFAULT '', site TEXT DEFAULT '',"
        " publish_date TEXT DEFAULT '', ok INTEGER DEFAULT 1)"
    )
    conn.commit()
    conn.close()

    storage = Storage(path)
    try:
        columns = {row[1] for row in storage.conn.execute("PRAGMA table_info(pages)")}
        for name in ("excerpt", "summary", "category", "ai_hash"):
            assert name in columns
    finally:
        storage.close()


def test_dashboard_aggregates(store):
    store.save_page(make_page("http://a.com/1", content_hash="h1"))
    store.save_page(make_page("http://a.com/2", content_hash="h1", authors="", abstract=""))
    store.save_page(make_page("http://a.com/1", content_hash="h2"))

    data = store.dashboard()
    assert data["total"] == 2
    assert data["ok_count"] == 2
    assert data["sites"] == [{"site": "a.com", "count": 2}]
    rates = {item["field"]: item["rate"] for item in data["completeness"]}
    assert rates["title"] == 1.0
    assert rates["authors"] == 0.5
    assert rates["url"] == 1.0
    assert len(data["recent_changes"]) == 1
    assert data["recent_changes"][0]["url"] == "http://a.com/1"
    assert any(day["changed"] >= 1 for day in data["daily"])
