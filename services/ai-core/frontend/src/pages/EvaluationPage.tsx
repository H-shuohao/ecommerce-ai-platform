import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Bot, CheckCircle2, Clock3, Play, ShieldCheck, Wrench } from "lucide-react";
import { api, formatTime, jsonOptions } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { AgentRun } from "../types";

type EvalRun = { run_id: string; total_cases: number; passed_cases: number; failed_cases: number; pass_rate: number; tool_selection_accuracy: number; average_duration_ms: number; p95_duration_ms: number; created_at: string };
type AgentMetrics = { total_runs: number; success_runs: number; failed_runs: number; success_rate: number; average_duration_ms: number; rag_usage_rate: number; total_tool_calls: number };

export function EvaluationPage() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["evaluation-center"], queryFn: async () => {
    const [evaluations, runs, metrics] = await Promise.all([
      api<EvalRun[]>("/api/v1/evaluations/presales/runs?limit=20"),
      api<AgentRun[]>("/api/v1/agents/runs?limit=30"),
      api<AgentMetrics>("/api/v1/agents/runs/metrics"),
    ]); return { evaluations, runs, metrics };
  }});
  const runEval = useMutation({ mutationFn: () => api("/api/v1/evaluations/presales/run", jsonOptions("POST")), onSuccess: () => client.invalidateQueries({ queryKey: ["evaluation-center"] }) });
  if (query.isLoading) return <LoadingState label="正在读取评测和运行证据" />;
  if (query.error || !query.data) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const { evaluations, runs, metrics } = query.data;
  const latest = evaluations[0];
  return <div className="stack-page">
    <section className="evaluation-hero panel"><div><p className="eyebrow">EVIDENCE, NOT IMPRESSION</p><h2>验证系统能否稳定复现</h2><p>固定题集检查工具选择、答案和耗时；运行轨迹负责解释每一次结果。</p></div><button className="button primary" onClick={() => runEval.mutate()} disabled={runEval.isPending}><Play size={16} />{runEval.isPending ? "评测执行中…" : "运行售前固定评测"}</button></section>
    {runEval.error && <p className="inline-error">{runEval.error.message}</p>}
    <section className="task-summary-row eval-cards">
      <MetricCard icon={ShieldCheck} label="最新固定评测" value={latest ? `${latest.pass_rate.toFixed(1)}%` : "—"} copy={latest ? `${latest.passed_cases}/${latest.total_cases} 通过` : "还没有评测记录"} />
      <MetricCard icon={Wrench} label="工具选择准确率" value={latest ? `${latest.tool_selection_accuracy.toFixed(1)}%` : "—"} copy="仅对应当前固定题集" />
      <MetricCard icon={Activity} label="真实运行成功率" value={metrics.total_runs ? `${metrics.success_rate.toFixed(1)}%` : "—"} copy={`${metrics.total_runs} 次可追踪运行`} />
      <MetricCard icon={Clock3} label="平均耗时" value={metrics.total_runs ? `${Math.round(metrics.average_duration_ms)}ms` : "—"} copy="当前本机实例" />
    </section>
    <section className="two-column evidence-columns">
      <article className="panel list-panel"><header className="section-heading"><div><h2>固定评测历史</h2><span>不要把固定案例通过率外推到全部问题。</span></div></header>{evaluations.length ? <div className="data-list">{evaluations.map(item => <article key={item.run_id}><div className="data-list-main"><StatusBadge state={item.failed_cases ? "warning" : "healthy"} /><strong>{item.passed_cases}/{item.total_cases} 通过</strong><span>工具准确率 {item.tool_selection_accuracy.toFixed(1)}% · P95 {Math.round(item.p95_duration_ms)}ms</span></div><time>{formatTime(item.created_at)}</time></article>)}</div> : <EmptyState title="暂无评测历史" description="运行一次固定评测后，可以在这里比较版本证据。" />}</article>
      <article className="panel list-panel"><header className="section-heading"><div><h2>最近 Agent Run</h2><span>每次回答都能追溯到工具、参数和耗时。</span></div></header>{runs.length ? <div className="data-list">{runs.map(item => <article key={item.id}><div className="data-list-main"><StatusBadge state={item.status === "success" ? "healthy" : "critical"} /><strong>{item.question}</strong><span>{item.rag_used ? "使用 RAG" : "未使用 RAG"} · {item.duration_ms}ms</span></div><time>{formatTime(item.created_at)}</time></article>)}</div> : <EmptyState title="还没有运行记录" description="在售前工作区发起一次内部对话后会生成 Run。" />}</article>
    </section>
  </div>;
}

function MetricCard({ icon: Icon, label, value, copy }: { icon: typeof Bot; label: string; value: string; copy: string }) {
  return <article className="summary-card panel"><Icon /><div><span>{label}</span><strong>{value}</strong><small>{copy}</small></div></article>;
}
