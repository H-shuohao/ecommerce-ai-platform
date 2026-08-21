from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator


HotspotRunStatus = Literal[
    "queued", "running", "succeeded", "no_candidate", "failed"
]
CandidateStatus = Literal["candidate", "selected", "blocked", "rejected"]
VerificationMode = Literal["verified", "observation"]
ArticleStatus = Literal[
    "generating",
    "pending_review",
    "changes_requested",
    "approved",
    "ready_to_fill",
    "filled",
    "published",
]
ImageReviewStatus = Literal["pending", "approved", "rejected"]
ImageGenerationMethod = Literal[
    "volc_generated", "official", "screenshot", "codex_generated", "manual"
]
ImagePlanStatus = Literal["pending_review", "approved"]
ImagePlanMethod = Literal["ai_generated", "official_material"]


class EvidenceItem(BaseModel):
    id: str
    title: str
    url: str
    platform: str
    source_name: str | None = None
    published_at: str | None = None
    excerpt: str = ""
    engagement: int = Field(default=0, ge=0)
    is_official: bool = False
    evidence_type: Literal[
        "social_discovery", "official", "github_release", "paper", "news"
    ] = "social_discovery"
    data_level: Literal["original", "derived", "index", "unknown"] = "unknown"


class CandidateScores(BaseModel):
    heat: float = Field(ge=0, le=30)
    freshness: float = Field(ge=0, le=20)
    cross_platform: float = Field(ge=0, le=15)
    audience_fit: float = Field(ge=0, le=15)
    practical_value: float = Field(ge=0, le=10)
    novelty: float = Field(ge=0, le=10)

    @property
    def total(self) -> float:
        return round(
            self.heat
            + self.freshness
            + self.cross_platform
            + self.audience_fit
            + self.practical_value
            + self.novelty,
            2,
        )


class HotspotRunRequest(BaseModel):
    topic: str = Field(default="AI", min_length=1, max_length=100)
    slot: Literal["morning", "afternoon", "manual"] = "manual"
    force: bool = False


class HotspotRun(BaseModel):
    id: str
    idempotency_key: str
    slot: str
    topic: str
    window_start: str
    window_end: str
    scheduled_for: str
    status: HotspotRunStatus
    source_summary: dict[str, object] = Field(default_factory=dict)
    error: str | None = None
    created_at: str
    updated_at: str
    started_at: str | None = None
    finished_at: str | None = None


class HotspotCandidate(BaseModel):
    id: str
    run_id: str
    topic: str
    summary: str
    evidence: list[EvidenceItem]
    scores: CandidateScores
    total_score: float
    fact_confidence: float
    fingerprint: str
    status: CandidateStatus
    blocked_reason: str | None = None
    created_at: str
    selected_at: str | None = None


class HotspotRunResult(BaseModel):
    run: HotspotRun
    candidates: list[HotspotCandidate]


class EditorialComplianceIssue(BaseModel):
    code: str
    message: str
    severity: Literal["warning", "blocking"]


class EditorialComplianceResult(BaseModel):
    passed: bool
    issues: list[EditorialComplianceIssue] = Field(default_factory=list)
    checked_at: str


class EditorialArticle(BaseModel):
    id: str
    candidate_id: str
    platform: str
    title_candidates: list[str]
    selected_title: str
    summary: str
    body: str
    citations: list[EvidenceItem]
    tags: list[str]
    verification_mode: VerificationMode = "verified"
    status: ArticleStatus
    version: int
    compliance: EditorialComplianceResult | None = None
    review_comment: str | None = None
    created_at: str
    updated_at: str


class EditorialArticlePreview(BaseModel):
    article_id: str
    title: str
    summary: str
    body_html: str
    body_text: str
    tags: list[str]
    verification_mode: VerificationMode
    character_count: int = Field(ge=0)
    section_count: int = Field(ge=0)
    source_count: int = Field(ge=0)


class EditorialDeliveryImage(BaseModel):
    image_id: str
    asset_id: str
    role: Literal["cover", "body"]
    position: int = Field(ge=0, le=3)
    label: str
    download_url: str
    attribution: str | None = None
    sha256: str


class EditorialDeliveryDraft(BaseModel):
    article_id: str
    ready: bool
    blockers: list[str] = Field(default_factory=list)
    title: str
    title_candidates: list[str]
    summary: str
    body_html: str
    body_text: str
    copy_text: str
    tags: list[str]
    verification_mode: VerificationMode
    images: list[EditorialDeliveryImage] = Field(default_factory=list)
    generated_at: str


class EditorialArticleUpdate(BaseModel):
    selected_title: str | None = Field(default=None, min_length=1, max_length=30)
    summary: str | None = Field(default=None, min_length=1, max_length=500)
    body: str | None = Field(default=None, min_length=1, max_length=20000)
    tags: list[str] | None = Field(default=None, min_length=1, max_length=10)
    expected_version: int = Field(ge=1)


class PlatformAdaptationRequest(BaseModel):
    platform: Literal["wechat", "baijiahao"]


class ArticleReviewRequest(BaseModel):
    action: Literal["approved", "changes_requested"]
    comment: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_changes_comment(self):
        if self.action == "changes_requested" and not (self.comment or "").strip():
            raise ValueError("要求修改时必须填写原因")
        return self


class ArticleImage(BaseModel):
    id: str
    article_id: str
    role: Literal["cover", "body"]
    position: int = Field(ge=0, le=3)
    asset_id: str | None = None
    generation_method: ImageGenerationMethod
    source_url: str | None = None
    attribution: str | None = None
    prompt: str | None = None
    sha256: str | None = None
    review_status: ImageReviewStatus
    rejection_reason: str | None = None
    created_at: str
    updated_at: str


class ArticleImageCreate(BaseModel):
    role: Literal["cover", "body"]
    position: int = Field(ge=0, le=3)
    generation_method: ImageGenerationMethod = "manual"
    asset_id: str | None = None
    source_url: str | None = Field(default=None, max_length=2000)
    attribution: str | None = Field(default=None, max_length=1000)
    prompt: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_source(self):
        if self.generation_method in {"official", "screenshot"}:
            if not self.source_url or not self.attribution:
                raise ValueError("官方素材或截图必须填写来源地址和引用说明")
        if self.generation_method in {"volc_generated", "codex_generated"}:
            if not self.prompt:
                raise ValueError("生成图片必须保存提示词")
        if not self.attribution:
            raise ValueError("图片必须填写授权、引用或生成来源说明")
        return self


class ArticleImageGenerateRequest(BaseModel):
    role: Literal["cover", "body"]
    position: int = Field(ge=0, le=3)

    @model_validator(mode="after")
    def validate_slot(self):
        if self.role == "cover" and self.position != 0:
            raise ValueError("封面图位置必须为 0")
        if self.role == "body" and self.position not in {1, 2, 3}:
            raise ValueError("正文图位置必须为 1、2 或 3")
        return self


class ArticleImagePlanItem(BaseModel):
    role: Literal["cover", "body"]
    position: int = Field(ge=0, le=3)
    label: str = Field(min_length=1, max_length=100)
    section_heading: str | None = Field(default=None, max_length=200)
    article_excerpt: str = Field(default="", max_length=500)
    rationale: str = Field(min_length=1, max_length=500)
    prompt: str = Field(min_length=1, max_length=4000)
    recommended_method: ImagePlanMethod = "ai_generated"
    confidence: float = Field(ge=0, le=1)


class ArticleImagePlan(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    article_id: str
    article_version: int = Field(ge=1)
    content_summary: str = Field(min_length=1, max_length=500)
    items: list[ArticleImagePlanItem] = Field(min_length=1, max_length=4)
    status: ImagePlanStatus
    needs_review: bool = True
    review_reason: str | None = Field(default=None, max_length=1000)
    model_id: str | None = None
    created_at: str
    updated_at: str

    @model_validator(mode="after")
    def validate_slots(self):
        slots = [(item.role, item.position) for item in self.items]
        if slots.count(("cover", 0)) != 1:
            raise ValueError("配图方案必须且只能包含一张封面图")
        if len(slots) != len(set(slots)):
            raise ValueError("配图方案包含重复图位")
        body_positions = [item.position for item in self.items if item.role == "body"]
        if body_positions != list(range(1, len(body_positions) + 1)):
            raise ValueError("正文图位置必须从 1 连续编号")
        return self


class ArticleImagePlanCreateRequest(BaseModel):
    force: bool = False


class ArticleImagePlanReviewRequest(BaseModel):
    action: Literal["approved"]


class ImageProviderStatus(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    provider: str = "volcano-ark"
    configured: bool
    endpoint_host: str | None = None
    model_label: str | None = None
    image_size: str = "2K"


class ImageReviewRequest(BaseModel):
    action: Literal["approved", "rejected"]
    reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_rejection_reason(self):
        if self.action == "rejected" and not (self.reason or "").strip():
            raise ValueError("驳回图片时必须填写原因")
        return self


class CodexRedrawTask(BaseModel):
    article_id: str
    image_id: str
    article_summary: str
    image_role: str
    position: int
    original_prompt: str | None = None
    rejection_reason: str
    constraints: list[str]


class PublicationPackage(BaseModel):
    id: str
    article_id: str
    platform: Literal["toutiao"] = "toutiao"
    title: str
    body_html: str
    body_text: str
    image_ids: list[str]
    tags: list[str]
    preview_asset_id: str | None = None
    status: Literal["ready", "filled", "published"]
    browser_fill_manifest: dict[str, object]
    created_at: str
    updated_at: str


class PublicationCreate(BaseModel):
    article_id: str
    article_url: HttpUrl
    operator: str = Field(min_length=1, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)
    published_at: str | None = None

    @field_validator("published_at")
    @classmethod
    def validate_published_at(cls, value: str | None) -> str | None:
        if value:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value

    @model_validator(mode="after")
    def validate_toutiao_url(self):
        host = (self.article_url.host or "").casefold()
        if host != "toutiao.com" and not host.endswith(".toutiao.com"):
            raise ValueError("首版只接受今日头条文章 URL")
        return self


class PublicationRecord(BaseModel):
    id: str
    package_id: str
    article_id: str
    platform: str
    article_url: str
    operator: str
    notes: str | None = None
    published_at: str
    created_at: str


class PerformanceSnapshot(BaseModel):
    id: str
    publication_id: str
    checkpoint_hours: Literal[24, 48, 72]
    impressions: int = Field(ge=0)
    reads: int = Field(ge=0)
    likes: int = Field(ge=0)
    comments: int = Field(ge=0)
    favorites: int = Field(ge=0)
    shares: int = Field(ge=0)
    completion_rate: float | None = Field(default=None, ge=0, le=1)
    recorded_at: str


class PerformanceSnapshotInput(BaseModel):
    publication_id: str = Field(min_length=1)
    checkpoint_hours: Literal[24, 48, 72]
    impressions: int = Field(ge=0)
    reads: int = Field(ge=0)
    likes: int = Field(ge=0)
    comments: int = Field(ge=0)
    favorites: int = Field(ge=0)
    shares: int = Field(ge=0)
    completion_rate: float | None = Field(default=None, ge=0, le=1)
    recorded_at: str | None = None


class AnalyticsImportResult(BaseModel):
    imported: int
    updated: int
    errors: list[str]
    snapshots: list[PerformanceSnapshot]


class EditorialWorkspace(BaseModel):
    runs: list[HotspotRun]
    candidates: list[HotspotCandidate]
    articles: list[EditorialArticle]
    publications: list[PublicationRecord]
    due_snapshots: list[dict[str, object]]
    sample_size: int
    insight_mode: Literal["descriptive", "pattern"]
    performance_review: dict[str, object] = Field(default_factory=dict)
