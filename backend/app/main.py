import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import settings
from app.database import engine, init_db
from app.exceptions import CommerceError
from app.genie.router import router as genie_router
from app.mcp import create_mcp_app, mcp_session_manager
from app.mcp.auth import MCPPathDispatchMiddleware
from app.routes import auth, cart, group_orders, orders, restaurants

logger = logging.getLogger("twiggy")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Safely ensure newly added tables (e.g. group_orders) exist without altering existing rows.
    try:
        init_db()
    except Exception:
        logger.exception("Non-fatal init_db check failed during startup")
    # Manage the MCP Streamable HTTP session manager inside FastAPI's lifespan.
    async with mcp_session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Commerce & MCP Backend",
    description=(
        "Phase 1 Commerce REST API and Phase 2 Remote MCP Server (/mcp over Streamable HTTP) "
        "for Twiggy Genie (India AI Open Round 2). Provides authenticated food discovery, "
        "deterministic dietary/allergen guardrails, cart versioning, order preview confirmations, "
        "high-value (> INR 2,000) acknowledgement, and elapsed-time order status simulation."
    ),
    version="2.0.0",
    lifespan=lifespan,
)


@app.exception_handler(CommerceError)
async def commerce_error_handler(_request: Request, exc: CommerceError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        },
    )


@app.exception_handler(RequestValidationError)
async def request_validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": {
                "code": "REQUEST_VALIDATION_ERROR",
                "message": "Invalid request payload or query parameters.",
                "details": {"issues": exc.errors()},
            }
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled server error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected error occurred.",
                "details": {},
            }
        },
    )


@app.get("/health", tags=["Health"])
def health_check() -> JSONResponse:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return JSONResponse(status_code=200, content={"status": "ok", "database": "connected"})
    except Exception:
        logger.exception("Health check database ping failed")
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "database": "disconnected"},
        )


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(group_orders.router)
app.include_router(genie_router)

# Route exact /mcp and /mcp/ paths directly to the JWT-protected MCP Streamable HTTP app.
app.add_middleware(MCPPathDispatchMiddleware, mcp_app=create_mcp_app(), canonical_path="/mcp")

