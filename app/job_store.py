import json
import threading
from pathlib import Path

from app.config import OUTPUT_DIR, UPLOAD_DIR

_lock = threading.Lock()

JOBS_DIR = OUTPUT_DIR / "_job_status"
UPLOADS_META_DIR = UPLOAD_DIR / "_meta"

JOBS_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_META_DIR.mkdir(parents=True, exist_ok=True)


def _job_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.json"


def _upload_meta_path(upload_id: str) -> Path:
    return UPLOADS_META_DIR / f"{upload_id}.json"


def save_job(job_id: str, **kwargs) -> dict:
    with _lock:
        path = _job_path(job_id)
        data: dict = {}
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        data.update(kwargs)
        path.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
        return data


def load_job(job_id: str) -> dict | None:
    path = _job_path(job_id)
    if not path.exists():
        return None
    with _lock:
        return json.loads(path.read_text(encoding="utf-8"))


def save_upload(upload_id: str, path: Path, filename: str) -> None:
    meta = {"path": str(path), "filename": filename}
    with _lock:
        _upload_meta_path(upload_id).write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8"
        )


def load_upload(upload_id: str) -> dict | None:
    path = _upload_meta_path(upload_id)
    if not path.exists():
        return None
    with _lock:
        data = json.loads(path.read_text(encoding="utf-8"))
    return {"path": Path(data["path"]), "filename": data["filename"]}


def delete_upload(upload_id: str) -> None:
    with _lock:
        _upload_meta_path(upload_id).unlink(missing_ok=True)
