import logging
import shutil
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file
from pypdf import PdfReader
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from app.config import (
    ALLOWED_EXTENSIONS,
    APP_DEBUG,
    APP_DESCRIPTION,
    APP_HOST,
    APP_PORT,
    APP_TITLE,
    DEFAULT_SPLIT_PAGES,
    DEFAULT_TARGET_SIZE_MB,
    FILE_RETENTION_MINUTES,
    MAX_SPLIT_PAGES,
    MAX_SUGGESTED_PARTS,
    MIN_SUGGESTED_PARTS,
    MAX_TARGET_SIZE_MB,
    MAX_UPLOAD_SIZE_BYTES,
    MAX_UPLOAD_SIZE_MB,
    MIN_SPLIT_PAGES,
    MIN_TARGET_SIZE_MB,
    OUTPUT_DIR,
    SECRET_KEY,
    SPLIT_COMPRESSION_THRESHOLD,
    UPLOAD_DIR,
)
from app.job_store import delete_upload, load_job, load_upload, save_job, save_upload
from app.pdf_processor import (
    _bytes_to_mb,
    build_instant_split_metadata,
    calculate_split_plan,
    estimate_compressed_size,
    process_pdf,
    process_split_compress,
    should_instant_split,
    should_suggest_split,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__, template_folder="templates", static_folder="static")
app.config["SECRET_KEY"] = SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_SIZE_BYTES


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    return jsonify({
        "error": f"Fichier trop volumineux. Taille maximum : {MAX_UPLOAD_SIZE_MB} Mo.",
    }), 413


def allowed_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def cleanup_old_files() -> None:
    cutoff = datetime.now() - timedelta(minutes=FILE_RETENTION_MINUTES)
    for directory in (UPLOAD_DIR, OUTPUT_DIR):
        if not directory.exists():
            continue
        for item in directory.iterdir():
            if item.name.startswith("_"):
                continue
            mtime = datetime.fromtimestamp(item.stat().st_mtime)
            if mtime < cutoff:
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)


def _update_job(job_id: str, **kwargs) -> None:
    save_job(job_id, **kwargs)


def _run_job(
    job_id: str,
    upload_id: str,
    upload_path: Path,
    safe_name: str,
    mode: str,
    target_size_mb: float | None,
    pages_per_part: int,
    accept_split: bool,
    force_single: bool = False,
) -> None:
    def on_progress(pct: int, message: str) -> None:
        _update_job(job_id, progress=pct, message=message)

    keep_upload = False

    try:
        _update_job(job_id, status="running", progress=8, message="Analyse du fichier…")

        if not upload_path.exists():
            raise ValueError("Fichier introuvable sur le serveur. Ré-uploadez le PDF.")

        original_mb = _bytes_to_mb(upload_path.stat().st_size)

        if (
            not force_single
            and mode == "compress"
            and not accept_split
            and target_size_mb
            and should_instant_split(original_mb, target_size_mb)
        ):
            meta = build_instant_split_metadata(upload_path, target_size_mb)
            keep_upload = True
            parts_msg = f"découpe en {meta['suggested_parts']} parties recommandée"
            if meta.get("ideal_parts", 0) > meta["suggested_parts"]:
                parts_msg += f" (idéal : {meta['ideal_parts']}, max {MAX_SUGGESTED_PARTS})"
            _update_job(
                job_id,
                status="suggest_split",
                progress=100,
                message=(
                    f"{meta['original_size_mb']} Mo → cible {target_size_mb} Mo : {parts_msg}."
                ),
                suggest_split=True,
                filename=safe_name,
                upload_id=upload_id,
                **meta,
            )
            return

        if accept_split or mode == "split_compress":
            work_dir = OUTPUT_DIR / job_id
            work_dir.mkdir(parents=True, exist_ok=True)
            output, metadata, output_type = process_split_compress(
                input_path=upload_path,
                target_size_mb=target_size_mb,
                pages_per_part=pages_per_part,
                work_dir=work_dir,
                on_progress=on_progress,
            )
            metadata["job_id"] = job_id
        else:
            output, metadata, output_type = process_pdf(
                input_path=upload_path,
                target_size_mb=target_size_mb,
                split_enabled=mode in ("split", "both"),
                pages_per_part=pages_per_part,
                on_progress=on_progress,
            )

            if (
                not force_single
                and mode == "compress"
                and should_suggest_split(metadata, SPLIT_COMPRESSION_THRESHOLD)
            ):
                total_pages = metadata.get("total_pages") or len(PdfReader(str(upload_path)).pages)
                plan = calculate_split_plan(
                    metadata["original_size_mb"],
                    target_size_mb,
                    total_pages,
                )
                keep_upload = True
                _update_job(
                    job_id,
                    status="suggest_split",
                    progress=100,
                    message="Compression insuffisante — découpe recommandée",
                    suggest_split=True,
                    filename=safe_name,
                    upload_id=upload_id,
                    **metadata,
                    **plan,
                )
                return

        _update_job(
            job_id,
            status="done",
            progress=100,
            message="Terminé",
            output_path=str(output),
            output_type=output_type,
            download_name=output.name,
            metadata=metadata,
        )
    except ValueError as exc:
        _update_job(job_id, status="error", progress=0, message=str(exc))
    except Exception as exc:
        logger.exception("Erreur job %s : %s", job_id, exc)
        _update_job(job_id, status="error", progress=0, message="Erreur lors du traitement du PDF.")
    finally:
        if not keep_upload:
            upload_path.unlink(missing_ok=True)
            delete_upload(upload_id)


def _validate_process_params(mode: str, accept_split: bool):
    target_size_mb = None
    pages_per_part = DEFAULT_SPLIT_PAGES

    if mode in ("compress", "both", "split_compress"):
        try:
            target_size_mb = float(request.form.get("target_size_mb", DEFAULT_TARGET_SIZE_MB))
        except ValueError:
            return None, None, (jsonify({"error": "Taille cible invalide."}), 400)
        if not (MIN_TARGET_SIZE_MB <= target_size_mb <= MAX_TARGET_SIZE_MB):
            return None, None, (jsonify({
                "error": f"La taille cible doit être entre {MIN_TARGET_SIZE_MB} et {MAX_TARGET_SIZE_MB} Mo.",
            }), 400)

    if mode in ("split", "both") or accept_split or mode == "split_compress":
        try:
            pages_per_part = int(request.form.get("pages_per_part", DEFAULT_SPLIT_PAGES))
        except ValueError:
            return None, None, (jsonify({"error": "Nombre de pages par partie invalide."}), 400)
        if not (MIN_SPLIT_PAGES <= pages_per_part <= MAX_SPLIT_PAGES):
            return None, None, (jsonify({
                "error": f"Le nombre de pages doit être entre {MIN_SPLIT_PAGES} et {MAX_SPLIT_PAGES}.",
            }), 400)

    return target_size_mb, pages_per_part, None


@app.route("/")
def index():
    return render_template(
        "index.html",
        app_title=APP_TITLE,
        app_description=APP_DESCRIPTION,
        default_target_size=DEFAULT_TARGET_SIZE_MB,
        min_target_size=MIN_TARGET_SIZE_MB,
        max_target_size=MAX_TARGET_SIZE_MB,
        default_split_pages=DEFAULT_SPLIT_PAGES,
        min_split_pages=MIN_SPLIT_PAGES,
        max_split_pages=MAX_SPLIT_PAGES,
        max_upload_size=MAX_UPLOAD_SIZE_MB,
        split_threshold=SPLIT_COMPRESSION_THRESHOLD,
        max_suggested_parts=MAX_SUGGESTED_PARTS,
        min_suggested_parts=MIN_SUGGESTED_PARTS,
    )


@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "service": APP_TITLE})


@app.route("/api/upload", methods=["POST"])
def upload():
    cleanup_old_files()

    if "file" not in request.files:
        return jsonify({"error": "Aucun fichier fourni."}), 400

    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "Aucun fichier sélectionné."}), 400
    if not allowed_file(file.filename):
        return jsonify({"error": "Seuls les fichiers PDF sont acceptés."}), 400

    upload_id = str(uuid.uuid4())[:8]
    safe_name = secure_filename(file.filename) or "document.pdf"
    upload_path = UPLOAD_DIR / f"{upload_id}_{safe_name}"
    file.save(str(upload_path))
    save_upload(upload_id, upload_path, safe_name)

    return jsonify({
        "upload_id": upload_id,
        "filename": safe_name,
        "size_mb": round(_bytes_to_mb(upload_path.stat().st_size), 2),
    })


@app.route("/api/upload/<upload_id>", methods=["DELETE"])
def cancel_upload(upload_id: str):
    info = load_upload(upload_id)
    if info:
        Path(info["path"]).unlink(missing_ok=True)
    delete_upload(upload_id)
    return jsonify({"ok": True})


@app.route("/api/estimate")
def estimate():
    upload_id = request.args.get("upload_id", "").strip()
    upload_info = load_upload(upload_id)
    if not upload_info:
        return jsonify({"error": "Fichier introuvable. Ré-uploadez le PDF."}), 400

    upload_path = Path(upload_info["path"])
    if not upload_path.exists():
        delete_upload(upload_id)
        return jsonify({"error": "Fichier introuvable. Ré-uploadez le PDF."}), 400

    try:
        target_size_mb = float(request.args.get("target_size_mb", DEFAULT_TARGET_SIZE_MB))
    except ValueError:
        return jsonify({"error": "Taille cible invalide."}), 400

    if not (MIN_TARGET_SIZE_MB <= target_size_mb <= MAX_TARGET_SIZE_MB):
        return jsonify({
            "error": f"La taille cible doit être entre {MIN_TARGET_SIZE_MB} et {MAX_TARGET_SIZE_MB} Mo.",
        }), 400

    try:
        result = estimate_compressed_size(upload_path, target_size_mb)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.exception("Erreur estimation : %s", exc)
        return jsonify({"error": "Impossible d'estimer la taille."}), 500

    return jsonify(result)


@app.route("/api/start", methods=["POST"])
def start():
    upload_id = request.form.get("upload_id", "").strip()
    upload_info = load_upload(upload_id)

    if not upload_info:
        return jsonify({"error": "Fichier expiré ou introuvable. Ré-uploadez le PDF."}), 400

    upload_path = Path(upload_info["path"])
    if not upload_path.exists():
        delete_upload(upload_id)
        return jsonify({"error": "Fichier expiré ou introuvable. Ré-uploadez le PDF."}), 400

    mode = request.form.get("mode", "compress")
    accept_split = request.form.get("accept_split", "false").lower() == "true"
    force_single = request.form.get("force_single", "false").lower() == "true"

    target_size_mb, pages_per_part, err = _validate_process_params(mode, accept_split)
    if err:
        return err

    safe_name = upload_info["filename"]
    job_id = str(uuid.uuid4())[:8]

    save_job(
        job_id,
        status="running",
        progress=5,
        message="Démarrage…",
        upload_id=upload_id,
    )

    thread = threading.Thread(
        target=_run_job,
        args=(
            job_id, upload_id, upload_path, safe_name,
            mode, target_size_mb, pages_per_part, accept_split, force_single,
        ),
        daemon=True,
    )
    thread.start()

    return jsonify({"job_id": job_id, "upload_id": upload_id})


@app.route("/api/jobs/<job_id>")
def job_status(job_id: str):
    job = load_job(job_id)
    if not job:
        return jsonify({"error": "Tâche introuvable."}), 404

    response = {
        "status": job.get("status", "running"),
        "progress": job.get("progress", 0),
        "message": job.get("message", ""),
    }

    if job.get("status") == "suggest_split":
        response.update({k: v for k, v in job.items() if k != "output_path"})
        return jsonify(response)

    if job.get("status") == "done":
        response["metadata"] = job.get("metadata", {})
        response["download_url"] = f"/api/jobs/{job_id}/download"

    if job.get("status") == "error":
        response["error"] = job.get("message", "Erreur inconnue")

    return jsonify(response)


@app.route("/api/jobs/<job_id>/download")
def job_download(job_id: str):
    job = load_job(job_id)
    if not job or job.get("status") != "done":
        return jsonify({"error": "Fichier non disponible."}), 404

    output_path = Path(job["output_path"])
    output_type = job.get("output_type", "single")
    mimetype = "application/zip" if output_type == "zip" else "application/pdf"
    metadata = job.get("metadata", {})

    response = send_file(
        str(output_path),
        as_attachment=True,
        download_name=job.get("download_name", "resultat.pdf"),
        mimetype=mimetype,
    )
    for key, value in _metadata_headers(metadata).items():
        response.headers[key] = value
    return response


def _metadata_headers(metadata: dict) -> dict[str, str]:
    headers = {}
    mapping = {
        "original_size_mb": "X-Original-Size-MB",
        "final_size_mb": "X-Final-Size-MB",
        "target_size_mb": "X-Target-Size-MB",
        "compression_ratio": "X-Compression-Ratio",
        "parts_count": "X-Parts-Count",
    }
    for field, header in mapping.items():
        if field in metadata:
            headers[header] = str(metadata[field])
    if "target_reached" in metadata:
        headers["X-Target-Reached"] = "true" if metadata["target_reached"] else "false"
    return headers


if __name__ == "__main__":
    app.run(host=APP_HOST, port=APP_PORT, debug=APP_DEBUG)
