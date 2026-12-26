from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class GenieState(TypedDict):
    """Typed LangGraph state scoped to one authenticated user and conversation."""

    messages: Annotated[list[BaseMessage], add_messages]
    user_id: str
    conversation_id: str
    user_message: str
    iterations: int
    max_iterations: int
    tool_events: list[dict[str, Any]]
    latest_cart: dict[str, Any] | None
    latest_order: dict[str, Any] | None
    pending_preview: dict[str, Any] | None
    token_usage: dict[str, int]

