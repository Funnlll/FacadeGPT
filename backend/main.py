from __future__ import annotations

import mimetypes
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from database import init_db
from routers.lab import router as lab_router
from routers.projects import router as projects_router
from routers.schemes import router as schemes_router
from routers.knowledge import router as knowledge_router
from routers.agent_tools import router as agent_tools_router
from routers.agent import router as agent_router

app = FastAPI(title="FacadeGPT", version="1.0.0")

# 允许开发环境以及任意生产域名访问。没有登录态，无需 credentials。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def disable_local_asset_cache(request: Request, call_next):
    response = await call_next(request)
    if (
        os.environ.get("FACADEGPT_DISABLE_ASSET_CACHE", "").strip() == "1"
        and request.url.path.startswith("/assets/")
    ):
        response.headers["Cache-Control"] = "no-store"
        if "etag" in response.headers:
            del response.headers["etag"]
    return response


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/oss-status")
def oss_status():
    if not os.environ.get("OSS_BUCKET"):
        return {"enabled": False}
    from services import oss_store

    return oss_store.sync_status()


@app.post("/api/oss-test")
def oss_test():
    import traceback

    try:
        from database import DB_PATH
        from services import oss_store

        ok = oss_store.upload_db(DB_PATH)
        return {"upload_ok": ok, **oss_store.sync_status()}
    except Exception:
        return {"upload_ok": False, "traceback": traceback.format_exc()}


app.include_router(projects_router)
app.include_router(schemes_router)
app.include_router(knowledge_router)
app.include_router(lab_router)
app.include_router(agent_tools_router)
app.include_router(agent_router)

FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"

# Windows may inherit a registry mapping that serves JavaScript as text/plain.
# Module scripts require a JavaScript MIME type or browsers refuse to execute them.
mimetypes.add_type("application/javascript", ".js", strict=True)
mimetypes.add_type("application/javascript", ".mjs", strict=True)

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")
    frontend_data = FRONTEND_DIST / "data"
    if frontend_data.exists():
        app.mount("/data", StaticFiles(directory=frontend_data), name="frontend-data")

RENDERS_DIR = Path(os.environ.get("FACADEGPT_RENDERS_DIR", Path(__file__).resolve().parent / "renders"))
RENDERS_DIR.mkdir(parents=True, exist_ok=True)

CONTENT_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".bmp": "image/bmp"}


@app.get("/renders/{filename}")
def render_with_oss_fallback(filename: str):
    local = RENDERS_DIR / filename
    if not local.exists() and os.environ.get("OSS_BUCKET"):
        try:
            from services import oss_store

            oss_store.download_render(f"renders/{filename}", local)
        except Exception:
            pass
    if local.exists():
        media_type = CONTENT_TYPES.get(local.suffix.lower(), "application/octet-stream")
        return FileResponse(local, media_type=media_type)
    return Response(status_code=404)

DEMO_RENDERS_DIR = Path(__file__).resolve().parent / "demo_renders"
DEMO_RENDERS_DIR.mkdir(exist_ok=True)
app.mount("/demo-renders", StaticFiles(directory=DEMO_RENDERS_DIR), name="demo-renders")


@app.get("/")
def frontend_index():
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return {"message": "Frontend is not built. Run npm.cmd run build in frontend/."}


@app.get("/{full_path:path}")
def frontend_fallback(full_path: str):
    if full_path.startswith("api/"):
        return {"detail": "Not Found"}
    index = FRONTEND_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return {"message": "Frontend is not built. Run npm.cmd run build in frontend/."}
