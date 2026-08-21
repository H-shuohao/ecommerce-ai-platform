import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowRight, BarChart3, Check, FileUp, Megaphone, RefreshCcw, ShieldCheck } from "lucide-react";
import { Link } from "react-router-dom";
import { api, formatTime, jsonOptions } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { OperationsAnalysis, OperationsRelease, OperationsTask } from "../types";
import { canUseContentTools } from "../permissions";

type Staging = { id: string; ready_to_publish: boolean; quality_report: { quality_score: number; total_rows: number; passed_checks: number; failed_checks: number; checks: Array<{ name: string; passed: boolean; issue_count: number; details: string[] }> } };

export function OperationsPage() {
  const writable = canUseContentTools();
  const client = useQueryClient();
  const [staging, setStaging] = useState<Staging | null>(null);
  const [selectedSuggestions, setSelectedSuggestions] = useState<string[]>([]);
  const query = useQuery({ queryKey: ["operations-workspace"], queryFn: async () => {
    const [releases, tasks, analyses] = await Promise.all([
      api<OperationsRelease[]>("/api/v1/data-platform/releases/operations"),
      api<OperationsTask[]>("/api/v1/agents/operations/tasks"),
      api<OperationsAnalysis[]>("/api/v1/agents/operations/analyses?limit=20"),
    ]); return { releases, tasks, analyses };
  }});
  const refresh = () => client.invalidateQueries({ queryKey: ["operations-workspace"] });
  const upload = useMutation({ mutationFn: (body: FormData) => api<Staging>("/api/v1/data-platform/staging/operations/import", { method: "POST", body }), onSuccess: setStaging });
  const publish = useMutation({ mutationFn: () => api("/api/v1/data-platform/releases/operations", jsonOptions("POST", { staging_id: staging?.id })), onSuccess: refresh });
  const activate = useMutation({ mutationFn: (id: string) => api(`/api/v1/data-platform/releases/operations/${id}/activate`, jsonOptions("POST")), onSuccess: refresh });
  const analyse = useMutation({ mutationFn: (group_by: string) => api<OperationsAnalysis>("/api/v1/agents/operations/analyses", jsonOptions("POST", { group_by })), onSuccess: () => { refresh(); setSelectedSuggestions([]); } });
  const review = useMutation({ mutationFn: ({ id, action }: { id: string; action: "approved" | "rejected" }) => api(`/api/v1/agents/operations/analyses/${id}/review`, jsonOptions("POST", { action, selected_suggestion_ids: action === "approved" ? selectedSuggestions : [], comment: `统一工作台人工${action === "approved" ? "批准" : "驳回"}` })), onSuccess: refresh });
  const updateTask = useMutation({ mutationFn: ({ id, status }: { id: string; status: string }) => api(`/api/v1/agents/operations/tasks/${id}`, jsonOptions("PATCH", { status })), onSuccess: refresh });
  const completeTask = useMutation({ mutationFn: ({ id, releaseId, note }: { id: string; releaseId: string; note: string }) => api(`/api/v1/agents/operations/tasks/${id}/complete`, jsonOptions("POST", { measurement_release_id: releaseId, result_note: note })), onSuccess: refresh });
  const reset = useMutation({ mutationFn: () => api("/api/v1/agents/operations/demo/reset", jsonOptions("POST", { confirmation: "RESET_OPERATIONS_DEMO" })), onSuccess: () => { setStaging(null); refresh(); } });
  if (query.isLoading) return <LoadingState label="正在读取运营闭环" />;
  if (query.error || !query.data) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const { releases, tasks, analyses } = query.data;
  const analysis = analyse.data || analyses[0];
  const activeRelease = releases.find(item => item.is_active);
  const activeTasks = tasks.filter(item => !["completed", "cancelled"].includes(item.status));
  const error = [upload.error, publish.error, activate.error, analyse.error, review.error, updateTask.error, completeTask.error, reset.error].find(Boolean);

  const uploadCsv = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); upload.mutate(new FormData(event.currentTarget)); };
  return <div className={`stack-page operations-page ${writable ? "" : "readonly"}`}>
    <Link className="content-tool-entry panel" to="/workbench/analytics/content"><Megaphone /><span><strong>营销内容工具</strong><small>热点采集、证据审核、配图与成稿交付</small></span><ArrowRight /></Link>
    <nav className="process-rail" aria-label="运营闭环"><span className={staging ? "done" : "active"}>候选数据</span><i /><span className={staging?.ready_to_publish ? "done" : ""}>质量门禁</span><i /><span className={activeRelease ? "done" : ""}>人工激活</span><i /><span className={analysis ? "done" : ""}>Agent 分析</span><i /><span className={activeTasks.length ? "active" : ""}>行动复盘</span></nav>
    {error && <p className="inline-error">{error instanceof Error ? error.message : "操作失败"}</p>}
    <section className="two-column operations-entry">
      <article className="panel import-card"><header className="section-heading compact"><div><p className="eyebrow">DATA GATE</p><h2>上传候选数据</h2><span>CSV 会经过 8 项业务质量规则。</span></div></header>
        <form onSubmit={uploadCsv}><label className="file-drop"><FileUp /><strong>选择运营 CSV</strong><span>UTF-8 · 不超过配置上限</span><input type="file" name="file" accept=".csv,text/csv" required /></label><button className="button primary" disabled={upload.isPending}>{upload.isPending ? "正在质检…" : "上传并质检"}</button></form>
        {staging && <QualityResult staging={staging} publish={() => publish.mutate()} busy={publish.isPending} />}
      </article>
      <article className="panel releases-card"><header className="section-heading compact"><div><p className="eyebrow">TRUSTED VERSION</p><h2>发布与激活</h2><span>通过门禁不等于自动生效。</span></div></header>{releases.length ? <div className="release-stack">{releases.map(item => <article className={item.is_active ? "active" : ""} key={item.id}><span><StatusBadge state={item.is_active ? "healthy" : item.status === "blocked" ? "critical" : "idle"} label={item.is_active ? "当前激活" : item.status === "blocked" ? "已阻断" : "已发布"} /><strong>{item.version_hash.slice(0, 12)}</strong><small>{item.row_count} 行 · 质量分 {item.quality_score.toFixed(0)} · {formatTime(item.created_at)}</small></span>{!item.is_active && item.status === "published" && <button className="button small secondary" onClick={() => activate.mutate(item.id)}>激活</button>}</article>)}</div> : <EmptyState title="还没有运营版本" description="上传并发布一份通过质量门禁的 CSV。" />}</article>
    </section>
    <AnalysisPanel analysis={analysis} activeRelease={activeRelease} selected={selectedSuggestions} setSelected={setSelectedSuggestions} run={group => analyse.mutate(group)} running={analyse.isPending} review={(id, action) => review.mutate({ id, action })} reviewing={review.isPending} />
    <section className="panel list-panel"><header className="section-heading"><div><p className="eyebrow">ACTION & REVIEW</p><h2>行动任务</h2><span>任务完成后应使用同业务范围的新版本复盘。</span></div></header>{tasks.length ? <div className="operations-tasks">{tasks.map(task => <TaskCard key={task.id} task={task} releases={releases} busy={updateTask.isPending || completeTask.isPending} update={status => updateTask.mutate({ id: task.id, status })} complete={(releaseId, note) => completeTask.mutate({ id: task.id, releaseId, note })} />)}</div> : <EmptyState title="还没有行动任务" description="批准分析建议后，系统才会创建可追踪的人工任务。" />}</section>
    <section className="maintenance-strip panel"><div><RefreshCcw /><span><strong>重置运营演示数据</strong><small>只清除候选、版本、分析和任务，不影响其他模块。</small></span></div><button className="button danger" disabled={reset.isPending} onClick={() => window.confirm("确认清空运营闭环演示数据？此操作不可撤销。") && reset.mutate()}>确认重置</button></section>
  </div>;
}

function TaskCard({ task, releases, busy, update, complete }: { task: OperationsTask; releases: OperationsRelease[]; busy: boolean; update: (status: string) => void; complete: (releaseId: string, note: string) => void }) {
  const candidates = releases.filter(item => item.id !== task.baseline_release_id && item.status === "published");
  const preferred = candidates.find(item => item.is_active)?.id || candidates[0]?.id || "";
  const [releaseId, setReleaseId] = useState(preferred);
  const selectedReleaseId = releaseId || preferred;
  const [note, setNote] = useState("");
  const delta = task.result_delta ? Object.entries(task.result_delta).filter(([, value]) => typeof value === "number") : [];
  return <article className="operations-task-card">
    <div className="task-summary"><StatusBadge state={task.status} /><strong>{task.title}</strong><p>{task.scope_key}</p><small>{formatTime(task.updated_at)}</small></div>
    {task.status === "todo" && <div className="task-actions"><button className="button small secondary" disabled={busy} onClick={() => update("in_progress")}>开始执行<ArrowRight size={14} /></button><button className="text-button danger-text" disabled={busy} onClick={() => update("cancelled")}>取消</button></div>}
    {task.status === "in_progress" && <form className="task-review" onSubmit={event => { event.preventDefault(); if (selectedReleaseId && note.trim()) complete(selectedReleaseId, note.trim()); }}><select aria-label="复盘数据版本" value={selectedReleaseId} onChange={event => setReleaseId(event.target.value)} required><option value="">选择测量版本</option>{candidates.map(item => <option value={item.id} key={item.id}>{item.version_hash.slice(0, 10)} · {item.row_count} 行{item.is_active ? " · 当前激活" : ""}</option>)}</select><input aria-label="复盘结果备注" value={note} onChange={event => setNote(event.target.value)} placeholder="填写执行结果备注" required /><div><button className="button small primary" disabled={busy || !selectedReleaseId || !note.trim()}>完成并复盘</button><button type="button" className="text-button danger-text" disabled={busy} onClick={() => update("cancelled")}>取消任务</button></div>{!candidates.length && <small>请先发布一个不同于任务基线的新版本。</small>}</form>}
    {task.status === "completed" && <div className="task-result"><strong>复盘已归档</strong>{delta.length > 0 && <span>{delta.map(([key, value]) => `${key.toUpperCase()} ${Number(value).toFixed(2)}`).join(" · ")}</span>}<small>{task.result_note}</small></div>}
  </article>;
}

function QualityResult({ staging, publish, busy }: { staging: Staging; publish: () => void; busy: boolean }) {
  const report = staging.quality_report;
  return <div className={`quality-result ${staging.ready_to_publish ? "pass" : "fail"}`}><div><ShieldCheck /><span><strong>质量分 {report.quality_score.toFixed(0)}</strong><small>{report.total_rows} 行 · {report.passed_checks} 项通过 · {report.failed_checks} 项失败</small></span></div><div className="mini-checks">{report.checks.map(check => <span key={check.name} className={check.passed ? "pass" : "fail"}>{check.passed ? <Check /> : <AlertTriangle />}{check.name}</span>)}</div>{staging.ready_to_publish && <button className="button primary" disabled={busy} onClick={publish}>{busy ? "发布中…" : "发布候选版本"}</button>}</div>;
}

function AnalysisPanel({ analysis, activeRelease, selected, setSelected, run, running, review, reviewing }: { analysis?: OperationsAnalysis; activeRelease?: OperationsRelease; selected: string[]; setSelected: (value: string[]) => void; run: (group: string) => void; running: boolean; review: (id: string, action: "approved" | "rejected") => void; reviewing: boolean }) {
  const [group, setGroup] = useState("overall");
  const labels: Record<string, string> = { ctr: "点击率", cvr: "转化率", cpc: "单次点击成本", cpa: "单次获客成本", roas: "广告回报", refund_rate: "退款率", inventory_days: "库存可售天数" };
  const metrics = analysis ? Object.entries(analysis.metrics).filter(([key, value]) => typeof value === "number" && labels[key]) : [];
  return <section className="panel analysis-workspace"><header className="section-heading"><div><p className="eyebrow">DETERMINISTIC METRICS + AGENT</p><h2>数字由代码计算，建议由模型解释</h2><span>{activeRelease ? `当前版本 ${activeRelease.version_hash.slice(0, 10)}` : "需要先激活运营数据版本"}</span></div><div className="inline-controls"><select value={group} onChange={event => setGroup(event.target.value)}><option value="overall">整体</option><option value="platform">平台</option><option value="campaign">活动</option><option value="product">商品</option></select><button className="button primary" disabled={!activeRelease || running} onClick={() => run(group)}><BarChart3 size={16} />{running ? "分析中…" : "运行分析"}</button></div></header>
    {!analysis ? <EmptyState title="等待可信数据" description="激活运营版本后，运行分析生成指标、异常和结构化建议。" /> : <><div className="metric-grid">{metrics.map(([key, value]) => <div key={key}><span>{labels[key]}</span><strong>{["ctr", "cvr", "refund_rate"].includes(key) ? `${(Number(value) * 100).toFixed(2)}%` : Number(value).toFixed(2)}</strong></div>)}</div><div className="analysis-columns"><div><h3>异常雷达</h3>{analysis.anomalies.length ? analysis.anomalies.map(item => <article className={`anomaly ${item.severity}`} key={item.id}><AlertTriangle /><span><strong>{item.metric}</strong><small>{item.message}</small></span></article>) : <EmptyState title="没有识别到阈值异常" description="仍需结合业务上下文人工判断。" />}</div><div><h3>Agent 建议</h3><p className="agent-summary">{analysis.summary}</p>{analysis.suggestions.map(item => <label className="suggestion" key={item.id}><input type="checkbox" checked={selected.includes(item.id)} onChange={event => setSelected(event.target.checked ? [...selected, item.id] : selected.filter(id => id !== item.id))} disabled={analysis.status !== "pending"} /><span><strong>{item.title}</strong><small>{item.reason}</small></span><StatusBadge state={item.priority === "high" ? "critical" : item.priority === "medium" ? "warning" : "info"} label={item.priority} /></label>)}{analysis.status === "pending" ? <div className="review-actions"><button className="button primary" disabled={reviewing || !selected.length} onClick={() => review(analysis.id, "approved")}>批准所选建议</button><button className="button secondary" disabled={reviewing} onClick={() => review(analysis.id, "rejected")}>驳回报告</button></div> : <StatusBadge state={analysis.status} />}</div></div></>}
  </section>;
}
