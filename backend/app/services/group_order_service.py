import secrets
from typing import Any

from sqlalchemy.orm import Session, selectinload

from app.exceptions import NotFoundError, ValidationFailureError
from app.models.dish import Dish
from app.models.group_order import GroupOrder, GroupOrderItem
from app.models.restaurant import Restaurant
from app.models.user import User
from app.schemas.cart import CartResponse
from app.services import cart_service
from app.services.guardrails import (
    validate_allergens,
    validate_diet_compatibility,
    validate_dish_availability,
    validate_restaurant_availability,
    validate_user_ownership,
)

# Easy-to-share uppercase code alphabet (excludes ambiguous 0/O/1/I).
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _generate_group_code(db: Session) -> str:
    for _ in range(10):
        code = "TWG" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(5))
        if db.get(GroupOrder, code) is None:
            return code
    return "TWG" + secrets.token_hex(3).upper()


def _serialize_group(group: GroupOrder, *, include_menu: bool = False, db: Session | None = None) -> dict[str, Any]:
    items_out: list[dict[str, Any]] = []
    total = 0
    for item in sorted(group.items, key=lambda i: i.added_at):
        dish = item.dish
        line_total = dish.price * item.quantity
        total += line_total
        items_out.append(
            {
                "id": item.id,
                "member_name": item.member_name,
                "dish_id": dish.id,
                "dish_name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "spice_level": dish.spice_level,
                "allergens": dish.allergens or [],
                "unit_price": dish.price,
                "quantity": item.quantity,
                "line_total": line_total,
            }
        )

    rest = group.restaurant
    payload: dict[str, Any] = {
        "code": group.code,
        "status": group.status,
        "restaurant_id": group.restaurant_id,
        "restaurant_name": rest.name if rest else group.restaurant_id,
        "restaurant_city": rest.city if rest else "",
        "restaurant_cuisine": rest.cuisine if rest else "",
        "restaurant_is_open": rest.is_open if rest else False,
        "items": items_out,
        "item_count": sum(i["quantity"] for i in items_out),
        "total": total,
        "created_at": group.created_at.isoformat(),
    }

    if include_menu and db is not None:
        dishes = (
            db.query(Dish)
            .filter(Dish.restaurant_id == group.restaurant_id, Dish.is_available.is_(True))
            .order_by(Dish.price.asc(), Dish.name.asc())
            .all()
        )
        payload["menu"] = [
            {
                "dish_id": d.id,
                "name": d.name,
                "price": d.price,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": d.allergens or [],
            }
            for d in dishes
        ]

    return payload


def _load_group(db: Session, code: str) -> GroupOrder:
    clean = code.strip().upper()
    group = (
        db.query(GroupOrder)
        .populate_existing()
        .options(selectinload(GroupOrder.items).selectinload(GroupOrderItem.dish), selectinload(GroupOrder.restaurant))
        .filter(GroupOrder.code == clean)
        .first()
    )
    if group is None:
        raise NotFoundError(f"Group order '{clean}' not found.", code="GROUP_NOT_FOUND")
    return group


def create_group_order(db: Session, host: User, *, restaurant_id: str) -> dict[str, Any]:
    rest = db.get(Restaurant, restaurant_id.strip())
    if rest is None:
        raise NotFoundError(f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")
    validate_restaurant_availability(rest)

    code = _generate_group_code(db)
    group = GroupOrder(code=code, host_user_id=host.id, restaurant_id=rest.id, status="OPEN")
    db.add(group)
    db.commit()
    loaded = _load_group(db, code)
    return _serialize_group(loaded, include_menu=False)


def get_group_order(db: Session, *, code: str, include_menu: bool = True) -> dict[str, Any]:
    group = _load_group(db, code)
    return _serialize_group(group, include_menu=include_menu, db=db)


def add_group_item(
    db: Session,
    *,
    code: str,
    member_name: str,
    dish_id: str,
    quantity: int = 1,
) -> dict[str, Any]:
    clean_name = member_name.strip()
    if not clean_name:
        raise ValidationFailureError("Please enter your name.", code="INVALID_MEMBER_NAME")
    if quantity < 1 or quantity > 20:
        raise ValidationFailureError("Quantity must be between 1 and 20.", code="INVALID_QUANTITY")

    group = _load_group(db, code)
    if group.status != "OPEN":
        raise ValidationFailureError("This group order has already been checked out.", code="GROUP_CLOSED")

    rest = db.get(Restaurant, group.restaurant_id)
    if rest is None:
        raise NotFoundError("Restaurant not found.", code="RESTAURANT_NOT_FOUND")
    validate_restaurant_availability(rest)

    dish = db.get(Dish, dish_id.strip())
    if dish is None or dish.restaurant_id != group.restaurant_id:
        raise ValidationFailureError(
            "Selected dish does not belong to this group order's restaurant.",
            code="RESTAURANT_DISH_MISMATCH",
        )
    validate_dish_availability(dish)

    existing = next(
        (i for i in group.items if i.dish_id == dish.id and i.member_name.lower() == clean_name.lower()),
        None,
    )
    if existing is not None:
        new_qty = existing.quantity + quantity
        if new_qty > 20:
            raise ValidationFailureError("Maximum 20 of the same dish per person.", code="INVALID_QUANTITY")
        existing.quantity = new_qty
    else:
        db.add(
            GroupOrderItem(
                group_code=group.code,
                member_name=clean_name[:80],
                dish_id=dish.id,
                quantity=quantity,
            )
        )

    db.commit()
    loaded = _load_group(db, group.code)
    return _serialize_group(loaded, include_menu=False)


def remove_group_item(db: Session, *, code: str, item_id: str) -> dict[str, Any]:
    group = _load_group(db, code)
    if group.status != "OPEN":
        raise ValidationFailureError("This group order has already been checked out.", code="GROUP_CLOSED")
    target = next((i for i in group.items if i.id == item_id), None)
    if target is None:
        raise NotFoundError("Group order item not found.", code="ITEM_NOT_FOUND")
    db.delete(target)
    db.commit()
    loaded = _load_group(db, group.code)
    return _serialize_group(loaded, include_menu=False)


def checkout_group_to_host_cart(db: Session, host: User, *, code: str) -> CartResponse:
    """Host-only: merge all friends' items into the host's cart through standard guardrails."""
    group = _load_group(db, code)
    validate_user_ownership(group.host_user_id, host.id, resource_name="group order")

    if group.status != "OPEN":
        raise ValidationFailureError("This group order has already been moved to cart.", code="GROUP_CLOSED")
    if not group.items:
        raise ValidationFailureError("No items have been added to this group order yet.", code="EMPTY_GROUP")

    # Pre-validate restaurant and every dish against the host's safety rules BEFORE mutating cart.
    rest = db.get(Restaurant, group.restaurant_id)
    if rest is None:
        raise NotFoundError("Restaurant not found.", code="RESTAURANT_NOT_FOUND")
    validate_restaurant_availability(rest)
    for item in group.items:
        validate_dish_availability(item.dish)
        validate_diet_compatibility(item.dish, host.dietary_preference)
        validate_allergens(item.dish, host.allergens or [])

    # Aggregate quantities per dish and add via cart_service so every cart rule & version bump runs.
    totals_by_dish: dict[str, int] = {}
    for item in group.items:
        totals_by_dish[item.dish_id] = totals_by_dish.get(item.dish_id, 0) + item.quantity

    last_cart: CartResponse | None = None
    for dish_id, qty in totals_by_dish.items():
        last_cart = cart_service.add_item(db, host, dish_id=dish_id, quantity=min(qty, 50))

    group.status = "CHECKED_OUT"
    db.commit()
    assert last_cart is not None
    return last_cart
