/* 看板：拉 /api/dashboard，用纯 SVG 画三张图 + 最近变更列表。 */
(function () {
  const { $, esc } = window.WB;

  const FIELD_LABELS = {
    title: "标题", authors: "作者", abstract: "摘要",
    keywords: "关键词", publish_date: "发表时间", url: "URL",
  };

  function emptyHint(text) {
    return `<div class="empty small"><span>${esc(text)}</span></div>`;
  }

  function renderSites(sites) {
    const box = $("chart-sites");
    if (!sites.length) { box.innerHTML = emptyHint("暂无站点数据"); return; }
    const max = Math.max(...sites.map((item) => item.count), 1);
    const rowHeight = 34;
    const height = sites.length * rowHeight + 8;
    const width = 560;
    const labelWidth = 150;
    const valueWidth = 48;
    const trackWidth = width - labelWidth - valueWidth - 16;
    const rows = sites.map((item, index) => {
      const y = index * rowHeight + 6;
      const barWidth = Math.max(2, (item.count / max) * trackWidth);
      return `
        <text x="0" y="${y + 16}" class="svg-label">${esc(item.site)}</text>
        <rect x="${labelWidth}" y="${y + 4}" width="${trackWidth}" height="14" rx="7" class="svg-track"></rect>
        <rect x="${labelWidth}" y="${y + 4}" width="${barWidth.toFixed(1)}" height="14" rx="7" class="svg-bar"></rect>
        <text x="${width - 4}" y="${y + 16}" text-anchor="end" class="svg-value">${esc(item.count)}</text>`;
    }).join("");
    box.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="站点分布">${rows}</svg>`;
  }

  function renderDaily(daily) {
    const box = $("chart-daily");
    if (!daily.length) { box.innerHTML = emptyHint("暂无每日数据"); return; }
    const width = 560;
    const height = 220;
    const left = 30;
    const right = 10;
    const top = 16;
    const bottom = 40;
    const chartW = width - left - right;
    const chartH = height - top - bottom;
    const max = Math.max(...daily.map((d) => Math.max(d.new, d.changed)), 1);
    const slot = chartW / daily.length;
    const barW = Math.min(12, slot * 0.32);
    const bars = daily.map((d, i) => {
      const cx = left + slot * i + slot / 2;
      const newH = (d.new / max) * chartH;
      const chgH = (d.changed / max) * chartH;
      const label = d.day.slice(5);
      const showLabel = daily.length <= 7 || i % Math.ceil(daily.length / 7) === 0;
      return `
        <rect x="${(cx - barW - 1).toFixed(1)}" y="${(top + chartH - newH).toFixed(1)}"
              width="${barW.toFixed(1)}" height="${newH.toFixed(1)}" rx="2" class="svg-bar"></rect>
        <rect x="${(cx + 1).toFixed(1)}" y="${(top + chartH - chgH).toFixed(1)}"
              width="${barW.toFixed(1)}" height="${chgH.toFixed(1)}" rx="2" class="svg-bar warn"></rect>
        ${showLabel ? `<text x="${cx.toFixed(1)}" y="${height - 14}" text-anchor="middle" class="svg-tick">${esc(label)}</text>` : ""}`;
    }).join("");
    box.innerHTML = `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="每日新增与变更">${bars}</svg>
      <div class="legend">
        <span><i class="dot accent"></i>新增</span>
        <span><i class="dot warn"></i>变更</span>
      </div>`;
  }

  function renderCompleteness(items) {
    const box = $("chart-completeness");
    if (!items.length) { box.innerHTML = emptyHint("暂无数据"); return; }
    const rowHeight = 34;
    const width = 560;
    const height = items.length * rowHeight + 8;
    const labelWidth = 80;
    const valueWidth = 120;
    const trackWidth = width - labelWidth - valueWidth;
    const rows = items.map((item, index) => {
      const y = index * rowHeight + 6;
      const percent = Math.round(item.rate * 1000) / 10;
      const barWidth = Math.max(2, item.rate * trackWidth);
      return `
        <text x="0" y="${y + 16}" class="svg-label">${esc(FIELD_LABELS[item.field] || item.field)}</text>
        <rect x="${labelWidth}" y="${y + 4}" width="${trackWidth}" height="14" rx="7" class="svg-track"></rect>
        <rect x="${labelWidth}" y="${y + 4}" width="${barWidth.toFixed(1)}" height="14" rx="7" class="svg-bar"></rect>
        <text x="${width - 4}" y="${y + 16}" text-anchor="end" class="svg-value">${percent}%</text>`;
    }).join("");
    box.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="字段完整率">${rows}</svg>`;
  }

  function renderRecent(items) {
    const box = $("recent-changes");
    if (!items.length) { box.innerHTML = emptyHint("还没有内容变更"); return; }
    box.innerHTML = items.map((item) => `
      <a class="recent-item" href="/data#url=${encodeURIComponent(item.url)}">
        <span class="recent-title">${esc(item.title || "（无标题）")}</span>
        <span class="recent-meta">${esc(item.site || "")} · v${esc(item.version)} · ${esc(item.last_seen || "")}</span>
      </a>`).join("");
  }

  async function load() {
    try {
      const data = await (await fetch("/api/dashboard")).json();
      $("d-total").textContent = data.total;
      $("d-success").textContent = `${Math.round((data.success_rate || 0) * 100)}%`;
      $("d-changed").textContent = data.runs.changed;
      $("d-runs").textContent = data.runs.count;
      renderSites(data.sites);
      renderDaily(data.daily);
      renderCompleteness(data.completeness);
      renderRecent(data.recent_changes);
    } catch (err) {
      window.WB.toast("看板加载失败：" + err.message, "error");
    }
  }

  load();
})();
