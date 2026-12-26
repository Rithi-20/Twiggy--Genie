from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]


class SignupRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    city: str = Field(default="Bengaluru", min_length=2, max_length=64)
    delivery_address: str | None = Field(default=None, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90, le=90)
    delivery_lng: float | None = Field(default=None, ge=-180, le=180)
    dietary_preference: str = Field(default="veg")
    allergens: list[str] = Field(default_factory=list)
    default_budget: int | None = Field(default=None, gt=0, le=100000)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: str | None = Field(default=None, min_length=2, max_length=64)
    delivery_address: str | None = Field(default=None, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90, le=90)
    delivery_lng: float | None = Field(default=None, ge=-180, le=180)
    dietary_preference: str | None = Field(default=None)
    allergens: list[str] | None = Field(default=None)
    default_budget: int | None = Field(default=None, gt=0, le=100000)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    email: str
    city: str
    delivery_address: str | None
    delivery_lat: float | None
    delivery_lng: float | None
    dietary_preference: str
    allergens: list[str]
    default_budget: int | None
    is_eval_user: bool
    created_at: datetime


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class EvalTokenRequest(BaseModel):
    diet: str = Field(..., description="One of: veg, jain, eggetarian, nonveg")
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", min_length=2, max_length=64)
    budget: int | None = Field(default=None, gt=0, le=100000)
    delivery_address: str | None = Field(default=None, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90, le=90)
    delivery_lng: float | None = Field(default=None, ge=-180, le=180)


class EvalTokenResponse(BaseModel):
    token: str

