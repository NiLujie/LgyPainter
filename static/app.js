const state = {
  config: null,
  status: null,
  batches: [],
  taskFilter: "",
  mediaFilter: "",
  taskPage: 1,
  taskPageSize: 10,
  taskPagination: null,
  includeArchived: false,
  statsDays: 7,
  token: localStorage.getItem("lgypainter_access_token") || "",
  poller: null,
  previewItems: [],
  previewIndex: 0,
  assets: [],
  assetFilter: "",
  assetQuery: "",
  assetPage: 1,
  assetPagination: null,
  assetPreviewUrl: null,
  referenceSelections: {image: [], video: []},
  referencePickerMedia: null,
  rowPages: {image: 0, video: 0},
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
  else button.textContent = loading ? "…" : button.dataset.label;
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
  $("#pageTitle").textContent = ({create:"图片创作", video:"视频创作", assets:"素材库", tasks:"任务中心", statistics:"使用统计", system:"系统状态", guide:"使用指南"})[name] || "图片创作";
  location.hash = name;
  $(".sidebar").classList.remove("open");
  if (name === "tasks") loadBatches();
  if (name === "assets") loadAssets();
  if (name === "statistics") loadStatistics();
  if (name === "system") loadStatus();
}

function assetFileLabel(asset) {
  const size = Number(asset.size_bytes || 0);
  const readable = size >= 1024 * 1024 * 1024 ? `${(size / 1024 / 1024 / 1024).toFixed(2)} GB`
    : size >= 1024 * 1024 ? `${(size / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(size / 1024))} KB`;
  const dimension = asset.width && asset.height ? `${asset.width} × ${asset.height}` : "";
  const duration = asset.duration_seconds ? `${Number(asset.duration_seconds).toFixed(1)} 秒` : "";
  return [asset.kind === "video" ? "视频" : "图片", dimension, duration, readable].filter(Boolean).join(" · ");
}

async function assetBlobUrl(assetId, suffix) {
  const headers = state.token ? {"X-Access-Token": state.token} : {};
  const response = await fetch(`/api/assets/${encodeURIComponent(assetId)}/${suffix}`, {headers});
  if (!response.ok) {
    let detail = "加载素材失败";
    try { detail = (await response.json()).detail || detail; } catch { /* ignored */ }
    throw new Error(detail);
  }
  return URL.createObjectURL(await response.blob());
}

async function loadAssets() {
  try {
    const params = new URLSearchParams({page: String(state.assetPage), page_size: "48"});
    if (state.assetFilter) params.set("kind", state.assetFilter);
    if (state.assetQuery) params.set("query", state.assetQuery);
    const result = await api(`/api/assets?${params}`);
    state.assets = result.items || [];
    state.assetPagination = result.pagination;
    renderAssets();
  } catch (error) {
    if (error.message !== "需要访问口令") toast(error.message, "error");
  }
}

function renderAssets() {
  const root = $("#assetGrid");
  const managing = $("#manageAssets").checked;
  $("#assetBulkTools").hidden = !managing;
  updateBulkCount();
  const pagination = state.assetPagination;
  $("#assetSummary").textContent = pagination?.total ? `共 ${pagination.total} 个本地素材` : "";
  if (!state.assets.length) {
    root.innerHTML = `<div class="panel empty-state asset-empty"><span>▦</span><p>还没有素材</p><small>导入图片或视频后，可在这里检索和管理。</small></div>`;
    renderPagination($("#assetPagination"), null, () => {});
    return;
  }
  root.innerHTML = state.assets.map(asset => `<article class="asset-card">
    ${managing ? `<label><input type="checkbox" data-select-asset="${escapeHtml(asset.id)}" ${selectedAssetIds.has(asset.id) ? "checked" : ""}> 选择</label>` : ""}
    <button class="asset-thumb" type="button" data-asset-preview="${escapeHtml(asset.id)}" aria-label="预览 ${escapeHtml(asset.filename)}">
      <img data-asset-thumbnail="${escapeHtml(asset.id)}" alt="${escapeHtml(asset.filename)}">
      <span>${asset.kind === "video" ? "▶ 视频" : "图片"}</span>
    </button>
    <div class="asset-info"><strong title="${escapeHtml(asset.filename)}">${escapeHtml(asset.filename)}</strong><small>${escapeHtml(assetFileLabel(asset))}</small><small title="素材 ID">${escapeHtml(asset.id)}</small><button class="text-button" type="button" data-copy-asset-id="${escapeHtml(asset.id)}">复制素材 ID</button>
      ${asset.tags?.length ? `<div class="asset-tags">${asset.tags.map(tag => `<i>${escapeHtml(tag)}</i>`).join("")}</div>` : ""}
      <div class="asset-actions"><button class="text-button" type="button" data-asset-tags="${escapeHtml(asset.id)}">标签</button><button class="text-button danger-text" type="button" data-asset-delete="${escapeHtml(asset.id)}">删除</button></div>
    </div></article>`).join("");
  root.querySelectorAll("[data-asset-thumbnail]").forEach(async image => {
    try { image.src = await assetBlobUrl(image.dataset.assetThumbnail, "thumbnail"); }
    catch { image.closest(".asset-thumb").classList.add("asset-thumb-missing"); }
  });
  root.querySelectorAll("[data-asset-preview]").forEach(button => button.addEventListener("click", () => openAssetPreview(button.dataset.assetPreview)));
  root.querySelectorAll("[data-copy-asset-id]").forEach(button => button.addEventListener("click", () => copyText(button.dataset.copyAssetId, "素材 ID 已复制")));
  root.querySelectorAll("[data-asset-tags]").forEach(button => button.addEventListener("click", () => editAssetTags(button.dataset.assetTags)));
  root.querySelectorAll("[data-asset-delete]").forEach(button => button.addEventListener("click", () => deleteAsset(button.dataset.assetDelete)));
  renderPagination($("#assetPagination"), pagination, page => { state.assetPage = page; loadAssets(); });
}

async function openAssetPreview(assetId) {
  const asset = state.assets.find(item => item.id === assetId);
  if (!asset) return;
  try {
    if (state.assetPreviewUrl) URL.revokeObjectURL(state.assetPreviewUrl);
    state.assetPreviewUrl = await assetBlobUrl(assetId, "file");
    $("#previewContent").innerHTML = asset.kind === "video"
      ? `<video controls autoplay preload="metadata" src="${state.assetPreviewUrl}"></video><p class="preview-caption">${escapeHtml(asset.filename)}</p>`
      : `<img src="${state.assetPreviewUrl}" alt="${escapeHtml(asset.filename)}"><p class="preview-caption">${escapeHtml(asset.filename)}</p>`;
    $("#previewPrev").disabled = true; $("#previewNext").disabled = true;
    $("#previewModal").classList.add("open"); $("#previewModal").setAttribute("aria-hidden", "false");
  } catch (error) { toast(error.message, "error"); }
}

async function editAssetTags(assetId) {
  const asset = state.assets.find(item => item.id === assetId);
  if (!asset) return;
  const value = window.prompt("用逗号分隔标签", (asset.tags || []).join(", "));
  if (value === null) return;
  try {
    await api(`/api/assets/${encodeURIComponent(assetId)}/tags`, {method:"PUT", body:JSON.stringify({tags:value.split(",").map(item => item.trim()).filter(Boolean)})});
    toast("素材标签已更新", "success"); await loadAssets();
  } catch (error) { toast(error.message, "error"); }
}

const selectedAssetIds = new Set();
function updateBulkCount() {
  $("#removeSelected").disabled = !selectedAssetIds.size;
  $("#removeSelected").textContent = `删除选中（${selectedAssetIds.size}）`;
}
async function removeAssetGroup(all) {
  if (!window.confirm(all ? "清空整个素材库（不限当前页和筛选）？被任务引用的素材将保留，删除不可撤销。" : `删除选中的 ${selectedAssetIds.size} 个素材？被任务引用的素材将保留，删除不可撤销。`)) return;
  try {
    const result = await api("/api/assets/bulk-delete", {method:"POST", body:JSON.stringify(all ? {clear_all:true} : {ids:[...selectedAssetIds]})});
    selectedAssetIds.clear(); state.assetPage = 1; await loadAssets();
    toast(`已删除 ${result.deleted} 个，跳过 ${result.skipped} 个`, "success");
  } catch (error) { toast(error.message, "error"); }
}

async function deleteAsset(assetId) {
  const asset = state.assets.find(item => item.id === assetId);
  if (!asset || !window.confirm(`删除“${asset.filename}”？此操作无法恢复。`)) return;
  try { await api(`/api/assets/${encodeURIComponent(assetId)}`, {method:"DELETE"}); toast("素材已删除", "success"); await loadAssets(); }
  catch (error) { toast(error.message, "error"); }
}

async function uploadAssets(files) {
  const items = [...files];
  if (!items.length) return;
  let succeeded = 0;
  for (const file of items) {
    const body = new FormData(); body.append("file", file);
    try { await api("/api/assets", {method:"POST", body}); succeeded += 1; }
    catch (error) { toast(`${file.name}：${error.message}`, "error"); }
  }
  if (succeeded) toast(`已导入 ${succeeded} 个素材`, "success");
  state.assetPage = 1; await loadAssets();
}

const PROVIDER_LABELS = {
  "字节跳动": "字节跳动", "阿里巴巴": "阿里巴巴", OpenAI: "OpenAI", Google: "Google",
  Meta: "Meta", Midjourney: "Midjourney", MiniMax: "MiniMax", SandAI: "SandAI", xAI: "xAI", other: "其他",
};

function fillProviderFilter(select, catalog) {
  const providers = [...new Set(Object.values(catalog).map(item => item.family || "other"))]
    .sort((left, right) => (PROVIDER_LABELS[left] || left).localeCompare(PROVIDER_LABELS[right] || right, "zh-CN"));
  select.innerHTML = `<option value="">全部供应商</option>${providers.map(provider => `<option value="${escapeHtml(provider)}">${escapeHtml(PROVIDER_LABELS[provider] || provider)}</option>`).join("")}`;
}

function modelTooltip(model) {
  return [model.price || "价格待补充", model.description].filter(Boolean).join("\n");
}

function referenceRules(media) {
  const catalog = media === "image" ? state.config?.image_models : state.config?.video_models;
  return catalog?.[media === "image" ? $("#quickModel").value : $("#videoModel").value]?.input_capabilities || {};
}

function referenceLabel(kind) { return ({images:"图片", videos:"视频", audios:"音频"})[kind] || kind; }

function referenceInputAssets(media) {
  return state.referenceSelections[media].map(asset => ({asset_id:asset.id, kind:asset.kind, role:"reference"}));
}

function renderReferenceControl(media) {
  const root = $(`#${media}ReferenceControl`);
  if (!root || !state.config) return;
  root.hidden = !$(`#${media}Mode`).checked;
  const rules = referenceRules(media);
  const supported = Object.entries(rules).filter(([kind, rule]) => ["images", "videos", "audios"].includes(kind) && rule?.status && rule.status !== "unsupported");
  const selected = state.referenceSelections[media];
  if (!supported.length) { root.innerHTML = ""; return; }
  const limits = supported.map(([kind, rule]) => `${referenceLabel(kind)}${rule.max_items ? `最多 ${rule.max_items} 个` : ""}`).join("；");
  root.innerHTML = `<div class="reference-head"><span>参考素材 <button class="tooltip-trigger" type="button" data-tooltip="从本地素材库选择。每个批次的所有 Prompt 共享同一组参考素材；素材文件仅在提交时读取，不写入任务记录。">i</button></span><button class="text-button" type="button" data-reference-picker="${media}">${selected.length ? "编辑" : "选择素材"}</button></div><small>${escapeHtml(limits)}</small>${selected.length ? `<div class="reference-chips">${selected.map(asset => `<button type="button" data-reference-remove="${media}:${escapeHtml(asset.id)}">${asset.kind === "video" ? "▶" : "▦"} ${escapeHtml(asset.filename)} ×</button>`).join("")}</div>` : ""}`;
  root.querySelector("[data-reference-picker]")?.addEventListener("click", () => openReferencePicker(media));
  root.querySelectorAll("[data-reference-remove]").forEach(button => button.addEventListener("click", () => {
    const assetId = button.dataset.referenceRemove.slice(media.length + 1);
    state.referenceSelections[media] = state.referenceSelections[media].filter(asset => asset.id !== assetId);
    renderReferenceControl(media);
  }));
}

async function openReferencePicker(media, initial = state.referenceSelections[media], onApply = null) {
  state.referencePickerMedia = media;
  state.picker = {media, selected:[...initial], page:1, query:"", onApply};
  const modal = $("#referencePickerModal");
  $("#referencePickerTitle").textContent = media === "image" ? "选择图片参考素材" : "选择视频参考素材";
  $("#referencePickerHint").textContent = "加载本地素材中…";
  $("#referencePickerList").innerHTML = "";
  modal.classList.add("open"); modal.setAttribute("aria-hidden", "false");
  $("#referencePickerSearch").value = "";
  $("#referencePickerSearch").oninput = event => { clearTimeout(state.pickerTimer); state.pickerTimer = setTimeout(() => { if (state.picker) { state.picker.query = event.target.value.trim(); state.picker.page = 1; renderReferencePicker(); } }, 250); };
  $("#referencePickerApply").onclick = () => {
    const picker = state.picker, rule = referenceRules(media).images || {};
    if (rule.status === "unsupported" || (rule.max_items && picker.selected.length > rule.max_items)) { toast("所选模型不支持这些参考图或数量超限", "error"); return; }
    if (picker.onApply) picker.onApply([...picker.selected]); else { state.referenceSelections[media] = [...picker.selected]; renderReferenceControl(media); }
    closeReferencePicker();
  };
  await renderReferencePicker();
}

function closeReferencePicker() { $("#referencePickerModal").classList.remove("open"); $("#referencePickerModal").setAttribute("aria-hidden", "true"); state.referencePickerMedia = null; state.picker = null; }

async function renderReferencePicker() {
  const picker = state.picker; if (!picker) return;
  try {
    const params = new URLSearchParams({kind:"image", page:String(picker.page), page_size:"40", query:picker.query});
    const result = await api(`/api/assets?${params}`); if (state.picker !== picker) return;
    $("#referencePickerHint").textContent = `已选择 ${picker.selected.length} 张；按选择顺序排列，可调整顺序。`;
    $("#referencePickerSelected").innerHTML = picker.selected.map((asset, i) => `<div class="reference-option"><strong>${i + 1}. ${escapeHtml(asset.filename || asset.id)}</strong><button type="button" data-picker-move="${i}" data-dir="-1" ${i === 0 ? "disabled" : ""}>↑</button><button type="button" data-picker-move="${i}" data-dir="1" ${i === picker.selected.length - 1 ? "disabled" : ""}>↓</button><button type="button" data-picker-remove="${i}">移除</button><button type="button" data-picker-preview="${escapeHtml(asset.id)}">预览</button></div>`).join("");
    $("#referencePickerList").innerHTML = result.items.map(asset => `<label class="reference-option"><input type="checkbox" data-picker-id="${escapeHtml(asset.id)}" ${picker.selected.some(item => item.id === asset.id) ? "checked" : ""}><span><strong>${escapeHtml(asset.filename)}</strong><small>${escapeHtml(assetFileLabel(asset))}</small></span></label>`).join("");
    $$("[data-picker-id]", $("#referencePickerList")).forEach(input => input.onchange = () => { const asset = result.items.find(item => item.id === input.dataset.pickerId); picker.selected = picker.selected.filter(item => item.id !== asset.id); if (input.checked) picker.selected.push(asset); renderReferencePicker(); });
    $$("[data-picker-move]", $("#referencePickerSelected")).forEach(button => button.onclick = () => { const i = Number(button.dataset.pickerMove), j = i + Number(button.dataset.dir); [picker.selected[i], picker.selected[j]] = [picker.selected[j], picker.selected[i]]; renderReferencePicker(); });
    $$("[data-picker-remove]", $("#referencePickerSelected")).forEach(button => button.onclick = () => { picker.selected.splice(Number(button.dataset.pickerRemove), 1); renderReferencePicker(); });
    $$("[data-picker-preview]", $("#referencePickerSelected")).forEach(button => button.onclick = async () => { try { const url = await assetBlobUrl(button.dataset.pickerPreview, "file"); if (state.assetPreviewUrl) URL.revokeObjectURL(state.assetPreviewUrl); state.assetPreviewUrl = url; $("#previewContent").innerHTML = `<img src="${url}" alt="参考图预览">`; $("#previewModal").classList.add("open"); } catch (error) { toast(error.message, "error"); } });
    renderPagination($("#referencePickerPagination"), result.pagination, page => { picker.page = page; renderReferencePicker(); });
  } catch (error) { $("#referencePickerHint").textContent = error.message; }
}

function fillVideoModels() {
  const select = $("#videoModel");
  const providerSelect = $("#videoProvider");
  const catalog = state.config.video_models;
  fillProviderFilter(providerSelect, catalog);
  const render = () => {
    const selected = select.value;
    const entries = Object.entries(catalog).filter(([, capability]) => !providerSelect.value || capability.family === providerSelect.value);
    select.innerHTML = entries.map(([model, capability]) => `<option value="${escapeHtml(model)}">${escapeHtml(capability.label)}</option>`).join("");
    if (entries.some(([model]) => model === selected)) select.value = selected;
    updateVideoModelFields();
  };
  providerSelect.addEventListener("change", render);
  select.addEventListener("change", updateVideoModelFields);
  render();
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
  const fps = capability.fps || [];
  $("#videoFpsField").classList.toggle("hidden", !fps.length);
  $("#videoFps").innerHTML = fps.map(value => `<option value="${value}">${value} fps</option>`).join("");
  const supportsGenerateAudio = Boolean(capability.supports_generate_audio);
  $("#videoAudioField").classList.toggle("hidden", !supportsGenerateAudio);
  if (!supportsGenerateAudio) $("#videoGenerateAudio").checked = false;
  const secondsText = Array.isArray(capability.seconds)
    ? capability.seconds.join(" / ")
    : `${capability.seconds.min}–${capability.seconds.max}`;
  const info = ` <button class="tooltip-trigger" type="button" aria-label="查看 ${escapeHtml(capability.label)} 的价格与简介" data-tooltip="${escapeHtml(modelTooltip(capability))}">i</button>`;
  $("#videoCapabilityText").innerHTML = `<span>${escapeHtml(capability.label)}${info}</span><p>${secondsText} 秒 · ${escapeHtml(capability.sizes.join(" / "))}${fps.length ? ` · ${fps[0]}–${fps.at(-1)} fps` : ""}${supportsGenerateAudio ? " · 可生成音频" : ""}</p>`;
  renderReferenceControl("video");
  updateVideoEstimate();
}

function fillModels(modelSelect, sizeSelect) {
  const imageModels = state.config.image_models || {};
  const providerSelect = $("#imageProvider");
  fillProviderFilter(providerSelect, imageModels);
  const update = () => {
    sizeSelect.innerHTML = state.config.models[modelSelect.value].map(size => `<option value="${size}">${size}</option>`).join("");
    const model = imageModels[modelSelect.value];
    const resolutions = model?.resolutions || [];
    $("#imageResolutionField").classList.toggle("hidden", !resolutions.length);
    $("#imageResolution").innerHTML = ["<option value=\"\">默认</option>", ...resolutions.map(value => `<option value="${escapeHtml(value)}">${escapeHtml(value)}</option>`)].join("");
    const info = model ? ` <button class="tooltip-trigger" type="button" aria-label="查看 ${escapeHtml(model.label)} 的价格与简介" data-tooltip="${escapeHtml(modelTooltip(model))}">i</button>` : "";
    $("#imageCapabilityText").innerHTML = model
      ? `<span>${escapeHtml(model.label)}${info}</span><p>${escapeHtml(model.sizes.join(" / "))}${resolutions.length ? ` · ${escapeHtml(resolutions.join(" / "))}` : ""}</p>`
      : "";
    renderReferenceControl("image");
  };
  const render = () => {
    const selected = modelSelect.value;
    const entries = Object.entries(state.config.models).filter(([model]) => !providerSelect.value || imageModels[model]?.family === providerSelect.value);
    modelSelect.innerHTML = entries.map(([model]) => `<option value="${escapeHtml(model)}">${escapeHtml(imageModels[model]?.label || model)}</option>`).join("");
    if (entries.some(([model]) => model === selected)) modelSelect.value = selected;
    update();
  };
  providerSelect.addEventListener("change", render);
  modelSelect.addEventListener("change", update);
  render();
}

async function loadConfig() {
  state.config = await api("/api/config");
  $("#versionText").textContent = `v${state.config.version}`;
  fillModels($("#quickModel"), $("#quickSize"));
  fillVideoModels();
  $$(".folder-picker").forEach(button => button.classList.toggle("hidden", !state.config.features.output_directory_picker));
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
  const scheduler = state.status || {};
  const capacity = scheduler.global_capacity ?? "-";
  const running = scheduler.global_running ?? "-";
  $("#systemMetrics").innerHTML = [
    [pool.total,"总 Key"], [pool.available,"可用"], [pool.busy,"忙碌"], [pool.cooling_down + pool.disabled,"异常"],
    [`${running}/${capacity}`,"共享并发"], [scheduler.active_batches ?? 0,"活跃批次"]
  ].map(([value,label]) => `<div class="metric-box"><strong>${value}</strong><span>${label}</span></div>`).join("");
  const states = state.status?.key_states || [];
  $("#keyGrid").innerHTML = states.length ? states.map(key => {
    const keyState = !key.enabled ? "disabled" : key.cooling_down ? "cooling" : "";
    return `<div class="key-card"><div class="key-card-top"><strong>${escapeHtml(key.key_id)}</strong><i class="key-state ${keyState}"></i></div><p><span>${key.inflight}/${key.max_concurrency} 占用</span><span>${key.successes} 成功 · ${key.failures} 失败</span></p></div>`;
  }).join("") : `<div class="muted">暂无 Key 状态</div>`;
}

let latestBatchRequest = 0, displayedBatchRequest = 0;
const batchQueryKey = () => JSON.stringify([state.taskPage, state.taskPageSize, state.taskFilter, state.mediaFilter, state.includeArchived]);
async function loadBatches() {
  const request = ++latestBatchRequest;
  const queryKey = batchQueryKey();
  try {
    const params = new URLSearchParams();
    params.set("page", state.taskPage);
    params.set("page_size", state.taskPageSize);
    if (state.taskFilter) params.set("status", state.taskFilter);
    if (state.mediaFilter) params.set("media_type", state.mediaFilter);
    if (state.includeArchived) params.set("include_archived", "true");
    const result = await api(`/api/batches?${params}`);
    if (queryKey !== batchQueryKey() || request < displayedBatchRequest) return;
    displayedBatchRequest = request;
    state.batches = result.batches;
    state.taskPagination = result.pagination;
    renderTasks();
  } catch (error) { if (error.message !== "需要访问口令") toast(error.message, "error"); }
}

function renderTasks() {
  const root = $("#taskList");
  if (!state.batches.length) {
    root.innerHTML = `<div class="panel empty-state"><span>◇</span><p>没有符合条件的任务</p><small>去图片创作或视频创作创建一个任务</small></div>`;
    renderPagination($("#taskPagination"), null, () => {});
    return;
  }
  root.innerHTML = state.batches.map(batch => {
    const percent = progress(batch);
    const mediaLabel = `${batch.has_references ? "参考生" : "文生"}${batch.media_type === "video" ? "视频" : "图片"}`;
    const details = batch.media_type === "video" && batch.request ? ` · ${batch.request.seconds}秒${batch.request.resolution ? ` · ${batch.request.resolution}` : ""}` : "";
    return `<article class="task-card" data-id="${batch.id}"><div class="task-title"><strong><span class="media-tag media-${batch.media_type}">${mediaLabel}</span>${escapeHtml(batch.title)}</strong><small>${escapeHtml(batch.model)} · ${escapeHtml(batch.size)}${details} · ${formatTime(batch.created_at)}</small></div><div class="task-progress"><p><span>${batch.succeeded} 成功 · ${batch.failed} 失败</span><b>${percent}%</b></p><div class="progress-track"><i style="width:${percent}%"></i></div></div><span class="status-badge status-${batch.status}">${batch.cancel_requested && ['queued','running'].includes(batch.status) ? '停止中 · 等待已提交项' : statusLabel(batch.status)}</span><span class="task-arrow">›</span></article>`;
  }).join("");
  $$(".task-card", root).forEach(card => card.addEventListener("click", () => openBatch(card.dataset.id)));
  renderPagination($("#taskPagination"), state.taskPagination, page => { state.taskPage = page; loadBatches(); });
}

function renderPagination(root, pagination, onPage) {
  if (!pagination || pagination.pages <= 1) { root.innerHTML = ""; return; }
  const {page, pages, total} = pagination;
  const controls = Array.from({length: pages}, (_, index) => index + 1)
    .filter(value => value === 1 || value === pages || Math.abs(value - page) <= 1)
    .reduce((values, value) => values.length && value - values[values.length - 1] > 1 ? [...values, "…", value] : [...values, value], []);
  root.innerHTML = `<small>共 ${total} 条</small><button class="page-button" data-page="${page - 1}" ${page === 1 ? "disabled" : ""}>‹</button>${controls.map(value => value === "…" ? `<span>…</span>` : `<button class="page-button ${value === page ? "active" : ""}" data-page="${value}">${value}</button>`).join("")}<button class="page-button" data-page="${page + 1}" ${page === pages ? "disabled" : ""}>›</button><form class="page-jump" aria-label="跳转页码"><span>第</span><input type="number" min="1" max="${pages}" value="${page}" inputmode="numeric" aria-label="页码"><span>页 / ${pages}</span><button type="submit">跳转</button></form>`;
  $$("button[data-page]", root).forEach(button => button.addEventListener("click", () => onPage(Number(button.dataset.page))));
  $(".page-jump", root).addEventListener("submit", event => {
    event.preventDefault();
    const input = $("input", event.currentTarget);
    const requested = Number(input.value);
    if (!Number.isInteger(requested) || requested < 1 || requested > pages) {
      input.value = page; input.focus(); toast(`请输入 1–${pages} 之间的页码`, "error"); return;
    }
    if (requested !== page) onPage(requested);
  });
}

async function openBatch(batchId, page = 1) {
  try {
    const batch = await api(`/api/batches/${batchId}?page=${page}&page_size=24`);
    $("#drawerTitle").textContent = batch.title;
    const active = ["queued","running"].includes(batch.status);
    const canCancel = active && !batch.cancel_requested;
    const canRetry = batch.failed || batch.cancelled;
    const canDelete = !active;
    const sourceBatchId = batch.request?.source_batch_id;
    const revealEnabled = Boolean(state.config?.features?.reveal_output_directory);
    $("#drawerContent").innerHTML = `
      <div class="drawer-summary"><div><strong>${batch.total}</strong><span>总任务</span></div><div><strong>${batch.succeeded}</strong><span>已成功</span></div><div><strong>${batch.failed}</strong><span>失败</span></div><div><strong>${batch.cancelled}</strong><span>已停止</span></div></div>
      ${batch.cancel_requested && active ? '<p role="status">已停止提交新任务，正在等待已提交请求结束；这些请求仍占用 Key，结束后会自动释放。</p>' : ''}
      ${sourceBatchId ? `<div class="source-task"><span>来源任务</span><button class="text-button" id="openSourceBatch">${escapeHtml(sourceBatchId)}</button></div>` : ""}
      <div class="drawer-actions drawer-utilities"><button class="secondary-button" id="copyAllPrompts">复制全部 Prompt</button><button class="secondary-button" id="reuseBatch">基于此任务创建</button>${revealEnabled ? `<button class="secondary-button" id="revealOutput">打开结果文件夹</button>` : ""}<button class="secondary-button" id="copyOutputPath">复制输出路径</button></div>
      <div class="drawer-actions">${canCancel ? `<button class="secondary-button" id="cancelBatch">停止未提交任务</button>` : ""}${canRetry ? `<button class="secondary-button" id="retryBatch">原参数快速重试</button><button class="primary-button" id="resubmitBatch"><span>以新参数重新提交</span><b>↻</b></button>` : ""}${canDelete ? `<button class="danger-button" id="deleteBatch">删除任务</button>` : ""}</div>
      <div id="retryEditorMount"></div>
      <div class="item-grid">${batch.items.map(item => itemCard(item, batch.media_type, batch.id)).join("")}</div><div class="pagination drawer-pagination" id="itemPagination"></div>`;
    if (canCancel) $("#cancelBatch").addEventListener("click", () => batchAction(batchId, "cancel"));
    if (canRetry) $("#retryBatch").addEventListener("click", () => batchAction(batchId, "retry"));
    if (canRetry) $("#resubmitBatch").addEventListener("click", () => showRetryEditor(batch));
    if (canDelete) $("#deleteBatch").addEventListener("click", () => deleteBatch(batch));
    if (revealEnabled) $("#revealOutput").addEventListener("click", () => revealOutput(batch.id));
    $("#copyOutputPath").addEventListener("click", () => copyText(batch.output_dir, "输出路径已复制"));
    $("#copyAllPrompts").addEventListener("click", () => copyAllPrompts(batch));
    $("#reuseBatch").addEventListener("click", () => reuseBatch(batch));
    if (sourceBatchId) $("#openSourceBatch").addEventListener("click", () => openBatch(sourceBatchId));
    $$('[data-preview-item]', $("#drawerContent")).forEach(button => button.addEventListener("click", () => openBatchPreview(batch.id, Number(button.dataset.previewItem))));
    $$("[data-copy-prompt]", $("#drawerContent")).forEach(button => button.addEventListener("click", () => copyPrompt(button.dataset.copyPrompt)));
    renderPagination($("#itemPagination"), batch.items_pagination, nextPage => openBatch(batchId, nextPage));
    $("#taskDrawer").classList.add("open"); $("#drawerBackdrop").classList.add("open"); $("#taskDrawer").setAttribute("aria-hidden", "false");
  } catch (error) { toast(error.message, "error"); }
}

function optionList(values, selected) {
  return values.map(value => `<option value="${escapeHtml(value)}" ${String(value) === String(selected) ? "selected" : ""}>${escapeHtml(value)}</option>`).join("");
}

function retryEditorMarkup(batch) {
  const failedCount = batch.failed + batch.cancelled;
  const title = `${batch.title} · 重试`.slice(0, 80);
  if (batch.media_type === "video") {
    const modelOptions = Object.entries(state.config.video_models).map(([key, value]) => `<option value="${escapeHtml(key)}" ${key === batch.model ? "selected" : ""}>${escapeHtml(value.label)}</option>`).join("");
    return `<form class="retry-editor" id="retryEditor"><div class="panel-head"><div><span class="step warm">重提</span><h3>以新参数重新提交</h3></div><span class="muted">${failedCount} 个失败/已停止项</span></div><label class="field"><span>新任务名称</span><input id="retryTitle" maxlength="80" value="${escapeHtml(title)}"></label><label class="field"><span>模型</span><select id="retryModel">${modelOptions}</select></label><div id="retryVideoFields"></div><label class="field"><span>每个失败项生成</span><div class="number-suffix"><input id="retryCount" type="number" min="1" max="50" value="1"><span>个</span></div></label><button class="primary-button" type="submit"><span>创建新的重提任务</span><b>→</b></button></form>`;
  }
  const imageFields = `<div class="field-row two"><label class="field"><span>模型</span><select id="retryModel">${optionList(Object.keys(state.config.models), batch.model)}</select></label><label class="field"><span>画布尺寸</span><select id="retrySize"></select></label></div>`;
  return `<form class="retry-editor" id="retryEditor"><div class="panel-head"><div><span class="step warm">重提</span><h3>以新参数重新提交</h3></div><span class="muted">${failedCount} 个失败/已停止项</span></div><label class="field"><span>新任务名称</span><input id="retryTitle" maxlength="80" value="${escapeHtml(title)}"></label>${imageFields}<label class="field"><span>每个失败项生成</span><div class="number-suffix"><input id="retryCount" type="number" min="1" max="1000" value="1"><span>张</span></div></label><button class="primary-button" type="submit"><span>创建新的重提任务</span><b>→</b></button></form>`;
}

function refreshRetryImageSizes(preferred) {
  const sizes = state.config.models[$("#retryModel").value] || [];
  $("#retrySize").innerHTML = optionList(sizes, sizes.includes(preferred) ? preferred : sizes[0]);
}

function refreshRetryVideoFields(batch) {
  const capability = state.config.video_models[$("#retryModel").value];
  const request = batch.request || {};
  const seconds = Array.isArray(capability.seconds) ? capability.seconds : Array.from({length: capability.seconds.max - capability.seconds.min + 1}, (_, index) => capability.seconds.min + index);
  const resolution = capability.resolutions || [];
  const fps = capability.fps || [];
  const size = capability.sizes.includes(request.size || batch.size) ? (request.size || batch.size) : capability.sizes[0];
  const duration = seconds.includes(request.seconds) ? request.seconds : seconds[0];
  const resolutionValue = resolution.includes(request.resolution) ? request.resolution : resolution[0];
  const fpsValue = fps.includes(request.fps) ? request.fps : fps[0];
  $("#retryVideoFields").innerHTML = `<div class="field-row two"><label class="field"><span>时长</span><select id="retrySeconds">${optionList(seconds, duration)}</select></label><label class="field"><span>画面尺寸</span><select id="retrySize">${optionList(capability.sizes, size)}</select></label></div>${resolution.length ? `<label class="field"><span>分辨率</span><select id="retryResolution">${optionList(resolution, resolutionValue)}</select></label>` : ""}${fps.length ? `<label class="field"><span>帧率</span><select id="retryFps">${optionList(fps, fpsValue)}</select></label>` : ""}${capability.supports_generate_audio ? `<label class="field toggle-field"><span>生成音频</span><span class="toggle-line"><input id="retryGenerateAudio" type="checkbox" ${request.generate_audio ? "checked" : ""}><b>随视频生成音频</b></span></label>` : ""}`;
}

function showRetryEditor(batch) {
  $("#retryEditorMount").innerHTML = retryEditorMarkup(batch);
  if (batch.media_type === "image") {
    refreshRetryImageSizes(batch.size);
    $("#retryModel").addEventListener("change", () => refreshRetryImageSizes(batch.size));
  } else {
    refreshRetryVideoFields(batch);
    $("#retryModel").addEventListener("change", () => refreshRetryVideoFields(batch));
  }
  $("#retryEditor").addEventListener("submit", event => submitResubmit(event, batch));
  $("#retryEditor").scrollIntoView({behavior:"smooth", block:"nearest"});
}

async function submitResubmit(event, batch) {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button[type=submit]");
  setButtonLoading(button, true, "正在创建重提任务…");
  try {
    const payload = {title:$("#retryTitle").value.trim(), model:$("#retryModel").value, size:$("#retrySize").value, count_per_item:Number($("#retryCount").value)};
    if (batch.media_type === "video") {
      payload.seconds = Number($("#retrySeconds").value);
      payload.resolution = $("#retryResolution")?.value || "";
      payload.fps = Number($("#retryFps")?.value) || null;
      payload.generate_audio = $("#retryGenerateAudio")?.checked || false;
    }
    const created = await api(`/api/batches/${batch.id}/resubmit`, {method:"POST", body:JSON.stringify(payload)});
    toast(`已创建重提任务：${created.total} 项`, "success"); closeDrawer(); await loadBatches();
  } catch (error) { toast(error.message, "error"); }
  finally { setButtonLoading(button, false); }
}

async function revealOutput(batchId) {
  try { const result = await api(`/api/batches/${batchId}/reveal-output`, {method:"POST"}); toast(result.message, "success"); }
  catch (error) { toast(error.message, "error"); }
}

async function deleteBatch(batch) {
  if (!window.confirm(`删除“${batch.title}”及其 ${batch.total} 个本地结果？此操作无法恢复。`)) return;
  try {
    const result = await api(`/api/batches/${batch.id}`, {method:"DELETE"});
    toast(result.message, "success"); closeDrawer(); await loadBatches();
  } catch (error) { toast(error.message, "error"); }
}

function statMetric(value, label, note = "") {
  return `<div class="metric-box"><strong>${value}</strong><span>${label}</span>${note ? `<small>${note}</small>` : ""}</div>`;
}

function chartDates(days) {
  const values = [];
  for (let index = days - 1; index >= 0; index -= 1) {
    const date = new Date(); date.setHours(0, 0, 0, 0); date.setDate(date.getDate() - index);
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");
    values.push(`${date.getFullYear()}-${month}-${day}`);
  }
  return values;
}

function renderLineChart(stats) {
  const dates = chartDates(stats.days);
  const created = Object.fromEntries(stats.created_daily.map(item => [item.day, item.value]));
  const completed = Object.fromEntries(stats.completed_daily.map(item => [item.day, item.value]));
  const series = dates.map(day => ({day, created: created[day] || 0, completed: completed[day] || 0}));
  const max = Math.max(1, ...series.flatMap(item => [item.created, item.completed]));
  const width = 680, height = 230;
  const plot = {left: 44, right: 18, top: 16, bottom: 34};
  const plotWidth = width - plot.left - plot.right;
  const plotHeight = height - plot.top - plot.bottom;
  const points = key => series.map((item, index) => [plot.left + index * plotWidth / Math.max(series.length - 1, 1), plot.top + plotHeight - item[key] / max * plotHeight]);
  const yTicks = [...new Set(Array.from({length: 5}, (_, index) => Math.round(max * index / 4)))];
  const xIndexes = [...new Set([0, Math.floor((series.length - 1) / 2), series.length - 1])];
  const formatDay = day => day.slice(5).replace("-", "/");
  const smoothPath = values => {
    if (values.length < 2) return "";
    let path = `M ${values[0][0].toFixed(1)} ${values[0][1].toFixed(1)}`;
    for (let index = 1; index < values.length - 1; index += 1) {
      const [x, y] = values[index];
      const [nextX, nextY] = values[index + 1];
      path += ` Q ${x.toFixed(1)} ${y.toFixed(1)} ${((x + nextX) / 2).toFixed(1)} ${((y + nextY) / 2).toFixed(1)}`;
    }
    const [lastX, lastY] = values[values.length - 1];
    return `${path} Q ${lastX.toFixed(1)} ${lastY.toFixed(1)} ${lastX.toFixed(1)} ${lastY.toFixed(1)}`;
  };
  const yAxis = yTicks.map(value => {
    const y = (plot.top + plotHeight - value / max * plotHeight).toFixed(1);
    return `<g><line class="chart-grid" x1="${plot.left}" y1="${y}" x2="${width - plot.right}" y2="${y}"/><text class="chart-axis-label" x="${plot.left - 8}" y="${Number(y) + 3}">${value}</text></g>`;
  }).join("");
  const xAxis = xIndexes.map(index => {
    const x = (plot.left + index * plotWidth / Math.max(series.length - 1, 1)).toFixed(1);
    return `<g><line class="chart-tick" x1="${x}" y1="${height - plot.bottom}" x2="${x}" y2="${height - plot.bottom + 4}"/><text class="chart-axis-label chart-axis-label-x" x="${x}" y="${height - 10}">${formatDay(series[index].day)}</text></g>`;
  }).join("");
  $("#statsLineChart").innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="任务与完成结果趋势，横轴为日期，纵轴为任务数量"><g class="chart-axis">${yAxis}<line class="chart-axis-line" x1="${plot.left}" y1="${plot.top}" x2="${plot.left}" y2="${height - plot.bottom}"/><line class="chart-axis-line" x1="${plot.left}" y1="${height - plot.bottom}" x2="${width - plot.right}" y2="${height - plot.bottom}"/>${xAxis}</g><path class="chart-line created" d="${smoothPath(points("created"))}"/><path class="chart-line completed" d="${smoothPath(points("completed"))}"/></svg><div class="chart-legend"><span><i class="created"></i>创建任务</span><span><i class="completed"></i>完成结果</span><span>横轴：日期 · 纵轴：数量 · 最高 ${max}</span></div>`;
}

function renderDonut(stats) {
  const total = stats.media.reduce((sum, item) => sum + item.value, 0);
  const image = stats.media.find(item => item.media_type === "image")?.value || 0;
  const ratio = total ? image / total * 100 : 0;
  $("#statsDonut").innerHTML = `<div class="donut" style="--portion:${ratio}%"><strong>${total}</strong><span>请求总数</span></div><div class="donut-legend"><span><i class="image"></i>图片 ${image}</span><span><i class="video"></i>视频 ${total - image}</span></div>`;
}

function renderBars(stats) {
  const max = Math.max(1, ...stats.models.map(item => item.value));
  $("#statsBars").innerHTML = stats.models.length ? stats.models.map(item => `<div class="bar-row"><span title="${escapeHtml(item.model)}">${escapeHtml(item.model)}</span><div><i style="width:${item.value / max * 100}%"></i></div><b>${item.value}</b></div>`).join("") : `<p class="muted">暂无统计数据</p>`;
}

async function loadStatistics() {
  try {
    const stats = await api(`/api/statistics?days=${state.statsDays}`);
    const summary = stats.summary;
    $("#statsMetrics").innerHTML = [statMetric(summary.batches, "创建批次"), statMetric(summary.requested, "请求生成"), statMetric(summary.succeeded, "成功结果"), statMetric(`${summary.success_rate}%`, "成功率", `${summary.failed} 失败 · ${summary.cancelled} 停止`)].join("");
    $("#statsTrendLabel").textContent = `近 ${stats.days} 天`;
    renderLineChart(stats); renderDonut(stats); renderBars(stats);
  } catch (error) { toast(error.message, "error"); }
}

function itemCard(item, mediaType = "image", batchId = "") {
  const result = item.result_paths?.[0];
  const resultUrl = result && batchId ? `/api/batches/${encodeURIComponent(batchId)}/items/${encodeURIComponent(item.id)}/results/0` : "";
  const media = result && mediaType === "video"
    ? `<button class="result-preview" type="button" data-preview-item="${item.position}"><video muted preload="metadata" src="${resultUrl}"></video><span>点击浏览本批结果</span></button><a class="download-link" href="${resultUrl}" download>下载视频</a>`
    : result
      ? `<button class="result-preview" type="button" data-preview-item="${item.position}"><img loading="lazy" src="${resultUrl}" alt="生成结果 ${item.position}"><span>点击浏览本批结果</span></button>`
      : item.status === "failed"
        ? `<div class="item-error">${escapeHtml(item.error || "生成失败")}</div>`
        : `<div class="item-error" style="color:#849087">${statusLabel(item.status)}</div>`;
  const copy = result ? `<button class="copy-prompt" type="button" data-copy-prompt="${escapeHtml(item.prompt)}">复制 Prompt</button>` : "";
  return `<article class="item-card">${media}<div class="item-info"><p>${escapeHtml(item.prompt)}</p><div class="item-meta"><small>#${item.position} · ${statusLabel(item.status)}${item.key_id ? ` · ${escapeHtml(item.key_id)}` : ""}</small>${copy}</div></div></article>`;
}

function parsePromptRows(value) {
  const lines = value.split(/\r\n|\r|\n/).map(line => line.trim()).filter(Boolean);
  if (!lines.length) return {prompts:[], rows:[]};
  if (!lines[0].startsWith("{")) return {prompts:[...new Set(lines)], rows:[]};
  const rows = lines.map((line, index) => {
    let row;
    try { row = JSON.parse(line); } catch { throw new Error(`第 ${index + 1} 行不是有效 JSON`); }
    if (typeof row.prompt !== "string" || !row.prompt.trim() || (row.images !== undefined && (!Array.isArray(row.images) || row.images.some(id => typeof id !== "string")))) throw new Error(`第 ${index + 1} 行需要 prompt 字符串和 images 字符串数组`);
    if (Object.keys(row).some(key => !["prompt", "images"].includes(key))) throw new Error(`第 ${index + 1} 行包含不支持的字段`);
    return {prompt:row.prompt.trim(), images:row.images || []};
  });
  const uniqueRows = [...new Map(rows.map(row => [JSON.stringify([row.prompt, row.images]), row])).values()];
  return {prompts:uniqueRows.map(row => row.prompt), rows:uniqueRows};
}

function rowInput(media) { return $(media === "image" ? "#batchPrompts" : "#videoPrompts"); }
function writeRows(media, rows) {
  rowInput(media).value = rows.map(row => JSON.stringify(row)).join("\n");
  (media === "image" ? updateImageEstimate : updateVideoEstimate)();
}
function renderBatchRows(media) {
  const root = $(`#${media}Rows`);
  root.classList.toggle("text-only", !$(`#${media}Mode`).checked);
  let parsed; try { parsed = parsePromptRows(rowInput(media).value); } catch { root.innerHTML = ""; return; }
  const rawCount = rowInput(media).value.split(/\r\n|\r|\n/).filter(line => line.trim()).length;
  const rows = parsed.rows.length ? parsed.rows : parsed.prompts.map(prompt => ({prompt, images:[]}));
  if (!rows.length) { root.innerHTML = ""; return; }
  const pageSize = 20, pages = Math.ceil(rows.length / pageSize);
  const page = state.rowPages[media] = Math.min(state.rowPages[media], pages - 1);
  root.innerHTML = `<p class="field-hint">输入 ${rawCount} 行，去重后 ${rows.length} 条 · 第 ${page + 1}/${pages} 页</p><button type="button" class="text-button" data-row-apply-all>选择图片并应用到全部任务</button>${rows.slice(page * pageSize, (page + 1) * pageSize).map((row, offset) => `<div class="batch-row"><span>${page * pageSize + offset + 1}</span><input data-row-prompt="${page * pageSize + offset}" value="${escapeHtml(row.prompt)}" aria-label="提示词"><div><small>${row.images.length ? row.images.map(escapeHtml).join(" → ") : "无参考图"}</small><button type="button" class="text-button" data-row-select="${page * pageSize + offset}">选择或排序参考图</button></div></div>`).join("")}<div><button type="button" class="text-button" data-row-page="-1" ${page === 0 ? "disabled" : ""}>上一页</button><button type="button" class="text-button" data-row-page="1" ${page >= pages - 1 ? "disabled" : ""}>下一页</button></div>`;
  root.querySelectorAll("[data-row-prompt]").forEach(input => input.addEventListener("change", () => { rows[Number(input.dataset.rowPrompt)].prompt = input.value; writeRows(media, rows); }));
  root.querySelectorAll("[data-row-page]").forEach(button => button.addEventListener("click", () => { state.rowPages[media] += Number(button.dataset.rowPage); renderBatchRows(media); }));
  root.querySelectorAll("[data-row-select]").forEach(button => button.addEventListener("click", async () => {
    const index = Number(button.dataset.rowSelect);
    if (!$(`#${media}Mode`).checked) { toast("请先切换到参考图模式", "error"); return; }
    try { const initial = await Promise.all(rows[index].images.map(id => api(`/api/assets/${encodeURIComponent(id)}`))); await openReferencePicker(media, initial, selected => { rows[index].images = selected.map(asset => asset.id); writeRows(media, rows); }); }
    catch (error) { toast(error.message, "error"); }
  }));
  root.querySelector("[data-row-apply-all]").onclick = async () => {
    if (!$(`#${media}Mode`).checked) { toast("请先切换到参考图模式", "error"); return; }
    await openReferencePicker(media, [], selected => { if (selected.length && window.confirm(`将所选 ${selected.length} 张图片覆盖应用到全部 ${rows.length} 条任务？`)) { rows.forEach(row => { row.images = selected.map(asset => asset.id); }); writeRows(media, rows); } });
  };
}

function videoPrompts() {
  return parsePromptRows($("#videoPrompts").value).prompts;
}

function updateVideoEstimate() {
  let prompts; try { prompts = videoPrompts(); } catch { $("#videoPromptSummary").textContent = "JSONL 格式错误"; $("#videoEstimate").textContent = "—"; return; }
  $("#videoEstimate").textContent = prompts.length * Number($("#videoCount").value || 0);
  $("#videoPromptSummary").textContent = `${prompts.length} 条`;
  renderBatchRows("video");
}

async function submitVideo(event) {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button[type=submit]");
  try {
    const capability = state.config.video_models[$("#videoModel").value];
    const {prompts, rows} = parsePromptRows($("#videoPrompts").value);
    const payload = {
      title:$("#videoTitle").value.trim(), model:$("#videoModel").value,
      prompt:"", prompts,
      count_per_prompt:Number($("#videoCount").value), seconds:Number($("#videoSeconds").value),
      size:$("#videoSize").value, resolution:$("#videoResolution").value || "",
      fps: Number($("#videoFps")?.value) || null,
      output_root:$("#videoOutputRoot").value.trim(),
      input_assets:$("#videoMode").checked && !rows.length ? referenceInputAssets("video") : [],
      rows:!$("#videoMode").checked ? rows.map(row => ({...row, images:[]})) : rows,
    };
    if (capability.supports_generate_audio) {
      payload.generate_audio = $("#videoGenerateAudio").checked;
    }
    if (!payload.title) { $("#videoTitle").focus(); throw new Error("请填写任务名称"); }
    if (!prompts.length) { $("#videoPrompts").focus(); throw new Error("请至少填写一条视频 Prompt"); }
    if (!$("#videoMode").checked && rows.some(row => row.images.length)) throw new Error("当前行含参考图，切换到参考图模式后提交；文生模式不会删除已绑定素材");
    if ($("#videoMode").checked && (rows.length ? rows.some(row => !row.images.length) : !payload.input_assets.length)) throw new Error("参考图模式下每条任务都需要参考图");
    const validated = await api("/api/video-batches/validate", {method:"POST", body:JSON.stringify(payload)});
    const confirmed = await confirmCreation({
      media:"视频", title:payload.title, promptCount:prompts.length, total:prompts.length * payload.count_per_prompt,
      model:capability.label, settings:`${payload.seconds} 秒 · ${payload.size}${payload.resolution ? ` · ${payload.resolution}` : ""}`,
      price:capability.price, items:validated.items,
    });
    if (!confirmed) return;
    setButtonLoading(button, true, "正在创建视频任务…");
    const batch = await api("/api/video-batches", {method:"POST", body:JSON.stringify(payload)});
    toast(`视频任务已创建：${batch.total} 个`, "success");
    resetVideoCreation();
  } catch (error) { toast(error.message, "error"); }
  finally { setButtonLoading(button, false); }
}

async function batchAction(batchId, action) {
  try {
    const result = await api(`/api/batches/${batchId}/${action}`, {method:"POST"});
    toast(result.message || (action === "retry" ? `已重试 ${result.retried} 项` : "操作成功"), "success");
    closeDrawer(); await Promise.all([loadBatches(), loadStatus()]);
  } catch (error) { toast(error.message, "error"); }
}

function closeDrawer() { $("#taskDrawer").classList.remove("open"); $("#drawerBackdrop").classList.remove("open"); $("#taskDrawer").setAttribute("aria-hidden", "true"); }

async function openBatchPreview(batchId, position) {
  try {
    const preview = await api(`/api/batches/${encodeURIComponent(batchId)}/previews`);
    const items = preview.items.flatMap(item => item.result_paths.map((_, resultIndex) => ({
      batchId, itemId:item.id, position:item.position, prompt:item.prompt,
      resultIndex, mediaType:preview.media_type,
    })));
    if (!items.length) throw new Error("当前任务还没有可预览的结果");
    state.previewItems = items;
    state.previewIndex = Math.max(0, items.findIndex(item => item.position === position));
    renderPreview();
  } catch (error) { toast(error.message, "error"); }
}

function renderPreview() {
  const item = state.previewItems[state.previewIndex];
  if (!item) return;
  const src = `/api/batches/${encodeURIComponent(item.batchId)}/items/${encodeURIComponent(item.itemId)}/results/${item.resultIndex}`;
  $("#previewContent").innerHTML = item.mediaType === "video"
    ? `<video controls autoplay preload="metadata" src="${src}"></video><p class="preview-caption">${state.previewIndex + 1} / ${state.previewItems.length} · #${item.position}<br>${escapeHtml(item.prompt)}</p>`
    : `<img src="${src}" alt="生成结果预览"><p class="preview-caption">${state.previewIndex + 1} / ${state.previewItems.length} · #${item.position}<br>${escapeHtml(item.prompt)}</p>`;
  $("#previewPrev").disabled = state.previewIndex === 0;
  $("#previewNext").disabled = state.previewIndex >= state.previewItems.length - 1;
  $("#previewModal").classList.add("open"); $("#previewModal").setAttribute("aria-hidden", "false");
}

function movePreview(offset) {
  const next = state.previewIndex + offset;
  if (next < 0 || next >= state.previewItems.length) return;
  state.previewIndex = next; renderPreview();
}

function closePreview() { $("#previewModal").classList.remove("open"); $("#previewModal").setAttribute("aria-hidden", "true"); $("#previewContent").innerHTML = ""; state.previewItems = []; if (state.assetPreviewUrl) { URL.revokeObjectURL(state.assetPreviewUrl); state.assetPreviewUrl = null; } }

async function copyText(text, successMessage = "已复制") {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const fallback = document.createElement("textarea"); fallback.value = text; document.body.append(fallback); fallback.select(); document.execCommand("copy"); fallback.remove();
  }
  toast(successMessage, "success");
}

function copyPrompt(prompt) { return copyText(prompt, "Prompt 已复制"); }

async function copyAllPrompts(batch) {
  try {
    const result = await api(`/api/batches/${encodeURIComponent(batch.id)}/prompts`);
    await copyText(result.prompts.join("\n"), `已复制 ${result.prompts.length} 条 Prompt`);
  } catch (error) { toast(error.message, "error"); }
}

async function reuseBatch(batch) {
  try {
    const result = await api(`/api/batches/${encodeURIComponent(batch.id)}/prompts`);
    const prompts = result.prompts.join("\n");
    const count = Number(batch.request?.count_per_prompt) || Math.max(1, Math.round(batch.total / Math.max(result.prompts.length, 1)));
    const title = `${batch.title} · 副本`.slice(0, 80);
    if (batch.media_type === "video") {
      switchView("video");
      $("#videoTitle").value = title; $("#videoPrompts").value = prompts;
      $("#videoModel").value = batch.model; $("#videoModel").dispatchEvent(new Event("change"));
      const request = batch.request || {};
      if (request.seconds) $("#videoSeconds").value = request.seconds;
      if (request.size) $("#videoSize").value = request.size;
      if (request.resolution && $("#videoResolution")) $("#videoResolution").value = request.resolution;
      if (request.fps && $("#videoFps")) $("#videoFps").value = request.fps;
      if (request.generate_audio !== undefined) $("#videoGenerateAudio").checked = Boolean(request.generate_audio);
      $("#videoCount").value = count; updateVideoEstimate();
    } else {
      switchView("create");
      $("#imageTitle").value = title; $("#batchPrompts").value = prompts;
      $("#quickModel").value = batch.model; $("#quickModel").dispatchEvent(new Event("change"));
      $("#quickSize").value = batch.size;
      if (request.resolution) $("#imageResolution").value = request.resolution;
      $("#quickCount").value = count; updateImageEstimate();
    }
    closeDrawer(); toast("已带入原任务参数，可调整后创建", "success");
  } catch (error) { toast(error.message, "error"); }
}

function imagePrompts() {
  return parsePromptRows($("#batchPrompts").value).prompts;
}

function updateImageEstimate() {
  let prompts; try { prompts = imagePrompts(); } catch { $("#imagePromptSummary").textContent = "JSONL 格式错误"; $("#imageEstimate").textContent = "—"; return; }
  $("#imageEstimate").textContent = prompts.length * Number($("#quickCount").value || 0);
  $("#imagePromptSummary").textContent = `${prompts.length} 条`;
  renderBatchRows("image");
}

async function submitImage(event) {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button[type=submit]");
  try {
    const {prompts, rows} = parsePromptRows($("#batchPrompts").value);
    const payload = {
      kind:"prompt_batch",
      title:$("#imageTitle").value.trim(), model:$("#quickModel").value,
      size:$("#quickSize").value,
      resolution:$("#imageResolution").value || "",
      prompt:"", prompts,
      count_per_prompt:Number($("#quickCount").value),
      output_root:$("#imageOutputRoot").value.trim(),
      input_assets:$("#imageMode").checked && !rows.length ? referenceInputAssets("image") : [],
      rows:!$("#imageMode").checked ? rows.map(row => ({...row, images:[]})) : rows,
    };
    if (!payload.title) { $("#imageTitle").focus(); throw new Error("请填写任务名称"); }
    if (!prompts.length) { $("#batchPrompts").focus(); throw new Error("请至少填写一条图片 Prompt"); }
    if (!$("#imageMode").checked && rows.some(row => row.images.length)) throw new Error("当前行含参考图，切换到参考图模式后提交；文生模式不会删除已绑定素材");
    if ($("#imageMode").checked && (rows.length ? rows.some(row => !row.images.length) : !payload.input_assets.length)) throw new Error("参考图模式下每条任务都需要参考图");
    const validated = await api("/api/batches/validate", {method:"POST", body:JSON.stringify(payload)});
    const model = state.config.image_models[payload.model];
    const confirmed = await confirmCreation({
      media:"图片", title:payload.title, promptCount:prompts.length, total:prompts.length * payload.count_per_prompt,
      model:model?.label || payload.model, settings:[payload.size, payload.resolution].filter(Boolean).join(" · "), price:model?.price, items:validated.items,
    });
    if (!confirmed) return;
    setButtonLoading(button, true, "正在创建任务…");
    const batch = await api("/api/batches", {method:"POST", body:JSON.stringify(payload)});
    toast(`图片任务已创建：${batch.total} 张`, "success");
    resetImageCreation();
  } catch (error) { toast(error.message, "error"); }
  finally { setButtonLoading(button, false); }
}

function confirmCreation({media, title, promptCount, total, model, settings, price, items = []}) {
  $("#createConfirmTitle").textContent = `确认创建${media}任务`;
  $("#createConfirmSummary").textContent = `“${title}” 将创建 ${total} 个${media}生成项。`;
  $("#createConfirmDetails").innerHTML = [
    ["模型", model], ["参数", settings], ["Prompt", `${promptCount} 条`], ["累计生成", `${total} 个${media}`],
    ...(price ? [["参考价格", price]] : []),
  ].map(([label, value]) => `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("");
  $("#createConfirmDetails").insertAdjacentHTML("beforeend", `<details><summary>查看全部 ${items.length} 个任务与素材</summary><div class="confirm-item-list">${items.map((item, i) => `<p>${i + 1}. ${escapeHtml(item.prompt)}<br><small>${item.input_assets.length ? item.input_assets.map(ref => escapeHtml(ref.asset_id)).join(" → ") : "无参考素材"}</small></p>`).join("")}</div></details>`);
  const modal = $("#createConfirmModal"); modal.classList.add("open"); modal.setAttribute("aria-hidden", "false");
  return new Promise(resolve => {
    const finish = value => { modal.classList.remove("open"); modal.setAttribute("aria-hidden", "true"); resolve(value); };
    $("#createConfirmSubmit").onclick = () => finish(true);
    $("#createConfirmCancel").onclick = () => finish(false);
  });
}

function resetImageCreation() {
  $("#imageForm").reset();
  $("#quickModel").selectedIndex = 0;
  $("#quickModel").dispatchEvent(new Event("change"));
  $("#quickCount").value = 1;
  state.referenceSelections.image = [];
  renderReferenceControl("image");
  updateImageEstimate();
}

function resetVideoCreation() {
  $("#videoForm").reset();
  $("#videoModel").selectedIndex = 0;
  $("#videoModel").dispatchEvent(new Event("change"));
  $("#videoCount").value = 1;
  state.referenceSelections.video = [];
  renderReferenceControl("video");
  updateVideoEstimate();
}

async function chooseOutputDirectory(target) {
  const button = $(target).parentElement.querySelector(".folder-picker");
  setButtonLoading(button, true);
  try {
    const result = await api("/api/output-directory/select", {method:"POST"});
    if (result.path) {
      $(target).value = result.path;
      toast("已选择输出位置", "success");
    }
  } catch (error) { toast(error.message, "error"); }
  finally { setButtonLoading(button, false); }
}

async function refreshWithFeedback(button, requests, message) {
  setButtonLoading(button, true, "刷新中…");
  try {
    await Promise.all(requests);
    toast(message, "success");
  } finally {
    setButtonLoading(button, false);
  }
}

async function importPromptFile(file, target, updateEstimate) {
  if (file.name.toLowerCase().endsWith(".jsonl")) {
    try { const content = await file.text(); parsePromptRows(content); $(target).value = content; updateEstimate(); toast("JSONL 已导入，请确认每行素材 ID", "success"); } catch (error) { toast(error.message, "error"); } return;
  }
  const form = new FormData(); form.append("file", file);
  try { const result = await api("/api/uploads/prompts", {method:"POST", body:form}); if (result.rows) { const media = target === "#batchPrompts" ? "image" : "video"; $(`#${media}Mode`).checked = result.rows.some(row => row.images.length); renderReferenceControl(media); $(target).value = result.rows.map(row => JSON.stringify(row)).join("\n"); } else { $(target).value = result.prompts.join("\n"); } updateEstimate(); toast(`已导入 ${result.count} 条 Prompt`, "success"); }
  catch (error) { toast(error.message, "error"); }
}

function bindEvents() {
  $("#manageAssets").onchange = () => { selectedAssetIds.clear(); renderAssets(); };
  $("#assetGrid").onchange = event => {
    const id = event.target.dataset.selectAsset;
    if (!id) return;
    if (event.target.checked) selectedAssetIds.add(id); else selectedAssetIds.delete(id);
    updateBulkCount();
  };
  $("#selectPageAssets").onclick = () => { state.assets.forEach(asset => selectedAssetIds.add(asset.id)); renderAssets(); };
  $("#removeSelected").onclick = () => removeAssetGroup(false);
  $("#clearAssets").onclick = () => removeAssetGroup(true);
  $$(".nav-item").forEach(item => item.addEventListener("click", () => switchView(item.dataset.view)));
  $$(".guide-nav a").forEach(link => link.addEventListener("click", event => { event.preventDefault(); document.getElementById(link.getAttribute("href").slice(1))?.scrollIntoView({behavior:"smooth"}); }));
  $$('[data-go]').forEach(item => item.addEventListener("click", () => switchView(item.dataset.go)));
  $("#mobileMenu").addEventListener("click", () => $(".sidebar").classList.toggle("open"));
  $("#refreshButton").addEventListener("click", event => refreshWithFeedback(event.currentTarget, [loadStatus(), loadBatches()], "任务与系统状态已刷新"));
  $("#tasksRefresh").addEventListener("click", event => refreshWithFeedback(event.currentTarget, [loadBatches()], "任务列表已刷新")); $("#systemRefresh").addEventListener("click", event => refreshWithFeedback(event.currentTarget, [loadStatus()], "系统状态已刷新"));
  $("#assetsRefresh").addEventListener("click", event => refreshWithFeedback(event.currentTarget, [loadAssets()], "素材库已刷新"));
  $("#assetUpload").addEventListener("change", async event => { await uploadAssets(event.target.files); event.target.value = ""; });
  $("#assetKindFilters").addEventListener("click", event => { const button = event.target.closest(".filter"); if (!button) return; $$(".filter", $("#assetKindFilters")).forEach(item => item.classList.toggle("active", item === button)); state.assetFilter = button.dataset.kind; state.assetPage = 1; loadAssets(); });
  let assetSearchTimer;
  $("#assetSearch").addEventListener("input", event => { clearTimeout(assetSearchTimer); assetSearchTimer = setTimeout(() => { state.assetQuery = event.target.value.trim(); state.assetPage = 1; loadAssets(); }, 260); });
  $("#includeArchived").addEventListener("change", event => { state.includeArchived = event.target.checked; state.taskPage = 1; loadBatches(); });
  $("#taskPageSize").addEventListener("change", event => { state.taskPageSize = Number(event.target.value); state.taskPage = 1; loadBatches(); });
  $("#statsRange").addEventListener("click", event => { const button = event.target.closest("button[data-days]"); if (!button) return; $$("button", $("#statsRange")).forEach(item => item.classList.toggle("active", item === button)); state.statsDays = Number(button.dataset.days); loadStatistics(); });
  $("#backToTop").addEventListener("click", () => window.scrollTo({top:0, behavior:"smooth"}));
  window.addEventListener("scroll", () => $("#backToTop").classList.toggle("visible", window.scrollY > 420));
  $("#imageForm").addEventListener("submit", submitImage);
  $("#videoForm").addEventListener("submit", submitVideo);
  for (const media of ["image", "video"]) $(`#${media}Mode`).addEventListener("change", () => { renderReferenceControl(media); renderBatchRows(media); });
  $("#videoPrompts").addEventListener("input", updateVideoEstimate); $("#videoCount").addEventListener("input", updateVideoEstimate);
  $("#batchPrompts").addEventListener("input", updateImageEstimate); $("#quickCount").addEventListener("input", updateImageEstimate);
  $("#promptFile").addEventListener("change", event => event.target.files[0] && importPromptFile(event.target.files[0], "#batchPrompts", updateImageEstimate));
  $("#videoPromptFile").addEventListener("change", event => event.target.files[0] && importPromptFile(event.target.files[0], "#videoPrompts", updateVideoEstimate));
  $("#imageOutputPicker").addEventListener("click", () => chooseOutputDirectory("#imageOutputRoot"));
  $("#videoOutputPicker").addEventListener("click", () => chooseOutputDirectory("#videoOutputRoot"));
  for (const media of ["image", "video"]) {
    $(`#${media}OutputRoot`).addEventListener("click", () => {
      if (state.config?.features?.output_directory_picker) chooseOutputDirectory(`#${media}OutputRoot`);
    });
    $(`#${media}OutputReset`).addEventListener("click", () => {
      $(`#${media}OutputRoot`).value = "";
      toast("已恢复默认输出位置", "success");
    });
  }
  $("#drawerClose").addEventListener("click", closeDrawer); $("#drawerBackdrop").addEventListener("click", closeDrawer);
  $("#previewClose").addEventListener("click", closePreview); $("#previewModal").addEventListener("click", event => { if (event.target === $("#previewModal")) closePreview(); });
  $("#previewPrev").addEventListener("click", () => movePreview(-1));
  $("#previewNext").addEventListener("click", () => movePreview(1));
  $("#referencePickerCancel").addEventListener("click", closeReferencePicker);
  $("#referencePickerModal").addEventListener("click", event => { if (event.target === $("#referencePickerModal")) closeReferencePicker(); });
  window.addEventListener("keydown", event => {
    if (!$("#previewModal").classList.contains("open")) return;
    if (event.key === "Escape") closePreview();
    if (event.key === "ArrowLeft") movePreview(-1);
    if (event.key === "ArrowRight") movePreview(1);
  });
  $("#taskFilters").addEventListener("click", event => { const button=event.target.closest(".filter"); if(!button)return; $$(".filter", $("#taskFilters")).forEach(item=>item.classList.remove("active")); button.classList.add("active"); state.taskFilter=button.dataset.status; state.taskPage=1; loadBatches(); });
  $("#mediaFilters").addEventListener("click", event => { const button=event.target.closest(".filter"); if(!button)return; $$(".filter", $("#mediaFilters")).forEach(item=>item.classList.remove("active")); button.classList.add("active"); state.mediaFilter=button.dataset.media; state.taskPage=1; loadBatches(); });
  $("#authForm").addEventListener("submit", async event => { event.preventDefault(); state.token=$("#accessToken").value; try { await api("/api/session/verify", {method:"POST"}); localStorage.setItem("lgypainter_access_token", state.token); $("#authModal").classList.remove("open"); $("#authError").textContent=""; await Promise.all([loadStatus(),loadBatches()]); } catch(error){ $("#authError").textContent=error.message; } });
  window.addEventListener("hashchange", () => switchView(location.hash.slice(1) || "create"));
}

async function init() {
  bindEvents();
  try { await loadConfig(); await Promise.all([loadStatus(), loadBatches()]); }
  catch (error) { if (error.message !== "需要访问口令") toast(error.message, "error"); }
  switchView(location.hash.slice(1) || "create"); updateImageEstimate();
  state.poller = setInterval(() => { loadStatus(); loadBatches(); }, 2500);
}

document.addEventListener("DOMContentLoaded", init);
