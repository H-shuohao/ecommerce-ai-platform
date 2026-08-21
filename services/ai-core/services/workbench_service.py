from __future__ import annotations

from datetime import datetime, timezone

from app.core.http_metrics import http_metrics
from app.core.metric_alerts import evaluate_http_metrics
from app.schemas.workbench import (
    ActiveJob,
    AttentionItem,
    EvidenceScope,
    ModuleStatus,
    SystemStatus,
    WorkbenchMetrics,
    WorkbenchSummary,
)
from config import settings
from services.agent_run_repository import agent_run_repository
from services.content_job_repository import content_job_repository
from services.editorial_repository import editorial_repository
from services.evaluation_run_repository import evaluation_run_repository
from services.live_clip_job_repository import live_clip_job_repository
from services.media_asset_service import media_asset_service
from services.operations_repository import operations_repository


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _configured(*values: object) -> bool:
    return all(bool(value) for value in values)


class WorkbenchService:
    """Build a read-only, failure-tolerant snapshot for the operator console."""

    def build_summary(self) -> WorkbenchSummary:
        attention: list[AttentionItem] = []
        active_jobs: list[ActiveJob] = []
        failures: list[str] = []

        operations_tasks = self._safe("运营任务", lambda: operations_repository.list_tasks(limit=100), failures)
        live_jobs = self._safe("直播切片任务", lambda: live_clip_job_repository.list(limit=100), failures)
        content_jobs = self._safe("内容生成任务", lambda: content_job_repository.list(limit=100), failures)
        articles = self._safe("编辑部稿件", lambda: editorial_repository.list_articles(limit=100), failures)
        hotspot_runs = self._safe("热点采集任务", lambda: editorial_repository.list_runs(limit=50), failures)
        evaluations = self._safe("评测记录", lambda: evaluation_run_repository.list_runs(limit=20), failures)
        media_assets = self._safe("素材中心", lambda: media_asset_service.list(), failures)
        agent_metrics = self._safe("Agent运行指标", agent_run_repository.get_metrics, failures)

        open_tasks = [task for task in operations_tasks if task.status not in {"completed", "cancelled"}]
        for task in open_tasks[:8]:
            attention.append(
                AttentionItem(
                    id=f"operations:{task.id}",
                    source="运营分析",
                    kind="open_task",
                    title=task.title,
                    description=f"{task.scope_key} · {self._task_status(task.status)}",
                    severity="warning" if task.status == "todo" else "info",
                    created_at=task.updated_at,
                    action_route="/workbench/analytics",
                )
            )

        pending_articles = [article for article in articles if article.status in {"pending_review", "changes_requested"}]
        for article in pending_articles[:6]:
            attention.append(
                AttentionItem(
                    id=f"editorial:{article.id}",
                    source="热点编辑部",
                    kind="pending_review",
                    title=article.selected_title or "待审核稿件",
                    description="稿件等待人工审核" if article.status == "pending_review" else "稿件需要修改",
                    severity="warning",
                    created_at=article.updated_at,
                    action_route=f"/workbench/analytics/content?article={article.id}",
                )
            )

        for job in live_jobs:
            self._append_job(
                job=job,
                source="直播切片",
                title=f"商品 {job.product_id} 的直播切片",
                route="/workbench/admin/tasks",
                active_jobs=active_jobs,
                attention=attention,
                stage=job.stage,
            )
        for job in content_jobs:
            self._append_job(
                job=job,
                source="内容生成",
                title=f"商品 {job.product_id} · {job.platform}",
                route="/workbench/admin/tasks",
                active_jobs=active_jobs,
                attention=attention,
            )
        for run in hotspot_runs:
            if run.status in {"queued", "running", "failed"}:
                self._append_job(
                    job=run,
                    source="热点采集",
                    title=run.topic,
                    route="/workbench/analytics/content",
                    active_jobs=active_jobs,
                    attention=attention,
                )

        system = self._system_status(attention, failures)
        failed_jobs = sum(
            1 for job in [*live_jobs, *content_jobs, *hotspot_runs] if job.status == "failed"
        )
        latest_evaluation = evaluations[0] if evaluations else None
        pending_reviews = len(pending_articles) + sum(
            1 for article in articles if article.status == "generating"
        )

        module_states = self._module_states(
            system=system,
            open_tasks=len(open_tasks),
            pending_reviews=pending_reviews,
            live_jobs=live_jobs,
            media_count=len(media_assets),
            latest_evaluation=latest_evaluation,
            agent_metrics=agent_metrics,
        )

        attention.sort(key=lambda item: item.created_at or "", reverse=True)
        attention.sort(key=lambda item: {"critical": 0, "warning": 1, "info": 2}[item.severity])
        return WorkbenchSummary(
            generated_at=_now(),
            environment=settings.APP_ENV,
            system=system,
            attention_items=attention[:20],
            active_jobs=active_jobs[:20],
            modules=module_states,
            metrics=WorkbenchMetrics(
                agent_total_runs=getattr(agent_metrics, "total_runs", 0),
                agent_success_rate=getattr(agent_metrics, "success_rate", 0),
                agent_average_duration_ms=getattr(agent_metrics, "average_duration_ms", 0),
                pending_reviews=pending_reviews,
                open_tasks=len(open_tasks),
                active_jobs=len(active_jobs),
                failed_jobs=failed_jobs,
                media_assets=len(media_assets),
                latest_evaluation_pass_rate=(latest_evaluation.pass_rate if latest_evaluation else None),
            ),
            evidence_scope=[
                EvidenceScope(label="模拟业务数据", description="商品、库存、订单和运营数据均为脱敏模拟数据。", tone="simulated"),
                EvidenceScope(label="固定评测", description="通过率仅对应当前固定题集，不代表所有自然语言输入。", tone="fixed"),
                EvidenceScope(label="本机运行", description="请求指标来自当前单进程实例，不能外推生产容量。", tone="local"),
            ],
        )

    @staticmethod
    def _safe(label: str, operation, failures: list[str]):
        try:
            return operation()
        except Exception as error:  # snapshot must remain partially available
            failures.append(f"{label}: {type(error).__name__}")
            return []

    @staticmethod
    def _task_status(status: str) -> str:
        return {"todo": "待开始", "in_progress": "进行中"}.get(status, status)

    @staticmethod
    def _map_job_state(status: str) -> str:
        return {
            "queued": "queued",
            "running": "running",
            "failed": "failed",
            "succeeded": "completed",
            "no_candidate": "completed",
        }.get(status, "waiting_review")

    def _append_job(self, *, job, source: str, title: str, route: str, active_jobs: list, attention: list, stage: str | None = None) -> None:
        state = self._map_job_state(job.status)
        if state in {"queued", "running"}:
            active_jobs.append(
                ActiveJob(
                    id=f"{source}:{job.id}",
                    source=source,
                    title=title,
                    state=state,
                    stage=stage,
                    updated_at=job.updated_at,
                    action_route=route,
                )
            )
        elif state == "failed":
            attention.append(
                AttentionItem(
                    id=f"{source}:{job.id}",
                    source=source,
                    kind="failed_job",
                    title=f"{title}执行失败",
                    description=(getattr(job, "error", None) or "查看任务详情后重试")[:300],
                    severity="critical",
                    created_at=job.updated_at,
                    action_route=route,
                )
            )

    def _system_status(self, attention: list[AttentionItem], failures: list[str]) -> SystemStatus:
        components = {
            "llm": _configured(settings.ARK_API_KEY, settings.ARK_ENDPOINT_ID),
            "rag": _configured(settings.VOLC_AK, settings.VOLC_SK, settings.VOLC_ACCOUNT_ID, settings.KB_COLLECTION_NAME),
            "rtc": _configured(settings.RTC_APP_ID, settings.RTC_ROOM_ID, settings.RTC_USER_ID),
            "batch_asr": (
                settings.ASR_PROVIDER == "openai-compatible" and _configured(settings.ASR_API_URL, settings.ASR_API_KEY)
            ) or (
                settings.ASR_PROVIDER == "volcengine-turbo"
                and (_configured(settings.ASR_VOLC_API_KEY) or _configured(settings.ASR_VOLC_APP_ID, settings.ASR_VOLC_ACCESS_TOKEN))
            ),
        }
        snapshot = http_metrics.snapshot()
        report = evaluate_http_metrics(
            snapshot,
            minimum_samples=settings.METRIC_ALERT_MINIMUM_SAMPLES,
            p95_warning_ms=settings.METRIC_ALERT_P95_WARNING_MS,
            p95_critical_ms=settings.METRIC_ALERT_P95_CRITICAL_MS,
            error_rate_warning_percent=settings.METRIC_ALERT_ERROR_RATE_WARNING_PERCENT,
            error_rate_critical_percent=settings.METRIC_ALERT_ERROR_RATE_CRITICAL_PERCENT,
            in_flight_warning=settings.METRIC_ALERT_IN_FLIGHT_WARNING,
            in_flight_critical=settings.METRIC_ALERT_IN_FLIGHT_CRITICAL,
        )
        for alert in report.alerts:
            attention.append(
                AttentionItem(
                    id=f"metric:{alert.code}", source="系统监控", kind="metric_alert",
                    title=alert.message, description="来自当前进程的请求指标", severity=alert.severity,
                    action_route="/workbench/admin/self-check",
                )
            )
        for failure in failures:
            attention.append(
                AttentionItem(
                    id=f"snapshot:{failure}", source="工作台", kind="partial_snapshot",
                    title=f"{failure.split(':', 1)[0]}暂时不可读取", description="其他区域仍可继续使用。",
                    severity="warning", action_route="/workbench/admin/self-check",
                )
            )
        ready = components["llm"] and components["rag"]
        status = "critical" if report.status == "critical" else "warning" if (not ready or report.status == "warning" or failures) else "healthy"
        return SystemStatus(
            status=status, readiness="ready" if ready else "partial", components=components,
            alert_status=report.status, alert_evaluated=report.evaluated, auth_enabled=settings.API_AUTH_ENABLED,
        )

    @staticmethod
    def _module_states(*, system, open_tasks, pending_reviews, live_jobs, media_count, latest_evaluation, agent_metrics) -> list[ModuleStatus]:
        failed_clips = any(job.status == "failed" for job in live_jobs)
        return [
            ModuleStatus(module_id="data-platform", label="可信数据", group="trusted_data", state="healthy", summary="质量门禁与版本激活", href="/workbench/admin/data-assets"),
            ModuleStatus(module_id="media-assets", label="素材中心", group="trusted_data", state="healthy" if media_count else "idle", summary=f"{media_count} 项可用素材", href="/workbench/admin/data-assets"),
            ModuleStatus(module_id="agent-runtime", label="Agent Runtime", group="intelligence", state="healthy" if getattr(agent_metrics, "failed_runs", 0) == 0 else "warning", summary=f"{getattr(agent_metrics, 'total_runs', 0)} 次可追踪运行", href="/workbench/service"),
            ModuleStatus(module_id="presales", label="AI 客服助手", group="intelligence", state="healthy" if getattr(agent_metrics, "total_runs", 0) else "idle", summary="商品、库存、订单与 RAG", href="/workbench/service"),
            ModuleStatus(module_id="live-clips", label="直播切片", group="intelligence", state="critical" if failed_clips else ("healthy" if live_jobs else "idle"), summary="实验性 AI 工具（默认隐藏）", href="/workbench/admin/tasks"),
            ModuleStatus(module_id="operations", label="经营分析", group="human_decision", state="warning" if open_tasks else "healthy", summary=f"{open_tasks} 项行动待完成", href="/workbench/analytics"),
            ModuleStatus(module_id="editorial", label="营销内容工具", group="human_decision", state="warning" if pending_reviews else "healthy", summary=f"{pending_reviews} 项等待人工处理", href="/workbench/analytics/content"),
            ModuleStatus(module_id="evaluation", label="AI 治理", group="evidence", state=system.status, summary=(f"最近评测 {latest_evaluation.pass_rate:.0f}%" if latest_evaluation else "等待评测证据"), href="/workbench/admin/ai-governance"),
        ]


workbench_service = WorkbenchService()
