from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, RedirectResponse


router = APIRouter(include_in_schema=False)
WEB_ROOT = Path(__file__).resolve().parents[2] / "web"


@router.get("/demo", response_class=FileResponse)
async def agent_demo() -> FileResponse:
    return FileResponse(WEB_ROOT / "index.html")


@router.get("/operations", response_class=RedirectResponse)
async def operations_dashboard() -> RedirectResponse:
    return RedirectResponse("/workbench/analytics")


@router.get("/operations-showcase", response_class=FileResponse)
async def public_operations_showcase() -> FileResponse:
    return FileResponse(WEB_ROOT / "operations-showcase.html")


@router.get("/editorial", response_class=RedirectResponse)
async def editorial_workspace() -> RedirectResponse:
    return RedirectResponse("/workbench/analytics/content")


@router.get("/workbench", response_class=FileResponse)
@router.get("/workbench/{path:path}", response_class=FileResponse)
async def workbench_app(path: str = "") -> FileResponse:
    del path
    index_file = WEB_ROOT / "workbench-dist" / "index.html"
    if not index_file.is_file():
        raise HTTPException(
            status_code=503,
            detail="工作台前端尚未构建，请先在 frontend 目录运行 npm run build",
        )
    return FileResponse(index_file)
