from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.schemas.auth import (
    AuthTokenResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    ProfileUpdateRequest,
    SignupRequest,
    UserResponse,
)
from app.services import auth_service

router = APIRouter(prefix="/api", tags=["Auth & Profile"])


@router.post("/auth/signup", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> AuthTokenResponse:
    user, token = auth_service.signup_user(
        db,
        name=payload.name,
        email=payload.email,
        password=payload.password,
        city=payload.city,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
        dietary_preference=payload.dietary_preference,
        allergens=payload.allergens,
        default_budget=payload.default_budget,
    )
    return AuthTokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.post("/auth/login", response_model=AuthTokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthTokenResponse:
    user, token = auth_service.login_user(db, email=payload.email, password=payload.password)
    return AuthTokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.get("/auth/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.patch("/auth/profile", response_model=UserResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    updated = auth_service.update_profile(
        db,
        current_user,
        name=payload.name,
        city=payload.city,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
        dietary_preference=payload.dietary_preference,
        allergens=payload.allergens,
        default_budget=payload.default_budget,
    )
    return UserResponse.model_validate(updated)


@router.post("/eval/token", response_model=EvalTokenResponse, status_code=status.HTTP_201_CREATED)
def create_eval_token(payload: EvalTokenRequest, db: Session = Depends(get_db)) -> EvalTokenResponse:
    """Mandatory competition endpoint: creates a fresh isolated user and returns a signed JWT."""
    _, token = auth_service.create_eval_user_and_token(
        db,
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
    )
    return EvalTokenResponse(token=token)

