from __future__ import annotations

import re
import os
from datetime import datetime
from typing import Annotated
from uuid import uuid4

from fastapi import Cookie, Header, HTTPException, Response

DEFAULT_LOCAL_USER_ID = "local-anonymous-user"
USER_ID_COOKIE_NAME = "facadegpt_user_id"
USER_ID_COOKIE_MAX_AGE = 60 * 60 * 24 * 365
USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{3,128}$")


def _valid_user_id(value: str | None) -> str | None:
    user_id = (value or "").strip()
    return user_id if USER_ID_PATTERN.fullmatch(user_id) else None


def _cookie_secure() -> bool:
    configured = os.environ.get("FACADEGPT_COOKIE_SECURE", "").strip().lower()
    return configured in {"1", "true", "yes", "on"}


def current_user_id(
    response: Response,
    x_facadegpt_user_id: Annotated[str | None, Header(alias="X-FacadeGPT-User-Id")] = None,
    facadegpt_user_id: Annotated[str | None, Cookie(alias=USER_ID_COOKIE_NAME)] = None,
) -> str:
    cookie_user_id = _valid_user_id(facadegpt_user_id)
    header_user_id = _valid_user_id(x_facadegpt_user_id)
    if x_facadegpt_user_id and not header_user_id:
        raise HTTPException(400, "Invalid FacadeGPT user id")
    user_id = cookie_user_id or header_user_id or f"local:{uuid4()}"
    response.set_cookie(
        key=USER_ID_COOKIE_NAME,
        value=user_id,
        max_age=USER_ID_COOKIE_MAX_AGE,
        path="/",
        secure=_cookie_secure(),
        httponly=True,
        samesite="lax",
    )
    return user_id


def ensure_user(conn, user_id: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        """
        INSERT INTO users (id, seed_project_created, created_at, last_seen_at)
        VALUES (?, 0, ?, ?)
        ON CONFLICT(id) DO UPDATE SET last_seen_at = excluded.last_seen_at
        """,
        (user_id, now, now),
    )
