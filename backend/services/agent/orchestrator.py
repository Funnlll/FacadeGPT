from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from functools import lru_cache
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from database import get_connection

from .models import AgentDecision, AgentModel, ConfiguredAgentModel
from .tools import AgentToolRegistry


MAX_AGENT_ITERATIONS = 8
AFFIRMATIVE_WORDS = {"确认", "确认执行", "可以", "好的", "好", "执行", "继续", "同意", "确定"}
CANCEL_WORDS = {"取消", "不用了", "不执行", "停止", "算了", "否"}


class AgentState(TypedDict, total=False):
    run_id: str
    user_id: str
    project_id: str
    latest_user_message: str
    messages: list[dict]
    observations: list[dict]
    tool_calls: list[str]
    iteration: int
    decision: dict
    pending_action: dict | None
    confirmed_execution: bool
    final_response: str
    awaiting_confirmation: bool
    mutated: bool
    diagnostic_errors: list[str]
    next_step: str


class PendingActionStore:
    def load(self, project_id: str, user_id: str) -> dict | None:
        with get_connection() as conn:
            row = conn.execute(
                """
                SELECT tool_name, arguments_json, preview_json, expires_at
                FROM agent_pending_actions
                WHERE project_id = ? AND user_id = ?
                """,
                (project_id, user_id),
            ).fetchone()
        if not row:
            return None
        expires_at = row["expires_at"]
        if expires_at and datetime.fromisoformat(expires_at) < datetime.now():
            self.clear(project_id, user_id)
            return None
        return {
            "tool_name": row["tool_name"],
            "arguments": json.loads(row["arguments_json"] or "{}"),
            "preview": json.loads(row["preview_json"] or "{}"),
        }

    def save(self, project_id: str, user_id: str, tool_name: str, arguments: dict, preview: dict) -> None:
        now = datetime.now()
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO agent_pending_actions
                (project_id, user_id, tool_name, arguments_json, preview_json, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    tool_name = excluded.tool_name,
                    arguments_json = excluded.arguments_json,
                    preview_json = excluded.preview_json,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (
                    project_id,
                    user_id,
                    tool_name,
                    json.dumps(arguments, ensure_ascii=False, default=str),
                    json.dumps(preview, ensure_ascii=False, default=str),
                    now.isoformat(timespec="seconds"),
                    (now + timedelta(hours=24)).isoformat(timespec="seconds"),
                ),
            )

    def clear(self, project_id: str, user_id: str) -> None:
        with get_connection() as conn:
            conn.execute(
                "DELETE FROM agent_pending_actions WHERE project_id = ? AND user_id = ?",
                (project_id, user_id),
            )


class AgentOrchestrator:
    def __init__(
        self,
        model: AgentModel | None = None,
        registry: AgentToolRegistry | None = None,
        pending_store: PendingActionStore | None = None,
        max_iterations: int = MAX_AGENT_ITERATIONS,
    ):
        self.model = model or ConfiguredAgentModel()
        self.registry = registry or AgentToolRegistry()
        self.pending_store = pending_store or PendingActionStore()
        self.max_iterations = max_iterations
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(AgentState)
        builder.add_node("load", self._load)
        builder.add_node("plan", self._plan)
        builder.add_node("execute", self._execute)
        builder.add_edge(START, "load")
        builder.add_conditional_edges(
            "load",
            lambda state: state.get("next_step", "plan"),
            {"plan": "plan", "execute": "execute", "end": END},
        )
        builder.add_conditional_edges(
            "plan",
            lambda state: state.get("next_step", "end"),
            {"execute": "execute", "end": END},
        )
        builder.add_conditional_edges(
            "execute",
            lambda state: state.get("next_step", "end"),
            {"plan": "plan", "end": END},
        )
        return builder.compile()

    def run(self, *, user_id: str, project_id: str, message: str, messages: list[dict]) -> dict:
        run_id = str(uuid.uuid4())
        status = self.model.status()
        self._start_run(run_id, user_id, project_id, status)
        initial: AgentState = {
            "run_id": run_id,
            "user_id": user_id,
            "project_id": project_id,
            "latest_user_message": message,
            "messages": messages,
            "observations": [],
            "tool_calls": [],
            "iteration": 0,
            "awaiting_confirmation": False,
            "confirmed_execution": False,
            "mutated": False,
            "diagnostic_errors": [],
        }
        try:
            result = self.graph.invoke(initial, config={"recursion_limit": 40})
            final_message = result.get("final_response") or "本轮没有得到可用结果，请换一种说法再试。"
            self._finish_run(run_id, "completed", result, final_message)
            return {
                "run_id": run_id,
                "message": final_message,
                "tool_calls": result.get("tool_calls", []),
                "awaiting_confirmation": bool(result.get("awaiting_confirmation")),
                "mutated": bool(result.get("mutated")),
                "model": status,
            }
        except Exception as exc:
            final_message = "本轮处理暂时中断，项目内容没有丢失。请稍后重试。"
            self._finish_run(run_id, "failed", initial, final_message, error=str(exc))
            return {
                "run_id": run_id,
                "message": final_message,
                "tool_calls": [],
                "awaiting_confirmation": False,
                "mutated": False,
                "model": status,
            }

    def _load(self, state: AgentState) -> dict:
        pending = self.pending_store.load(state["project_id"], state["user_id"])
        normalized = self._normalize_confirmation(state["latest_user_message"])
        updates: dict = {"pending_action": pending}
        if pending and normalized == "confirm":
            updates.update(
                {
                    "decision": AgentDecision(
                        action="call_tool",
                        tool_name=pending["tool_name"],
                        arguments=pending["arguments"],
                    ).model_dump(),
                    "confirmed_execution": True,
                    "next_step": "execute",
                }
            )
            return updates
        if pending and normalized == "cancel":
            self.pending_store.clear(state["project_id"], state["user_id"])
            updates.update(
                {
                    "pending_action": None,
                    "final_response": "已取消刚才的操作，项目内容没有变化。",
                    "next_step": "end",
                }
            )
            return updates

        context_result = self.registry.execute(
            "get_project_context",
            {},
            project_id=state["project_id"],
            user_id=state["user_id"],
        )
        observations = list(state.get("observations", []))
        observations.append(self._observation("get_project_context", context_result))
        tool_calls = list(state.get("tool_calls", []))
        tool_calls.append("get_project_context")
        updates.update({"observations": observations, "tool_calls": tool_calls})
        if not context_result.get("ok"):
            updates.update(
                {
                    "final_response": context_result.get("user_message") or "无法读取当前项目。",
                    "next_step": "end",
                }
            )
        else:
            updates["next_step"] = "plan"
        return updates

    def _plan(self, state: AgentState) -> dict:
        if state.get("iteration", 0) >= self.max_iterations:
            last = state.get("observations", [])[-1] if state.get("observations") else {}
            return {
                "final_response": last.get("user_message") or "已完成当前可执行的分析。",
                "next_step": "end",
            }
        decision = self.model.decide(dict(state), self.registry.catalog())
        updates: dict = {}
        if decision.internal_error:
            diagnostics = list(state.get("diagnostic_errors", []))
            diagnostics.append(decision.internal_error)
            updates["diagnostic_errors"] = diagnostics
        if decision.action == "respond":
            updates.update(
                {"decision": decision.model_dump(), "final_response": decision.response, "next_step": "end"}
            )
            return updates
        updates.update({"decision": decision.model_dump(), "next_step": "execute"})
        return updates

    def _execute(self, state: AgentState) -> dict:
        decision = AgentDecision.model_validate(state["decision"])
        tool_name = decision.tool_name or ""
        spec = self.registry.get(tool_name)
        if not spec:
            return {"final_response": "当前智能体还不能执行这项操作。", "next_step": "end"}

        confirmed = bool(state.get("confirmed_execution"))
        result = self.registry.execute(
            tool_name,
            decision.arguments,
            project_id=state["project_id"],
            user_id=state["user_id"],
            confirmed=confirmed,
        )
        tool_calls = list(state.get("tool_calls", []))
        tool_calls.append(tool_name)
        observations = list(state.get("observations", []))
        observations.append(self._observation(tool_name, result))
        updates: dict = {
            "tool_calls": tool_calls,
            "observations": observations,
            "iteration": state.get("iteration", 0) + 1,
            "confirmed_execution": False,
            "mutated": bool(state.get("mutated") or result.get("mutated")),
        }

        if not result.get("ok"):
            updates.update({"final_response": result.get("user_message"), "next_step": "end"})
            return updates

        if spec.requires_confirmation and not confirmed:
            self.pending_store.save(
                state["project_id"],
                state["user_id"],
                tool_name,
                decision.arguments,
                result,
            )
            updates.update(
                {
                    "pending_action": {
                        "tool_name": tool_name,
                        "arguments": decision.arguments,
                    },
                    "awaiting_confirmation": True,
                    "final_response": self._confirmation_message(tool_name, decision.arguments, result),
                    "next_step": "end",
                }
            )
            return updates

        if confirmed:
            self.pending_store.clear(state["project_id"], state["user_id"])
            updates["pending_action"] = None
        updates["next_step"] = "plan"
        return updates

    @staticmethod
    def _observation(tool_name: str, result: dict) -> dict:
        return {
            "tool": tool_name,
            "ok": bool(result.get("ok")),
            "user_message": result.get("user_message") or result.get("summary"),
            "data": result.get("data", {}),
            "error_code": result.get("error_code"),
        }

    @staticmethod
    def _confirmation_message(tool_name: str, arguments: dict, result: dict) -> str:
        summary = result.get("user_message") or result.get("summary") or "操作已准备好。"
        if tool_name == "generate_scheme_candidates":
            count = arguments.get("num_schemes", 1)
            return f"{summary}\n\n将生成并保存 {count} 个方案。确认执行吗？"
        if tool_name == "update_project_brief":
            return f"{summary}\n\n确认把以上设计条件写入当前项目吗？"
        if tool_name == "generate_concept_render":
            return f"{summary}\n\n生成可能需要等待并产生图像模型费用。确认执行吗？"
        return f"{summary}\n\n确认执行吗？"

    @staticmethod
    def _normalize_confirmation(message: str) -> str | None:
        normalized = "".join(message.strip().lower().split()).rstrip("。！!?？")
        if normalized in AFFIRMATIVE_WORDS or normalized.startswith("确认"):
            return "confirm"
        if normalized in CANCEL_WORDS or normalized.startswith("取消"):
            return "cancel"
        return None

    @staticmethod
    def _start_run(run_id: str, user_id: str, project_id: str, status: dict) -> None:
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs
                (id, user_id, project_id, status, model_provider, model_name, started_at)
                VALUES (?, ?, ?, 'running', ?, ?, ?)
                """,
                (
                    run_id,
                    user_id,
                    project_id,
                    status.get("provider"),
                    status.get("model"),
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )

    @staticmethod
    def _finish_run(run_id: str, status: str, state: dict, final_message: str, error: str = "") -> None:
        with get_connection() as conn:
            conn.execute(
                """
                UPDATE agent_runs
                SET status = ?, iteration_count = ?, tool_names_json = ?, final_message = ?,
                    error_message = ?, completed_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    state.get("iteration", 0),
                    json.dumps(state.get("tool_calls", []), ensure_ascii=False),
                    final_message,
                    error or "\n".join(state.get("diagnostic_errors", [])),
                    datetime.now().isoformat(timespec="seconds"),
                    run_id,
                ),
            )


@lru_cache(maxsize=1)
def get_agent_orchestrator() -> AgentOrchestrator:
    return AgentOrchestrator()
