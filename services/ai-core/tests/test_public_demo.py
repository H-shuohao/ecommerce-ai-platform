import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import app.api.public as public_api
from app.schemas.operations import OperationsMetrics
from app.schemas.agents import AgentChatResponse, ToolCallTrace
from app.schemas.public import PublicChatResponse
from config import settings
from database import Database
from main import app
from services.public_demo_service import (
    PublicDemoService,
    PublicDemoQuotaRepository,
    PublicQuotaExceeded,
)
from services.public_operations_service import PublicOperationsService


class PublicQuotaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp_dir.name) / "quota.db")
        self.repository = PublicDemoQuotaRepository(self.db)

    def tearDown(self) -> None:
        self.db.connection.close()
        self.temp_dir.cleanup()

    def test_eleventh_request_is_rejected_until_next_utc_day(self) -> None:
        now = datetime(2026, 8, 12, 8, tzinfo=timezone.utc)
        with (
            patch.object(settings, "PUBLIC_DEMO_DAILY_IP_LIMIT", 10),
            patch.object(settings, "PUBLIC_DEMO_GLOBAL_DAILY_LIMIT", 100),
        ):
            for _ in range(10):
                self.repository.reserve("203.0.113.8", now)
            with self.assertRaises(PublicQuotaExceeded) as context:
                self.repository.reserve("203.0.113.8", now)
            self.assertGreater(context.exception.retry_after_seconds, 0)
            self.repository.reserve("203.0.113.8", now + timedelta(days=1))

    def test_ip_quotas_are_independent_but_global_quota_is_shared(self) -> None:
        now = datetime(2026, 8, 12, 8, tzinfo=timezone.utc)
        with (
            patch.object(settings, "PUBLIC_DEMO_DAILY_IP_LIMIT", 2),
            patch.object(settings, "PUBLIC_DEMO_GLOBAL_DAILY_LIMIT", 3),
        ):
            self.repository.reserve("203.0.113.1", now)
            self.repository.reserve("203.0.113.1", now)
            self.repository.reserve("203.0.113.2", now)
            with self.assertRaises(PublicQuotaExceeded):
                self.repository.reserve("203.0.113.3", now)


class PublicApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_public_response_exposes_only_safe_fields(self) -> None:
        expected = PublicChatResponse(
            answer="库存充足",
            session_id="public-demo",
            tool_names=["search_products", "check_inventory"],
            duration_ms=6800,
        )
        call = AsyncMock(return_value=expected)
        with (
            patch.object(settings, "PUBLIC_DEMO_ENABLED", True),
            patch.object(settings, "PUBLIC_TRUST_PROXY_HEADERS", False),
            patch.object(public_api.public_demo_service, "chat", call),
        ):
            response = self.client.post(
                "/api/v1/public/presales/chat",
                headers={"X-Real-IP": "198.51.100.99"},
                json={"question": "还有库存吗？"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.json()),
            {"answer", "session_id", "tool_names", "duration_ms"},
        )
        self.assertEqual(call.await_args.kwargs["client_ip"], "testclient")

    def test_trusted_proxy_ip_is_used_only_when_explicitly_enabled(self) -> None:
        call = AsyncMock(
            return_value=PublicChatResponse(
                answer="ok", session_id="public-demo", duration_ms=1
            )
        )
        with (
            patch.object(settings, "PUBLIC_DEMO_ENABLED", True),
            patch.object(settings, "PUBLIC_TRUST_PROXY_HEADERS", True),
            patch.object(public_api.public_demo_service, "chat", call),
        ):
            response = self.client.post(
                "/api/v1/public/presales/chat",
                headers={"X-Real-IP": "198.51.100.99"},
                json={"question": "库存"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(call.await_args.kwargs["client_ip"], "198.51.100.99")

    def test_public_demo_can_be_disabled_and_question_is_limited(self) -> None:
        with patch.object(settings, "PUBLIC_DEMO_ENABLED", False):
            response = self.client.get("/api/v1/public/status")
        self.assertEqual(response.status_code, 404)
        with patch.object(settings, "PUBLIC_DEMO_ENABLED", True):
            response = self.client.post(
                "/api/v1/public/presales/chat", json={"question": "x" * 501}
            )
        self.assertEqual(response.status_code, 422)

    def test_quota_error_has_retry_after_header(self) -> None:
        call = AsyncMock(side_effect=PublicQuotaExceeded("今日额度已用完", 3600))
        with (
            patch.object(settings, "PUBLIC_DEMO_ENABLED", True),
            patch.object(public_api.public_demo_service, "chat", call),
        ):
            response = self.client.post(
                "/api/v1/public/presales/chat", json={"question": "库存"}
            )
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "3600")

    def test_public_pages_contain_no_management_controls(self) -> None:
        demo = self.client.get("/demo")
        showcase = self.client.get("/operations-showcase")
        self.assertEqual(demo.status_code, 200)
        self.assertEqual(showcase.status_code, 200)
        self.assertNotIn("X-API-Key", demo.text)
        for control in ('type="file"', "RESET_OPERATIONS_DEMO", "发布版本", "批准分析"):
            self.assertNotIn(control, showcase.text)


class PublicDemoServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_arguments_and_results_are_not_returned(self) -> None:
        service = PublicDemoService()
        response = AgentChatResponse(
            answer="P1001 库存充足",
            rag_used=False,
            tool_calls=[
                ToolCallTrace(
                    tool="check_inventory",
                    arguments={"product_id": "P1001", "internal": "secret"},
                    result={"quantity": 36, "supplier": "private"},
                )
            ],
        )
        with (
            patch.object(service.quota_repository, "reserve"),
            patch("services.public_demo_service.presales_agent_service.run", AsyncMock(return_value=response)),
            patch("services.public_demo_service.conversation_repository.ensure_session"),
            patch("services.public_demo_service.conversation_repository.get_recent_messages", return_value=[]),
            patch("services.public_demo_service.conversation_repository.get_current_product_id", return_value=None),
            patch("services.public_demo_service.conversation_repository.set_current_product_id"),
            patch("services.public_demo_service.conversation_repository.append_exchange"),
            patch("services.public_demo_service.agent_run_repository.record"),
        ):
            result = await service.chat(
                question="P1001 有货吗", supplied_session_id=None, client_ip="203.0.113.2"
            )
        payload = result.model_dump()
        self.assertEqual(payload["tool_names"], ["check_inventory"])
        self.assertNotIn("tool_calls", payload)
        self.assertNotIn("arguments", payload)
        self.assertNotIn("result", payload)

    async def test_model_failure_returns_safe_fallback(self) -> None:
        service = PublicDemoService()
        with (
            patch.object(service.quota_repository, "reserve"),
            patch("services.public_demo_service.presales_agent_service.run", AsyncMock(side_effect=RuntimeError("secret token"))),
            patch("services.public_demo_service.conversation_repository.ensure_session"),
            patch("services.public_demo_service.conversation_repository.get_recent_messages", return_value=[]),
            patch("services.public_demo_service.conversation_repository.get_current_product_id", return_value=None),
            patch("services.public_demo_service.conversation_repository.append_exchange"),
            patch("services.public_demo_service.agent_run_repository.record"),
        ):
            result = await service.chat(
                question="推荐商品", supplied_session_id=None, client_ip="203.0.113.2"
            )
        self.assertEqual(result.answer, service.fallback_answer)
        self.assertNotIn("secret", result.answer)
        self.assertEqual(result.tool_names, [])

    async def test_busy_concurrency_does_not_consume_daily_quota(self) -> None:
        service = PublicDemoService()
        acquired = 0
        while service._concurrency.acquire(blocking=False):
            acquired += 1
        self.assertGreater(acquired, 0)
        try:
            with patch.object(service.quota_repository, "reserve") as reserve:
                with self.assertRaises(PublicQuotaExceeded):
                    await service.chat(
                        question="库存", supplied_session_id=None, client_ip="203.0.113.2"
                    )
                reserve.assert_not_called()
        finally:
            for _ in range(acquired):
                service._concurrency.release()


class PublicOperationsTests(unittest.TestCase):
    def test_summary_uses_analysis_from_current_active_release_only(self) -> None:
        metrics = OperationsMetrics(
            impressions=1000,
            clicks=100,
            spend=200,
            orders=10,
            revenue=600,
            refunds=1,
            latest_inventory=30,
            active_days=1,
            ctr=0.1,
            cvr=0.1,
            cpc=2,
            cpa=20,
            roas=3,
            refund_rate=0.1,
            inventory_days=3,
        )
        active_release = SimpleNamespace(id="active", quality_score=100, row_count=4)
        old = SimpleNamespace(
            release_id="old", status="approved", metrics=metrics,
            anomalies=[], suggestions=[], summary="historical",
        )
        current = SimpleNamespace(
            release_id="active", status="pending", metrics=metrics,
            anomalies=[], suggestions=[], summary="current",
        )
        with (
            patch("services.public_operations_service.operations_repository.get_release", return_value=(active_release, [])),
            patch("services.public_operations_service.operations_repository.list_analyses", return_value=[old, current]),
            patch("services.public_operations_service.operations_repository.list_tasks", return_value=[]),
        ):
            result = PublicOperationsService().get_summary()
        payload = result.model_dump()
        self.assertTrue(result.available)
        self.assertEqual(result.summary, "current")
        for forbidden in ("release_id", "analysis_id", "model_error", "review_comment"):
            self.assertNotIn(forbidden, payload)


if __name__ == "__main__":
    unittest.main()
