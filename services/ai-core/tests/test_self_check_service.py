import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from database import Database
from services.self_check_service import SelfCheckService


class SelfCheckServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "self-check.db")
        self.service = SelfCheckService(self.db)

    def tearDown(self):
        self.db.connection.close()
        self.temp.cleanup()

    def test_single_warning_does_not_prevent_complete_report(self):
        report = self.service.run_runtime()
        self.assertGreaterEqual(len(report.checks), 9)
        self.assertEqual(report.summary.passed + report.summary.warnings + report.summary.failed + report.summary.skipped, len(report.checks))
        self.assertIsNotNone(next(item for item in report.checks if item.id == "database.integrity"))
        self.assertEqual(self.service.get_report(report.id).id, report.id)

    def test_keeps_only_latest_twenty_reports_per_mode(self):
        for _ in range(22):
            self.service.run_runtime()
        self.assertEqual(len(self.service.list_reports(mode="runtime", limit=100)), 20)

    def test_failed_dependency_does_not_abort_remaining_checks(self):
        with patch.object(self.service, "_job_check", side_effect=RuntimeError("jobs unavailable")):
            report = self.service.run_runtime()
        failed = next(item for item in report.checks if item.id == "jobs.stale")
        self.assertEqual(failed.status, "failed")
        self.assertIsNotNone(next(item for item in report.checks if item.id == "frontend.bundle"))


if __name__ == "__main__":
    unittest.main()
