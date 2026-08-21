from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.security import Principal, system_admin_access
from app.schemas.self_check import SelfCheckReport, SelfCheckRunRequest
from services.self_check_service import self_check_service


router=APIRouter(prefix="/api/v1/system/self-check", tags=["项目自检"])


@router.post("/runs", response_model=SelfCheckReport)
async def run_self_check(body: SelfCheckRunRequest = SelfCheckRunRequest(), _: Principal=Depends(system_admin_access)) -> SelfCheckReport:
    return self_check_service.run_runtime()


@router.get("/reports", response_model=list[SelfCheckReport])
async def list_self_check_reports(mode: str | None=None, limit: int=Query(default=20,ge=1,le=100), _: Principal=Depends(system_admin_access)) -> list[SelfCheckReport]:
    return self_check_service.list_reports(mode=mode,limit=limit)


@router.get("/reports/{report_id}", response_model=SelfCheckReport)
async def get_self_check_report(report_id: str, _: Principal=Depends(system_admin_access)) -> SelfCheckReport:
    report=self_check_service.get_report(report_id)
    if report is None: raise HTTPException(status_code=404,detail="自检报告不存在")
    return report
