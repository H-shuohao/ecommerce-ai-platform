from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


OperationsGroupBy = Literal["overall", "platform", "campaign", "product"]
ReviewStatus = Literal["pending", "approved", "rejected"]
TaskStatus = Literal["todo", "in_progress", "completed", "cancelled"]


class OperationsRecord(BaseModel):
    date: date
    platform: str = Field(min_length=1, max_length=50)
    campaign_id: str = Field(min_length=1, max_length=100)
    product_id: str = Field(min_length=1, max_length=50)
    impressions: int = Field(ge=0)
    clicks: int = Field(ge=0)
    spend: float = Field(ge=0)
    orders: int = Field(ge=0)
    revenue: float = Field(ge=0)
    refunds: int = Field(ge=0)
    ending_inventory: int = Field(ge=0)


class OperationsQualityCheck(BaseModel):
    name: str
    passed: bool
    issue_count: int
    details: list[str]


class OperationsQualityReport(BaseModel):
    dataset: Literal["operations"] = "operations"
    quality_score: float
    total_rows: int
    valid_rows: int
    passed_checks: int
    failed_checks: int
    checks: list[OperationsQualityCheck]


class OperationsStaging(BaseModel):
    id: str
    filename: str
    ready_to_publish: bool
    quality_report: OperationsQualityReport
    created_at: str


class OperationsRelease(BaseModel):
    id: str
    staging_id: str
    version_hash: str
    quality_score: float
    row_count: int
    status: Literal["published", "blocked"]
    is_active: bool
    created_at: str


class OperationsReleaseRequest(BaseModel):
    staging_id: str = Field(min_length=1)


class OperationsMetrics(BaseModel):
    impressions: int
    clicks: int
    spend: float
    orders: int
    revenue: float
    refunds: int
    latest_inventory: int
    active_days: int
    ctr: float | None
    cvr: float | None
    cpc: float | None
    cpa: float | None
    roas: float | None
    refund_rate: float | None
    inventory_days: float | None
    unavailable_reasons: dict[str, str] = Field(default_factory=dict)


class OperationsMetricGroup(BaseModel):
    key: str
    metrics: OperationsMetrics


class OperationsAnomaly(BaseModel):
    id: str
    metric: Literal["ctr", "cvr", "roas", "refund_rate", "inventory_days"]
    severity: Literal["warning", "critical"]
    scope_key: str
    actual: float
    threshold: float
    direction: Literal["below", "above"]
    message: str


class OperationsSuggestion(BaseModel):
    id: str
    title: str = Field(min_length=1, max_length=200)
    action_type: Literal[
        "creative_optimization",
        "landing_page_optimization",
        "budget_optimization",
        "refund_investigation",
        "inventory_replenishment",
        "inventory_clearance",
        "general_review",
    ]
    priority: Literal["high", "medium", "low"]
    reason: str = Field(min_length=1, max_length=1000)
    scope_key: str = Field(min_length=1, max_length=200)


class OperationsAnalysisRequest(BaseModel):
    release_id: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    group_by: OperationsGroupBy = "overall"

    @model_validator(mode="after")
    def validate_dates(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from 不能晚于 date_to")
        return self


class OperationsAnalysis(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    id: str
    release_id: str
    date_from: date
    date_to: date
    group_by: OperationsGroupBy
    status: ReviewStatus
    metrics: OperationsMetrics
    groups: list[OperationsMetricGroup]
    anomalies: list[OperationsAnomaly]
    summary: str
    suggestions: list[OperationsSuggestion]
    model_used: bool
    model_error: str | None = None
    review_comment: str | None = None
    created_at: str
    updated_at: str


class OperationsReviewRequest(BaseModel):
    action: Literal["approved", "rejected"]
    selected_suggestion_ids: list[str] = Field(default_factory=list)
    comment: str | None = Field(default=None, max_length=500)


class OperationsTask(BaseModel):
    id: str
    analysis_id: str
    suggestion_id: str
    title: str
    action_type: str
    scope_key: str
    status: TaskStatus
    baseline_release_id: str
    baseline_metrics: OperationsMetrics
    measurement_release_id: str | None = None
    result_metrics: OperationsMetrics | None = None
    result_delta: dict[str, float | None] | None = None
    result_note: str | None = None
    created_at: str
    updated_at: str
    completed_at: str | None = None


class OperationsReviewResponse(BaseModel):
    analysis: OperationsAnalysis
    created_tasks: list[OperationsTask]


class OperationsTaskUpdate(BaseModel):
    status: Literal["todo", "in_progress", "cancelled"]


class OperationsTaskCompleteRequest(BaseModel):
    measurement_release_id: str
    result_note: str = Field(min_length=1, max_length=1000)


class OperationsDemoResetRequest(BaseModel):
    confirmation: Literal["RESET_OPERATIONS_DEMO"]


class OperationsDemoResetResponse(BaseModel):
    deleted_staging: int
    deleted_releases: int
    deleted_analyses: int
    deleted_tasks: int
