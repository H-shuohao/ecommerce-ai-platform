from typing import Literal

from pydantic import BaseModel, Field


Severity = Literal["info", "warning", "critical"]
ModuleState = Literal["healthy", "warning", "critical", "idle"]
JobState = Literal["queued", "running", "waiting_review", "failed", "completed"]


class SystemStatus(BaseModel):
    status: Literal["healthy", "warning", "critical"]
    service: str = "xiaolan-ai-core"
    readiness: Literal["ready", "partial"]
    components: dict[str, bool]
    alert_status: Literal["healthy", "warning", "critical"]
    alert_evaluated: bool
    auth_enabled: bool


class AttentionItem(BaseModel):
    id: str
    source: str
    kind: str
    title: str
    description: str
    severity: Severity
    created_at: str | None = None
    action_route: str


class ActiveJob(BaseModel):
    id: str
    source: str
    title: str
    state: JobState
    stage: str | None = None
    updated_at: str | None = None
    action_route: str


class ModuleStatus(BaseModel):
    module_id: str
    label: str
    group: Literal["trusted_data", "intelligence", "human_decision", "evidence"]
    state: ModuleState
    summary: str
    href: str
    last_activity_at: str | None = None


class WorkbenchMetrics(BaseModel):
    agent_total_runs: int = 0
    agent_success_rate: float = 0
    agent_average_duration_ms: float = 0
    pending_reviews: int = 0
    open_tasks: int = 0
    active_jobs: int = 0
    failed_jobs: int = 0
    media_assets: int = 0
    latest_evaluation_pass_rate: float | None = None


class EvidenceScope(BaseModel):
    label: str
    description: str
    tone: Literal["simulated", "fixed", "local"]


class WorkbenchSummary(BaseModel):
    generated_at: str
    environment: str
    system: SystemStatus
    attention_items: list[AttentionItem] = Field(default_factory=list)
    active_jobs: list[ActiveJob] = Field(default_factory=list)
    modules: list[ModuleStatus] = Field(default_factory=list)
    metrics: WorkbenchMetrics
    evidence_scope: list[EvidenceScope] = Field(default_factory=list)

