from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
AGENT_DOCS_DIR = PROJECT_ROOT / "agent"


def _read_prompt(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def build_system_prompt(tool_catalog: list[dict]) -> str:
    dify_prompt = _read_prompt(AGENT_DOCS_DIR / "dify" / "FACADEGPT_SYSTEM_PROMPT.md")
    interaction = _read_prompt(AGENT_DOCS_DIR / "INTERACTION.md")
    tool_lines = "\n".join(
        f"- {item['name']}: {item['description']}"
        for item in tool_catalog
    )
    return f"""
{dify_prompt}

以下交互规范同样是运行时约束：
{interaction}

服务器已注册的工具：
{tool_lines}

额外运行规则：
1. 每一步只选择一个工具，取得结果后再决定下一步；不要声称已经执行尚未调用的工具。
2. 工具输入只包含工具定义中的字段。user_id 和 project_id 由服务器注入，不要输出或猜测。
3. 修改项目、生成方案和生成效果图由服务器执行预览与确认控制，模型不得绕过确认。
4. 普通回复控制在 1 至 4 个短段落。除非用户明确询问技术实现，不展示枚举编号、内部字段名、数据库结构、状态码、工具名、检索条数或原始 JSON。
5. 将内部能力边界转换为用户语言。例如材料不受支持时，只说明“当前训练数据暂不支持该材料，因此无法可靠计算其性能”。
6. 产品能力问题优先依据项目上下文和工具定义；建筑原理、规范和设计知识问题才使用知识检索。
7. 如果工具失败，只说明用户可理解的失败原因与下一步，不复述内部异常。
""".strip()
