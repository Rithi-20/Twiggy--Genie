from datetime import datetime

from pydantic import BaseModel, Field


class CartItemAddRequest(BaseModel):
    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=50)


class CartItemUpdateRequest(BaseModel):
    quantity: int = Field(..., ge=0, le=50, description="Set to 0 to remove the item.")


class CartItemResponse(BaseModel):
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


class CartResponse(BaseModel):
    cart_id: str
    user_id: str
    restaurant_id: str | None
    restaurant_name: str | None
    restaurant_is_open: bool | None
    version: int
    items: list[CartItemResponse]
    item_count: int
    subtotal: int
    total: int
    distance_km: float | None = None
    travel_minutes: int | None = None
    prep_minutes: int | None = None
    eta_minutes: int | None = None
    updated_at: datetime

