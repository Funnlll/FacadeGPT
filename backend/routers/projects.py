from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from auth import current_user_id, ensure_user
from database import get_connection, row_to_dict
from services.demand_parser import PARAMETER_DEFAULTS, parse_demand
from services.ga_optimizer import STRATEGIES, optimize
from services import classroom_demo
from services.model_predictor import normalize_orientation
from services.project_chat import respond_to_project_chat
from services.project_welcome import PROJECT_WELCOME_MESSAGE
from services.teaching_feedback import build_feedback

router = APIRouter(prefix="/api/projects", tags=["projects"])
UserId = Annotated[str, Depends(current_user_id)]
STARTER_PROJECT_NAME = "我的第一个外遮阳项目"
STARTER_PROJECT_SEED_KIND = "starter"
LEGACY_STARTER_PROJECT_NAMES = (STARTER_PROJECT_NAME, "我的第一个遮阳项目")
DEMO_PROJECT_VERSION = classroom_demo.DEMO_PROJECT_VERSION
DEMO_PROJECT_SEED_KIND = f"demo_v{DEMO_PROJECT_VERSION}"
DEMO_PROJECT_NAME = classroom_demo.DEMO_PROJECT_NAME
EXAMPLE_PROJECT_NAME = STARTER_PROJECT_NAME
LEGACY_EMPTY_PROJECT_NAME = "FacadeGPT 示例项目"

DEMO_RENDER_URLS = {
    "outdoor": "/demo-renders/west-office-outdoor.png",
    "elevation_detail": "/demo-renders/west-office-elevation-detail.png",
    "axonometric_corner": "/demo-renders/west-office-axonometric-corner.png",
    "outdoor_wide": "/demo-renders/west-office-outdoor-wide.png",
    "facade_grid": "/demo-renders/west-office-facade-grid.png",
    "horizontal_louver": "/demo-renders/west-office-horizontal-louver.png",
    "closeup_shadow": "/demo-renders/west-office-closeup-shadow.png",
}

LEGACY_DEMO_RENDER_URLS = {
    "/renders/f7850b1d-8604-4267-bdd4-c912f6fdc4d9.png": DEMO_RENDER_URLS["outdoor"],
    "/renders/095c94a4-b0ba-4a65-ad26-f5b283561f9a.png": DEMO_RENDER_URLS["elevation_detail"],
    "/renders/964baba0-c200-4489-a50d-adbf0848e1bd.png": DEMO_RENDER_URLS["axonometric_corner"],
    "/renders/5fa35a00-2d99-4950-ac36-9c7709c2a130.png": DEMO_RENDER_URLS["outdoor_wide"],
    "/renders/32c1d222-16ac-4d42-bd3a-b3773efe2b76.png": DEMO_RENDER_URLS["facade_grid"],
    "/renders/df80e630-a9b4-4588-bb0c-c5af05f2d6a5.png": DEMO_RENDER_URLS["horizontal_louver"],
    "/renders/efa71ea4-dda5-4a04-8cbc-15fa450f32e6.png": DEMO_RENDER_URLS["closeup_shadow"],
}

# The classroom flow is shared by project seeding and preset rendering.
DEMO_DEMAND_TEXT = classroom_demo.DEMO_DEMAND_TEXT
DEMO_MESSAGES = classroom_demo.DEMO_MESSAGES
DEMO_PARAMETER_RANGE_OVERRIDES = classroom_demo.DEMO_PARAMETER_RANGE_OVERRIDES
DEMO_SCHEMES = classroom_demo.DEMO_SCHEMES
DEMO_BASE_IMAGES = classroom_demo.DEMO_BASE_IMAGES


class ProjectCreate(BaseModel):
    name: str


class DemandRequest(BaseModel):
    natural_language: str


class ChatRequest(BaseModel):
    message: str


class WeightsRequest(BaseModel):
    weight_lcce: float
    weight_lcc: float
    weight_sda: float
    source: str | None = None


class OrientationRequest(BaseModel):
    orientation: str


class GenerateRequest(BaseModel):
    num_schemes: int = 3
    strategies: list[str] = ["balanced", "low-carbon", "low-cost"]


def _insert_ranges(conn, project_id: str, ranges: list[dict]) -> None:
    conn.execute("DELETE FROM parameter_ranges WHERE project_id = ?", (project_id,))
    for item in ranges:
        conn.execute(
            """
            INSERT INTO parameter_ranges
            (id, project_id, param_name, param_type, min_val, max_val, options, fixed_val, unit, step, is_locked)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                project_id,
                item["param_name"],
                item["param_type"],
                item.get("min_val"),
                item.get("max_val"),
                json.dumps(item.get("options"), ensure_ascii=False) if item.get("options") else None,
                item.get("fixed_val"),
                item.get("unit"),
                item.get("step"),
                1 if item.get("is_locked") else 0,
            ),
        )


def _insert_project_message(conn, project_id: str, role: str, content: str, created_at: str) -> None:
    conn.execute(
        "INSERT INTO project_messages (id, project_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
        (str(uuid.uuid4()), project_id, role, content, created_at),
    )


def _create_project_record(
    conn,
    user_id: str,
    name: str,
    seed_kind: str = "user",
    created_at: str | None = None,
) -> dict:
    project_id = str(uuid.uuid4())
    now = created_at or datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO projects (id, user_id, name, seed_kind, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (project_id, user_id, name, seed_kind, now, now),
    )
    conn.execute("INSERT INTO project_info (project_id) VALUES (?)", (project_id,))
    _insert_ranges(conn, project_id, PARAMETER_DEFAULTS)
    _insert_project_message(conn, project_id, "assistant", PROJECT_WELCOME_MESSAGE, now)
    return {"project_id": project_id, "name": name, "created_at": now, "seed_kind": seed_kind}


def _demo_parameter_ranges() -> list[dict]:
    ranges = [item.copy() for item in PARAMETER_DEFAULTS]
    for item in ranges:
        update = DEMO_PARAMETER_RANGE_OVERRIDES.get(item["param_name"])
        if update:
            item.update(update)
    return ranges


def _demo_seed_base_time(conn, user_id: str) -> datetime:
    row = conn.execute(
        """
        SELECT created_at FROM projects
        WHERE user_id = ? AND COALESCE(seed_kind, 'user') NOT LIKE 'demo_%'
        ORDER BY created_at ASC, rowid ASC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()
    if row and row["created_at"]:
        try:
            created_at = datetime.fromisoformat(str(row["created_at"]).replace(" ", "T").replace("Z", ""))
            return created_at - timedelta(minutes=20)
        except ValueError:
            pass
    return datetime.now() - timedelta(minutes=20)


def _create_seed_demo_project(conn, user_id: str) -> dict:
    base_time = _demo_seed_base_time(conn, user_id)
    project_created_at = base_time.isoformat(timespec="seconds")
    project = _create_project_record(
        conn,
        user_id,
        DEMO_PROJECT_NAME,
        seed_kind=DEMO_PROJECT_SEED_KIND,
        created_at=project_created_at,
    )
    project_id = project["project_id"]
    conn.execute(
        """
        UPDATE project_info
        SET location=?, climate_zone=?, building_type=?, orientation=?,
            weight_lcce=?, weight_lcc=?, weight_sda=?, weight_preset=?, demand_text=?
        WHERE project_id=?
        """,
        ("广州", "夏热冬暖", "办公建筑", "西", 0.42, 0.30, 0.28, "custom", DEMO_DEMAND_TEXT, project_id),
    )
    _insert_ranges(conn, project_id, _demo_parameter_ranges())

    last_timestamp = project_created_at
    for index, message in enumerate(DEMO_MESSAGES, start=1):
        timestamp = (base_time + timedelta(minutes=index * 2)).isoformat(timespec="seconds")
        _insert_project_message(conn, project_id, message["role"], message["content"], timestamp)
        last_timestamp = timestamp

    for index, image in enumerate(DEMO_BASE_IMAGES, start=1):
        image_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{project_id}:{image['view_key']}"))
        timestamp = (base_time + timedelta(minutes=6, seconds=index)).isoformat(timespec="seconds")
        conn.execute(
            """
            INSERT INTO project_images
            (id, project_id, original_filename, image_url, width, height, size_bytes, mime_type, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                image_id,
                project_id,
                image["original_filename"],
                image["image_url"],
                image["width"],
                image["height"],
                image["size_bytes"],
                image["mime_type"],
                timestamp,
            ),
        )
        last_timestamp = timestamp

    conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (last_timestamp, project_id))
    return project


def _migrate_legacy_empty_seed_projects(conn, user_id: str) -> None:
    rows = conn.execute(
        """
        SELECT p.id,
               COUNT(s.id) AS scheme_count,
               SUM(CASE WHEN pm.role = 'user' THEN 1 ELSE 0 END) AS user_message_count
        FROM projects p
        LEFT JOIN schemes s ON s.project_id = p.id
        LEFT JOIN project_messages pm ON pm.project_id = p.id
        WHERE p.user_id = ? AND p.name = ?
        GROUP BY p.id
        """,
        (user_id, LEGACY_EMPTY_PROJECT_NAME),
    ).fetchall()
    for row in rows:
        if row["scheme_count"] == 0 and (row["user_message_count"] or 0) == 0:
            conn.execute(
                "UPDATE projects SET name = ?, seed_kind = ? WHERE id = ?",
                (STARTER_PROJECT_NAME, STARTER_PROJECT_SEED_KIND, row["id"]),
            )


def _migrate_demo_render_urls(conn, user_id: str) -> None:
    for old_url, new_url in LEGACY_DEMO_RENDER_URLS.items():
        conn.execute(
            """
            UPDATE render_images
            SET image_url = ?
            WHERE image_url = ?
              AND COALESCE(provider, '') = 'demo-seed'
              AND scheme_id IN (
                  SELECT s.id
                  FROM schemes s
                  JOIN projects p ON p.id = s.project_id
                  WHERE p.user_id = ?
              )
            """,
            (new_url, old_url, user_id),
        )


def _remove_unused_starter_project(conn, user_id: str) -> None:
    conn.execute(
        """
        DELETE FROM projects
        WHERE user_id = ? AND name IN (?, ?)
          AND NOT EXISTS (SELECT 1 FROM schemes WHERE schemes.project_id = projects.id)
          AND NOT EXISTS (
              SELECT 1 FROM project_messages
              WHERE project_messages.project_id = projects.id AND project_messages.role = 'user'
          )
          AND NOT EXISTS (
              SELECT 1 FROM project_images
              WHERE project_images.project_id = projects.id
          )
          AND NOT EXISTS (
              SELECT 1 FROM project_info
              WHERE project_info.project_id = projects.id
                AND TRIM(COALESCE(project_info.demand_text, '')) != ''
          )
        """,
        (user_id, *LEGACY_STARTER_PROJECT_NAMES),
    )


def _ensure_user_workspace(conn, user_id: str) -> None:
    ensure_user(conn, user_id)
    _migrate_legacy_empty_seed_projects(conn, user_id)
    _migrate_demo_render_urls(conn, user_id)
    _remove_unused_starter_project(conn, user_id)

    legacy_count = conn.execute("SELECT COUNT(*) AS count FROM projects WHERE user_id IS NULL").fetchone()["count"]
    if legacy_count:
        conn.execute("UPDATE projects SET user_id = ? WHERE user_id IS NULL", (user_id,))
        conn.execute("UPDATE users SET seed_project_created = 1 WHERE id = ?", (user_id,))

    user = conn.execute(
        "SELECT seed_project_created, demo_seed_version FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    conn.execute("UPDATE users SET seed_project_created = 1 WHERE id = ?", (user_id,))

    current_demo_version = int(user["demo_seed_version"] or 0) if user else 0
    if current_demo_version < DEMO_PROJECT_VERSION:
        conn.execute(
            "DELETE FROM projects WHERE user_id = ? AND COALESCE(seed_kind, '') LIKE 'demo_%'",
            (user_id,),
        )
    has_current_demo = conn.execute(
        "SELECT id FROM projects WHERE user_id = ? AND seed_kind = ? LIMIT 1",
        (user_id, DEMO_PROJECT_SEED_KIND),
    ).fetchone()
    if not has_current_demo:
        _create_seed_demo_project(conn, user_id)
        conn.execute(
            "UPDATE users SET demo_seed_version = ? WHERE id = ?",
            (DEMO_PROJECT_VERSION, user_id),
        )


def _require_project(conn, project_id: str, user_id: str, columns: str = "id"):
    project = conn.execute(
        f"SELECT {columns} FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    ).fetchone()
    if not project:
        raise HTTPException(404, "Project not found")
    return project


@router.post("", status_code=201)
def create_project(payload: ProjectCreate, user_id: UserId):
    with get_connection() as conn:
        ensure_user(conn, user_id)
        project = _create_project_record(conn, user_id, payload.name)
    return project


@router.get("")
def list_projects(user_id: UserId):
    with get_connection() as conn:
        _ensure_user_workspace(conn, user_id)
        rows = conn.execute(
            """
            SELECT p.id AS project_id, p.name, p.created_at,
                   COALESCE(p.seed_kind, 'user') AS seed_kind,
                   CASE WHEN COALESCE(p.seed_kind, 'user') LIKE 'demo_%' THEN 1 ELSE 0 END AS is_demo,
                   COUNT(s.id) AS scheme_count
            FROM projects p LEFT JOIN schemes s ON s.project_id = p.id
            WHERE p.user_id = ?
            GROUP BY p.id
            ORDER BY CASE WHEN COALESCE(p.seed_kind, 'user') LIKE 'demo_%' THEN 1 ELSE 0 END,
                     p.created_at DESC, p.rowid DESC
            """,
            (user_id,),
        ).fetchall()
    return {"projects": [dict(row) for row in rows]}


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str, user_id: UserId):
    with get_connection() as conn:
        result = conn.execute("DELETE FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id))
        if result.rowcount == 0:
            raise HTTPException(404, "Project not found")
    return Response(status_code=204)


@router.get("/{project_id}")
def get_project(project_id: str, user_id: UserId):
    with get_connection() as conn:
        project = _require_project(
            conn,
            project_id,
            user_id,
            "id AS project_id, name, created_at, COALESCE(seed_kind, 'user') AS seed_kind",
        )
        info = conn.execute("SELECT * FROM project_info WHERE project_id = ?", (project_id,)).fetchone()
        ranges = conn.execute("SELECT * FROM parameter_ranges WHERE project_id = ?", (project_id,)).fetchall()
    project_info = row_to_dict(info)
    if project_info:
        project_info["orientation"] = normalize_orientation(project_info.get("orientation"))
    return {"project": dict(project), "project_info": project_info, "parameter_ranges": [row_to_dict(row) for row in ranges]}


@router.get("/{project_id}/messages")
def list_project_messages(project_id: str, user_id: UserId):
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        rows = conn.execute(
            """
            SELECT id AS message_id, role, content,
                   replace(created_at, ' ', 'T') || 'Z' AS created_at
            FROM project_messages
            WHERE project_id = ?
            ORDER BY created_at, rowid
            """,
            (project_id,),
        ).fetchall()
    return {"project_id": project_id, "messages": [dict(row) for row in rows]}


@router.post("/{project_id}/chat")
def chat_with_project(project_id: str, payload: ChatRequest, user_id: UserId):
    message = payload.message.strip()
    if not message:
        raise HTTPException(400, "消息不能为空")
    now = datetime.now().isoformat(timespec="seconds")
    user_message = {"message_id": str(uuid.uuid4()), "role": "user", "content": message, "created_at": now}
    with get_connection() as conn:
        project = _require_project(conn, project_id, user_id, "id, name")
        info = conn.execute("SELECT * FROM project_info WHERE project_id = ?", (project_id,)).fetchone()
        if not info:
            raise HTTPException(404, "Project not found")
        conn.execute(
            "INSERT INTO project_messages (id, project_id, role, content, created_at) VALUES (?, ?, 'user', ?, ?)",
            (user_message["message_id"], project_id, message, now),
        )
        history = [
            {"role": row["role"], "content": row["content"]}
            for row in conn.execute(
                "SELECT role, content FROM project_messages WHERE project_id = ? ORDER BY created_at, rowid",
                (project_id,),
            ).fetchall()
        ]

    reply = respond_to_project_chat(dict(project), dict(info), history)
    assistant_message = {
        "message_id": str(uuid.uuid4()),
        "role": "assistant",
        "content": reply,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO project_messages (id, project_id, role, content, created_at) VALUES (?, ?, 'assistant', ?, ?)",
            (assistant_message["message_id"], project_id, reply, assistant_message["created_at"]),
        )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ? AND user_id = ?",
            (assistant_message["created_at"], project_id, user_id),
        )
    return {"user_message": user_message, "assistant_message": assistant_message}


@router.get("/{project_id}/schemes")
def list_project_schemes(project_id: str, user_id: UserId):
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        rows = conn.execute(
            """
            SELECT id AS scheme_id, scheme_name, scheme_label, strategy, orientation,
                   replace(created_at, ' ', 'T') || 'Z' AS created_at,
                   description, risk_note, fitness_score
            FROM schemes
            WHERE project_id = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (project_id,),
        ).fetchall()
        schemes = []
        for row in rows:
            scheme = dict(row)
            params = conn.execute(
                "SELECT * FROM scheme_params WHERE scheme_id = ?", (scheme["scheme_id"],)
            ).fetchone()
            performance = conn.execute(
                "SELECT * FROM scheme_performance WHERE scheme_id = ?", (scheme["scheme_id"],)
            ).fetchone()
            scheme["params"] = dict(params) if params else {}
            scheme["performance"] = dict(performance) if performance else {}
            schemes.append(scheme)
    return {"project_id": project_id, "schemes": schemes}


@router.post("/{project_id}/parse-demand")
def parse_project_demand(project_id: str, payload: DemandRequest, user_id: UserId):
    parsed = parse_demand(payload.natural_language)
    info = parsed["project_info"]
    info["orientation"] = normalize_orientation(info.get("orientation"))
    weights = info["weights"]
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        conn.execute(
            """
            UPDATE project_info SET location=?, climate_zone=?, building_type=?, orientation=?,
            weight_lcce=?, weight_lcc=?, weight_sda=?, demand_text=? WHERE project_id=?
            """,
            (info["location"], info["climate_zone"], info["building_type"], info["orientation"], weights["lcce"], weights["lcc"], weights["sda"], payload.natural_language, project_id),
        )
        _insert_ranges(conn, project_id, parsed["parameter_ranges"])
    return parsed


@router.put("/{project_id}/weights")
def update_weights(project_id: str, payload: WeightsRequest, user_id: UserId):
    total = round(payload.weight_lcce + payload.weight_lcc + payload.weight_sda, 4)
    if total != 1:
        raise HTTPException(400, "三项目标权重之和必须等于 1")
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        conn.execute(
            "UPDATE project_info SET weight_lcce=?, weight_lcc=?, weight_sda=?, weight_preset='custom' WHERE project_id=?",
            (payload.weight_lcce, payload.weight_lcc, payload.weight_sda, project_id),
        )
    return {"project_id": project_id, "updated_weights": {"lcce": payload.weight_lcce, "lcc": payload.weight_lcc, "sda": payload.weight_sda}, "message": "权重已更新，点击'重新生成'以应用新权重"}


@router.put("/{project_id}/orientation")
def update_orientation(project_id: str, payload: OrientationRequest, user_id: UserId):
    raw = payload.orientation.strip()
    valid = {"南", "南向", "south", "东", "东向", "east", "北", "北向", "north", "西", "西向", "west"}
    if raw.lower() not in valid:
        raise HTTPException(400, "朝向只能选择东、南、西、北")
    orientation = normalize_orientation(raw)
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        conn.execute("UPDATE project_info SET orientation = ? WHERE project_id = ?", (orientation, project_id))
    return {"project_id": project_id, "orientation": orientation}


STRATEGY_NAMES = {
    "balanced": "多目标综合平衡",
    "low-carbon": "低碳优先",
    "low-cost": "成本优先",
    "custom": "自定义权重",
    "single-lcce": "LCCE 单性能最优",
    "single-lcc": "LCC 单性能最优",
    "single-sda": "sDA 单性能最优",
}


def _demo_scheme_response(scheme_id: str, project_name: str, scheme: dict) -> dict:
    return {
        "scheme_id": scheme_id,
        "scheme_name": f"{project_name}-方案{scheme['scheme_label']}-{scheme['scheme_suffix']}",
        "scheme_label": scheme["scheme_label"],
        "strategy": scheme["strategy"],
        "orientation": "西",
        "params": scheme["params"],
        "performance": scheme["performance"],
        "fitness_score": scheme["fitness_score"],
        "description": scheme["description"],
        "risk_note": scheme["risk_note"],
    }


def _generate_demo_scheme(project_id: str, user_id: str, strategy: str) -> dict:
    scheme = classroom_demo.demo_scheme(strategy)
    if not scheme:
        raise HTTPException(400, "预设项目请选择 LCCE、LCC、sDA 或多目标综合平衡路线")

    with get_connection() as conn:
        project = _require_project(conn, project_id, user_id, "name, COALESCE(seed_kind, 'user') AS seed_kind")
        if not str(project["seed_kind"]).startswith("demo_"):
            raise HTTPException(400, "固定优化路线仅用于课堂预设项目")

        existing = conn.execute(
            "SELECT id FROM schemes WHERE project_id = ? AND strategy = ? LIMIT 1",
            (project_id, strategy),
        ).fetchone()
        weights = classroom_demo.DEMO_STRATEGY_WEIGHTS[strategy]
        conn.execute(
            """
            UPDATE project_info
            SET weight_lcce = ?, weight_lcc = ?, weight_sda = ?, weight_preset = ?
            WHERE project_id = ?
            """,
            (weights["lcce"], weights["lcc"], weights["sda"], strategy, project_id),
        )
        if existing:
            return {"schemes": [_demo_scheme_response(existing["id"], project["name"], scheme)], "reused": True}

        scheme_id = str(uuid.uuid4())
        timestamp = datetime.now().isoformat(timespec="seconds")
        response = _demo_scheme_response(scheme_id, project["name"], scheme)
        params = scheme["params"]
        perf = scheme["performance"]
        feedback = scheme["feedback"]
        conn.execute(
            """
            INSERT INTO schemes
            (id, project_id, scheme_name, scheme_label, strategy, orientation, created_at, description, risk_note, fitness_score)
            VALUES (?, ?, ?, ?, ?, '西', ?, ?, ?, ?)
            """,
            (
                scheme_id,
                project_id,
                response["scheme_name"],
                scheme["scheme_label"],
                strategy,
                timestamp,
                scheme["description"],
                scheme["risk_note"],
                scheme["fitness_score"],
            ),
        )
        conn.execute(
            "INSERT INTO scheme_params VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                scheme_id,
                params["horizontal_depth"],
                params["shading_type"],
                params["material"],
                params["spacing"],
                params["h_rotation"],
                params["v_rotation"],
                params["blade_depth"],
                params["window_distance"],
                params["wwr"],
                params["glass_type"],
            ),
        )
        conn.execute(
            "INSERT INTO scheme_performance VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                scheme_id,
                perf["lcce"],
                perf["lcc"],
                perf["sda"],
                perf["lcce_rank"],
                perf["lcc_rank"],
                perf["sda_rank"],
            ),
        )
        conn.execute(
            "INSERT INTO teaching_feedback VALUES (?, ?, ?, ?, ?, ?)",
            (
                scheme_id,
                feedback["key_conflict"],
                feedback["priority"],
                feedback["avoid"],
                feedback["next_step"],
                feedback["discussion"],
            ),
        )
        user_message_at = (datetime.now() + timedelta(seconds=1)).isoformat(timespec="seconds")
        assistant_message_at = (datetime.now() + timedelta(seconds=2)).isoformat(timespec="seconds")
        _insert_project_message(conn, project_id, "user", scheme["guide_text"], user_message_at)
        _insert_project_message(
            conn,
            project_id,
            "assistant",
            (
                f"已生成方案 {scheme['scheme_label']}：{STRATEGY_NAMES[strategy]}方案。\n\n"
                f"关键结果：LCCE {perf['lcce']:.2f}，LCC {perf['lcc']:.2f}，sDA {perf['sda']:.2f}%。\n\n"
                f"{scheme['description']} {scheme['risk_note']}"
            ),
            assistant_message_at,
        )
        conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (timestamp, project_id))

    return {"schemes": [response], "reused": False}


@router.post("/{project_id}/generate-schemes")
def generate_schemes(project_id: str, payload: GenerateRequest, user_id: UserId):
    # Step 1: read project data (keep the DB transaction short).
    with get_connection() as conn:
        project = _require_project(conn, project_id, user_id, "name, COALESCE(seed_kind, 'user') AS seed_kind")
        info = conn.execute("SELECT * FROM project_info WHERE project_id = ?", (project_id,)).fetchone()
        ranges = [row_to_dict(row) for row in conn.execute("SELECT * FROM parameter_ranges WHERE project_id = ?", (project_id,)).fetchall()]
        existing_count = conn.execute("SELECT COUNT(*) AS count FROM schemes WHERE project_id = ?", (project_id,)).fetchone()["count"]
    if not info:
        raise HTTPException(404, "Project not found")

    if str(project["seed_kind"]).startswith("demo_"):
        strategy = payload.strategies[0] if payload.strategies else ""
        return _generate_demo_scheme(project_id, user_id, strategy)

    # Step 2: compute all schemes and teaching feedback outside the DB transaction.
    # build_feedback may call the LLM and take a long time; holding a SQLite write lock
    # during that call causes "database is locked" errors for concurrent requests.
    custom_weights = {"lcce": info["weight_lcce"], "lcc": info["weight_lcc"], "sda": info["weight_sda"]}
    strategies = payload.strategies[: payload.num_schemes]
    if info["weight_preset"] == "custom" and "custom" not in strategies:
        strategies = ["custom"] + strategies

    computed = []
    existing = set()
    orientation = normalize_orientation(info["orientation"] or "南")
    for index, strategy in enumerate(strategies):
        result = optimize(ranges, orientation, strategy, custom_weights, existing)
        seq = existing_count + index + 1
        label = f"{seq:03d}"
        name = f"{project['name']}-方案{label}-{STRATEGY_NAMES.get(strategy, strategy)}"
        feedback = build_feedback(result["params"], result["performance"], info["demand_text"] or "", dict(info))
        computed.append({
            "scheme_id": str(uuid.uuid4()),
            "scheme_name": name,
            "scheme_label": label,
            "strategy": strategy,
            "orientation": orientation,
            "result": result,
            "feedback": feedback,
        })

    # Step 3: write everything in a single short transaction.
    with get_connection() as conn:
        for item in computed:
            scheme_id = item["scheme_id"]
            result = item["result"]
            feedback = item["feedback"]
            params = result["params"]
            perf = result["performance"]
            conn.execute(
                "INSERT INTO schemes (id, project_id, scheme_name, scheme_label, strategy, orientation, description, risk_note, fitness_score) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (scheme_id, project_id, item["scheme_name"], item["scheme_label"], item["strategy"], item["orientation"], result["description"], result["risk_note"], result["fitness_score"]),
            )
            conn.execute(
                "INSERT INTO scheme_params VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (scheme_id, params["horizontal_depth"], params["shading_type"], params["material"], params["spacing"], params["h_rotation"], params["v_rotation"], params["blade_depth"], params["window_distance"], params["wwr"], params["glass_type"]),
            )
            conn.execute(
                "INSERT INTO scheme_performance VALUES (?, ?, ?, ?, ?, ?, ?)",
                (scheme_id, perf["lcce"], perf["lcc"], perf["sda"], perf["lcce_rank"], perf["lcc_rank"], perf["sda_rank"]),
            )
            conn.execute(
                "INSERT INTO teaching_feedback VALUES (?, ?, ?, ?, ?, ?)",
                (scheme_id, feedback["key_conflict"], feedback["priority"], feedback["avoid"], feedback["next_step"], feedback["discussion"]),
            )

    return {
        "schemes": [
            {
                "scheme_id": item["scheme_id"],
                "scheme_name": item["scheme_name"],
                "scheme_label": item["scheme_label"],
                "strategy": item["strategy"],
                **item["result"],
            }
            for item in computed
        ]
    }
