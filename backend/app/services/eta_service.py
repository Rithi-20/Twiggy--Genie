import math
from dataclasses import dataclass

from app.config import settings
from app.models.restaurant import Restaurant
from app.models.user import User

EARTH_RADIUS_KM = 6371.0

# Reference city center coordinates used when a user profile does not include lat/lng.
CITY_CENTER_COORDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "pune": (18.5204, 73.8567),
    "chennai": (13.0827, 80.2707),
}


@dataclass(frozen=True)
class ETAResult:
    distance_km: float
    travel_minutes: int
    prep_minutes: int
    total_minutes: int
    source: str


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def resolve_user_coordinates(user: User, fallback_city: str) -> tuple[float, float, str]:
    """Return (lat, lng, source_label) for ETA calculation."""
    if user.delivery_lat is not None and user.delivery_lng is not None:
        return user.delivery_lat, user.delivery_lng, "user_coordinates"

    user_city = (user.city or "").strip().lower()
    if user_city in CITY_CENTER_COORDS:
        lat, lng = CITY_CENTER_COORDS[user_city]
        return lat, lng, f"city_center:{user.city}"

    rest_city = (fallback_city or "").strip().lower()
    if rest_city in CITY_CENTER_COORDS:
        lat, lng = CITY_CENTER_COORDS[rest_city]
        return lat, lng, f"restaurant_city_center:{fallback_city}"

    return 12.9716, 77.5946, "default_fallback:Bengaluru"


def calculate_eta(
    restaurant: Restaurant,
    user: User,
    prep_minutes: int,
    speed_kmh: float | None = None,
) -> ETAResult:
    """Delivery ETA = dish prep_minutes + Haversine travel time at configured speed (default 25 km/h)."""
    avg_speed = speed_kmh if speed_kmh is not None else settings.average_delivery_speed_kmh
    user_lat, user_lng, source = resolve_user_coordinates(user, restaurant.city)

    # If user's city differs from restaurant's city and no custom coordinates are supplied,
    # still compute true Haversine distance honestly (will naturally yield a large ETA).
    distance = haversine_km(restaurant.lat, restaurant.lng, user_lat, user_lng)
    travel_minutes = max(1, math.ceil((distance / avg_speed) * 60.0)) if distance > 0 else 1
    prep = max(0, int(prep_minutes))

    return ETAResult(
        distance_km=round(distance, 2),
        travel_minutes=travel_minutes,
        prep_minutes=prep,
        total_minutes=prep + travel_minutes,
        source=source,
    )

