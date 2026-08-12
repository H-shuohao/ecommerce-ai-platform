from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from app.schemas.operations import (
    OperationsAnalysis,
    OperationsAnomaly,
    OperationsMetricGroup,
    OperationsMetrics,
    OperationsQualityReport,
    OperationsRecord,
    OperationsRelease,
    OperationsStaging,
    OperationsSuggestion,
    OperationsTask,
)
from database import Database, database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(value) -> str:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class OperationsRepository:
    def __init__(self, db: Database = database) -> None:
        self.db = db

    def create_staging(
        self,
        *,
        filename: str,
        records: list[OperationsRecord],
        report: OperationsQualityReport,
    ) -> OperationsStaging:
        staging_id = str(uuid.uuid4())
        created_at = _now()
        ready = report.failed_checks == 0
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT INTO operations_staging
                (id, filename, records_json, quality_report_json,
                 ready_to_publish, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    staging_id,
                    filename,
                    _dump([item.model_dump(mode="json") for item in records]),
                    _dump(report),
                    int(ready),
                    created_at,
                ),
            )
        return OperationsStaging(
            id=staging_id,
            filename=filename,
            ready_to_publish=ready,
            quality_report=report,
            created_at=created_at,
        )

    def get_staging(
        self,
        staging_id: str,
    ) -> tuple[OperationsStaging, list[OperationsRecord]] | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM operations_staging WHERE id = ?",
                (staging_id,),
            ).fetchone()
        if row is None:
            return None
        report = OperationsQualityReport.model_validate_json(
            row["quality_report_json"]
        )
        staging = OperationsStaging(
            id=row["id"],
            filename=row["filename"],
            ready_to_publish=bool(row["ready_to_publish"]),
            quality_report=report,
            created_at=row["created_at"],
        )
        records = [
            OperationsRecord.model_validate(item)
            for item in json.loads(row["records_json"])
        ]
        return staging, records

    def publish(self, staging_id: str) -> OperationsRelease:
        loaded = self.get_staging(staging_id)
        if loaded is None:
            raise KeyError("运营候选数据不存在")
        staging, records = loaded
        canonical = _dump([item.model_dump(mode="json") for item in records])
        import hashlib

        version_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
        status = "published" if staging.ready_to_publish else "blocked"
        release_id = str(uuid.uuid4())
        created_at = _now()
        # Publishing and activation are deliberately separate gates. A valid
        # candidate becomes a version here, but an administrator must still
        # explicitly activate it before any Agent can analyse it.
        is_active = False
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT INTO operations_releases
                (id, staging_id, version_hash, quality_score, row_count,
                 status, is_active, records_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    release_id,
                    staging_id,
                    version_hash,
                    staging.quality_report.quality_score,
                    len(records),
                    status,
                    int(is_active),
                    canonical,
                    created_at,
                ),
            )
        return OperationsRelease(
            id=release_id,
            staging_id=staging_id,
            version_hash=version_hash,
            quality_score=staging.quality_report.quality_score,
            row_count=len(records),
            status=status,
            is_active=is_active,
            created_at=created_at,
        )

    @staticmethod
    def _release_model(row) -> OperationsRelease:
        return OperationsRelease(
            id=row["id"],
            staging_id=row["staging_id"],
            version_hash=row["version_hash"],
            quality_score=row["quality_score"],
            row_count=row["row_count"],
            status=row["status"],
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
        )

    def list_releases(self, limit: int = 50) -> list[OperationsRelease]:
        with self.db.lock:
            rows = self.db.connection.execute(
                "SELECT * FROM operations_releases ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._release_model(row) for row in rows]

    def get_release(
        self,
        release_id: str | None = None,
        *,
        active: bool = False,
    ) -> tuple[OperationsRelease, list[OperationsRecord]] | None:
        with self.db.lock:
            if active:
                row = self.db.connection.execute(
                    """
                    SELECT * FROM operations_releases
                    WHERE status = 'published' AND is_active = 1
                    ORDER BY created_at DESC LIMIT 1
                    """
                ).fetchone()
            else:
                row = self.db.connection.execute(
                    "SELECT * FROM operations_releases WHERE id = ?",
                    (release_id,),
                ).fetchone()
        if row is None:
            return None
        records = [
            OperationsRecord.model_validate(item)
            for item in json.loads(row["records_json"])
        ]
        return self._release_model(row), records

    def activate(self, release_id: str) -> OperationsRelease:
        loaded = self.get_release(release_id)
        if loaded is None:
            raise KeyError("运营数据版本不存在")
        release, _ = loaded
        if release.status != "published":
            raise ValueError("被阻断的运营数据版本不能激活")
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                "UPDATE operations_releases SET is_active = 0"
            )
            self.db.connection.execute(
                "UPDATE operations_releases SET is_active = 1 WHERE id = ?",
                (release_id,),
            )
        return release.model_copy(update={"is_active": True})

    @staticmethod
    def _analysis_model(row) -> OperationsAnalysis:
        return OperationsAnalysis(
            id=row["id"],
            release_id=row["release_id"],
            date_from=row["date_from"],
            date_to=row["date_to"],
            group_by=row["group_by_key"],
            status=row["status"],
            metrics=OperationsMetrics.model_validate_json(row["metrics_json"]),
            groups=[
                OperationsMetricGroup.model_validate(item)
                for item in json.loads(row["groups_json"])
            ],
            anomalies=[
                OperationsAnomaly.model_validate(item)
                for item in json.loads(row["anomalies_json"])
            ],
            summary=row["summary"],
            suggestions=[
                OperationsSuggestion.model_validate(item)
                for item in json.loads(row["suggestions_json"])
            ],
            model_used=bool(row["model_used"]),
            model_error=row["model_error"],
            review_comment=row["review_comment"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_analysis(
        self,
        *,
        release_id: str,
        date_from,
        date_to,
        group_by: str,
        metrics: OperationsMetrics,
        groups: list[OperationsMetricGroup],
        anomalies: list[OperationsAnomaly],
        summary: str,
        suggestions: list[OperationsSuggestion],
        model_used: bool,
        model_error: str | None,
    ) -> OperationsAnalysis:
        analysis_id = str(uuid.uuid4())
        now = _now()
        with self.db.lock, self.db.connection:
            self.db.connection.execute(
                """
                INSERT INTO operations_analyses
                (id, release_id, date_from, date_to, group_by_key, status,
                 metrics_json, groups_json, anomalies_json, summary,
                 suggestions_json, model_used, model_error, review_comment,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    analysis_id,
                    release_id,
                    date_from.isoformat(),
                    date_to.isoformat(),
                    group_by,
                    _dump(metrics),
                    _dump([item.model_dump(mode="json") for item in groups]),
                    _dump([item.model_dump(mode="json") for item in anomalies]),
                    summary,
                    _dump([item.model_dump(mode="json") for item in suggestions]),
                    int(model_used),
                    model_error,
                    now,
                    now,
                ),
            )
        return self.get_analysis(analysis_id)

    def get_analysis(self, analysis_id: str) -> OperationsAnalysis | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM operations_analyses WHERE id = ?",
                (analysis_id,),
            ).fetchone()
        return self._analysis_model(row) if row else None

    def list_analyses(self, limit: int = 50) -> list[OperationsAnalysis]:
        with self.db.lock:
            rows = self.db.connection.execute(
                "SELECT * FROM operations_analyses ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._analysis_model(row) for row in rows]

    def review_analysis(
        self,
        analysis_id: str,
        action: str,
        comment: str | None,
    ) -> OperationsAnalysis | None:
        now = _now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                """
                UPDATE operations_analyses
                SET status = ?, review_comment = ?, updated_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (action, comment, now, analysis_id),
            )
        if cursor.rowcount == 0:
            return None
        return self.get_analysis(analysis_id)

    def _task_model(self, row) -> OperationsTask:
        with self.db.lock:
            analysis_row = self.db.connection.execute(
                "SELECT release_id FROM operations_analyses WHERE id = ?",
                (row["analysis_id"],),
            ).fetchone()
        if analysis_row is None:
            raise RuntimeError("运营任务关联的分析报告不存在")
        return OperationsTask(
            id=row["id"],
            analysis_id=row["analysis_id"],
            suggestion_id=row["suggestion_id"],
            title=row["title"],
            action_type=row["action_type"],
            scope_key=row["scope_key"],
            status=row["status"],
            baseline_release_id=analysis_row["release_id"],
            baseline_metrics=OperationsMetrics.model_validate_json(
                row["baseline_metrics_json"]
            ),
            measurement_release_id=row["measurement_release_id"],
            result_metrics=(
                OperationsMetrics.model_validate_json(row["result_metrics_json"])
                if row["result_metrics_json"]
                else None
            ),
            result_delta=(
                json.loads(row["result_delta_json"])
                if row["result_delta_json"]
                else None
            ),
            result_note=row["result_note"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )

    def create_tasks(
        self,
        analysis: OperationsAnalysis,
        suggestions: list[OperationsSuggestion],
    ) -> list[OperationsTask]:
        now = _now()
        task_ids: list[str] = []
        metrics_by_scope = {item.key: item.metrics for item in analysis.groups}
        with self.db.lock, self.db.connection:
            for suggestion in suggestions:
                task_id = str(uuid.uuid4())
                baseline = metrics_by_scope.get(
                    suggestion.scope_key,
                    analysis.metrics,
                )
                self.db.connection.execute(
                    """
                    INSERT OR IGNORE INTO operations_tasks
                    (id, analysis_id, suggestion_id, title, action_type,
                     scope_key, status, baseline_metrics_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'todo', ?, ?, ?)
                    """,
                    (
                        task_id,
                        analysis.id,
                        suggestion.id,
                        suggestion.title,
                        suggestion.action_type,
                        suggestion.scope_key,
                        _dump(baseline),
                        now,
                        now,
                    ),
                )
                task_ids.append(task_id)
        return [task for task_id in task_ids if (task := self.get_task(task_id))]

    def get_task(self, task_id: str) -> OperationsTask | None:
        with self.db.lock:
            row = self.db.connection.execute(
                "SELECT * FROM operations_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        return self._task_model(row) if row else None

    def list_tasks(
        self,
        status: str | None = None,
        limit: int = 100,
    ) -> list[OperationsTask]:
        with self.db.lock:
            if status:
                rows = self.db.connection.execute(
                    """
                    SELECT * FROM operations_tasks WHERE status = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (status, limit),
                ).fetchall()
            else:
                rows = self.db.connection.execute(
                    "SELECT * FROM operations_tasks ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._task_model(row) for row in rows]

    def update_task_status(self, task_id: str, status: str) -> OperationsTask | None:
        allowed_transitions = {
            "todo": {"in_progress", "cancelled"},
            "in_progress": {"cancelled"},
        }
        now = _now()
        with self.db.lock, self.db.connection:
            current = self.db.connection.execute(
                "SELECT status FROM operations_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if current is None:
                return None
            current_status = current["status"]
            if current_status in {"completed", "cancelled"}:
                raise ValueError("已完成或已取消的任务属于终态，不能再次修改")
            if status not in allowed_transitions.get(current_status, set()):
                raise ValueError(f"不允许从 {current_status} 变更为 {status}")
            cursor = self.db.connection.execute(
                """
                UPDATE operations_tasks SET status = ?, updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (status, now, task_id, current_status),
            )
        if cursor.rowcount == 0:
            return None
        return self.get_task(task_id)

    def reset_demo_data(self) -> dict[str, int]:
        table_keys = (
            ("operations_tasks", "deleted_tasks"),
            ("operations_analyses", "deleted_analyses"),
            ("operations_releases", "deleted_releases"),
            ("operations_staging", "deleted_staging"),
        )
        deleted: dict[str, int] = {}
        with self.db.lock, self.db.connection:
            for table, key in table_keys:
                row = self.db.connection.execute(
                    f"SELECT COUNT(*) AS total FROM {table}"
                ).fetchone()
                deleted[key] = int(row["total"])
                self.db.connection.execute(f"DELETE FROM {table}")
        return deleted

    def complete_task(
        self,
        task_id: str,
        *,
        measurement_release_id: str,
        result_metrics: OperationsMetrics,
        result_delta: dict[str, float | None],
        result_note: str,
    ) -> OperationsTask | None:
        now = _now()
        with self.db.lock, self.db.connection:
            cursor = self.db.connection.execute(
                """
                UPDATE operations_tasks
                SET status = 'completed', measurement_release_id = ?,
                    result_metrics_json = ?, result_delta_json = ?,
                    result_note = ?, updated_at = ?, completed_at = ?
                WHERE id = ? AND status NOT IN ('completed', 'cancelled')
                """,
                (
                    measurement_release_id,
                    _dump(result_metrics),
                    _dump(result_delta),
                    result_note,
                    now,
                    now,
                    task_id,
                ),
            )
        if cursor.rowcount == 0:
            return None
        return self.get_task(task_id)


operations_repository = OperationsRepository()
