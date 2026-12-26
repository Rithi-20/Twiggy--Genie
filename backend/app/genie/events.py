import json
from typing import Any

# Required SSE event types: status, token, tool_start, tool_result, cart_update, order_update, done, error.


def format_sse(event_type: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event_type}\ndata: {payload}\n\n"

