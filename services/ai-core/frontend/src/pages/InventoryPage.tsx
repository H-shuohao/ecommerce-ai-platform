import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Boxes, History } from "lucide-react";
import { api, formatTime, jsonOptions } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { InventoryBalance, InventoryMovement } from "../types";
import { canWriteBusiness } from "../permissions";

export function InventoryPage() {
  const writable = canWriteBusiness();
  const client = useQueryClient();
  const [lowOnly, setLowOnly] = useState(false);
  const balances = useQuery({ queryKey: ["inventory"], queryFn: () => api<InventoryBalance[]>("/api/v1/backoffice/inventory") });
  const movements = useQuery({ queryKey: ["inventory-movements"], queryFn: () => api<InventoryMovement[]>("/api/v1/backoffice/inventory/movements?limit=30") });
  const adjust = useMutation({ mutationFn: ({ row, delta, reason }: { row: InventoryBalance; delta: number; reason: string }) => api(`/api/v1/backoffice/inventory/${row.product_id}/adjustments`, jsonOptions("POST", { delta, reason, expected_version: row.version })), onSuccess: () => { client.invalidateQueries({ queryKey: ["inventory"] }); client.invalidateQueries({ queryKey: ["inventory-movements"] }); } });
  const runAdjust = (row: InventoryBalance) => {
    const raw = window.prompt(`调整「${row.product_name}」可用库存\n正数入库，负数扣减`, "0");
    if (raw === null) return;
    const delta = Number(raw);
    if (!Number.isInteger(delta) || delta === 0) return window.alert("请输入非零整数");
    const reason = window.prompt("请输入调整原因（必填）")?.trim();
    if (reason && window.confirm(`确认库存变动 ${delta > 0 ? "+" : ""}${delta}？`)) adjust.mutate({ row, delta, reason });
  };
  if (balances.isLoading) return <LoadingState />;
  if (balances.error) return <ErrorState error={balances.error} retry={() => balances.refetch()} />;
  const rows = (balances.data || []).filter(row => !lowOnly || row.low_stock);
  return <div className={`business-page split-business ${writable ? "" : "readonly"}`}>
    <section className="panel business-toolbar full"><div><Boxes /><strong>库存余额</strong><span>人工调整使用乐观锁并写入业务审计</span></div><label className="check-filter"><input type="checkbox" checked={lowOnly} onChange={e => setLowOnly(e.target.checked)} />只看预警</label></section>
    {adjust.error && <p className="inline-error full">{(adjust.error as Error).message}</p>}
    <section className="panel table-panel"><div className="data-table-wrap"><table className="data-table"><thead><tr><th>商品</th><th>可用</th><th>占用</th><th>安全库存</th><th>状态</th><th>操作</th></tr></thead><tbody>{rows.map(row => <tr key={row.product_id}><td><strong>{row.product_name}</strong><small>{row.product_id} · v{row.version}</small></td><td className="number">{row.available_quantity}</td><td>{row.reserved_quantity}</td><td>{row.safety_stock}</td><td><StatusBadge state={row.low_stock ? "warning" : "healthy"} label={row.low_stock ? "库存预警" : "库存充足"} /></td><td><button className="table-button" disabled={adjust.isPending} onClick={() => runAdjust(row)}>人工调整</button></td></tr>)}</tbody></table></div></section>
    <aside className="panel movement-panel"><header><History size={17} /><strong>最近库存流水</strong></header>{movements.data?.length ? <div className="movement-list">{movements.data.map(item => <article key={item.id}><span className={item.delta > 0 ? "positive" : "negative"}>{item.delta > 0 ? "+" : ""}{item.delta}</span><div><strong>{item.product_id} · 余额 {item.balance_after}</strong><p>{item.reason} · {item.operator}</p></div><time>{formatTime(item.created_at)}</time></article>)}</div> : <EmptyState title="暂无变动流水" description="人工库存调整会记录在这里。" />}</aside>
  </div>;
}
