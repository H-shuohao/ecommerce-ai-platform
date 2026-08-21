import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Play, RefreshCw, Stethoscope } from "lucide-react";
import { Link } from "react-router-dom";
import { api, formatTime, jsonOptions } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { CheckCategory, SelfCheckReport } from "../types";

const categoryLabels: Record<CheckCategory, string> = { runtime: "运行环境", configuration: "部署配置", database: "数据库", jobs: "任务", ai: "AI 能力", frontend: "前端产物", engineering: "工程质量" };
export function SelfCheckPage() {
  const client = useQueryClient();
  const [category, setCategory] = useState("");
  const reports = useQuery({ queryKey: ["self-check-reports"], queryFn: () => api<SelfCheckReport[]>("/api/v1/system/self-check/reports?limit=20"), refetchInterval: 60_000 });
  const run = useMutation({ mutationFn: () => api<SelfCheckReport>("/api/v1/system/self-check/runs", jsonOptions("POST")), onSuccess: () => client.invalidateQueries({ queryKey: ["self-check-reports"] }) });
  const latestRuntime = reports.data?.find(item => item.mode === "runtime");
  const latestEngineering = reports.data?.find(item => item.mode === "engineering");
  const checks = useMemo(() => (latestRuntime?.checks || []).filter(item => !category || item.category === category), [latestRuntime, category]);
  if (reports.isLoading) return <LoadingState />;
  if (reports.error) return <ErrorState error={reports.error} retry={() => reports.refetch()} />;
  return <div className="self-check-page">
    <section className="panel self-check-hero"><div><span className="hero-icon"><Stethoscope /></span><div><p className="eyebrow">PROJECT SELF CHECK</p><h2>项目自检中心</h2><span>网页只运行无副作用检查；测试、构建和依赖审计由开发机或 CI 生成工程报告。</span></div></div><button className="primary-action" disabled={run.isPending} onClick={() => run.mutate()}>{run.isPending ? <RefreshCw className="spin" /> : <Play />}运行自检</button></section>
    {run.error && <p className="inline-error">{(run.error as Error).message}</p>}
    <section className="check-summary-grid"><Summary report={latestRuntime} label="运行自检" /><Summary report={latestEngineering} label="工程自检" stale /></section>
    <section className="panel checks-panel"><header className="section-heading"><div><p className="eyebrow">RUNTIME EVIDENCE</p><h2>检查明细</h2><span>{latestRuntime ? `生成于 ${formatTime(latestRuntime.generated_at)} · ${latestRuntime.duration_ms}ms` : "尚未生成运行报告"}</span></div><select value={category} onChange={e => setCategory(e.target.value)}><option value="">全部类别</option>{Object.entries(categoryLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></header>{checks.length ? <div className="check-list">{checks.map(item => <article key={item.id}><StatusBadge state={item.status === "passed" ? "healthy" : item.status === "failed" ? "critical" : item.status} label={item.status} /><div><small>{categoryLabels[item.category]}</small><strong>{item.title}</strong><p>{item.detail}</p>{item.suggestion && <em>建议：{item.suggestion}</em>}</div>{item.action_route && <Link to={item.action_route}>前往处理 <ExternalLink size={13} /></Link>}<details><summary>证据</summary><pre>{JSON.stringify(item.evidence || {}, null, 2)}</pre></details></article>)}</div> : <EmptyState title="暂无检查结果" description="点击“运行自检”生成一份新的运行报告。" />}</section>
    <section className="diagnostic-links panel"><strong>管理员诊断入口</strong><span>诊断工具在新窗口打开，不嵌入业务工作台。</span><div><a href="/docs" target="_blank">Swagger <ExternalLink /></a><a href="/metrics" target="_blank">Prometheus 指标 <ExternalLink /></a><a href="http://127.0.0.1:3000" target="_blank">Grafana <ExternalLink /></a><a href="/mcp" target="_blank">MCP <ExternalLink /></a></div></section>
  </div>;
}

function Summary({ report, label, stale = false }: { report?: SelfCheckReport; label: string; stale?: boolean }) {
  const expired = stale && report && Date.now() - new Date(report.generated_at).getTime() > 86_400_000;
  return <article className="panel check-summary"><header><strong>{label}</strong><StatusBadge state={!report ? "idle" : expired ? "warning" : report.status === "passed" ? "healthy" : report.status === "failed" ? "critical" : report.status} label={!report ? "无报告" : expired ? "结果已过期" : report.status} /></header>{report ? <><div><span><b>{report.summary.passed}</b>通过</span><span><b>{report.summary.warnings}</b>警告</span><span><b>{report.summary.failed}</b>失败</span><span><b>{report.summary.skipped}</b>跳过</span></div><small>{formatTime(report.generated_at)}</small></> : <p>尚未发现可读取的报告。</p>}</article>;
}
