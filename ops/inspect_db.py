from __future__ import annotations

import sqlite3
import sys
from pathlib import Path


path = Path(sys.argv[1])
with sqlite3.connect(path) as connection:
    for table in ("users", "projects", "schemes", "project_images", "render_images", "project_messages"):
        try:
            count = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        except sqlite3.Error:
            count = "missing"
        print(f"{table}={count}")
