"""SQLite 存取：建表、写页面（含版本）、运行记录、查询、导出 CSV。

设计取舍（报告里也能用）：
  1. 单写者：只有调度线程写库，连接对外 check_same_thread=False 但仍加锁；
  2. 批量提交：页面每 20 条 commit 一次，运行记录立即提交；
  3. 幂等：url 上有 UNIQUE 约束，同一个 URL 只有一行"当前状态"；
  4. 版本：内容变了不新增行，而是更新当前行并把历史写进 page_versions；
  5. 原始 HTML 不落盘，只存抽出来的字段和正文指纹——省空间，也避免版权问题。

"监测"的判断全在 save_page() 里：new（首次）/ changed（内容变了）/ unchanged（没变）。
"""

import csv
import hashlib
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from .models import Page

PAGES_SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    url          TEXT NOT NULL UNIQUE,
    url_hash     TEXT NOT NULL,
    title        TEXT DEFAULT '',
    authors      TEXT DEFAULT '',
    abstract     TEXT DEFAULT '',
    keywords     TEXT DEFAULT '',
    publish_date TEXT DEFAULT '',
    site         TEXT DEFAULT '',
    content_type TEXT DEFAULT '',
    http_status  INTEGER DEFAULT 0,
    depth        INTEGER DEFAULT 0,
    parent_url   TEXT DEFAULT '',
    fetched_at   TEXT DEFAULT '',
    elapsed_ms   INTEGER DEFAULT 0,
    ok           INTEGER DEFAULT 1,
    error        TEXT DEFAULT '',
    run_id       INTEGER DEFAULT 0,
    content_hash TEXT DEFAULT '',
    first_seen   TEXT DEFAULT '',
    last_seen    TEXT DEFAULT '',
    version      INTEGER DEFAULT 1,
    change_count INTEGER DEFAULT 0,
    excerpt      TEXT DEFAULT '',
    summary      TEXT DEFAULT '',
    category     TEXT DEFAULT '',
    ai_hash      TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_pages_site ON pages(site);
CREATE INDEX IF NOT EXISTS idx_pages_date ON pages(publish_date);
CREATE INDEX IF NOT EXISTS idx_pages_ok   ON pages(ok);

CREATE TABLE IF NOT EXISTS pdf_links (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    url      TEXT NOT NULL UNIQUE,
    found_on TEXT,
    anchor   TEXT,
    depth    INTEGER DEFAULT 0,
    found_at TEXT
);

CREATE TABLE IF NOT EXISTS crawl_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT,
    level      TEXT,
    url        TEXT,
    event      TEXT,
    detail     TEXT,
    elapsed_ms INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT DEFAULT '',
    finished_at TEXT DEFAULT '',
    strategy    TEXT DEFAULT '',
    seeds       TEXT DEFAULT '',
    max_depth   INTEGER DEFAULT 0,
    max_pages   INTEGER DEFAULT 0,
    fetched     INTEGER DEFAULT 0,
    failed      INTEGER DEFAULT 0,
    dup         INTEGER DEFAULT 0,
    pdf         INTEGER DEFAULT 0,
    changed     INTEGER DEFAULT 0,
    elapsed_ms  INTEGER DEFAULT 0,
    note        TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS page_versions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    page_id      INTEGER NOT NULL,
    run_id       INTEGER DEFAULT 0,
    version      INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    title        TEXT DEFAULT '',
    publish_date TEXT DEFAULT '',
    created_at   TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_versions_page ON page_versions(page_id);
"""

# 老库缺的列：列名 -> 建列语句。SQLite 不支持 ADD COLUMN IF NOT EXISTS，只能先查再加。
PAGE_MIGRATIONS = {
    "run_id": "INTEGER DEFAULT 0",
    "content_hash": "TEXT DEFAULT ''",
    "first_seen": "TEXT DEFAULT ''",
    "last_seen": "TEXT DEFAULT ''",
    "version": "INTEGER DEFAULT 1",
    "change_count": "INTEGER DEFAULT 0",
    "excerpt": "TEXT DEFAULT ''",
    "summary": "TEXT DEFAULT ''",
    "category": "TEXT DEFAULT ''",
    "ai_hash": "TEXT DEFAULT ''",
}
RUN_MIGRATIONS = {"changed": "INTEGER DEFAULT 0", "unchanged": "INTEGER DEFAULT 0"}

# 查出来给界面用、也用来定 CSV 表头的列，顺序保持一致
COLUMNS = (
    "url", "title", "authors", "abstract", "keywords", "publish_date",
    "site", "content_type", "http_status", "depth", "parent_url",
    "fetched_at", "elapsed_ms", "ok", "error", "run_id",
    "content_hash", "first_seen", "last_seen", "version", "change_count",
    "excerpt", "summary", "category", "ai_hash",
)

_PAGE_FIELDS = COLUMNS + ("url_hash",)
_INSERT_PAGE = (
    f"INSERT OR IGNORE INTO pages ({', '.join(_PAGE_FIELDS)}) "
    f"VALUES ({', '.join(['?'] * len(_PAGE_FIELDS))})"
)

# 更新当前行时不改 url（主键语义）和 first_seen（首次出现时间不该被覆盖）
_UPDATE_FIELDS = tuple(name for name in COLUMNS if name not in ("url", "first_seen"))
_UPDATE_PAGE = (
    f"UPDATE pages SET {', '.join(f'{name} = ?' for name in _UPDATE_FIELDS)} WHERE id = ?"
)


def _field_value(page: Page, name: str):
    value = getattr(page, name)
    return int(value) if name == "ok" else value


class Storage:
    BATCH_SIZE = 20

    def __init__(self, db_path: str | Path = "data/crawl.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()      # 所有写操作都过这把锁
        self._pending = 0                  # 还没 commit 的条数
        self._closed = False
        self.init_schema()

    def init_schema(self) -> None:
        """建表 + 给老库补列。IF NOT EXISTS，所以重复调用是安全的。"""
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(PAGES_SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """老版本建的库缺列，这里逐列补上。必须先补列，再建依赖新列的索引。"""
        for table, migrations in (("pages", PAGE_MIGRATIONS), ("runs", RUN_MIGRATIONS)):
            columns = {row[1] for row in self.conn.execute(f"PRAGMA table_info({table})")}
            for name, ddl in migrations.items():
                if name not in columns:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_pages_run ON pages(run_id)")

    # ---- 写入 ----

    def save_page(self, page: Page) -> str:
        """写入一页并判断状态：new / changed / unchanged。

        changed 时会更新当前行（标题、摘要等换成新的），并把历史版本写进 page_versions。
        """
        now = _now()
        with self._lock:
            row = self.conn.execute(
                "SELECT id, content_hash, version, change_count, first_seen"
                " FROM pages WHERE url = ?",
                (page.url,),
            ).fetchone()

            if row is None:
                page.first_seen = page.last_seen = now
                page.version, page.change_count = 1, 0
                url_hash = hashlib.sha1(page.url.encode("utf-8")).hexdigest()
                values = tuple(_field_value(page, name) for name in COLUMNS) + (url_hash,)
                self.conn.execute(_INSERT_PAGE, values)
                page_id = int(self.conn.execute("SELECT last_insert_rowid()").fetchone()[0])
                self._add_version(page_id, page, now)
                outcome = "new"
            elif (row["content_hash"] or "") == page.content_hash:
                self.conn.execute("UPDATE pages SET last_seen = ? WHERE id = ?", (now, row["id"]))
                outcome = "unchanged"
            else:
                page.first_seen = row["first_seen"] or ""
                page.last_seen = now
                page.version = int(row["version"]) + 1
                page.change_count = int(row["change_count"]) + 1
                values = tuple(_field_value(page, name) for name in _UPDATE_FIELDS) + (row["id"],)
                self.conn.execute(_UPDATE_PAGE, values)
                self._add_version(row["id"], page, now)
                outcome = "changed"

            self._pending += 1
            if self._pending >= self.BATCH_SIZE:
                self.conn.commit()
                self._pending = 0
            return outcome

    def save(self, page: Page) -> bool:
        """兼容旧接口：只有"首次写入"返回 True。"""
        return self.save_page(page) == "new"

    def _add_version(self, page_id: int, page: Page, now: str) -> None:
        self.conn.execute(
            "INSERT INTO page_versions"
            " (page_id, run_id, version, content_hash, title, publish_date, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (page_id, page.run_id, page.version, page.content_hash,
             page.title, page.publish_date, now),
        )

    def save_many(self, pages) -> int:
        """批量写，返回真正新增的条数。"""
        return sum(1 for page in pages if self.save_page(page) == "new")

    def save_pdf(self, url: str, found_on: str = "", anchor: str = "", depth: int = 0) -> bool:
        with self._lock:
            cursor = self.conn.execute(
                "INSERT OR IGNORE INTO pdf_links"
                " (url, found_on, anchor, depth, found_at) VALUES (?, ?, ?, ?, ?)",
                (url, found_on, anchor, depth, _now()),
            )
            self._pending += 1
            if self._pending >= self.BATCH_SIZE:
                self.conn.commit()
                self._pending = 0
        return cursor.rowcount > 0

    def log_event(self, level: str, event: str, detail: str = "",
                  url: str = "", elapsed_ms: int = 0) -> None:
        """把关键事件写进 crawl_log 表。只记开始/结束/失败，不记每一页。"""
        with self._lock:
            self.conn.execute(
                "INSERT INTO crawl_log (ts, level, url, event, detail, elapsed_ms)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (_now(), level, url, event, detail, elapsed_ms),
            )
            self.conn.commit()

    def commit(self) -> None:
        """把没提交的攒批一起落盘。界面点"停止"时要调一次。"""
        with self._lock:
            self.conn.commit()
            self._pending = 0

    # ---- 运行记录 ----

    def start_run(self, cfg) -> int:
        """开始一次采集，返回 run_id。后面的页面都挂在这个 id 下。"""
        with self._lock:
            cursor = self.conn.execute(
                "INSERT INTO runs (started_at, strategy, seeds, max_depth, max_pages)"
                " VALUES (?, ?, ?, ?, ?)",
                (_now(), cfg.strategy, " ".join(cfg.seeds), cfg.max_depth, cfg.max_pages),
            )
            self.conn.commit()
            return int(cursor.lastrowid)

    def finish_run(self, run_id: int, *, fetched: int, failed: int, dup: int,
                   pdf: int, elapsed_ms: int, changed: int = 0,
                   unchanged: int = 0) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE runs SET finished_at=?, fetched=?, failed=?, dup=?, pdf=?,"
                " changed=?, unchanged=?, elapsed_ms=? WHERE id=?",
                (_now(), fetched, failed, dup, pdf, changed, unchanged, elapsed_ms, run_id),
            )
            self.conn.commit()

    def latest_run_id(self) -> int:
        row = self.conn.execute("SELECT MAX(id) FROM runs").fetchone()
        return int(row[0] or 0)

    def list_runs(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    # ---- 查询与导出 ----

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]

    def count_pdf(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM pdf_links").fetchone()[0]

    def count_log(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM crawl_log").fetchone()[0]

    def count_versions(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM page_versions").fetchone()[0]

    def exists(self, url: str) -> bool:
        return self.conn.execute("SELECT 1 FROM pages WHERE url = ?", (url,)).fetchone() is not None

    def count_by_run(self, run_id: int) -> int:
        if not run_id:
            return 0
        row = self.conn.execute("SELECT COUNT(*) FROM pages WHERE run_id = ?", (run_id,)).fetchone()
        return int(row[0])

    def sites(self) -> list[str]:
        """按条数从多到少返回站点列表，给下拉框用。"""
        rows = self.conn.execute(
            "SELECT site FROM pages WHERE site != '' GROUP BY site ORDER BY COUNT(*) DESC"
        ).fetchall()
        return [row[0] for row in rows]

    def list_versions(self, url: str, limit: int = 20) -> list[dict]:
        """某个页面改过几次、每次是什么样。"""
        rows = self.conn.execute(
            "SELECT v.version, v.content_hash, v.title, v.publish_date, v.created_at"
            " FROM page_versions v JOIN pages p ON p.id = v.page_id"
            " WHERE p.url = ? ORDER BY v.version DESC LIMIT ?",
            (url, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def query(
        self,
        limit: int | None = 500,
        site: str = "",
        keyword: str = "",
        ok_only: bool = False,
        only_new: bool = False,
        run_id: int | None = None,
        changed_only: bool = False,
    ) -> list[dict]:
        """按条件查结果，返回 dict 列表，界面表格直接拿这个填。"""
        sql = f"SELECT {', '.join(COLUMNS)} FROM pages WHERE 1=1"
        params: list = []
        if site:
            sql += " AND site = ?"
            params.append(site)
        if ok_only:
            sql += " AND ok = 1"
        if keyword:
            sql += " AND (title LIKE ? OR abstract LIKE ? OR url LIKE ?)"
            params += [f"%{keyword}%"] * 3
        if changed_only:
            sql += " AND change_count > 0"
        if only_new:
            # 只看"本次首次出现"的：变更页虽然 run_id 也更新了，但 version > 1
            target = run_id if run_id is not None else self.latest_run_id()
            sql += " AND run_id = ? AND version = 1"
            params.append(target or -1)
        sql += " ORDER BY id DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    def dashboard(self) -> dict:
        """看板页一次取齐：站点分布、每日新增/变更、字段完整率、成功率、最近变更。"""
        total = int(self.count())
        sites = [
            {"site": row["site"], "count": int(row["count"])}
            for row in self.conn.execute(
                "SELECT site, COUNT(*) AS count FROM pages WHERE site != ''"
                " GROUP BY site ORDER BY count DESC, site LIMIT 8"
            )
        ]
        additions = {
            row["day"]: int(row["count"])
            for row in self.conn.execute(
                "SELECT substr(first_seen, 1, 10) AS day, COUNT(*) AS count FROM pages"
                " WHERE first_seen != '' GROUP BY day"
            )
        }
        changes = {
            row["day"]: int(row["count"])
            for row in self.conn.execute(
                "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS count FROM page_versions"
                " WHERE version > 1 GROUP BY day"
            )
        }
        days = sorted(set(additions) | set(changes))[-14:]
        daily = [
            {"day": day, "new": additions.get(day, 0), "changed": changes.get(day, 0)}
            for day in days
        ]

        completeness = []
        for field in ("title", "authors", "abstract", "keywords", "publish_date", "url"):
            filled = int(self.conn.execute(
                f"SELECT COUNT(*) FROM pages WHERE TRIM({field}) != ''"
            ).fetchone()[0])
            completeness.append({
                "field": field,
                "filled": filled,
                "total": total,
                "rate": round(filled / total, 4) if total else 0.0,
            })

        ok_count = int(self.conn.execute("SELECT COUNT(*) FROM pages WHERE ok = 1").fetchone()[0])
        run_totals = self.conn.execute(
            "SELECT COALESCE(SUM(fetched), 0), COALESCE(SUM(changed), 0),"
            " COALESCE(SUM(unchanged), 0), COALESCE(SUM(failed), 0),"
            " COALESCE(SUM(dup), 0), COALESCE(SUM(pdf), 0), COUNT(*) FROM runs"
        ).fetchone()
        recent = [
            dict(row)
            for row in self.conn.execute(
                "SELECT url, title, site, version, change_count, last_seen FROM pages"
                " WHERE change_count > 0 ORDER BY last_seen DESC LIMIT 10"
            )
        ]
        return {
            "total": total,
            "ok_count": ok_count,
            "success_rate": round(ok_count / total, 4) if total else 0.0,
            "sites": sites,
            "daily": daily,
            "completeness": completeness,
            "runs": {
                "count": int(run_totals[6]),
                "fetched": int(run_totals[0]),
                "changed": int(run_totals[1]),
                "unchanged": int(run_totals[2]),
                "failed": int(run_totals[3]),
                "dup": int(run_totals[4]),
                "pdf": int(run_totals[5]),
            },
            "recent_changes": recent,
        }

    # ---- AI 摘要 ----

    def ai_pending(self, limit: int = 5) -> list[dict]:
        """待总结的页面：从没总结过，或内容变了导致摘要过期。优先最近出现的。"""
        rows = self.conn.execute(
            "SELECT url, title, abstract, keywords, excerpt, publish_date,"
            " content_hash, version, change_count FROM pages"
            " WHERE ok = 1 AND (ai_hash = '' OR ai_hash != content_hash)"
            " ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def ai_pending_count(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM pages WHERE ok = 1 AND (ai_hash = '' OR ai_hash != content_hash)"
        ).fetchone()
        return int(row[0])

    def save_ai_summary(self, url: str, content_hash: str, summary: str, category: str) -> bool:
        """写回摘要并记下对应的内容指纹；期间页面内容又变了则不覆盖。"""
        with self._lock:
            cursor = self.conn.execute(
                "UPDATE pages SET summary = ?, category = ?, ai_hash = ?"
                " WHERE url = ? AND content_hash = ?",
                (summary, category, content_hash, url, content_hash),
            )
            self.conn.commit()
        return cursor.rowcount > 0

    def export_csv(self, path: str | Path, **filters) -> int:
        """导出成 CSV。用 utf-8-sig 编码，Excel 双击打开中文不乱码。"""
        rows = self.query(limit=None, **filters)
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        return len(rows)

    # ---- 清理 ----

    def clear(self) -> None:
        """清空数据表，用于"重新开始一轮实验"。runs 一起清，否则历史对不上。"""
        with self._lock:
            for table in ("pages", "pdf_links", "crawl_log", "runs", "page_versions"):
                self.conn.execute(f"DELETE FROM {table}")
            self.conn.commit()
            self._pending = 0

    def close(self) -> None:
        if self._closed:
            return
        self.commit()
        self.conn.close()
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
