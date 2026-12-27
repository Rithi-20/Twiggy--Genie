import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.services.eta_service import CITY_CENTER_COORDS

IST = timezone(timedelta(hours=5, minutes=30))
WEATHER_CACHE_TTL_SECONDS = 900.0  # 15 minutes per city

_weather_lock = threading.Lock()
_weather_cache: dict[str, tuple[float, dict[str, Any]]] = {}

# Subset of WMO weather interpretation codes returned by Open-Meteo.
_WMO_LABELS = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Foggy",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    71: "Snow",
    80: "Rain showers",
    81: "Moderate showers",
    82: "Heavy showers",
    95: "Thunderstorm",
}


def get_ist_meal_context(now_utc: datetime | None = None) -> dict[str, Any]:
    now_ist = (now_utc or datetime.now(timezone.utc)).astimezone(IST)
    hour = now_ist.hour
    if 6 <= hour < 11:
        meal = "breakfast"
        hint = "Light, warm breakfast items like idli, dosa, upma, or poha fit well."
    elif 11 <= hour < 16:
        meal = "lunch"
        hint = "Filling meals like biryani, thali, paratha, or rice bowls fit well."
    elif 16 <= hour < 19:
        meal = "evening snack"
        hint = "Street food, chaat, vada, or light snacks fit well."
    elif 19 <= hour < 23:
        meal = "dinner"
        hint = "Hearty curries, dosa, fried rice, or biryani fit well."
    else:
        meal = "late-night craving"
        hint = "Quick, comforting dishes with shorter prep times fit well."

    return {
        "ist_time": now_ist.strftime("%H:%M IST"),
        "meal_slot": meal,
        "suggestion_hint": hint,
    }


def _fetch_city_weather(city: str) -> dict[str, Any] | None:
    key = (city or "").strip().lower()
    coords = CITY_CENTER_COORDS.get(key)
    if coords is None:
        return None

    now = time.monotonic()
    with _weather_lock:
        cached = _weather_cache.get(key)
        if cached is not None and (now - cached[0]) < WEATHER_CACHE_TTL_SECONDS:
            return cached[1]

    lat, lng = coords
    try:
        resp = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lng,
                "current": "temperature_2m,weather_code",
            },
            timeout=2.0,
        )
        if resp.status_code != 200:
            return None
        current = resp.json().get("current") or {}
        temp_c = current.get("temperature_2m")
        code = int(current.get("weather_code", -1))
        condition = _WMO_LABELS.get(code, "Pleasant")
        if code >= 51:
            mood = "Rainy weather — warm, spicy comfort food is a great pick."
        elif isinstance(temp_c, (int, float)) and temp_c >= 32:
            mood = "Warm weather — light, refreshing dishes or cool desserts fit well."
        elif isinstance(temp_c, (int, float)) and temp_c <= 22:
            mood = "Cool weather — warm soups, curries, or crispy snacks fit well."
        else:
            mood = "Pleasant weather — anything you're craving works great."

        payload = {
            "city": city,
            "temperature_c": round(float(temp_c), 1) if isinstance(temp_c, (int, float)) else None,
            "condition": condition,
            "weather_hint": mood,
        }
        with _weather_lock:
            _weather_cache[key] = (now, payload)
        return payload
    except Exception:
        # Never block or fail chat if external weather API is unreachable.
        return None


def get_ambient_context(city: str, *, include_weather: bool = True) -> dict[str, Any]:
    """Return free IST time-of-day + Open-Meteo weather context for Genie & UI."""
    time_ctx = get_ist_meal_context()
    weather = _fetch_city_weather(city) if include_weather else None

    parts = [f"Local time: {time_ctx['ist_time']} ({time_ctx['meal_slot']})."]
    if weather and weather.get("temperature_c") is not None:
        parts.append(f"Weather in {city}: {weather['temperature_c']}°C, {weather['condition']}. {weather['weather_hint']}")
    else:
        parts.append(time_ctx["suggestion_hint"])

    return {
        **time_ctx,
        "weather": weather,
        "summary": " ".join(parts),
    }

