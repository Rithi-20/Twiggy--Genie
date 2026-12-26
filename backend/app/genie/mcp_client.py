import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from app.config import settings


class MCPClientError(Exception):
    """Raised when connecting to or executing a tool on the remote MCP server fails."""

    def __init__(self, message: str, code: str = "MCP_CLIENT_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def mcp_tools_to_openai_schema(tools: list[Any]) -> list[dict[str, Any]]:
    """Convert discovered MCP Tool definitions to OpenAI-compatible function tool schemas."""
    schemas: list[dict[str, Any]] = []
    for tool in tools:
        # mcp 2.x uses snake_case `input_schema`; older versions used `inputSchema`.
        raw_schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None) or {"type": "object", "properties": {}}
        props = dict(raw_schema.get("properties") or {})
        # Defense in depth: never expose user_id to the LLM even if a tool ever defined it.
        props.pop("user_id", None)
        required = [r for r in (raw_schema.get("required") or []) if r != "user_id"]

        clean_schema: dict[str, Any] = {
            "type": "object",
            "properties": props,
        }
        if required:
            clean_schema["required"] = required

        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": clean_schema,
                },
            }
        )
    return schemas


def parse_mcp_tool_result(result: Any) -> dict[str, Any]:
    """Parse an MCP CallToolResult into a JSON-compatible dictionary."""
    if getattr(result, "structured_content", None) is not None and isinstance(result.structured_content, dict):
        return result.structured_content

    content = getattr(result, "content", None) or []
    is_error = bool(getattr(result, "is_error", False) or getattr(result, "isError", False))

    text_parts: list[str] = []
    for block in content:
        text = getattr(block, "text", None)
        if text is not None:
            text_parts.append(str(text))

    joined = "\n".join(text_parts).strip()
    if joined:
        try:
            parsed = json.loads(joined)
            if isinstance(parsed, dict):
                return parsed
            return {"success": not is_error, "result": parsed}
        except json.JSONDecodeError:
            if is_error:
                return {"success": False, "error": {"code": "MCP_TOOL_ERROR", "message": joined}}
            return {"success": True, "text": joined}

    if is_error:
        return {"success": False, "error": {"code": "MCP_TOOL_ERROR", "message": "MCP tool returned an error."}}
    return {"success": True}


def summarize_tool_result(tool_name: str, result: dict[str, Any]) -> str:
    """Produce a short, safe human-readable summary for the Tool Execution Trace UI."""
    if not result.get("success", False):
        err_obj = result.get("error") or {}
        return f"Blocked ({err_obj.get('code', 'ERROR')}): {err_obj.get('message', 'Tool failed')}"[:160]

    if tool_name == "search_restaurants":
        count = len(result.get("restaurants") or [])
        return f"Found {count} restaurant(s) (total matching: {result.get('total', count)})"
    if tool_name == "get_menu":
        rest = result.get("restaurant") or {}
        return f"Loaded {result.get('total_dishes', 0)} safe dish(es) from {rest.get('name', rest.get('restaurant_id', 'restaurant'))}"
    if tool_name == "add_to_cart":
        cart = result.get("cart") or {}
        return f"Cart updated: {cart.get('item_count', 0)} item(s), total ₹{cart.get('total', 0)}"
    if tool_name == "view_cart":
        if result.get("is_empty"):
            return "Cart is empty"
        cart = result.get("cart") or {}
        return f"{cart.get('item_count', 0)} item(s), total ₹{cart.get('total', 0)}"
    if tool_name == "preview_order":
        hv = " (high-value confirmation required)" if result.get("requires_high_value_confirmation") else ""
        return f"Preview ready: ₹{result.get('final_amount', 0)}{hv}"
    if tool_name == "place_order":
        return f"Order placed ({result.get('order_id', '')}): ₹{result.get('final_amount', 0)}"
    if tool_name == "track_order":
        return f"Status: {result.get('status', 'UNKNOWN')} (ETA {result.get('eta_minutes', '?')}m)"
    if tool_name == "cancel_order":
        return f"Order cancelled ({result.get('status', 'CANCELLED')})"
    return "Completed"


def _describe_exception(exc: BaseException) -> str:
    """Unwrap ExceptionGroup/BaseExceptionGroup into concise safe type/message without secrets."""
    if hasattr(exc, "exceptions") and getattr(exc, "exceptions"):
        inner = getattr(exc, "exceptions")[0]
        return _describe_exception(inner)
    msg = str(exc).strip()
    if msg:
        # Defensive redaction if a header value ever appeared in an error string.
        if "bearer " in msg.lower():
            return type(exc).__name__
        return f"{type(exc).__name__}: {msg[:200]}"
    return type(exc).__name__


class TwiggyMCPClientAdapter:
    """Per-request authenticated Streamable HTTP client for the existing /mcp server.

    Never caches one shared client across users and never logs raw bearer tokens.
    """

    def __init__(self, *, bearer_token: str, mcp_url: str | None = None) -> None:
        self._bearer_token = bearer_token
        self._mcp_url = mcp_url or settings.mcp_server_url

    @asynccontextmanager
    async def session(self) -> AsyncIterator[ClientSession]:
        headers = {"Authorization": f"Bearer {self._bearer_token}"}
        connected = False
        try:
            async with create_mcp_http_client(headers=headers) as http_client:
                async with streamable_http_client(self._mcp_url, http_client=http_client) as streams:
                    read_s, write_s = streams[0], streams[1]
                    async with ClientSession(read_s, write_s) as client_session:
                        await client_session.initialize()
                        connected = True
                        yield client_session
        except Exception as exc:
            # Never disguise exceptions raised by the caller's body (e.g. LLMProviderError)
            # as MCP connection failures.
            if connected:
                raise
            # Never include bearer token or authorization headers in error messages.
            raise MCPClientError(
                f"Failed to connect to Twiggy MCP server at {self._mcp_url}: {_describe_exception(exc)}",
                code="MCP_CONNECTION_ERROR",
            ) from exc

    @staticmethod
    async def list_tools(session: ClientSession) -> list[dict[str, Any]]:
        result = await session.list_tools()
        return mcp_tools_to_openai_schema(result.tools)

    @staticmethod
    async def call_tool(session: ClientSession, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        # Strip any LLM-supplied user_id defensively.
        safe_args = {k: v for k, v in (arguments or {}).items() if k != "user_id"}
        try:
            raw = await session.call_tool(name, safe_args)
            return parse_mcp_tool_result(raw)
        except Exception as exc:
            return {
                "success": False,
                "error": {
                    "code": "MCP_CALL_FAILED",
                    "message": f"Tool '{name}' failed: {type(exc).__name__}",
                },
            }

