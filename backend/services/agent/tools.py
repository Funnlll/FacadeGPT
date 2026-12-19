from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from routers import agent_tools
from routers.lab import LabParams


class ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmptyArguments(ToolArguments):
    pass


class SearchKnowledgeArguments(ToolArguments):
    query: str = Field(min_length=2, max_length=1000)
    limit: int = Field(5, ge=1, le=8)


class EvaluateDesignArguments(ToolArguments):
    params: LabParams
    orientation: str | None = None


class CompareSchemesArguments(ToolArguments):
    scheme_ids: list[str] = Field(default_factory=list, max_length=12)


class UpdateProjectBriefArguments(ToolArguments):
    natural_language: str = Field(min_length=4, max_length=4000)


class GenerateSchemesArguments(ToolArguments):
    strategies: list[str] = Field(default_factory=lambda: ["balanced"], min_length=1, max_length=4)
    num_schemes: int = Field(1, ge=1, le=4)


class GenerateRenderArguments(ToolArguments):
    scheme_id: str
    project_image_id: str
    view_type: str = "elevation"
    style: str = "photoreal_day"
    quality: str = "draft"


ToolHandler = Callable[[str, str, BaseModel, bool], dict]


@dataclass(frozen=True)
class AgentToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: ToolHandler
    domain: str
    read_only: bool = True
    requires_confirmation: bool = False
    may_incur_cost: bool = False

    def catalog_entry(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "domain": self.domain,
            "read_only": self.read_only,
            "requires_confirmation": self.requires_confirmation,
            "may_incur_cost": self.may_incur_cost,
            "input_schema": self.input_model.model_json_schema(),
        }


def _context(project_id: str, user_id: str, _payload: BaseModel, _confirmed: bool) -> dict:
    return agent_tools.get_project_context(project_id, _key=None, user_id=user_id)


def _knowledge(project_id: str, user_id: str, payload: SearchKnowledgeArguments, _confirmed: bool) -> dict:
    return agent_tools.search_facade_knowledge(
        project_id,
        agent_tools.KnowledgeSearchRequest(**payload.model_dump()),
        _key=None,
        user_id=user_id,
    )


def _evaluate(project_id: str, user_id: str, payload: EvaluateDesignArguments, _confirmed: bool) -> dict:
    return agent_tools.evaluate_design_parameters(
        project_id,
        agent_tools.EvaluateDesignRequest(**payload.model_dump()),
        _key=None,
        user_id=user_id,
    )


def _list_schemes(project_id: str, user_id: str, _payload: BaseModel, _confirmed: bool) -> dict:
    return agent_tools.list_project_schemes(project_id, _key=None, user_id=user_id)


def _compare(project_id: str, user_id: str, payload: CompareSchemesArguments, _confirmed: bool) -> dict:
    return agent_tools.compare_schemes(
        project_id,
        agent_tools.CompareSchemesRequest(**payload.model_dump()),
        _key=None,
        user_id=user_id,
    )


def _update_brief(project_id: str, user_id: str, payload: UpdateProjectBriefArguments, confirmed: bool) -> dict:
    return agent_tools.update_project_brief(
        project_id,
        agent_tools.ProjectBriefRequest(**payload.model_dump(), confirmed=confirmed),
        _key=None,
        user_id=user_id,
    )


def _generate_schemes(project_id: str, user_id: str, payload: GenerateSchemesArguments, confirmed: bool) -> dict:
    return agent_tools.generate_scheme_candidates(
        project_id,
        agent_tools.GenerateSchemesRequest(**payload.model_dump(), confirmed=confirmed),
        _key=None,
        user_id=user_id,
    )


def _list_assets(project_id: str, user_id: str, _payload: BaseModel, _confirmed: bool) -> dict:
    return agent_tools.list_project_assets(project_id, _key=None, user_id=user_id)


def _generate_render(_project_id: str, user_id: str, payload: GenerateRenderArguments, confirmed: bool) -> dict:
    data = payload.model_dump()
    scheme_id = data.pop("scheme_id")
    return agent_tools.generate_concept_render(
        scheme_id,
        agent_tools.GenerateRenderRequest(**data, confirmed=confirmed),
        _key=None,
        user_id=user_id,
    )


DEFAULT_TOOL_SPECS = (
    AgentToolSpec(
        "get_project_context",
        "读取当前项目的地点、气候、建筑类型、朝向、参数范围、方案数量和底图数量。处理项目问题时优先使用。",
        EmptyArguments,
        _context,
        "project",
    ),
    AgentToolSpec(
        "search_facade_knowledge",
        "检索建筑表皮、遮阳、采光和建筑物理知识。仅用于原理、规范和设计知识问题，不用于判断软件支持哪些参数。",
        SearchKnowledgeArguments,
        _knowledge,
        "knowledge",
    ),
    AgentToolSpec(
        "evaluate_design_parameters",
        "使用指定朝向的代理模型预测一组已知设计参数的 LCCE、LCC 和 sDA。",
        EvaluateDesignArguments,
        _evaluate,
        "solar_thermal",
    ),
    AgentToolSpec(
        "list_project_schemes",
        "读取当前项目中已经保存的设计方案及其性能。",
        EmptyArguments,
        _list_schemes,
        "project",
    ),
    AgentToolSpec(
        "compare_schemes",
        "比较当前项目中的指定方案；scheme_ids 留空时比较全部方案。",
        CompareSchemesArguments,
        _compare,
        "decision_support",
    ),
    AgentToolSpec(
        "update_project_brief",
        "把自然语言设计要求解析为项目条件和参数范围，并在确认后写入项目。",
        UpdateProjectBriefArguments,
        _update_brief,
        "project",
        read_only=False,
        requires_confirmation=True,
    ),
    AgentToolSpec(
        "generate_scheme_candidates",
        "按低碳、低成本、采光或多目标平衡方向生成并保存优化方案。",
        GenerateSchemesArguments,
        _generate_schemes,
        "optimization",
        read_only=False,
        requires_confirmation=True,
    ),
    AgentToolSpec(
        "list_project_assets",
        "读取项目内可用于概念效果图的建筑底图。",
        EmptyArguments,
        _list_assets,
        "visualization",
    ),
    AgentToolSpec(
        "generate_concept_render",
        "把已保存的遮阳方案应用到选定建筑底图，生成概念效果图。",
        GenerateRenderArguments,
        _generate_render,
        "visualization",
        read_only=False,
        requires_confirmation=True,
        may_incur_cost=True,
    ),
)


class AgentToolRegistry:
    def __init__(self, specs: tuple[AgentToolSpec, ...] = DEFAULT_TOOL_SPECS):
        self._specs = {spec.name: spec for spec in specs}

    def catalog(self) -> list[dict]:
        return [spec.catalog_entry() for spec in self._specs.values()]

    def get(self, name: str) -> AgentToolSpec | None:
        return self._specs.get(name)

    def execute(
        self,
        name: str,
        arguments: dict,
        *,
        project_id: str,
        user_id: str,
        confirmed: bool = False,
    ) -> dict:
        spec = self.get(name)
        if not spec:
            return self._failure("UNKNOWN_TOOL", "当前智能体还不能执行这项操作。", name)
        try:
            payload = spec.input_model.model_validate(arguments or {})
        except ValidationError:
            return self._failure(
                "INVALID_ARGUMENTS",
                "当前信息不足或超出工具支持范围，请补充设计条件后再试。",
                name,
            )
        try:
            result = spec.handler(project_id, user_id, payload, confirmed)
        except HTTPException as exc:
            if exc.status_code == 404:
                message = "没有找到对应的项目、方案或资源，请确认当前项目后再试。"
            elif exc.status_code in {401, 403}:
                message = "当前账户无权执行这项操作。"
            elif exc.status_code == 422:
                message = "部分输入条件不在当前模型支持范围内，请调整后再试。"
            else:
                message = "这项操作暂时无法完成，请稍后重试。"
            return self._failure(f"HTTP_{exc.status_code}", message, name)
        except Exception:
            return self._failure(
                "TOOL_EXECUTION_FAILED",
                "这项分析暂时无法完成，已保留当前项目内容，可以调整条件后重试。",
                name,
            )
        result = dict(result)
        result.setdefault("user_message", result.get("summary") or "操作已完成。")
        result["mutated"] = bool(result.get("ok", True) and not spec.read_only and confirmed)
        return result

    @staticmethod
    def _failure(code: str, message: str, tool_name: str) -> dict:
        return {
            "ok": False,
            "tool": tool_name,
            "error_code": code,
            "user_message": message,
            "data": {},
            "warnings": [],
            "mutated": False,
        }
