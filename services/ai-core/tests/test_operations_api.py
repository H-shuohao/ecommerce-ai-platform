import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from database import database
from main import app


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "samples" / "operations-demo.csv"


class OperationsApiTests(unittest.TestCase):
    _OPERATIONS_TABLES = (
        "operations_staging",
        "operations_releases",
        "operations_analyses",
        "operations_tasks",
    )

    def setUp(self) -> None:
        self.client = TestClient(app)
        self._operations_snapshot = self._snapshot_operations_data()
        self._clear_operations_data()

    def tearDown(self) -> None:
        self._clear_operations_data()
        self._restore_operations_data(self._operations_snapshot)

    @classmethod
    def _snapshot_operations_data(cls) -> dict[str, list[dict]]:
        """Preserve local demo data so API tests never destroy a manual walkthrough."""
        with database.lock:
            return {
                table: [
                    dict(row)
                    for row in database.connection.execute(
                        f"SELECT * FROM {table}"
                    ).fetchall()
                ]
                for table in cls._OPERATIONS_TABLES
            }

    @classmethod
    def _restore_operations_data(cls, snapshot: dict[str, list[dict]]) -> None:
        with database.lock, database.connection:
            for table in cls._OPERATIONS_TABLES:
                for row in snapshot[table]:
                    columns = list(row)
                    placeholders = ", ".join("?" for _ in columns)
                    database.connection.execute(
                        f"INSERT INTO {table} ({', '.join(columns)}) "
                        f"VALUES ({placeholders})",
                        tuple(row[column] for column in columns),
                    )

    @staticmethod
    def _clear_operations_data() -> None:
        with database.lock, database.connection:
            database.connection.execute("DELETE FROM operations_tasks")
            database.connection.execute("DELETE FROM operations_analyses")
            database.connection.execute("DELETE FROM operations_releases")
            database.connection.execute("DELETE FROM operations_staging")

    def test_operations_dashboard_is_available(self) -> None:
        response = self.client.get("/operations", follow_redirects=False)
        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], "/workbench/analytics")

        script = self.client.get("/static/operations.js?v=20260812-2")
        self.assertEqual(script.status_code, 200)
        self.assertIn('todo: "待处理"', script.text)
        self.assertIn("RESET_OPERATIONS_DEMO", script.text)
        self.assertIn("baseline_release_id", script.text)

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
        task = tasks.json()[0]
        self.assertEqual(task["baseline_release_id"], published.json()["id"])

        baseline_completion = self.client.post(
            f"/api/v1/agents/operations/tasks/{task['id']}/complete",
            json={
                "measurement_release_id": published.json()["id"],
                "result_note": "错误地重复使用基线",
            },
        )
        self.assertEqual(baseline_completion.status_code, 409)
        self.assertIn("基线数据版本", baseline_completion.json()["detail"])

        empty_note = self.client.post(
            f"/api/v1/agents/operations/tasks/{task['id']}/complete",
            json={
                "measurement_release_id": published.json()["id"],
                "result_note": "",
            },
        )
        self.assertEqual(empty_note.status_code, 422)

    @patch("services.operations_analysis_service.llm_service.complete")
    def test_admin_reset_deletes_only_operations_runtime_data(self, complete) -> None:
        complete.side_effect = RuntimeError("use fallback")
        preserved_run_id = "operations-reset-preserved-run"
        with database.lock, database.connection:
            database.connection.execute(
                """
                INSERT INTO agent_runs (
                    id, agent_name, question, status, rag_used,
                    duration_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    preserved_run_id,
                    "reset-test",
                    "other module data",
                    "success",
                    0,
                    1,
                    "2026-08-12T00:00:00+00:00",
                ),
            )
        try:
            with SAMPLE.open("rb") as file:
                imported = self.client.post(
                    "/api/v1/data-platform/staging/operations/import",
                    files={"file": ("operations.csv", file, "text/csv")},
                ).json()
            published = self.client.post(
                "/api/v1/data-platform/releases/operations",
                json={"staging_id": imported["id"]},
            ).json()
            self.client.post(
                f"/api/v1/data-platform/releases/operations/{published['id']}/activate"
            )
            analysis = self.client.post(
                "/api/v1/agents/operations/analyses",
                json={"group_by": "overall"},
            ).json()
            self.client.post(
                f"/api/v1/agents/operations/analyses/{analysis['id']}/review",
                json={
                    "action": "approved",
                    "selected_suggestion_ids": [analysis["suggestions"][0]["id"]],
                    "comment": "创建待清理任务",
                },
            )

            reset = self.client.post(
                "/api/v1/agents/operations/demo/reset",
                json={"confirmation": "RESET_OPERATIONS_DEMO"},
            )
            self.assertEqual(reset.status_code, 200)
            self.assertEqual(
                reset.json(),
                {
                    "deleted_staging": 1,
                    "deleted_releases": 1,
                    "deleted_analyses": 1,
                    "deleted_tasks": 1,
                },
            )
            remaining = database.connection.execute(
                "SELECT COUNT(*) FROM agent_runs WHERE id = ?",
                (preserved_run_id,),
            ).fetchone()[0]
            self.assertEqual(remaining, 1)
        finally:
            with database.lock, database.connection:
                database.connection.execute(
                    "DELETE FROM agent_runs WHERE id = ?",
                    (preserved_run_id,),
                )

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
        for headers in (viewer, service):
            self.assertEqual(
                self.client.post(
                    "/api/v1/agents/operations/demo/reset",
                    headers=headers,
                    json={"confirmation": "RESET_OPERATIONS_DEMO"},
                ).status_code,
                403,
            )
        self.assertEqual(
            self.client.post(
                "/api/v1/agents/operations/demo/reset",
                headers=admin,
                json={"confirmation": "wrong"},
            ).status_code,
            422,
        )
        reset = self.client.post(
            "/api/v1/agents/operations/demo/reset",
            headers=admin,
            json={"confirmation": "RESET_OPERATIONS_DEMO"},
        )
        self.assertEqual(reset.status_code, 200)


if __name__ == "__main__":
    unittest.main()
