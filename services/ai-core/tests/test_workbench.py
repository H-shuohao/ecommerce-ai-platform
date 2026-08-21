import unittest
from types import SimpleNamespace
from unittest.mock import patch

from services.workbench_service import WorkbenchService


class WorkbenchServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = WorkbenchService()
        self.agent_metrics = SimpleNamespace(
            total_runs=12,
            success_runs=11,
            failed_runs=1,
            success_rate=91.67,
            average_duration_ms=812.4,
        )
        self.evaluation = SimpleNamespace(pass_rate=96.0)

    def build(self, *, operations_tasks=None):
        patches = [
            patch("services.workbench_service.operations_repository.list_tasks", return_value=operations_tasks or []),
            patch("services.workbench_service.live_clip_job_repository.list", return_value=[]),
            patch("services.workbench_service.content_job_repository.list", return_value=[]),
            patch("services.workbench_service.editorial_repository.list_articles", return_value=[]),
            patch("services.workbench_service.editorial_repository.list_runs", return_value=[]),
            patch("services.workbench_service.evaluation_run_repository.list_runs", return_value=[self.evaluation]),
            patch("services.workbench_service.media_asset_service.list", return_value=[SimpleNamespace(id="asset-1")]),
            patch("services.workbench_service.agent_run_repository.get_metrics", return_value=self.agent_metrics),
        ]
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7]:
            return self.service.build_summary()

    def test_summary_contains_all_modules_and_evidence_scope(self):
        summary = self.build()

        self.assertEqual(len(summary.modules), 8)
        self.assertEqual(summary.metrics.agent_total_runs, 12)
        self.assertEqual(summary.metrics.media_assets, 1)
        self.assertEqual(summary.metrics.latest_evaluation_pass_rate, 96.0)
        self.assertEqual({item.tone for item in summary.evidence_scope}, {"simulated", "fixed", "local"})

    def test_open_operations_task_becomes_actionable_attention(self):
        task = SimpleNamespace(
            id="task-1",
            title="检查落地页",
            scope_key="campaign:C1",
            status="todo",
            created_at="2026-08-18T00:00:00+00:00",
            updated_at="2026-08-18T01:00:00+00:00",
        )
        summary = self.build(operations_tasks=[task])

        item = next(item for item in summary.attention_items if item.id == "operations:task-1")
        self.assertEqual(item.action_route, "/workbench/analytics")
        self.assertEqual(item.severity, "warning")
        self.assertEqual(summary.metrics.open_tasks, 1)

    def test_one_repository_failure_keeps_partial_summary_available(self):
        with (
            patch("services.workbench_service.operations_repository.list_tasks", side_effect=RuntimeError("db unavailable")),
            patch("services.workbench_service.live_clip_job_repository.list", return_value=[]),
            patch("services.workbench_service.content_job_repository.list", return_value=[]),
            patch("services.workbench_service.editorial_repository.list_articles", return_value=[]),
            patch("services.workbench_service.editorial_repository.list_runs", return_value=[]),
            patch("services.workbench_service.evaluation_run_repository.list_runs", return_value=[]),
            patch("services.workbench_service.media_asset_service.list", return_value=[]),
            patch("services.workbench_service.agent_run_repository.get_metrics", return_value=self.agent_metrics),
        ):
            summary = self.service.build_summary()

        self.assertEqual(len(summary.modules), 8)
        self.assertTrue(any(item.kind == "partial_snapshot" for item in summary.attention_items))
        self.assertEqual(summary.system.status, "warning")


if __name__ == "__main__":
    unittest.main()
