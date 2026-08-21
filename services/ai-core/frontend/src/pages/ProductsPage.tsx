import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PackageSearch, Pencil, Power } from "lucide-react";
import { api, formatTime, jsonOptions } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { BackofficeProduct } from "../types";
import { canWriteBusiness } from "../permissions";

export function ProductsPage() {
  const writable = canWriteBusiness();
  const client = useQueryClient();
  const [keyword, setKeyword] = useState("");
  const [status, setStatus] = useState("");
  const query = useQuery({ queryKey: ["backoffice-products"], queryFn: () => api<BackofficeProduct[]>("/api/v1/backoffice/products") });
  const mutation = useMutation({
    mutationFn: ({ product, change }: { product: BackofficeProduct; change: Partial<Pick<BackofficeProduct, "price" | "status">> & { reason: string } }) =>
      api<BackofficeProduct>(`/api/v1/backoffice/products/${product.id}`, jsonOptions("PATCH", { ...change, expected_version: product.version })),
    onSuccess: () => client.invalidateQueries({ queryKey: ["backoffice-products"] }),
  });
  const rows = useMemo(() => (query.data || []).filter(item =>
    (!keyword || `${item.id}${item.name}${item.category}`.toLowerCase().includes(keyword.toLowerCase())) && (!status || item.status === status)
  ), [query.data, keyword, status]);

  const editPrice = (product: BackofficeProduct) => {
    const raw = window.prompt(`修改「${product.name}」售价`, String(product.price));
    if (raw === null) return;
    const price = Number(raw);
    if (!Number.isFinite(price) || price < 0) return window.alert("请输入有效的非负价格");
    const reason = window.prompt("请输入调价原因（必填）")?.trim();
    if (!reason) return;
    if (window.confirm(`确认将价格改为 ¥${price.toFixed(2)}？`)) mutation.mutate({ product, change: { price, reason } });
  };
  const toggle = (product: BackofficeProduct) => {
    const next = product.status === "active" ? "inactive" : "active";
    const reason = window.prompt(`请输入${next === "active" ? "上架" : "下架"}原因（必填）`)?.trim();
    if (reason && window.confirm(`确认${next === "active" ? "上架" : "下架"}「${product.name}」？`)) mutation.mutate({ product, change: { status: next, reason } });
  };

  if (query.isLoading) return <LoadingState />;
  if (query.error) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  return <div className={`business-page ${writable ? "" : "readonly"}`}>
    <section className="panel business-toolbar"><div><PackageSearch /><strong>商品主数据</strong><span>价格与上下架调整会立即同步给 AI 客服</span></div><div className="filters"><input value={keyword} onChange={e => setKeyword(e.target.value)} placeholder="搜索商品 / SKU / 分类" /><select value={status} onChange={e => setStatus(e.target.value)}><option value="">全部状态</option><option value="active">在售</option><option value="inactive">已下架</option><option value="draft">草稿</option></select></div></section>
    {mutation.error && <p className="inline-error">{(mutation.error as Error).message}</p>}
    <section className="panel table-panel">{rows.length ? <div className="data-table-wrap"><table className="data-table"><thead><tr><th>商品</th><th>分类 / 品牌</th><th>售价</th><th>状态</th><th>版本</th><th>更新时间</th><th>操作</th></tr></thead><tbody>{rows.map(product => <tr key={product.id}><td><strong>{product.name}</strong><small>{product.id}</small></td><td>{product.category}<small>{product.brand}</small></td><td className="number">¥{product.price.toFixed(2)}</td><td><StatusBadge state={product.status === "active" ? "healthy" : "idle"} label={product.status === "active" ? "在售" : product.status === "inactive" ? "已下架" : "草稿"} /></td><td>v{product.version}</td><td>{formatTime(product.updated_at)}</td><td><div className="row-actions"><button disabled={mutation.isPending} onClick={() => editPrice(product)}><Pencil size={14} />调价</button><button disabled={mutation.isPending} onClick={() => toggle(product)}><Power size={14} />{product.status === "active" ? "下架" : "上架"}</button></div></td></tr>)}</tbody></table></div> : <EmptyState title="没有匹配的商品" description="调整搜索或状态筛选条件。" />}</section>
  </div>;
}
