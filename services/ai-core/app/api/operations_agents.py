from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.security import analysis_execute_access, business_review_access, viewer_access
from app.schemas.operations import (
    OperationsAnalysis,
    OperationsAnalysisRequest,
    OperationsDemoResetRequest,
    OperationsDemoResetResponse,
    OperationsReviewRequest,
    OperationsReviewResponse,
    OperationsTask,
    OperationsTaskCompleteRequest,
    OperationsTaskUpdate,
)
from services.operations_analysis_service import operations_analysis_service
from services.operations_repository import operations_repository


router = APIRouter(prefix="/api/v1/agents/operations", tags=["内容运营 Agent"])


@router.post(
    "/demo/reset",
    response_model=OperationsDemoResetResponse,
    summary="清空运营闭环演示数据",
    dependencies=[Depends(business_review_access)],
)
async def reset_operations_demo(
    request: OperationsDemoResetRequest,
) -> OperationsDemoResetResponse:
    del request
    return OperationsDemoResetResponse(**operations_repository.reset_demo_data())


@router.post(
    "/analyses",
    response_model=OperationsAnalysis,
    summary="运行确定性指标与Agent运营分析",
    dependencies=[Depends(analysis_execute_access)],
)
async def create_operations_analysis(
    request: OperationsAnalysisRequest,
) -> OperationsAnalysis:
    try:
        return await operations_analysis_service.create(request)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error.args[0])) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get(
    "/analyses",
    response_model=list[OperationsAnalysis],
    summary="查询运营分析历史",
    dependencies=[Depends(viewer_access)],
)
async def list_operations_analyses(
    limit: int = Query(default=50, ge=1, le=100),
) -> list[OperationsAnalysis]:
    return operations_repository.list_analyses(limit)


@router.get(
    "/analyses/{analysis_id}",
    response_model=OperationsAnalysis,
    summary="查询运营分析详情",
    dependencies=[Depends(viewer_access)],
)
async def get_operations_analysis(analysis_id: str) -> OperationsAnalysis:
    analysis = operations_repository.get_analysis(analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="运营分析报告不存在")
    return analysis


@router.post(
    "/analyses/{analysis_id}/review",
    response_model=OperationsReviewResponse,
    summary="人工审核运营建议并创建行动任务",
    dependencies=[Depends(business_review_access)],
)
async def review_operations_analysis(
    analysis_id: str,
    request: OperationsReviewRequest,
) -> OperationsReviewResponse:
    try:
        return operations_analysis_service.review(
            analysis_id,
            action=request.action,
            selected_suggestion_ids=request.selected_suggestion_ids,
            comment=request.comment,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error.args[0])) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get(
    "/tasks",
    response_model=list[OperationsTask],
    summary="查询运营行动任务",
    dependencies=[Depends(viewer_access)],
)
async def list_operations_tasks(
    task_status: str | None = Query(
        default=None,
        alias="status",
        pattern="^(todo|in_progress|completed|cancelled)$",
    ),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[OperationsTask]:
    return operations_repository.list_tasks(task_status, limit)


@router.patch(
    "/tasks/{task_id}",
    response_model=OperationsTask,
    summary="更新运营任务状态",
    dependencies=[Depends(business_review_access)],
)
async def update_operations_task(
    task_id: str,
    request: OperationsTaskUpdate,
) -> OperationsTask:
    existing = operations_repository.get_task(task_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="运营任务不存在")
    try:
        updated = operations_repository.update_task_status(task_id, request.status)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if updated is None:
        raise HTTPException(status_code=409, detail="任务状态不允许修改")
    return updated


@router.post(
    "/tasks/{task_id}/complete",
    response_model=OperationsTask,
    summary="完成任务并对比新数据版本效果",
    dependencies=[Depends(business_review_access)],
)
async def complete_operations_task(
    task_id: str,
    request: OperationsTaskCompleteRequest,
) -> OperationsTask:
    try:
        return operations_analysis_service.complete_task(
            task_id,
            measurement_release_id=request.measurement_release_id,
            result_note=request.result_note,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error.args[0])) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
