import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from app.schemas.public import PublicChatResponse
from config import settings
from database import Database, database
from services.agent_run_repository import agent_run_repository
from services.conversation_repository import conversation_repository
from services.presales_agent_service import presales_agent_service


class PublicQuotaExceeded(Exception):
    def __init__(self, message: str, retry_after_seconds: int) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class PublicSessionError(Exception):
    pass


class PublicDemoQuotaRepository:
    def __init__(self, db: Database = database) -> None:
        self.db = db

    @staticmethod
    def _retry_after(now: datetime) -> int:
        tomorrow = (now + timedelta(days=1)).date()
        reset_at = datetime.combine(tomorrow, datetime.min.time(), tzinfo=timezone.utc)
        return max(1, int((reset_at - now).total_seconds()))

    def reserve(self, client_ip: str, now: datetime | None = None) -> None:
        current = now or datetime.now(timezone.utc)
        usage_day = current.date().isoformat()
        with self.db.lock, self.db.connection:
            # Keep only a short audit window so the public quota ledger cannot
            # grow forever on a small portfolio server.
            retention_day = (current - timedelta(days=7)).date().isoformat()
            self.db.connection.execute(
                "DELETE FROM public_demo_usage WHERE usage_day < ?",
                (retention_day,),
            )
            per_ip = self.db.connection.execute(
                "SELECT COUNT(*) AS total FROM public_demo_usage WHERE usage_day = ? AND client_ip = ?",
                (usage_day, client_ip),
            ).fetchone()["total"]
            global_total = self.db.connection.execute(
                "SELECT COUNT(*) AS total FROM public_demo_usage WHERE usage_day = ?",
                (usage_day,),
            ).fetchone()["total"]
            retry_after = self._retry_after(current)
            if per_ip >= settings.PUBLIC_DEMO_DAILY_IP_LIMIT:
                raise PublicQuotaExceeded("今日体验次数已用完，请明天再试", retry_after)
            if global_total >= settings.PUBLIC_DEMO_GLOBAL_DAILY_LIMIT:
                raise PublicQuotaExceeded("今日公共体验总额度已用完，请明天再试", retry_after)
            self.db.connection.execute(
                "INSERT INTO public_demo_usage (usage_day, client_ip, created_at) VALUES (?, ?, ?)",
                (usage_day, client_ip, current.isoformat()),
            )


class PublicDemoService:
    fallback_answer = "AI 导购暂时繁忙，请稍后再试。你也可以先体验只读运营分析看板。"

    def __init__(self) -> None:
        self.quota_repository = PublicDemoQuotaRepository()
        self._concurrency = threading.BoundedSemaphore(
            settings.PUBLIC_DEMO_MAX_CONCURRENCY
        )

    @staticmethod
    def _new_session_id() -> str:
        return f"public-{uuid.uuid4()}"

    def _resolve_session(self, supplied_id: str | None) -> str:
        if supplied_id is None:
            return self._new_session_id()
        if not supplied_id.startswith("public-"):
            raise PublicSessionError("公共体验会话编号无效，请新建对话")
        session = conversation_repository.get_session(supplied_id)
        if session is None:
            raise PublicSessionError("公共体验会话不存在或已失效，请新建对话")
        created_at = datetime.fromisoformat(session.created_at)
        if datetime.now(timezone.utc) - created_at > timedelta(
            hours=settings.PUBLIC_DEMO_SESSION_TTL_HOURS
        ):
            raise PublicSessionError("本次公共会话已超过24小时，请新建对话")
        if len(session.messages) >= settings.PUBLIC_DEMO_MAX_SESSION_MESSAGES:
            raise PublicSessionError("本次公共会话已达到10轮上限，请新建对话")
        return supplied_id

    async def chat(
        self,
        *,
        question: str,
        supplied_session_id: str | None,
        client_ip: str,
    ) -> PublicChatResponse:
        session_id = self._resolve_session(supplied_session_id)
        if not self._concurrency.acquire(blocking=False):
            raise PublicQuotaExceeded("当前体验人数较多，请稍后再试", 5)
        started_at = time.perf_counter()
        try:
            self.quota_repository.reserve(client_ip)
            conversation_repository.ensure_session(session_id)
            history = conversation_repository.get_recent_messages(session_id, limit=6)
            current_product_id = conversation_repository.get_current_product_id(session_id)
            try:
                response = await presales_agent_service.run(
                    question,
                    history=history,
                    current_product_id=current_product_id,
                )
                answer = response.answer
                tool_names = list(dict.fromkeys(call.tool for call in response.tool_calls))
                duration_ms = max(1, int((time.perf_counter() - started_at) * 1000))
                agent_run_repository.record(
                    question=question,
                    status="success",
                    duration_ms=duration_ms,
                    answer=answer,
                    rag_used=response.rag_used,
                    tool_calls=[call.model_dump() for call in response.tool_calls],
                )
                selected_ids = [
                    str(call.arguments["product_id"]).strip().upper()
                    for call in response.tool_calls
                    if call.arguments.get("product_id")
                ]
                if selected_ids:
                    conversation_repository.set_current_product_id(
                        session_id, selected_ids[-1]
                    )
            except Exception as error:
                duration_ms = max(1, int((time.perf_counter() - started_at) * 1000))
                agent_run_repository.record(
                    question=question,
                    status="failed",
                    duration_ms=duration_ms,
                    error=type(error).__name__,
                )
                answer = self.fallback_answer
                tool_names = []
            conversation_repository.append_exchange(session_id, question, answer)
            return PublicChatResponse(
                answer=answer,
                session_id=session_id,
                tool_names=tool_names,
                duration_ms=duration_ms,
            )
        finally:
            self._concurrency.release()


public_demo_service = PublicDemoService()
