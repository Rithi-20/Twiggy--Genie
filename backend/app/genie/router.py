import asyncio
import uuid
from typing import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.dependencies import bearer_scheme, get_current_user
from app.exceptions import UnauthorizedError
from app.genie.agent import genie_runner
from app.genie.context_service import get_ambient_context
from app.genie.events import format_sse
from app.genie.llm_factory import get_llm_status_summary
from app.models.user import User

router = APIRouter(prefix="/api/genie", tags=["Genie AI Agent"])

# Lightweight per-(user_id, conversation_id) locks prevent unsafe concurrent turns.
_conv_locks: dict[tuple[str, str], asyncio.Lock] = {}


def _get_conv_lock(user_id: str, conversation_id: str) -> asyncio.Lock:
    key = (user_id, conversation_id)
    lock = _conv_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _conv_locks[key] = lock
    return lock


class GenieChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=64)


@router.get("/status")
def genie_status() -> dict:
    """Return non-secret Genie LLM provider configuration status."""
    return {"status": "ok", "llm": get_llm_status_summary()}


@router.get("/context")
def genie_context(current_user: User = Depends(get_current_user)) -> dict:
    """Return free IST time-of-day and Open-Meteo weather context for the user's city."""
    return get_ambient_context(current_user.city)


@router.post("/chat")
async def genie_chat(
    payload: GenieChatRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    credentials=Depends(bearer_scheme),
) -> StreamingResponse:
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Missing Bearer token.", code="MISSING_TOKEN")

    bearer_token = credentials.credentials
    conversation_id = (payload.conversation_id or "").strip() or f"conv_{uuid.uuid4().hex[:16]}"
    lock = _get_conv_lock(current_user.id, conversation_id)

    async def event_stream() -> AsyncIterator[str]:
        if lock.locked():
            yield format_sse(
                "error",
                {
                    "code": "CONVERSATION_BUSY",
                    "message": "Another message is still being processed for this conversation. Please wait.",
                },
            )
            return

        async with lock:
            async for chunk in genie_runner.stream_turn(
                user_id=current_user.id,
                bearer_token=bearer_token,
                message=payload.message.strip(),
                conversation_id=conversation_id,
            ):
                if await request.is_disconnected():
                    break
                yield chunk

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

