import asyncio
import json
from typing import AsyncIterator

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.dependencies import get_current_user
from app.exceptions import CommerceError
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


@router.get("/preferences")
def get_order_preferences(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return past-order preference memory (G2) for the authenticated user."""
    prefs = order_service.get_user_order_preferences(db, current_user)
    return prefs or {"total_orders": 0, "top_restaurant": None, "usual_dishes": [], "summary": ""}


@router.get("/{order_id}/stream")
async def stream_order_status(
    order_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Push live simulated order-status transitions over SSE (G3).

    Authenticates strictly via Authorization: Bearer <jwt> (never query-string tokens).
    Emits `order_status` whenever the status changes and `done` on DELIVERED/CANCELLED.
    """
    user_id = current_user.id

    def _fetch_order() -> tuple[dict | None, dict | None]:
        with SessionLocal() as db:
            user = db.get(User, user_id)
            if user is None:
                return None, {"code": "UNAUTHORIZED", "message": "User not found."}
            try:
                order = order_service.track_order(db, user, order_id=order_id)
                return order.model_dump(mode="json"), None
            except CommerceError as exc:
                return None, {"code": exc.code, "message": exc.message}

    async def event_stream() -> AsyncIterator[str]:
        last_status: str | None = None
        try:
            # Cap total stream iterations (~1 hour at 3s poll) so connections never leak.
            for tick in range(1200):
                if await request.is_disconnected():
                    break
                order_data, err_data = await asyncio.to_thread(_fetch_order)
                if err_data is not None:
                    yield f"event: error\ndata: {json.dumps(err_data)}\n\n"
                    return
                assert order_data is not None
                current_status = order_data["status"]
                if current_status != last_status:
                    last_status = current_status
                    yield f"event: order_status\ndata: {json.dumps(order_data, default=str)}\n\n"
                elif tick % 5 == 0:
                    # Periodic SSE comment keeps proxies/dev servers from closing idle chunks.
                    yield ": keep-alive\n\n"
                if current_status in ("DELIVERED", "CANCELLED"):
                    yield f"event: done\ndata: {json.dumps({'order_id': order_id, 'status': current_status})}\n\n"
                    return
                await asyncio.sleep(3)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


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

