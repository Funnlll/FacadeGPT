from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user_id
from database import get_connection
from services.agent import get_agent_orchestrator
from services.llm_client import provider_status


router = APIRouter(prefix="/api/agent", tags=["agent"])
UserId = Annotated[str, Depends(current_user_id)]


class AgentChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


@router.get("/status")
def agent_status():
    orchestrator = get_agent_orchestrator()
    return {
        "runtime": "langgraph",
        "dify_required": False,
        "model": provider_status(),
        "tools": [
            {
                "name": item["name"],
                "domain": item["domain"],
                "read_only": item["read_only"],
                "requires_confirmation": item["requires_confirmation"],
            }
            for item in orchestrator.registry.catalog()
        ],
    }


@router.post("/projects/{project_id}/chat")
def chat_with_agent(project_id: str, payload: AgentChatRequest, user_id: UserId):
    message = payload.message.strip()
    if not message:
        raise HTTPException(400, "消息不能为空")

    now = datetime.now().isoformat(timespec="seconds")
    user_message = {
        "message_id": str(uuid.uuid4()),
        "role": "user",
        "content": message,
        "created_at": now,
    }
    with get_connection() as conn:
        project = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()
        if not project:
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

    agent_result = get_agent_orchestrator().run(
        user_id=user_id,
        project_id=project_id,
        message=message,
        messages=history,
    )
    assistant_message = {
        "message_id": str(uuid.uuid4()),
        "role": "assistant",
        "content": agent_result["message"],
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO project_messages (id, project_id, role, content, created_at) VALUES (?, ?, 'assistant', ?, ?)",
            (
                assistant_message["message_id"],
                project_id,
                assistant_message["content"],
                assistant_message["created_at"],
            ),
        )
        conn.execute(
            "UPDATE projects SET updated_at = ? WHERE id = ? AND user_id = ?",
            (assistant_message["created_at"], project_id, user_id),
        )
    return {
        "user_message": user_message,
        "assistant_message": assistant_message,
        "agent": {
            "run_id": agent_result["run_id"],
            "tool_calls": agent_result["tool_calls"],
            "awaiting_confirmation": agent_result["awaiting_confirmation"],
            "mutated": agent_result["mutated"],
        },
    }
