from __future__ import annotations

import json
import os
import secrets
import time
import traceback
import uuid
from datetime import datetime
from typing import Annotated, Callable

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from auth import current_user_id
from database import get_connection, row_to_dict
from routers import projects, schemes
from routers.lab import LabParams, _evaluate, _model_dict
from services.demand_parser import parse_demand
from services.knowledge_base import search_knowledge
from services.model_predictor import normalize_orientation, predict_performance


router = APIRouter(prefix="/api/agent-tools", tags=["agent-tools"])
UserId = Annotated[str, Depends(current_user_id)]


def require_agent_tool_key(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> None:
    expected = os.environ.get("AGENT_TOOL_API_KEY", "").strip()
    if not expected:
        raise HTTPException(503, "Agent tool API is not configured")
    scheme, _, value = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(value.strip(), expected):
        raise HTTPException(401, "Invalid agent tool API key")


ToolKey = Annotated[None, Depends(require_agent_tool_key)]


TOOL_FAILURE_MESSAGES = {
    "get_project_context": "当前项目暂时无法读取，请稍后重试。",
    "search_facade_knowledge": "知识检索暂时不可用，可以继续处理项目中的其他内容。",
    "evaluate_design_parameters": "性能模型暂时无法完成预测，请检查参数后重试。",
    "list_project_schemes": "当前方案列表暂时无法读取，请稍后重试。",
    "compare_schemes": "方案暂时无法比较，请确认项目中已有可用方案。",
    "update_project_brief": "项目条件暂时无法更新，原有内容没有变化。",
    "generate_scheme_candidates": "方案暂时未能生成，当前项目内容已经保留。",
    "list_project_assets": "项目底图暂时无法读取，请稍后重试。",
    "generate_concept_render": "概念效果图暂时未能生成，方案和底图记录已经保留。",
}


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    limit: int = Field(5, ge=1, le=8)


class EvaluateDesignRequest(BaseModel):
    params: LabParams
    orientation: str | None = None


class CompareSchemesRequest(BaseModel):
    scheme_ids: list[str] = Field(default_factory=list, max_length=12)


class ProjectBriefRequest(BaseModel):
    natural_language: str = Field(min_length=4, max_length=4000)
    confirmed: bool = False


class GenerateSchemesRequest(BaseModel):
    strategies: list[str] = Field(default_factory=lambda: ["balanced"], min_length=1, max_length=4)
    num_schemes: int = Field(1, ge=1, le=4)
    confirmed: bool = False


class GenerateRenderRequest(BaseModel):
    project_image_id: str
    view_type: str = "elevation"
    style: str = "photoreal_day"
    quality: str = "draft"
    confirmed: bool = False


def _require_project(conn, project_id: str, user_id: str):
    project = conn.execute(
        "SELECT id, name, seed_kind, created_at, updated_at FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    ).fetchone()
    if not project:
        raise HTTPException(404, "Project not found")
    return project


def _audit_call(
    call_id: str,
    user_id: str,
    project_id: str | None,
    tool_name: str,
    arguments: dict,
    status: str,
    duration_ms: int,
    summary: str = "",
    error: str = "",
) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO agent_tool_calls
            (id, user_id, project_id, tool_name, arguments_json, status,
             result_summary, error_message, duration_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                call_id,
                user_id,
                project_id,
                tool_name,
                json.dumps(arguments, ensure_ascii=False, default=str),
                status,
                summary,
                error,
                duration_ms,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )


def _run_tool(
    tool_name: str,
    user_id: str,
    project_id: str | None,
    arguments: dict,
    action: Callable[[], tuple[dict, str]],
) -> dict:
    call_id = str(uuid.uuid4())
    started = time.perf_counter()
    try:
        data, summary = action()
    except HTTPException as exc:
        duration_ms = round((time.perf_counter() - started) * 1000)
        _audit_call(call_id, user_id, project_id, tool_name, arguments, "failed", duration_ms, error=str(exc.detail))
        raise
    except Exception as exc:
        duration_ms = round((time.perf_counter() - started) * 1000)
        _audit_call(
            call_id,
            user_id,
            project_id,
            tool_name,
            arguments,
            "failed",
            duration_ms,
            error=traceback.format_exc(limit=8),
        )
        return {
            "ok": False,
            "tool_call_id": call_id,
            "tool": tool_name,
            "data": {},
            "summary": "",
            "user_message": TOOL_FAILURE_MESSAGES.get(tool_name, "这项操作暂时无法完成，请稍后重试。"),
            "error_code": "TOOL_EXECUTION_FAILED",
            "warnings": [],
            "duration_ms": duration_ms,
        }
    duration_ms = round((time.perf_counter() - started) * 1000)
    _audit_call(call_id, user_id, project_id, tool_name, arguments, "completed", duration_ms, summary=summary)
    return {
        "ok": True,
        "tool_call_id": call_id,
        "tool": tool_name,
        "data": data,
        "summary": summary,
        "user_message": summary,
        "warnings": [],
        "duration_ms": duration_ms,
    }


def _project_context(project_id: str, user_id: str) -> tuple[dict, str]:
    with get_connection() as conn:
        project = _require_project(conn, project_id, user_id)
        info = conn.execute("SELECT * FROM project_info WHERE project_id = ?", (project_id,)).fetchone()
        ranges = conn.execute(
            "SELECT * FROM parameter_ranges WHERE project_id = ? ORDER BY rowid", (project_id,)
        ).fetchall()
        scheme_count = conn.execute(
            "SELECT COUNT(*) AS count FROM schemes WHERE project_id = ?", (project_id,)
        ).fetchone()["count"]
        image_count = conn.execute(
            "SELECT COUNT(*) AS count FROM project_images WHERE project_id = ?", (project_id,)
        ).fetchone()["count"]
    project_info = dict(info) if info else {}
    if project_info:
        project_info["orientation"] = normalize_orientation(project_info.get("orientation"))
    data = {
        "project": dict(project),
        "project_info": project_info,
        "parameter_ranges": [row_to_dict(row) for row in ranges],
        "scheme_count": scheme_count,
        "image_count": image_count,
    }
    return data, f"已读取项目“{project['name']}”的设计条件。"


@router.get("/projects/{project_id}/context")
def get_project_context(project_id: str, _key: ToolKey, user_id: UserId):
    return _run_tool("get_project_context", user_id, project_id, {}, lambda: _project_context(project_id, user_id))


@router.post("/projects/{project_id}/search-knowledge")
def search_facade_knowledge(project_id: str, payload: KnowledgeSearchRequest, _key: ToolKey, user_id: UserId):
    def action():
        with get_connection() as conn:
            _require_project(conn, project_id, user_id)
        results = search_knowledge(payload.query, payload.limit)
        return {"query": payload.query, "results": results}, f"找到 {len(results)} 条相关知识。"

    return _run_tool(
        "search_facade_knowledge", user_id, project_id, _model_dict(payload), action
    )


@router.post("/projects/{project_id}/evaluate")
def evaluate_design_parameters(project_id: str, payload: EvaluateDesignRequest, _key: ToolKey, user_id: UserId):
    def action():
        with get_connection() as conn:
            _require_project(conn, project_id, user_id)
            info = conn.execute("SELECT orientation FROM project_info WHERE project_id = ?", (project_id,)).fetchone()
        orientation = normalize_orientation(payload.orientation or (info["orientation"] if info else "南"))
        params = _model_dict(payload.params)
        performance = predict_performance(params, orientation)
        return {
            "orientation": orientation,
            "params": params,
            "performance": performance,
            "evaluations": _evaluate(performance),
            "provenance": {"source": "FacadeGPT orientation XGBoost models"},
        }, (
            f"{orientation}向方案预测完成：LCCE {performance['lcce']:.2f}，"
            f"LCC {performance['lcc']:.2f}，sDA {performance['sda']:.2f}%。"
        )

    return _run_tool("evaluate_design_parameters", user_id, project_id, _model_dict(payload), action)


def _load_schemes(project_id: str, user_id: str, scheme_ids: list[str] | None = None) -> list[dict]:
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        sql = """
            SELECT s.id AS scheme_id, s.scheme_name, s.scheme_label, s.strategy, s.orientation,
                   s.description, s.risk_note, s.fitness_score,
                   sp.horizontal_depth, sp.shading_type, sp.material, sp.spacing,
                   sp.h_rotation, sp.v_rotation, sp.blade_depth, sp.window_distance,
                   sp.wwr, sp.glass_type,
                   pf.lcce, pf.lcc, pf.sda, pf.lcce_rank, pf.lcc_rank, pf.sda_rank
            FROM schemes s
            LEFT JOIN scheme_params sp ON sp.scheme_id = s.id
            LEFT JOIN scheme_performance pf ON pf.scheme_id = s.id
            WHERE s.project_id = ?
        """
        values: list[object] = [project_id]
        if scheme_ids:
            placeholders = ",".join("?" for _ in scheme_ids)
            sql += f" AND s.id IN ({placeholders})"
            values.extend(scheme_ids)
        sql += " ORDER BY s.created_at DESC, s.rowid DESC"
        rows = conn.execute(sql, values).fetchall()
    return [dict(row) for row in rows]


@router.get("/projects/{project_id}/schemes")
def list_project_schemes(project_id: str, _key: ToolKey, user_id: UserId):
    def action():
        items = _load_schemes(project_id, user_id)
        return {"schemes": items}, f"项目共有 {len(items)} 个方案。"

    return _run_tool("list_project_schemes", user_id, project_id, {}, action)


@router.post("/projects/{project_id}/compare-schemes")
def compare_schemes(project_id: str, payload: CompareSchemesRequest, _key: ToolKey, user_id: UserId):
    def action():
        items = _load_schemes(project_id, user_id, payload.scheme_ids or None)
        if not items:
            raise HTTPException(404, "No schemes found")
        valid = [item for item in items if item.get("lcce") is not None]
        highlights = {}
        if valid:
            highlights = {
                "lowest_lcce_scheme_id": min(valid, key=lambda item: item["lcce"])["scheme_id"],
                "lowest_lcc_scheme_id": min(valid, key=lambda item: item["lcc"])["scheme_id"],
                "highest_sda_scheme_id": max(valid, key=lambda item: item["sda"])["scheme_id"],
            }
        return {"schemes": items, "highlights": highlights}, f"已比较 {len(items)} 个方案。"

    return _run_tool("compare_schemes", user_id, project_id, _model_dict(payload), action)


@router.post("/projects/{project_id}/update-brief")
def update_project_brief(project_id: str, payload: ProjectBriefRequest, _key: ToolKey, user_id: UserId):
    def action():
        with get_connection() as conn:
            _require_project(conn, project_id, user_id)
        parsed = parse_demand(payload.natural_language)
        if not payload.confirmed:
            return {
                "requires_confirmation": True,
                "proposed_project_info": parsed["project_info"],
                "proposed_parameter_ranges": parsed["parameter_ranges"],
            }, "已解析项目条件，等待用户确认后保存。"
        result = projects.parse_project_demand(
            project_id,
            projects.DemandRequest(natural_language=payload.natural_language),
            user_id=user_id,
        )
        return {"requires_confirmation": False, "updated": result}, "项目设计条件已更新。"

    return _run_tool("update_project_brief", user_id, project_id, _model_dict(payload), action)


@router.post("/projects/{project_id}/generate-schemes")
def generate_scheme_candidates(project_id: str, payload: GenerateSchemesRequest, _key: ToolKey, user_id: UserId):
    def action():
        with get_connection() as conn:
            _require_project(conn, project_id, user_id)
        if not payload.confirmed:
            return {
                "requires_confirmation": True,
                "strategies": payload.strategies,
                "num_schemes": payload.num_schemes,
            }, "方案生成会写入项目，等待用户确认。"
        result = projects.generate_schemes(
            project_id,
            projects.GenerateRequest(num_schemes=payload.num_schemes, strategies=payload.strategies),
            user_id=user_id,
        )
        return {"requires_confirmation": False, **result}, f"已生成 {len(result['schemes'])} 个方案。"

    return _run_tool("generate_scheme_candidates", user_id, project_id, _model_dict(payload), action)


@router.get("/projects/{project_id}/assets")
def list_project_assets(project_id: str, _key: ToolKey, user_id: UserId):
    def action():
        with get_connection() as conn:
            _require_project(conn, project_id, user_id)
            images = conn.execute(
                """
                SELECT id, original_filename, image_url, width, height, size_bytes, mime_type,
                       replace(created_at, ' ', 'T') || 'Z' AS created_at
                FROM project_images WHERE project_id = ? ORDER BY created_at DESC, rowid DESC
                """,
                (project_id,),
            ).fetchall()
        return {"images": [dict(row) for row in images]}, f"项目共有 {len(images)} 张建筑底图。"

    return _run_tool("list_project_assets", user_id, project_id, {}, action)


@router.post("/schemes/{scheme_id}/generate-render")
def generate_concept_render(scheme_id: str, payload: GenerateRenderRequest, _key: ToolKey, user_id: UserId):
    def action():
        with get_connection() as conn:
            scheme = conn.execute(
                """
                SELECT s.project_id FROM schemes s JOIN projects p ON p.id = s.project_id
                WHERE s.id = ? AND p.user_id = ?
                """,
                (scheme_id, user_id),
            ).fetchone()
        if not scheme:
            raise HTTPException(404, "Scheme not found")
        if not payload.confirmed:
            return {
                "requires_confirmation": True,
                "scheme_id": scheme_id,
                "project_image_id": payload.project_image_id,
                "quality": payload.quality,
            }, "效果图生成可能产生模型费用，等待用户确认。"
        result = schemes.render_scheme(
            scheme_id,
            schemes.RenderRequest(
                view_type=payload.view_type,
                style=payload.style,
                source_type="user_image",
                project_image_id=payload.project_image_id,
                quality=payload.quality,
            ),
            user_id=user_id,
        )
        return {"requires_confirmation": False, **result}, "效果图生成任务已完成。"

    arguments = _model_dict(payload)
    project_id = None
    with get_connection() as conn:
        row = conn.execute("SELECT project_id FROM schemes WHERE id = ?", (scheme_id,)).fetchone()
        project_id = row["project_id"] if row else None
    return _run_tool("generate_concept_render", user_id, project_id, arguments, action)


@router.get("/openapi.json", include_in_schema=False)
def agent_tools_openapi():
    base_url = os.environ.get("FACADEGPT_PUBLIC_URL", "https://facadegpt-scd.site").rstrip("/")
    user_header = {
        "name": "X-FacadeGPT-User-Id",
        "in": "header",
        "required": True,
        "schema": {"type": "string"},
        "description": "FacadeGPT user id supplied by the trusted orchestration layer.",
    }

    def operation(operation_id: str, summary: str, request_schema: dict | None = None):
        result = {
            "operationId": operation_id,
            "summary": summary,
            "parameters": [user_header],
            "security": [{"AgentToolBearer": []}],
            "responses": {"200": {"description": "Successful tool result"}},
        }
        if request_schema:
            result["requestBody"] = {
                "required": True,
                "content": {"application/json": {"schema": request_schema}},
            }
        return result

    project_path = {"name": "project_id", "in": "path", "required": True, "schema": {"type": "string"}}
    scheme_path = {"name": "scheme_id", "in": "path", "required": True, "schema": {"type": "string"}}
    paths = {
        "/api/agent-tools/projects/{project_id}/context": {
            "get": operation("get_project_context", "Read the current project conditions and counts")
        },
        "/api/agent-tools/projects/{project_id}/search-knowledge": {
            "post": operation("search_facade_knowledge", "Search the facade design knowledge base", {"$ref": "#/components/schemas/KnowledgeSearchRequest"})
        },
        "/api/agent-tools/projects/{project_id}/evaluate": {
            "post": operation("evaluate_design_parameters", "Predict LCCE, LCC and sDA for design parameters", {"$ref": "#/components/schemas/EvaluateDesignRequest"})
        },
        "/api/agent-tools/projects/{project_id}/schemes": {
            "get": operation("list_project_schemes", "List the saved schemes and performance values")
        },
        "/api/agent-tools/projects/{project_id}/compare-schemes": {
            "post": operation("compare_schemes", "Compare saved schemes", {"$ref": "#/components/schemas/CompareSchemesRequest"})
        },
        "/api/agent-tools/projects/{project_id}/update-brief": {
            "post": operation("update_project_brief", "Preview or apply project conditions parsed from natural language", {"$ref": "#/components/schemas/ProjectBriefRequest"})
        },
        "/api/agent-tools/projects/{project_id}/generate-schemes": {
            "post": operation("generate_scheme_candidates", "Generate and save optimized facade schemes after confirmation", {"$ref": "#/components/schemas/GenerateSchemesRequest"})
        },
        "/api/agent-tools/projects/{project_id}/assets": {
            "get": operation("list_project_assets", "List available building base images")
        },
        "/api/agent-tools/schemes/{scheme_id}/generate-render": {
            "post": operation("generate_concept_render", "Generate a concept render after confirmation", {"$ref": "#/components/schemas/GenerateRenderRequest"})
        },
    }
    for path, path_item in paths.items():
        path_parameter = scheme_path if "{scheme_id}" in path else project_path
        for value in path_item.values():
            value["parameters"] = [path_parameter, *value["parameters"]]
    return {
        "openapi": "3.0.3",
        "info": {"title": "FacadeGPT Agent Tools", "version": "0.1.0"},
        "servers": [{"url": base_url}],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "AgentToolBearer": {"type": "http", "scheme": "bearer"}
            },
            "schemas": {
                "KnowledgeSearchRequest": {
                    "type": "object", "required": ["query"],
                    "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 5, "minimum": 1, "maximum": 8}},
                },
                "LabParams": {
                    "type": "object",
                    "required": ["horizontal_depth", "shading_type", "material", "spacing", "h_rotation", "v_rotation", "blade_depth", "window_distance", "wwr", "glass_type"],
                    "properties": {name: {"type": "integer"} for name in (
                        "horizontal_depth", "shading_type", "material", "spacing", "h_rotation",
                        "v_rotation", "blade_depth", "window_distance", "wwr", "glass_type"
                    )},
                },
                "EvaluateDesignRequest": {
                    "type": "object", "required": ["params"],
                    "properties": {"params": {"$ref": "#/components/schemas/LabParams"}, "orientation": {"type": "string", "enum": ["东", "南", "西", "北"]}},
                },
                "CompareSchemesRequest": {
                    "type": "object", "properties": {"scheme_ids": {"type": "array", "items": {"type": "string"}}},
                },
                "ProjectBriefRequest": {
                    "type": "object", "required": ["natural_language"],
                    "properties": {"natural_language": {"type": "string"}, "confirmed": {"type": "boolean", "default": False}},
                },
                "GenerateSchemesRequest": {
                    "type": "object", "required": ["strategies"],
                    "properties": {
                        "strategies": {"type": "array", "items": {"type": "string", "enum": ["balanced", "low-carbon", "low-cost", "daylight", "single-lcce", "single-lcc", "single-sda", "custom"]}},
                        "num_schemes": {"type": "integer", "default": 1, "minimum": 1, "maximum": 4},
                        "confirmed": {"type": "boolean", "default": False},
                    },
                },
                "GenerateRenderRequest": {
                    "type": "object", "required": ["project_image_id"],
                    "properties": {
                        "project_image_id": {"type": "string"}, "view_type": {"type": "string", "default": "elevation"},
                        "style": {"type": "string", "default": "photoreal_day"}, "quality": {"type": "string", "enum": ["draft", "final"], "default": "draft"},
                        "confirmed": {"type": "boolean", "default": False},
                    },
                },
            },
        },
    }
