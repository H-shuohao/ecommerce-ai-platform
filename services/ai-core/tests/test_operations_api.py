import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from database import database
from main import app


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "samples" / "operations-demo.csv"


class OperationsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)
        self._clear_operations_data()

    def tearDown(self) -> None:
        self._clear_operations_data()

    @staticmethod
    def _clear_operations_data() -> None:
        with database.lock, database.connection:
            database.connection.execute("DELETE FROM operations_tasks")
            database.connection.execute("DELETE FROM operations_analyses")
            database.connection.execute("DELETE FROM operations_releases")
            database.connection.execute("DELETE FROM operations_staging")

    def test_operations_dashboard_is_available(self) -> None:
        response = self.client.get("/operations")
        self.assertEqual(response.status_code, 200)
        self.assertIn("运营分析台", response.text)

    @patch("services.operations_analysis_service.llm_service.complete")
    def test_csv_to_analysis_review_and_task_api_flow(self, complete) -> None:
        complete.side_effect = RuntimeError("use fallback")
        with SAMPLE.open("rb") as file:
            imported = self.client.post(
                "/api/v1/data-platform/staging/operations/import",
                files={"file": ("operations.csv", file, "text/csv")},
            )
        self.assertEqual(imported.status_code, 201)
        self.assertTrue(imported.json()["ready_to_publish"])

        published = self.client.post(
            "/api/v1/data-platform/releases/operations",
            json={"staging_id": imported.json()["id"]},
        )
        self.assertEqual(published.status_code, 200)
        self.assertFalse(published.json()["is_active"])

        activated = self.client.post(
            f"/api/v1/data-platform/releases/operations/{published.json()['id']}/activate"
        )
        self.assertEqual(activated.status_code, 200)
        self.assertTrue(activated.json()["is_active"])

        analyzed = self.client.post(
            "/api/v1/agents/operations/analyses",
            json={"group_by": "campaign"},
        )
        self.assertEqual(analyzed.status_code, 200)
        body = analyzed.json()
        self.assertFalse(body["model_used"])
        self.assertGreater(len(body["anomalies"]), 0)

        suggestion_id = body["suggestions"][0]["id"]
        reviewed = self.client.post(
            f"/api/v1/agents/operations/analyses/{body['id']}/review",
            json={
                "action": "approved",
                "selected_suggestion_ids": [suggestion_id],
                "comment": "测试通过",
            },
        )
        self.assertEqual(reviewed.status_code, 200)
        self.assertEqual(len(reviewed.json()["created_tasks"]), 1)
        tasks = self.client.get("/api/v1/agents/operations/tasks")
        self.assertEqual(tasks.status_code, 200)
        self.assertEqual(len(tasks.json()), 1)

    @patch.multiple(
        "app.core.security.settings",
        API_AUTH_ENABLED=True,
        API_VIEWER_KEY="viewer-test-key",
        API_SERVICE_KEY="service-test-key",
        API_ADMIN_KEY="admin-test-key",
    )
    def test_operations_role_boundaries(self) -> None:
        viewer = {"X-API-Key": "viewer-test-key"}
        service = {"X-API-Key": "service-test-key"}
        admin = {"X-API-Key": "admin-test-key"}

        self.assertEqual(
            self.client.get("/api/v1/agents/operations/tasks", headers=viewer).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/agents/operations/analyses",
                headers=viewer,
                json={},
            ).status_code,
            403,
        )
        self.assertNotEqual(
            self.client.post(
                "/api/v1/agents/operations/analyses",
                headers=service,
                json={},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/data-platform/releases/operations",
                headers=service,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                "/api/v1/data-platform/releases/operations",
                headers=admin,
            ).status_code,
            200,
        )


if __name__ == "__main__":
    unittest.main()
