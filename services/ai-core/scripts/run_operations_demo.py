"""Run the synthetic operations analytics loop and print sanitized evidence."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.schemas.operations import OperationsAnalysisRequest
from services.operations_analysis_service import operations_analysis_service
from services.operations_data_service import operations_data_service
from services.operations_repository import operations_repository


BEFORE = ROOT / "data" / "samples" / "operations-demo.csv"
AFTER = ROOT / "data" / "samples" / "operations-demo-after.csv"


def import_publish_activate(path: Path):
    staging = operations_data_service.import_csv(path.name, path.read_bytes())
    if not staging.ready_to_publish:
        raise RuntimeError(f"quality gate blocked {path.name}")
    release = operations_repository.publish(staging.id)
    return operations_repository.activate(release.id)


async def main() -> None:
    baseline_release = import_publish_activate(BEFORE)
    analysis = await operations_analysis_service.create(
        OperationsAnalysisRequest(group_by="campaign")
    )
    selected = [analysis.suggestions[0].id] if analysis.suggestions else []
    reviewed = operations_analysis_service.review(
        analysis.id,
        action="approved",
        selected_suggestion_ids=selected,
        comment="synthetic end-to-end acceptance",
    )
    measurement_release = import_publish_activate(AFTER)
    completed = None
    if reviewed.created_tasks:
        completed = operations_analysis_service.complete_task(
            reviewed.created_tasks[0].id,
            measurement_release_id=measurement_release.id,
            result_note="已导入脱敏模拟优化后数据，并按相同口径完成效果对比。",
        )
    # Keep the read-only public dashboard aligned with the currently active
    # measurement release instead of showing a historical baseline analysis.
    current_analysis = await operations_analysis_service.create(
        OperationsAnalysisRequest(
            release_id=measurement_release.id,
            group_by="overall",
        )
    )
    current_review = operations_analysis_service.review(
        current_analysis.id,
        action="approved",
        selected_suggestion_ids=[],
        comment="synthetic public showcase analysis",
    )

    evidence = {
        "baseline_release": baseline_release.id,
        "measurement_release": measurement_release.id,
        "quality_score": baseline_release.quality_score,
        "baseline_rows": baseline_release.row_count,
        "analysis_id": analysis.id,
        "analysis_status": reviewed.analysis.status,
        "model_used": analysis.model_used,
        "model_fallback": not analysis.model_used,
        "anomaly_count": len(analysis.anomalies),
        "suggestion_count": len(analysis.suggestions),
        "task_created": bool(reviewed.created_tasks),
        "task_completed": completed is not None and completed.status == "completed",
        "result_delta": completed.result_delta if completed else None,
        "current_analysis_id": current_analysis.id,
        "current_analysis_status": current_review.analysis.status,
    }
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
