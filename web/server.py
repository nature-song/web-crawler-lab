"""本地 Web 服务：多页面工作台 + 爬虫引擎。

一个进程干两件事：
  - Flask 处理 HTTP 请求（页面、API、SSE 事件流）；
  - CrawlEngine 在自己的线程里爬，事件写进 queue，SSE 再推给浏览器。

页面走服务端渲染的多页结构（/、/data、/dashboard、/runs、/settings），
不使用前端框架与构建链；日志是单向推送，所以用 SSE 而不是 WebSocket。
"""

import csv
import io
import json
import os
import queue
import re
import threading
import webbrowser
from pathlib import Path

from flask import Flask, Response, jsonify, render_template, request

from crawler.config import CrawlConfig
from crawler.engine import CrawlEngine
from crawler.logger import setup_logger
from crawler.storage import Storage
from crawler.url_utils import normalize_url

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"
PROJECT_ROOT = BASE_DIR.parent
DB_PATH = PROJECT_ROOT / "data" / "crawl.db"
LOG_PATH = PROJECT_ROOT / "logs" / "crawl.log"
SETTINGS_PATH = PROJECT_ROOT / "data" / "settings.json"

# 设置页可持久化的默认采集参数（不包含种子，种子每次按任务填写）
DEFAULT_SETTINGS = {
    "strategy": "bfs",
    "max_depth": 2,
    "max_pages": 50,
    "workers": 4,
    "interval": 0.5,
    "same_domain": True,
    "respect_robots": True,
}


class CrawlService:
    """把引擎、数据库、事件队列包在一起，供 HTTP 层调用。"""

    def __init__(self, db_path: Path = DB_PATH, log_path: Path = LOG_PATH):
        self.storage = Storage(db_path)
        self.log_path = log_path
        self.events: queue.Queue = queue.Queue()
        self.engine: CrawlEngine | None = None
        self._lock = threading.Lock()

    def start(self, cfg: CrawlConfig) -> tuple[bool, str]:
        with self._lock:
            if self.engine is not None and self.engine.is_running:
                return False, "已经有一个任务在跑了，先停止或等它结束"
            setup_logger(self.log_path, event_queue=self.events, console=False)
            self.engine = CrawlEngine(cfg, storage=self.storage, event_queue=self.events)
            self.engine.start()
            return True, ""

    def stop(self) -> None:
        if self.engine is not None:
            self.engine.request_stop()

    def pause(self) -> None:
        if self.engine is not None:
            self.engine.pause()

    def resume(self) -> None:
        if self.engine is not None:
            self.engine.resume()

    def snapshot(self) -> dict:
        if self.engine is None:
            return {}
        return self.engine.snapshot()

    def state(self) -> str:
        if self.engine is None:
            return "idle"
        return "running" if self.engine.is_running else "finished"


def _config_from_json(data: dict) -> CrawlConfig:
    """把前端传来的 JSON 转成 CrawlConfig。类型不对会抛 ValueError，由调用方转成 400。"""
    seeds = data.get("seeds") or []
    if isinstance(seeds, str):
        seeds = [item for item in re.split(r"[\s,，]+", seeds) if item]

    cleaned: list[str] = []
    for raw in seeds:
        seed = str(raw).strip()
        if not seed:
            continue
        if "://" not in seed:                  # 允许用户只写 www.example.com
            seed = "https://" + seed
        if not normalize_url(seed):
            raise ValueError(f"种子地址不合法：{raw}")
        cleaned.append(seed)

    return CrawlConfig(
        seeds=cleaned,
        strategy=str(data.get("strategy", "bfs")),
        max_depth=int(data.get("max_depth", 3)),
        max_pages=int(data.get("max_pages", 100)),
        workers=int(data.get("workers", 4)),
        interval=float(data.get("interval", 1.0)),
        same_domain=bool(data.get("same_domain", True)),
        respect_robots=bool(data.get("respect_robots", True)),
    )


def _load_settings(path: Path) -> dict:
    """读取设置文件，缺失或损坏时退回默认值；只接受已知字段和正确类型。"""
    settings = dict(DEFAULT_SETTINGS)
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if not isinstance(data, dict):
        return settings
    for key, default in DEFAULT_SETTINGS.items():
        if key not in data:
            continue
        value = data[key]
        if isinstance(default, bool):
            if isinstance(value, bool):
                settings[key] = value
        elif isinstance(default, int):
            if isinstance(value, int) and not isinstance(value, bool):
                settings[key] = value
        elif isinstance(default, float):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                settings[key] = float(value)
        elif isinstance(value, str):
            settings[key] = value
    return settings


def _validate_settings(data: dict) -> tuple[dict | None, str]:
    """校验设置项，复用 CrawlConfig.validate 的边界，保证与采集参数一致。"""
    if not isinstance(data, dict):
        return None, "设置格式不对"
    merged = dict(DEFAULT_SETTINGS)
    for key in DEFAULT_SETTINGS:
        if key in data:
            merged[key] = data[key]
    try:
        merged = {
            "strategy": str(merged["strategy"]),
            "max_depth": int(merged["max_depth"]),
            "max_pages": int(merged["max_pages"]),
            "workers": int(merged["workers"]),
            "interval": float(merged["interval"]),
            "same_domain": bool(merged["same_domain"]),
            "respect_robots": bool(merged["respect_robots"]),
        }
    except (TypeError, ValueError):
        return None, "设置里有无法识别的数值"
    ok, message = CrawlConfig(seeds=["http://example.com"], **merged).validate()
    if not ok:
        return None, message
    return merged, ""


def _flag(name: str) -> bool:
    return request.args.get(name, default="0") in ("1", "true", "yes")


def create_app(service: CrawlService | None = None, settings_path: Path = SETTINGS_PATH) -> Flask:
    """应用工厂。测试时可以传入假 service / 临时设置文件，避免真的去爬网。"""
    service = service or CrawlService()
    app = Flask(
        __name__,
        static_folder=str(STATIC_DIR),
        static_url_path="/static",
        template_folder=str(TEMPLATE_DIR),
    )
    settings_file = Path(settings_path)

    def page(template: str, active: str, title: str):
        return render_template(f"{template}.html", active=active, title=title)

    @app.get("/")
    def workbench():
        return page("workbench", "workbench", "工作台")

    @app.get("/data")
    def data_page():
        return page("data", "data", "数据")

    @app.get("/dashboard")
    def dashboard_page():
        return page("dashboard", "dashboard", "监测看板")

    @app.get("/runs")
    def runs_page():
        return page("runs", "runs", "运行记录")

    @app.get("/settings")
    def settings_page():
        return page("settings", "settings", "设置")

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True, "state": service.state()})

    @app.post("/api/crawl/start")
    def start():
        data = request.get_json(silent=True) or {}
        try:
            cfg = _config_from_json(data)
        except (TypeError, ValueError) as exc:
            return jsonify({"error": f"参数格式不对：{exc}"}), 400

        ok, message = cfg.validate()
        if not ok:
            return jsonify({"error": message}), 400

        started, message = service.start(cfg)
        if not started:
            return jsonify({"error": message}), 409
        return jsonify({"ok": True})

    @app.post("/api/crawl/stop")
    def stop():
        service.stop()
        return jsonify({"ok": True})

    @app.post("/api/crawl/pause")
    def pause():
        service.pause()
        return jsonify({"ok": True})

    @app.post("/api/crawl/resume")
    def resume():
        service.resume()
        return jsonify({"ok": True})

    @app.get("/api/stats")
    def stats():
        return jsonify(service.snapshot())

    @app.get("/api/summary")
    def summary():
        """页头显示用：总条数、PDF 数、最新一次运行新增了多少。"""
        run_id = service.storage.latest_run_id()
        runs = service.storage.list_runs(1)
        latest = runs[0] if runs else {}
        return jsonify(
            {
                "total": service.storage.count(),
                "pdf": service.storage.count_pdf(),
                "latest_run_id": run_id,
                "new_in_latest": latest.get("fetched", 0),
                "changed_in_latest": latest.get("changed", 0),
                "last_run": latest,
                "state": service.state(),
            }
        )

    @app.get("/api/runs")
    def runs():
        limit = request.args.get("limit", default=20, type=int)
        return jsonify(service.storage.list_runs(limit))

    @app.get("/api/versions")
    def versions():
        url = request.args.get("url", default="")
        if not url:
            return jsonify({"error": "缺少 url 参数"}), 400
        return jsonify(service.storage.list_versions(url, limit=50))

    @app.get("/api/sites")
    def sites():
        return jsonify(service.storage.sites())

    @app.get("/api/results")
    def results():
        limit = request.args.get("limit", default=200, type=int)
        return jsonify(
            service.storage.query(
                limit=limit,
                site=request.args.get("site", default=""),
                keyword=request.args.get("keyword", default=""),
                only_new=_flag("only_new"),
                changed_only=_flag("changed_only"),
            )
        )

    @app.get("/api/dashboard")
    def dashboard():
        return jsonify(service.storage.dashboard())

    @app.get("/api/settings")
    def get_settings():
        data = _load_settings(settings_file)
        data["ai_configured"] = bool(os.environ.get("DEEPSEEK_API_KEY"))
        return jsonify(data)

    @app.post("/api/settings")
    def save_settings():
        merged, message = _validate_settings(request.get_json(silent=True))
        if merged is None:
            return jsonify({"error": message}), 400
        try:
            settings_file.parent.mkdir(parents=True, exist_ok=True)
            settings_file.write_text(
                json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError as exc:
            return jsonify({"error": f"设置保存失败：{exc}"}), 500
        return jsonify({"ok": True, "settings": merged})

    @app.get("/api/export.csv")
    def export_csv():
        buffer = io.StringIO()
        rows = service.storage.query(
            limit=None,
            site=request.args.get("site", default=""),
            keyword=request.args.get("keyword", default=""),
            only_new=_flag("only_new"),
            changed_only=_flag("changed_only"),
        )
        if rows:
            writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        payload = "\ufeff" + buffer.getvalue()      # BOM：Excel 打开不乱码
        return Response(
            payload,
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=crawl_result.csv"},
        )

    @app.post("/api/clear")
    def clear():
        if service.state() == "running":
            return jsonify({"error": "采集进行中，先停止再清空"}), 409
        service.storage.clear()
        return jsonify({"ok": True})

    @app.get("/api/events")
    def events():
        """SSE：把引擎产生的事件一条条推给浏览器。"""

        def stream():
            while True:
                try:
                    event = service.events.get(timeout=15)
                except queue.Empty:
                    yield ": keepalive\n\n"         # 防止代理/浏览器超时断开
                    continue
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        return Response(
            stream(),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def main(
    host: str = "127.0.0.1",
    port: int = 5000,
    debug: bool = False,
    open_browser: bool = True,
) -> None:
    app = create_app()
    url = f"http://{host}:{port}"
    print(f"界面地址： {url}")
    print("按 Ctrl+C 停止服务")

    if open_browser:
        # 等 1 秒再开，避免浏览器比服务器先起来
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()

    try:
        app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)
    except OSError as exc:
        print(f"\n启动失败：{exc}")
        print(f"多半是端口 {port} 被占用，换一个试试： python run_web.py --port 5001")


if __name__ == "__main__":
    main()
