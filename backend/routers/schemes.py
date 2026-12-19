from __future__ import annotations

import base64
import binascii
import json
import os
from pathlib import Path
import struct
from typing import Annotated
import urllib.request
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from auth import current_user_id
from database import get_connection
from services.classroom_demo import demo_render_url
from services.image_client import ImageGenerationUnavailable, generate_facade_render
from services.render_styles import render_style_options

router = APIRouter(prefix="/api", tags=["schemes"])
UserId = Annotated[str, Depends(current_user_id)]
RENDERS_DIR = Path(os.environ.get("FACADEGPT_RENDERS_DIR", Path(__file__).resolve().parents[1] / "renders"))
RENDERS_DIR.mkdir(parents=True, exist_ok=True)
CAPTURE_PATH = RENDERS_DIR / "scheme_3d_threejs.png"
ALLOWED_IMAGE_MIME_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/bmp": ".bmp",
    "image/webp": ".webp",
}
MAX_SOURCE_IMAGE_BYTES = 20 * 1024 * 1024
MIN_SOURCE_IMAGE_SIDE = 240
MAX_SOURCE_IMAGE_SIDE = 8000


class RenderRequest(BaseModel):
    view_type: str
    style: str = "photoreal_day"
    source_type: str = "model_capture"
    model_image: str | None = None
    user_image: str | None = None
    project_image_id: str | None = None
    bbox: list[int] | None = None
    quality: str = "draft"


class ProjectImageCreate(BaseModel):
    filename: str
    image: str


class CaptureRequest(BaseModel):
    image: str
    filename: str = "scheme_3d_threejs.png"


def _require_project(conn, project_id: str, user_id: str) -> None:
    exists = conn.execute("SELECT id FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
    if not exists:
        raise HTTPException(404, "Project not found")


def _require_scheme(conn, scheme_id: str, user_id: str):
    exists = conn.execute(
        """
        SELECT s.id
        FROM schemes s
        JOIN projects p ON p.id = s.project_id
        WHERE s.id = ? AND p.user_id = ?
        """,
        (scheme_id, user_id),
    ).fetchone()
    if not exists:
        raise HTTPException(404, "Scheme not found")
    return exists


def _scheme_payload(conn, scheme_id: str, user_id: str) -> dict:
    scheme = conn.execute(
        """
        SELECT s.id AS scheme_id, s.scheme_name, s.scheme_label, s.strategy,
               replace(s.created_at, ' ', 'T') || 'Z' AS created_at,
               s.description, s.risk_note, s.fitness_score, s.orientation, s.project_id,
               COALESCE(p.seed_kind, 'user') AS project_seed_kind
        FROM schemes s
        JOIN projects p ON p.id = s.project_id
        WHERE s.id = ? AND p.user_id = ?
        """,
        (scheme_id, user_id),
    ).fetchone()
    if not scheme:
        raise HTTPException(404, "Scheme not found")
    params = conn.execute("SELECT * FROM scheme_params WHERE scheme_id=?", (scheme_id,)).fetchone()
    perf = conn.execute("SELECT * FROM scheme_performance WHERE scheme_id=?", (scheme_id,)).fetchone()
    return {"scheme": dict(scheme) | {"params": dict(params), "performance": dict(perf)}}


@router.get("/schemes/{scheme_id}")
def get_scheme(scheme_id: str, user_id: UserId):
    with get_connection() as conn:
        return _scheme_payload(conn, scheme_id, user_id)


@router.delete("/schemes/{scheme_id}", status_code=204)
def delete_scheme(scheme_id: str, user_id: UserId):
    with get_connection() as conn:
        _require_scheme(conn, scheme_id, user_id)
        local_images = [
            image_url
            for row in conn.execute(
                """
                SELECT image_url, source_image_url, project_image_id
                FROM render_images
                WHERE scheme_id = ? AND COALESCE(provider, '') != 'demo-seed'
                """,
                (scheme_id,),
            ).fetchall()
            for image_url in (row["image_url"], None if row["project_image_id"] else row["source_image_url"])
            if image_url and image_url.startswith("/renders/")
        ]
        conn.execute("DELETE FROM schemes WHERE id = ?", (scheme_id,))

    for image_url in local_images:
        _delete_local_render(image_url)
    return Response(status_code=204)


@router.get("/schemes/{scheme_id}/teaching-feedback")
def get_feedback(scheme_id: str, user_id: UserId):
    with get_connection() as conn:
        feedback = conn.execute(
            """
            SELECT tf.key_conflict, tf.priority, tf.avoid, tf.next_step, tf.discussion
            FROM teaching_feedback tf
            JOIN schemes s ON s.id = tf.scheme_id
            JOIN projects p ON p.id = s.project_id
            WHERE tf.scheme_id = ? AND p.user_id = ?
            """,
            (scheme_id, user_id),
        ).fetchone()
        if not feedback:
            raise HTTPException(404, "Feedback not found")
        return dict(feedback)


@router.get("/render/view-options")
def view_options():
    return {
        "views": [
            {"id": "indoor", "name": "室内人视角", "description": "从室内看向窗外"},
            {"id": "outdoor", "name": "室外视角", "description": "街道人视角度"},
            {"id": "axonometric", "name": "轴测视角", "description": "45度俯视轴测"},
            {"id": "elevation", "name": "立面正视图", "description": "正投影立面"},
        ]
    }


@router.get("/render/style-options")
def style_options():
    return {"styles": render_style_options()}


@router.post("/projects/{project_id}/images", status_code=201)
def create_project_image(project_id: str, payload: ProjectImageCreate, user_id: UserId):
    image_id = str(uuid.uuid4())
    image = _validated_image_data_url(payload.image, "building image")
    filename = Path(payload.filename or "building.jpg").name[:160]
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
    image_url = _persist_data_image(image, image_id, "base")
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO project_images
            (id, project_id, original_filename, image_url, width, height, size_bytes, mime_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (image_id, project_id, filename, image_url, image["width"], image["height"], len(image["bytes"]), image["mime_type"]),
        )
    return {
        "id": image_id, "project_id": project_id, "original_filename": filename,
        "image_url": image_url, "width": image["width"], "height": image["height"],
        "size_bytes": len(image["bytes"]), "mime_type": image["mime_type"],
    }


@router.get("/projects/{project_id}/images")
def list_project_images(project_id: str, user_id: UserId):
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        rows = conn.execute(
            """
            SELECT id, project_id, original_filename, image_url, width, height, size_bytes, mime_type,
                   CASE WHEN image_url LIKE '/demo-renders/guangzhou-west-base-%' THEN 1 ELSE 0 END AS is_preset,
                   replace(created_at, ' ', 'T') || 'Z' AS created_at
            FROM project_images WHERE project_id = ? ORDER BY created_at DESC, rowid DESC
            """,
            (project_id,),
        ).fetchall()
    return {"images": [dict(row) for row in rows]}


@router.delete("/projects/{project_id}/images/{image_id}", status_code=204)
def delete_project_image(project_id: str, image_id: str, user_id: UserId):
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        row = conn.execute(
            "SELECT image_url FROM project_images WHERE id = ? AND project_id = ?", (image_id, project_id)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Project image not found")
        if row["image_url"].startswith("/demo-renders/guangzhou-west-base-"):
            raise HTTPException(400, "预设课堂底图不能删除")
        conn.execute("DELETE FROM project_images WHERE id = ?", (image_id,))
    _delete_local_render(row["image_url"])
    return Response(status_code=204)


@router.get("/projects/{project_id}/renders")
def get_project_renders(project_id: str, user_id: UserId):
    with get_connection() as conn:
        _require_project(conn, project_id, user_id)
        rows = conn.execute(
            """
            SELECT r.id, r.scheme_id, r.project_image_id, r.view_type, r.image_url, r.source_type,
                   r.source_image_url, r.status, r.provider, r.prompt, r.selection_json, r.quality,
                   r.error_message, s.scheme_name, s.scheme_label, pi.original_filename,
                   replace(r.created_at, ' ', 'T') || 'Z' AS created_at
            FROM render_images r
            JOIN schemes s ON s.id = r.scheme_id
            LEFT JOIN project_images pi ON pi.id = r.project_image_id
            WHERE s.project_id = ? ORDER BY r.created_at DESC, r.rowid DESC
            """,
            (project_id,),
        ).fetchall()
    return {"renders": [dict(row) for row in rows]}


@router.get("/schemes/{scheme_id}/renders")
def get_scheme_renders(scheme_id: str, user_id: UserId):
    with get_connection() as conn:
        _require_scheme(conn, scheme_id, user_id)
        rows = conn.execute(
            """
            SELECT id, scheme_id, project_image_id, view_type, image_url, source_type, source_image_url,
                   status, provider, prompt, selection_json, quality, error_message,
                   replace(created_at, ' ', 'T') || 'Z' AS created_at
            FROM render_images
            WHERE scheme_id = ?
            ORDER BY created_at DESC
            """,
            (scheme_id,),
        ).fetchall()
    return {"renders": [dict(row) for row in rows]}


@router.post("/schemes/{scheme_id}/render")
def render_scheme(scheme_id: str, payload: RenderRequest, user_id: UserId):
    render_id = str(uuid.uuid4())
    if payload.source_type not in {"model_capture", "user_image"}:
        raise HTTPException(400, "source_type must be model_capture or user_image")
    if payload.quality not in {"draft", "final"}:
        raise HTTPException(400, "quality must be draft or final")

    with get_connection() as conn:
        scheme = _scheme_payload(conn, scheme_id, user_id)["scheme"]
        source_type = payload.source_type
        project_image_id = payload.project_image_id if source_type == "user_image" else None
        project_image = None
        if project_image_id:
            project_image = conn.execute(
                """
                SELECT pi.* FROM project_images pi
                JOIN projects p ON p.id = pi.project_id
                WHERE pi.id = ? AND pi.project_id = ? AND p.user_id = ?
                """,
                (project_image_id, scheme["project_id"], user_id),
            ).fetchone()
            if not project_image:
                raise HTTPException(404, "Project image not found")
            source_image_url = project_image["image_url"]

        preset_url = None
        if str(scheme["project_seed_kind"]).startswith("demo_") and project_image is not None:
            preset_url = demo_render_url(scheme["strategy"], project_image["image_url"])

        if preset_url:
            bbox = _validated_bbox(payload.bbox, dict(project_image)) if payload.bbox else None
            image_url = preset_url
            status = "completed"
            generated = {
                "provider": "demo-preset",
                "source_type": source_type,
                "prompt": "广州西向办公建筑课堂演示预制效果图",
            }
        else:
            model_image = _validated_image_data_url(payload.model_image, "3D model capture")
            if project_image is not None:
                user_image = _load_persisted_image(project_image["image_url"])
            else:
                user_image = _validated_image_data_url(payload.user_image, "uploaded building image") if source_type == "user_image" else None
                source_image_url = _persist_data_image(user_image or model_image, render_id, "source")
            bbox = _validated_bbox(payload.bbox, user_image) if payload.bbox else None
            try:
                generated = generate_facade_render(
                    scheme,
                    payload.view_type,
                    payload.style,
                    source_type=source_type,
                    model_image=model_image["data_url"],
                    user_image=user_image["data_url"] if user_image else None,
                    bbox=bbox,
                    quality=payload.quality,
                )
                image_url = _persist_remote_image(generated["image_url"], render_id)
                status = generated["status"]
            except ImageGenerationUnavailable as exc:
                image_url = ""
                status = "fallback"
                generated = {"error": str(exc), "provider": "dashscope", "source_type": source_type}
        conn.execute(
            """
            INSERT INTO render_images (
                id, scheme_id, project_image_id, view_type, image_url, source_type,
                source_image_url, status, provider, prompt, selection_json, quality, error_message
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                render_id,
                scheme_id,
                project_image_id,
                payload.view_type,
                image_url,
                source_type,
                source_image_url,
                status,
                generated.get("provider"),
                generated.get("prompt"),
                json.dumps(bbox) if bbox else None,
                payload.quality,
                generated.get("error"),
            ),
        )
    return {
        **generated,
        "render_id": render_id,
        "scheme_id": scheme_id,
        "image_url": image_url,
        "source_image_url": source_image_url,
        "project_image_id": project_image_id,
        "quality": payload.quality,
        "status": status,
        "source_type": source_type,
    }


def _delete_local_render(image_url: str | None) -> None:
    if not image_url or not image_url.startswith("/renders/"):
        return
    path = (RENDERS_DIR / Path(image_url).name).resolve()
    if path.parent == RENDERS_DIR.resolve():
        path.unlink(missing_ok=True)
        if os.environ.get("OSS_BUCKET"):
            try:
                from services import oss_store
                oss_store.delete_render(f"renders/{path.name}")
            except Exception:
                pass


def _load_persisted_image(image_url: str) -> dict:
    if not image_url.startswith("/renders/"):
        raise HTTPException(400, "Stored building image is unavailable locally")
    path = (RENDERS_DIR / Path(image_url).name).resolve()
    if path.parent != RENDERS_DIR.resolve():
        raise HTTPException(400, "Stored building image path is invalid")
    if not path.is_file() and os.environ.get("OSS_BUCKET"):
        try:
            from services import oss_store
            oss_store.download_render(f"renders/{path.name}", path)
        except Exception:
            pass
    if not path.is_file():
        raise HTTPException(404, "Stored building image file was not found")
    mime = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".bmp": "image/bmp", ".webp": "image/webp",
    }.get(path.suffix.lower())
    if not mime:
        raise HTTPException(400, "Stored building image type is unsupported")
    data_url = f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
    return _validated_image_data_url(data_url, "stored building image")


def _upload_render_to_oss(path: Path) -> None:
    if not os.environ.get("OSS_BUCKET"):
        return
    try:
        from services import oss_store

        oss_store.upload_render(path)
    except Exception:
        pass


def _persist_remote_image(remote_url: str, render_id: str) -> str:
    path = RENDERS_DIR / f"{render_id}.png"
    try:
        request = urllib.request.Request(remote_url, headers={"User-Agent": "FacadeGPT/1.0"})
        with urllib.request.urlopen(request, timeout=45) as response:
            path.write_bytes(response.read())
        _upload_render_to_oss(path)
        return f"/renders/{path.name}"
    except Exception:
        return remote_url


def _persist_data_image(image: dict, render_id: str, role: str) -> str:
    suffix = image["extension"]
    path = RENDERS_DIR / f"{render_id}-{role}{suffix}"
    path.write_bytes(image["bytes"])
    _upload_render_to_oss(path)
    return f"/renders/{path.name}"


def _validated_image_data_url(data_url: str | None, label: str) -> dict:
    if not data_url:
        raise HTTPException(400, f"{label} is required")
    if not data_url.startswith("data:image/") or ";base64," not in data_url:
        raise HTTPException(400, f"{label} must be a base64 image data URL")

    header, raw_b64 = data_url.split(",", 1)
    mime_type = header[5:].split(";", 1)[0].lower()
    if mime_type not in ALLOWED_IMAGE_MIME_TYPES:
        raise HTTPException(400, f"{label} must be JPEG, PNG, BMP, or WEBP")
    try:
        image_bytes = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(400, f"{label} contains invalid base64 data") from exc

    if len(image_bytes) > MAX_SOURCE_IMAGE_BYTES:
        raise HTTPException(400, f"{label} must be 20MB or smaller")
    detected = _detect_image_type(image_bytes)
    if not detected:
        raise HTTPException(400, f"{label} is not a supported image")
    detected_mime = "image/jpeg" if detected == "jpeg" else f"image/{detected}"
    if detected_mime != mime_type and not (mime_type == "image/jpg" and detected_mime == "image/jpeg"):
        raise HTTPException(400, f"{label} image type does not match the data URL")

    width, height = _image_dimensions(image_bytes, detected)
    if (
        width < MIN_SOURCE_IMAGE_SIDE
        or height < MIN_SOURCE_IMAGE_SIDE
        or width > MAX_SOURCE_IMAGE_SIDE
        or height > MAX_SOURCE_IMAGE_SIDE
    ):
        raise HTTPException(400, f"{label} dimensions must be between 240 and 8000 pixels")
    aspect = width / height
    if aspect < 1 / 8 or aspect > 8:
        raise HTTPException(400, f"{label} aspect ratio must be between 1:8 and 8:1")

    canonical_mime = "image/jpeg" if detected_mime == "image/jpeg" else mime_type
    canonical_b64 = base64.b64encode(image_bytes).decode("ascii")
    return {
        "data_url": f"data:{canonical_mime};base64,{canonical_b64}",
        "mime_type": canonical_mime,
        "extension": ALLOWED_IMAGE_MIME_TYPES[canonical_mime],
        "bytes": image_bytes,
        "width": width,
        "height": height,
    }


def _validated_bbox(bbox: list[int] | None, image: dict | None) -> list[int] | None:
    if bbox is None:
        return None
    if image is None:
        raise HTTPException(400, "bbox can only be used with an uploaded building image")
    if len(bbox) != 4:
        raise HTTPException(400, "bbox must contain [x1, y1, x2, y2]")
    try:
        x1, y1, x2, y2 = [int(value) for value in bbox]
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "bbox must contain integer pixel coordinates") from exc
    x1 = max(0, min(image["width"], x1))
    x2 = max(0, min(image["width"], x2))
    y1 = max(0, min(image["height"], y1))
    y2 = max(0, min(image["height"], y2))
    if x2 <= x1 or y2 <= y1:
        raise HTTPException(400, "bbox must cover a visible image area")
    return [x1, y1, x2, y2]


def _detect_image_type(image_bytes: bytes) -> str | None:
    if image_bytes.startswith(b"\xff\xd8"):
        return "jpeg"
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if image_bytes.startswith(b"BM"):
        return "bmp"
    if len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        return "webp"
    return None


def _image_dimensions(image_bytes: bytes, image_type: str) -> tuple[int, int]:
    if image_type == "png":
        if len(image_bytes) < 24 or image_bytes[:8] != b"\x89PNG\r\n\x1a\n":
            raise HTTPException(400, "Invalid PNG image")
        width, height = struct.unpack(">II", image_bytes[16:24])
        return width, height
    if image_type == "jpeg":
        return _jpeg_dimensions(image_bytes)
    if image_type == "bmp":
        if len(image_bytes) < 26:
            raise HTTPException(400, "Invalid BMP image")
        width = struct.unpack("<I", image_bytes[18:22])[0]
        height = abs(struct.unpack("<i", image_bytes[22:26])[0])
        return width, height
    if image_type == "webp":
        return _webp_dimensions(image_bytes)
    raise HTTPException(400, "Unsupported image type")


def _jpeg_dimensions(image_bytes: bytes) -> tuple[int, int]:
    if image_bytes[:2] != b"\xff\xd8":
        raise HTTPException(400, "Invalid JPEG image")
    index = 2
    while index + 1 < len(image_bytes):
        if image_bytes[index] != 0xFF:
            index += 1
            continue
        marker = image_bytes[index + 1]
        index += 2
        while marker == 0xFF:
            if index >= len(image_bytes):
                raise HTTPException(400, "Could not read JPEG dimensions")
            marker = image_bytes[index]
            index += 1
        if marker in {0xD8, 0xD9, 0x01} or 0xD0 <= marker <= 0xD7:
            continue
        if index + 2 > len(image_bytes):
            break
        segment_length = struct.unpack(">H", image_bytes[index : index + 2])[0]
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
            if index + 7 > len(image_bytes):
                break
            height, width = struct.unpack(">HH", image_bytes[index + 3 : index + 7])
            return width, height
        index += segment_length
    raise HTTPException(400, "Could not read JPEG dimensions")


def _webp_dimensions(image_bytes: bytes) -> tuple[int, int]:
    if len(image_bytes) < 30 or image_bytes[:4] != b"RIFF" or image_bytes[8:12] != b"WEBP":
        raise HTTPException(400, "Invalid WEBP image")
    chunk = image_bytes[12:16]
    if chunk == b"VP8 ":
        if len(image_bytes) < 30:
            raise HTTPException(400, "Invalid WEBP image")
        width = struct.unpack("<H", image_bytes[26:28])[0] & 0x3FFF
        height = struct.unpack("<H", image_bytes[28:30])[0] & 0x3FFF
        return width, height
    if chunk == b"VP8L":
        if len(image_bytes) < 25:
            raise HTTPException(400, "Invalid WEBP image")
        bits = struct.unpack("<I", image_bytes[21:25])[0]
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
        return width, height
    if chunk == b"VP8X":
        if len(image_bytes) < 30:
            raise HTTPException(400, "Invalid WEBP image")
        width = int.from_bytes(image_bytes[24:27], "little") + 1
        height = int.from_bytes(image_bytes[27:30], "little") + 1
        return width, height
    raise HTTPException(400, "Could not read WEBP dimensions")


@router.post("/capture")
def capture_image(payload: CaptureRequest):
    try:
        b64 = payload.image.split(",", 1)[-1]
        output_path = CAPTURE_PATH
        output_path.write_bytes(base64.b64decode(b64))
        return {"saved": str(output_path), "status": "ok"}
    except Exception as exc:
        raise HTTPException(400, f"Failed to save capture: {exc}") from exc
