from __future__ import annotations

import sqlite3
from pathlib import Path


db_path = Path("/var/lib/facadegpt/facadegpt.db")
with sqlite3.connect(db_path) as connection:
    connection.execute("PRAGMA foreign_keys = ON")
    user_ids = [
        row[0]
        for row in connection.execute(
            "SELECT id FROM users WHERE id IN (?, ?) OR id LIKE ?",
            ("deployment-smoke-20260916", "deployment-lab-check", "load-test-%"),
        )
    ]
    for user_id in user_ids:
        connection.execute("DELETE FROM projects WHERE user_id = ?", (user_id,))
        connection.execute("DELETE FROM user_labs WHERE user_id = ?", (user_id,))
        connection.execute("DELETE FROM users WHERE id = ?", (user_id,))
    connection.commit()
print(f"REMOVED_TEST_USERS={len(user_ids)}")
