import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Database, File, Image, Upload, Video } from "lucide-react";
import { api, formatTime } from "../api";
import { EmptyState, ErrorState, LoadingState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { MediaAsset, OperationsRelease } from "../types";

type Catalog = { total_assets: number; assets: Array<{ name: string; source_type: string; description: string; record_count?: number; status: string; owner: string }> };
type Quality = { dataset: string; quality_score: number; passed_checks: number; failed_checks: number; checks: Array<{ name: string; passed: boolean; issue_count: number }> };

export function DataAssetsPage() {
  const [filter, setFilter] = useState("all");
  const client = useQueryClient();
  const query = useQuery({ queryKey: ["data-assets"], queryFn: async () => {
    const [catalog, quality, commerceReleases, operationsReleases, assets] = await Promise.all([
      api<Catalog>("/api/v1/data-platform/catalog"), api<Quality>("/api/v1/data-platform/quality/commerce"),
      api<OperationsRelease[]>("/api/v1/data-platform/releases/commerce"), api<OperationsRelease[]>("/api/v1/data-platform/releases/operations"),
      api<{ items: MediaAsset[]; total: number }>("/api/v1/assets?limit=100"),
    ]); return { catalog, quality, commerceReleases, operationsReleases, assets: assets.items };
  }});
  const upload = useMutation({ mutationFn: (form: FormData) => api<MediaAsset>("/api/v1/assets/upload", { method: "POST", body: form }), onSuccess: () => client.invalidateQueries({ queryKey: ["data-assets"] }) });
  const submit = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); upload.mutate(new FormData(event.currentTarget)); event.currentTarget.reset(); };
  if (query.isLoading) return <LoadingState label="正在读取数据目录与素材" />;
  if (query.error || !query.data) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  const { catalog, quality, commerceReleases, operationsReleases, assets } = query.data;
  const visible = filter === "all" ? assets : assets.filter(asset => asset.asset_type === filter);
  return <div className="stack-page">
    <section className="data-hero panel"><div><p className="eyebrow">TRUSTED INPUTS</p><h2>先确认数据可信，再交给 Agent</h2><p>数据库负责保存；这里负责质量、版本、来源和可复用关系。</p></div><div className="quality-dial"><span>{quality.quality_score.toFixed(0)}</span><small>商品数据质量分</small></div></section>
    <section className="two-column">
      <article className="panel list-panel"><header className="section-heading compact"><div><h2>数据资产目录</h2><span>{catalog.total_assets} 项登记资产</span></div></header><div className="catalog-list">{catalog.assets.map(asset => <div key={asset.name}><Database /><span><strong>{asset.name}</strong><small>{asset.description}</small></span><StatusBadge state={asset.status === "available" ? "healthy" : "idle"} /></div>)}</div></article>
      <article className="panel list-panel"><header className="section-heading compact"><div><h2>当前质量门禁</h2><span>{quality.passed_checks} 项通过 · {quality.failed_checks} 项失败</span></div></header><div className="check-grid">{quality.checks.map(check => <div key={check.name}><i className={check.passed ? "pass" : "fail"} /><span>{check.name}</span><small>{check.issue_count ? `${check.issue_count} 个问题` : "通过"}</small></div>)}</div></article>
    </section>
    <section className="panel list-panel"><header className="section-heading"><div><h2>版本记录</h2><span>发布与人工激活分离，历史版本可回滚。</span></div></header><div className="release-columns"><ReleaseList title="商品数据" items={commerceReleases} /><ReleaseList title="运营数据" items={operationsReleases} /></div></section>
    <section className="panel asset-panel"><header className="section-heading"><div><h2>多模态素材中心</h2><span>真实文件上传、签名校验、SHA-256 去重和来源关系。</span></div><div className="segmented">{["all", "image", "video", "text"].map(value => <button className={filter === value ? "active" : ""} onClick={() => setFilter(value)} key={value}>{({ all: "全部", image: "图片", video: "视频", text: "文本" } as Record<string, string>)[value]}</button>)}</div></header>
      <form className="upload-row" onSubmit={submit}><label><Upload /><span>选择文件</span><input name="file" type="file" required /></label><input name="title" placeholder="素材标题" required /><input name="product_id" placeholder="商品 ID（可选）" /><input name="tags" placeholder="标签，英文逗号分隔" /><button className="button primary" disabled={upload.isPending}>{upload.isPending ? "上传中…" : "上传素材"}</button></form>
      {upload.error && <p className="inline-error">{upload.error.message}</p>}
      {visible.length ? <div className="asset-grid">{visible.map(asset => <article key={asset.id}><div className={`asset-icon ${asset.asset_type}`}>{asset.asset_type === "image" ? <Image /> : asset.asset_type === "video" ? <Video /> : <File />}</div><div><strong>{asset.title}</strong><span>{asset.product_id || "未绑定商品"} · {asset.source}</span><small>{formatTime(asset.created_at)}</small></div>{asset.storage_provider === "local" && <a href={`/api/v1/assets/${asset.id}/content`} className="text-link">下载</a>}</article>)}</div> : <EmptyState title="没有符合条件的素材" description="上传一份图片、视频或文本，让业务 Agent 可以复用它。" />}
    </section>
  </div>;
}

function ReleaseList({ title, items }: { title: string; items: OperationsRelease[] }) {
  return <div><h3>{title}</h3>{items.length ? items.slice(0, 5).map(item => <article className={item.is_active ? "active-release" : ""} key={item.id}><span><strong>{item.version_hash.slice(0, 12)}</strong><small>{item.row_count ? `${item.row_count} 行 · ` : ""}${formatTime(item.created_at)}</small></span><StatusBadge state={item.is_active ? "healthy" : item.status === "blocked" ? "critical" : "idle"} label={item.is_active ? "当前激活" : item.status === "blocked" ? "已阻断" : "可激活"} /></article>) : <EmptyState title="暂无版本" description="发布通过门禁的数据后会生成版本记录。" />}</div>;
}
