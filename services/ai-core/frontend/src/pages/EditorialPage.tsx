import { FormEvent, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpenCheck, Check, Download, FileText, Image, Link as LinkIcon, Radar, RefreshCcw, Search, Sparkles, X } from "lucide-react";
import { api, formatTime, jsonOptions } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { EditorialArticle, EditorialWorkspace } from "../types";
import { canUseContentTools } from "../permissions";

type ArticleImage = { id: string; role: "cover" | "body"; position: number; asset_id?: string; review_status: string; rejection_reason?: string; attribution?: string };
type ImagePlan = { article_id: string; content_summary: string; status: string; needs_review: boolean; review_reason?: string; items: Array<{ role: "cover" | "body"; position: number; label: string; rationale: string; prompt: string; recommended_method: string }> };
type Delivery = { ready: boolean; blockers: string[]; title: string; summary: string; body_html: string; body_text: string; copy_text: string; tags: string[]; images: Array<{ image_id: string; asset_id: string; label: string; download_url: string }> };

export function EditorialPage() {
  const writable = canUseContentTools();
  const client = useQueryClient();
  const [topic, setTopic] = useState("AI行业热点");
  const [candidateId, setCandidateId] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [historyQuery, setHistoryQuery] = useState("");
  const [historyStatus, setHistoryStatus] = useState("all");
  const query = useQuery({ queryKey: ["editorial-workspace"], queryFn: () => api<EditorialWorkspace>("/api/v1/editorial/workspace"), refetchInterval: data => data.state.data?.runs.some(run => ["queued", "running"].includes(run.status)) ? 4000 : false });
  const workspace = query.data;
  type RunResult = { run: EditorialWorkspace["runs"][number]; candidates: EditorialWorkspace["candidates"] };
  const runResult = useQuery({ queryKey: ["editorial-run-result", activeRunId], queryFn: () => api<RunResult>(`/api/v1/editorial/runs/${activeRunId}/result`), enabled: Boolean(activeRunId), refetchInterval: result => ["queued", "running"].includes(result.state.data?.run.status || "") ? 2000 : false });
  const candidates = useMemo(() => {
    const merged = new Map((workspace?.candidates || []).map(item => [item.id, item]));
    runResult.data?.candidates.forEach(item => merged.set(item.id, item));
    return [...merged.values()].filter(item => item.status !== "rejected");
  }, [workspace, runResult.data]);
  const latestRun = runResult.data?.run || workspace?.runs.find(item => item.id === activeRunId) || workspace?.runs[0];
  const latestCandidates = useMemo(() => latestRun ? (runResult.data?.run.id === latestRun.id ? runResult.data.candidates : candidates.filter(item => item.run_id === latestRun.id)).filter(item => item.status !== "rejected") : [], [candidates, latestRun?.id, runResult.data]);
  const historyGroups = useMemo(() => {
    const groups = new Map<string, typeof candidates>();
    candidates.filter(item => item.run_id !== latestRun?.id).forEach(item => groups.set(item.fingerprint, [...(groups.get(item.fingerprint) || []), item]));
    return [...groups.values()].map(items => ({ items: items.sort((a, b) => b.created_at.localeCompare(a.created_at)), latest: items[0] }))
      .filter(group => (!historyQuery.trim() || group.latest.topic.toLowerCase().includes(historyQuery.trim().toLowerCase())) && (historyStatus === "all" || group.latest.status === historyStatus))
      .sort((a, b) => b.latest.created_at.localeCompare(a.latest.created_at));
  }, [candidates, latestRun?.id, historyQuery, historyStatus]);
  const candidate = candidates.find(item => item.id === candidateId) || candidates[0];
  const article = workspace?.articles.find(item => item.candidate_id === candidate?.id && item.status !== "published") || workspace?.articles.find(item => item.candidate_id === candidate?.id);
  useEffect(() => { if (!activeRunId && workspace?.runs[0]) setActiveRunId(workspace.runs[0].id); }, [activeRunId, workspace?.runs]);
  useEffect(() => { if (!candidateId && (latestCandidates[0] || candidates[0])) setCandidateId((latestCandidates[0] || candidates[0]).id); }, [candidateId, latestCandidates, candidates]);
  const refresh = () => client.invalidateQueries({ queryKey: ["editorial-workspace"] });
  const run = useMutation({ mutationFn: () => api<{ id: string }>("/api/v1/editorial/runs", jsonOptions("POST", { topic, slot: "manual" })), onSuccess: result => { setActiveRunId(result.id); setCandidateId(null); refresh(); } });
  const generate = useMutation({ mutationFn: (id: string) => api(`/api/v1/editorial/candidates/${id}/article`, { method: "POST" }), onSuccess: refresh });
  if (query.isLoading) return <LoadingState label="正在连接热点编辑部" />;
  if (query.error || !workspace) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const error = run.error || generate.error;
  return <div className={`editorial-page ${writable ? "" : "readonly"}`}>
    <section className="editorial-signal panel"><div><p className="eyebrow">VERIFIED SIGNAL DESK</p><h2>先找到事件，再决定是否写</h2><p>系统只负责采集、去重、评分和证据核验，不会自动发布内容。</p></div><form onSubmit={event => { event.preventDefault(); run.mutate(); }}><label><Search /><input value={topic} onChange={event => setTopic(event.target.value)} maxLength={100} /></label><button className="button primary" disabled={run.isPending}>{run.isPending ? "已提交…" : "采集热点"}</button></form></section>
    {error && <p className="inline-error">{error.message}</p>}
    <div className="editorial-grid">
      <aside className="signal-column">
        <section className="panel editorial-module latest-collection"><header className="section-heading compact"><div><p className="eyebrow">LATEST COLLECTION</p><h2>本次采集结果</h2></div>{latestRun && <StatusBadge state={latestRun.status === "failed" ? "critical" : ["queued", "running"].includes(latestRun.status) ? "info" : "healthy"} label={latestRun.status} />}</header>{latestRun ? <><div className="run-facts"><strong>{latestRun.topic}</strong><span>{formatTime(latestRun.created_at)} · {latestCandidates.length} 条候选</span><small>{String(latestRun.source_summary.unique_records ?? 0)} 条去重信号 · {Object.keys((latestRun.source_summary.platform_counts as Record<string, unknown>) || {}).length} 个平台</small></div>{latestRun.error && <p className="inline-error">{latestRun.error}</p>}{latestCandidates.length ? <div className="candidate-list latest-list">{latestCandidates.map(item => <button className={candidate?.id === item.id ? "active" : ""} key={item.id} onClick={() => setCandidateId(item.id)}><span><strong>{item.topic}</strong><em>{item.total_score.toFixed(0)}</em></span><p>{item.summary}</p><small>{item.evidence.length} 个来源 · 置信度 {item.fact_confidence.toFixed(0)}{item.blocked_reason ? ` · ${item.blocked_reason}` : ""}</small></button>)}</div> : <EmptyState title={["queued", "running"].includes(latestRun.status) ? "正在采集和核验" : "本次没有形成候选"} description="这里只显示当前选中的采集班次，不混入历史结果。" />}</> : <EmptyState title="暂无采集记录" description="输入主题并发起一次人工采集。" />}</section>
        <section className="panel editorial-module history-library"><header className="section-heading compact"><div><p className="eyebrow">HISTORY LIBRARY</p><h2>历史热点库</h2></div><span className="count-badge">{historyGroups.length}</span></header><div className="history-filters"><input value={historyQuery} onChange={event => setHistoryQuery(event.target.value)} placeholder="搜索历史热点" /><select value={historyStatus} onChange={event => setHistoryStatus(event.target.value)}><option value="all">全部状态</option><option value="candidate">候选</option><option value="selected">已选择</option><option value="blocked">已阻断</option></select></div>{historyGroups.length ? <div className="candidate-list history-list">{historyGroups.map(group => <button className={candidate?.id === group.latest.id ? "active" : ""} key={group.latest.fingerprint} onClick={() => setCandidateId(group.latest.id)}><span><strong>{group.latest.topic}</strong><em>{group.latest.total_score.toFixed(0)}</em></span><p>{group.latest.summary}</p><small>首次 {formatTime(group.items.at(-1)?.created_at)} · 最近 {formatTime(group.latest.created_at)} · 出现 {group.items.length} 次</small></button>)}</div> : <EmptyState title="没有匹配的历史热点" description="修改关键词或状态筛选。" />}</section>
        <section className="panel editorial-module"><header className="section-heading compact"><div><p className="eyebrow">SIGNAL RUNS</p><h2>采集班次</h2></div></header><div className="signal-runs">{workspace.runs.slice(0, 8).map(item => <button className={latestRun?.id === item.id ? "active" : ""} key={item.id} onClick={() => { setActiveRunId(item.id); setCandidateId(null); }}><span><StatusBadge state={item.status === "failed" ? "critical" : ["queued", "running"].includes(item.status) ? "info" : "healthy"} /><time>{formatTime(item.created_at)}</time></span><strong>{item.topic}</strong>{item.error && <small>{item.error}</small>}</button>)}</div></section>
      </aside>
      <section className="editorial-main">
        <section className="panel article-desk"><header className="section-heading"><div><p className="eyebrow">EDITORIAL</p><h2>文章审稿台</h2><span>{candidate ? candidate.topic : "选择一个候选热点"}</span></div>{article && <StatusBadge state={article.status === "approved" ? "healthy" : article.status === "changes_requested" ? "warning" : "info"} label={article.status} />}</header>
          {!candidate ? <EmptyState title="尚未选择热点" description="从左侧候选列表选择一个有证据的事件。" /> : !article ? <div className="generate-article"><Radar /><strong>{candidate.topic}</strong><p>评分 {candidate.total_score.toFixed(0)} · 事实置信度 {candidate.fact_confidence.toFixed(0)} · {candidate.evidence.length} 个可追溯来源</p><button className="button primary" disabled={generate.isPending} onClick={() => window.confirm("将调用文本大模型生成文章，生成后仍需人工审核。继续吗？") && generate.mutate(candidate.id)}><Sparkles size={16} />{generate.isPending ? "正在生成…" : "选择并生成文章"}</button></div> : <ArticleEditor article={article} refresh={refresh} />}
        </section>
        {candidate && <section className="panel evidence-module"><header className="section-heading compact"><div><p className="eyebrow">EVIDENCE CARDS</p><h2>可核验来源</h2></div><span className="count-badge">{candidate.evidence.length}</span></header><div className="evidence-cards">{candidate.evidence.map(item => <a href={item.url} target="_blank" rel="noreferrer" key={item.id}><span><LinkIcon /><strong>{item.title}</strong></span><p>{item.excerpt}</p><small>{item.platform}{item.is_official ? " · 官方来源" : ""}</small></a>)}</div></section>}
        {article && <VisualDesk article={article} />}
      </section>
    </div>
  </div>;
}

function ArticleEditor({ article, refresh }: { article: EditorialArticle; refresh: () => void }) {
  const [form, setForm] = useState({ title: article.selected_title, summary: article.summary, body: article.body, tags: article.tags.join(",") });
  useEffect(() => setForm({ title: article.selected_title, summary: article.summary, body: article.body, tags: article.tags.join(",") }), [article]);
  const save = useMutation({ mutationFn: () => api(`/api/v1/editorial/articles/${article.id}`, jsonOptions("PATCH", { selected_title: form.title, summary: form.summary, body: form.body, tags: form.tags.split(",").map(item => item.trim()).filter(Boolean), expected_version: article.version })), onSuccess: refresh });
  const review = useMutation({ mutationFn: ({ action, comment }: { action: string; comment?: string }) => api(`/api/v1/editorial/articles/${article.id}/review`, jsonOptions("POST", { action, comment })), onSuccess: refresh });
  const requestChanges = () => { const comment = window.prompt("请写清需要修改的事实、结构或表达："); if (comment?.trim()) review.mutate({ action: "changes_requested", comment }); };
  return <form className="article-form" onSubmit={(event: FormEvent) => { event.preventDefault(); save.mutate(); }}><label>采用标题<input value={form.title} maxLength={30} onChange={event => setForm({ ...form, title: event.target.value })} /></label><label>摘要<textarea rows={3} value={form.summary} onChange={event => setForm({ ...form, summary: event.target.value })} /></label><label>正文（Markdown）<textarea className="body-editor" rows={18} value={form.body} onChange={event => setForm({ ...form, body: event.target.value })} /></label><label>标签<input value={form.tags} onChange={event => setForm({ ...form, tags: event.target.value })} /></label>{article.compliance && <div className={`compliance-box ${article.compliance.passed ? "pass" : "fail"}`}><BookOpenCheck /><span><strong>{article.compliance.passed ? "合规检查通过" : "合规检查存在问题"}</strong>{article.compliance.issues.map(issue => <small key={issue.code}>{issue.message}</small>)}</span></div>}<div className="editor-actions"><button className="button secondary" disabled={save.isPending}>{save.isPending ? "保存中…" : "保存并重新送审"}</button><button className="button primary" type="button" disabled={review.isPending} onClick={() => review.mutate({ action: "approved", comment: "统一工作台人工审核通过" })}><Check size={16} />批准文章</button><button className="button danger ghost" type="button" onClick={requestChanges}><X size={16} />要求修改</button></div>{(save.error || review.error) && <p className="inline-error">{(save.error || review.error)?.message}</p>}</form>;
}

function VisualDesk({ article }: { article: EditorialArticle }) {
  const client = useQueryClient();
  const planQuery = useQuery({ queryKey: ["image-plan", article.id], queryFn: () => api<ImagePlan | null>(`/api/v1/editorial/articles/${article.id}/images/plan`) });
  const imagesQuery = useQuery({ queryKey: ["article-images", article.id], queryFn: () => api<ArticleImage[]>(`/api/v1/editorial/articles/${article.id}/images`) });
  const deliveryQuery = useQuery({ queryKey: ["article-delivery", article.id], queryFn: () => api<Delivery>(`/api/v1/editorial/articles/${article.id}/delivery`) });
  const invalidate = () => { client.invalidateQueries({ queryKey: ["image-plan", article.id] }); client.invalidateQueries({ queryKey: ["article-images", article.id] }); client.invalidateQueries({ queryKey: ["article-delivery", article.id] }); };
  const plan = useMutation({ mutationFn: () => api(`/api/v1/editorial/articles/${article.id}/images/plan`, jsonOptions("POST", { force: Boolean(planQuery.data) })), onSuccess: invalidate });
  const approvePlan = useMutation({ mutationFn: () => api(`/api/v1/editorial/articles/${article.id}/images/plan/review`, jsonOptions("POST", { action: "approved" })), onSuccess: invalidate });
  const generateImages = useMutation({ mutationFn: () => api(`/api/v1/editorial/articles/${article.id}/images/generate`, { method: "POST" }), onSuccess: invalidate });
  const reviewImage = useMutation({ mutationFn: ({ id, action }: { id: string; action: string }) => api(`/api/v1/editorial/images/${id}/review`, jsonOptions("POST", { action, reason: action === "rejected" ? "统一工作台人工驳回" : null })), onSuccess: invalidate });
  const imagePlan = planQuery.data; const images = imagesQuery.data || []; const delivery = deliveryQuery.data;
  return <><section className="panel visual-desk"><header className="section-heading"><div><p className="eyebrow">VISUAL DESK</p><h2>内容驱动配图</h2><span>先规划、再批准、最后生成，避免无效调用。</span></div><div className="editor-actions"><button className="button secondary" onClick={() => plan.mutate()} disabled={plan.isPending}><RefreshCcw size={15} />{imagePlan ? "重新规划" : "分析配图"}</button>{imagePlan?.status === "pending_review" && <button className="button primary" onClick={() => approvePlan.mutate()}>批准方案</button>}{imagePlan?.status === "approved" && <button className="button primary" onClick={() => window.confirm("将调用图片 API，可能产生费用。继续吗？") && generateImages.mutate()}><Image size={15} />生成空缺图片</button>}</div></header>{imagePlan ? <div className="image-plan"><div><strong>{imagePlan.content_summary}</strong>{imagePlan.review_reason && <p>{imagePlan.review_reason}</p>}<StatusBadge state={imagePlan.status === "approved" ? "healthy" : "warning"} label={imagePlan.status === "approved" ? "方案已批准" : "方案待确认"} /></div><div className="plan-slots">{imagePlan.items.map(item => <article key={`${item.role}-${item.position}`}><span>{item.role === "cover" ? "封面" : `正文 ${item.position}`}</span><strong>{item.label}</strong><p>{item.rationale}</p><small>{item.recommended_method === "official_material" ? "建议官方素材" : "建议 AI 生成"}</small></article>)}</div></div> : <EmptyState title="尚未分析配图方案" description="模型会先总结全文，再判断真正需要的图片数量和位置。" />}{images.length > 0 && <div className="image-review-list">{images.map(item => <article key={item.id}><div className="image-placeholder"><Image /></div><span><strong>{item.role === "cover" ? "封面图" : `正文图 ${item.position}`}</strong><StatusBadge state={item.review_status === "approved" ? "healthy" : item.review_status === "rejected" ? "critical" : "warning"} label={item.review_status} /></span>{item.review_status === "pending" && <div><button onClick={() => reviewImage.mutate({ id: item.id, action: "approved" })}><Check />批准</button><button onClick={() => reviewImage.mutate({ id: item.id, action: "rejected" })}><X />驳回</button></div>}</article>)}</div>}</section>
    <section className={`panel delivery-card ${delivery?.ready ? "ready" : "blocked"}`}><div><FileText /><span><p className="eyebrow">FINAL DRAFT</p><h2>{delivery?.ready ? "成稿已经就绪" : "成稿仍需人工完成"}</h2><p>{delivery?.ready ? `正文、合规和 ${delivery.images.length} 张必要配图均已通过。` : delivery?.blockers.join("；") || "等待正文和配图审核。"}</p></span></div>{delivery?.ready && <div className="editor-actions"><button className="button secondary" onClick={() => navigator.clipboard.writeText(delivery.copy_text)}>复制纯文本全稿</button><a className="button primary" href={`/api/v1/editorial/articles/${article.id}/delivery.zip`}><Download size={16} />下载完整成稿包</a></div>}</section>
  </>;
}
