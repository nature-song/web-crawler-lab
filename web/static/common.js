/* 公共工具：DOM 选择、HTML 转义、请求封装、轻提示、全局状态胶囊。 */
(function () {
  const STATE_TEXT = {
    idle: "空闲", running: "运行中", paused: "已暂停", stopping: "停止中", finished: "已结束",
  };

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  let toastTimer = null;
  function toast(message, kind) {
    const box = $("toast");
    if (!box) return;
    box.textContent = message;
    box.className = "toast " + (kind || "ok");
    box.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { box.hidden = true; }, 3200);
  }

  async function postJson(url, body) {
    const options = { method: "POST" };
    if (body !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    const resp = await fetch(url, options);
    let data = {};
    try { data = await resp.json(); } catch { /* 非 JSON 响应 */ }
    if (!resp.ok) throw new Error(data.error || `请求失败（HTTP ${resp.status}）`);
    return data;
  }

  function setPill(state) {
    const pill = $("state-pill");
    if (!pill) return;
    pill.className = `status-pill ${state}`;
    const text = $("state-text");
    if (text) text.textContent = STATE_TEXT[state] || state;
  }

  // 非工作台页面没有 SSE，靠轮询保持顶部状态胶囊准确
  function pollHealth() {
    fetch("/api/health")
      .then((resp) => resp.json())
      .then((data) => setPill(data.state || "idle"))
      .catch(() => {});
  }

  window.WB = { $, esc, toast, postJson, setPill, STATE_TEXT };
  window.addEventListener("DOMContentLoaded", () => {
    if ($("log")) return;       // 工作台由 SSE 驱动状态
    pollHealth();
    setInterval(pollHealth, 5000);
  });
})();
