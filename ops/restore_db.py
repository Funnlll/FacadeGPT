from __future__ import annotations

import sys
from pathlib import Path


backend_root = Path("/opt/facadegpt/current/backend")
sys.path.insert(0, str(backend_root))

from services import oss_store  # noqa: E402


target = Path("/var/lib/facadegpt/facadegpt.from-oss.db")
target.unlink(missing_ok=True)
downloaded = oss_store.download_db(target)
print(f"DOWNLOAD_OK={downloaded}")
print(f"SIZE={target.stat().st_size if target.exists() else 0}")
raise SystemExit(0 if downloaded else 1)
