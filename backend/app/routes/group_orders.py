from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.schemas.cart import CartResponse
from app.services import group_order_service

router = APIRouter(prefix="/api/groups", tags=["Group Orders"])


class CreateGroupRequest(BaseModel):
    restaurant_id: str = Field(..., min_length=1, max_length=32)


class AddGroupItemRequest(BaseModel):
    member_name: str = Field(..., min_length=1, max_length=80)
    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=20)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_group(
    payload: CreateGroupRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return group_order_service.create_group_order(db, current_user, restaurant_id=payload.restaurant_id)


@router.get("/{code}")
def get_group(code: str, db: Session = Depends(get_db)) -> dict:
    """Public read endpoint for anyone with the shareable group code (exposes no user secrets)."""
    return group_order_service.get_group_order(db, code=code, include_menu=True)


@router.post("/{code}/items", status_code=status.HTTP_201_CREATED)
def add_item_to_group(code: str, payload: AddGroupItemRequest, db: Session = Depends(get_db)) -> dict:
    """Friends with the shared link can add items without creating an account."""
    return group_order_service.add_group_item(
        db,
        code=code,
        member_name=payload.member_name,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
    )


@router.delete("/{code}/items/{item_id}")
def delete_item_from_group(code: str, item_id: str, db: Session = Depends(get_db)) -> dict:
    return group_order_service.remove_group_item(db, code=code, item_id=item_id)


@router.post("/{code}/checkout", response_model=CartResponse)
def checkout_group(
    code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    """Host-only: merge all friends' items into the host's cart for normal preview & confirmation."""
    return group_order_service.checkout_group_to_host_cart(db, current_user, code=code)
