import uvicorn
import os
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from app.api.agents import router as agents_router
from app.api.auth import router as auth_router
from app.api.backoffice import router as backoffice_router
from app.api.commerce import router as commerce_router
from app.api.content_agents import router as content_agents_router
from app.api.debug import router as debug_router
from app.api.data_platform import router as data_platform_router
from app.api.evaluations import router as evaluations_router
from app.api.editorial import router as editorial_router
from app.api.health import router as health_router
from app.api.live_clips import router as live_clips_router
from app.api.media_assets import router as media_assets_router
from app.api.metrics import router as metrics_router
from app.api.operations_agents import router as operations_agents_router
from app.api.public import router as public_router
from app.api.rtc import router as rtc_router
from app.api.self_check import router as self_check_router
from app.api.tools import router as tools_router
from app.api.web import router as web_router
from app.api.workbench import router as workbench_router
from config import settings
from pathlib import Path
from app.mcp.server import commerce_mcp
from app.core.security import (
    Role,
    admin_access,
    analysis_access,
    data_asset_access,
    resolve_principal,
    service_access,
    viewer_access,
)
from app.core.observability import (
    configure_logging,
    http_exception_handler,
    observe_request,
    unexpected_exception_handler,
    validation_exception_handler,
)
from app.core.rate_limiting import enforce_rate_limit
from fastapi.exceptions import RequestValidationError
from services.content_job_service import content_job_service
from services.live_clip_job_service import live_clip_job_service
from services.editorial_pipeline_service import (
    editorial_pipeline_service,
    editorial_scheduler,
)
from services.deployment_config_service import validate_deployment_config
from services.self_check_service import self_check_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.APP_ENV == "production":
        deployment_check = validate_deployment_config(os.environ, production=True)
        if not deployment_check.passed:
            # Validation messages contain variable names only, never values.
            raise RuntimeError(
                "生产配置检查失败: " + "; ".join(deployment_check.errors)
            )
    content_job_service.recover_incomplete()
    live_clip_job_service.recover_incomplete()
    editorial_pipeline_service.recover_incomplete()
    editorial_scheduler.start()
    self_check_scheduler.start()
    try:
        async with commerce_mcp.session_manager.run():
            yield
    finally:
        await self_check_scheduler.shutdown()
        await editorial_scheduler.shutdown()
        await editorial_pipeline_service.shutdown()
        await live_clip_job_service.shutdown()
        await content_job_service.shutdown()

OPENAPI_TAGS = [
    {"name": "系统", "description": "服务状态与调试入口。"},
    {"name": "AI 调试", "description": "单独测试 RAG 检索和大模型回答。"},
    {"name": "RTC", "description": "前端场景、语音任务代理和 RTC 回调。"},
    {"name": "电商数据", "description": "模拟商品、库存和订单查询。"},
    {"name": "Agent 工具", "description": "Agent 可发现和调用的业务工具。"},
    {"name": "业务 Agent", "description": "面向电商业务的 Agent 执行入口。"},
    {"name": "内容运营 Agent", "description": "内容生成与运营分析闭环。"},
    {"name": "热点内容工作台", "description": "AI 热点采集、证据蒸馏、图文审核、头条发布包与效果回流。"},
]

app = FastAPI(
    title="小懒 AI 项目助手调试 API",
    description=(
        "用于分别验证知识库检索、LLM 回答和 RTC 语音链路。"
        "建议先测试 /debug/rag，再测试 /debug/chat/json，最后测试 RTC。"
    ),
    version="1.0.0",
    docs_url="/docs" if settings.API_DOCS_ENABLED else None,
    redoc_url="/redoc" if settings.API_DOCS_ENABLED else None,
    openapi_url="/openapi.json" if settings.API_DOCS_ENABLED else None,
    openapi_tags=OPENAPI_TAGS,
    lifespan=lifespan,
)
configure_logging()
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, unexpected_exception_handler)


@app.middleware("http")
async def protect_mcp_endpoint(request: Request, call_next):
    if request.url.path.startswith("/mcp") and settings.API_AUTH_ENABLED:
        try:
            principal = resolve_principal(request.headers.get("X-API-Key"))
        except HTTPException as error:
            return JSONResponse(
                status_code=error.status_code,
                content={"detail": error.detail},
                headers=error.headers,
            )
        if principal.role not in {Role.SERVICE, Role.ADMIN, Role.SYSTEM_ADMIN}:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "当前身份没有访问 MCP 的权限"},
            )
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.middleware("http")(enforce_rate_limit)
app.middleware("http")(observe_request)

app.include_router(health_router)
app.include_router(public_router)
app.include_router(auth_router)
app.include_router(backoffice_router)
app.include_router(self_check_router)
app.include_router(debug_router, dependencies=[Depends(service_access)])
app.include_router(rtc_router, dependencies=[Depends(service_access)])
app.include_router(commerce_router, dependencies=[Depends(viewer_access)])
app.include_router(tools_router, dependencies=[Depends(viewer_access)])
app.include_router(agents_router, dependencies=[Depends(service_access)])
app.include_router(content_agents_router, dependencies=[Depends(service_access)])
app.include_router(operations_agents_router, dependencies=[Depends(analysis_access)])
app.include_router(editorial_router, dependencies=[Depends(analysis_access)])
app.include_router(evaluations_router, dependencies=[Depends(admin_access)])
app.include_router(data_platform_router, dependencies=[Depends(data_asset_access)])
app.include_router(media_assets_router, dependencies=[Depends(data_asset_access)])
app.include_router(live_clips_router, dependencies=[Depends(service_access)])
app.include_router(metrics_router)
app.include_router(workbench_router)
app.include_router(web_router)
app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).resolve().parent / "web" / "static"),
    name="static",
)
app.mount(
    "/workbench-assets",
    StaticFiles(
        directory=Path(__file__).resolve().parent / "web" / "workbench-dist",
        check_dir=False,
    ),
    name="workbench-assets",
)
app.mount("/mcp", commerce_mcp.streamable_http_app(), name="commerce-mcp")


if __name__ == "__main__":
    print("Server running at http://127.0.0.1:8000")
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000,
    )
