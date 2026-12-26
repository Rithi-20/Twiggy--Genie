import contextvars
import json
from typing import Any

import anyio
from starlette.types import ASGIApp, Receive, Scope, Send

from app.database import SessionLocal
from app.exceptions import UnauthorizedError
from app.services import auth_service

# Per-request authenticated user ID scoped strictly to the current async task.
# Never stores a shared ORM instance or raw bearer token.
_current_user_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "twiggy_mcp_current_user_id",
    default=None,
)


def get_authenticated_user_id() -> str:
    """Return the authenticated user ID for the active MCP request."""
    user_id = _current_user_id.get()
    if not user_id:
        raise UnauthorizedError("Authentication required for MCP tool execution.", code="UNAUTHORIZED")
    return user_id


def _extract_bearer_token(headers: list[tuple[bytes, bytes]]) -> str | None:
    for raw_key, raw_value in headers:
        if raw_key.lower() == b"authorization":
            auth_header = raw_value.decode("latin-1").strip()
            parts = auth_header.split(" ", 1)
            if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
                return parts[1].strip()
            return ""
    return None


def _verify_token_and_get_user_id(token: str) -> str:
    """Verify JWT using the existing Phase 1 auth_service with an isolated DB session."""
    with SessionLocal() as db:
        user = auth_service.get_user_from_token(db, token)
        return user.id


async def _send_json_error(send: Send, status_code: int, code: str, message: str) -> None:
    body = json.dumps(
        {
            "success": False,
            "error": {
                "code": code,
                "message": message,
            },
        }
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"www-authenticate", b'Bearer realm="Twiggy MCP"'),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class MCPBearerAuthMiddleware:
    """Raw ASGI middleware enforcing Phase 1 JWT Bearer auth on every /mcp request.

    Why raw ASGI (instead of BaseHTTPMiddleware)? Streamable HTTP uses SSE streaming;
    BaseHTTPMiddleware buffers responses and can break streaming semantics.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Allow CORS preflight OPTIONS if a browser-based MCP client sends one.
        if scope.get("method", "").upper() == "OPTIONS":
            await self.app(scope, receive, send)
            return

        token = _extract_bearer_token(scope.get("headers", []))
        if token is None:
            await _send_json_error(
                send,
                401,
                "MISSING_TOKEN",
                "Missing Authorization: Bearer <token> header.",
            )
            return
        if token == "":
            await _send_json_error(
                send,
                401,
                "INVALID_AUTH_HEADER",
                "Authorization header must use format: Bearer <token>.",
            )
            return

        try:
            user_id = await anyio.to_thread.run_sync(_verify_token_and_get_user_id, token)
        except UnauthorizedError as exc:
            await _send_json_error(send, 401, exc.code, exc.message)
            return
        except Exception:
            # Never leak stack traces, DB errors, or token contents.
            await _send_json_error(
                send,
                500,
                "AUTH_ERROR",
                "Unable to verify authentication token.",
            )
            return

        reset_token = _current_user_id.set(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            _current_user_id.reset(reset_token)


class MCPPathDispatchMiddleware:
    """Dispatches exact /mcp and /mcp/ paths directly to the protected MCP ASGI app.

    Normalizes /mcp/ -> /mcp so both paths succeed without Starlette's 307 trailing-slash
    redirect (which breaks Streamable HTTP POST clients) and without /mcp/mcp double-prefixing.
    """

    def __init__(self, app: ASGIApp, mcp_app: ASGIApp, canonical_path: str = "/mcp") -> None:
        self.app = app
        self.mcp_app = mcp_app
        self.canonical_path = canonical_path
        self.accepted_paths = frozenset({canonical_path, canonical_path + "/"})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") in self.accepted_paths:
            if scope["path"] != self.canonical_path:
                scope = dict(scope)
                scope["path"] = self.canonical_path
                scope["raw_path"] = self.canonical_path.encode("ascii")
            await self.mcp_app(scope, receive, send)
            return
        await self.app(scope, receive, send)


def format_error(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    error_obj: dict[str, Any] = {"code": code, "message": message}
    if details:
        error_obj["details"] = details
    return {"success": False, "error": error_obj}
