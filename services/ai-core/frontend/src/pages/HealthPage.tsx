import { useQuery } from "@tanstack/react-query";
import { Activity, BellRing, BookOpen, Boxes, ExternalLink, Gauge, RadioTower, Server } from "lucide-react";
import { api } from "../api";
import { ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";

type HealthData = { status: string; service: string; docs?: string };
type ReadyData = { status: string; components: Record<string, boolean> };
type HttpMetrics = { total_requests: number; in_flight_requests: number; success_requests: number; server_error_requests: number; average_duration_ms: number; p95_duration_ms: number; p99_duration_ms: number; sample_size: number };
type AlertReport = { status: "healthy" | "warning" | "critical"; evaluated: boolean; sample_size: number; server_error_rate_percent: number; alerts: Array<{ code: string; severity: string; message: string }> };

export function HealthPage() {
  const query = useQuery({ queryKey: ["system-health"], queryFn: async () => {
    const health = await api<HealthData>("/health");
    const readyResponse = await fetch("/ready"); const ready = await readyResponse.json() as ReadyData;
    const [metrics, alerts] = await Promise.all([api<HttpMetrics>("/api/v1/metrics/http"), api<AlertReport>("/api/v1/metrics/alerts")]);
    return { health, ready, metrics, alerts };
  }, refetchInterval: 15_000 });
  if (query.isLoading) return <LoadingState label="正在检查服务和依赖" />;
  if (query.error || !query.data) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const { health, ready, metrics, alerts } = query.data;
  const componentLabels: Record<string, string> = { llm: "方舟 LLM", rag: "知识库 RAG", rtc: "RTC 语音", batch_asr: "批量 ASR" };
  return <div className="stack-page">
    <section className="health-banner panel"><div className={`health-orbit ${ready.status === "ready" ? "ok" : "partial"}`}><Server /></div><div><p className="eyebrow">SYSTEM READINESS</p><h2>{ready.status === "ready" ? "核心 AI 服务已就绪" : "核心服务可运行，部分依赖未配置"}</h2><p>存活检查与业务就绪分开判断，避免只看进程存在。</p></div><StatusBadge state={ready.status === "ready" ? "healthy" : "warning"} /></section>
    <section className="task-summary-row eval-cards">
      <HealthMetric icon={RadioTower} label="请求总数" value={String(metrics.total_requests)} copy="当前进程累计" />
      <HealthMetric icon={Gauge} label="P95 延迟" value={`${metrics.p95_duration_ms}ms`} copy={`${metrics.sample_size} 个近期样本`} />
      <HealthMetric icon={Activity} label="在途请求" value={String(metrics.in_flight_requests)} copy="当前正在处理" />
      <HealthMetric icon={BellRing} label="5xx 错误率" value={`${alerts.server_error_rate_percent}%`} copy={alerts.evaluated ? "已达到评估样本量" : "样本不足，暂不判定"} />
    </section>
    <section className="two-column">
      <article className="panel list-panel"><header className="section-heading compact"><div><h2>外部依赖</h2><span>只显示是否配置，不读取或展示凭据。</span></div></header><div className="component-grid">{Object.entries(ready.components).map(([name, configured]) => <div key={name}><span><strong>{componentLabels[name] || name}</strong><small>{configured ? "配置完整" : "尚未配置"}</small></span><StatusBadge state={configured ? "healthy" : "idle"} /></div>)}</div></article>
      <article className="panel list-panel"><header className="section-heading compact"><div><h2>当前告警判定</h2><span>阈值只在达到最小样本量后生效。</span></div><StatusBadge state={alerts.status} /></header>{alerts.alerts.length ? <div className="alert-list">{alerts.alerts.map(alert => <div key={alert.code}><BellRing /><span><strong>{alert.code}</strong><small>{alert.message}</small></span></div>)}</div> : <div className="healthy-message"><Activity /><span><strong>没有触发进程内告警</strong><small>{alerts.evaluated ? "延迟、5xx 和并发均在阈值内。" : "当前样本不足，保持观察。"}</small></span></div>}</article>
    </section>
    <section className="panel tool-links"><header className="section-heading"><div><h2>维护与诊断入口</h2><span>这些工具在新标签页打开，不嵌入工作台。</span></div></header><div><ToolLink href="/docs" icon={BookOpen} label="Swagger API" copy="接口与请求调试" /><ToolLink href="http://127.0.0.1:3000" icon={Gauge} label="Grafana" copy="可视化监控仪表盘" /><ToolLink href="http://127.0.0.1:9090" icon={Activity} label="Prometheus" copy="指标查询与规则" /><ToolLink href="http://127.0.0.1:9093" icon={BellRing} label="Alertmanager" copy="告警路由与静默" /><ToolLink href="http://127.0.0.1:9087" icon={Boxes} label="告警收件箱" copy="查看 firing / resolved" /><ToolLink href="/mcp/" icon={RadioTower} label="MCP 端点" copy="共享能力协议入口" /></div></section>
  </div>;
}

function HealthMetric({ icon: Icon, label, value, copy }: { icon: typeof Activity; label: string; value: string; copy: string }) { return <article className="summary-card panel"><Icon /><div><span>{label}</span><strong>{value}</strong><small>{copy}</small></div></article>; }
function ToolLink({ href, icon: Icon, label, copy }: { href: string; icon: typeof Activity; label: string; copy: string }) { return <a href={href} target="_blank" rel="noreferrer"><Icon /><span><strong>{label}</strong><small>{copy}</small></span><ExternalLink /></a>; }
