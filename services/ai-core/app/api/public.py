from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.schemas.public import (
    PublicChatRequest,
    PublicChatResponse,
    PublicOperationsSummary,
    PublicStatus,
)
from config import settings
from services.public_demo_service import (
    PublicQuotaExceeded,
    PublicSessionError,
    public_demo_service,
)
from services.public_operations_service import public_operations_service


router = APIRouter(prefix="/api/v1/public", tags=["公开求职 Demo"])


def _ensure_enabled() -> None:
    if not settings.PUBLIC_DEMO_ENABLED:
        raise HTTPException(status_code=404, detail="公共体验未启用")


def _client_ip(request: Request) -> str:
    if settings.PUBLIC_TRUST_PROXY_HEADERS:
        # Production Nginx always overwrites this header with $remote_addr.
        forwarded = request.headers.get("X-Real-IP", "").strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


@router.post("/presales/chat", response_model=PublicChatResponse)
async def public_presales_chat(
    payload: PublicChatRequest,
    request: Request,
) -> PublicChatResponse | JSONResponse:
    _ensure_enabled()
    try:
        return await public_demo_service.chat(
            question=payload.question.strip(),
            supplied_session_id=payload.session_id,
            client_ip=_client_ip(request),
        )
    except PublicQuotaExceeded as error:
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "detail": str(error),
                "retry_after_seconds": error.retry_after_seconds,
            },
            headers={"Retry-After": str(error.retry_after_seconds)},
        )
    except PublicSessionError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/operations/summary", response_model=PublicOperationsSummary)
async def public_operations_summary() -> PublicOperationsSummary:
    _ensure_enabled()
    return public_operations_service.get_summary()


@router.get("/status", response_model=PublicStatus)
async def public_status() -> PublicStatus:
    _ensure_enabled()
    return PublicStatus(demo_enabled=True)
