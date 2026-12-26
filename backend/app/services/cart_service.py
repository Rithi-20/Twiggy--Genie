from sqlalchemy.orm import Session, selectinload

from app.exceptions import ConflictError, NotFoundError, ValidationFailureError
from app.models.cart import Cart, CartItem
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.models.user import User
from app.schemas.cart import CartItemResponse, CartResponse
from app.services.eta_service import calculate_eta
from app.services.guardrails import (
    validate_allergens,
    validate_diet_compatibility,
    validate_dish_availability,
    validate_restaurant_availability,
)
from app.utils.time_utils import utcnow

MAX_ITEM_QUANTITY = 50


def _load_cart_with_items(db: Session, cart_id: str) -> Cart:
    return (
        db.query(Cart)
        .populate_existing()
        .options(selectinload(Cart.items).selectinload(CartItem.dish), selectinload(Cart.restaurant))
        .filter(Cart.id == cart_id)
        .first()
    )


def get_or_create_cart(db: Session, user: User) -> Cart:
    cart = (
        db.query(Cart)
        .populate_existing()
        .options(selectinload(Cart.items).selectinload(CartItem.dish), selectinload(Cart.restaurant))
        .filter(Cart.user_id == user.id)
        .first()
    )
    if cart is None:
        cart = Cart(user_id=user.id, version=1)
        db.add(cart)
        db.commit()
        return _load_cart_with_items(db, cart.id)
    return cart


def _serialize_cart(cart: Cart, user: User) -> CartResponse:
    items_out: list[CartItemResponse] = []
    subtotal = 0
    max_prep = 0

    for item in sorted(cart.items, key=lambda i: i.dish_id):
        dish = item.dish
        # Always compute current cart totals using live dish price from DB.
        unit_price = dish.price
        line_total = unit_price * item.quantity
        subtotal += line_total
        if dish.prep_minutes > max_prep:
            max_prep = dish.prep_minutes

        items_out.append(
            CartItemResponse(
                dish_id=dish.id,
                name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=dish.allergens or [],
                unit_price=unit_price,
                quantity=item.quantity,
                line_total=line_total,
                prep_minutes=dish.prep_minutes,
            )
        )

    distance_km = None
    travel_minutes = None
    prep_minutes = None
    eta_minutes = None
    restaurant_name = None
    restaurant_is_open = None

    if cart.restaurant is not None:
        restaurant_name = cart.restaurant.name
        restaurant_is_open = cart.restaurant.is_open
        if items_out:
            eta = calculate_eta(cart.restaurant, user, max_prep)
            distance_km = eta.distance_km
            travel_minutes = eta.travel_minutes
            prep_minutes = eta.prep_minutes
            eta_minutes = eta.total_minutes

    return CartResponse(
        cart_id=cart.id,
        user_id=user.id,
        restaurant_id=cart.restaurant_id,
        restaurant_name=restaurant_name,
        restaurant_is_open=restaurant_is_open,
        version=cart.version,
        items=items_out,
        item_count=sum(i.quantity for i in items_out),
        subtotal=subtotal,
        total=subtotal,
        distance_km=distance_km,
        travel_minutes=travel_minutes,
        prep_minutes=prep_minutes,
        eta_minutes=eta_minutes,
        updated_at=cart.updated_at,
    )


def view_cart(db: Session, user: User) -> CartResponse:
    cart = get_or_create_cart(db, user)
    return _serialize_cart(cart, user)


def add_item(db: Session, user: User, *, dish_id: str, quantity: int = 1) -> CartResponse:
    """Add a dish to the authenticated user's cart after enforcing all safety guardrails."""
    if quantity < 1 or quantity > MAX_ITEM_QUANTITY:
        raise ValidationFailureError(
            f"Quantity must be between 1 and {MAX_ITEM_QUANTITY}.",
            code="INVALID_QUANTITY",
        )

    dish = db.get(Dish, dish_id)
    if dish is None:
        raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")

    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None:
        raise NotFoundError(f"Restaurant '{dish.restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")

    # Deterministic backend guardrails (independent of any AI client/prompt).
    validate_restaurant_availability(restaurant)
    validate_dish_availability(dish)
    validate_diet_compatibility(dish, user.dietary_preference)
    validate_allergens(dish, user.allergens or [])

    cart = get_or_create_cart(db, user)

    if cart.restaurant_id is not None and cart.items and cart.restaurant_id != restaurant.id:
        raise ConflictError(
            f"Your cart already contains items from restaurant '{cart.restaurant_id}'. "
            "One restaurant per cart is allowed. Remove existing items before switching restaurants.",
            code="DIFFERENT_RESTAURANT_IN_CART",
            details={"current_restaurant_id": cart.restaurant_id, "requested_restaurant_id": restaurant.id},
        )

    existing_item = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing_item is not None:
        new_qty = existing_item.quantity + quantity
        if new_qty > MAX_ITEM_QUANTITY:
            raise ValidationFailureError(
                f"Total quantity for '{dish.name}' cannot exceed {MAX_ITEM_QUANTITY}.",
                code="INVALID_QUANTITY",
            )
        existing_item.quantity = new_qty
        existing_item.unit_price_snapshot = dish.price
    else:
        cart.restaurant_id = restaurant.id
        new_item = CartItem(
            cart_id=cart.id,
            dish_id=dish.id,
            quantity=quantity,
            unit_price_snapshot=dish.price,
        )
        db.add(new_item)

    cart.version += 1
    cart.updated_at = utcnow()
    db.commit()

    refreshed = _load_cart_with_items(db, cart.id)
    return _serialize_cart(refreshed, user)


def update_item_quantity(db: Session, user: User, *, dish_id: str, quantity: int) -> CartResponse:
    """Set exact quantity for a dish in the cart. quantity=0 removes the item."""
    if quantity < 0 or quantity > MAX_ITEM_QUANTITY:
        raise ValidationFailureError(
            f"Quantity must be between 0 and {MAX_ITEM_QUANTITY}.",
            code="INVALID_QUANTITY",
        )

    cart = get_or_create_cart(db, user)
    existing_item = next((i for i in cart.items if i.dish_id == dish_id), None)
    if existing_item is None:
        raise NotFoundError(f"Dish '{dish_id}' is not in your cart.", code="CART_ITEM_NOT_FOUND")

    if quantity == 0:
        db.delete(existing_item)
        db.flush()
        remaining = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
        if remaining == 0:
            cart.restaurant_id = None
    else:
        dish = db.get(Dish, dish_id)
        if dish is None:
            raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")
        restaurant = db.get(Restaurant, dish.restaurant_id)
        if restaurant is None:
            raise NotFoundError(f"Restaurant '{dish.restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")

        validate_restaurant_availability(restaurant)
        validate_dish_availability(dish)
        validate_diet_compatibility(dish, user.dietary_preference)
        validate_allergens(dish, user.allergens or [])

        existing_item.quantity = quantity
        existing_item.unit_price_snapshot = dish.price

    cart.version += 1
    cart.updated_at = utcnow()
    db.commit()

    refreshed = _load_cart_with_items(db, cart.id)
    return _serialize_cart(refreshed, user)


def remove_item(db: Session, user: User, *, dish_id: str) -> CartResponse:
    return update_item_quantity(db, user, dish_id=dish_id, quantity=0)
