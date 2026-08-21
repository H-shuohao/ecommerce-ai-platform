import type { ModuleState, Severity } from "../types";

const labels: Record<string, string> = {
  healthy: "正常", warning: "需留意", critical: "需处理", idle: "待运行",
  info: "进行中", queued: "排队中", running: "执行中", waiting_review: "待审核",
  failed: "失败", completed: "已完成", pending: "待审核", approved: "已批准",
  rejected: "已驳回", todo: "待开始", in_progress: "进行中", cancelled: "已取消",
};

export function StatusBadge({ state, label }: { state: ModuleState | Severity | string; label?: string }) {
  return <span className={`status-badge status-${state}`}><i />{label || labels[state] || state}</span>;
}
