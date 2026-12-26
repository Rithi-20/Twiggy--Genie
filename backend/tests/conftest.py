import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Create an isolated temporary SQLite database for tests before importing app modules.
_TMP_DIR = tempfile.mkdtemp(prefix="twiggy_test_")
_TEST_DB_PATH = Path(_TMP_DIR) / "test_twiggy.db"

os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET"] = "test-secret-for-automated-tests-only-not-production"
os.environ["CONFIRMATION_EXPIRE_MINUTES"] = "5"
os.environ["HIGH_VALUE_THRESHOLD"] = "2000"
os.environ["ORDER_SIMULATOR_MODE"] = "fixed"
os.environ["ORDER_ACCEPTED_SECONDS"] = "10"
os.environ["ORDER_PREPARING_SECONDS"] = "20"
os.environ["ORDER_OUT_FOR_DELIVERY_SECONDS"] = "40"
os.environ["ORDER_DELIVERED_SECONDS"] = "60"

from app.database import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from scripts.seed import seed_database  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded_test_db():
    init_db()
    with SessionLocal() as db:
        stats = seed_database(db, PROJECT_ROOT / "dataset")
    assert stats["restaurants_inserted"] == 120
    assert stats["dishes_inserted"] == 3000
    assert stats["restaurants_skipped"] == 0
    assert stats["dishes_skipped"] == 0
    yield stats


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db_session():
    with SessionLocal() as db:
        yield db

