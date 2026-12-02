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
def client(service):
    app = create_app(service)
    app.config.update(TESTING=True)
    return app.test_client()


def test_index_page(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "网络爬虫工作台" in resp.get_data(as_text=True)


def test_start_crawl_forwards_config(client, service):
    resp = client.post("/api/crawl/start", json={"seeds": "http://a.com/ http://b.com/",
                                                 "max_pages": 10})
    assert resp.status_code == 200
    assert service.started_with.seeds == ["http://a.com/", "http://b.com/"]
    assert service.started_with.max_pages == 10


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
