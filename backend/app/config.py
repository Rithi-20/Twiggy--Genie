import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env")
load_dotenv(PROJECT_ROOT / ".env")


def _normalize_database_url(url: str) -> str:
    # Some providers (including older Supabase snippets) use postgres://
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


@dataclass(frozen=True)
class Settings:
    database_url: str
    jwt_secret: str
    jwt_algorithm: str
    access_token_expire_minutes: int
    confirmation_expire_minutes: int
    high_value_threshold: int
    average_delivery_speed_kmh: float
    order_accepted_seconds: int
    order_preparing_seconds: int
    order_out_for_delivery_seconds: int
    order_delivered_seconds: int
    order_simulator_mode: str
    order_simulator_scale: float
    cors_origins: tuple[str, ...]
    mcp_server_url: str
    llm_provider: str
    llm_model: str
    llm_temperature: float
    huggingface_api_key: str
    gemini_api_key: str
    groq_api_key: str
    genie_max_tool_iterations: int
    dataset_dir: Path


def _safe_simulator_mode(raw: str) -> str:
    mode = raw.strip().lower()
    return mode if mode in {"dynamic", "fixed"} else "dynamic"


def _safe_simulator_scale(raw: str) -> float:
    try:
        val = float(raw)
        if val <= 0 or val != val or val == float("inf"):
            return 1.0
        return val
    except (TypeError, ValueError):
        return 1.0


def load_settings() -> Settings:
    raw_db_url = os.getenv("DATABASE_URL", "").strip()
    if not raw_db_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Copy backend/.env.example to backend/.env "
            "and configure your PostgreSQL/Supabase connection string."
        )

    jwt_secret = os.getenv("JWT_SECRET", "").strip()
    if not jwt_secret:
        raise RuntimeError(
            "JWT_SECRET is not set. Set a strong random secret in backend/.env."
        )

    return Settings(
        database_url=_normalize_database_url(raw_db_url),
        jwt_secret=jwt_secret,
        jwt_algorithm=os.getenv("JWT_ALGORITHM", "HS256"),
        access_token_expire_minutes=int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "1440")),
        confirmation_expire_minutes=int(os.getenv("CONFIRMATION_EXPIRE_MINUTES", "5")),
        high_value_threshold=int(os.getenv("HIGH_VALUE_THRESHOLD", "2000")),
        average_delivery_speed_kmh=float(os.getenv("AVERAGE_DELIVERY_SPEED_KMH", "25")),
        order_accepted_seconds=int(os.getenv("ORDER_ACCEPTED_SECONDS", "10")),
        order_preparing_seconds=int(os.getenv("ORDER_PREPARING_SECONDS", "20")),
        order_out_for_delivery_seconds=int(os.getenv("ORDER_OUT_FOR_DELIVERY_SECONDS", "40")),
        order_delivered_seconds=int(os.getenv("ORDER_DELIVERED_SECONDS", "60")),
        order_simulator_mode=_safe_simulator_mode(os.getenv("ORDER_SIMULATOR_MODE", "dynamic")),
        order_simulator_scale=_safe_simulator_scale(os.getenv("ORDER_SIMULATOR_SCALE", "1.0")),
        cors_origins=tuple(
            o.strip()
            for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
            if o.strip()
        ),
        mcp_server_url=os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8000/mcp").strip(),
        llm_provider=os.getenv("LLM_PROVIDER", "huggingface").strip().lower(),
        llm_model=os.getenv("LLM_MODEL", "").strip(),
        llm_temperature=float(os.getenv("LLM_TEMPERATURE", "0")),
        huggingface_api_key=os.getenv("HUGGINGFACE_API_KEY", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        genie_max_tool_iterations=max(1, min(12, int(os.getenv("GENIE_MAX_TOOL_ITERATIONS", "6")))),
        dataset_dir=Path(os.getenv("DATASET_DIR", str(PROJECT_ROOT / "dataset"))),
    )


settings = load_settings()

