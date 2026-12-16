"""Web 层测试：用假 service，避免测试真的去爬网。"""

import pytest

from web.server import create_app


class FakeStorage:
    def __init__(self):
        self.cleared = False

    def query(self, limit=200, site="", keyword="", only_new=False, changed_only=False):
        self.last_query = {
            "limit": limit, "site": site, "keyword": keyword,
            "only_new": only_new, "changed_only": changed_only,
        }
        return [
            {
                "url": "http://a.com/1",
                "title": "测试标题",
                "authors": "张三",
                "publish_date": "2025-03-14",
                "site": "a.com",
            }
        ]

    def clear(self):
        self.cleared = True

    def count(self):
        return 1

    def count_pdf(self):
        return 0

    def latest_run_id(self):
        return 1

    def count_by_run(self, run_id):
        return 1

    def list_runs(self, limit=20):
        return [{"id": 1, "fetched": 1, "finished_at": "2026-12-02 15:00:00"}]

    def sites(self):
        return ["a.com"]

    def list_versions(self, url, limit=50):
        return [{"version": 2, "title": "第二版"}, {"version": 1, "title": "第一版"}]

    def dashboard(self):
        return {
            "total": 1, "ok_count": 1, "success_rate": 1.0,
            "sites": [{"site": "a.com", "count": 1}], "daily": [],
            "completeness": [], "recent_changes": [],
            "runs": {"count": 1, "fetched": 1, "changed": 0, "unchanged": 0,
                     "failed": 0, "dup": 0, "pdf": 0},
        }

    def ai_pending(self, limit=5):
        return [
            {"url": "http://a.com/1", "title": "测试标题", "content_hash": "h1",
             "excerpt": "正文摘录", "version": 1, "change_count": 0}
        ][:limit]

    def ai_pending_count(self):
        return 1

    def save_ai_summary(self, url, content_hash, summary, category):
        self.saved_ai = (url, content_hash, summary, category)
        return True


class FakeService:
    def __init__(self):
        self.storage = FakeStorage()
        self.started_with = None
        self.stopped = False
        self.paused = False
        self.resumed = False
        self.state_value = "idle"

    def start(self, cfg):
        self.started_with = cfg
        return True, ""

    def stop(self):
        self.stopped = True

    def pause(self):
        self.paused = True

    def resume(self):
        self.resumed = True

    def snapshot(self):
        return {"fetched": 3, "queued": 7}

    def state(self):
        return self.state_value


@pytest.fixture
def service():
    return FakeService()


@pytest.fixture
def client(service, tmp_path):
    app = create_app(service, settings_path=tmp_path / "settings.json")
    app.config.update(TESTING=True)
    return app.test_client()


@pytest.fixture
def ai_client(service, tmp_path):
    calls = []

    def fake_chat(config, system, user, timeout=30.0):
        calls.append({"config": config, "system": system, "user": user})
        if "连接成功" in user:
            return "连接成功"
        return '{"summary": "这是测试摘要", "category": "通知公告"}'

    app = create_app(service, settings_path=tmp_path / "settings.json", ai_chat_fn=fake_chat)
    app.config.update(TESTING=True)
    client = app.test_client()
    client.chat_calls = calls
    return client


def test_index_page(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "网络爬虫工作台" in resp.get_data(as_text=True)


@pytest.mark.parametrize("path, marker", [
    ("/data", "导出 CSV"),
    ("/dashboard", "监测看板"),
    ("/runs", "运行记录"),
    ("/settings", "默认采集参数"),
])
def test_multi_page_routes(client, path, marker):
    resp = client.get(path)
    assert resp.status_code == 200
    assert marker in resp.get_data(as_text=True)


def test_nav_marks_active_page(client):
    html = client.get("/dashboard").get_data(as_text=True)
    assert 'href="/dashboard" class="active"' in html
    assert 'href="/data" class=""' in html


def test_start_crawl_forwards_config(client, service):
    resp = client.post("/api/crawl/start", json={"seeds": "http://a.com/ http://b.com/",
                                                 "max_pages": 10})
    assert resp.status_code == 200
    assert service.started_with.seeds == ["http://a.com/", "http://b.com/"]
    assert service.started_with.max_pages == 10


def test_start_accepts_scheme_less_seed(client, service):
    resp = client.post("/api/crawl/start", json={"seeds": "www.example.com/docs"})
    assert resp.status_code == 200
    assert service.started_with.seeds == ["https://www.example.com/docs"]


def test_start_rejects_invalid_seed(client):
    resp = client.post("/api/crawl/start", json={"seeds": "ftp://example.com"})
    assert resp.status_code == 400
    assert "种子" in resp.get_json()["error"]


def test_start_rejects_empty_seeds(client):
    resp = client.post("/api/crawl/start", json={"seeds": ""})
    assert resp.status_code == 400
    assert "种子" in resp.get_json()["error"]


def test_start_rejects_bad_type(client):
    resp = client.post("/api/crawl/start", json={"seeds": "http://a.com/", "max_pages": "abc"})
    assert resp.status_code == 400


def test_control_endpoints(client, service):
    assert client.post("/api/crawl/pause").status_code == 200
    assert service.paused is True
    assert client.post("/api/crawl/resume").status_code == 200
    assert service.resumed is True
    assert client.post("/api/crawl/stop").status_code == 200
    assert service.stopped is True


def test_results(client):
    resp = client.get("/api/results?limit=5")
    assert resp.status_code == 200
    assert resp.get_json()[0]["title"] == "测试标题"


def test_export_csv_has_bom(client):
    resp = client.get("/api/export.csv")
    assert resp.status_code == 200
    assert resp.data.startswith(b"\xef\xbb\xbf")
    assert "测试标题" in resp.data.decode("utf-8-sig")


def test_health(client, service):
    service.state_value = "running"
    assert client.get("/api/health").get_json()["state"] == "running"


def test_clear_blocked_while_running(client, service):
    service.state_value = "running"
    assert client.post("/api/clear").status_code == 409


def test_summary(client):
    body = client.get("/api/summary").get_json()
    assert body["total"] == 1
    assert body["pdf"] == 0
    assert body["latest_run_id"] == 1
    assert body["new_in_latest"] == 1


def test_runs(client):
    assert client.get("/api/runs").get_json()[0]["id"] == 1


def test_sites(client):
    assert client.get("/api/sites").get_json() == ["a.com"]


def test_results_forwards_filters(client, service):
    client.get("/api/results?only_new=1&site=a.com&keyword=标题")
    assert service.storage.last_query["only_new"] is True
    assert service.storage.last_query["site"] == "a.com"
    assert service.storage.last_query["keyword"] == "标题"


def test_clear(client, service):
    assert client.post("/api/clear").status_code == 200
    assert service.storage.cleared is True


def test_versions_requires_url(client):
    assert client.get("/api/versions").status_code == 400


def test_versions_returns_history(client):
    body = client.get("/api/versions?url=http://a.com/1").get_json()
    assert body[0]["version"] == 2


def test_export_csv_forwards_filters(client, service):
    client.get("/api/export.csv?site=a.com&keyword=标题&only_new=1&changed_only=1")
    query = service.storage.last_query
    assert query["limit"] is None
    assert query["site"] == "a.com"
    assert query["keyword"] == "标题"
    assert query["only_new"] is True
    assert query["changed_only"] is True


def test_dashboard_endpoint(client):
    body = client.get("/api/dashboard").get_json()
    assert body["total"] == 1
    assert body["sites"][0]["site"] == "a.com"


def test_settings_defaults(client):
    body = client.get("/api/settings").get_json()
    assert body["strategy"] == "bfs"
    assert body["max_depth"] == 2
    assert "ai_configured" in body


def test_settings_save_and_reload(client):
    resp = client.post("/api/settings", json={
        "strategy": "best", "max_depth": 4, "max_pages": 120,
        "workers": 6, "interval": 0.2, "same_domain": False, "respect_robots": True,
    })
    assert resp.status_code == 200
    body = client.get("/api/settings").get_json()
    assert body["strategy"] == "best"
    assert body["max_pages"] == 120
    assert body["interval"] == 0.2
    assert body["same_domain"] is False


def test_settings_rejects_invalid_value(client):
    resp = client.post("/api/settings", json={"interval": 99})
    assert resp.status_code == 400
    assert "间隔" in resp.get_json()["error"]


def test_settings_rejects_bad_type(client):
    resp = client.post("/api/settings", json={"max_pages": "abc"})
    assert resp.status_code == 400


def test_settings_missing_file_falls_back(tmp_path):
    app = create_app(FakeService(), settings_path=tmp_path / "missing.json")
    app.config.update(TESTING=True)
    client = app.test_client()
    assert client.get("/api/settings").get_json()["workers"] == 4


def test_settings_masks_ai_key_and_keeps_it(client):
    resp = client.post("/api/settings", json={
        "ai_protocol": "openai", "ai_base_url": "https://api.deepseek.com/v1",
        "ai_model": "deepseek-chat", "ai_api_key": "sk-secret-123",
    })
    assert resp.status_code == 200
    body = client.get("/api/settings").get_json()
    assert "ai_api_key" not in body
    assert body["ai_key_saved"] is True
    assert body["ai_configured"] is True
    assert body["ai_model"] == "deepseek-chat"

    # 再次只改爬取参数、不传 Key，已保存的 Key 应保留
    client.post("/api/settings", json={"max_pages": 88})
    assert client.get("/api/settings").get_json()["ai_key_saved"] is True

    # 清除 Key
    client.post("/api/settings", json={"clear_ai_key": True})
    assert client.get("/api/settings").get_json()["ai_key_saved"] is False


def test_settings_ai_key_requires_model(client):
    resp = client.post("/api/settings", json={"ai_api_key": "sk-x"})
    assert resp.status_code == 400
    assert "模型" in resp.get_json()["error"]


def test_settings_rejects_bad_ai_protocol(client):
    resp = client.post("/api/settings", json={"ai_protocol": "grpc"})
    assert resp.status_code == 400


def test_ai_test_endpoint(ai_client):
    resp = ai_client.post("/api/ai/test", json={
        "ai_protocol": "openai", "ai_base_url": "", "ai_model": "fake-model",
        "ai_api_key": "sk-test",
    })
    assert resp.status_code == 200
    assert resp.get_json()["reply"] == "连接成功"
    assert ai_client.chat_calls[0]["config"]["api_key"] == "sk-test"


def test_ai_test_requires_key(ai_client):
    resp = ai_client.post("/api/ai/test", json={"ai_model": "fake-model"})
    assert resp.status_code == 400
    assert "Key" in resp.get_json()["error"]


def test_ai_summarize_requires_config(ai_client):
    resp = ai_client.post("/api/ai/summarize", json={"limit": 5})
    assert resp.status_code == 400
    assert "AI 接口" in resp.get_json()["error"]


def test_ai_summarize_processes_pending(ai_client, service):
    ai_client.post("/api/settings", json={
        "ai_protocol": "openai", "ai_model": "fake-model", "ai_api_key": "sk-test",
    })
    resp = ai_client.post("/api/ai/summarize", json={"limit": 5})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["processed"] == 1
    assert body["failed"] == 0
    assert service.storage.saved_ai == ("http://a.com/1", "h1", "这是测试摘要", "通知公告")
