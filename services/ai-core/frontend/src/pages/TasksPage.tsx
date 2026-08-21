import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardList, Film, FileText, RotateCcw } from "lucide-react";
import { api, formatTime, jsonOptions } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { OperationsTask } from "../types";

type AsyncJob = { id: string; status: string; stage?: string; product_id: string; platform?: string; error?: string; attempt_count: number; max_attempts: number; updated_at: string };

export function TasksPage() {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["tasks-center"],
    queryFn: async () => {
      const [operations, clips, content] = await Promise.all([
        api<OperationsTask[]>("/api/v1/agents/operations/tasks"),
        api<AsyncJob[]>("/api/v1/agents/live-clips/pipelines?limit=100"),
        api<AsyncJob[]>("/api/v1/agents/content/jobs?limit=100"),
      ]);
      return { operations, clips, content };
    },
  });
  const retry = useMutation({
    mutationFn: ({ kind, id }: { kind: "clips" | "content"; id: string }) => api(`/api/v1/${kind === "clips" ? "agents/live-clips/pipelines" : "agents/content/jobs"}/${id}/retry`, jsonOptions("POST")),
    onSuccess: () => client.invalidateQueries({ queryKey: ["tasks-center"] }),
  });
  if (query.isLoading) return <LoadingState label="正在汇总异步任务" />;
  if (query.error || !query.data) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const { operations, clips, content } = query.data;
  return <div className="stack-page">
    <section className="task-summary-row">
      <SummaryCard icon={ClipboardList} label="运营行动" value={operations.filter(item => !["completed", "cancelled"].includes(item.status)).length} copy="需要人工推进" />
      <SummaryCard icon={Film} label="直播切片" value={clips.filter(item => ["queued", "running"].includes(item.status)).length} copy="排队或执行中" />
      <SummaryCard icon={FileText} label="内容生成" value={content.filter(item => ["queued", "running"].includes(item.status)).length} copy="异步生成中" />
    </section>
    <TaskSection title="运营行动任务" copy="建议只有经过人工批准后，才会成为行动任务。" items={operations.map(item => ({ ...item, subtitle: item.scope_key }))} />
    <AsyncSection title="直播切片流水线" jobs={clips} kind="clips" retry={payload => retry.mutate(payload)} />
    <AsyncSection title="内容生成任务" jobs={content} kind="content" retry={payload => retry.mutate(payload)} />
  </div>;
}

function SummaryCard({ icon: Icon, label, value, copy }: { icon: typeof ClipboardList; label: string; value: number; copy: string }) {
  return <article className="summary-card panel"><Icon /><div><span>{label}</span><strong>{value}</strong><small>{copy}</small></div></article>;
}

function TaskSection({ title, copy, items }: { title: string; copy: string; items: Array<OperationsTask & { subtitle: string }> }) {
  return <section className="panel list-panel"><header className="section-heading"><div><h2>{title}</h2><span>{copy}</span></div></header>
    {items.length ? <div className="data-list">{items.map(item => <article key={item.id}><div className="data-list-main"><StatusBadge state={item.status} /><strong>{item.title}</strong><span>{item.subtitle}</span></div><time>{formatTime(item.updated_at)}</time></article>)}</div> : <EmptyState title="暂无运营任务" description="批准运营分析建议后，任务会集中出现在这里。" />}
  </section>;
}

function AsyncSection({ title, jobs, kind, retry }: { title: string; jobs: AsyncJob[]; kind: "clips" | "content"; retry: (value: { kind: "clips" | "content"; id: string }) => void }) {
  return <section className="panel list-panel"><header className="section-heading"><div><h2>{title}</h2><span>失败任务仅在仍有重试次数时允许再次提交。</span></div></header>
    {jobs.length ? <div className="data-list">{jobs.map(job => <article key={job.id}><div className="data-list-main"><StatusBadge state={job.status} /><strong>商品 {job.product_id}{job.platform ? ` · ${job.platform}` : ""}</strong><span>{job.stage || `尝试 ${job.attempt_count}/${job.max_attempts}`}{job.error ? ` · ${job.error}` : ""}</span></div><time>{formatTime(job.updated_at)}</time>{job.status === "failed" && job.attempt_count < job.max_attempts && <button className="button small secondary" onClick={() => retry({ kind, id: job.id })}><RotateCcw size={14} />重试</button>}</article>)}</div> : <EmptyState title="还没有任务记录" description="提交对应业务任务后，这里会显示阶段和结果。" />}
  </section>;
}
