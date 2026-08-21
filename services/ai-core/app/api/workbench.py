from fastapi import APIRouter, Depends

from app.core.security import admin_access
from app.schemas.workbench import WorkbenchSummary
from services.workbench_service import workbench_service


router = APIRouter(prefix="/api/v1/workbench", tags=["统一工作台"])


@router.get(
    "/summary",
    response_model=WorkbenchSummary,
    dependencies=[Depends(admin_access)],
    summary="获取工作台的跨模块只读摘要",
)
async def get_workbench_summary() -> WorkbenchSummary:
    return workbench_service.build_summary()

