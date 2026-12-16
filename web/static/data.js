/* 数据页：筛选、表格、详情抽屉、按当前筛选导出。 */
(function () {
  const { $, esc } = window.WB;

  let searchTimer = null;
  let latestRunId = 0;

  function currentFilters() {
    return {
      keyword: $("search").value.trim(),
      site: $("site-filter").value,
      only_new: $("only-new").checked,
      changed_only: $("changed-only").checked,
    };
  }

  function syncExportLink() {
    const params = new URLSearchParams();
    const f = currentFilters();
    if (f.keyword) params.set("keyword", f.keyword);
    if (f.site) params.set("site", f.site);
    if (f.only_new) params.set("only_new", "1");
    if (f.changed_only) params.set("changed_only", "1");
    const query = params.toString();
    $("export-link").href = "/api/export.csv" + (query ? `?${query}` : "");
  }

  function addRow(row, append) {
    const tbody = $("rows");
    const tr = document.createElement("tr");
    const cells = [row.title, row.authors, row.publish_date, row.site, row.url];
    cells.forEach((value, index) => {
      const td = document.createElement("td");
      if (index === 0) {
        if (row.category) {
          const tag = document.createElement("span");
          tag.className = "badge neutral";
          tag.textContent = row.category;
          td.appendChild(tag);
        }
        const version = Number(row.version || 1);
        const isChanged = row.change === "changed" || version > 1;
        const isNew = row.change ? row.change === "new"
          : (latestRunId && row.run_id === latestRunId && version <= 1);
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
    tr.className = "clickable";
    if (append) tbody.appendChild(tr); else tbody.prepend(tr);
    $("empty").hidden = tbody.childElementCount > 0;
    $("row-count").textContent = `${tbody.childElementCount} 条`;
  }

  async function loadSites() {
    try {
      const sites = await (await fetch("/api/sites")).json();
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
    } catch { /* 忽略 */ }
  }

  async function loadResults() {
    const params = new URLSearchParams({ limit: "200" });
    const f = currentFilters();
    if (f.keyword) params.set("keyword", f.keyword);
    if (f.site) params.set("site", f.site);
    if (f.only_new) params.set("only_new", "1");
    if (f.changed_only) params.set("changed_only", "1");
    syncExportLink();
    try {
      const rows = await (await fetch(`/api/results?${params.toString()}`)).json();
      $("rows").innerHTML = "";
      rows.forEach((row) => addRow(row, true));
      $("row-count").textContent = `${rows.length} 条`;
      $("empty").hidden = rows.length > 0;
    } catch (err) {
      window.WB.toast("加载失败：" + err.message, "error");
    }
  }

  async function loadMeta() {
    try {
      const summary = await (await fetch("/api/summary")).json();
      latestRunId = summary.latest_run_id || 0;
    } catch { /* 忽略 */ }
  }

  function renderVersions(versions) {
    if (!versions.length) return '<p class="hint">还没有版本记录</p>';
    const items = versions.map((item) => `
      <li>
        <span class="ver">v${esc(item.version)}</span>
        <span class="ver-time">${esc(item.created_at || "")}</span>
        <div class="ver-title">${esc(item.title || "（无标题）")}</div>
        <div class="ver-date">${esc(item.publish_date || "无日期")}</div>
      </li>`).join("");
    return `<ol class="versions">${items}</ol>`;
  }

  async function showDetail(row) {
    $("detail-body").innerHTML = `
      <h4>${esc(row.title || "（无标题）")}</h4>
      <dl>
        <dt>URL</dt><dd class="mono">${esc(row.url)}</dd>
        <dt>站点</dt><dd>${esc(row.site || "—")}</dd>
        <dt>发表时间</dt><dd>${esc(row.publish_date || "—")}</dd>
        <dt>作者</dt><dd>${esc(row.authors || "—")}</dd>
        <dt>关键词</dt><dd>${esc(row.keywords || "—")}</dd>
        <dt>版本</dt><dd>第 ${esc(row.version || 1)} 版（变更 ${esc(row.change_count || 0)} 次）</dd>
        <dt>首次 / 最近</dt><dd>${esc(row.first_seen || "—")} / ${esc(row.last_seen || "—")}</dd>
        <dt>摘要</dt><dd>${esc(row.abstract || "—")}</dd>
        <dt>AI 总结</dt><dd>${esc(row.summary || "（还没有 AI 总结，点击右上角「AI 总结新增/变更」）")}</dd>
        <dt>AI 分类</dt><dd>${esc(row.category || "—")}</dd>
        <dt>正文摘录</dt><dd>${esc(row.excerpt || "—")}</dd>
      </dl>
      <h5>版本历史</h5>
      <div id="version-list"><p class="hint">加载中…</p></div>`;
    $("detail").hidden = false;
    try {
      const versions = await (await fetch(`/api/versions?url=${encodeURIComponent(row.url)}`)).json();
      $("version-list").innerHTML = renderVersions(versions);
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

  $("btn-ai").addEventListener("click", async () => {
    const btn = $("btn-ai");
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = "AI 总结中…";
    $("ai-status").textContent = "正在调用 AI 接口，一次最多 5 页…";
    try {
      const data = await window.WB.postJson("/api/ai/summarize", { limit: 5 });
      if (data.processed === 0 && data.failed === 0) {
        $("ai-status").textContent = "所有页面都已总结";
        window.WB.toast("没有待总结的新增/变更页面");
      } else if (data.failed > 0) {
        $("ai-status").textContent = `成功 ${data.processed}，失败 ${data.failed}，剩余 ${data.remaining}`;
        window.WB.toast(`总结成功 ${data.processed} 条，失败 ${data.failed} 条：${data.errors[0] || ""}`, "error");
      } else {
        $("ai-status").textContent = `成功 ${data.processed}，剩余 ${data.remaining}`;
        window.WB.toast(`已总结 ${data.processed} 条，剩余 ${data.remaining} 条`);
      }
      await loadResults();
    } catch (err) {
      $("ai-status").textContent = "";
      window.WB.toast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = label;
    }
  });

  fetch("/api/settings").then((r) => r.json()).then((s) => {
    if (!s.ai_configured) $("ai-status").textContent = "AI 未配置：请先到「设置」页填写接口";
  }).catch(() => {});

  loadMeta().then(() => {
    loadSites();
    loadResults();
    openFromHash();
  });
})();
