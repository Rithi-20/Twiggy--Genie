from datetime import datetime

from pydantic import BaseModel, Field


class OrderPreviewItem(BaseModel):
    dish_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    unit_price: int
    quantity: int
    line_total: int
    prep_minutes: int


class OrderPreviewResponse(BaseModel):
    confirmation_id: str
    cart_id: str
    cart_version: int
    restaurant_id: str
    restaurant_name: str
    items: list[OrderPreviewItem]
    subtotal: int
    total: int
    distance_km: float
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    eta_source: str
    delivery_address: str
    needs_delivery_address: bool = False
    requires_high_value_confirmation: bool
    high_value_threshold: int
    high_value_acknowledged: bool
    expires_at: datetime
    message: str


class HighValueAckRequest(BaseModel):
    acknowledged: bool = Field(..., description="Must be true to explicitly confirm the high-value order.")
    expected_total: int = Field(..., gt=0, description="Exact order total in INR being acknowledged.")


class HighValueAckResponse(BaseModel):
    confirmation_id: str
    expected_total: int
    requires_high_value_confirmation: bool
    high_value_acknowledged: bool
    high_value_acknowledged_at: datetime | None
    expires_at: datetime
    message: str


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(..., min_length=1, max_length=64)
    delivery_address: str | None = Field(default=None, max_length=500)


class OrderItemSnapshot(BaseModel):
    dish_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    unit_price: int
    quantity: int
    line_total: int
    prep_minutes: int


class OrderResponse(BaseModel):
    id: str
    user_id: str
    restaurant_id: str
    restaurant_name: str
    status: str
    status_description: str
    items: list[OrderItemSnapshot]
    total_amount: int
    delivery_address: str
    eta_minutes: int
    created_at: datetime
    cancelled_at: datetime | None = None
    elapsed_seconds: int
    estimated_remaining_minutes: int = 0
    simulator_mode: str = "dynamic"
    status_timeline: dict[str, int] = Field(default_factory=dict)
    can_cancel: bool


class OrderListItemResponse(BaseModel):
    id: str
    restaurant_id: str
    restaurant_name: str
    status: str
    status_description: str
    total_amount: int
    item_count: int
    eta_minutes: int
    created_at: datetime
    cancelled_at: datetime | None = None


class OrderCancelResponse(BaseModel):
    id: str
    status: str
    status_description: str
    cancelled_at: datetime
    message: str

