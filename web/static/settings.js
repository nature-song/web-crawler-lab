/* 设置页：读写采集默认参数与 AI 接口配置。 */
(function () {
  const { $, postJson, toast } = window.WB;

  const BASE_HINT = {
    openai: "留空使用 OpenAI 默认地址；DeepSeek 可填 https://api.deepseek.com/v1，中转站填它给的 https://…/v1",
    anthropic: "留空使用 Anthropic 默认地址 https://api.anthropic.com/v1；中转站填它给的地址",
  };

  function fill(data) {
    $("s-strategy").value = data.strategy || "bfs";
    $("s-max-depth").value = data.max_depth;
    $("s-max-pages").value = data.max_pages;
    $("s-workers").value = data.workers;
    $("s-interval").value = data.interval;
    $("s-same-domain").checked = Boolean(data.same_domain);
    $("s-respect-robots").checked = Boolean(data.respect_robots);

    $("ai-protocol").value = data.ai_protocol || "openai";
    $("ai-base-url").value = data.ai_base_url || "";
    $("ai-model").value = data.ai_model || "";
    $("ai-base-hint").textContent = BASE_HINT[$("ai-protocol").value] || BASE_HINT.openai;
    $("ai-base-url").placeholder = $("ai-protocol").value === "anthropic"
      ? "https://api.anthropic.com/v1"
      : "https://api.deepseek.com/v1";
    $("ai-api-key").value = "";

    if (data.ai_key_saved) {
      $("ai-key-hint").textContent = "已保存 Key（不会回显；留空表示继续使用它）";
    } else if (data.ai_env_key) {
      $("ai-key-hint").textContent = "未保存，但检测到环境变量 DEEPSEEK_API_KEY，可直接使用";
    } else {
      $("ai-key-hint").textContent = "尚未保存 Key";
    }

    const ai = $("info-ai");
    if (!data.ai_configured) {
      ai.textContent = "未配置";
      ai.className = "badge neutral";
    } else {
      ai.textContent = data.ai_key_saved ? "已配置（设置页 Key）" : "已配置（环境变量）";
      ai.className = "badge new";
    }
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
      ai_protocol: $("ai-protocol").value,
      ai_base_url: $("ai-base-url").value.trim(),
      ai_model: $("ai-model").value.trim(),
      ai_api_key: $("ai-api-key").value.trim(),
    };
  }

  function aiForm() {
    return {
      ai_protocol: $("ai-protocol").value,
      ai_base_url: $("ai-base-url").value.trim(),
      ai_model: $("ai-model").value.trim(),
      ai_api_key: $("ai-api-key").value.trim(),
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

  $("ai-protocol").addEventListener("change", () => {
    $("ai-base-hint").textContent = BASE_HINT[$("ai-protocol").value] || "";
    $("ai-base-url").placeholder = $("ai-protocol").value === "anthropic"
      ? "https://api.anthropic.com/v1"
      : "https://api.deepseek.com/v1";
  });

  $("btn-save").addEventListener("click", async () => {
    try {
      const result = await postJson("/api/settings", collect());
      fill(result.settings);
      $("save-hint").textContent = "已保存，工作台将默认使用这些参数";
      toast("设置已保存");
    } catch (err) {
      $("save-hint").textContent = "";
      toast(err.message, "error");
    }
  });

  $("btn-ai-test").addEventListener("click", async () => {
    const hint = $("ai-test-hint");
    const btn = $("btn-ai-test");
    hint.textContent = "正在请求接口…";
    btn.disabled = true;
    try {
      const data = await postJson("/api/ai/test", aiForm());
      hint.textContent = `连接成功，模型回复：${data.reply || "（空）"}`;
      toast("AI 接口连接成功");
    } catch (err) {
      hint.textContent = `连接失败：${err.message}`;
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  $("btn-clear-key").addEventListener("click", async () => {
    if (!confirm("确定清除已保存的 API Key 吗？")) return;
    try {
      const result = await postJson("/api/settings", { clear_ai_key: true });
      fill(result.settings);
      toast("已清除保存的 Key");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  load();
})();
