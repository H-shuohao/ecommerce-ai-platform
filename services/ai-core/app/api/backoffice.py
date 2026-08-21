from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.security import (
    Principal,
    business_write_access,
    customer_service_access,
    system_admin_access,
    viewer_access,
)
from app.schemas.backoffice import (
    BackofficeOrder,
    BackofficeProduct,
    BusinessAuditLog,
    InventoryAdjustmentRequest,
    InventoryBalance,
    InventoryMovement,
    OrderTransitionRequest,
    ProductUpdateRequest,
)
from services.business_repository import BusinessConflictError, business_repository
from services.commerce_service import commerce_service


router = APIRouter(prefix="/api/v1/backoffice", tags=["B端经营管理"])


def request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None) or request.headers.get("X-Request-ID")


@router.get("/products", response_model=list[BackofficeProduct])
async def list_products(
    keyword: str | None = None,
    status: Literal["draft", "active", "inactive"] | None = None,
    category: str | None = None,
    _: Principal = Depends(viewer_access),
) -> list[BackofficeProduct]:
    return business_repository.list_products(keyword=keyword, status=status, category=category)


@router.patch("/products/{product_id}", response_model=BackofficeProduct)
async def update_product(
    product_id: str,
    body: ProductUpdateRequest,
    request: Request,
    principal: Principal = Depends(business_write_access),
) -> BackofficeProduct:
    try:
        result = business_repository.update_product(
            product_id,
            expected_version=body.expected_version,
            price=body.price,
            status=body.status,
            reason=body.reason,
            actor=principal.name,
            actor_role=principal.role.value,
            request_id=request_id(request),
        )
        commerce_service.refresh_from_repository()
        return result
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except BusinessConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/inventory", response_model=list[InventoryBalance])
async def list_inventory(
    low_stock: bool | None = None,
    _: Principal = Depends(viewer_access),
) -> list[InventoryBalance]:
    return business_repository.list_inventory(low_stock=low_stock)


@router.post("/inventory/{product_id}/adjustments", response_model=InventoryBalance)
async def adjust_inventory(
    product_id: str,
    body: InventoryAdjustmentRequest,
    request: Request,
    principal: Principal = Depends(business_write_access),
) -> InventoryBalance:
    try:
        result = business_repository.adjust_inventory(
            product_id,
            delta=body.delta,
            expected_version=body.expected_version,
            reason=body.reason,
            actor=principal.name,
            actor_role=principal.role.value,
            request_id=request_id(request),
        )
        commerce_service.refresh_from_repository()
        return result
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except BusinessConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/inventory/movements", response_model=list[InventoryMovement])
async def list_inventory_movements(
    product_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    _: Principal = Depends(viewer_access),
) -> list[InventoryMovement]:
    return business_repository.list_movements(product_id=product_id, limit=limit)


@router.get("/orders", response_model=list[BackofficeOrder])
async def list_orders(
    status: Literal["paid", "shipped", "completed", "cancelled"] | None = None,
    keyword: str | None = None,
    _: Principal = Depends(customer_service_access),
) -> list[BackofficeOrder]:
    return business_repository.list_orders(status=status, keyword=keyword)


@router.get("/orders/{order_id}", response_model=BackofficeOrder)
async def get_order(
    order_id: str,
    _: Principal = Depends(customer_service_access),
) -> BackofficeOrder:
    order = business_repository.get_order(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="订单不存在")
    return order


@router.post("/orders/{order_id}/transitions", response_model=BackofficeOrder)
async def transition_order(
    order_id: str,
    body: OrderTransitionRequest,
    request: Request,
    principal: Principal = Depends(business_write_access),
) -> BackofficeOrder:
    try:
        result = business_repository.transition_order(
            order_id,
            action=body.action,
            expected_version=body.expected_version,
            tracking_number=body.tracking_number,
            reason=body.reason,
            actor=principal.name,
            actor_role=principal.role.value,
            request_id=request_id(request),
        )
        commerce_service.refresh_from_repository()
        return result
    except KeyError as error:
        raise HTTPException(status_code=404, detail=error.args[0]) from error
    except BusinessConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/audits", response_model=list[BusinessAuditLog])
async def list_audits(
    limit: int = Query(default=100, ge=1, le=500),
    _: Principal = Depends(system_admin_access),
) -> list[BusinessAuditLog]:
    return business_repository.list_audits(limit=limit)
