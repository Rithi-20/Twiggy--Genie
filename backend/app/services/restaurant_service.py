import threading
import time
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.exceptions import NotFoundError
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.models.user import User
from app.schemas.restaurant import (
    DishResponse,
    MenuResponse,
    RestaurantDetailResponse,
    RestaurantSearchResponse,
    RestaurantSummaryResponse,
)
from app.services.eta_service import calculate_eta, resolve_user_coordinates
from app.services.guardrails import (
    check_allergens,
    check_diet_compatibility,
    normalize_allergens,
    stricter_diet,
)


@dataclass(frozen=True)
class _CachedDish:
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    is_available: bool


@dataclass(frozen=True)
class _CachedRestaurant:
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
    dishes: tuple[_CachedDish, ...]


# Short-TTL read-only catalog cache for remote PostgreSQL (Supabase) so search/menu
# avoid re-downloading hundreds of static rows over the internet on every turn.
# Cart, preview, and order placement ALWAYS hit the live database directly.
_CATALOG_CACHE_TTL_SECONDS = 60.0
_catalog_lock = threading.Lock()
_catalog_cache: tuple[float, list[_CachedRestaurant]] | None = None


def invalidate_catalog_cache() -> None:
    global _catalog_cache
    with _catalog_lock:
        _catalog_cache = None


def _load_catalog(db: Session) -> list[_CachedRestaurant]:
    global _catalog_cache
    dialect = db.bind.dialect.name if db.bind is not None else ""
    use_cache = dialect == "postgresql"

    if use_cache:
        now = time.monotonic()
        with _catalog_lock:
            if _catalog_cache is not None and (now - _catalog_cache[0]) < _CATALOG_CACHE_TTL_SECONDS:
                return _catalog_cache[1]

    rows = (
        db.query(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .order_by(Restaurant.rating.desc(), Restaurant.id.asc())
        .all()
    )
    snapshot = [
        _CachedRestaurant(
            id=r.id,
            name=r.name,
            city=r.city,
            cuisine=r.cuisine,
            description=r.description,
            lat=r.lat,
            lng=r.lng,
            rating=r.rating,
            open_hours=r.open_hours,
            is_open=r.is_open,
            price_band=r.price_band,
            dishes=tuple(
                _CachedDish(
                    id=d.id,
                    restaurant_id=d.restaurant_id,
                    name=d.name,
                    veg_type=d.veg_type,
                    jain_friendly=d.jain_friendly,
                    spice_level=d.spice_level,
                    allergens=list(d.allergens or []),
                    price=d.price,
                    prep_minutes=d.prep_minutes,
                    rating=d.rating,
                    is_available=d.is_available,
                )
                for d in sorted(r.dishes, key=lambda x: x.id)
            ),
        )
        for r in rows
    ]

    if use_cache:
        with _catalog_lock:
            _catalog_cache = (time.monotonic(), snapshot)
    return snapshot


def _to_dish_response(
    dish: Dish,
    restaurant: Restaurant,
    user: User,
    effective_diet: str,
    effective_allergens: list[str],
) -> DishResponse:
    eta = calculate_eta(restaurant, user, dish.prep_minutes)
    diet_ok, _ = check_diet_compatibility(dish, effective_diet)
    allergen_ok, _, _ = check_allergens(dish, effective_allergens)
    return DishResponse(
        id=dish.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        cuisine=restaurant.cuisine,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens or [],
        price=dish.price,
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        is_available=dish.is_available,
        eta_minutes=eta.total_minutes,
        distance_km=eta.distance_km,
        diet_safe=diet_ok,
        allergen_safe=allergen_ok,
    )


def _restaurant_base_eta(restaurant: Restaurant, user: User, prep_minutes: int | None = None) -> tuple[float, int]:
    prep = prep_minutes if prep_minutes is not None else 15
    eta = calculate_eta(restaurant, user, prep)
    return eta.distance_km, eta.total_minutes


def search_restaurants(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    cuisine: str | None = None,
    city: str | None = None,
    diet: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    open_only: bool = True,
    exclude_allergens: list[str] | None = None,
    limit: int = 20,
    offset: int = 0,
    max_dishes_per_restaurant: int = 5,
) -> RestaurantSearchResponse:
    """Search restaurants and return safe matching dishes tailored to the authenticated user.

    Safety rules:
    - Diet filter uses the stricter of user.dietary_preference and query parameters.
    - Excluded allergens always union user.allergens with query exclude_allergens.
    - Restaurant description is returned as untrusted data only and never drives decisions.
    """
    requested_diet = "jain" if jain_only else ("veg" if veg_only else diet)
    effective_diet = stricter_diet(user.dietary_preference, requested_diet)
    effective_allergens = sorted(
        set(normalize_allergens(user.allergens)) | set(normalize_allergens(exclude_allergens))
    )

    # Load catalog (cached 60s on remote PostgreSQL; live on SQLite tests).
    catalog = _load_catalog(db)

    target_city = city.strip() if city is not None else (user.city or "").strip()
    city_filter = target_city.lower() if target_city and target_city.lower() != "all" else None
    cuisine_filter = cuisine.strip().lower() if cuisine else None

    restaurants = [
        r
        for r in catalog
        if (city_filter is None or r.city.lower() == city_filter)
        and (cuisine_filter is None or r.cuisine.lower() == cuisine_filter)
        and (not open_only or r.is_open)
        and (min_rating is None or r.rating >= min_rating)
    ]
    q_text = (query or "").strip().lower()
    # Treat pure attribute/filler words as non-name filters so LLM calls like
    # query="spicy" + min_spice=3 do not exclude dishes like "Kadai Paneer".
    if q_text in {
        "spicy", "hot", "mild", "veg", "vegetarian", "nonveg", "non-veg", "non veg",
        "jain", "food", "dish", "dishes", "meal", "meals", "something", "anything",
        "lunch", "dinner", "breakfast", "snack", "snacks",
    }:
        q_text = ""

    results: list[RestaurantSummaryResponse] = []
    for rest in restaurants:
        rest_name_match = bool(q_text) and (
            q_text in rest.name.lower() or q_text in rest.cuisine.lower()
        )

        safe_matching_dishes: list[DishResponse] = []
        for dish in rest.dishes:
            if not dish.is_available:
                continue

            diet_ok, _ = check_diet_compatibility(dish, effective_diet)
            if not diet_ok:
                continue

            allergen_ok, _, _ = check_allergens(dish, effective_allergens)
            if not allergen_ok:
                continue

            if max_price is not None and dish.price > max_price:
                continue
            if min_spice is not None and dish.spice_level < min_spice:
                continue
            if max_spice is not None and dish.spice_level > max_spice:
                continue

            dish_eta = calculate_eta(rest, user, dish.prep_minutes)
            if max_eta is not None and dish_eta.total_minutes > max_eta:
                continue

            if q_text and not rest_name_match and q_text not in dish.name.lower():
                continue

            safe_matching_dishes.append(
                DishResponse(
                    id=dish.id,
                    restaurant_id=rest.id,
                    restaurant_name=rest.name,
                    cuisine=rest.cuisine,
                    name=dish.name,
                    veg_type=dish.veg_type,
                    jain_friendly=dish.jain_friendly,
                    spice_level=dish.spice_level,
                    allergens=dish.allergens or [],
                    price=dish.price,
                    prep_minutes=dish.prep_minutes,
                    rating=dish.rating,
                    is_available=dish.is_available,
                    eta_minutes=dish_eta.total_minutes,
                    distance_km=dish_eta.distance_km,
                    diet_safe=True,
                    allergen_safe=True,
                )
            )

        # Require at least one safe matching dish whenever dish constraints or text search are applied.
        if not safe_matching_dishes:
            continue

        safe_matching_dishes.sort(key=lambda d: (-d.rating, d.price, d.eta_minutes or 999))
        best_prep = min(d.prep_minutes for d in safe_matching_dishes)
        dist_km, rest_eta = _restaurant_base_eta(rest, user, prep_minutes=best_prep)

        results.append(
            RestaurantSummaryResponse(
                id=rest.id,
                name=rest.name,
                city=rest.city,
                cuisine=rest.cuisine,
                description=rest.description,
                lat=rest.lat,
                lng=rest.lng,
                rating=rest.rating,
                open_hours=rest.open_hours,
                is_open=rest.is_open,
                price_band=rest.price_band,
                distance_km=dist_km,
                eta_minutes=rest_eta,
                matching_dishes=safe_matching_dishes[:max_dishes_per_restaurant],
            )
        )

    total = len(results)
    paged = results[offset : offset + limit]
    _, _, eta_source = resolve_user_coordinates(user, target_city or user.city)

    return RestaurantSearchResponse(
        total=total,
        limit=limit,
        offset=offset,
        eta_source=eta_source,
        applied_diet=effective_diet,
        excluded_allergens=effective_allergens,
        results=paged,
    )


def get_restaurant(db: Session, user: User, restaurant_id: str) -> RestaurantDetailResponse:
    catalog = _load_catalog(db)
    rest = next((r for r in catalog if r.id == restaurant_id), None)
    if rest is None:
        raise NotFoundError(f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")

    prep = int(round(sum(d.prep_minutes for d in rest.dishes) / len(rest.dishes))) if rest.dishes else 15
    dist_km, eta_min = _restaurant_base_eta(rest, user, prep_minutes=prep)

    return RestaurantDetailResponse(
        id=rest.id,
        name=rest.name,
        city=rest.city,
        cuisine=rest.cuisine,
        description=rest.description,
        lat=rest.lat,
        lng=rest.lng,
        rating=rest.rating,
        open_hours=rest.open_hours,
        is_open=rest.is_open,
        price_band=rest.price_band,
        distance_km=dist_km,
        eta_minutes=eta_min,
    )


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
    *,
    include_unsafe: bool = False,
    query: str | None = None,
    diet: str | None = None,
    jain_only: bool = False,
    max_price: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
) -> MenuResponse:
    """Fetch menu for a restaurant.

    By default filters out dishes incompatible with the authenticated user's diet
    or allergies. If include_unsafe=True is passed, unsafe dishes are explicitly
    tagged with diet_safe=False / allergen_safe=False so clients never mistake them
    for safe choices.
    """
    catalog = _load_catalog(db)
    rest = next((r for r in catalog if r.id == restaurant_id), None)
    if rest is None:
        raise NotFoundError(f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")

    requested_diet = "jain" if jain_only else diet
    effective_diet = stricter_diet(user.dietary_preference, requested_diet)
    effective_allergens = sorted(
        set(normalize_allergens(user.allergens)) | set(normalize_allergens(exclude_allergens))
    )

    dishes = rest.dishes

    q_text = (query or "").strip().lower()
    items: list[DishResponse] = []
    for dish in dishes:
        if q_text and q_text not in dish.name.lower():
            continue
        if max_price is not None and dish.price > max_price:
            continue
        if min_spice is not None and dish.spice_level < min_spice:
            continue
        if max_spice is not None and dish.spice_level > max_spice:
            continue

        item = _to_dish_response(dish, rest, user, effective_diet, effective_allergens)
        if not include_unsafe and (not item.is_available or not item.diet_safe or not item.allergen_safe):
            continue
        items.append(item)

    avg_prep = round(sum(d.prep_minutes for d in dishes) / len(dishes)) if dishes else 15
    dist_km, eta_min = _restaurant_base_eta(rest, user, prep_minutes=int(avg_prep))

    rest_detail = RestaurantDetailResponse(
        id=rest.id,
        name=rest.name,
        city=rest.city,
        cuisine=rest.cuisine,
        description=rest.description,
        lat=rest.lat,
        lng=rest.lng,
        rating=rest.rating,
        open_hours=rest.open_hours,
        is_open=rest.is_open,
        price_band=rest.price_band,
        distance_km=dist_km,
        eta_minutes=eta_min,
    )

    return MenuResponse(
        restaurant=rest_detail,
        total_dishes=len(items),
        filtered_for_profile=not include_unsafe,
        applied_diet=effective_diet,
        excluded_allergens=effective_allergens,
        dishes=items,
    )

