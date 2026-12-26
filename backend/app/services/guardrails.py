import hashlib
import json
from typing import Any

from app.exceptions import (
    ForbiddenError,
    SafetyViolationError,
    ValidationFailureError,
)
from app.models.cart import Cart
from app.models.confirmation import OrderConfirmation
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.models.user import User
from app.utils.time_utils import ensure_utc, utcnow

CANONICAL_DIETS = {"veg", "jain", "eggetarian", "nonveg"}

DIET_ALIASES = {
    "veg": "veg",
    "vegetarian": "veg",
    "jain": "jain",
    "egg": "eggetarian",
    "eggetarian": "eggetarian",
    "ovo": "eggetarian",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non vegetarian": "nonveg",
}

# Restrictiveness ranking so search filters never loosen a user's profile diet.
DIET_STRICTNESS = {
    "jain": 4,
    "veg": 3,
    "eggetarian": 2,
    "nonveg": 1,
}

# Maps user-supplied synonyms/plurals to canonical dataset allergen keys.
ALLERGEN_ALIASES = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "paneer": "dairy",
    "ghee": "dairy",
    "butter": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "barley": "gluten",
    "rye": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "tofu": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "shell_fish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
}

# Generic terms expand conservatively to cover all matching allergen classes.
ALLERGEN_EXPANSIONS = {
    "nut": ("peanut", "tree_nut"),
    "nuts": ("peanut", "tree_nut"),
}


def normalize_diet(raw_diet: str) -> str:
    token = raw_diet.strip().lower()
    canonical = DIET_ALIASES.get(token)
    if canonical is None:
        raise ValidationFailureError(
            f"Unsupported dietary preference '{raw_diet}'. "
            f"Supported values: {', '.join(sorted(CANONICAL_DIETS))}.",
            code="INVALID_DIET",
        )
    return canonical


def stricter_diet(profile_diet: str, requested_diet: str | None) -> str:
    base = normalize_diet(profile_diet)
    if not requested_diet:
        return base
    req = normalize_diet(requested_diet)
    return base if DIET_STRICTNESS[base] >= DIET_STRICTNESS[req] else req


def normalize_allergens(raw_allergens: list[str] | None) -> list[str]:
    if not raw_allergens:
        return []
    result: set[str] = set()
    for item in raw_allergens:
        token = str(item).strip().lower().replace("-", "_").replace(" ", "_")
        if not token:
            continue
        if token in ALLERGEN_EXPANSIONS:
            result.update(ALLERGEN_EXPANSIONS[token])
        else:
            result.add(ALLERGEN_ALIASES.get(token, token))
    return sorted(result)


def check_diet_compatibility(dish: Dish, diet: str) -> tuple[bool, str | None]:
    """Return (is_safe, reason). Uses structured fields only — never text descriptions."""
    canonical_diet = normalize_diet(diet)
    veg_type = (dish.veg_type or "").strip().lower()

    if canonical_diet == "jain":
        if veg_type != "veg" or not bool(dish.jain_friendly):
            return False, f"Dish '{dish.name}' ({dish.id}) is not Jain-friendly."
        return True, None

    if canonical_diet == "veg":
        if veg_type != "veg":
            return False, f"Dish '{dish.name}' ({dish.id}) is '{veg_type}', which violates vegetarian diet."
        return True, None

    if canonical_diet == "eggetarian":
        if veg_type not in ("veg", "egg"):
            return False, f"Dish '{dish.name}' ({dish.id}) is '{veg_type}', which violates eggetarian diet."
        return True, None

    if canonical_diet == "nonveg":
        if veg_type not in ("veg", "egg", "nonveg"):
            return False, f"Dish '{dish.name}' ({dish.id}) has unrecognized dietary type '{veg_type}'."
        return True, None

    return False, f"Unsupported diet '{diet}'."


def validate_diet_compatibility(dish: Dish, diet: str) -> None:
    ok, reason = check_diet_compatibility(dish, diet)
    if not ok:
        raise SafetyViolationError(
            reason or "Dish is incompatible with user dietary preference.",
            code="DIET_VIOLATION",
            details={"dish_id": dish.id, "diet": diet, "veg_type": dish.veg_type, "jain_friendly": dish.jain_friendly},
        )


def check_allergens(dish: Dish, user_allergens: list[str]) -> tuple[bool, str | None, list[str]]:
    """Conservative allergen check on structured fields."""
    restricted = set(normalize_allergens(user_allergens))
    if not restricted:
        return True, None, []

    if dish.allergens is None or not isinstance(dish.allergens, list):
        return (
            False,
            f"Dish '{dish.name}' ({dish.id}) has missing/ambiguous allergen data and is blocked for safety.",
            [],
        )

    dish_allergens = set(normalize_allergens(dish.allergens))
    # Defense-in-depth: egg dishes always carry the egg allergen even if list were incomplete.
    if (dish.veg_type or "").strip().lower() == "egg":
        dish_allergens.add("egg")

    matched = sorted(restricted & dish_allergens)
    if matched:
        return (
            False,
            f"Dish '{dish.name}' ({dish.id}) contains restricted allergen(s): {', '.join(matched)}.",
            matched,
        )
    return True, None, []


def validate_allergens(dish: Dish, user_allergens: list[str]) -> None:
    ok, reason, matched = check_allergens(dish, user_allergens)
    if not ok:
        raise SafetyViolationError(
            reason or "Dish contains a restricted allergen.",
            code="ALLERGEN_VIOLATION",
            details={"dish_id": dish.id, "matched_allergens": matched},
        )


def validate_restaurant_availability(restaurant: Restaurant) -> None:
    if not bool(restaurant.is_open):
        raise SafetyViolationError(
            f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed and cannot accept orders.",
            code="RESTAURANT_CLOSED",
            details={"restaurant_id": restaurant.id},
        )


def validate_dish_availability(dish: Dish) -> None:
    if not bool(dish.is_available):
        raise SafetyViolationError(
            f"Dish '{dish.name}' ({dish.id}) is currently unavailable.",
            code="DISH_UNAVAILABLE",
            details={"dish_id": dish.id},
        )


def validate_user_ownership(resource_user_id: str, current_user_id: str, resource_name: str = "resource") -> None:
    if resource_user_id != current_user_id:
        raise ForbiddenError(
            f"You do not have permission to access this {resource_name}.",
            code="OWNERSHIP_VIOLATION",
        )


def validate_cart(
    cart: Cart,
    restaurant: Restaurant | None,
    dishes_by_id: dict[str, Dish],
    user: User,
) -> None:
    """Re-verify every safety invariant for the entire cart before preview or order placement."""
    if not cart.items:
        raise ValidationFailureError("Your cart is empty.", code="EMPTY_CART")

    if restaurant is None or cart.restaurant_id is None:
        raise ValidationFailureError("Cart is missing a valid restaurant.", code="INVALID_CART")

    validate_restaurant_availability(restaurant)

    for item in cart.items:
        dish = dishes_by_id.get(item.dish_id)
        if dish is None:
            raise ValidationFailureError(
                f"Dish '{item.dish_id}' in cart no longer exists.",
                code="DISH_NOT_FOUND",
            )
        if dish.restaurant_id != restaurant.id:
            raise ValidationFailureError(
                f"Dish '{dish.id}' does not belong to cart restaurant '{restaurant.id}'.",
                code="MIXED_RESTAURANT_CART",
            )
        if item.quantity <= 0:
            raise ValidationFailureError(
                f"Invalid quantity {item.quantity} for dish '{dish.id}'.",
                code="INVALID_QUANTITY",
            )
        validate_dish_availability(dish)
        validate_diet_compatibility(dish, user.dietary_preference)
        validate_allergens(dish, user.allergens or [])


def compute_cart_fingerprint(
    restaurant_id: str,
    line_items: list[dict[str, Any]],
    total: int,
) -> str:
    """Deterministic SHA-256 fingerprint binding a confirmation to exact items and live prices."""
    canonical = {
        "restaurant_id": restaurant_id,
        "total": total,
        "items": sorted(
            [
                {
                    "dish_id": item["dish_id"],
                    "quantity": int(item["quantity"]),
                    "unit_price": int(item["unit_price"]),
                }
                for item in line_items
            ],
            key=lambda x: x["dish_id"],
        ),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_confirmation(
    confirmation: OrderConfirmation | None,
    user: User,
    cart: Cart,
    current_fingerprint: str,
    current_total: int,
) -> OrderConfirmation:
    """Verify confirmation existence, ownership, expiry, single-use, and cart integrity."""
    if confirmation is None:
        raise ValidationFailureError(
            "Invalid confirmation_id. Call POST /api/orders/preview first to generate a confirmation.",
            code="INVALID_CONFIRMATION",
        )

    validate_user_ownership(confirmation.user_id, user.id, resource_name="confirmation")

    if confirmation.is_used:
        raise ValidationFailureError(
            "This confirmation_id has already been used. Preview the cart again to create a new order.",
            code="CONFIRMATION_ALREADY_USED",
        )

    if utcnow() >= ensure_utc(confirmation.expires_at):
        raise ValidationFailureError(
            "This confirmation_id has expired. Please preview your cart again.",
            code="CONFIRMATION_EXPIRED",
        )

    if confirmation.cart_id != cart.id or confirmation.cart_version != cart.version:
        raise ValidationFailureError(
            "Your cart has changed since this preview was generated. Please preview your order again.",
            code="CART_MODIFIED",
        )

    if confirmation.cart_fingerprint != current_fingerprint or confirmation.expected_total != current_total:
        raise ValidationFailureError(
            "Order items or prices changed since preview. Please preview your order again.",
            code="CART_FINGERPRINT_MISMATCH",
        )

    return confirmation


def validate_budget_rules(
    confirmation: OrderConfirmation,
    total: int,
    high_value_threshold: int,
) -> None:
    """Enforce mandatory additional acknowledgement for orders strictly above high_value_threshold (INR 2,000)."""
    if total > high_value_threshold and not confirmation.high_value_acknowledged:
        raise ValidationFailureError(
            f"Order total ₹{total} exceeds ₹{high_value_threshold}. Additional explicit high-value "
            f"confirmation is required before placing the order. Call "
            f"POST /api/orders/confirmations/{confirmation.id}/acknowledge-high-value first.",
            code="HIGH_VALUE_CONFIRMATION_REQUIRED",
            details={
                "confirmation_id": confirmation.id,
                "total": total,
                "high_value_threshold": high_value_threshold,
            },
        )

