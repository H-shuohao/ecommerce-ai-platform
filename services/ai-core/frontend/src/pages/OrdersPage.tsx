import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, ShoppingBag } from "lucide-react";
import { api, formatTime, jsonOptions } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { BackofficeOrder } from "../types";
import { canWriteBusiness } from "../permissions";

const labels = { paid: "待发货", shipped: "已发货", completed: "已完成", cancelled: "已取消" };
export function OrdersPage() {
  const writable = canWriteBusiness();
  const client = useQueryClient();
  const [keyword, setKeyword] = useState("");
  const [status, setStatus] = useState("");
  const [expanded, setExpanded] = useState<string>();
  const query = useQuery({ queryKey: ["orders"], queryFn: () => api<BackofficeOrder[]>("/api/v1/backoffice/orders") });
  const transition = useMutation({ mutationFn: ({ order, action, reason, tracking_number }: { order: BackofficeOrder; action: "ship" | "complete" | "cancel"; reason: string; tracking_number?: string }) => api(`/api/v1/backoffice/orders/${order.id}/transitions`, jsonOptions("POST", { action, reason, tracking_number, expected_version: order.version })), onSuccess: () => client.invalidateQueries({ queryKey: ["orders"] }) });
  const rows = useMemo(() => (query.data || []).filter(order => (!status || order.status === status) && (!keyword || `${order.id}${order.customer_id}${order.items.map(i => i.product_name).join("")}`.toLowerCase().includes(keyword.toLowerCase()))), [query.data, keyword, status]);
  const act = (order: BackofficeOrder, action: "ship" | "complete" | "cancel") => {
    const tracking_number = action === "ship" ? window.prompt("请输入物流单号（必填）")?.trim() : undefined;
    if (action === "ship" && !tracking_number) return;
    const reason = window.prompt("请输入操作原因（必填）")?.trim();
    if (reason && window.confirm(`确认对订单 ${order.id} 执行${action === "ship" ? "发货" : action === "complete" ? "完成" : "取消"}？`)) transition.mutate({ order, action, reason, tracking_number });
  };
  if (query.isLoading) return <LoadingState />;
  if (query.error) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  return <div className={`business-page ${writable ? "" : "readonly"}`}>
    <section className="panel business-toolbar"><div><ShoppingBag /><strong>订单履约</strong><span>只允许待发货 → 已发货 → 已完成，或待发货 → 已取消</span></div><div className="filters"><input value={keyword} onChange={e => setKeyword(e.target.value)} placeholder="搜索订单 / 客户 / 商品" /><select value={status} onChange={e => setStatus(e.target.value)}><option value="">全部状态</option>{Object.entries(labels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></div></section>
    {transition.error && <p className="inline-error">{(transition.error as Error).message}</p>}
    <section className="panel table-panel">{rows.length ? <div className="data-table-wrap"><table className="data-table orders-table"><thead><tr><th>订单 / 客户</th><th>金额</th><th>状态</th><th>物流</th><th>下单时间</th><th>操作</th><th /></tr></thead><tbody>{rows.map(order => <>{<tr key={order.id}><td><strong>{order.id}</strong><small>{order.customer_id} · {order.items.length} 种商品 · v{order.version}</small></td><td className="number">¥{order.total_amount.toFixed(2)}</td><td><StatusBadge state={order.status === "cancelled" ? "critical" : order.status === "paid" ? "warning" : order.status === "completed" ? "healthy" : "info"} label={labels[order.status]} /></td><td>{order.tracking_number || "—"}</td><td>{formatTime(order.created_at)}</td><td><div className="row-actions">{order.status === "paid" && <><button onClick={() => act(order, "ship")}>发货</button><button className="danger" onClick={() => act(order, "cancel")}>取消</button></>}{order.status === "shipped" && <button onClick={() => act(order, "complete")}>确认完成</button>}</div></td><td><button className="icon-button" aria-label="查看订单明细" onClick={() => setExpanded(expanded === order.id ? undefined : order.id)}>{expanded === order.id ? <ChevronUp /> : <ChevronDown />}</button></td></tr>}{expanded === order.id && <tr className="order-detail" key={`${order.id}-detail`}><td colSpan={7}><div>{order.items.map(item => <span key={item.product_id}><strong>{item.product_name}</strong>{item.product_id} · {item.quantity} × ¥{item.unit_price.toFixed(2)}</span>)}</div></td></tr>}</>)}</tbody></table></div> : <EmptyState title="没有匹配的订单" description="调整订单号、客户或状态筛选条件。" />}</section>
  </div>;
}
