const state = { workspace: null, article: null, candidate: null, images: [], imagePlan: null, delivery: null, preview: null, assets: [], imageProvider: null, dialogResolve: null };
const $ = selector => document.querySelector(selector);
const statusLabels = { generating: "生成中", pending_review: "待审核", changes_requested: "待修改", approved: "文章已批准", ready_to_fill: "成稿已就绪", filled: "已人工处理", published: "已发布" };
const runLabels = { queued: "排队", running: "采集中", succeeded: "待选题", no_candidate: "无合格热点", failed: "失败" };

function headers(json = false) {
  const key = sessionStorage.getItem("editorial_api_key") || "";
  return { ...(json ? { "Content-Type": "application/json" } : {}), ...(key ? { "X-API-Key": key } : {}) };
}
function notice(message, error = false) { const node = $("#notice"); node.textContent = message; node.classList.toggle("error", error); }
async function api(url, options = {}) { const response = await fetch(url, options); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || `请求失败（${response.status}）`)); return data; }
function esc(value) { const node = document.createElement("div"); node.textContent = String(value ?? ""); return node.innerHTML; }
function limitTitle(value) { const chars = [...String(value || "").replace(/\s+/g, " ").trim()]; if (chars.length <= 30) return chars.join(""); return chars.slice(0, 29).join("").replace(/[，、：；！？?—\- ]+$/u, "") + "…"; }
function safeUrl(value) { try { const url = new URL(value); return ["http:", "https:"].includes(url.protocol) ? url.href : "#"; } catch { return "#"; } }
function assetUrl(assetId) { const asset = state.assets.find(item => item.id === assetId); if (!asset) return `/api/v1/assets/${encodeURIComponent(assetId)}/content`; return asset.storage_provider === "local" ? `/api/v1/assets/${encodeURIComponent(asset.id)}/content` : safeUrl(asset.uri); }
function local(value) { return value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—"; }
async function copyText(value) { if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(value); const node = document.createElement("textarea"); node.value = value; node.style.position = "fixed"; node.style.opacity = "0"; document.body.append(node); node.select(); document.execCommand("copy"); node.remove(); }
async function copyRich(html, textValue) { if (navigator.clipboard?.write && window.ClipboardItem) { await navigator.clipboard.write([new ClipboardItem({ "text/html": new Blob([html], { type: "text/html" }), "text/plain": new Blob([textValue], { type: "text/plain" }) })]); return; } await copyText(textValue); }
function askWorkbench({ title, message, inputLabel = "", placeholder = "", confirmLabel = "确认", danger = false }) {
  const dialog = $("#workbench-dialog");
  $("#dialog-title").textContent = title;
  $("#dialog-message").textContent = message;
  $("#dialog-label").textContent = inputLabel || "说明";
  $("#dialog-input-wrap").hidden = !inputLabel;
  $("#dialog-input").value = "";
  $("#dialog-input").placeholder = placeholder;
  $("#dialog-confirm").textContent = confirmLabel;
  $("#dialog-confirm").classList.toggle("danger-fill", danger);
  dialog.showModal();
  if (inputLabel) window.setTimeout(() => $("#dialog-input").focus(), 0);
  return new Promise(resolve => { state.dialogResolve = resolve; });
}
function currentTopic() { return $("#hotspot-topic")?.value.trim() || "AI行业热点"; }
function latestTopicRun(topic = currentTopic()) { const normalized = topic.toLocaleLowerCase("zh-CN"); return state.workspace?.runs.find(item => item.topic.toLocaleLowerCase("zh-CN") === normalized) || null; }
function activeManualRun(topic = currentTopic()) { const normalized = topic.toLocaleLowerCase("zh-CN"); return state.workspace?.runs.find(item => item.slot === "manual" && item.topic.toLocaleLowerCase("zh-CN") === normalized && ["queued", "running"].includes(item.status)) || null; }
function visibleCandidates() { const run = latestTopicRun(); return run ? state.workspace.candidates.filter(item => item.run_id === run.id) : []; }
function evidencePublisher(evidence) {
  const generic = new Set(["", "抖音", "小红书", "微博", "哔哩哔哩", "bilibili", "知乎", "微信公众号", "今日头条", "百度"]);
  const name = (evidence?.source_name || "").trim().toLocaleLowerCase("zh-CN");
  if (!generic.has(name)) return `${evidence.platform}:author:${name}`;
  try { const url = new URL(evidence.url); if (evidence.platform === "douyin" && url.pathname.startsWith("/user/")) return `douyin:account:${url.pathname}`; } catch { /* invalid external URL */ }
  return "";
}
function observationEligible(item) {
  const evidence = item?.evidence || [];
  const traceable = evidence.some(row => Boolean(row.url));
  return ["blocked", "selected"].includes(item?.status) && Boolean(item?.blocked_reason) && item.total_score >= 50 && traceable && !String(item.blocked_reason || "").includes("近14天");
}

function renderRuns() {
  if (!state.workspace) return;
  const runs = state.workspace.runs;
  $("#run-list").innerHTML = runs.length ? runs.map(item => { const summary = item.source_summary || {}; const verificationCount = Array.isArray(summary.verification_queries) ? summary.verification_queries.length : 0; const verification = verificationCount ? ` · 定向追证 ${esc(verificationCount)}` : ""; const eventGroups = summary.verified_event_groups ?? summary.event_groups; const verified = summary.official_pages_verified; const platforms = summary.platform_counts || {}; const douyin = platforms.douyin ? ` · 抖音线索 ${esc(platforms.douyin)}` : ""; const douyinCandidates = summary.douyin_candidate_target ? ` · 抖音候选 ${esc(summary.douyin_candidate_count || 0)}/${esc(summary.douyin_candidate_target)}` : ""; const evidenceProgress = eventGroups !== undefined ? ` · 事件线索 ${esc(eventGroups || 0)} · 官方核验 ${esc(verified || 0)}` : ""; const stage = summary.workflow_stage === "awaiting_manual_selection" ? " · 等待人工选题" : ""; const quality = summary.raw_unique_records !== undefined ? `<small>主题相关 ${esc(summary.relevant_records || 0)}/${esc(summary.raw_unique_records || 0)}${douyin}${douyinCandidates}${verification}${evidenceProgress} · 跨平台簇 ${esc(summary.cross_platform_clusters || 0)}${stage}</small>` : ""; return `<div class="run"><span class="run-dot ${item.status}"></span><div><strong>${esc(item.topic)} · ${esc(item.slot)}</strong><small>${local(item.scheduled_for)}</small>${quality}${item.error ? `<small>${esc(item.error)}</small>` : ""}</div><span class="run-status">${runLabels[item.status] || item.status}</span></div>`; }).join("") : '<div class="empty">暂无运行记录</div>';
  const active = activeManualRun(); const button = $("#trigger-run");
  button.disabled = Boolean(active);
  button.textContent = active ? "采集中…" : "采集热点";
}
function renderCandidates() {
  const items = visibleCandidates(); $("#candidate-count").textContent = items.length;
  $("#candidate-list").innerHTML = items.length ? items.map(item => { const label = observationEligible(item) ? "可生成观察稿" : item.status; return `<button class="candidate ${item.status === "blocked" ? "blocked" : ""} ${state.candidate?.id === item.id ? "active" : ""}" data-candidate="${item.id}" type="button"><span class="candidate-top"><strong>${esc(item.topic)}</strong><span class="score">${item.total_score.toFixed(1)}</span></span><small>${item.evidence.length}条证据 · 置信度${item.fact_confidence.toFixed(0)} · ${esc(label)}</small><p>${esc(item.blocked_reason || item.summary.slice(0, 88))}</p></button>`; }).join("") : '<div class="empty">等待采集结果</div>';
  document.querySelectorAll("[data-candidate]").forEach(button => button.addEventListener("click", () => selectCandidate(button.dataset.candidate)));
  const action = $("#candidate-action"); const generate = $("#candidate-generate-article"); const research = $("#candidate-research");
  action.hidden = !state.candidate || Boolean(state.article);
  if (!state.candidate || state.article) return;
  const canObserve = observationEligible(state.candidate); const canGenerate = state.candidate.status === "candidate" || canObserve || state.candidate.status === "selected";
  $("#candidate-action-title").textContent = `已选：${state.candidate.topic}`;
  $("#candidate-action-help").textContent = canGenerate ? (canObserve ? "已启用低门槛模式：将调用 LLM 生成明确标注“尚未获得官方确认”的待核验观察稿；单一来源不会写成已证实事实。" : "点击后才会调用 LLM。生成完成后停在人工审稿步骤。") : (state.candidate.blocked_reason || "该热点证据暂不足，不能生成文章。");
  generate.disabled = !canGenerate;
  generate.textContent = canGenerate ? (canObserve ? "调用 LLM 生成待核验观察稿" : "调用 LLM 生成文章") : "低于50分，暂不能生成";
  research.hidden = canGenerate;
}
function renderEvidence(candidate) {
  $("#confidence-score").textContent = candidate ? Math.round(candidate.fact_confidence) : "—";
  const root = $("#evidence-list");
  if (!candidate) { root.innerHTML = '<div class="empty">选择文章后查看证据</div>'; return; }
  root.innerHTML = candidate.evidence.map(item => `<article class="evidence"><div class="evidence-title"><a href="${esc(safeUrl(item.url))}" target="_blank" rel="noopener noreferrer">${esc(item.id)} · ${esc(item.title)}</a><span class="source-type">${item.is_official ? "官方/原始" : esc(item.platform)}</span></div><p>${esc(item.excerpt.slice(0, 180))}</p><p>${esc(item.source_name || "来源未署名")} · ${local(item.published_at)}</p></article>`).join("");
}
function renderCompliance(article) {
  const root = $("#compliance-result");
  if (!article?.compliance) { root.className = "empty"; root.textContent = "尚未检查"; return; }
  const passed = article.compliance.passed; root.className = "compliance-body";
  root.innerHTML = `<div class="${passed ? "gate-pass" : "gate-fail"}"><strong>${passed ? "合规门禁通过" : "存在阻断项"}</strong>${article.compliance.issues.length ? article.compliance.issues.map(item => `<p>${esc(item.message)}</p>`).join("") : "<p>未发现高风险表达，引用编号有效。</p>"}</div>`;
}
async function selectCandidate(id) {
  state.candidate = state.workspace.candidates.find(item => item.id === id) || null;
  state.article = state.workspace.articles.find(item => item.candidate_id === id && item.platform === "toutiao") || null;
  state.delivery = null; state.preview = null; state.images = []; state.imagePlan = null;
  renderCandidates(); renderEvidence(state.candidate); renderArticle();
  if (state.article) { await Promise.all([loadPreview(), loadImages(), loadImagePlan(), loadDelivery(false)]); }
  else if (state.candidate) { window.setTimeout(() => $("#candidate-action").scrollIntoView({ behavior: "smooth", block: "center" }), 0); }
}
function renderArticle() {
  const article = state.article; $("#article-empty").hidden = Boolean(article); $("#article-form").hidden = !article;
  if (!article) { const canObserve = observationEligible(state.candidate); const canGenerate = state.candidate?.status === "candidate" || canObserve; const isRetry = state.candidate?.status === "selected"; $("#article-status").textContent = canObserve ? (isRetry ? "生成失败，可重试" : "可生成观察稿") : "未成稿"; $("#article-heading").textContent = state.candidate ? state.candidate.topic : "文章审稿台"; $("#article-empty-help").textContent = canObserve ? (isRetry ? "热点已经选中，刚才只因文章格式校验失败。无需重新采集，可直接重试生成。" : "该事件有多账号讨论热度，但尚无官方确认。可生成只分析讨论现象的观察稿。") : state.candidate ? (state.candidate.blocked_reason || "该候选暂不能生成文章。") : "这里会展示标题、正文、证据和合规检查。"; $("#generate-candidate-article").hidden = !canGenerate; $("#generate-candidate-article").textContent = canObserve ? (isRetry ? "重试生成热点观察稿" : "生成热点观察稿") : "生成事实稿"; $("#publish-preview").hidden = true; renderCompliance(null); renderImages(); renderDelivery(); return; }
  $("#article-heading").textContent = article.selected_title; $("#article-status").textContent = `${article.verification_mode === "observation" ? "热点观察稿 · " : "事实稿 · "}${statusLabels[article.status] || article.status} · v${article.version}`;
  const banner = $("#verification-banner"); banner.hidden = article.verification_mode !== "observation"; banner.textContent = article.verification_mode === "observation" ? "注意：本稿只说明平台讨论正在升温，相关事件尚未获得官方确认。审核时不得删除这一限定，也不得改成已证实新闻口吻。" : "";
  $("#selected-title").innerHTML = article.title_candidates.map(original => { const title = limitTitle(original); return `<option value="${esc(title)}" ${original === article.selected_title || title === article.selected_title ? "selected" : ""}>${esc(title)}（${[...title].length}/30字）</option>`; }).join("");
  $("#article-summary").value = article.summary; $("#article-body").value = article.body; $("#article-tags").value = article.tags.join(", ");
  $("#approve-article").disabled = !["pending_review", "changes_requested"].includes(article.status);
  $("#request-changes").disabled = !["pending_review", "changes_requested"].includes(article.status);
  renderCompliance(article); renderArticlePreview();
}
async function loadPreview() { if (!state.article) return; state.preview = await api(`/api/v1/editorial/articles/${state.article.id}/preview`, { headers: headers() }); renderArticlePreview(); }
function renderArticlePreview() {
  const preview = state.preview; const root = $("#publish-preview"); root.hidden = !preview;
  if (!preview) return;
  $("#formatted-title").textContent = preview.title;
  $("#formatted-summary").textContent = preview.summary;
  $("#formatted-body").innerHTML = preview.body_html;
  $("#formatted-tags").textContent = preview.tags.map(item => `#${item}`).join("  ");
  $("#preview-stats").textContent = `${preview.character_count} 字 · ${preview.section_count} 个小节 · ${preview.source_count} 个来源`;
}
async function loadAssets() { const data = await api("/api/v1/assets?asset_type=image&limit=100", { headers: headers() }); state.assets = data.items || []; }
async function loadImageProvider() { state.imageProvider = await api("/api/v1/editorial/images/provider-status", { headers: headers() }); renderImageProvider(); }
function renderImageProvider() { const node = $("#image-provider-status"); if (!state.imageProvider) { node.textContent = "检查生成器…"; return; } node.classList.toggle("ready", state.imageProvider.configured); node.classList.toggle("missing", !state.imageProvider.configured); node.textContent = state.imageProvider.configured ? `火山方舟已配置 · ${state.imageProvider.image_size}` : "图片 API 未配置"; renderImagePlan(); }
async function loadImages() { state.images = await api(`/api/v1/editorial/articles/${state.article.id}/images`, { headers: headers() }); renderImages(); }
async function loadImagePlan() { if (!state.article) { state.imagePlan = null; renderImagePlan(); return; } state.imagePlan = await api(`/api/v1/editorial/articles/${state.article.id}/images/plan`, { headers: headers() }); renderImagePlan(); renderImages(); }
function renderImagePlan() {
  const root = $("#image-plan-summary"); const approve = $("#approve-image-plan"); const planButton = $("#plan-images"); const generate = $("#generate-images");
  if (!state.article) { root.className = "image-plan-summary"; root.innerHTML = "<strong>尚未选择文章</strong><p>选择文章后才能分析配图方案。</p>"; approve.hidden = true; planButton.disabled = true; generate.disabled = true; return; }
  planButton.disabled = false;
  if (!state.imagePlan) { root.className = "image-plan-summary"; root.innerHTML = "<strong>尚未分析配图方案</strong><p>模型会先总结全文，再决定正文是否需要 0–3 张图片。</p>"; approve.hidden = true; generate.disabled = true; return; }
  const bodyItems = state.imagePlan.items.filter(item => item.role === "body"); const official = bodyItems.filter(item => item.recommended_method === "official_material").length;
  root.className = `image-plan-summary ${state.imagePlan.status === "approved" ? "approved" : "needs-review"}`;
  root.innerHTML = `<strong>${state.imagePlan.status === "approved" ? "配图方案已批准" : "配图方案待你确认"} · 1 张封面 + ${bodyItems.length} 张正文图</strong><p>${esc(state.imagePlan.content_summary)}</p>${state.imagePlan.review_reason ? `<p>需要留意：${esc(state.imagePlan.review_reason)}</p>` : ""}<span class="image-plan-detail">${official ? `${official} 个位置建议使用官方素材 · ` : ""}正文图片不是固定数量</span>`;
  approve.hidden = state.imagePlan.status === "approved";
  generate.disabled = state.imagePlan.status !== "approved" || !state.imageProvider?.configured;
}
function renderImages() {
  const root = $("#image-strip"); if (!state.article) { root.innerHTML = '<div class="empty span-all">选择文章后管理配图</div>'; return; }
  const legacySlots = state.images.map(item => ({ role: item.role, position: item.position, label: item.role === "cover" ? "封面图" : `正文配图 ${item.position}`, prompt: item.prompt || "", rationale: "旧配图，重新分析方案后将按新方案决定是否使用。", recommended_method: "ai_generated", confidence: 0 }));
  const slots = state.imagePlan?.items || legacySlots;
  if (!slots.length) { root.innerHTML = '<div class="empty span-all">请先点击“分析配图方案”，系统不会再固定生成三张正文图。</div>'; return; }
  const assetOptions = state.assets.map(asset => `<option value="${esc(asset.id)}">${esc(asset.title)} · ${esc(asset.source)}</option>`).join("");
  root.innerHTML = slots.map(slot => { const { role, position, label } = slot;
    const image = state.images.find(item => item.role === role && item.position === position);
    const preview = image?.asset_id ? `<img class="image-preview" src="${esc(assetUrl(image.asset_id))}" alt="${esc(label)}" loading="lazy" />` : `<div class="image-placeholder"><span>${position === 0 ? "COVER" : `0${position}`}</span><small>等待图片</small></div>`;
    const review = image?.asset_id ? `<div class="image-actions"><button class="approve-image ink" data-id="${image.id}" type="button" ${image.review_status === "approved" ? "disabled" : ""}>${image.review_status === "approved" ? "已批准" : "批准"}</button><button class="reject-image outline danger" data-id="${image.id}" type="button">驳回</button></div>${image.review_status === "rejected" ? `<button class="codex-task outline" data-id="${image.id}" type="button">复制 Codex 重绘包</button>` : ""}` : "";
    const aiAllowed = state.imagePlan?.status === "approved" && slot.recommended_method === "ai_generated" && state.imageProvider?.configured;
    const methodNote = slot.recommended_method === "official_material" ? "建议使用官方截图或官方素材，不调用 AI 伪造。" : (slot.rationale || "可单张 AI 生成，也可上传或从素材中心选择。");
    return `<article class="image-card">${preview}<div class="image-card-title"><h3>${esc(label)}</h3><span>${image?.asset_id ? esc(image.review_status) : slot.recommended_method === "official_material" ? "官方素材" : "空图位"}</span></div><div class="image-meta"><span>${image ? esc(image.generation_method) : esc(slot.recommended_method)}</span><span>${image?.sha256 ? `SHA ${esc(image.sha256.slice(0, 10))}…` : `置信度 ${Math.round((slot.confidence || 0) * 100)}%`}</span></div><p>${esc(methodNote)}</p>${slot.section_heading ? `<small>建议位置：${esc(slot.section_heading)}</small>` : ""}<details class="image-method"><summary>查看生图提示词</summary><p>${esc(slot.prompt || image?.prompt || "")}</p></details><button class="generate-one outline" data-role="${role}" data-position="${position}" type="button" ${aiAllowed ? "" : "disabled"}>${slot.recommended_method === "official_material" ? "请上传官方素材" : "AI 生成这一张"}</button><details class="image-method"><summary>上传本地图片</summary><form class="image-upload" data-role="${role}" data-position="${position}"><select name="generation_method"><option value="manual">人工素材</option><option value="official">官方素材</option><option value="screenshot">官方截图</option><option value="codex_generated">Codex 重绘</option></select><input name="file" type="file" accept="image/png,image/jpeg,image/webp" required /><input name="source_url" placeholder="来源 URL（官方素材必填）" /><input name="attribution" placeholder="授权 / 引用 / 生成来源说明" required /><button class="outline" type="submit">上传替换</button></form></details><details class="image-method"><summary>从素材中心选择</summary><form class="asset-attach" data-role="${role}" data-position="${position}"><select name="asset_id" ${state.assets.length ? "" : "disabled"}><option value="">${state.assets.length ? "选择已有图片…" : "素材中心暂无图片"}</option>${assetOptions}</select><input name="attribution" value="复用素材中心图片，来源与授权信息见素材记录" required /><button class="outline" type="submit" ${state.assets.length ? "" : "disabled"}>使用这张素材</button></form></details>${review}</article>`;
  }).join("");
  document.querySelectorAll(".image-upload").forEach(form => form.addEventListener("submit", uploadImage));
  document.querySelectorAll(".asset-attach").forEach(form => form.addEventListener("submit", attachAsset));
  document.querySelectorAll(".generate-one").forEach(button => button.addEventListener("click", () => generateOneImage(button.dataset.role, Number(button.dataset.position))));
  document.querySelectorAll(".approve-image").forEach(button => button.addEventListener("click", () => reviewImage(button.dataset.id, "approved")));
  document.querySelectorAll(".reject-image").forEach(button => button.addEventListener("click", () => reviewImage(button.dataset.id, "rejected")));
  document.querySelectorAll(".codex-task").forEach(button => button.addEventListener("click", () => copyCodexTask(button.dataset.id)));
}
async function generateOneImage(role, position) {
  const label = role === "cover" ? "封面" : `正文图 ${position}`;
  const confirmed = await askWorkbench({ title: `生成${label}`, message: `将调用火山图像 API，可能产生接口费用。仅生成这一张，不会覆盖其他图位。`, confirmLabel: "确认生成" });
  if (!confirmed) return;
  try { notice(`正在生成${label}，通常需要几十秒…`); await api(`/api/v1/editorial/articles/${state.article.id}/images/generate-one`, { method: "POST", headers: headers(true), body: JSON.stringify({ role, position }) }); await Promise.all([loadAssets(), loadImages(), loadDelivery(false)]); notice(`${label}已生成并进入待审核状态。`); } catch (error) { notice(error.message, true); }
}
async function attachAsset(event) {
  event.preventDefault(); const formNode = event.currentTarget; const assetId = new FormData(formNode).get("asset_id"); if (!assetId) { notice("请先选择一张素材。", true); return; }
  const form = new FormData(formNode); form.append("role", formNode.dataset.role); form.append("position", formNode.dataset.position); form.append("generation_method", "manual");
  try { await api(`/api/v1/editorial/articles/${state.article.id}/images`, { method: "POST", headers: headers(), body: form }); notice("素材中心图片已放入图位，等待审核。"); await Promise.all([loadImages(), loadDelivery(false)]); } catch (error) { notice(error.message, true); }
}
async function uploadImage(event) {
  event.preventDefault(); const formNode = event.currentTarget; const form = new FormData(formNode); form.append("role", formNode.dataset.role); form.append("position", formNode.dataset.position);
  const method = form.get("generation_method"); if (["official", "screenshot"].includes(method) && (!form.get("source_url") || !form.get("attribution"))) { notice("官方素材或截图必须填写来源 URL 与引用说明。", true); return; }
  if (method === "codex_generated") form.append("prompt", "依据 Codex 重绘任务包生成；禁止虚构数据、违规水印和未授权人物肖像");
  try { await api(`/api/v1/editorial/articles/${state.article.id}/images`, { method: "POST", headers: headers(), body: form }); notice("图片已进入待审核状态。"); await Promise.all([loadImages(), loadDelivery(false)]); } catch (error) { notice(error.message, true); }
}
async function reviewImage(id, action) { const reason = action === "rejected" ? await askWorkbench({ title: "驳回这张图片", message: "说明画面、文字、风格或版权方面的问题，后续重绘会使用这条意见。", inputLabel: "驳回原因", placeholder: "例如：画面文字乱码，请改为无文字科技插图", confirmLabel: "确认驳回", danger: true }) : null; if (action === "rejected" && !reason) return; try { await api(`/api/v1/editorial/images/${id}/review`, { method: "POST", headers: headers(true), body: JSON.stringify({ action, reason }) }); notice(action === "approved" ? "图片已批准。" : "图片已驳回，可生成 Codex 重绘包。"); await Promise.all([loadImages(), loadDelivery(false)]); } catch (error) { notice(error.message, true); } }
async function copyCodexTask(id) { try { const task = await api(`/api/v1/editorial/images/${id}/codex-redraw-task`, { headers: headers() }); await navigator.clipboard.writeText(JSON.stringify(task, null, 2)); notice("Codex 重绘任务包已复制。"); } catch (error) { notice(error.message, true); } }
function renderDelivery() {
  const delivery = state.delivery; const readiness = $("#delivery-readiness"); const result = $("#delivery-result");
  if (!state.article || !delivery) { readiness.hidden = false; result.hidden = true; readiness.className = "delivery-readiness"; readiness.innerHTML = "<strong>尚未形成可交付成稿</strong><p>正文、配图方案和方案要求的图片全部批准后，这里会生成最终稿。</p>"; return; }
  readiness.hidden = false; result.hidden = !delivery.ready; readiness.className = `delivery-readiness ${delivery.ready ? "ready" : "blocked"}`;
  const needsArticleReview = delivery.blockers.some(item => item.includes("正文尚未通过"));
  const needsCompliance = delivery.blockers.some(item => item.includes("合规检查未通过"));
  const actions = !delivery.ready && (needsArticleReview || needsCompliance) ? `<div class="delivery-blocker-actions">${needsCompliance ? '<button id="go-compliance" class="outline" type="button">查看合规问题</button>' : ""}${needsArticleReview ? '<button id="go-article-review" class="accent" type="button">去审核正文</button>' : ""}</div>` : "";
  readiness.innerHTML = delivery.ready ? `<strong>成稿已就绪</strong><p>正文、合规和 ${delivery.images.length} 张必要配图均已通过审核。后续发布全部由人工完成。</p>` : `<strong>还差 ${delivery.blockers.length} 项</strong><ul>${delivery.blockers.map(item => `<li>${esc(item)}</li>`).join("")}</ul>${actions}`;
  $("#go-compliance")?.addEventListener("click", () => $("#compliance-result").scrollIntoView({ behavior: "smooth", block: "center" }));
  $("#go-article-review")?.addEventListener("click", () => { $("#article-form").scrollIntoView({ behavior: "smooth", block: "start" }); $("#approve-article").focus(); });
  if (!delivery.ready) return;
  $("#delivery-title").textContent = delivery.title; $("#delivery-summary").textContent = delivery.summary; $("#delivery-body").innerHTML = delivery.body_html; $("#delivery-tags").textContent = delivery.tags.map(item => `#${item}`).join("  ");
  const cover = delivery.images.find(item => item.role === "cover"); $("#delivery-cover").innerHTML = cover ? `<img src="${esc(assetUrl(cover.asset_id))}" alt="文章封面" />` : "";
  $("#delivery-images").innerHTML = delivery.images.map((item, index) => `<article><img src="${esc(assetUrl(item.asset_id))}" alt="${esc(item.label)}" loading="lazy" /><div><strong>${String(index + 1).padStart(2, "0")} · ${esc(item.label)}</strong><a class="outline" href="${esc(assetUrl(item.asset_id))}" download>下载图片</a></div><p>${esc(item.attribution || "来源信息已保存")}</p><small>SHA ${esc(item.sha256.slice(0, 12))}…</small></article>`).join("");
}
async function loadDelivery(showError = true) { if (!state.article) return; try { state.delivery = await api(`/api/v1/editorial/articles/${state.article.id}/delivery`, { headers: headers() }); renderDelivery(); } catch (error) { state.delivery = null; renderDelivery(); if (showError) notice(error.message, true); } }

async function bootstrap() {
  try { const [workspace, assetsResult, provider] = await Promise.all([api("/api/v1/editorial/workspace", { headers: headers() }), api("/api/v1/assets?asset_type=image&limit=100", { headers: headers() }), api("/api/v1/editorial/images/provider-status", { headers: headers() })]); state.workspace = workspace; state.assets = assetsResult.items || []; state.imageProvider = provider; renderImageProvider(); renderRuns(); renderCandidates(); const visibleIds = new Set(visibleCandidates().map(item => item.id)); const first = state.workspace.articles.find(item => item.platform === "toutiao" && visibleIds.has(item.candidate_id)); if (first) await selectCandidate(first.candidate_id); else { state.candidate = null; state.article = null; state.preview = null; state.delivery = null; state.imagePlan = null; renderEvidence(null); renderArticle(); renderImagePlan(); renderImages(); renderDelivery(); } notice("热点编辑台已加载。审核完成后，可在页面底部复制正文并下载完整成稿包。"); }
  catch (error) { notice(`${error.message}。如果已开启认证，请填写 API Key。`, true); }
}
async function pollRun(runId) {
  await bootstrap();
  const run = state.workspace?.runs.find(item => item.id === runId);
  if (!run) { notice("采集任务暂未出现在工作台，请稍后刷新。", true); return; }
  if (["queued", "running"].includes(run.status)) { notice(`“${run.topic}”正在执行事件检索、去重和证据核验…`); window.setTimeout(() => pollRun(runId), 4000); return; }
  if (run.status === "succeeded") notice(`“${run.topic}”已完成。请选择一个候选热点；系统不会自动生成文章。`);
  else if (run.status === "no_candidate") notice(`“${run.topic}”已完成，已保留事件线索；尚未同时满足独立来源、官方核验和评分门槛。`);
  else notice(run.error || "热点采集失败。", true);
}
$("#save-key").addEventListener("click", async () => { const value = $("#api-key").value.trim(); if (value) sessionStorage.setItem("editorial_api_key", value); else sessionStorage.removeItem("editorial_api_key"); await bootstrap(); });
$("#hotspot-topic").addEventListener("input", () => { state.candidate = null; state.article = null; state.preview = null; state.images = []; state.imagePlan = null; state.delivery = null; renderRuns(); renderCandidates(); renderEvidence(null); renderArticle(); renderImagePlan(); });
$("#trigger-run").addEventListener("click", async () => {
  const topic = currentTopic(); if (!topic) { notice("请填写采集主题。", true); return; }
  const button = $("#trigger-run"); button.disabled = true;
  try { notice(`已提交“${topic}”，后台只做采集、去重、评分和证据核验…`); const run = await api("/api/v1/editorial/runs", { method: "POST", headers: headers(true), body: JSON.stringify({ topic, slot: "manual" }) }); window.setTimeout(() => pollRun(run.id), 1200); }
  catch (error) { button.disabled = false; notice(error.message, true); }
});
async function generateSelectedArticle(button) { if (!state.candidate || button.disabled) return; const confirmed = await askWorkbench({ title: "确认生成文章", message: `将选择“${state.candidate.topic}”并调用文本大模型生成文章。生成后仍需你人工审核，不会自动规划或生成图片。`, confirmLabel: "选择并生成" }); if (!confirmed) return; button.disabled = true; $("#generate-candidate-article").disabled = true; $("#candidate-generate-article").disabled = true; try { notice(observationEligible(state.candidate) ? "正在生成热点观察稿；它会明确保留未官宣提示…" : "正在生成事实稿…"); state.article = await api(`/api/v1/editorial/candidates/${state.candidate.id}/article`, { method: "POST", headers: headers() }); state.workspace = await api("/api/v1/editorial/workspace", { headers: headers() }); state.imagePlan = null; renderRuns(); renderCandidates(); renderEvidence(state.candidate); renderArticle(); renderImagePlan(); await Promise.all([loadPreview(), loadImages()]); $(".article-module").scrollIntoView({ behavior: "smooth", block: "start" }); notice("文章已生成并进入人工审核。系统已停在审稿步骤，不会继续自动处理。"); } catch (error) { notice(error.message, true); renderCandidates(); renderArticle(); } finally { button.disabled = false; } }
$("#generate-candidate-article").addEventListener("click", event => generateSelectedArticle(event.currentTarget));
$("#candidate-generate-article").addEventListener("click", event => generateSelectedArticle(event.currentTarget));
$("#candidate-research").addEventListener("click", async event => { if (!state.candidate) return; const button = event.currentTarget; button.disabled = true; try { notice(`正在围绕“${state.candidate.topic}”补充官方页和独立来源…`); const run = await api("/api/v1/editorial/runs", { method: "POST", headers: headers(true), body: JSON.stringify({ topic: state.candidate.topic, slot: "manual" }) }); $("#hotspot-topic").value = state.candidate.topic; window.setTimeout(() => pollRun(run.id), 1200); } catch (error) { button.disabled = false; notice(error.message, true); } });
$("#article-form").addEventListener("submit", async event => { event.preventDefault(); try { state.article = await api(`/api/v1/editorial/articles/${state.article.id}`, { method: "PATCH", headers: headers(true), body: JSON.stringify({ selected_title: $("#selected-title").value, summary: $("#article-summary").value, body: $("#article-body").value, tags: $("#article-tags").value.split(",").map(item => item.trim()).filter(Boolean), expected_version: state.article.version }) }); notice("文章已保存；正文变化后需要重新分析配图方案。"); state.preview = null; state.delivery = null; state.imagePlan = null; renderArticle(); renderImagePlan(); await Promise.all([loadPreview(), loadDelivery(false)]); } catch (error) { notice(error.message, true); } });
$("#approve-article").addEventListener("click", async () => { try { state.article = await api(`/api/v1/editorial/articles/${state.article.id}/review`, { method: "POST", headers: headers(true), body: JSON.stringify({ action: "approved", comment: "热点编辑台人工审核通过" }) }); renderArticle(); notice("正文已批准；配图方案及其中要求的图片通过后，最终成稿会自动就绪。"); await loadDelivery(false); } catch (error) { notice(error.message, true); } });
$("#request-changes").addEventListener("click", async () => { const comment = await askWorkbench({ title: "要求修改文章", message: "写清需要修改的事实、结构或表达，文章会回到待修改状态。", inputLabel: "修改要求", placeholder: "例如：第二节过于技术化，请增加普通用户能理解的例子", confirmLabel: "提交修改要求", danger: true }); if (!comment) return; try { state.article = await api(`/api/v1/editorial/articles/${state.article.id}/review`, { method: "POST", headers: headers(true), body: JSON.stringify({ action: "changes_requested", comment }) }); renderArticle(); await loadDelivery(false); notice("已记录修改要求。"); } catch (error) { notice(error.message, true); } });
document.querySelectorAll(".adapt-article").forEach(button => button.addEventListener("click", async () => { if (!state.article) return; try { notice(`正在生成${button.textContent.replace("生成", "")}候选稿…`); const draft = await api(`/api/v1/editorial/articles/${state.article.id}/adaptations`, { method: "POST", headers: headers(true), body: JSON.stringify({ platform: button.dataset.platform }) }); notice(`${button.textContent.replace("生成", "")}已生成并进入人工审核：${draft.selected_title}`); } catch (error) { notice(error.message, true); } }));
$("#plan-images").addEventListener("click", async () => { if (!state.article) return; const force = Boolean(state.imagePlan); const confirmed = await askWorkbench({ title: force ? "重新分析配图方案" : "分析配图方案", message: "将调用文本大模型总结全文并判断必要配图，不会立即生成图片或产生图片生成费用。", confirmLabel: "开始分析" }); if (!confirmed) return; try { notice("正在总结文章并规划必要配图…"); state.imagePlan = await api(`/api/v1/editorial/articles/${state.article.id}/images/plan`, { method: "POST", headers: headers(true), body: JSON.stringify({ force }) }); renderImagePlan(); renderImages(); await loadDelivery(false); notice(state.imagePlan.needs_review ? "方案存在不确定项，请查看理由后再批准。" : "配图方案已生成，请确认数量、位置和提示词。"); } catch (error) { notice(error.message, true); } });
$("#approve-image-plan").addEventListener("click", async () => { if (!state.imagePlan) return; const bodyCount = state.imagePlan.items.filter(item => item.role === "body").length; const confirmed = await askWorkbench({ title: "批准配图方案", message: `确认使用 1 张封面和 ${bodyCount} 张正文图。批准后仍需再次确认才会调用图片 API。`, confirmLabel: "批准方案" }); if (!confirmed) return; try { state.imagePlan = await api(`/api/v1/editorial/articles/${state.article.id}/images/plan/review`, { method: "POST", headers: headers(true), body: JSON.stringify({ action: "approved" }) }); renderImagePlan(); renderImages(); await loadDelivery(false); notice("配图方案已批准，现在可以生成方案中的 AI 图片。"); } catch (error) { notice(error.message, true); } });
$("#generate-images").addEventListener("click", async () => { if (!state.article || !state.imagePlan || state.imagePlan.status !== "approved") { notice("请先分析并批准配图方案。", true); return; } const aiItems = state.imagePlan.items.filter(item => item.recommended_method === "ai_generated"); const missing = aiItems.filter(slot => !state.images.some(item => item.role === slot.role && item.position === slot.position && item.asset_id)); if (!missing.length) { notice("方案中的 AI 图片都已配置，不会重复调用生成接口。"); return; } const confirmed = await askWorkbench({ title: `生成 ${missing.length} 张必要配图`, message: "将调用火山图像 API，可能产生接口费用。只生成已批准方案中的空缺 AI 图位；官方素材位置会保留给人工上传。", confirmLabel: "确认生成" }); if (!confirmed) return; try { notice(`正在生成 ${missing.length} 张必要图片，请稍候…`); state.images = await api(`/api/v1/editorial/articles/${state.article.id}/images/generate`, { method: "POST", headers: headers() }); await Promise.all([loadAssets(), loadDelivery(false)]); renderImages(); notice("方案中的 AI 图片已生成，仍需逐张人工审核。"); } catch (error) { notice(error.message, true); } });
$("#delivery-copy-title").addEventListener("click", async () => { if (!state.delivery?.ready) return; await copyText(state.delivery.title); notice("标题已复制。"); });
$("#delivery-copy-rich").addEventListener("click", async () => { if (!state.delivery?.ready) return; try { await copyRich(state.delivery.body_html, state.delivery.body_text); notice("富文本正文已复制。粘贴到今日头条后，按蓝色配图标记上传对应图片。", false); } catch (error) { notice(`复制失败：${error.message}`, true); } });
$("#delivery-copy-all").addEventListener("click", async () => { if (!state.delivery?.ready) return; await copyText(state.delivery.copy_text); notice("标题、摘要、正文、来源和标签已复制为纯文本全稿。"); });
$("#delivery-download").addEventListener("click", async () => { if (!state.delivery?.ready) return; try { notice(`正在整理文章、来源和 ${state.delivery.images.length} 张配图…`); const response = await fetch(`/api/v1/editorial/articles/${state.article.id}/delivery.zip`, { headers: headers() }); if (!response.ok) { const data = await response.json().catch(() => ({})); throw new Error(data.detail || "成稿包下载失败"); } const blob = await response.blob(); const url = URL.createObjectURL(blob); const link = document.createElement("a"); link.href = url; link.download = `今日头条成稿-${state.article.id.slice(0, 8)}.zip`; document.body.append(link); link.click(); link.remove(); URL.revokeObjectURL(url); notice("完整成稿包已下载，内含文章、来源、配图和人工发布说明。"); } catch (error) { notice(error.message, true); } });
$("#dialog-cancel").addEventListener("click", () => { $("#workbench-dialog").close(); state.dialogResolve?.(false); state.dialogResolve = null; });
$("#dialog-form").addEventListener("submit", event => { event.preventDefault(); const requiresInput = !$("#dialog-input-wrap").hidden; const value = requiresInput ? $("#dialog-input").value.trim() : true; if (requiresInput && !value) { $("#dialog-input").focus(); return; } $("#workbench-dialog").close(); state.dialogResolve?.(value); state.dialogResolve = null; });
$("#workbench-dialog").addEventListener("cancel", event => { event.preventDefault(); $("#workbench-dialog").close(); state.dialogResolve?.(false); state.dialogResolve = null; });

bootstrap();
