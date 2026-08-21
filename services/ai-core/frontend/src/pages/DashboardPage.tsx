import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Bot, Boxes, Database, FileCheck2, Gauge, Layers3, Megaphone, Package, PackageOpen, RotateCcw, ShoppingBag } from "lucide-react";
import { Link } from "react-router-dom";
import { api, formatTime } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { WorkbenchSummary } from "../types";

const workspaceCards = [
  { to: "/workbench/products", label: "商品中心", copy: "价格与上下架", icon: Package, tone: "blue" },
  { to: "/workbench/orders", label: "订单中心", copy: "交易与履约", icon: ShoppingBag, tone: "amber" },
  { to: "/workbench/inventory", label: "库存中心", copy: "库存预警与流水", icon: Boxes, tone: "green" },
  { to: "/workbench/service", label: "客服中心", copy: "AI 客服与订单查询", icon: Bot, tone: "blue" },
  { to: "/workbench/analytics", label: "经营分析", copy: "质检、审核与复盘", icon: Gauge, tone: "amber" },
];
const businessFlow = [
  { label: "商品", copy: "主数据与定价", to: "/workbench/products", icon: Package },
  { label: "流量与营销", copy: "内容与活动", to: "/workbench/analytics/content", icon: Megaphone },
  { label: "交易", copy: "订单状态", to: "/workbench/orders", icon: ShoppingBag },
  { label: "库存履约", copy: "库存与发货", to: "/workbench/inventory", icon: Boxes },
  { label: "客户服务", copy: "咨询与工具轨迹", to: "/workbench/service", icon: Bot },
  { label: "经营复盘", copy: "数据与决策证据", to: "/workbench/analytics", icon: RotateCcw },
];

export function DashboardPage() {
  const query = useQuery({ queryKey: ["workbench-summary"], queryFn: () => api<WorkbenchSummary>("/api/v1/workbench/summary"), refetchInterval: 30_000 });
  if (query.isLoading) return <LoadingState />;
  if (query.error || !query.data) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const data = query.data;
  return <div className="dashboard-grid">
    <section className="attention-board panel">
      <header className="section-heading">
        <div><p className="eyebrow">REQUIRES ATTENTION</p><h2>现在需要你决定的事</h2></div>
        <StatusBadge state={data.system.status} label={data.system.status === "healthy" ? "系统可用" : "存在待处理项"} />
      </header>
      {data.attention_items.length ? <div className="attention-list">{data.attention_items.slice(0, 7).map(item =>
        <Link to={item.action_route} className={`attention-item severity-${item.severity}`} key={item.id}>
          <span className="attention-mark" /><span className="attention-copy"><small>{item.source}</small><strong>{item.title}</strong><em>{item.description}</em></span>
          <time>{formatTime(item.created_at)}</time><ArrowRight size={17} />
        </Link>)}</div> : <EmptyState title="当前没有需要处理的事项" description="系统会把失败任务、待审核内容和运行告警集中到这里。" />}
    </section>

    <aside className="snapshot panel">
      <header className="section-heading compact"><div><p className="eyebrow">LIVE SNAPSHOT</p><h2>本机快照</h2></div><span className="live-pulse" /></header>
      <dl className="snapshot-list">
        <div><dt><FileCheck2 />待人工处理</dt><dd>{data.metrics.pending_reviews + data.metrics.open_tasks}</dd></div>
        <div><dt><Layers3 />执行中任务</dt><dd>{data.metrics.active_jobs}</dd></div>
        <div><dt><PackageOpen />可用素材</dt><dd>{data.metrics.media_assets}</dd></div>
        <div><dt><Gauge />Agent 成功率</dt><dd>{data.metrics.agent_total_runs ? `${data.metrics.agent_success_rate.toFixed(1)}%` : "—"}</dd></div>
      </dl>
      <p className="snapshot-foot">更新于 {formatTime(data.generated_at)} · {data.environment}</p>
    </aside>

    <section className="workspace-launchers">{workspaceCards.map(({ to, label, copy, icon: Icon, tone }) =>
      <Link className={`workspace-card ${tone}`} to={to} key={to}><span><Icon /></span><div><strong>{label}</strong><p>{copy}</p></div><ArrowRight /></Link>)}</section>

    <section className="flow-rail panel business-flow-panel">
      <header className="section-heading"><div><p className="eyebrow">BUSINESS VALUE CHAIN</p><h2>商品到复盘的业务轨道</h2><span>这是内部经营链路；AI 能力嵌入业务节点，不作为独立系统堆叠。</span></div></header>
      <div className="business-flow">{businessFlow.map(({ label, copy, to, icon: Icon }, index) => <div className="business-flow-step" key={to}><Link to={to}><Icon /><strong>{label}</strong><span>{copy}</span></Link>{index < businessFlow.length - 1 && <ArrowRight />}</div>)}</div>
    </section>

    <section className="evidence-strip panel">
      <div className="evidence-title"><Database /><div><strong>数字的适用范围</strong><span>工作台不会把演示结果包装成商业结果</span></div></div>
      {data.evidence_scope.map(item => <div className={`evidence-chip ${item.tone}`} key={item.label}><strong>{item.label}</strong><span>{item.description}</span></div>)}
    </section>
  </div>;
}
