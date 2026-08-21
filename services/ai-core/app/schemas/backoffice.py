from typing import Literal

from pydantic import BaseModel, Field, model_validator


ProductStatus = Literal["draft", "active", "inactive"]
OrderStatus = Literal["paid", "shipped", "completed", "cancelled"]


class BackofficeProduct(BaseModel):
    id: str
    name: str
    category: str
    brand: str
    price: float = Field(ge=0)
    description: str
    tags: list[str] = Field(default_factory=list)
    status: ProductStatus
    version: int = Field(ge=1)
    created_at: str
    updated_at: str


class ProductUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=2, max_length=500)
    price: float | None = Field(default=None, ge=0)
    status: ProductStatus | None = None

    @model_validator(mode="after")
    def require_change(self):
        if self.price is None and self.status is None:
            raise ValueError("至少修改价格或商品状态")
        return self


class InventoryBalance(BaseModel):
    product_id: str
    product_name: str
    available_quantity: int = Field(ge=0)
    reserved_quantity: int = Field(ge=0)
    safety_stock: int = Field(ge=0)
    low_stock: bool
    version: int = Field(ge=1)
    updated_at: str


class InventoryAdjustmentRequest(BaseModel):
    delta: int = Field(ge=-100000, le=100000)
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=2, max_length=500)

    @model_validator(mode="after")
    def reject_zero(self):
        if self.delta == 0:
            raise ValueError("库存调整数量不能为 0")
        return self


class InventoryMovement(BaseModel):
    id: int
    product_id: str
    delta: int
    balance_after: int
    reason: str
    operator: str
    created_at: str


class BackofficeOrderItem(BaseModel):
    product_id: str
    product_name: str
    quantity: int = Field(gt=0)
    unit_price: float = Field(ge=0)


class BackofficeOrder(BaseModel):
    id: str
    customer_id: str
    status: OrderStatus
    total_amount: float = Field(ge=0)
    tracking_number: str | None = None
    version: int = Field(ge=1)
    items: list[BackofficeOrderItem]
    created_at: str
    updated_at: str


class OrderTransitionRequest(BaseModel):
    action: Literal["ship", "complete", "cancel"]
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=2, max_length=500)
    tracking_number: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def require_tracking(self):
        if self.action == "ship" and not (self.tracking_number or "").strip():
            raise ValueError("发货必须填写物流单号")
        return self


class BusinessAuditLog(BaseModel):
    id: int
    actor: str
    actor_role: str
    action: str
    entity_type: str
    entity_id: str
    reason: str
    before: dict[str, object]
    after: dict[str, object]
    request_id: str | None = None
    created_at: str
