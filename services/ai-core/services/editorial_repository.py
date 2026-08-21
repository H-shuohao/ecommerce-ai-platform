from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from app.schemas.editorial import (
    ArticleImage,
    ArticleImagePlan,
    ArticleImagePlanItem,
    CandidateScores,
    EditorialArticle,
    EditorialComplianceResult,
    EvidenceItem,
    HotspotCandidate,
    HotspotRun,
    PerformanceSnapshot,
    PublicationPackage,
    PublicationRecord,
)
from database import Database, database


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def dump_json(value: object) -> str:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class EditorialRepository:
    def __init__(self, db: Database = database) -> None:
        self.db = db

    @staticmethod
    def _run(row) -> HotspotRun:
        return HotspotRun(
            id=row["id"],
            idempotency_key=row["idempotency_key"],
            slot=row["slot"],
            topic=row["topic"],
            window_start=row["window_start"],
            window_end=row["window_end"],
            scheduled_for=row["scheduled_for"],
            status=row["status"],
            source_summary=json.loads(row["source_summary_json"]),
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
        )

    def create_run(
        self,
        *,
        idempotency_key: str,
        slot: str,
        topic: str,
        window_start: str,
        window_end: str,
        scheduled_for: str,
    ) -> HotspotRun:
        run_id = str(uuid.uuid4())
        now = utc_now()
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT OR IGNORE INTO hotspot_runs
                (id, idempotency_key, slot, topic, window_start, window_end,
                 scheduled_for, status, source_summary_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', '{}', ?, ?)
                """,
                (
                    run_id,
                    idempotency_key,
                    slot,
                    topic,
                    window_start,
                    window_end,
                    scheduled_for,
                    now,
                    now,
                ),
            )
            row = self.db.connection.execute(
                "SELECT * FROM hotspot_runs WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        return self._run(row)

    def get_run(self, run_id: str) -> HotspotRun | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM hotspot_runs WHERE id = ?", (run_id,)
            ).fetchone()
        return self._run(row) if row else None

    def list_runs(self, *, status: str | None = None, limit: int = 50) -> list[HotspotRun]:
        with self.db.lock:
            if status:
                rows = self.db.connection.execute(
                    "SELECT * FROM hotspot_runs WHERE status = ? "
                    "ORDER BY scheduled_for DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self.db.connection.execute(
                    "SELECT * FROM hotspot_runs ORDER BY scheduled_for DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._run(row) for row in rows]

    def mark_run_running(self, run_id: str) -> HotspotRun | None:
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                "UPDATE hotspot_runs SET status = 'running', started_at = ?, "
                "updated_at = ?, error = NULL WHERE id = ? AND status = 'queued'",
                (now, now, run_id),
            )
        return self.get_run(run_id) if cursor.rowcount else None

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        source_summary: dict[str, object] | None = None,
        error: str | None = None,
    ) -> HotspotRun | None:
        if status not in {"succeeded", "no_candidate", "failed"}:
            raise ValueError("非法的热点运行终态")
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                """
                UPDATE hotspot_runs SET status = ?, source_summary_json = ?,
                error = ?, finished_at = ?, updated_at = ?
                WHERE id = ? AND status = 'running'
                """,
                (status, dump_json(source_summary or {}), error, now, now, run_id),
            )
        return self.get_run(run_id) if cursor.rowcount else None

    def requeue_interrupted(self) -> int:
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                "UPDATE hotspot_runs SET status = 'queued', started_at = NULL, "
                "updated_at = ? WHERE status = 'running'",
                (now,),
            )
        return cursor.rowcount

    @staticmethod
    def _candidate(row) -> HotspotCandidate:
        return HotspotCandidate(
            id=row["id"],
            run_id=row["run_id"],
            topic=row["topic"],
            summary=row["summary"],
            evidence=[EvidenceItem.model_validate(item) for item in json.loads(row["evidence_json"])],
            scores=CandidateScores.model_validate_json(row["scores_json"]),
            total_score=row["total_score"],
            fact_confidence=row["fact_confidence"],
            fingerprint=row["fingerprint"],
            status=row["status"],
            blocked_reason=row["blocked_reason"],
            created_at=row["created_at"],
            selected_at=row["selected_at"],
        )

    def create_candidate(
        self,
        *,
        run_id: str,
        topic: str,
        summary: str,
        evidence: list[EvidenceItem],
        scores: CandidateScores,
        fact_confidence: float,
        fingerprint: str,
        status: str = "candidate",
        blocked_reason: str | None = None,
    ) -> HotspotCandidate:
        candidate_id = str(uuid.uuid4())
        now = utc_now()
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT INTO hotspot_candidates
                (id, run_id, topic, summary, evidence_json, scores_json,
                 total_score, fact_confidence, fingerprint, status,
                 blocked_reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate_id,
                    run_id,
                    topic,
                    summary,
                    dump_json([item.model_dump(mode="json") for item in evidence]),
                    dump_json(scores),
                    scores.total,
                    fact_confidence,
                    fingerprint,
                    status,
                    blocked_reason,
                    now,
                ),
            )
        candidate = self.get_candidate(candidate_id)
        assert candidate is not None
        return candidate

    def get_candidate(self, candidate_id: str) -> HotspotCandidate | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM hotspot_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
        return self._candidate(row) if row else None

    def get_run_for_candidate(self, candidate_id: str) -> HotspotRun | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT hr.* FROM hotspot_runs hr "
                "JOIN hotspot_candidates hc ON hc.run_id = hr.id WHERE hc.id = ?",
                (candidate_id,),
            ).fetchone()
        return self._run(row) if row else None

    def list_candidates(
        self, *, run_id: str | None = None, status: str | None = None, limit: int = 100
    ) -> list[HotspotCandidate]:
        clauses: list[str] = []
        params: list[object] = []
        if run_id:
            clauses.append("run_id = ?")
            params.append(run_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self.db.lock:
            rows = self.db.connection.execute(
                f"SELECT * FROM hotspot_candidates {where} "
                "ORDER BY total_score DESC, created_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._candidate(row) for row in rows]

    def recent_fingerprints(self, *, days: int = 14) -> set[str]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with self.db.lock:
            rows = self.db.connection.execute(
                "SELECT DISTINCT fingerprint FROM hotspot_candidates "
                "WHERE status = 'selected' AND selected_at >= ?",
                (since,),
            ).fetchall()
        return {row["fingerprint"] for row in rows}

    def recent_selected_topics(self, *, days: int = 14) -> list[str]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with self.db.lock:
            rows = self.db.connection.execute(
                "SELECT topic FROM hotspot_candidates "
                "WHERE status = 'selected' AND selected_at >= ? "
                "ORDER BY selected_at DESC",
                (since,),
            ).fetchall()
        return [row["topic"] for row in rows]

    def select_candidate(
        self, candidate_id: str, *, allow_observation: bool = False
    ) -> HotspotCandidate | None:
        now = utc_now()
        with self.db.lock, self.db.connection:
            row = self.db.connection.execute(
                "SELECT run_id FROM hotspot_candidates WHERE id = ?",
                (candidate_id,),
            ).fetchone()
            if row is None:
                return None
            self.db.connection.execute(
                "UPDATE hotspot_candidates SET status = 'rejected' "
                "WHERE run_id = ? AND status = 'candidate' AND id != ?",
                (row["run_id"], candidate_id),
            )
            allowed = ("candidate", "blocked") if allow_observation else ("candidate",)
            placeholders = ", ".join("?" for _ in allowed)
            self.db.connection.execute(
                "UPDATE hotspot_candidates SET status = 'selected', selected_at = ? "
                f"WHERE id = ? AND status IN ({placeholders})",
                (now, candidate_id, *allowed),
            )
        return self.get_candidate(candidate_id)

    def mark_candidate_run_recovered(
        self, candidate_id: str, *, production_mode: str
    ) -> HotspotRun | None:
        now = utc_now()
        with self.db.lock, self.db.connection:
            row = self.db.connection.execute(
                "SELECT hr.id, hr.source_summary_json "
                "FROM hotspot_runs hr JOIN hotspot_candidates hc ON hc.run_id = hr.id "
                "WHERE hc.id = ?",
                (candidate_id,),
            ).fetchone()
            if row is None:
                return None
            summary = json.loads(row["source_summary_json"] or "{}")
            summary["production_mode"] = production_mode
            summary["manual_generation_recovered"] = True
            self.db.connection.execute(
                "UPDATE hotspot_runs SET status = 'succeeded', source_summary_json = ?, "
                "error = NULL, finished_at = ?, updated_at = ? "
                "WHERE id = ? AND status IN ('failed', 'no_candidate')",
                (dump_json(summary), now, now, row["id"]),
            )
        return self.get_run(row["id"])

    @staticmethod
    def _article(row) -> EditorialArticle:
        return EditorialArticle(
            id=row["id"],
            candidate_id=row["candidate_id"],
            platform=row["platform"],
            title_candidates=json.loads(row["title_candidates_json"]),
            selected_title=row["selected_title"],
            summary=row["summary"],
            body=row["body"],
            citations=[EvidenceItem.model_validate(item) for item in json.loads(row["citations_json"])],
            tags=json.loads(row["tags_json"]),
            verification_mode=(
                row["verification_mode"]
                if "verification_mode" in row.keys()
                else "verified"
            ),
            compliance=(
                EditorialComplianceResult.model_validate_json(row["compliance_json"])
                if row["compliance_json"]
                else None
            ),
            status=row["status"],
            version=row["version"],
            review_comment=row["review_comment"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_article(
        self,
        *,
        candidate_id: str,
        platform: str,
        title_candidates: list[str],
        selected_title: str,
        summary: str,
        body: str,
        citations: list[EvidenceItem],
        tags: list[str],
        compliance: EditorialComplianceResult,
        verification_mode: str = "verified",
    ) -> EditorialArticle:
        article_id = str(uuid.uuid4())
        now = utc_now()
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT INTO editorial_articles
                (id, candidate_id, platform, title_candidates_json,
                 selected_title, summary, body, citations_json, tags_json,
                 verification_mode, compliance_json, status, version, created_at,
                 updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_review', 1, ?, ?)
                """,
                (
                    article_id,
                    candidate_id,
                    platform,
                    dump_json(title_candidates),
                    selected_title,
                    summary,
                    body,
                    dump_json([item.model_dump(mode="json") for item in citations]),
                    dump_json(tags),
                    verification_mode,
                    dump_json(compliance),
                    now,
                    now,
                ),
            )
        article = self.get_article(article_id)
        assert article is not None
        return article

    def get_article(self, article_id: str) -> EditorialArticle | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM editorial_articles WHERE id = ?", (article_id,)
            ).fetchone()
        return self._article(row) if row else None

    def get_article_by_candidate(
        self, candidate_id: str, platform: str
    ) -> EditorialArticle | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM editorial_articles WHERE candidate_id = ? AND platform = ?",
                (candidate_id, platform),
            ).fetchone()
        return self._article(row) if row else None

    def list_articles(self, *, status: str | None = None, limit: int = 100) -> list[EditorialArticle]:
        with self.db.lock:
            if status:
                rows = self.db.connection.execute(
                    "SELECT * FROM editorial_articles WHERE status = ? "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self.db.connection.execute(
                    "SELECT * FROM editorial_articles ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._article(row) for row in rows]

    def update_article(
        self,
        article_id: str,
        *,
        expected_version: int,
        selected_title: str | None = None,
        summary: str | None = None,
        body: str | None = None,
        tags: list[str] | None = None,
        compliance: EditorialComplianceResult,
    ) -> EditorialArticle | None:
        existing = self.get_article(article_id)
        if existing is None:
            return None
        if existing.version != expected_version:
            raise ValueError("文章已被其他人修改，请刷新后重试")
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                """
                UPDATE editorial_articles
                SET selected_title = ?, summary = ?, body = ?, tags_json = ?,
                    compliance_json = ?, status = 'pending_review',
                    review_comment = NULL, version = version + 1, updated_at = ?
                WHERE id = ? AND version = ?
                """,
                (
                    selected_title if selected_title is not None else existing.selected_title,
                    summary if summary is not None else existing.summary,
                    body if body is not None else existing.body,
                    dump_json(tags if tags is not None else existing.tags),
                    dump_json(compliance),
                    now,
                    article_id,
                    expected_version,
                ),
            )
            if cursor.rowcount:
                self.db.connection.execute(
                    "DELETE FROM publication_packages WHERE article_id = ?",
                    (article_id,),
                )
                self.db.connection.execute(
                    "DELETE FROM article_image_plans WHERE article_id = ?",
                    (article_id,),
                )
        if not cursor.rowcount:
            raise ValueError("文章版本冲突")
        return self.get_article(article_id)

    def review_article(
        self, article_id: str, *, action: str, comment: str | None
    ) -> EditorialArticle | None:
        target = "approved" if action == "approved" else "changes_requested"
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                """
                UPDATE editorial_articles
                SET status = ?, review_comment = ?, updated_at = ?
                WHERE id = ? AND status IN ('pending_review', 'changes_requested')
                """,
                (target, comment, now, article_id),
            )
        return self.get_article(article_id) if cursor.rowcount else None

    def set_article_status(self, article_id: str, status: str) -> EditorialArticle | None:
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                "UPDATE editorial_articles SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, article_id),
            )
        return self.get_article(article_id) if cursor.rowcount else None

    @staticmethod
    def _image(row) -> ArticleImage:
        return ArticleImage(
            id=row["id"],
            article_id=row["article_id"],
            role=row["role"],
            position=row["position"],
            asset_id=row["asset_id"],
            generation_method=row["generation_method"],
            source_url=row["source_url"],
            attribution=row["attribution"],
            prompt=row["prompt"],
            sha256=row["sha256"],
            review_status=row["review_status"],
            rejection_reason=row["rejection_reason"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _image_plan(row) -> ArticleImagePlan:
        return ArticleImagePlan(
            article_id=row["article_id"],
            article_version=row["article_version"],
            content_summary=row["content_summary"],
            items=[ArticleImagePlanItem.model_validate(item) for item in json.loads(row["items_json"])],
            status=row["status"],
            needs_review=bool(row["needs_review"]),
            review_reason=row["review_reason"],
            model_id=row["model_id"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_image_plan(self, article_id: str) -> ArticleImagePlan | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM article_image_plans WHERE article_id = ?", (article_id,)
            ).fetchone()
        return self._image_plan(row) if row else None

    def save_image_plan(
        self,
        *,
        article_id: str,
        article_version: int,
        content_summary: str,
        items: list[ArticleImagePlanItem],
        needs_review: bool,
        review_reason: str | None,
        model_id: str | None,
    ) -> ArticleImagePlan:
        now = utc_now()
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT INTO article_image_plans
                (article_id, article_version, content_summary, items_json, status,
                 needs_review, review_reason, model_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending_review', ?, ?, ?, ?, ?)
                ON CONFLICT(article_id) DO UPDATE SET
                    article_version = excluded.article_version,
                    content_summary = excluded.content_summary,
                    items_json = excluded.items_json,
                    status = 'pending_review',
                    needs_review = excluded.needs_review,
                    review_reason = excluded.review_reason,
                    model_id = excluded.model_id,
                    updated_at = excluded.updated_at
                """,
                (
                    article_id,
                    article_version,
                    content_summary,
                    dump_json([item.model_dump(mode="json") for item in items]),
                    int(needs_review),
                    review_reason,
                    model_id,
                    now,
                    now,
                ),
            )
            self.db.connection.execute(
                "DELETE FROM publication_packages WHERE article_id = ?", (article_id,)
            )
        plan = self.get_image_plan(article_id)
        assert plan is not None
        return plan

    def approve_image_plan(self, article_id: str) -> ArticleImagePlan | None:
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                "UPDATE article_image_plans SET status = 'approved', updated_at = ? "
                "WHERE article_id = ?",
                (now, article_id),
            )
        return self.get_image_plan(article_id) if cursor.rowcount else None

    def upsert_image(
        self,
        *,
        article_id: str,
        role: str,
        position: int,
        asset_id: str | None,
        generation_method: str,
        source_url: str | None,
        attribution: str | None,
        prompt: str | None,
        sha256: str | None,
    ) -> ArticleImage:
        image_id = str(uuid.uuid4())
        now = utc_now()
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT INTO article_images
                (id, article_id, role, position, asset_id, generation_method,
                 source_url, attribution, prompt, sha256, review_status,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                ON CONFLICT(article_id, role, position) DO UPDATE SET
                    asset_id = excluded.asset_id,
                    generation_method = excluded.generation_method,
                    source_url = excluded.source_url,
                    attribution = excluded.attribution,
                    prompt = excluded.prompt,
                    sha256 = excluded.sha256,
                    review_status = 'pending',
                    rejection_reason = NULL,
                    updated_at = excluded.updated_at
                """,
                (
                    image_id,
                    article_id,
                    role,
                    position,
                    asset_id,
                    generation_method,
                    source_url,
                    attribution,
                    prompt,
                    sha256,
                    now,
                    now,
                ),
            )
            row = self.db.connection.execute(
                "SELECT * FROM article_images WHERE article_id = ? AND role = ? AND position = ?",
                (article_id, role, position),
            ).fetchone()
            self.db.connection.execute(
                "DELETE FROM publication_packages WHERE article_id = ?",
                (article_id,),
            )
            self.db.connection.execute(
                "UPDATE editorial_articles SET status = 'approved', updated_at = ? "
                "WHERE id = ? AND status IN ('ready_to_fill', 'filled')",
                (now, article_id),
            )
        return self._image(row)

    def get_image(self, image_id: str) -> ArticleImage | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM article_images WHERE id = ?", (image_id,)
            ).fetchone()
        return self._image(row) if row else None

    def list_images(self, article_id: str) -> list[ArticleImage]:
        with self.db.lock:
            rows = self.db.connection.execute(
                "SELECT * FROM article_images WHERE article_id = ? "
                "ORDER BY CASE role WHEN 'cover' THEN 0 ELSE 1 END, position",
                (article_id,),
            ).fetchall()
        return [self._image(row) for row in rows]

    def review_image(
        self, image_id: str, *, action: str, reason: str | None
    ) -> ArticleImage | None:
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                "UPDATE article_images SET review_status = ?, rejection_reason = ?, "
                "updated_at = ? WHERE id = ?",
                (action, reason if action == "rejected" else None, now, image_id),
            )
        return self.get_image(image_id) if cursor.rowcount else None

    @staticmethod
    def _package(row) -> PublicationPackage:
        return PublicationPackage(
            id=row["id"],
            article_id=row["article_id"],
            platform=row["platform"],
            title=row["title"],
            body_html=row["body_html"],
            body_text=row["body_text"],
            image_ids=json.loads(row["image_ids_json"]),
            tags=json.loads(row["tags_json"]),
            preview_asset_id=row["preview_asset_id"],
            status=row["status"],
            browser_fill_manifest=json.loads(row["browser_fill_manifest_json"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_package_by_article(self, article_id: str) -> PublicationPackage | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM publication_packages WHERE article_id = ?", (article_id,)
            ).fetchone()
        return self._package(row) if row else None

    def create_package(
        self,
        *,
        article_id: str,
        title: str,
        body_html: str,
        body_text: str,
        image_ids: list[str],
        tags: list[str],
        browser_fill_manifest: dict[str, object],
    ) -> PublicationPackage:
        package_id = str(uuid.uuid4())
        now = utc_now()
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT INTO publication_packages
                (id, article_id, platform, title, body_html, body_text,
                 image_ids_json, tags_json, browser_fill_manifest_json,
                 status, created_at, updated_at)
                VALUES (?, ?, 'toutiao', ?, ?, ?, ?, ?, ?, 'ready', ?, ?)
                """,
                (
                    package_id,
                    article_id,
                    title,
                    body_html,
                    body_text,
                    dump_json(image_ids),
                    dump_json(tags),
                    dump_json(browser_fill_manifest),
                    now,
                    now,
                ),
            )
        package = self.get_package_by_article(article_id)
        assert package is not None
        return package

    def attach_package_preview(
        self, article_id: str, asset_id: str
    ) -> PublicationPackage | None:
        now = utc_now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                "UPDATE publication_packages SET preview_asset_id = ?, updated_at = ? "
                "WHERE article_id = ? AND status = 'ready'",
                (asset_id, now, article_id),
            )
        return self.get_package_by_article(article_id) if cursor.rowcount else None

    @staticmethod
    def _publication(row) -> PublicationRecord:
        return PublicationRecord(
            id=row["id"],
            package_id=row["package_id"],
            article_id=row["article_id"],
            platform=row["platform"],
            article_url=row["article_url"],
            operator=row["operator"],
            notes=row["notes"],
            published_at=row["published_at"],
            created_at=row["created_at"],
        )

    def create_publication(
        self,
        *,
        article_id: str,
        article_url: str,
        operator: str,
        notes: str | None,
        published_at: str | None,
    ) -> PublicationRecord:
        package = self.get_package_by_article(article_id)
        if package is None:
            raise ValueError("文章还没有可发布的头条发布包")
        publication_id = str(uuid.uuid4())
        now = utc_now()
        actual_published_at = published_at or now
        with self.db.lock, self.db.connection:
            existing = self.db.connection.execute(
                "SELECT * FROM publication_records WHERE package_id = ?",
                (package.id,),
            ).fetchone()
            if existing:
                return self._publication(existing)
            self.db.connection.execute(
                """
                INSERT INTO publication_records
                (id, package_id, article_id, platform, article_url, operator,
                 notes, published_at, created_at)
                VALUES (?, ?, ?, 'toutiao', ?, ?, ?, ?, ?)
                """,
                (
                    publication_id,
                    package.id,
                    article_id,
                    article_url,
                    operator,
                    notes,
                    actual_published_at,
                    now,
                ),
            )
            self.db.connection.execute(
                "UPDATE publication_packages SET status = 'published', updated_at = ? WHERE id = ?",
                (now, package.id),
            )
            self.db.connection.execute(
                "UPDATE editorial_articles SET status = 'published', updated_at = ? WHERE id = ?",
                (now, article_id),
            )
        publication = self.get_publication(publication_id)
        assert publication is not None
        return publication

    def get_publication(self, publication_id: str) -> PublicationRecord | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM publication_records WHERE id = ?", (publication_id,)
            ).fetchone()
        return self._publication(row) if row else None

    def list_publications(self, limit: int = 100) -> list[PublicationRecord]:
        with self.db.lock:
            rows = self.db.connection.execute(
                "SELECT * FROM publication_records ORDER BY published_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._publication(row) for row in rows]

    @staticmethod
    def _snapshot(row) -> PerformanceSnapshot:
        return PerformanceSnapshot(
            id=row["id"],
            publication_id=row["publication_id"],
            checkpoint_hours=row["checkpoint_hours"],
            impressions=row["impressions"],
            reads=row["reads"],
            likes=row["likes"],
            comments=row["comments"],
            favorites=row["favorites"],
            shares=row["shares"],
            completion_rate=row["completion_rate"],
            recorded_at=row["recorded_at"],
        )

    def upsert_snapshot(
        self,
        *,
        publication_id: str,
        checkpoint_hours: int,
        impressions: int,
        reads: int,
        likes: int,
        comments: int,
        favorites: int,
        shares: int,
        completion_rate: float | None,
        recorded_at: str | None = None,
    ) -> tuple[PerformanceSnapshot, bool]:
        snapshot_id = str(uuid.uuid4())
        now = recorded_at or utc_now()
        with self.db.lock, self.db.connection:
            exists = self.db.connection.execute(
                "SELECT id FROM performance_snapshots WHERE publication_id = ? AND checkpoint_hours = ?",
                (publication_id, checkpoint_hours),
            ).fetchone()
            self.db.connection.execute(
                """
                INSERT INTO performance_snapshots
                (id, publication_id, checkpoint_hours, impressions, reads,
                 likes, comments, favorites, shares, completion_rate, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(publication_id, checkpoint_hours) DO UPDATE SET
                    impressions = excluded.impressions,
                    reads = excluded.reads,
                    likes = excluded.likes,
                    comments = excluded.comments,
                    favorites = excluded.favorites,
                    shares = excluded.shares,
                    completion_rate = excluded.completion_rate,
                    recorded_at = excluded.recorded_at
                """,
                (
                    snapshot_id,
                    publication_id,
                    checkpoint_hours,
                    impressions,
                    reads,
                    likes,
                    comments,
                    favorites,
                    shares,
                    completion_rate,
                    now,
                ),
            )
            row = self.db.connection.execute(
                "SELECT * FROM performance_snapshots WHERE publication_id = ? AND checkpoint_hours = ?",
                (publication_id, checkpoint_hours),
            ).fetchone()
        return self._snapshot(row), bool(exists)

    def list_snapshots(self, publication_id: str | None = None) -> list[PerformanceSnapshot]:
        with self.db.lock:
            if publication_id:
                rows = self.db.connection.execute(
                    "SELECT * FROM performance_snapshots WHERE publication_id = ? ORDER BY checkpoint_hours",
                    (publication_id,),
                ).fetchall()
            else:
                rows = self.db.connection.execute(
                    "SELECT * FROM performance_snapshots ORDER BY recorded_at DESC"
                ).fetchall()
        return [self._snapshot(row) for row in rows]

    def due_snapshots(self, now: datetime | None = None) -> list[dict[str, object]]:
        current = now or datetime.now(timezone.utc)
        results: list[dict[str, object]] = []
        publications = self.list_publications(limit=500)
        with self.db.lock:
            existing_rows = self.db.connection.execute(
                "SELECT publication_id, checkpoint_hours FROM performance_snapshots"
            ).fetchall()
        existing = {(row["publication_id"], row["checkpoint_hours"]) for row in existing_rows}
        for publication in publications:
            published = datetime.fromisoformat(publication.published_at.replace("Z", "+00:00"))
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            for checkpoint in (24, 48, 72):
                if (publication.id, checkpoint) in existing:
                    continue
                due_at = published + timedelta(hours=checkpoint)
                results.append(
                    {
                        "publication_id": publication.id,
                        "article_id": publication.article_id,
                        "checkpoint_hours": checkpoint,
                        "due_at": due_at.isoformat(),
                        "is_due": due_at <= current,
                    }
                )
        return sorted(results, key=lambda item: str(item["due_at"]))


editorial_repository = EditorialRepository()
