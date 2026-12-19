from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

from database import DB_PATH  # noqa: E402
from services import oss_store  # noqa: E402


if __name__ == "__main__":
    if not oss_store.upload_db(DB_PATH):
        raise SystemExit("Database backup to OSS failed")
