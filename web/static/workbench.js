/* 工作台：表单 → API → SSE 事件 → 更新进度/日志。 */
(function () {
  const { $, postJson, setPill, toast, STATE_TEXT } = window.WB;

  let startedAt = 0;
  let timer = null;
  let pageLimit = 50;
  let fetchedCount = 0;

  function applyState(state) {
    setPill(state);
    const busy = state === "running" || state === "paused" || state === "stopping";
    $("btn-start").disabled = busy;
    $("btn-pause").disabled = !(state === "running" || state === "paused");
    $("btn-stop").disabled = !(state === "running" || state === "paused");
    $("btn-clear").disabled = state === "running" || state === "stopping";
    $("btn-pause").textContent = state === "paused" ? "继续" : "暂停";
    $("progress-hint").textContent =
      { idle: "未开始", running: "采集中", paused: "已暂停", stopping: "收尾中", finished: "已完成" }[state] || "";
    if (!busy && timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  function readForm() {
    const strategyEl = document.querySelector('input[name="strategy"]:checked');
    return {
      seeds: $("seeds").value,
      strategy: strategyEl ? strategyEl.value : "bfs",
      max_depth: Number($("max_depth").value),
      max_pages: Number($("max_pages").value),
      workers: Number($("workers").value),
      interval: Number($("interval").value),
      same_domain: $("same_domain").checked,
      respect_robots: $("respect_robots").checked,
    };
  }

  async function loadSettings() {
    try {
      const data = await (await fetch("/api/settings")).json();
      const radio = document.querySelector(`input[name="strategy"][value="${data.strategy}"]`);
      if (radio) radio.checked = true;
      $("max_depth").value = data.max_depth;
      $("max_pages").value = data.max_pages;
      $("workers").value = data.workers;
      $("interval").value = data.interval;
      $("same_domain").checked = Boolean(data.same_domain);
      $("respect_robots").checked = Boolean(data.respect_robots);
    } catch { /* 用页面默认值 */ }
  }

  function tick() {
    if (!startedAt) return;
    const seconds = Math.floor((Date.now() - startedAt) / 1000);
    $("clock").textContent =
      `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
    if (seconds > 0) $("rate-text").textContent = `${(fetchedCount / seconds).toFixed(2)} 页/秒`;
  }

  async function startCrawl() {
    const body = readForm();
    pageLimit = body.max_pages || 1;
    fetchedCount = 0;
    try {
      await postJson("/api/crawl/start", body);
    } catch (err) {
      toast(err.message, "error");
      return;
    }
    logEntries = [];
    renderLogs();
    startedAt = Date.now();
    applyState("running");
    timer = setInterval(tick, 500);
    tick();
    setTimeout(loadSummary, 600);
  }

  let logEntries = [];

  function logVisible(entry) {
    const mode = $("log-level").value;
    if (mode === "warn" && !["WARN", "ERROR"].includes(entry.level)) return false;
    if (mode === "key" && entry.msg.startsWith("抓取成功")) return false;
    const keyword = $("log-search").value.trim().toLowerCase();
    if (keyword && !entry.msg.toLowerCase().includes(keyword)) return false;
    return true;
  }

  function renderLogs() {
    const box = $("log");
    box.innerHTML = "";
    if (!logEntries.length) {
      const empty = document.createElement("div");
      empty.id = "log-empty";
      empty.className = "empty";
      empty.textContent = "开始采集后，这里会实时滚动日志";
      box.appendChild(empty);
      return;
    }
    const visible = logEntries.filter(logVisible);
    if (!visible.length) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "当前筛选条件下没有日志";
      box.appendChild(empty);
      return;
    }
    const fragment = document.createDocumentFragment();
    visible.forEach((entry) => {
      const line = document.createElement("div");
      line.className = "line " + (entry.level === "WARN" ? "warn" : entry.level === "ERROR" ? "error" : "");
      const stamp = document.createElement("span");
      stamp.className = "t";
      stamp.textContent = entry.time || "";
      const badge = document.createElement("span");
      badge.className = "lv " + String(entry.level || "").toLowerCase();
      badge.textContent = entry.level;
      const text = document.createElement("span");
      text.className = "m";
      text.textContent = entry.msg;
      line.append(stamp, badge, text);
      fragment.appendChild(line);
    });
    box.appendChild(fragment);
    box.scrollTop = box.scrollHeight;
  }

  function appendLog(level, message, time) {
    logEntries.push({ level: String(level || "INFO"), msg: String(message || ""), time: time || "" });
    while (logEntries.length > 500) logEntries.shift();
    renderLogs();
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
      const summary = await (await fetch("/api/summary")).json();
      $("new-hint").textContent =
        `本次新增 ${summary.new_in_latest || 0} · 变更 ${summary.changed_in_latest || 0}`;
      const last = summary.last_run;
      if (last && last.id && !timer) {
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
    } catch { /* 服务未就绪时静默 */ }
  }

  function connectEvents() {
    const source = new EventSource("/api/events");
    source.onmessage = (event) => {
      let payload;
      try { payload = JSON.parse(event.data); } catch { return; }
      const data = payload.data;
      switch (payload.type) {
        case "log":
          appendLog(data.level, data.msg, data.time);
          break;
        case "stats":
          updateStats(data);
          break;
        case "state":
          applyState(data);
          break;
        case "done":
          appendLog("INFO", "本轮采集结束", "");
          loadSummary();
          break;
        default:
          break;
      }
    };
  }

  $("btn-start").addEventListener("click", startCrawl);

  $("btn-pause").addEventListener("click", async () => {
    const paused = document.getElementById("state-pill").classList.contains("paused");
    try {
      await postJson(paused ? "/api/crawl/resume" : "/api/crawl/pause");
      applyState(paused ? "running" : "paused");
    } catch (err) { toast(err.message, "error"); }
  });

  $("btn-stop").addEventListener("click", async () => {
    try {
      await postJson("/api/crawl/stop");
      applyState("stopping");
    } catch (err) { toast(err.message, "error"); }
  });

  $("btn-clear").addEventListener("click", async () => {
    if (!confirm("确定清空数据库里的全部结果吗？此操作不可撤销。")) return;
    try {
      await postJson("/api/clear");
    } catch (err) {
      toast(err.message, "error");
      return;                      // 清空失败（如正在采集）时不动界面
    }
    $("s-fetched").textContent = "0";
    $("s-changed").textContent = "0";
    $("s-unchanged").textContent = "0";
    $("s-failed").textContent = "0";
    $("s-dup").textContent = "0";
    $("s-pdf").textContent = "0";
    appendLog("INFO", "已清空结果", "");
    toast("已清空全部结果");
    loadSummary();
  });

  document.querySelectorAll(".presets .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      $("interval").value = chip.dataset.interval;
      $("workers").value = chip.dataset.workers;
    });
  });

  $("log-level").addEventListener("change", renderLogs);
  $("log-search").addEventListener("input", renderLogs);

  loadSettings().then(loadSummary);
  applyState("idle");
  connectEvents();
})();
