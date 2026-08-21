import { AlertTriangle, LoaderCircle, RotateCcw } from "lucide-react";

export function LoadingState({ label = "正在读取运行状态" }: { label?: string }) {
  return <div className="page-state"><LoaderCircle className="spin" /><strong>{label}</strong><span>数据来自当前本机实例</span></div>;
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  const message = error instanceof Error ? error.message : "暂时无法读取数据";
  return <div className="page-state error-state"><AlertTriangle /><strong>{message}</strong><span>其他工作区仍可继续使用。</span>{retry && <button className="button secondary" onClick={retry}><RotateCcw size={16} />重新读取</button>}</div>;
}

export function EmptyState({ title, description }: { title: string; description: string }) {
  return <div className="empty-state"><strong>{title}</strong><span>{description}</span></div>;
}
