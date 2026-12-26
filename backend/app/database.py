import ssl
from collections.abc import Generator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def _build_pg8000_ssl_config(database_url: str) -> tuple[str, ssl.SSLContext | None]:
    """Translate libpq sslmode/sslrootcert query params for pg8000.

    Matches libpq semantics:
    - verify-full / verify-ca: strict CA verification (uses sslrootcert if provided)
    - require: TLS encryption without requiring Supabase's private root CA in the OS store
    - disable: plaintext (not recommended)
    """
    parts = urlsplit(database_url)
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    sslmode = ""
    sslrootcert = ""
    kept_pairs: list[tuple[str, str]] = []

    for key, value in query_pairs:
        lower = key.lower()
        if lower == "sslmode":
            sslmode = value.strip().lower()
            continue
        if lower == "sslrootcert":
            sslrootcert = value.strip()
            continue
        kept_pairs.append((key, value))

    clean_url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept_pairs), parts.fragment))

    if not sslmode and ("supabase.co" in database_url or "supabase.com" in database_url):
        sslmode = "require"

    if sslmode in {"", "disable"}:
        return clean_url, None

    if sslmode in {"verify-full", "verify-ca"}:
        ctx = ssl.create_default_context(cafile=sslrootcert or None)
        ctx.check_hostname = sslmode == "verify-full"
        ctx.verify_mode = ssl.CERT_REQUIRED
        return clean_url, ctx

    # sslmode=require (or prefer/allow): encrypt traffic over TLS, matching libpq behavior.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return clean_url, ctx


def build_engine(database_url: str) -> Engine:
    connect_args: dict[str, Any] = {}
    engine_kwargs: dict[str, Any] = {"pool_pre_ping": True}

    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        engine_kwargs.pop("pool_pre_ping", None)
    elif database_url.startswith("postgresql+pg8000://"):
        database_url, ssl_context = _build_pg8000_ssl_config(database_url)
        if ssl_context is not None:
            connect_args["ssl_context"] = ssl_context

    eng = create_engine(database_url, connect_args=connect_args, **engine_kwargs)

    if database_url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _enable_sqlite_fks(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return eng


engine = build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(target_engine: Engine | None = None) -> None:
    # Ensure all models are imported so SQLAlchemy metadata is complete.
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=target_engine or engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

