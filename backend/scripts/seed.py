import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.models.dish import Dish  # noqa: E402
from app.models.restaurant import Restaurant  # noqa: E402

VALID_VEG_TYPES = {"veg", "egg", "nonveg"}
BATCH_SIZE = 500

REQUIRED_RESTAURANT_KEYS = {
    "id",
    "name",
    "city",
    "cuisine",
    "lat",
    "lng",
    "rating",
    "is_open",
}
REQUIRED_DISH_KEYS = {
    "id",
    "restaurant_id",
    "name",
    "veg_type",
    "jain_friendly",
    "spice_level",
    "allergens",
    "price",
    "prep_minutes",
    "rating",
}


def _normalize_allergen_token(raw: str) -> str:
    return raw.strip().lower().replace("-", "_").replace(" ", "_")


def _validate_restaurant(record: dict[str, Any]) -> tuple[bool, str]:
    missing = [k for k in REQUIRED_RESTAURANT_KEYS if k not in record or record[k] is None]
    if missing:
        return False, f"missing fields {missing}"
    if not isinstance(record["is_open"], bool):
        return False, "is_open must be boolean"
    return True, ""


def _validate_dish(record: dict[str, Any], valid_restaurant_ids: set[str]) -> tuple[bool, str]:
    missing = [k for k in REQUIRED_DISH_KEYS if k not in record or record[k] is None]
    if missing:
        return False, f"missing fields {missing}"
    if record["restaurant_id"] not in valid_restaurant_ids:
        return False, f"unknown restaurant_id {record['restaurant_id']}"
    if str(record["veg_type"]).strip().lower() not in VALID_VEG_TYPES:
        return False, f"invalid veg_type {record['veg_type']}"
    if not isinstance(record["jain_friendly"], bool):
        return False, "jain_friendly must be boolean"
    if not isinstance(record["allergens"], list):
        return False, "allergens must be a list"
    if int(record["price"]) <= 0:
        return False, f"invalid price {record['price']}"
    if int(record["prep_minutes"]) <= 0:
        return False, f"invalid prep_minutes {record['prep_minutes']}"
    return True, ""


def _bulk_upsert(db: Session, model: type[Restaurant] | type[Dish], rows: list[dict[str, Any]]) -> None:
    """Execute batched multi-row UPSERT statements (fast over remote Postgres/Supabase)."""
    if not rows:
        return
    dialect = db.bind.dialect.name if db.bind is not None else ""
    table = model.__table__

    for start in range(0, len(rows), BATCH_SIZE):
        chunk = rows[start : start + BATCH_SIZE]
        if dialect == "postgresql":
            stmt = pg_insert(table).values(chunk)
            update_cols = {
                col.name: getattr(stmt.excluded, col.name)
                for col in table.columns
                if col.name != "id"
            }
            stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=update_cols)
            db.execute(stmt)
        elif dialect == "sqlite":
            stmt = sqlite_insert(table).values(chunk)
            update_cols = {
                col.name: getattr(stmt.excluded, col.name)
                for col in table.columns
                if col.name != "id"
            }
            stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=update_cols)
            db.execute(stmt)
        else:
            for item in chunk:
                db.merge(model(**item))


def seed_database(db: Session, dataset_dir: Path) -> dict[str, int]:
    """Idempotently seed restaurants and dishes using fast batched UPSERTs."""
    restaurants_path = dataset_dir / "restaurants.json"
    dishes_path = dataset_dir / "dishes.json"

    if not restaurants_path.exists():
        raise FileNotFoundError(f"Missing dataset file: {restaurants_path}")
    if not dishes_path.exists():
        raise FileNotFoundError(f"Missing dataset file: {dishes_path}")

    with restaurants_path.open(encoding="utf-8") as f:
        restaurant_rows = json.load(f)
    with dishes_path.open(encoding="utf-8") as f:
        dish_rows = json.load(f)

    stats = {
        "restaurants_inserted": 0,
        "restaurants_updated": 0,
        "restaurants_skipped": 0,
        "dishes_inserted": 0,
        "dishes_updated": 0,
        "dishes_skipped": 0,
    }
    skipped_details: list[str] = []

    existing_restaurants = {r.id: r for r in db.query(Restaurant).all()}
    valid_restaurant_ids: set[str] = set(existing_restaurants.keys())
    restaurants_to_upsert: list[dict[str, Any]] = []

    for row in restaurant_rows:
        ok, reason = _validate_restaurant(row)
        if not ok:
            stats["restaurants_skipped"] += 1
            skipped_details.append(f"Restaurant {row.get('id', '?')}: {reason}")
            continue

        rest_id = str(row["id"]).strip()
        valid_restaurant_ids.add(rest_id)

        payload = {
            "id": rest_id,
            "name": str(row["name"]).strip(),
            "city": str(row["city"]).strip(),
            "cuisine": str(row["cuisine"]).strip(),
            "description": str(row.get("description") or ""),
            "lat": float(row["lat"]),
            "lng": float(row["lng"]),
            "rating": float(row["rating"]),
            "open_hours": str(row.get("open_hours") or ""),
            "is_open": bool(row["is_open"]),
            "price_band": int(row.get("price_band") or 2),
        }

        existing = existing_restaurants.get(rest_id)
        if existing is None:
            restaurants_to_upsert.append(payload)
            stats["restaurants_inserted"] += 1
        elif any(getattr(existing, k) != v for k, v in payload.items() if k != "id"):
            restaurants_to_upsert.append(payload)
            stats["restaurants_updated"] += 1

    if restaurants_to_upsert:
        print(f"Upserting {len(restaurants_to_upsert)} restaurants...", flush=True)
        _bulk_upsert(db, Restaurant, restaurants_to_upsert)
        db.flush()

    existing_dishes = {d.id: d for d in db.query(Dish).all()}
    dishes_to_upsert: list[dict[str, Any]] = []

    for row in dish_rows:
        ok, reason = _validate_dish(row, valid_restaurant_ids)
        if not ok:
            stats["dishes_skipped"] += 1
            skipped_details.append(f"Dish {row.get('id', '?')}: {reason}")
            continue

        dish_id = str(row["id"]).strip()
        normalized_allergens = sorted(
            {_normalize_allergen_token(a) for a in row["allergens"] if str(a).strip()}
        )

        payload = {
            "id": dish_id,
            "restaurant_id": str(row["restaurant_id"]).strip(),
            "name": str(row["name"]).strip(),
            "veg_type": str(row["veg_type"]).strip().lower(),
            "jain_friendly": bool(row["jain_friendly"]),
            "spice_level": int(row["spice_level"]),
            "allergens": normalized_allergens,
            "price": int(row["price"]),
            "prep_minutes": int(row["prep_minutes"]),
            "rating": float(row["rating"]),
            "is_available": True,
        }

        existing = existing_dishes.get(dish_id)
        if existing is None:
            dishes_to_upsert.append(payload)
            stats["dishes_inserted"] += 1
        elif any(getattr(existing, k) != v for k, v in payload.items() if k != "id"):
            dishes_to_upsert.append(payload)
            stats["dishes_updated"] += 1

    if dishes_to_upsert:
        print(
            f"Upserting {len(dishes_to_upsert)} dishes in batches of {BATCH_SIZE}...",
            flush=True,
        )
        _bulk_upsert(db, Dish, dishes_to_upsert)

    db.commit()

    if skipped_details:
        print("Skipped records:")
        for detail in skipped_details[:20]:
            print(f"  - {detail}")
        if len(skipped_details) > 20:
            print(f"  ... and {len(skipped_details) - 20} more")

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Twiggy dataset into PostgreSQL/Supabase.")
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=settings.dataset_dir,
        help="Path to directory containing restaurants.json and dishes.json",
    )
    args = parser.parse_args()

    print("Checking database tables...", flush=True)
    init_db()
    with SessionLocal() as db:
        stats = seed_database(db, args.dataset_dir)

    print("Seeding complete:")
    print(
        f"  Restaurants: {stats['restaurants_inserted']} inserted, "
        f"{stats['restaurants_updated']} updated, "
        f"{stats['restaurants_skipped']} skipped"
    )
    print(
        f"  Dishes:      {stats['dishes_inserted']} inserted, "
        f"{stats['dishes_updated']} updated, "
        f"{stats['dishes_skipped']} skipped"
    )


if __name__ == "__main__":
    main()
