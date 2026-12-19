"""Preview or remove anonymous workspaces containing only default demo data."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from services.classroom_demo import DEMO_MESSAGES, DEMO_BASE_IMAGES, DEMO_DEMAND_TEXT
from services.project_welcome import PROJECT_WELCOME_MESSAGE
from routers.projects import _demo_parameter_ranges

parser = argparse.ArgumentParser()
parser.add_argument("--db", default="/var/lib/facadegpt/facadegpt.db")
parser.add_argument("--apply", action="store_true")
args = parser.parse_args()
conn = sqlite3.connect(f"file:{Path(args.db).resolve()}?mode=rw", uri=True)
conn.execute("PRAGMA foreign_keys=ON")
before_bytes = Path(args.db).stat().st_size
conn.execute("CREATE TEMP TABLE seed_messages(role TEXT, content TEXT)")
conn.executemany("INSERT INTO seed_messages VALUES (?,?)", [("assistant", PROJECT_WELCOME_MESSAGE)] + [(m["role"], m["content"]) for m in DEMO_MESSAGES])
conn.execute("CREATE TEMP TABLE seed_images(url TEXT)")
conn.executemany("INSERT INTO seed_images VALUES (?)", [(i["image_url"],) for i in DEMO_BASE_IMAGES])
conn.executescript("""
CREATE TEMP TABLE untouched AS
SELECT p.id, p.user_id FROM projects p
WHERE p.seed_kind LIKE 'demo_%' AND p.user_id LIKE 'local:%'
AND NOT EXISTS (SELECT 1 FROM projects o WHERE o.user_id=p.user_id AND o.id<>p.id)
AND NOT EXISTS (SELECT 1 FROM schemes s WHERE s.project_id=p.id)
AND NOT EXISTS (SELECT 1 FROM agent_tool_calls a WHERE a.project_id=p.id OR a.user_id=p.user_id)
AND NOT EXISTS (SELECT 1 FROM user_labs l WHERE l.user_id=p.user_id)
AND (SELECT COUNT(*) FROM project_messages m WHERE m.project_id=p.id)=3
AND NOT EXISTS (SELECT 1 FROM project_messages m WHERE m.project_id=p.id AND NOT EXISTS
 (SELECT 1 FROM seed_messages x WHERE x.role=m.role AND x.content=m.content))
AND (SELECT COUNT(*) FROM project_images i WHERE i.project_id=p.id)=3
AND NOT EXISTS (SELECT 1 FROM project_images i WHERE i.project_id=p.id AND NOT EXISTS
 (SELECT 1 FROM seed_images x WHERE x.url=i.image_url));
CREATE UNIQUE INDEX temp.untouched_id ON untouched(id);
CREATE INDEX temp.untouched_user ON untouched(user_id);
""")
conn.execute("DELETE FROM untouched WHERE id IN (SELECT project_id FROM project_info WHERE COALESCE(demand_text,'')<>? OR orientation<>'西' OR location<>'广州' OR climate_zone<>'夏热冬暖' OR weight_preset<>'custom' OR abs(weight_lcce-0.42)>0.00001 OR abs(weight_lcc-0.30)>0.00001 OR abs(weight_sda-0.28)>0.00001)", (DEMO_DEMAND_TEXT,))
fields = ['param_name', 'param_type', 'min_val', 'max_val', 'options', 'fixed_val', 'unit', 'step', 'is_locked']
conn.execute('CREATE TEMP TABLE seed_ranges AS SELECT ' + ','.join(fields) + ' FROM parameter_ranges WHERE 0')
for item in _demo_parameter_ranges():
    values = [json.dumps(item[key], ensure_ascii=False) if key == 'options' and item.get(key) is not None else item.get(key, 0 if key == 'is_locked' else None) for key in fields]
    conn.execute('INSERT INTO seed_ranges VALUES (' + ','.join('?' for _ in fields) + ')', values)
same = ' AND '.join('r.' + key + ' IS d.' + key for key in fields)
conn.execute('DELETE FROM untouched WHERE id IN (SELECT r.project_id FROM parameter_ranges r WHERE NOT EXISTS (SELECT 1 FROM seed_ranges d WHERE ' + same + '))')
conn.execute('DELETE FROM untouched WHERE id IN (SELECT project_id FROM parameter_ranges GROUP BY project_id HAVING COUNT(*) <> (SELECT COUNT(*) FROM seed_ranges))')
report = {"eligible_workspaces": conn.execute("SELECT COUNT(*) FROM untouched").fetchone()[0], "before_bytes": before_bytes}
report["before"] = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("users", "projects", "project_messages", "schemes", "render_images")}
if args.apply:
    # SQLite does not automatically index the child side of foreign keys.
    conn.execute('CREATE INDEX IF NOT EXISTS idx_parameter_ranges_project ON parameter_ranges(project_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_render_images_project_image ON render_images(project_image_id)')
    conn.execute("DELETE FROM projects WHERE id IN (SELECT id FROM untouched)")
    conn.execute("DELETE FROM users WHERE id IN (SELECT user_id FROM untouched) AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.user_id=users.id)")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("VACUUM")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    report["after_bytes"] = Path(args.db).stat().st_size
    report["after"] = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in report["before"]}
    report["integrity"] = conn.execute("PRAGMA integrity_check").fetchone()[0]
    report["foreign_key_errors"] = len(conn.execute("PRAGMA foreign_key_check").fetchall())
conn.close()
print(json.dumps(report, ensure_ascii=True))
