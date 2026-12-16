/* 设置页：读写 /api/settings，展示环境信息。 */
(function () {
  const { $, postJson, toast } = window.WB;

  function fill(data) {
    $("s-strategy").value = data.strategy || "bfs";
    $("s-max-depth").value = data.max_depth;
    $("s-max-pages").value = data.max_pages;
    $("s-workers").value = data.workers;
    $("s-interval").value = data.interval;
    $("s-same-domain").checked = Boolean(data.same_domain);
    $("s-respect-robots").checked = Boolean(data.respect_robots);
    const ai = $("info-ai");
    ai.textContent = data.ai_configured ? "已配置 Key" : "未配置 Key";
    ai.className = "badge " + (data.ai_configured ? "new" : "neutral");
  }

  function collect() {
    return {
      strategy: $("s-strategy").value,
      max_depth: Number($("s-max-depth").value),
      max_pages: Number($("s-max-pages").value),
      workers: Number($("s-workers").value),
      interval: Number($("s-interval").value),
      same_domain: $("s-same-domain").checked,
      respect_robots: $("s-respect-robots").checked,
    };
  }

  async function load() {
    try {
      const data = await (await fetch("/api/settings")).json();
      fill(data);
    } catch (err) {
      toast("设置加载失败：" + err.message, "error");
    }
    try {
      const summary = await (await fetch("/api/summary")).json();
      $("info-total").textContent = `${summary.total} 条`;
      $("info-pdf").textContent = `${summary.pdf} 条`;
    } catch { /* 忽略 */ }
  }

  $("btn-save").addEventListener("click", async () => {
    try {
      await postJson("/api/settings", collect());
      $("save-hint").textContent = "已保存，工作台将默认使用这些参数";
      toast("设置已保存");
    } catch (err) {
      $("save-hint").textContent = "";
      toast(err.message, "error");
    }
  });

  load();
})();
