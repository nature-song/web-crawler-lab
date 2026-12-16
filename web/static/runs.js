/* 运行记录：/api/runs 列表，展示每次采集的参数与统计。 */
(function () {
  const { $ } = window.WB;

  function formatElapsed(ms) {
    const value = Number(ms || 0) / 1000;
    return value >= 60 ? `${(value / 60).toFixed(1)} 分` : `${value.toFixed(1)} 秒`;
  }

  function cell(text, className) {
    const td = document.createElement("td");
    td.textContent = text;
    if (className) td.className = className;
    return td;
  }

  async function load() {
    let runs;
    try {
      runs = await (await fetch("/api/runs?limit=50")).json();
    } catch (err) {
      window.WB.toast("运行记录加载失败：" + err.message, "error");
      return;
    }
    const tbody = $("runs-rows");
    tbody.innerHTML = "";
    $("runs-empty").hidden = runs.length > 0;
    $("runs-count").textContent = `共 ${runs.length} 次`;
    runs.forEach((run) => {
      const tr = document.createElement("tr");
      const cells = [
        [run.id, "mono"],
        [run.started_at || "—"],
        [run.finished_at || "进行中"],
        [run.strategy || "—", "upper"],
        [run.seeds || "—", "seeds"],
        [run.max_depth ?? "—"],
        [run.max_pages ?? "—"],
        [run.fetched ?? 0, "num accent"],
        [run.changed ?? 0, "num warn"],
        [run.unchanged ?? 0, "num"],
        [run.failed ?? 0, "num bad"],
        [run.dup ?? 0, "num"],
        [run.pdf ?? 0, "num"],
        [formatElapsed(run.elapsed_ms), "num"],
      ];
      cells.forEach(([value, className]) => tr.appendChild(cell(value, className)));
      tbody.appendChild(tr);
    });
  }

  load();
})();
