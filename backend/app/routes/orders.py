from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.schemas.order import (
    HighValueAckRequest,
    HighValueAckResponse,
    OrderCancelResponse,
    OrderListItemResponse,
    OrderPreviewResponse,
    OrderResponse,
    PlaceOrderRequest,
)
from app.services import order_service

router = APIRouter(prefix="/api/orders", tags=["Orders"])


@router.post("/preview", response_model=OrderPreviewResponse)
def preview_order(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewResponse:
    return order_service.preview_order(db, current_user)


@router.post(
    "/confirmations/{confirmation_id}/acknowledge-high-value",
    response_model=HighValueAckResponse,
)
def acknowledge_high_value(
    confirmation_id: str,
    payload: HighValueAckRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> HighValueAckResponse:
    return order_service.acknowledge_high_value_order(
        db,
        current_user,
        confirmation_id=confirmation_id,
        acknowledged=payload.acknowledged,
        expected_total=payload.expected_total,
    )


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def place_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    return order_service.place_order(
        db,
        current_user,
        confirmation_id=payload.confirmation_id,
        delivery_address=payload.delivery_address,
    )


@router.get("", response_model=list[OrderListItemResponse])
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderListItemResponse]:
    return order_service.list_orders(db, current_user)


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    return order_service.track_order(db, current_user, order_id=order_id)


@router.post("/{order_id}/cancel", response_model=OrderCancelResponse)
def cancel_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderCancelResponse:
    return order_service.cancel_order(db, current_user, order_id=order_id)

