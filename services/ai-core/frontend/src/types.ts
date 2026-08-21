export type Severity = "info" | "warning" | "critical";
export type ModuleState = "healthy" | "warning" | "critical" | "idle";
export type JobState = "queued" | "running" | "waiting_review" | "failed" | "completed";

export interface WorkbenchSummary {
  generated_at: string;
  environment: string;
  system: {
    status: "healthy" | "warning" | "critical";
    service: string;
    readiness: "ready" | "partial";
    components: Record<string, boolean>;
    alert_status: "healthy" | "warning" | "critical";
    alert_evaluated: boolean;
    auth_enabled: boolean;
  };
  attention_items: Array<{
    id: string; source: string; kind: string; title: string; description: string;
    severity: Severity; created_at?: string; action_route: string;
  }>;
  active_jobs: Array<{
    id: string; source: string; title: string; state: JobState; stage?: string;
    updated_at?: string; action_route: string;
  }>;
  modules: Array<{
    module_id: string; label: string; group: "trusted_data" | "intelligence" | "human_decision" | "evidence";
    state: ModuleState; summary: string; href: string; last_activity_at?: string;
  }>;
  metrics: {
    agent_total_runs: number; agent_success_rate: number; agent_average_duration_ms: number;
    pending_reviews: number; open_tasks: number; active_jobs: number; failed_jobs: number;
    media_assets: number; latest_evaluation_pass_rate: number | null;
  };
  evidence_scope: Array<{ label: string; description: string; tone: "simulated" | "fixed" | "local" }>;
}

export interface AgentRun {
  id: string; agent_name: string; question: string; status: "success" | "failed";
  rag_used: boolean; duration_ms: number; created_at: string; answer?: string; error?: string;
  tool_calls?: Array<{ sequence: number; tool: string; arguments: Record<string, unknown>; result: Record<string, unknown> }>;
}

export interface OperationsRelease {
  id: string; staging_id: string; version_hash: string; quality_score: number; row_count: number;
  status: "published" | "blocked"; is_active: boolean; created_at: string;
}

export interface OperationsTask {
  id: string; title: string; scope_key: string; status: "todo" | "in_progress" | "completed" | "cancelled";
  baseline_release_id: string; measurement_release_id?: string; result_delta?: Record<string, number | null>;
  result_note?: string; created_at: string; updated_at: string;
}

export interface OperationsAnalysis {
  id: string; status: "pending" | "approved" | "rejected"; summary: string; model_used: boolean;
  anomalies: Array<{ id: string; metric: string; severity: "warning" | "critical"; message: string }>;
  suggestions: Array<{ id: string; title: string; priority: "high" | "medium" | "low"; reason: string; scope_key: string }>;
  metrics: Record<string, number | null | Record<string, string>>; created_at: string;
}

export interface MediaAsset {
  id: string; asset_type: "image" | "video" | "text"; title: string; uri: string; product_id?: string;
  source: string; tags: string[]; storage_provider: "external" | "local"; size_bytes?: number;
  status: "active" | "archived"; created_at: string; updated_at: string;
}

export interface EditorialWorkspace {
  runs: Array<{ id: string; topic: string; status: string; error?: string; created_at: string; updated_at: string; window_start: string; window_end: string; source_summary: Record<string, unknown> }>;
  candidates: Array<{ id: string; run_id: string; fingerprint: string; topic: string; summary: string; total_score: number; fact_confidence: number; status: string; blocked_reason?: string; created_at: string; evidence: Array<{ id: string; title: string; url: string; platform: string; excerpt: string; is_official: boolean }> }>;
  articles: EditorialArticle[];
  publications: unknown[];
  due_snapshots: unknown[];
  sample_size: number;
  insight_mode: string;
}

export interface EditorialArticle {
  id: string; candidate_id: string; selected_title: string; title_candidates: string[]; summary: string;
  body: string; tags: string[]; status: string; version: number; review_comment?: string;
  compliance?: { passed: boolean; issues: Array<{ code: string; message: string; severity: string }> };
  updated_at: string;
}

export type BusinessRole = "viewer" | "service" | "admin" | "manager" | "operator" | "customer_service" | "system_admin";

export interface BackofficeProduct {
  id: string; name: string; category: string; brand: string; price: number; description: string;
  tags: string[]; status: "draft" | "active" | "inactive"; version: number; created_at: string; updated_at: string;
}

export interface InventoryBalance {
  product_id: string; product_name: string; available_quantity: number; reserved_quantity: number;
  safety_stock: number; low_stock: boolean; version: number; updated_at: string;
}

export interface InventoryMovement {
  id: number; product_id: string; delta: number; balance_after: number; reason: string; operator: string; created_at: string;
}

export interface BackofficeOrder {
  id: string; customer_id: string; status: "paid" | "shipped" | "completed" | "cancelled";
  total_amount: number; tracking_number?: string; version: number; created_at: string; updated_at: string;
  items: Array<{ product_id: string; product_name: string; quantity: number; unit_price: number }>;
}

export type CheckStatus = "passed" | "warning" | "failed" | "skipped";
export type CheckCategory = "runtime" | "configuration" | "database" | "jobs" | "ai" | "frontend" | "engineering";
export interface SelfCheckReport {
  id: string; mode: "runtime" | "engineering"; status: CheckStatus; generated_at: string; duration_ms: number;
  summary: { passed: number; warnings: number; failed: number; skipped: number };
  checks: Array<{ id: string; category: CheckCategory; title: string; status: CheckStatus; detail: string; evidence?: Record<string, unknown>; suggestion?: string; action_route?: string }>;
}
