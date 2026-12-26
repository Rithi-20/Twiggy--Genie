from pydantic import BaseModel, ConfigDict


class DishResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    is_available: bool
    eta_minutes: int | None = None
    distance_km: float | None = None
    diet_safe: bool = True
    allergen_safe: bool = True


class RestaurantSummaryResponse(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    distance_km: float | None = None
    eta_minutes: int | None = None
    matching_dishes: list[DishResponse] = []


class RestaurantDetailResponse(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    distance_km: float | None = None
    eta_minutes: int | None = None


class RestaurantSearchResponse(BaseModel):
    total: int
    limit: int
    offset: int
    eta_source: str
    applied_diet: str | None = None
    excluded_allergens: list[str] = []
    results: list[RestaurantSummaryResponse]


class MenuResponse(BaseModel):
    restaurant: RestaurantDetailResponse
    total_dishes: int
    filtered_for_profile: bool
    applied_diet: str | None = None
    excluded_allergens: list[str] = []
    dishes: list[DishResponse]

