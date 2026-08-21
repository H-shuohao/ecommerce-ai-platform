from typing import Literal

from pydantic import BaseModel, Field


CheckStatus = Literal["passed", "warning", "failed", "skipped"]
CheckCategory = Literal["runtime", "configuration", "database", "jobs", "ai", "frontend", "engineering"]


class SelfCheckItem(BaseModel):
    id: str
    category: CheckCategory
    status: CheckStatus
    title: str
    detail: str
    evidence: dict[str, object] = Field(default_factory=dict)
    suggestion: str | None = None
    action_route: str | None = None


class SelfCheckSummary(BaseModel):
    passed: int = 0
    warnings: int = 0
    failed: int = 0
    skipped: int = 0


class SelfCheckReport(BaseModel):
    id: str
    mode: Literal["runtime", "engineering"]
    status: CheckStatus
    generated_at: str
    duration_ms: int
    summary: SelfCheckSummary
    checks: list[SelfCheckItem]


class SelfCheckRunRequest(BaseModel):
    mode: Literal["runtime"] = "runtime"
