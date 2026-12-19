from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import logging

logger = logging.getLogger("oss_store")

OSS_ENABLED = bool(os.environ.get("OSS_BUCKET"))
OSS_BUCKET = os.environ.get("OSS_BUCKET", "")
OSS_ENDPOINT = os.environ.get("OSS_ENDPOINT", "oss-cn-hangzhou-internal.aliyuncs.com")
OSS_DB_KEY = os.environ.get("OSS_DB_KEY", "db/facadegpt.db")
OSS_RENDERS_PREFIX = os.environ.get("OSS_RENDERS_PREFIX", "renders/")

_bucket = None
_bucket_lock = threading.Lock()

_sync_state = {"last_upload": None, "last_error": None, "uploads": 0}


def sync_status() -> dict:
    return {
        "enabled": OSS_ENABLED,
        "bucket": OSS_BUCKET,
        "endpoint": OSS_ENDPOINT,
        "uploads": _sync_state["uploads"],
        "last_upload": _sync_state["last_upload"],
        "last_error": _sync_state["last_error"],
    }


def _get_bucket():
    global _bucket
    if not OSS_ENABLED:
        return None
    if _bucket is not None:
        return _bucket
    with _bucket_lock:
        if _bucket is not None:
            return _bucket
        try:
            import oss2
        except ImportError:
            logger.warning("oss2 not installed; OSS sync disabled")
            return None
        ak_id = os.environ.get("ALIBABA_CLOUD_ACCESS_KEY_ID")
        ak_secret = os.environ.get("ALIBABA_CLOUD_ACCESS_KEY_SECRET")
        token = os.environ.get("ALIBABA_CLOUD_SECURITY_TOKEN")
        if not (ak_id and ak_secret):
            logger.warning("FC credentials not found; OSS sync disabled")
            return None
        if token:
            auth = oss2.StsAuth(ak_id, ak_secret, token)
        else:
            auth = oss2.Auth(ak_id, ak_secret)
        _bucket = oss2.Bucket(auth, OSS_ENDPOINT, OSS_BUCKET, connect_timeout=10)
        return _bucket


def download_db(local_path: Path) -> bool:
    bucket = _get_bucket()
    if bucket is None:
        return False
    try:
        if not bucket.object_exists(OSS_DB_KEY):
            logger.info("No remote DB snapshot found; starting fresh")
            return False
        result = bucket.get_object_to_file(OSS_DB_KEY, str(local_path))
        logger.info("Downloaded DB snapshot from OSS (%s bytes)", result.content_length)
        return True
    except Exception as exc:
        logger.warning("Failed to download DB from OSS: %s", exc)
        return False


_upload_lock = threading.Lock()


def _snapshot_db(local_path: Path, snapshot_path: Path) -> bool:
    import sqlite3

    src = sqlite3.connect(str(local_path))
    try:
        dst = sqlite3.connect(str(snapshot_path))
        try:
            with dst:
                src.backup(dst)
            return True
        finally:
            dst.close()
    finally:
        src.close()


def upload_db(local_path: Path) -> bool:
    bucket = _get_bucket()
    if bucket is None or not local_path.exists():
        return False
    with _upload_lock:
        snapshot_path = local_path.with_suffix(".snapshot")
        try:
            if not _snapshot_db(local_path, snapshot_path):
                return False
            bucket.put_object_from_file(OSS_DB_KEY, str(snapshot_path))
            _sync_state["uploads"] += 1
            _sync_state["last_upload"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            _sync_state["last_error"] = None
            return True
        except Exception as exc:
            _sync_state["last_error"] = f"{type(exc).__name__}: {exc}"
            logger.warning("Failed to upload DB to OSS: %s", exc)
            return False
        finally:
            snapshot_path.unlink(missing_ok=True)


def upload_render(local_path: Path, object_key: str | None = None) -> str | None:
    bucket = _get_bucket()
    if bucket is None or not local_path.exists():
        return None
    key = object_key or (OSS_RENDERS_PREFIX + local_path.name)
    try:
        bucket.put_object_from_file(key, str(local_path))
        return key
    except Exception as exc:
        logger.warning("Failed to upload render %s: %s", local_path.name, exc)
        return None


def download_render(object_key: str, local_path: Path) -> bool:
    bucket = _get_bucket()
    if bucket is None:
        return False
    try:
        bucket.get_object_to_file(object_key, str(local_path))
        return True
    except Exception as exc:
        logger.warning("Failed to download render %s: %s", object_key, exc)
        return False


def delete_render(object_key: str) -> bool:
    bucket = _get_bucket()
    if bucket is None:
        return False
    try:
        bucket.delete_object(object_key)
        return True
    except Exception as exc:
        logger.warning("Failed to delete render %s: %s", object_key, exc)
        return False
