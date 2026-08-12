import unittest
import sqlite3
from datetime import date
from unittest.mock import patch

from app.schemas.operations import (
    OperationsAnalysisRequest,
    OperationsQualityCheck,
    OperationsQualityReport,
    OperationsRecord,
)
from database import Database
from services.operations_analysis_service import OperationsAnalysisService
from services.operations_data_service import OperationsDataService
from services.operations_metrics_service import OperationsMetricsService
from services.operations_repository import OperationsRepository


HEADER = (
    "date,platform,campaign_id,product_id,impressions,clicks,spend,"
    "orders,revenue,refunds,ending_inventory\n"
)


def record(**updates) -> OperationsRecord:
    values = {
        "date": date(2026, 7, 21),
        "platform": "douyin",
        "campaign_id": "C1",
        "product_id": "P1001",
        "impressions": 1000,
        "clicks": 50,
        "spend": 100.0,
        "orders": 10,
        "revenue": 500.0,
        "refunds": 1,
        "ending_inventory": 20,
    }
    values.update(updates)
    return OperationsRecord(**values)


def clean_report(rows: int) -> OperationsQualityReport:
    checks = [
        OperationsQualityCheck(name=f"规则{index}", passed=True, issue_count=0, details=[])
        for index in range(8)
    ]
    return OperationsQualityReport(
        quality_score=100,
        total_rows=rows,
        valid_rows=rows,
        passed_checks=8,
        failed_checks=0,
        checks=checks,
    )


class OperationsDataServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.repository = OperationsRepository(self.db)
        self.service = OperationsDataService(self.repository)

    def tearDown(self) -> None:
        self.db.connection.close()

    def test_valid_csv_passes_all_eight_checks_and_persists(self) -> None:
        content = (
            HEADER
            + "2026-07-21,douyin,C1,P1001,1000,50,100,10,500,1,20\n"
        ).encode()
        staging = self.service.import_csv("operations.csv", content)

        self.assertTrue(staging.ready_to_publish)
        self.assertEqual(staging.quality_report.passed_checks, 8)
        self.assertEqual(staging.quality_report.valid_rows, 1)
        loaded = self.repository.get_staging(staging.id)
        self.assertEqual(loaded[1][0].product_id, "P1001")

    def test_invalid_csv_reports_business_and_numeric_failures(self) -> None:
        content = (
            HEADER
            + "2026-07-21,douyin,C1,P1001,10,20,-1,21,500,22,20\n"
            + "2026-07-21,douyin,C1,P1001,10,5,1,2,3,0,4\n"
        ).encode()
        _, report = self.service.parse_and_validate(content)

        self.assertFalse(report.failed_checks == 0)
        failed = {item.name for item in report.checks if not item.passed}
        self.assertEqual(
            failed,
            {
                "运营记录唯一性",
                "数值非负且有限",
                "点击量不超过曝光量",
                "订单量不超过点击量",
                "退款量不超过订单量",
            },
        )

    def test_missing_columns_are_blocked_without_crashing(self) -> None:
        _, report = self.service.parse_and_validate(b"date,platform\n2026-07-21,douyin\n")
        self.assertGreater(report.failed_checks, 0)
        self.assertIn("缺少列", report.checks[0].details[0])


class OperationsMetricsServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = OperationsMetricsService()

    def test_calculates_seven_deterministic_metrics(self) -> None:
        metrics = self.service.calculate(
            [
                record(),
                record(
                    date=date(2026, 7, 22),
                    impressions=1000,
                    clicks=50,
                    spend=100,
                    orders=10,
                    revenue=500,
                    refunds=1,
                    ending_inventory=10,
                ),
            ]
        )
        self.assertEqual(metrics.ctr, 0.05)
        self.assertEqual(metrics.cvr, 0.2)
        self.assertEqual(metrics.cpc, 2.0)
        self.assertEqual(metrics.cpa, 10.0)
        self.assertEqual(metrics.roas, 5.0)
        self.assertEqual(metrics.refund_rate, 0.1)
        self.assertEqual(metrics.inventory_days, 1.0)

    def test_zero_denominators_return_none_with_reason(self) -> None:
        metrics = self.service.calculate(
            [record(impressions=0, clicks=0, spend=0, orders=0, revenue=0, refunds=0)]
        )
        self.assertIsNone(metrics.ctr)
        self.assertIsNone(metrics.roas)
        self.assertIsNone(metrics.inventory_days)
        self.assertIn("roas", metrics.unavailable_reasons)

    @patch.multiple(
        "services.operations_metrics_service.settings",
        OPS_MIN_CTR=0.02,
        OPS_MIN_CVR=0.015,
        OPS_MIN_ROAS=1.5,
        OPS_MAX_REFUND_RATE=0.1,
        OPS_MIN_INVENTORY_DAYS=3,
        OPS_MAX_INVENTORY_DAYS=60,
    )
    def test_detects_threshold_anomalies(self) -> None:
        groups = self.service.group(
            [record(impressions=10000, clicks=50, spend=1000, orders=1, revenue=100, refunds=1, ending_inventory=100)],
            "overall",
        )
        anomalies = self.service.detect_anomalies(groups)
        metrics = {item.metric for item in anomalies}
        self.assertTrue({"ctr", "roas", "refund_rate", "inventory_days"} <= metrics)


class OperationsWorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.repository = OperationsRepository(self.db)
        self.service = OperationsAnalysisService(
            self.repository,
            OperationsMetricsService(),
        )

    def tearDown(self) -> None:
        self.db.connection.close()

    def publish(self, records: list[OperationsRecord]):
        staging = self.repository.create_staging(
            filename="test.csv",
            records=records,
            report=clean_report(len(records)),
        )
        return self.repository.publish(staging.id)

    async def create_approved_task(self):
        release = self.publish(
            [
                record(
                    impressions=10000,
                    clicks=50,
                    spend=1000,
                    orders=1,
                    revenue=100,
                    refunds=1,
                    ending_inventory=100,
                )
            ]
        )
        self.repository.activate(release.id)
        with patch(
            "services.operations_analysis_service.llm_service.complete",
            side_effect=RuntimeError("model offline"),
        ):
            analysis = await self.service.create(
                OperationsAnalysisRequest(release_id=release.id)
            )
        reviewed = self.service.review(
            analysis.id,
            action="approved",
            selected_suggestion_ids=[analysis.suggestions[0].id],
            comment="通过",
        )
        return release, reviewed.created_tasks[0]

    def test_publish_activate_and_rollback(self) -> None:
        first = self.publish([record()])
        second = self.publish([record(ending_inventory=8)])
        self.assertFalse(first.is_active)
        self.assertFalse(second.is_active)
        self.assertIsNone(self.repository.get_release(active=True))

        activated = self.repository.activate(first.id)
        self.assertTrue(activated.is_active)
        active = self.repository.get_release(active=True)
        self.assertEqual(active[0].id, first.id)

    async def test_analysis_rejects_published_but_inactive_version(self) -> None:
        release = self.publish([record()])
        with self.assertRaisesRegex(ValueError, "管理员激活"):
            await self.service.create(
                OperationsAnalysisRequest(release_id=release.id)
            )

    @patch("services.operations_analysis_service.llm_service.complete")
    async def test_model_failure_falls_back_then_review_creates_task(self, complete) -> None:
        complete.side_effect = RuntimeError("model offline")
        release = self.publish(
            [record(impressions=10000, clicks=50, spend=1000, orders=1, revenue=100, refunds=1, ending_inventory=100)]
        )
        self.repository.activate(release.id)
        analysis = await self.service.create(
            OperationsAnalysisRequest(release_id=release.id, group_by="overall")
        )
        self.assertFalse(analysis.model_used)
        self.assertIn("RuntimeError", analysis.model_error)
        self.assertTrue(analysis.suggestions)

        reviewed = self.service.review(
            analysis.id,
            action="approved",
            selected_suggestion_ids=[analysis.suggestions[0].id],
            comment="通过",
        )
        self.assertEqual(reviewed.analysis.status, "approved")
        self.assertEqual(len(reviewed.created_tasks), 1)

        measurement = self.publish(
            [record(impressions=10000, clicks=300, spend=300, orders=20, revenue=2000, refunds=0, ending_inventory=20)]
        )
        self.repository.activate(measurement.id)
        completed = self.service.complete_task(
            reviewed.created_tasks[0].id,
            measurement_release_id=measurement.id,
            result_note="更换素材后复盘",
        )
        self.assertEqual(completed.status, "completed")
        self.assertIsNotNone(completed.result_delta)

    async def test_task_exposes_baseline_and_rejects_same_release_for_review(self) -> None:
        baseline, task = await self.create_approved_task()
        self.assertEqual(task.baseline_release_id, baseline.id)

        with self.assertRaisesRegex(ValueError, "基线数据版本"):
            self.service.complete_task(
                task.id,
                measurement_release_id=baseline.id,
                result_note="错误地重复使用基线",
            )

        unchanged = self.repository.get_task(task.id)
        self.assertEqual(unchanged.status, "todo")
        self.assertIsNone(unchanged.measurement_release_id)

    async def test_task_state_machine_blocks_rollbacks_and_terminal_changes(self) -> None:
        _, task = await self.create_approved_task()
        in_progress = self.repository.update_task_status(task.id, "in_progress")
        self.assertEqual(in_progress.status, "in_progress")

        with self.assertRaisesRegex(ValueError, "不允许从 in_progress"):
            self.repository.update_task_status(task.id, "todo")

        cancelled = self.repository.update_task_status(task.id, "cancelled")
        self.assertEqual(cancelled.status, "cancelled")
        with self.assertRaisesRegex(ValueError, "终态"):
            self.repository.update_task_status(task.id, "in_progress")

    async def test_completion_requires_a_new_active_release(self) -> None:
        _, task = await self.create_approved_task()
        inactive_measurement = self.publish([record(clicks=100, orders=20)])

        with self.assertRaisesRegex(ValueError, "当前人工激活"):
            self.service.complete_task(
                task.id,
                measurement_release_id=inactive_measurement.id,
                result_note="这个版本还没有激活",
            )
        self.assertEqual(self.repository.get_task(task.id).status, "todo")

    async def test_completed_task_cannot_be_completed_twice(self) -> None:
        _, task = await self.create_approved_task()
        measurement = self.publish([record(clicks=100, orders=20)])
        self.repository.activate(measurement.id)
        completed = self.service.complete_task(
            task.id,
            measurement_release_id=measurement.id,
            result_note="首次复盘",
        )
        self.assertEqual(completed.status, "completed")

        with self.assertRaisesRegex(ValueError, "不能再次完成"):
            self.service.complete_task(
                task.id,
                measurement_release_id=measurement.id,
                result_note="重复复盘",
            )

    async def test_reset_is_atomic_when_a_delete_fails(self) -> None:
        _, task = await self.create_approved_task()
        before = {
            table: self.db.connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in (
                "operations_tasks",
                "operations_analyses",
                "operations_releases",
                "operations_staging",
            )
        }
        self.db.connection.execute(
            """
            CREATE TRIGGER fail_operations_release_delete
            BEFORE DELETE ON operations_releases
            BEGIN
                SELECT RAISE(ABORT, 'forced reset failure');
            END
            """
        )

        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.reset_demo_data()

        after = {
            table: self.db.connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in before
        }
        self.assertEqual(after, before)
        self.assertEqual(self.repository.get_task(task.id).status, "todo")

    @patch("services.operations_analysis_service.llm_service.complete")
    async def test_valid_model_json_is_used(self, complete) -> None:
        complete.return_value = (
            '{"summary":"点击率偏低，建议先优化素材。","suggestions":['
            '{"title":"重做首屏","action_type":"creative_optimization",'
            '"priority":"high","reason":"CTR低于阈值","scope_key":"overall"}]}'
        )
        release = self.publish([record()])
        self.repository.activate(release.id)
        analysis = await self.service.create(
            OperationsAnalysisRequest(release_id=release.id)
        )
        self.assertTrue(analysis.model_used)
        self.assertEqual(analysis.suggestions[0].title, "重做首屏")


if __name__ == "__main__":
    unittest.main()
