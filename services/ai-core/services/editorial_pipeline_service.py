from __future__ import annotations

import asyncio
import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.schemas.editorial import EvidenceItem, HotspotRun
from config import settings
from services.editorial_content_service import EditorialArticleService, editorial_article_service
from services.editorial_image_service import EditorialImageService, editorial_image_service
from services.editorial_repository import EditorialRepository, editorial_repository
from services.hotspot_collector_service import HotspotCollectorService, hotspot_collector_service
from services.hotspot_scoring_service import (
    HotspotScoringService,
    douyin_trend_consensus,
    hotspot_scoring_service,
    public_index_consensus,
    source_identity,
    topic_fingerprint,
)


def _hotspot_timezone():
    """Resolve the configured timezone, with a Windows-safe Beijing fallback."""
    try:
        return ZoneInfo(settings.HOTSPOT_TIMEZONE)
    except ZoneInfoNotFoundError:
        if settings.HOTSPOT_TIMEZONE == "Asia/Shanghai":
            return timezone(timedelta(hours=8), name="Asia/Shanghai")
        raise


class EditorialPipelineService:
    def __init__(
        self,
        *,
        repository: EditorialRepository = editorial_repository,
        collector: HotspotCollectorService = hotspot_collector_service,
        scorer: HotspotScoringService = hotspot_scoring_service,
        article_service: EditorialArticleService = editorial_article_service,
        image_service: EditorialImageService = editorial_image_service,
    ) -> None:
        self.repository = repository
        self.collector = collector
        self.scorer = scorer
        self.article_service = article_service
        self.image_service = image_service
        self._tasks: set[asyncio.Task[None]] = set()
        self._run_lock = asyncio.Lock()

    @staticmethod
    def _beijing_now() -> datetime:
        return datetime.now(_hotspot_timezone())

    def submit(
        self,
        *,
        topic: str,
        slot: str,
        scheduled_for: datetime | None = None,
        idempotency_key: str | None = None,
        force: bool = False,
    ) -> HotspotRun:
        scheduled = scheduled_for or self._beijing_now()
        window_end = scheduled.astimezone(timezone.utc)
        window_start = window_end - timedelta(days=7)
        base_key = idempotency_key or f"{scheduled.date().isoformat()}:{slot}:{topic.casefold()}"
        # Manual collection is intentionally unlimited. An explicit key still
        # gives API clients retry idempotency, while every ordinary button click
        # creates a new collection batch.
        if idempotency_key is None and slot == "manual":
            base_key = f"{base_key}:manual:{uuid.uuid4().hex[:10]}"
        elif force:
            base_key = f"{base_key}:force:{uuid.uuid4().hex[:10]}"
        run = self.repository.create_run(
            idempotency_key=base_key,
            slot=slot,
            topic=topic,
            window_start=window_start.isoformat(),
            window_end=window_end.isoformat(),
            scheduled_for=scheduled.isoformat(),
        )
        if run.status == "queued":
            self._schedule(run.id)
        return run

    def _schedule(self, run_id: str) -> None:
        name = f"editorial-run:{run_id}"
        if any(not task.done() and task.get_name() == name for task in self._tasks):
            return
        task = asyncio.create_task(self.run(run_id), name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def recover_incomplete(self) -> int:
        interrupted = self.repository.requeue_interrupted()
        queued = self.repository.list_runs(status="queued", limit=100)
        for run in queued:
            self._schedule(run.id)
        return interrupted + len(queued)

    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()

    @staticmethod
    def _cluster_evidence(
        pack: dict[str, object], cluster: dict[str, object]
    ) -> list[EvidenceItem]:
        raw_items = pack.get("evidence") if isinstance(pack.get("evidence"), list) else []
        ids = cluster.get("evidence_ids") or cluster.get("member_ids") or []
        selected = [item for item in raw_items if isinstance(item, dict) and item.get("evidence_id") in ids]
        return [hotspot_scoring_service.normalize_evidence(item) for item in selected]

    def build_candidates(self, run_id: str, pack: dict[str, object]) -> list:
        run = self.repository.get_run(run_id)
        requested_topic = run.topic if run else "AI行业热点"
        raw_evidence = pack.get("evidence") if isinstance(pack.get("evidence"), list) else []
        clusters = pack.get("clusters") if isinstance(pack.get("clusters"), list) else []
        event_groups = (
            pack.get("event_groups") if isinstance(pack.get("event_groups"), list) else []
        )
        all_normalized_by_id = {
            str(item.get("evidence_id")): self.scorer.normalize_evidence(item)
            for item in raw_evidence
            if isinstance(item, dict)
        }
        normalized_by_id: dict[str, EvidenceItem] = {}
        rejection_reasons: dict[str, int] = {}
        for evidence_id, item in all_normalized_by_id.items():
            accepted, reason = self.scorer.is_topic_event(item, requested_topic)
            if accepted:
                normalized_by_id[evidence_id] = item
            else:
                key = reason or "未通过本轮主题事件门禁"
                rejection_reasons[key] = rejection_reasons.get(key, 0) + 1
        meta = pack.get("meta") if isinstance(pack.get("meta"), dict) else {}
        meta["raw_unique_records"] = len(all_normalized_by_id)
        meta["relevant_records"] = len(normalized_by_id)
        meta["filtered_out_records"] = len(all_normalized_by_id) - len(normalized_by_id)
        meta["relevance_rejections"] = rejection_reasons
        meta["raw_cross_platform_clusters"] = len(clusters)
        pack["meta"] = meta
        group_rows = [
            item for item in [*event_groups, *clusters] if isinstance(item, dict)
        ]
        recent_topics = self.repository.recent_selected_topics(days=14)
        drafts: list[dict[str, object]] = []
        relevant_cluster_count = 0
        verified_event_group_count = 0
        seen_groups: set[tuple[str, ...]] = set()
        for cluster in group_rows[:20]:
            ids = tuple(
                sorted(
                    str(item)
                    for item in (cluster.get("evidence_ids") or cluster.get("member_ids") or [])
                )
            )
            if not ids or ids in seen_groups:
                continue
            seen_groups.add(ids)
            is_event_group = cluster.get("group_type") == "verified_event"
            evidence_source = all_normalized_by_id if is_event_group else normalized_by_id
            evidence = [evidence_source[item] for item in ids if item in evidence_source]
            if not evidence:
                continue
            independent_hosts = {
                urlsplit(item.url).hostname
                for item in evidence
                if urlsplit(item.url).hostname
            }
            douyin_consensus = douyin_trend_consensus(
                evidence, min_items=settings.HOTSPOT_DOUYIN_TREND_MIN_ITEMS
            )
            if not is_event_group and (
                len(evidence) < 2
                or (len(independent_hosts) < 2 and not douyin_consensus)
            ):
                continue
            if is_event_group:
                verified_event_group_count += 1
            else:
                relevant_cluster_count += 1
            topic = str(cluster.get("representative_title") or evidence[0].title).strip()[:300]
            scores = self.scorer.score(topic=topic, evidence=evidence, recent_topics=recent_topics)
            confidence = self.scorer.fact_confidence(evidence)
            reason = None
            if self.scorer.is_recent_duplicate(topic, recent_topics):
                reason = "与近14天已选主题相似"
            elif len(evidence) < 2:
                reason = "独立证据不足2条"
            elif len(independent_hosts) < 2 and not douyin_consensus:
                reason = "证据集中于同一网站，需补充独立来源"
            elif not any(item.is_official for item in evidence):
                reason = (
                    "抖音多账号形成热议信号，但尚未获得官方核验"
                    if douyin_consensus
                    else "缺少企业官网、官方文档、GitHub Release 或论文原文核验"
                )
            elif confidence < settings.HOTSPOT_MIN_CONFIDENCE:
                reason = f"事实置信度 {confidence} 低于门槛 {settings.HOTSPOT_MIN_CONFIDENCE:g}"
            elif scores.total < settings.HOTSPOT_MIN_SCORE:
                reason = f"总分 {scores.total} 低于门槛 {settings.HOTSPOT_MIN_SCORE:g}"
            drafts.append(
                {
                    "topic": topic,
                    "summary": (evidence[0].excerpt or evidence[0].title)[:600],
                    "evidence": evidence,
                    "scores": scores,
                    "fact_confidence": confidence,
                    "fingerprint": topic_fingerprint(topic),
                    "status": "blocked" if reason else "candidate",
                    "blocked_reason": reason,
                    "_douyin_led": (
                        douyin_consensus
                        or (
                            len(evidence) >= 2
                            and any(item.is_official for item in evidence)
                            and sum(item.platform == "douyin" for item in evidence)
                            >= max(1, math.ceil(len(evidence) * 0.5))
                        )
                    ),
                    "_estimated_heat": not any(item.engagement for item in evidence),
                }
            )

        # Daily continuity lane: when current signals do not form one clean
        # event cluster, several independent public-index leads can still form a
        # publishable roundup. It stays blocked as an observation candidate,
        # so the article must carry the unverified-source disclaimer.
        if not any(
            public_index_consensus(
                item["evidence"], min_items=settings.HOTSPOT_OBSERVATION_MIN_ITEMS
            )
            for item in drafts
        ):
            roundup: list[EvidenceItem] = []
            seen_identities: set[str] = set()
            for item in sorted(
                normalized_by_id.values(),
                key=lambda evidence: (evidence.published_at or "", evidence.title),
                reverse=True,
            ):
                identity = source_identity(item)
                if not identity or identity in seen_identities:
                    continue
                seen_identities.add(identity)
                roundup.append(item)
                if len(roundup) >= 5:
                    break
            if public_index_consensus(
                roundup, min_items=settings.HOTSPOT_OBSERVATION_MIN_ITEMS
            ):
                headline_parts = [
                    re.sub(r"\s*[-–—]\s*[^-–—]{2,30}$", "", item.title).strip()[:42]
                    for item in roundup[:3]
                ]
                topic = f"今日{requested_topic}观察：" + "；".join(headline_parts)
                scores = self.scorer.score(
                    topic=topic, evidence=roundup, recent_topics=recent_topics
                )
                if not self.scorer.is_recent_duplicate(topic, recent_topics):
                    drafts.append(
                        {
                            "topic": topic[:300],
                            "summary": f"多家公开新闻索引近期出现的{requested_topic}动向，适合整理为标明证据等级的观察稿。",
                            "evidence": roundup,
                            "scores": scores,
                            "fact_confidence": self.scorer.fact_confidence(roundup),
                            "fingerprint": topic_fingerprint(topic),
                            "status": "blocked",
                            "blocked_reason": f"多家公开索引形成{requested_topic}动向线索，具体事实尚待逐条官方核验",
                            "_douyin_led": any(item.platform == "douyin" for item in roundup),
                            "_estimated_heat": True,
                        }
                    )
                    meta["observation_roundup_created"] = True
        meta["cross_platform_clusters"] = relevant_cluster_count
        meta["verified_event_groups"] = verified_event_group_count
        drafts.sort(key=lambda item: item["scores"].total, reverse=True)
        candidate_limit = 3
        douyin_target = min(
            candidate_limit,
            math.ceil(candidate_limit * settings.HOTSPOT_DOUYIN_CANDIDATE_SHARE),
        )
        selected_drafts: list[dict[str, object]] = []
        for draft in drafts:
            if draft["_douyin_led"] and len(selected_drafts) < douyin_target:
                selected_drafts.append(draft)
        for draft in drafts:
            if len(selected_drafts) >= candidate_limit:
                break
            if draft not in selected_drafts:
                selected_drafts.append(draft)
        selected_drafts.sort(key=lambda item: item["scores"].total, reverse=True)
        meta["douyin_candidate_target"] = douyin_target
        meta["douyin_candidate_count"] = sum(
            bool(item["_douyin_led"]) for item in selected_drafts
        )
        meta["estimated_heat_candidates"] = sum(
            bool(item["_estimated_heat"]) for item in selected_drafts
        )
        created = []
        for draft in selected_drafts:
            draft = {
                key: value for key, value in draft.items() if not key.startswith("_")
            }
            created.append(
                self.repository.create_candidate(
                    run_id=run_id,
                    **draft,
                )
            )
        return created

    async def run(self, run_id: str) -> None:
        async with self._run_lock:
            run = self.repository.mark_run_running(run_id)
            if run is None:
                return
            source_summary: dict[str, object] = {}
            try:
                pack = None
                last_error: Exception | None = None
                for attempt in range(3):
                    try:
                        pack = await self.collector.collect(run_id=run.id, topic=run.topic)
                        break
                    except Exception as error:
                        last_error = error
                        if attempt < 2:
                            await asyncio.sleep(2 ** attempt)
                if pack is None:
                    detail = (
                        str(last_error).strip() or type(last_error).__name__
                        if last_error
                        else "未知错误"
                    )
                    raise RuntimeError(f"热点采集失败: {detail}")
                candidates = self.build_candidates(run.id, pack)
                eligible = [item for item in candidates if item.status == "candidate"]
                observation_eligible = [
                    item
                    for item in candidates
                    if item.status == "blocked"
                    and self.article_service.observation_eligibility(item)[0]
                ]
                meta = pack.get("meta") if isinstance(pack.get("meta"), dict) else {}
                source_summary = {
                    "platform_counts": (
                        meta.get("platform_counts") or meta.get("source_platforms", {})
                    ),
                    "warnings": meta.get("warnings", []),
                    "unique_records": (
                        meta.get("unique_records") or meta.get("evidence_count", 0)
                    ),
                    "raw_unique_records": meta.get("raw_unique_records", 0),
                    "relevant_records": meta.get("relevant_records", 0),
                    "filtered_out_records": meta.get("filtered_out_records", 0),
                    "relevance_rejections": meta.get("relevance_rejections", {}),
                    "raw_cross_platform_clusters": meta.get("raw_cross_platform_clusters", 0),
                    "cross_platform_clusters": meta.get("cross_platform_clusters", 0),
                    "query_topics": meta.get("query_topics", []),
                    "query_errors": meta.get("query_errors", []),
                    "verification_queries": meta.get("verification_queries", []),
                    "verification_errors": meta.get("verification_errors", []),
                    "event_seeds": meta.get("event_seeds", []),
                    "event_groups": meta.get("event_groups", 0),
                    "verified_event_groups": meta.get("verified_event_groups", 0),
                    "official_pages_verified": meta.get("official_pages_verified", 0),
                    "official_pages_failed": meta.get("official_pages_failed", 0),
                    "douyin_candidate_target": meta.get("douyin_candidate_target", 0),
                    "douyin_candidate_count": meta.get("douyin_candidate_count", 0),
                    "estimated_heat_candidates": meta.get("estimated_heat_candidates", 0),
                    "douyin_export_files": meta.get("douyin_export_files", []),
                    "resolved_search_redirects": meta.get("resolved_search_redirects", 0),
                    "unresolved_search_redirects": meta.get("unresolved_search_redirects", 0),
                    "artifacts": pack.get("artifacts", {}),
                    "candidate_count": len(candidates),
                    "eligible_count": len(eligible),
                    "observation_eligible_count": len(observation_eligible),
                    "production_mode": None,
                    "workflow_stage": "awaiting_manual_selection",
                }
                if not eligible and not observation_eligible:
                    self.repository.finish_run(
                        run.id, status="no_candidate", source_summary=source_summary
                    )
                    return
                # Deliberately stop at the shortlist. Article generation and
                # every downstream step require an explicit human action.
                self.repository.finish_run(
                    run.id, status="succeeded", source_summary=source_summary
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                message = str(error).strip() or type(error).__name__
                self.repository.finish_run(
                    run.id,
                    status="failed",
                    source_summary=source_summary,
                    error=message[:2000],
                )


class EditorialScheduler:
    def __init__(self, pipeline: EditorialPipelineService) -> None:
        self.pipeline = pipeline
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    @staticmethod
    def slot_name(index: int) -> str:
        return ("morning", "afternoon")[index] if index < 2 else f"slot-{index + 1}"

    def start(self) -> None:
        if not settings.HOTSPOT_SCHEDULE_ENABLED or (self._task and not self._task.done()):
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._loop(), name="editorial-scheduler")

    async def shutdown(self) -> None:
        self._stopping.set()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def dispatch_due(self, current: datetime | None = None) -> int:
        now = current or datetime.now(_hotspot_timezone())
        if now.weekday() >= 5:
            return 0
        dispatched = 0
        for index, slot in enumerate(settings.HOTSPOT_SCHEDULE_SLOTS):
            try:
                hour, minute = (int(part) for part in slot.split(":"))
                scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            except (ValueError, TypeError):
                continue
            if scheduled <= now:
                existing = self.pipeline.repository.create_run(
                    idempotency_key=f"{now.date().isoformat()}:{self.slot_name(index)}:{settings.HOTSPOT_SCHEDULE_TOPIC.casefold()}",
                    slot=self.slot_name(index),
                    topic=settings.HOTSPOT_SCHEDULE_TOPIC,
                    window_start=(scheduled.astimezone(timezone.utc) - timedelta(days=7)).isoformat(),
                    window_end=scheduled.astimezone(timezone.utc).isoformat(),
                    scheduled_for=scheduled.isoformat(),
                )
                if existing.status == "queued":
                    self.pipeline._schedule(existing.id)
                    dispatched += 1
        return dispatched

    async def _loop(self) -> None:
        while not self._stopping.is_set():
            self.dispatch_due()
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=30)
            except TimeoutError:
                pass


editorial_pipeline_service = EditorialPipelineService()
editorial_scheduler = EditorialScheduler(editorial_pipeline_service)
