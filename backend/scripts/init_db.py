import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import init_db  # noqa: E402


def main() -> None:
    init_db()
    print("Database tables verified/created successfully.")


if __name__ == "__main__":
    main()

