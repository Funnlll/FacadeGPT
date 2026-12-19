from __future__ import annotations

import json
import logging
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from services.llm_client import generate_json, provider_status

from .prompts import build_system_prompt


logger = logging.getLogger(__name__)


class AgentDecision(BaseModel):
    action: Literal["call_tool", "respond"]
    tool_name: str | None = None
    arguments: dict = Field(default_factory=dict)
    response: str | None = None
    internal_error: str | None = Field(default=None, exclude=True)


class AgentModel(Protocol):
    def decide(self, state: dict, tool_catalog: list[dict]) -> AgentDecision: ...

    def status(self) -> dict: ...


class ConfiguredAgentModel:
    """Provider-neutral planner using the project's configured LLM adapter."""

    def status(self) -> dict:
        return provider_status()

    def decide(self, state: dict, tool_catalog: list[dict]) -> AgentDecision:
        latest = state.get("latest_user_message", "")
        system_prompt = build_system_prompt(tool_catalog)
        history = state.get("messages", [])[-12:]
        observations = state.get("observations", [])[-6:]
        pending = state.get("pending_action")
        user_prompt = f"""
当前用户输入：
{latest}

最近对话：
{json.dumps(history, ensure_ascii=False, default=str)}

本轮已取得的工具结果：
{json.dumps(observations, ensure_ascii=False, default=str)}

待确认操作：
{json.dumps(pending, ensure_ascii=False, default=str) if pending else "无"}

工具定义：
{json.dumps(tool_catalog, ensure_ascii=False, default=str)}

请选择下一步。需要事实或计算时调用一个工具；已有充分结果时直接面向用户回复。
""".strip()
        schema = """
{
  "action": "call_tool|respond",
  "tool_name": "调用工具时填写，否则为 null",
  "arguments": {},
  "response": "直接回复用户时填写，否则为 null"
}
"""
        try:
            raw = generate_json(system_prompt, user_prompt, schema)
            decision = AgentDecision.model_validate(raw)
            if decision.action == "call_tool" and not decision.tool_name:
                raise ValueError("tool_name is required")
            if decision.action == "respond" and not decision.response:
                raise ValueError("response is required")
            return decision
        except Exception as exc:
            logger.exception("Agent planner failed; using deterministic fallback")
            decision = self._fallback_decision(latest, observations)
            decision.internal_error = f"{type(exc).__name__}: {exc}"
            return decision

    @staticmethod
    def _fallback_decision(message: str, observations: list[dict] | None = None) -> AgentDecision:
        for observation in reversed(observations or []):
            if (
                observation.get("tool") != "get_project_context"
                and observation.get("ok")
                and observation.get("user_message")
            ):
                return AgentDecision(action="respond", response=observation["user_message"])
        text = message.strip()
        if "木材" in text:
            return AgentDecision(
                action="respond",
                response="目前训练数据暂不支持木材，因此暂时无法可靠计算木材方案的性能。可以先使用混凝土、铝材或钢材进行比较。",
            )
        if any(word in text for word in ("已有方案", "哪些方案", "方案列表")):
            return AgentDecision(action="call_tool", tool_name="list_project_schemes")
        if "比较" in text and "方案" in text:
            return AgentDecision(action="call_tool", tool_name="compare_schemes")
        if any(word in text for word in ("底图", "建筑图片", "白模")):
            return AgentDecision(action="call_tool", tool_name="list_project_assets")
        if "生成" in text and "方案" in text:
            strategy = "balanced"
            if "碳" in text or "LCCE" in text.upper():
                strategy = "single-lcce"
            elif "成本" in text or "LCC" in text.upper():
                strategy = "single-lcc"
            elif "采光" in text or "SDA" in text.upper():
                strategy = "single-sda"
            return AgentDecision(
                action="call_tool",
                tool_name="generate_scheme_candidates",
                arguments={"strategies": [strategy], "num_schemes": 1},
            )
        if any(word in text for word in ("原理", "为什么", "规范", "影响")):
            return AgentDecision(
                action="call_tool",
                tool_name="search_facade_knowledge",
                arguments={"query": text, "limit": 5},
            )
        return AgentDecision(
            action="respond",
            response="我已经读取当前项目。你可以让我评价设计参数、比较已有方案，或指定低碳、低成本、采光优先和多目标平衡方向生成方案。",
        )
