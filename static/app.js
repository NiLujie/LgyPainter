const state = {
  config: null,
  status: null,
  batches: [],
  taskFilter: "",
  mediaFilter: "",
  imageMode: "single",
  videoMode: "single",
  assistantOpen: false,
  token: localStorage.getItem("lgypainter_access_token") || "",
  poller: null,
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

function escapeHtml(value = "") {
  return String(value).replace(/[&<>'"]/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"})[char]);
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) headers.set("X-Access-Token", state.token);
  if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const response = await fetch(path, {...options, headers});
  if (response.status === 401) {
    $("#authModal").classList.add("open");
    throw new Error("需要访问口令");
  }
  let body = {};
  try { body = await response.json(); } catch { /* empty */ }
  if (!response.ok) throw new Error(body.detail || `请求失败 (${response.status})`);
  return body;
}

function toast(message, type = "") {
  const element = document.createElement("div");
  element.className = `toast ${type}`;
  element.textContent = message;
  $("#toastRegion").append(element);
  setTimeout(() => element.remove(), 4200);
}

function setButtonLoading(button, loading, text = "处理中…") {
  if (!button.dataset.label) button.dataset.label = button.querySelector("span")?.textContent || button.textContent;
  button.disabled = loading;
  const span = button.querySelector("span");
  if (span) span.textContent = loading ? text : button.dataset.label;
}

function statusLabel(status) {
  return ({queued:"排队中", running:"生成中", completed:"已完成", partial:"部分失败", failed:"生成失败", cancelled:"已停止"})[status] || status;
}

function progress(batch) {
  const done = batch.succeeded + batch.failed + batch.cancelled;
  return batch.total ? Math.round(done / batch.total * 100) : 0;
}

function formatTime(timestamp) {
  if (!timestamp) return "—";
  return new Intl.DateTimeFormat("zh-CN", {month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit"}).format(new Date(timestamp * 1000));
}

function switchView(name) {
  if (name === "batch") name = "create";
  $$(".view").forEach(view => view.classList.toggle("active", view.id === `view-${name}`));
  $$(".nav-item").forEach(item => item.classList.toggle("active", item.dataset.view === name));
  $("#pageTitle").textContent = ({create:"图片创作", video:"视频创作", tasks:"任务中心", system:"系统状态"})[name];
  location.hash = name;
  $(".sidebar").classList.remove("open");
  if (name === "tasks") loadBatches();
  if (name === "system") loadStatus();
  updateAssistantContext();
}

function currentMedia() {
  return location.hash.slice(1) === "video" ? "video" : "image";
}

function assistantPrompt() {
  const subject = $("#assistantSubject").value.trim();
  if (!subject) return "";
  const values = {
    intent: $("#assistantIntent").value,
    scene: $("#assistantScene").value,
    style: $("#assistantStyle").value,
    lighting: $("#assistantLighting").value,
    composition: $("#assistantComposition").value,
    motion: $("#assistantMotion").value,
  };
  const parts = [subject, values.intent, values.scene, values.style, values.lighting, values.composition];
  if (currentMedia() === "video") parts.push(values.motion, "画面自然连贯，细节清晰");
  else parts.push("画面干净，细节丰富，高质量");
  return parts.filter(Boolean).join("，") + "。";
}

function updateAssistantPreview() {
  const prompt = assistantPrompt();
  $("#assistantPreview").textContent = prompt || "填写“想表达什么”，这里会生成可编辑的 Prompt。";
}

function updateAssistantContext() {
  const video = currentMedia() === "video";
  $("#assistantMediaIcon").textContent = video ? "🎬" : "📷";
  $("#assistantMediaLabel").textContent = video ? "视频创作" : "图片创作";
  $("#assistantMediaHint").textContent = video ? "将应用到视频 Prompt" : "将应用到图片 Prompt";
  $$(".assistant-video-field").forEach(field => field.classList.toggle("hidden", !video));
  updateAssistantPreview();
}

function setAssistantOpen(open) {
  state.assistantOpen = open;
  $("#promptAssistant").classList.toggle("open", open);
  $("#promptAssistant").setAttribute("aria-hidden", String(!open));
  $("#promptAssistantTrigger").setAttribute("aria-expanded", String(open));
}

function resetAssistant() {
  ["#assistantSubject", "#assistantScene", "#assistantIntent", "#assistantStyle", "#assistantLighting", "#assistantComposition", "#assistantMotion"].forEach(selector => {
    const element = $(selector);
    element.value = "";
  });
  updateAssistantPreview();
}

async function copyAssistantPrompt() {
  const prompt = assistantPrompt();
  if (!prompt) return toast("请先填写想表达的内容", "error");
  try { await navigator.clipboard.writeText(prompt); toast("Prompt 已复制", "success"); }
  catch { toast("浏览器未允许复制，请从预览中手动复制", "error"); }
}

function applyAssistantPrompt() {
  const prompt = assistantPrompt();
  if (!prompt) return toast("请先填写想表达的内容", "error");
  if (currentMedia() === "video") {
    setVideoMode("single");
    $("#videoPrompt").value = prompt;
    $("#videoPromptCount").textContent = prompt.length;
    updateVideoEstimate();
  } else {
    setImageMode("single");
    $("#quickPrompt").value = prompt;
    $("#quickPromptCount").textContent = prompt.length;
    updateImageEstimate();
  }
  toast("Prompt 已应用，可继续调整参数后创建任务", "success");
}

function fillVideoModels() {
  const select = $("#videoModel");
  const groups = {seedance2:"Seedance 2", sora:"Sora", gemini:"Gemini", veo:"Veo", grok:"Grok"};
  select.innerHTML = Object.entries(groups).map(([family, label]) => {
    const options = Object.entries(state.config.video_models)
      .filter(([, capability]) => capability.family === family)
      .map(([model, capability]) => `<option value="${escapeHtml(model)}">${escapeHtml(capability.label)}</option>`).join("");
    return options ? `<optgroup label="${label}">${options}</optgroup>` : "";
  }).join("");
  select.addEventListener("change", updateVideoModelFields);
  updateVideoModelFields();
}

function updateVideoModelFields() {
  const capability = state.config.video_models[$("#videoModel").value];
  if (!capability) return;
  const seconds = Array.isArray(capability.seconds)
    ? capability.seconds
    : Array.from({length: capability.seconds.max - capability.seconds.min + 1}, (_, index) => capability.seconds.min + index);
  $("#videoSeconds").innerHTML = seconds.map(value => `<option value="${value}">${value} 秒</option>`).join("");
  $("#videoSize").innerHTML = capability.sizes.map(value => `<option value="${value}">${value}</option>`).join("");
  const resolutions = capability.resolutions || [];
  $("#videoResolutionField").classList.toggle("hidden", !resolutions.length);
  $("#videoResolution").innerHTML = resolutions.map(value => `<option value="${value}">${value}</option>`).join("");
  const seedance = capability.family === "seedance2";
  $("#videoAudioField").classList.toggle("hidden", !seedance);
  if (!seedance) $("#videoGenerateAudio").checked = false;
  const secondsText = Array.isArray(capability.seconds)
    ? capability.seconds.join(" / ")
    : `${capability.seconds.min}–${capability.seconds.max}`;
  $("#videoCapabilityText").innerHTML = `<span>${escapeHtml(capability.label)}</span><p>${secondsText} 秒 · ${escapeHtml(capability.sizes.join(" / "))}${seedance ? " · 可生成音频" : ""}</p>`;
  updateVideoEstimate();
}

function fillModels(modelSelect, sizeSelect) {
  modelSelect.innerHTML = Object.keys(state.config.models).map(model => `<option value="${escapeHtml(model)}">${escapeHtml(model)}</option>`).join("");
  const update = () => {
    sizeSelect.innerHTML = state.config.models[modelSelect.value].map(size => `<option value="${size}">${size}</option>`).join("");
  };
  modelSelect.addEventListener("change", update);
  update();
}

async function loadConfig() {
  state.config = await api("/api/config");
  $("#versionText").textContent = `v${state.config.version}`;
  fillModels($("#quickModel"), $("#quickSize"));
  fillVideoModels();
  if (state.config.auth_required) {
    try { await api("/api/session/verify", {method:"POST"}); }
    catch { $("#authModal").classList.add("open"); }
  }
}

async function loadStatus() {
  try {
    state.status = await api("/api/status");
    const pool = state.status.key_pool;
    $("#sidebarPoolText").textContent = `${pool.available}/${pool.total} 可用`;
    $("#sidebarStatusDot").className = `status-dot ${pool.available ? "online" : "warning"}`;
    $("#liveStatus").textContent = pool.available ? "系统就绪" : "Key 池等待中";
    renderSystem(pool);
  } catch (error) {
    $("#sidebarPoolText").textContent = "连接异常";
    $("#sidebarStatusDot").className = "status-dot warning";
  }
}

function renderSystem(pool) {
  $("#systemMetrics").innerHTML = [
    [pool.total,"总 Key"], [pool.available,"可用"], [pool.busy,"忙碌"], [pool.cooling_down + pool.disabled,"异常"]
  ].map(([value,label]) => `<div class="metric-box"><strong>${value}</strong><span>${label}</span></div>`).join("");
  const states = state.status?.key_states || [];
  $("#keyGrid").innerHTML = states.length ? states.map(key => {
    const keyState = !key.enabled ? "disabled" : key.cooling_down ? "cooling" : "";
    return `<div class="key-card"><div class="key-card-top"><strong>${escapeHtml(key.key_id)}</strong><i class="key-state ${keyState}"></i></div><p><span>${key.inflight}/${key.max_concurrency} 占用</span><span>${key.successes} 成功 · ${key.failures} 失败</span></p></div>`;
  }).join("") : `<div class="muted">暂无 Key 状态</div>`;
}

async function loadBatches() {
  try {
    const params = new URLSearchParams();
    if (state.taskFilter) params.set("status", state.taskFilter);
    if (state.mediaFilter) params.set("media_type", state.mediaFilter);
    const result = await api(`/api/batches${params.size ? `?${params}` : ""}`);
    state.batches = result.batches;
    renderTasks();
  } catch (error) { if (error.message !== "需要访问口令") toast(error.message, "error"); }
}

function renderTasks() {
  const root = $("#taskList");
  if (!state.batches.length) {
    root.innerHTML = `<div class="panel empty-state"><span>◇</span><p>没有符合条件的任务</p><small>去图片创作或视频创作创建一个任务</small></div>`;
    return;
  }
  root.innerHTML = state.batches.map(batch => {
    const percent = progress(batch);
    const mediaLabel = batch.media_type === "video" ? "视频" : "图片";
    const details = batch.media_type === "video" && batch.request ? ` · ${batch.request.seconds}秒${batch.request.resolution ? ` · ${batch.request.resolution}` : ""}` : "";
    return `<article class="task-card" data-id="${batch.id}"><div class="task-title"><strong><span class="media-tag media-${batch.media_type}">${mediaLabel}</span>${escapeHtml(batch.title)}</strong><small>${escapeHtml(batch.model)} · ${escapeHtml(batch.size)}${details} · ${formatTime(batch.created_at)}</small></div><div class="task-progress"><p><span>${batch.succeeded} 成功 · ${batch.failed} 失败</span><b>${percent}%</b></p><div class="progress-track"><i style="width:${percent}%"></i></div></div><span class="status-badge status-${batch.status}">${statusLabel(batch.status)}</span><span class="task-arrow">›</span></article>`;
  }).join("");
  $$(".task-card", root).forEach(card => card.addEventListener("click", () => openBatch(card.dataset.id)));
}

async function openBatch(batchId) {
  try {
    const batch = await api(`/api/batches/${batchId}`);
    $("#drawerTitle").textContent = batch.title;
    const canCancel = ["queued","running"].includes(batch.status);
    const canRetry = batch.failed || batch.cancelled;
    $("#drawerContent").innerHTML = `
      <div class="drawer-summary"><div><strong>${batch.total}</strong><span>总任务</span></div><div><strong>${batch.succeeded}</strong><span>已成功</span></div><div><strong>${batch.failed}</strong><span>失败</span></div><div><strong>${batch.cancelled}</strong><span>已停止</span></div></div>
      <div class="drawer-actions">${canCancel ? `<button class="secondary-button" id="cancelBatch">停止未提交任务</button>` : ""}${canRetry ? `<button class="primary-button" id="retryBatch"><span>重试失败项</span><b>↻</b></button>` : ""}</div>
      <div class="item-grid">${batch.items.map(item => itemCard(item, batch.media_type)).join("")}</div>`;
    if (canCancel) $("#cancelBatch").addEventListener("click", () => batchAction(batchId, "cancel"));
    if (canRetry) $("#retryBatch").addEventListener("click", () => batchAction(batchId, "retry"));
    $("#taskDrawer").classList.add("open"); $("#drawerBackdrop").classList.add("open"); $("#taskDrawer").setAttribute("aria-hidden", "false");
  } catch (error) { toast(error.message, "error"); }
}

function itemCard(item, mediaType = "image") {
  const result = item.result_paths?.[0];
  const media = result && mediaType === "video"
    ? `<video controls preload="metadata" src="/generated-videos/${encodeURI(result)}"></video><a class="download-link" href="/generated-videos/${encodeURI(result)}" download>下载视频</a>`
    : result
      ? `<img loading="lazy" src="/generated/${encodeURI(result)}" alt="生成结果 ${item.position}">`
      : item.status === "failed"
        ? `<div class="item-error">${escapeHtml(item.error || "生成失败")}</div>`
        : `<div class="item-error" style="color:#849087">${statusLabel(item.status)}</div>`;
  return `<article class="item-card">${media}<div class="item-info"><p>${escapeHtml(item.prompt)}</p><small>#${item.position} · ${statusLabel(item.status)}${item.key_id ? ` · ${escapeHtml(item.key_id)}` : ""}</small></div></article>`;
}

function videoPrompts() {
  if (state.videoMode === "single") return [$("#videoPrompt").value.trim()].filter(Boolean);
  return [...new Set($("#videoPrompts").value.split("\n").map(value => value.trim()).filter(Boolean))];
}

function updateVideoEstimate() {
  const prompts = videoPrompts();
  $("#videoEstimate").textContent = prompts.length * Number($("#videoCount").value || 0);
  $("#videoPromptSummary").textContent = state.videoMode === "single" ? "必填" : `${prompts.length} 条`;
}

function setVideoMode(mode) {
  state.videoMode = mode;
  $$('[data-video-mode]').forEach(button => button.classList.toggle("active", button.dataset.videoMode === mode));
  $$('[data-video-prompt]').forEach(field => field.classList.toggle("hidden", field.dataset.videoPrompt !== mode));
  updateVideoEstimate();
}

async function submitVideo(event) {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button[type=submit]");
  setButtonLoading(button, true, "正在创建视频任务…");
  try {
    const capability = state.config.video_models[$("#videoModel").value];
    const prompts = videoPrompts();
    const payload = {
      title:$("#videoTitle").value.trim(), model:$("#videoModel").value,
      prompt:state.videoMode === "single" ? (prompts[0] || "") : "",
      prompts:state.videoMode === "batch" ? prompts : [],
      count_per_prompt:Number($("#videoCount").value), seconds:Number($("#videoSeconds").value),
      size:$("#videoSize").value, resolution:$("#videoResolution").value || "",
    };
    if (capability.family === "seedance2") {
      payload.generate_audio = $("#videoGenerateAudio").checked;
    }
    const batch = await api("/api/video-batches", {method:"POST", body:JSON.stringify(payload)});
    toast(`视频任务已创建：${batch.total} 个`, "success");
    await loadBatches(); switchView("tasks"); openBatch(batch.id);
  } catch (error) { toast(error.message, "error"); }
  finally { setButtonLoading(button, false); }
}

async function batchAction(batchId, action) {
  try {
    const result = await api(`/api/batches/${batchId}/${action}`, {method:"POST"});
    toast(result.message || (action === "retry" ? `已重试 ${result.retried} 项` : "操作成功"), "success");
    closeDrawer(); await loadBatches();
  } catch (error) { toast(error.message, "error"); }
}

function closeDrawer() { $("#taskDrawer").classList.remove("open"); $("#drawerBackdrop").classList.remove("open"); $("#taskDrawer").setAttribute("aria-hidden", "true"); }

function imagePrompts() {
  if (state.imageMode === "single") return [$("#quickPrompt").value.trim()].filter(Boolean);
  return [...new Set($("#batchPrompts").value.split("\n").map(line => line.trim()).filter(Boolean))];
}

function updateImageEstimate() {
  const prompts = imagePrompts();
  $("#imageEstimate").textContent = prompts.length * Number($("#quickCount").value || 0);
  $("#imagePromptSummary").textContent = state.imageMode === "single" ? "必填" : `${prompts.length} 条`;
}

function setImageMode(mode) {
  state.imageMode = mode;
  $$('[data-image-mode]').forEach(button => button.classList.toggle("active", button.dataset.imageMode === mode));
  $$('[data-image-prompt]').forEach(field => field.classList.toggle("hidden", field.dataset.imagePrompt !== mode));
  updateImageEstimate();
}

async function submitImage(event) {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button[type=submit]");
  setButtonLoading(button, true, "正在创建任务…");
  try {
    const prompts = imagePrompts();
    const payload = {
      kind:state.imageMode === "single" ? "quick" : "prompt_batch",
      title:$("#imageTitle").value.trim(), model:$("#quickModel").value,
      size:$("#quickSize").value,
      prompt:state.imageMode === "single" ? (prompts[0] || "") : "",
      prompts:state.imageMode === "batch" ? prompts : [],
      count_per_prompt:Number($("#quickCount").value),
    };
    const batch = await api("/api/batches", {method:"POST", body:JSON.stringify(payload)});
    toast(`图片任务已创建：${batch.total} 张`, "success");
    await loadBatches(); switchView("tasks"); openBatch(batch.id);
  } catch (error) { toast(error.message, "error"); }
  finally { setButtonLoading(button, false); }
}

async function importPromptFile(file, target, updateEstimate) {
  const form = new FormData(); form.append("file", file);
  try { const result = await api("/api/uploads/prompts", {method:"POST", body:form}); $(target).value = result.prompts.join("\n"); updateEstimate(); toast(`已导入 ${result.count} 条 Prompt`, "success"); }
  catch (error) { toast(error.message, "error"); }
}

function bindEvents() {
  $$(".nav-item").forEach(item => item.addEventListener("click", () => switchView(item.dataset.view)));
  $$('[data-go]').forEach(item => item.addEventListener("click", () => switchView(item.dataset.go)));
  $("#mobileMenu").addEventListener("click", () => $(".sidebar").classList.toggle("open"));
  $("#promptAssistantTrigger").addEventListener("click", () => setAssistantOpen(!state.assistantOpen));
  $("#promptAssistantClose").addEventListener("click", () => setAssistantOpen(false));
  $$("#assistantSubject, #assistantScene, #assistantIntent, #assistantStyle, #assistantLighting, #assistantComposition, #assistantMotion").forEach(element => element.addEventListener("input", updateAssistantPreview));
  $("#assistantReset").addEventListener("click", resetAssistant);
  $("#assistantCopy").addEventListener("click", copyAssistantPrompt);
  $("#assistantApply").addEventListener("click", applyAssistantPrompt);
  $("#refreshButton").addEventListener("click", () => Promise.all([loadStatus(), loadBatches()]));
  $("#tasksRefresh").addEventListener("click", loadBatches); $("#systemRefresh").addEventListener("click", loadStatus);
  $("#imageForm").addEventListener("submit", submitImage);
  $$('[data-image-mode]').forEach(button => button.addEventListener("click", () => setImageMode(button.dataset.imageMode)));
  $("#videoForm").addEventListener("submit", submitVideo);
  $$('[data-video-mode]').forEach(button => button.addEventListener("click", () => setVideoMode(button.dataset.videoMode)));
  $("#videoPrompt").addEventListener("input", event => { $("#videoPromptCount").textContent = event.target.value.length; updateVideoEstimate(); });
  $("#videoPrompts").addEventListener("input", updateVideoEstimate); $("#videoCount").addEventListener("input", updateVideoEstimate);
  $("#quickPrompt").addEventListener("input", event => { $("#quickPromptCount").textContent = event.target.value.length; updateImageEstimate(); });
  $("#batchPrompts").addEventListener("input", updateImageEstimate); $("#quickCount").addEventListener("input", updateImageEstimate);
  $("#promptFile").addEventListener("change", event => event.target.files[0] && importPromptFile(event.target.files[0], "#batchPrompts", updateImageEstimate));
  $("#videoPromptFile").addEventListener("change", event => event.target.files[0] && importPromptFile(event.target.files[0], "#videoPrompts", updateVideoEstimate));
  $("#drawerClose").addEventListener("click", closeDrawer); $("#drawerBackdrop").addEventListener("click", closeDrawer);
  $("#taskFilters").addEventListener("click", event => { const button=event.target.closest(".filter"); if(!button)return; $$(".filter", $("#taskFilters")).forEach(item=>item.classList.remove("active")); button.classList.add("active"); state.taskFilter=button.dataset.status; loadBatches(); });
  $("#mediaFilters").addEventListener("click", event => { const button=event.target.closest(".filter"); if(!button)return; $$(".filter", $("#mediaFilters")).forEach(item=>item.classList.remove("active")); button.classList.add("active"); state.mediaFilter=button.dataset.media; loadBatches(); });
  $("#authForm").addEventListener("submit", async event => { event.preventDefault(); state.token=$("#accessToken").value; try { await api("/api/session/verify", {method:"POST"}); localStorage.setItem("lgypainter_access_token", state.token); $("#authModal").classList.remove("open"); $("#authError").textContent=""; await Promise.all([loadStatus(),loadBatches()]); } catch(error){ $("#authError").textContent=error.message; } });
  window.addEventListener("hashchange", () => switchView(location.hash.slice(1) || "create"));
}

async function init() {
  bindEvents();
  try { await loadConfig(); await Promise.all([loadStatus(), loadBatches()]); }
  catch (error) { if (error.message !== "需要访问口令") toast(error.message, "error"); }
  switchView(location.hash.slice(1) || "create"); updateImageEstimate(); updateAssistantContext();
  state.poller = setInterval(() => { loadStatus(); loadBatches(); }, 2500);
}

document.addEventListener("DOMContentLoaded", init);
