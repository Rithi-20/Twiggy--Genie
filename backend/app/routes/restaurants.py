from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.schemas.restaurant import (
    MenuResponse,
    RestaurantDetailResponse,
    RestaurantSearchResponse,
)
from app.services import restaurant_service

router = APIRouter(prefix="/api/restaurants", tags=["Restaurants & Menus"])


@router.get("", response_model=RestaurantSearchResponse)
def list_restaurants(
    query: str | None = Query(default=None, description="Search restaurant name, cuisine, or dish name."),
    cuisine: str | None = Query(default=None),
    city: str | None = Query(default=None, description="Defaults to user's city. Pass 'all' to search across cities."),
    diet: str | None = Query(default=None, description="veg | jain | eggetarian | nonveg (cannot loosen user profile diet)"),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_price: int | None = Query(default=None, gt=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, gt=0, description="Max delivery ETA in minutes."),
    open_only: bool = Query(default=True),
    exclude_allergens: list[str] | None = Query(default=None, description="Additional allergens to exclude."),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RestaurantSearchResponse:
    return restaurant_service.search_restaurants(
        db,
        current_user,
        query=query,
        cuisine=cuisine,
        city=city,
        diet=diet,
        veg_only=veg_only,
        jain_only=jain_only,
        min_spice=min_spice,
        max_spice=max_spice,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        open_only=open_only,
        exclude_allergens=exclude_allergens,
        limit=limit,
        offset=offset,
    )


@router.get("/{restaurant_id}", response_model=RestaurantDetailResponse)
def get_restaurant_detail(
    restaurant_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RestaurantDetailResponse:
    return restaurant_service.get_restaurant(db, current_user, restaurant_id)


@router.get("/{restaurant_id}/menu", response_model=MenuResponse)
def get_restaurant_menu(
    restaurant_id: str,
    include_unsafe: bool = Query(
        default=False,
        description="When false (default), hides dishes incompatible with user diet/allergens.",
    ),
    query: str | None = Query(default=None),
    diet: str | None = Query(default=None),
    jain_only: bool = Query(default=False),
    max_price: int | None = Query(default=None, gt=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    exclude_allergens: list[str] | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MenuResponse:
    return restaurant_service.get_menu(
        db,
        current_user,
        restaurant_id,
        include_unsafe=include_unsafe,
        query=query,
        diet=diet,
        jain_only=jain_only,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=exclude_allergens,
    )

