from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PublicChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    session_id: str | None = Field(default=None, max_length=64)


class PublicChatResponse(BaseModel):
    answer: str
    session_id: str
    tool_names: list[str] = Field(default_factory=list)
    duration_ms: int


class PublicMetricValue(BaseModel):
    label: str
    value: float | int | None
    display: str


class PublicAnomaly(BaseModel):
    metric: str
    severity: Literal["warning", "critical"]
    scope: str
    message: str


class PublicSuggestion(BaseModel):
    title: str
    priority: Literal["high", "medium", "low"]
    reason: str


class PublicReviewResult(BaseModel):
    title: str
    note: str
    deltas: dict[str, float | None]


class PublicOperationsSummary(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    data_notice: str = "模拟数据，仅用于项目能力展示"
    available: bool
    quality_score: float | None = None
    row_count: int = 0
    metrics: list[PublicMetricValue] = Field(default_factory=list)
    anomalies: list[PublicAnomaly] = Field(default_factory=list)
    summary: str | None = None
    suggestions: list[PublicSuggestion] = Field(default_factory=list)
    completed_reviews: list[PublicReviewResult] = Field(default_factory=list)


class PublicStatus(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "ecommerce-ai-platform-public-demo"
    demo_enabled: bool
    data_mode: Literal["synthetic"] = "synthetic"
