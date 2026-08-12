const state = { stagingId: null, releases: [], analysis: null, tasks: [] };
const $ = (selector) => document.querySelector(selector);
const taskStatusLabels = { todo: "待处理", in_progress: "进行中", completed: "已完成", cancelled: "已取消" };
const taskStatusClasses = { todo: "status-todo", in_progress: "status-in-progress", completed: "status-completed", cancelled: "status-cancelled" };

function headers(json = false) {
  const value = sessionStorage.getItem("operations_api_key") || "";
  return { ...(json ? { "Content-Type": "application/json" } : {}), ...(value ? { "X-API-Key": value } : {}) };
}
function notice(message, error = false) {
  const node = $("#notice"); node.textContent = message; node.classList.toggle("error", error);
}
async function api(url, options = {}) {
  const response = await fetch(url, options); const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `请求失败（${response.status}）`); return data;
}
function fmt(value, type = "number") {
  if (value === null || value === undefined) return "不可计算";
  if (type === "rate") return `${(value * 100).toFixed(2)}%`;
  if (type === "money") return `¥${Number(value).toFixed(2)}`;
  return Number(value).toFixed(2);
}
function escapeHtml(value) { const div = document.createElement("div"); div.textContent = String(value); return div.innerHTML; }

function renderQuality(staging) {
  $("#quality-empty").hidden = true; const root = $("#quality-result"); root.hidden = false;
  root.innerHTML = `<div class="quality-score"><span>${staging.quality_report.total_rows}行 · ${staging.quality_report.valid_rows}行有效</span><strong>${staging.quality_report.quality_score}%</strong></div><div class="stack">${staging.quality_report.checks.map(item => `<div class="check ${item.passed ? "" : "fail"}"><span>${escapeHtml(item.name)}</span><b>${item.passed ? "通过" : `${item.issue_count}项问题`}</b></div>`).join("")}</div><button id="publish-staging" class="primary" type="button" ${staging.ready_to_publish ? "" : "disabled"}>发布这个版本</button>`;
  $("#publish-staging").addEventListener("click", publishStaging);
}
function renderReleases() {
  const root = $("#release-list");
  if (!state.releases.length) { root.innerHTML = '<div class="empty">尚未发布运营数据</div>'; return; }
  root.innerHTML = state.releases.map(item => `<div class="release"><div class="release-top"><strong>${item.is_active ? "当前激活版本" : `版本 ${item.version_hash}`}</strong><span class="badge ${item.status === "blocked" ? "blocked" : ""}">${item.status === "published" ? "已发布" : "已阻断"}</span></div><p>${item.row_count}行 · 质量分${item.quality_score} · ${new Date(item.created_at).toLocaleString()}</p>${item.status === "published" && !item.is_active ? `<button class="ghost activate-release" data-id="${item.id}">激活此版本</button>` : ""}</div>`).join("");
  root.querySelectorAll(".activate-release").forEach(button => button.addEventListener("click", () => activateRelease(button.dataset.id)));
}
function renderAnalysis(analysis) {
  state.analysis = analysis; $("#analysis-empty").hidden = true; $("#analysis-result").hidden = false;
  const metrics = analysis.metrics; const cards = [["CTR", metrics.ctr, "rate"], ["CVR", metrics.cvr, "rate"], ["CPC", metrics.cpc, "money"], ["CPA", metrics.cpa, "money"], ["ROAS", metrics.roas], ["退款率", metrics.refund_rate, "rate"], ["库存天数", metrics.inventory_days]];
  $("#metric-grid").innerHTML = cards.map(([name, value, type]) => `<div class="metric"><span>${name}</span><strong>${fmt(value, type)}</strong></div>`).join("");
  $("#anomaly-list").innerHTML = analysis.anomalies.length ? analysis.anomalies.map(item => `<div class="anomaly ${item.severity}"><span class="badge ${item.severity}">${item.severity === "critical" ? "严重" : "提醒"}</span><p>${escapeHtml(item.message)}</p></div>`).join("") : '<div class="empty">没有触发预设阈值</div>';
  $("#agent-summary").textContent = `${analysis.summary}${analysis.model_used ? "" : "（当前使用规则兜底）"}`;
  $("#suggestion-list").innerHTML = analysis.suggestions.map(item => `<div class="suggestion"><label><input type="checkbox" value="${item.id}" checked /><span><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(item.reason)}</p></span><span class="badge">${item.priority}</span></label></div>`).join("");
  const locked = analysis.status !== "pending"; $("#approve-analysis").disabled = locked; $("#reject-analysis").disabled = locked;
}
function renderTasks() {
  const root = $("#task-list"); if (!state.tasks.length) { root.innerHTML = '<div class="empty wide">批准建议后，行动任务会出现在这里。</div>'; return; }
  root.innerHTML = state.tasks.map(task => {
    const activeMeasurement = state.releases.find(item => item.is_active && item.status === "published" && item.id !== task.baseline_release_id);
    const releaseOptions = activeMeasurement ? `<option value="${activeMeasurement.id}">${activeMeasurement.version_hash}（当前激活的新版本）</option>` : '<option value="">暂无可用于复盘的新版本</option>';
    const progressButton = task.status === "todo" ? `<button class="ghost task-progress" data-id="${task.id}">标记进行中</button>` : "";
    const effectHint = activeMeasurement ? "" : '<p class="effect-hint">请先上传、发布并激活不同于基线的优化后数据版本。</p>';
    const controls = task.status === "completed" ? `<p class="delta">复盘差异：ROAS ${task.result_delta?.roas ?? "-"}，CVR ${task.result_delta?.cvr ?? "-"}</p><p>${escapeHtml(task.result_note || "")}</p>` : task.status === "cancelled" ? "" : `<div class="task-controls">${progressButton}<button class="ghost danger task-cancel" data-id="${task.id}">取消任务</button></div><div class="effect-form"><select data-release ${activeMeasurement ? "" : "disabled"}>${releaseOptions}</select><input data-note placeholder="填写执行结果备注" /><button class="primary task-complete" data-id="${task.id}" ${activeMeasurement ? "" : "disabled"}>完成并复盘</button>${effectHint}</div>`;
    return `<article class="task"><div class="task-head"><strong>${escapeHtml(task.title)}</strong><span class="badge ${taskStatusClasses[task.status] || ""}">${taskStatusLabels[task.status] || task.status}</span></div><p>${escapeHtml(task.scope_key)} · ${escapeHtml(task.action_type)}</p>${controls}</article>`;
  }).join("");
  root.querySelectorAll(".task-progress").forEach(button => button.addEventListener("click", () => updateTask(button.dataset.id, "in_progress")));
  root.querySelectorAll(".task-cancel").forEach(button => button.addEventListener("click", () => updateTask(button.dataset.id, "cancelled")));
  root.querySelectorAll(".task-complete").forEach(button => button.addEventListener("click", () => completeTask(button)));
}

async function loadReleases() { state.releases = await api("/api/v1/data-platform/releases/operations", { headers: headers() }); renderReleases(); }
async function loadTasks() { state.tasks = await api("/api/v1/agents/operations/tasks", { headers: headers() }); renderTasks(); }
async function loadAnalyses() { const items = await api("/api/v1/agents/operations/analyses?limit=1", { headers: headers() }); if (items.length) renderAnalysis(items[0]); }
async function publishStaging() { try { await api("/api/v1/data-platform/releases/operations", { method: "POST", headers: headers(true), body: JSON.stringify({ staging_id: state.stagingId }) }); notice("候选数据已发布；请在版本列表中人工确认并激活。"); await loadReleases(); } catch (error) { notice(error.message, true); } }
async function activateRelease(id) { try { await api(`/api/v1/data-platform/releases/operations/${id}/activate`, { method: "POST", headers: headers() }); notice("历史版本已激活。"); await loadReleases(); } catch (error) { notice(error.message, true); } }
async function updateTask(id, status) { try { await api(`/api/v1/agents/operations/tasks/${id}`, { method: "PATCH", headers: headers(true), body: JSON.stringify({ status }) }); await loadTasks(); } catch (error) { notice(error.message, true); } }
async function completeTask(button) { const card = button.closest(".task"); const releaseId = card.querySelector("[data-release]").value; const note = card.querySelector("[data-note]").value.trim(); if (!note) { notice("完成任务前需要填写复盘备注。", true); return; } try { await api(`/api/v1/agents/operations/tasks/${button.dataset.id}/complete`, { method: "POST", headers: headers(true), body: JSON.stringify({ measurement_release_id: releaseId, result_note: note }) }); notice("任务已完成，效果差异已经保存。"); await loadTasks(); } catch (error) { notice(error.message, true); } }

async function resetOperationsDemo() {
  const button = $("#confirm-reset"); button.disabled = true;
  try {
    const result = await api("/api/v1/agents/operations/demo/reset", { method: "POST", headers: headers(true), body: JSON.stringify({ confirmation: "RESET_OPERATIONS_DEMO" }) });
    state.stagingId = null; state.releases = []; state.analysis = null; state.tasks = [];
    $("#reset-dialog").close();
    notice(`运营演示数据已重置：候选${result.deleted_staging}条、版本${result.deleted_releases}条、报告${result.deleted_analyses}条、任务${result.deleted_tasks}条。`);
    window.setTimeout(() => window.location.reload(), 900);
  } catch (error) { button.disabled = false; notice(error.message, true); }
}

$("#save-key").addEventListener("click", async () => { const value = $("#api-key").value.trim(); if (value) sessionStorage.setItem("operations_api_key", value); else sessionStorage.removeItem("operations_api_key"); notice("API Key仅在当前浏览器会话中使用。"); await bootstrap(); });
$("#upload-form").addEventListener("submit", async event => { event.preventDefault(); const file = $("#csv-file").files[0]; if (!file) return; const form = new FormData(); form.append("file", file); try { notice("正在上传并执行8项质量检查…"); const staging = await api("/api/v1/data-platform/staging/operations/import", { method: "POST", headers: headers(), body: form }); state.stagingId = staging.id; renderQuality(staging); notice(staging.ready_to_publish ? "质量检查通过，可以发布。" : "质量检查未通过，请根据问题修复CSV后重新上传。", !staging.ready_to_publish); } catch (error) { notice(error.message, true); } });
$("#analysis-form").addEventListener("submit", async event => { event.preventDefault(); try { notice("正在计算指标并生成运营建议…"); const analysis = await api("/api/v1/agents/operations/analyses", { method: "POST", headers: headers(true), body: JSON.stringify({ group_by: $("#group-by").value }) }); renderAnalysis(analysis); notice(`分析完成：发现${analysis.anomalies.length}项异常。`); } catch (error) { notice(error.message, true); } });
$("#approve-analysis").addEventListener("click", async () => { const ids = [...document.querySelectorAll('#suggestion-list input:checked')].map(node => node.value); try { const result = await api(`/api/v1/agents/operations/analyses/${state.analysis.id}/review`, { method: "POST", headers: headers(true), body: JSON.stringify({ action: "approved", selected_suggestion_ids: ids, comment: "运营看板人工审核通过" }) }); renderAnalysis(result.analysis); notice(`报告已批准，创建${result.created_tasks.length}个行动任务。`); await loadTasks(); } catch (error) { notice(error.message, true); } });
$("#reject-analysis").addEventListener("click", async () => { try { const result = await api(`/api/v1/agents/operations/analyses/${state.analysis.id}/review`, { method: "POST", headers: headers(true), body: JSON.stringify({ action: "rejected", selected_suggestion_ids: [], comment: "运营看板人工驳回" }) }); renderAnalysis(result.analysis); notice("报告已驳回，不会创建行动任务。"); } catch (error) { notice(error.message, true); } });
$("#open-reset-dialog").addEventListener("click", () => $("#reset-dialog").showModal());
$("#confirm-reset").addEventListener("click", resetOperationsDemo);

async function bootstrap() { try { await Promise.all([loadReleases(), loadTasks(), loadAnalyses()]); notice("运营闭环数据已加载。"); } catch (error) { notice(`${error.message}。如果已启用认证，请填写相应API Key。`, true); } }
bootstrap();
