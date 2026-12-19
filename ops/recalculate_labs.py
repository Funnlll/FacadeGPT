from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path


root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))

from routers.lab import _evaluate  # noqa: E402
from services.model_predictor import normalize_orientation, predict_performance  # noqa: E402


db_path = Path(os.environ.get("FACADEGPT_DB", "/var/lib/facadegpt/facadegpt.db"))
updated = 0
with sqlite3.connect(db_path) as connection:
    rows = connection.execute("SELECT user_id, params, orientation FROM user_labs").fetchall()
    for user_id, params_json, orientation in rows:
        params = json.loads(params_json)
        normalized = normalize_orientation(orientation)
        performance = predict_performance(params, normalized)
        evaluations = _evaluate(performance)
        connection.execute(
            """
            UPDATE user_labs
            SET orientation = ?, performance = ?, evaluations = ?, updated_at = ?
            WHERE user_id = ?
            """,
            (
                normalized,
                json.dumps(performance, ensure_ascii=False),
                json.dumps(evaluations, ensure_ascii=False),
                datetime.now().isoformat(timespec="seconds"),
                user_id,
            ),
        )
        updated += 1
    connection.commit()

print(f"RECALCULATED_LABS={updated}")
