from typing import Any


def ok(data: dict[str, Any]) -> dict[str, Any]:
    """Wrap a successful tool payload in a consistent JSON-serializable envelope."""
    return {"success": True, **data}


def err(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    """Wrap a safe error payload without stack traces, SQL, or secrets."""
    payload: dict[str, Any] = {"code": code, "message": message}
    if details:
        payload["details"] = details
    return {"success": False, "error": payload}

