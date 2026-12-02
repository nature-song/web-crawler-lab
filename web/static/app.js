/* 页面逻辑：表单 → API → SSE 事件 → 更新卡片/日志/表格。没有框架，够用就好。 */

const $ = (id) => document.getElementById(id);

const STATE_TEXT = {
  idle: "空闲",
  running: "运行中",
  paused: "已暂停",
  stopping: "停止中",
  finished: "已结束",
};

let startedAt = 0;
let timer = null;
let pageLimit = 50;
let fetchedCount = 0;
let searchTimer = null;
let latestRunId = 0;

function setState(state) {
  $("state-pill").className = `status-pill ${state}`;
  $("state-text").textContent = STATE_TEXT[state] || state;

  const busy = state === "running" || state === "paused" || state === "stopping";
  $("btn-start").disabled = busy;
  $("btn-pause").disabled = !(state === "running" || state === "paused");
  $("btn-stop").disabled = !(state === "running" || state === "paused");
  $("btn-pause").textContent = state === "paused" ? "继续" : "暂停";
  $("progress-hint").textContent =
    { idle: "未开始", running: "采集中", paused: "已暂停", stopping: "收尾中", finished: "已完成" }[state] || "";

  if (!busy && timer) {
    clearInterval(timer);
    timer = null;
  }
}

function readForm() {
  return {
    seeds: $("seeds").value,
    strategy: $("strategy").value,
    max_depth: Number($("max_depth").value),
    max_pages: Number($("max_pages").value),
    workers: Number($("workers").value),
    interval: Number($("interval").value),
    same_domain: $("same_domain").checked,
    respect_robots: $("respect_robots").checked,
  };
}

async function post(url) {
  const resp = await fetch(url, { method: "POST" });
  return resp.json();
}

async function startCrawl() {
  const body = readForm();
  pageLimit = body.max_pages || 1;
  fetchedCount = 0;

  const resp = await fetch("/api/crawl/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await resp.json();
  if (!resp.ok) {
    alert(data.error || "启动失败");
    return;
  }

  $("log").innerHTML = "";
  $("rows").innerHTML = "";
  $("empty").hidden = false;
  $("row-count").textContent = "0 条";

  startedAt = Date.now();
  setState("running");
  timer = setInterval(tick, 500);
  tick();
  setTimeout(loadSummary, 600);      // 等后端把 runs 记录写进去
}

function tick() {
  if (!startedAt) return;
  const seconds = Math.floor((Date.now() - startedAt) / 1000);
  const mm = String(Math.floor(seconds / 60)).padStart(2, "0");
  const ss = String(seconds % 60).padStart(2, "0");
  $("clock").textContent = `${mm}:${ss}`;
  if (seconds > 0) {
    $("rate-text").textContent = `${(fetchedCount / seconds).toFixed(2)} 页/秒`;
  }
}

function appendLog(level, message, time) {
  const box = $("log");
  $("log-empty")?.remove();
  const line = document.createElement("div");
  line.className = "line " + (level === "WARN" ? "warn" : level === "ERROR" ? "error" : "");

  const stamp = document.createElement("span");
  stamp.className = "t";
  stamp.textContent = time || "";

  const badge = document.createElement("span");
  badge.className = "lv";
  badge.textContent = level;

  const text = document.createElement("span");
  text.className = "m";
  text.textContent = message;

  line.append(stamp, badge, text);
  box.appendChild(line);
  while (box.childElementCount > 500) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function addRow(row, prepend = true) {
  const tbody = $("rows");
  const tr = document.createElement("tr");
  [row.title, row.authors, row.publish_date, row.site, row.url].forEach((value, index) => {
    const td = document.createElement("td");
    if (index === 0) {
      const version = Number(row.version || 1);
      const isChanged = row.change === "changed" || version > 1;
      const isNew = row.change ? row.change === "new" : (latestRunId && row.run_id === latestRunId && version <= 1);
      if (isChanged || isNew) {
        const badge = document.createElement("span");
        badge.className = isChanged ? "badge-changed" : "badge-new";
        badge.textContent = isChanged ? "变" : "新";
        badge.title = isChanged ? `内容已变更（第 ${version} 版）` : "本次新增";
        td.appendChild(badge);
      }
    }
    td.appendChild(document.createTextNode(value || "—"));
    td.title = value || "";
    if (index === 4) td.className = "url";
    tr.appendChild(td);
  });
  tr._row = row;
  tr.classList.add("clickable");
  if (prepend) tbody.prepend(tr);
  else tbody.appendChild(tr);
  $("empty").hidden = tbody.childElementCount > 0;
  $("row-count").textContent = `${tbody.childElementCount} 条`;
}

function updateStats(stats) {
  for (const key of ["fetched", "queued", "failed", "dup", "blocked", "pdf", "changed", "unchanged"]) {
    const el = $(`s-${key}`);
    if (el) el.textContent = stats[key] ?? 0;
  }
  fetchedCount = Number(stats.fetched || 0);
  const processed = fetchedCount + Number(stats.changed || 0) + Number(stats.unchanged || 0);
  const percent = Math.min(100, (processed / Math.max(pageLimit, 1)) * 100);
  $("progress-bar").style.width = `${percent}%`;
  $("progress-text").textContent = `${processed} / ${pageLimit}`;
}

async function loadSummary() {
  try {
    const resp = await fetch("/api/summary");
    const summary = await resp.json();
    latestRunId = summary.latest_run_id || 0;
    $("db-meta").textContent = `data/crawl.db · ${summary.total} 条`;
    $("new-hint").textContent =
      `本次新增 ${summary.new_in_latest || 0} · 变更 ${summary.changed_in_latest || 0}`;

    const last = summary.last_run;
    if (last && last.id) {                       // 空闲时显示上一次运行的结果
      $("s-fetched").textContent = last.fetched ?? 0;
      $("s-failed").textContent = last.failed ?? 0;
      $("s-changed").textContent = last.changed ?? 0;
      $("s-dup").textContent = last.dup ?? 0;
      $("s-pdf").textContent = last.pdf ?? 0;
      $("s-unchanged").textContent = last.unchanged ?? 0;
      if (last.max_pages) {
        pageLimit = last.max_pages;
        const processed = (last.fetched || 0) + (last.changed || 0) + (last.unchanged || 0);
        $("progress-text").textContent = `${processed} / ${last.max_pages}`;
        $("progress-bar").style.width = `${Math.min(100, (processed / last.max_pages) * 100)}%`;
      }
    }
  } catch {
    /* 服务没起来时静默，避免刷屏报错 */
  }
}

async function loadSites() {
  try {
    const resp = await fetch("/api/sites");
    const sites = await resp.json();
    const select = $("site-filter");
    const current = select.value;
    select.innerHTML = '<option value="">全部站点</option>';
    sites.forEach((site) => {
      const option = document.createElement("option");
      option.value = site;
      option.textContent = site;
      select.appendChild(option);
    });
    select.value = current;
  } catch {
    /* 同上 */
  }
}

async function loadResults() {
  const params = new URLSearchParams({ limit: "100" });
  const keyword = $("search").value.trim();
  const site = $("site-filter").value;
  if (keyword) params.set("keyword", keyword);
  if (site) params.set("site", site);
  if ($("only-new").checked) params.set("only_new", "1");
  if ($("changed-only").checked) params.set("changed_only", "1");

  const resp = await fetch(`/api/results?${params.toString()}`);
  const rows = await resp.json();
  $("rows").innerHTML = "";
  rows.forEach((row) => addRow(row, false));      // 接口按 id 倒序，最新的就在最上面
  $("row-count").textContent = `${rows.length} 条`;
  $("empty").hidden = rows.length > 0;
}

function connectEvents() {
  const source = new EventSource("/api/events");
  source.onmessage = (event) => {
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch {
      return;
    }
    const data = payload.data;
    switch (payload.type) {
      case "log":
        appendLog(data.level, data.msg, data.time);
        break;
      case "page":
        addRow(data);
        break;
      case "stats":
        updateStats(data);
        break;
      case "state":
        setState(data);
        break;
      case "done":
        appendLog("INFO", "本轮采集结束", "");
        loadSummary();
        loadSites();
        loadResults();
        break;
      default:
        break;
    }
  };
}

function renderVersions(row, versions) {
  if (!versions.length) {
    return '<p class="hint">还没有版本记录</p>';
  }
  const items = versions
    .map(
      (item) => `
      <li>
        <span class="ver">v${item.version}</span>
        <span class="ver-time">${item.created_at || ""}</span>
        <div class="ver-title">${item.title || "（无标题）"}</div>
        <div class="ver-date">${item.publish_date || "无日期"}</div>
      </li>`
    )
    .join("");
  return `<ol class="versions">${items}</ol>`;
}

async function showDetail(row) {
  const body = $("detail-body");
  body.innerHTML = `
    <h4>${row.title || "（无标题）"}</h4>
    <dl>
      <dt>URL</dt><dd class="mono">${row.url}</dd>
      <dt>站点</dt><dd>${row.site || "—"}</dd>
      <dt>发表时间</dt><dd>${row.publish_date || "—"}</dd>
      <dt>作者</dt><dd>${row.authors || "—"}</dd>
      <dt>关键词</dt><dd>${row.keywords || "—"}</dd>
      <dt>版本</dt><dd>第 ${row.version || 1} 版（变更 ${row.change_count || 0} 次）</dd>
      <dt>首次 / 最近</dt><dd>${row.first_seen || "—"} / ${row.last_seen || "—"}</dd>
      <dt>摘要</dt><dd>${row.abstract || "—"}</dd>
    </dl>
    <h5>版本历史</h5>
    <div id="version-list"><p class="hint">加载中…</p></div>`;

  $("detail").hidden = false;

  try {
    const resp = await fetch(`/api/versions?url=${encodeURIComponent(row.url)}`);
    const versions = await resp.json();
    $("version-list").innerHTML = renderVersions(row, versions);
  } catch {
    $("version-list").innerHTML = '<p class="hint">版本历史加载失败</p>';
  }
}

$("rows").addEventListener("click", (event) => {
  const tr = event.target.closest("tr");
  if (tr && tr._row) showDetail(tr._row);
});

$("detail-close").addEventListener("click", () => { $("detail").hidden = true; });

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") $("detail").hidden = true;
});

document.querySelectorAll(".presets .chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    $("interval").value = chip.dataset.interval;
    $("workers").value = chip.dataset.workers;
  });
});

$("btn-start").addEventListener("click", startCrawl);

$("btn-pause").addEventListener("click", async () => {
  const paused = $("state-pill").classList.contains("paused");
  await post(paused ? "/api/crawl/resume" : "/api/crawl/pause");
  setState(paused ? "running" : "paused");
});

$("btn-stop").addEventListener("click", async () => {
  await post("/api/crawl/stop");
  setState("stopping");
});

$("btn-clear").addEventListener("click", async () => {
  if (!confirm("确定清空数据库里的全部结果吗？此操作不可撤销。")) return;
  await post("/api/clear");
  $("rows").innerHTML = "";
  $("row-count").textContent = "0 条";
  $("empty").hidden = false;
  appendLog("INFO", "已清空结果", "");
  loadSummary();
});

$("search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadResults, 250);
});

$("site-filter").addEventListener("change", loadResults);
$("only-new").addEventListener("change", loadResults);
$("changed-only").addEventListener("change", loadResults);

async function openFromHash() {
  const match = location.hash.match(/^#url=(.+)$/);
  if (!match) return;
  const target = decodeURIComponent(match[1]);
  const resp = await fetch(`/api/results?limit=20&keyword=${encodeURIComponent(target)}`);
  const rows = await resp.json();
  const hit = rows.find((row) => row.url === target);
  if (hit) showDetail(hit);
}

loadSites();
loadResults();
loadSummary();
setState("idle");
openFromHash();
connectEvents();
