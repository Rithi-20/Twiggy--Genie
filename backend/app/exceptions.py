from typing import Any


class CommerceError(Exception):
    """Base error raised by the commerce service layer.

    Keeping typed domain errors independent of FastAPI allows both REST routes
    and the future Phase 2 MCP server to reuse the same services cleanly.
    """

    def __init__(
        self,
        message: str,
        code: str = "COMMERCE_ERROR",
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


class ValidationFailureError(CommerceError):
    def __init__(self, message: str, code: str = "VALIDATION_ERROR", details: dict[str, Any] | None = None) -> None:
        super().__init__(message=message, code=code, status_code=400, details=details)


class UnauthorizedError(CommerceError):
    def __init__(self, message: str = "Authentication required", code: str = "UNAUTHORIZED") -> None:
        super().__init__(message=message, code=code, status_code=401)


class ForbiddenError(CommerceError):
    def __init__(self, message: str, code: str = "FORBIDDEN", details: dict[str, Any] | None = None) -> None:
        super().__init__(message=message, code=code, status_code=403, details=details)


class NotFoundError(CommerceError):
    def __init__(self, message: str, code: str = "NOT_FOUND") -> None:
        super().__init__(message=message, code=code, status_code=404)


class ConflictError(CommerceError):
    def __init__(self, message: str, code: str = "CONFLICT", details: dict[str, Any] | None = None) -> None:
        super().__init__(message=message, code=code, status_code=409, details=details)


class SafetyViolationError(CommerceError):
    """Raised when a guardrail blocks an unsafe dietary, allergen, or restaurant action."""

    def __init__(self, message: str, code: str = "SAFETY_VIOLATION", details: dict[str, Any] | None = None) -> None:
        super().__init__(message=message, code=code, status_code=422, details=details)

