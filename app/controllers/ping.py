import os
import shutil

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.config import config
from app.services import state as sm
from app.utils import pqc_crypto, utils

router = APIRouter()


@router.get(
    "/ping",
    tags=["Health Check"],
    description="检查服务可用性",
    response_description="pong",
)
def ping(request: Request) -> str:
    return "pong"


def _check_ffmpeg_available() -> bool:
    env_ffmpeg = os.environ.get("IMAGEIO_FFMPEG_EXE")
    if env_ffmpeg and os.path.isfile(env_ffmpeg):
        return True
    if shutil.which("ffmpeg"):
        return True
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        return bool(exe and os.path.isfile(exe))
    except Exception:
        return False


def _check_storage_writable() -> bool:
    try:
        storage_path = utils.storage_dir(create=True)
        return os.path.isdir(storage_path) and os.access(storage_path, os.W_OK)
    except OSError:
        return False


def _check_state_backend() -> dict[str, object]:
    backend_name = type(sm.state).__name__
    if isinstance(sm.state, sm.RedisState):
        try:
            sm.state._redis.ping()
            return {"backend": backend_name, "ok": True}
        except Exception as exc:
            return {"backend": backend_name, "ok": False, "error": str(exc)}
    if isinstance(sm.state, sm.SqliteState):
        try:
            sm.state.list_task_ids(scan_count=1)
            return {"backend": backend_name, "ok": True}
        except Exception as exc:
            return {"backend": backend_name, "ok": False, "error": str(exc)}
    return {"backend": backend_name, "ok": True}


@router.get(
    "/healthz",
    tags=["Health Check"],
    description="Structured readiness check for storage, FFmpeg, and task state backend.",
)
def healthz(request: Request) -> JSONResponse:
    ffmpeg_ok = _check_ffmpeg_available()
    storage_ok = _check_storage_writable()
    state_status = _check_state_backend()
    all_ok = ffmpeg_ok and storage_ok and bool(state_status.get("ok"))
    payload = {
        "status": "ok" if all_ok else "degraded",
        "version": config.project_version,
        "checks": {
            "ffmpeg": ffmpeg_ok,
            "storage": storage_ok,
            "state": state_status,
        },
        "pqc": pqc_crypto.get_pqc_status(),
    }
    return JSONResponse(status_code=200 if all_ok else 503, content=payload)
