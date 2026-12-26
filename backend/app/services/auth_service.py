import secrets
import uuid
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy.orm import Session

from app.config import settings
from app.exceptions import ConflictError, UnauthorizedError, ValidationFailureError
from app.models.user import User
from app.services.guardrails import normalize_allergens, normalize_diet
from app.utils.time_utils import utcnow

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return _password_hasher.verify(hashed_password, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(user: User) -> str:
    now = utcnow()
    expires = now + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": user.id,
        "email": user.email,
        "is_eval": user.is_eval_user,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Access token has expired.", code="TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Invalid access token.", code="INVALID_TOKEN") from exc


def get_user_from_token(db: Session, token: str) -> User:
    payload = decode_access_token(token)
    user_id = payload.get("sub")
    if not user_id:
        raise UnauthorizedError("Token is missing subject claim.", code="INVALID_TOKEN")

    user = db.get(User, str(user_id))
    if user is None:
        raise UnauthorizedError("User associated with token no longer exists.", code="USER_NOT_FOUND")
    return user


def signup_user(
    db: Session,
    *,
    name: str,
    email: str,
    password: str,
    city: str = "Bengaluru",
    delivery_address: str | None = None,
    delivery_lat: float | None = None,
    delivery_lng: float | None = None,
    dietary_preference: str = "veg",
    allergens: list[str] | None = None,
    default_budget: int | None = None,
) -> tuple[User, str]:
    normalized_email = email.strip().lower()
    if "@" not in normalized_email or "." not in normalized_email.split("@")[-1]:
        raise ValidationFailureError("Please provide a valid email address.", code="INVALID_EMAIL")

    existing = db.query(User).filter(User.email == normalized_email).first()
    if existing is not None:
        raise ConflictError("An account with this email already exists.", code="EMAIL_EXISTS")

    diet = normalize_diet(dietary_preference)
    norm_allergens = normalize_allergens(allergens)

    user = User(
        name=name.strip(),
        email=normalized_email,
        hashed_password=hash_password(password),
        city=city.strip(),
        delivery_address=delivery_address.strip() if delivery_address else f"{city.strip()} City Center",
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        dietary_preference=diet,
        allergens=norm_allergens,
        default_budget=default_budget,
        is_eval_user=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, create_access_token(user)


def login_user(db: Session, *, email: str, password: str) -> tuple[User, str]:
    normalized_email = email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    if user is None or not verify_password(password, user.hashed_password):
        raise UnauthorizedError("Invalid email or password.", code="INVALID_CREDENTIALS")
    return user, create_access_token(user)


def update_profile(
    db: Session,
    user: User,
    *,
    name: str | None = None,
    city: str | None = None,
    delivery_address: str | None = None,
    delivery_lat: float | None = None,
    delivery_lng: float | None = None,
    dietary_preference: str | None = None,
    allergens: list[str] | None = None,
    default_budget: int | None = None,
) -> User:
    if name is not None:
        user.name = name.strip()
    if city is not None:
        user.city = city.strip()
    if delivery_address is not None:
        user.delivery_address = delivery_address.strip()
    if delivery_lat is not None:
        user.delivery_lat = delivery_lat
    if delivery_lng is not None:
        user.delivery_lng = delivery_lng
    if dietary_preference is not None:
        user.dietary_preference = normalize_diet(dietary_preference)
    if allergens is not None:
        user.allergens = normalize_allergens(allergens)
    if default_budget is not None:
        user.default_budget = default_budget

    db.commit()
    db.refresh(user)
    return user


def create_eval_user_and_token(
    db: Session,
    *,
    diet: str,
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
    delivery_address: str | None = None,
    delivery_lat: float | None = None,
    delivery_lng: float | None = None,
) -> tuple[User, str]:
    """Create a fresh isolated evaluation user for every /api/eval/token request."""
    canonical_diet = normalize_diet(diet)
    norm_allergens = normalize_allergens(allergens)
    unique_id = str(uuid.uuid4())
    clean_city = city.strip()

    user = User(
        id=unique_id,
        name=f"Eval User {unique_id[:8]}",
        email=f"eval-{unique_id}@twiggy.local",
        hashed_password=hash_password(secrets.token_urlsafe(24)),
        city=clean_city,
        delivery_address=delivery_address.strip() if delivery_address else f"{clean_city} City Center",
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        dietary_preference=canonical_diet,
        allergens=norm_allergens,
        default_budget=budget,
        is_eval_user=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, create_access_token(user)

