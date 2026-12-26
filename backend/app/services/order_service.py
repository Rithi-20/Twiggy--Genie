import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.exceptions import NotFoundError, ValidationFailureError
from app.models.cart import Cart, CartItem
from app.models.confirmation import OrderConfirmation
from app.models.dish import Dish
from app.models.order import Order
from app.models.restaurant import Restaurant
from app.models.user import User
from app.schemas.order import (
    HighValueAckResponse,
    OrderCancelResponse,
    OrderItemSnapshot,
    OrderListItemResponse,
    OrderPreviewItem,
    OrderPreviewResponse,
    OrderResponse,
)
from app.services.eta_service import calculate_eta
from app.services.guardrails import (
    compute_cart_fingerprint,
    validate_budget_rules,
    validate_cart,
    validate_confirmation,
    validate_user_ownership,
)
from app.utils.time_utils import ensure_utc, utcnow

STATUS_DESCRIPTIONS = {
    "PLACED": "Order received and waiting for restaurant acceptance.",
    "ACCEPTED": "Restaurant accepted your order.",
    "PREPARING": "Your food is being freshly prepared.",
    "OUT_FOR_DELIVERY": "Delivery partner is on the way to your address.",
    "DELIVERED": "Order has been delivered.",
    "CANCELLED": "Order was cancelled.",
}

CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED", "PREPARING"}


def _fixed_thresholds_seconds() -> dict[str, int]:
    return {
        "ACCEPTED": settings.order_accepted_seconds,
        "PREPARING": settings.order_preparing_seconds,
        "OUT_FOR_DELIVERY": settings.order_out_for_delivery_seconds,
        "DELIVERED": settings.order_delivered_seconds,
    }


def _status_thresholds_seconds(eta_minutes: int | None) -> tuple[dict[str, int], str]:
    """Compute elapsed-second thresholds and effective mode for each order stage.

    - mode="dynamic": splits the order's actual eta_minutes proportionally:
        0%–10%:  PLACED
        10%–20%: ACCEPTED
        20%–65%: PREPARING
        65%–100%: OUT_FOR_DELIVERY
        >=100%:  DELIVERED
      Divide by ORDER_SIMULATOR_SCALE to speed up demos (e.g., scale=18 plays an
      18-minute ETA in 60 seconds while keeping proportions intact).
    - Fallback: if eta_minutes is missing/invalid/non-positive or scale fails,
      automatically falls back to the static ORDER_*_SECONDS thresholds.
    """
    if settings.order_simulator_mode == "fixed":
        return _fixed_thresholds_seconds(), "fixed"

    try:
        eta_val = int(eta_minutes) if eta_minutes is not None else 0
        scale = float(settings.order_simulator_scale)
        if eta_val <= 0 or scale <= 0 or scale != scale or scale == float("inf"):
            return _fixed_thresholds_seconds(), "fixed_fallback"

        total_seconds = max(60.0, (eta_val * 60.0) / scale)
        thresholds = {
            "ACCEPTED": max(1, round(total_seconds * 0.10)),
            "PREPARING": max(2, round(total_seconds * 0.20)),
            "OUT_FOR_DELIVERY": max(3, round(total_seconds * 0.65)),
            "DELIVERED": max(4, round(total_seconds)),
        }
        return thresholds, "dynamic"
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return _fixed_thresholds_seconds(), "fixed_fallback"


def _is_placeholder_address(address: str | None, city: str) -> bool:
    if not address or not address.strip():
        return True
    cleaned = address.strip().lower()
    city_lower = (city or "").strip().lower()
    return cleaned == f"{city_lower} city center"


def compute_order_status(order: Order) -> tuple[str, int, dict[str, int], str]:
    """Elapsed-time order lifecycle simulator (dynamic ETA split with fixed fallback)."""
    thresholds, effective_mode = _status_thresholds_seconds(order.eta_minutes)
    elapsed = max(0, int((utcnow() - ensure_utc(order.created_at)).total_seconds()))
    if order.status == "CANCELLED":
        return "CANCELLED", elapsed, thresholds, effective_mode

    if elapsed < thresholds["ACCEPTED"]:
        return "PLACED", elapsed, thresholds, effective_mode
    if elapsed < thresholds["PREPARING"]:
        return "ACCEPTED", elapsed, thresholds, effective_mode
    if elapsed < thresholds["OUT_FOR_DELIVERY"]:
        return "PREPARING", elapsed, thresholds, effective_mode
    if elapsed < thresholds["DELIVERED"]:
        return "OUT_FOR_DELIVERY", elapsed, thresholds, effective_mode
    return "DELIVERED", elapsed, thresholds, effective_mode


def _load_cart_snapshot(db: Session, user: User) -> tuple[Cart, Restaurant | None, dict[str, Dish], list[dict[str, Any]], int, int]:
    """Load user's cart with live restaurant and dish records for validation and fingerprinting."""
    cart = (
        db.query(Cart)
        .populate_existing()
        .options(selectinload(Cart.items))
        .filter(Cart.user_id == user.id)
        .first()
    )
    if cart is None or not cart.items:
        raise ValidationFailureError("Your cart is empty.", code="EMPTY_CART")

    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    dish_ids = [item.dish_id for item in cart.items]
    dishes = db.query(Dish).filter(Dish.id.in_(dish_ids)).all()
    dishes_by_id = {d.id: d for d in dishes}

    validate_cart(cart, restaurant, dishes_by_id, user)
    assert restaurant is not None

    line_items: list[dict[str, Any]] = []
    total = 0
    max_prep = 0
    for item in sorted(cart.items, key=lambda i: i.dish_id):
        dish = dishes_by_id[item.dish_id]
        unit_price = dish.price
        line_total = unit_price * item.quantity
        total += line_total
        max_prep = max(max_prep, dish.prep_minutes)
        line_items.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "spice_level": dish.spice_level,
                "allergens": dish.allergens or [],
                "unit_price": unit_price,
                "quantity": item.quantity,
                "line_total": line_total,
                "prep_minutes": dish.prep_minutes,
            }
        )

    return cart, restaurant, dishes_by_id, line_items, total, max_prep


def preview_order(db: Session, user: User) -> OrderPreviewResponse:
    """Validate the cart and generate a short-lived single-use confirmation_id."""
    cart, restaurant, _, line_items, total, max_prep = _load_cart_snapshot(db, user)
    assert restaurant is not None

    eta = calculate_eta(restaurant, user, max_prep)
    fingerprint = compute_cart_fingerprint(restaurant.id, line_items, total)
    requires_high_value = total > settings.high_value_threshold
    now = utcnow()
    expires_at = now + timedelta(minutes=settings.confirmation_expire_minutes)
    confirmation_id = f"cnf_{secrets.token_urlsafe(24)}"

    confirmation = OrderConfirmation(
        id=confirmation_id,
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=restaurant.id,
        cart_version=cart.version,
        cart_fingerprint=fingerprint,
        expected_total=total,
        requires_high_value_ack=requires_high_value,
        high_value_acknowledged=False,
        expires_at=expires_at,
        is_used=False,
        created_at=now,
    )
    db.add(confirmation)
    db.commit()

    resolved_address = (user.delivery_address or "").strip() or f"{user.city} City Center"
    needs_address = _is_placeholder_address(user.delivery_address, user.city)

    if requires_high_value:
        message = (
            f"Order total ₹{total} exceeds ₹{settings.high_value_threshold}. "
            "Explicit high-value acknowledgement is required before calling place_order."
        )
    else:
        message = "Preview ready. Confirm items, total, and delivery address explicitly before calling place_order."

    if needs_address:
        message += (
            f" Delivery address is currently a placeholder ('{resolved_address}'). "
            "Ask the user for their exact delivery address and pass it to place_order."
        )

    return OrderPreviewResponse(
        confirmation_id=confirmation_id,
        cart_id=cart.id,
        cart_version=cart.version,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        items=[OrderPreviewItem(**item) for item in line_items],
        subtotal=total,
        total=total,
        distance_km=eta.distance_km,
        prep_minutes=eta.prep_minutes,
        travel_minutes=eta.travel_minutes,
        eta_minutes=eta.total_minutes,
        eta_source=eta.source,
        delivery_address=resolved_address,
        needs_delivery_address=needs_address,
        requires_high_value_confirmation=requires_high_value,
        high_value_threshold=settings.high_value_threshold,
        high_value_acknowledged=False,
        expires_at=expires_at,
        message=message,
    )


def acknowledge_high_value_order(
    db: Session,
    user: User,
    *,
    confirmation_id: str,
    acknowledged: bool,
    expected_total: int,
) -> HighValueAckResponse:
    """Record explicit second confirmation for orders strictly above INR 2,000."""
    if not acknowledged:
        raise ValidationFailureError(
            "acknowledged must be true to confirm a high-value order.",
            code="HIGH_VALUE_NOT_ACKNOWLEDGED",
        )

    cart, restaurant, _, line_items, total, _ = _load_cart_snapshot(db, user)
    assert restaurant is not None
    fingerprint = compute_cart_fingerprint(restaurant.id, line_items, total)

    confirmation = db.get(OrderConfirmation, confirmation_id)
    confirmation = validate_confirmation(confirmation, user, cart, fingerprint, total)

    if expected_total != confirmation.expected_total:
        raise ValidationFailureError(
            f"Acknowledged amount ₹{expected_total} does not match preview total ₹{confirmation.expected_total}.",
            code="TOTAL_MISMATCH",
        )

    confirmation.high_value_acknowledged = True
    confirmation.high_value_acknowledged_at = utcnow()
    db.commit()
    db.refresh(confirmation)

    return HighValueAckResponse(
        confirmation_id=confirmation.id,
        expected_total=confirmation.expected_total,
        requires_high_value_confirmation=confirmation.requires_high_value_ack,
        high_value_acknowledged=confirmation.high_value_acknowledged,
        high_value_acknowledged_at=confirmation.high_value_acknowledged_at,
        expires_at=ensure_utc(confirmation.expires_at),
        message="High-value order acknowledged. You may now call place_order with this confirmation_id.",
    )


def place_order(
    db: Session,
    user: User,
    *,
    confirmation_id: str,
    delivery_address: str | None = None,
) -> OrderResponse:
    """Atomically consume a valid confirmation_id and create an immutable Order snapshot.

    Uses a single DB transaction with:
    1. Row-level locking (FOR UPDATE on PostgreSQL).
    2. Atomic conditional UPDATE (WHERE is_used = false) checking rowcount == 1
       so duplicate/concurrent replay requests can never create two orders.
    """
    cart, restaurant, _, line_items, total, max_prep = _load_cart_snapshot(db, user)
    assert restaurant is not None
    fingerprint = compute_cart_fingerprint(restaurant.id, line_items, total)

    # Lock confirmation row on PostgreSQL; SQLite safely falls through to atomic UPDATE check.
    query = db.query(OrderConfirmation).filter(OrderConfirmation.id == confirmation_id)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        query = query.with_for_update()
    confirmation = query.first()

    confirmation = validate_confirmation(confirmation, user, cart, fingerprint, total)
    validate_budget_rules(confirmation, total, settings.high_value_threshold)

    now = utcnow()
    # Atomic single-use claim prevents race conditions even across workers/threads.
    claim_result = db.execute(
        update(OrderConfirmation)
        .where(OrderConfirmation.id == confirmation.id, OrderConfirmation.is_used.is_(False))
        .values(is_used=True, used_at=now)
    )
    if claim_result.rowcount != 1:
        db.rollback()
        raise ValidationFailureError(
            "This confirmation_id has already been used.",
            code="CONFIRMATION_ALREADY_USED",
        )

    eta = calculate_eta(restaurant, user, max_prep)
    resolved_address = (
        delivery_address.strip()
        if delivery_address and delivery_address.strip()
        else (user.delivery_address or f"{user.city} City Center")
    )

    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_id=confirmation.id,
        items_snapshot=line_items,
        total_amount=total,
        delivery_address=resolved_address,
        eta_minutes=eta.total_minutes,
        status="PLACED",
        created_at=now,
    )
    db.add(order)

    # Clear cart and bump version so no stale confirmation remains valid.
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.restaurant_id = None
    cart.version += 1
    cart.updated_at = now

    db.commit()
    db.refresh(order)

    return _serialize_order(order, restaurant.name)


def _serialize_order(order: Order, restaurant_name: str) -> OrderResponse:
    effective_status, elapsed, thresholds, effective_mode = compute_order_status(order)
    remaining_sec = max(0, thresholds["DELIVERED"] - elapsed) if effective_status not in ("DELIVERED", "CANCELLED") else 0
    remaining_min = (
        0
        if remaining_sec == 0
        else max(1, round((remaining_sec * settings.order_simulator_scale) / 60.0))
        if effective_mode == "dynamic"
        else max(1, round(remaining_sec / 60.0))
    )
    return OrderResponse(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant_name,
        status=effective_status,
        status_description=STATUS_DESCRIPTIONS[effective_status],
        items=[OrderItemSnapshot(**item) for item in order.items_snapshot],
        total_amount=order.total_amount,
        delivery_address=order.delivery_address,
        eta_minutes=order.eta_minutes,
        created_at=ensure_utc(order.created_at),
        cancelled_at=ensure_utc(order.cancelled_at) if order.cancelled_at else None,
        elapsed_seconds=elapsed,
        estimated_remaining_minutes=remaining_min,
        simulator_mode=effective_mode,
        status_timeline=thresholds,
        can_cancel=effective_status in CANCELLABLE_STATUSES,
    )


def get_user_order_preferences(db: Session, user: User) -> dict[str, Any] | None:
    """Summarize the authenticated user's past non-cancelled orders for Genie preference memory (G2).

    Returns None for users with no order history so new-user prompts stay compact.
    Never leaks another user's orders.
    """
    orders = (
        db.query(Order)
        .options(selectinload(Order.restaurant))
        .filter(Order.user_id == user.id, Order.status != "CANCELLED")
        .order_by(Order.created_at.desc())
        .limit(20)
        .all()
    )
    if not orders:
        return None

    rest_counts: dict[str, dict[str, Any]] = {}
    dish_counts: dict[str, dict[str, Any]] = {}
    for order in orders:
        rest_name = order.restaurant.name if order.restaurant else order.restaurant_id
        r_entry = rest_counts.setdefault(
            order.restaurant_id,
            {"restaurant_id": order.restaurant_id, "restaurant_name": rest_name, "count": 0},
        )
        r_entry["count"] += 1

        for item in order.items_snapshot or []:
            did = str(item.get("dish_id") or "")
            if not did:
                continue
            qty = max(1, int(item.get("quantity") or 1))
            d_entry = dish_counts.setdefault(
                did,
                {
                    "dish_id": did,
                    "name": item.get("name", did),
                    "restaurant_id": order.restaurant_id,
                    "restaurant_name": rest_name,
                    "count": 0,
                    "unit_price": int(item.get("unit_price") or 0),
                },
            )
            d_entry["count"] += qty

    top_rest = max(rest_counts.values(), key=lambda x: x["count"]) if rest_counts else None
    usual_dishes = sorted(dish_counts.values(), key=lambda x: -x["count"])[:3]

    parts = [f"{len(orders)} past order(s)."]
    if top_rest:
        parts.append(f"Favorite restaurant: {top_rest['restaurant_name']} ({top_rest['restaurant_id']}, {top_rest['count']}x).")
    if usual_dishes:
        dish_list = ", ".join(f"{d['name']} [{d['dish_id']}] ({d['count']}x)" for d in usual_dishes)
        parts.append(f"Usual dishes: {dish_list}.")

    return {
        "total_orders": len(orders),
        "top_restaurant": top_rest,
        "usual_dishes": usual_dishes,
        "summary": " ".join(parts),
    }


def list_orders(db: Session, user: User) -> list[OrderListItemResponse]:
    orders = (
        db.query(Order)
        .options(selectinload(Order.restaurant))
        .filter(Order.user_id == user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    results: list[OrderListItemResponse] = []
    for order in orders:
        effective_status, _, _, _ = compute_order_status(order)
        results.append(
            OrderListItemResponse(
                id=order.id,
                restaurant_id=order.restaurant_id,
                restaurant_name=order.restaurant.name if order.restaurant else order.restaurant_id,
                status=effective_status,
                status_description=STATUS_DESCRIPTIONS[effective_status],
                total_amount=order.total_amount,
                item_count=sum(int(i.get("quantity", 0)) for i in order.items_snapshot),
                eta_minutes=order.eta_minutes,
                created_at=ensure_utc(order.created_at),
                cancelled_at=ensure_utc(order.cancelled_at) if order.cancelled_at else None,
            )
        )
    return results


def track_order(db: Session, user: User, *, order_id: str) -> OrderResponse:
    order = (
        db.query(Order)
        .options(selectinload(Order.restaurant))
        .filter(Order.id == order_id)
        .first()
    )
    if order is None:
        raise NotFoundError(f"Order '{order_id}' not found.", code="ORDER_NOT_FOUND")

    validate_user_ownership(order.user_id, user.id, resource_name="order")
    restaurant_name = order.restaurant.name if order.restaurant else order.restaurant_id
    return _serialize_order(order, restaurant_name)


def cancel_order(db: Session, user: User, *, order_id: str) -> OrderCancelResponse:
    order = db.get(Order, order_id)
    if order is None:
        raise NotFoundError(f"Order '{order_id}' not found.", code="ORDER_NOT_FOUND")

    validate_user_ownership(order.user_id, user.id, resource_name="order")

    effective_status, _, _, _ = compute_order_status(order)
    if effective_status == "CANCELLED":
        raise ValidationFailureError("Order is already cancelled.", code="ALREADY_CANCELLED")
    if effective_status == "DELIVERED":
        raise ValidationFailureError("Delivered orders cannot be cancelled.", code="ORDER_ALREADY_DELIVERED")
    if effective_status not in CANCELLABLE_STATUSES:
        raise ValidationFailureError(
            f"Order cannot be cancelled once it is {effective_status}.",
            code="CANCELLATION_NOT_ALLOWED",
        )

    now = utcnow()
    order.status = "CANCELLED"
    order.cancelled_at = now
    db.commit()
    db.refresh(order)

    return OrderCancelResponse(
        id=order.id,
        status="CANCELLED",
        status_description=STATUS_DESCRIPTIONS["CANCELLED"],
        cancelled_at=now,
        message="Order cancelled successfully.",
    )
