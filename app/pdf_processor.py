import logging
import math
import shutil
import uuid
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import fitz
from pypdf import PdfReader, PdfWriter

from app.config import MAX_SUGGESTED_PARTS, MIN_SUGGESTED_PARTS, OUTPUT_DIR

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, str], None] | None
LARGE_FILE_MB = 15
INSTANT_SPLIT_RATIO = 8


def _bytes_to_mb(size_bytes: int) -> float:
    return size_bytes / (1024 * 1024)


def _get_file_size(path: Path) -> int:
    return path.stat().st_size


def _rasterize_params_for_ratio(target_ratio: float) -> tuple[int, int]:
    if target_ratio < 0.08:
        return 50, 20
    if target_ratio < 0.15:
        return 72, 25
    if target_ratio < 0.35:
        return 90, 35
    return 110, 45


def _sample_page_indices(total_pages: int, max_samples: int = 8) -> list[int]:
    if total_pages <= 0:
        return []
    if total_pages <= max_samples:
        return list(range(total_pages))
    return [int(i * (total_pages - 1) / (max_samples - 1)) for i in range(max_samples)]


def estimate_compressed_size(input_path: Path, target_size_mb: float) -> dict:
    """Estime la taille finale en échantillonnant des pages avec le même pipeline que la compression."""
    original_size = _get_file_size(input_path)
    target_bytes = int(target_size_mb * 1024 * 1024)
    original_mb = _bytes_to_mb(original_size)

    if original_size <= target_bytes:
        final_mb = round(original_mb, 2)
        return {
            "original_mb": final_mb,
            "target_mb": round(target_size_mb, 2),
            "estimated_mb": final_mb,
            "low_mb": final_mb,
            "high_mb": final_mb,
            "sampled_pages": 0,
        }

    target_ratio = target_bytes / original_size
    dpi, jpeg_q = _rasterize_params_for_ratio(target_ratio)

    with fitz.open(input_path) as doc:
        total_pages = len(doc)
        if total_pages == 0:
            raise ValueError("Le PDF ne contient aucune page.")

        indices = _sample_page_indices(total_pages)
        sample_doc = fitz.open()
        try:
            for idx in indices:
                page = doc[idx]
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                img_bytes = pix.tobytes("jpeg", jpg_quality=jpeg_q)
                new_page = sample_doc.new_page(width=page.rect.width, height=page.rect.height)
                new_page.insert_image(new_page.rect, stream=img_bytes)
                pix = None

            sample_path = OUTPUT_DIR / f"_estimate_{uuid.uuid4().hex[:8]}.pdf"
            sample_doc.save(sample_path, garbage=4, deflate=True, clean=True)
            sample_size = _get_file_size(sample_path)
            sample_path.unlink(missing_ok=True)
        finally:
            sample_doc.close()

    bytes_per_page = sample_size / len(indices)
    estimated_bytes = int(bytes_per_page * total_pages)
    estimated_mb = _bytes_to_mb(estimated_bytes)
    estimated_mb = min(estimated_mb, target_size_mb)

    spread = 0.06 if len(indices) >= 5 else 0.12
    low_mb = max(0.1, estimated_mb * (1 - spread))
    high_mb = min(target_size_mb, estimated_mb * (1 + spread))

    return {
        "original_mb": round(original_mb, 2),
        "target_mb": round(target_size_mb, 2),
        "estimated_mb": round(estimated_mb, 2),
        "low_mb": round(low_mb, 2),
        "high_mb": round(high_mb, 2),
        "sampled_pages": len(indices),
    }


def _compress_by_rasterization(
    input_path: Path,
    output_path: Path,
    dpi: int,
    jpeg_quality: int,
    on_progress: ProgressCallback = None,
    progress_start: int = 10,
    progress_end: int = 90,
) -> bool:
    try:
        with fitz.open(input_path) as src:
            total = len(src)
            if total == 0:
                return False
            dst = fitz.open()
            for i, page in enumerate(src):
                if on_progress and total > 0:
                    pct = progress_start + int((i + 1) / total * (progress_end - progress_start))
                    on_progress(pct, f"Page {i + 1}/{total}")
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                img_bytes = pix.tobytes("jpeg", jpg_quality=jpeg_quality)
                new_page = dst.new_page(width=page.rect.width, height=page.rect.height)
                new_page.insert_image(new_page.rect, stream=img_bytes)
                pix = None
            dst.save(output_path, garbage=4, deflate=True, clean=True)
        return output_path.exists() and _get_file_size(output_path) > 0
    except Exception as exc:
        logger.warning("Rasterisation échouée : %s", exc)
        return False


def _run_pipeline(
    input_path: Path,
    target_size_bytes: int,
    work_dir: Path,
    on_progress: ProgressCallback = None,
) -> tuple[Path, dict]:
    work_dir.mkdir(parents=True, exist_ok=True)
    original_size = _get_file_size(input_path)
    output_path = work_dir / f"{input_path.stem}_compressed.pdf"
    original_mb = _bytes_to_mb(original_size)

    base_meta = {
        "original_size_mb": round(original_mb, 2),
        "target_size_mb": round(_bytes_to_mb(target_size_bytes), 2),
    }

    if original_size <= target_size_bytes:
        shutil.copy2(input_path, output_path)
        return output_path, {
            **base_meta,
            "final_size_mb": round(original_mb, 2),
            "compression_ratio": 0,
            "target_reached": True,
            "already_small_enough": True,
            "iterations": 1,
            "method": "aucune",
        }

    target_ratio = target_size_bytes / original_size
    dpi, jpeg_q = _rasterize_params_for_ratio(target_ratio)

    if on_progress:
        on_progress(10, "Compression en cours…")

    ok = _compress_by_rasterization(
        input_path, output_path, dpi, jpeg_q,
        on_progress=on_progress, progress_start=10, progress_end=92,
    )

    if not ok or not output_path.exists():
        shutil.copy2(input_path, output_path)
        best_size = original_size
        method = "echec"
    else:
        best_size = _get_file_size(output_path)
        method = f"rasterize_{dpi}dpi"

    compression_ratio = round((1 - best_size / original_size) * 100, 1) if original_size > 0 else 0

    return output_path, {
        **base_meta,
        "final_size_mb": round(_bytes_to_mb(best_size), 2),
        "compression_ratio": compression_ratio,
        "target_reached": best_size <= target_size_bytes,
        "already_small_enough": False,
        "iterations": 1,
        "method": method,
    }


def should_instant_split(original_size_mb: float, target_size_mb: float) -> bool:
    if target_size_mb <= 0:
        return False
    return (original_size_mb / target_size_mb) >= INSTANT_SPLIT_RATIO


def build_instant_split_metadata(
    input_path: Path,
    target_size_mb: float,
) -> dict:
    reader = PdfReader(str(input_path))
    total_pages = len(reader.pages)
    original_mb = round(_bytes_to_mb(_get_file_size(input_path)), 2)
    plan = calculate_split_plan(original_mb, target_size_mb, total_pages)
    return {
        "original_size_mb": original_mb,
        "final_size_mb": original_mb,
        "target_size_mb": target_size_mb,
        "compression_ratio": 0,
        "target_reached": False,
        "already_small_enough": False,
        "total_pages": total_pages,
        "compressed": False,
        "method": "instant_split",
        **plan,
    }


def split_pdf(
    input_path: Path,
    pages_per_part: int,
    work_dir: Path,
    prefix: str | None = None,
) -> list[Path]:
    reader = PdfReader(str(input_path))
    total_pages = len(reader.pages)
    if total_pages == 0:
        raise ValueError("Le PDF ne contient aucune page.")
    if pages_per_part < 1:
        raise ValueError("Le nombre de pages par partie doit être au moins 1.")

    prefix = prefix or input_path.stem
    output_files: list[Path] = []
    part_number = 1

    for start in range(0, total_pages, pages_per_part):
        writer = PdfWriter()
        end = min(start + pages_per_part, total_pages)
        for page_idx in range(start, end):
            writer.add_page(reader.pages[page_idx])
        output_path = work_dir / f"{prefix}_partie_{part_number:03d}.pdf"
        with open(output_path, "wb") as f:
            writer.write(f)
        output_files.append(output_path)
        part_number += 1

    return output_files


def create_zip(files: list[Path], zip_path: Path) -> Path:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in files:
            zf.write(file_path, arcname=file_path.name)
    return zip_path


def calculate_split_plan(
    original_size_mb: float,
    target_size_mb: float,
    total_pages: int,
    parts_count: int | None = None,
) -> dict:
    ideal_parts = max(2, math.ceil(original_size_mb / target_size_mb)) if target_size_mb > 0 else 2
    max_parts = min(ideal_parts, MAX_SUGGESTED_PARTS)
    min_parts = MIN_SUGGESTED_PARTS

    if parts_count is None:
        num_parts = max_parts
    else:
        num_parts = max(min_parts, min(parts_count, MAX_SUGGESTED_PARTS))

    pages_per_part = max(1, math.ceil(total_pages / num_parts))
    actual_parts = math.ceil(total_pages / pages_per_part)
    target_per_part_mb = round(target_size_mb / actual_parts, 2) if actual_parts > 0 else target_size_mb
    return {
        "ideal_parts": ideal_parts,
        "suggested_parts": actual_parts,
        "chosen_parts": actual_parts,
        "min_parts": min_parts,
        "max_parts": MAX_SUGGESTED_PARTS,
        "pages_per_part": pages_per_part,
        "target_per_part_mb": target_per_part_mb,
        "total_pages": total_pages,
    }


def should_suggest_split(metadata: dict, threshold: float) -> bool:
    if metadata.get("already_small_enough"):
        return False
    ratio = metadata.get("compression_ratio", 0)
    target_reached = metadata.get("target_reached", False)
    return not target_reached or ratio < threshold


def _compress_part(args: tuple) -> tuple[int, Path, int]:
    idx, part_path, target_bytes, work_dir = args
    part_work = work_dir / f"part_{idx}"
    out, meta = _run_pipeline(part_path, target_bytes, part_work)
    return idx, out, _get_file_size(out)


def process_split_compress(
    input_path: Path,
    target_size_mb: float,
    pages_per_part: int,
    work_dir: Path,
    on_progress: ProgressCallback = None,
) -> tuple[Path, dict, str]:
    reader = PdfReader(str(input_path))
    total_pages = len(reader.pages)
    original_size = _get_file_size(input_path)

    if on_progress:
        on_progress(12, "Découpage…")

    parts = split_pdf(input_path, pages_per_part, work_dir)
    num_parts = len(parts)
    target_per_part_bytes = int((target_size_mb / num_parts) * 1024 * 1024)

    compressed_map: dict[int, Path] = {}
    total_final_bytes = 0
    done = 0

    tasks = [
        (idx, part, target_per_part_bytes, work_dir)
        for idx, part in enumerate(parts)
    ]

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_compress_part, t) for t in tasks]
        for future in as_completed(futures):
            idx, compressed, size = future.result()
            compressed_map[idx] = compressed
            total_final_bytes += size
            done += 1
            if on_progress:
                pct = 15 + int((done / num_parts) * 78)
                on_progress(pct, f"Partie {done}/{num_parts} terminée")

    compressed_parts = [compressed_map[i] for i in range(num_parts)]

    if on_progress:
        on_progress(96, "Création du ZIP…")

    zip_path = work_dir / f"{input_path.stem}_compresse.zip"
    create_zip(compressed_parts, zip_path)

    compression_ratio = (
        round((1 - total_final_bytes / original_size) * 100, 1) if original_size > 0 else 0
    )

    metadata = {
        "original_size_mb": round(_bytes_to_mb(original_size), 2),
        "final_size_mb": round(_bytes_to_mb(total_final_bytes), 2),
        "target_size_mb": target_size_mb,
        "compression_ratio": compression_ratio,
        "target_reached": total_final_bytes <= int(target_size_mb * 1.05 * 1024 * 1024),
        "parts_count": num_parts,
        "pages_per_part": pages_per_part,
        "total_pages": total_pages,
        "method": "split_compress",
        "compressed": True,
    }
    return zip_path, metadata, "zip"


def process_pdf(
    input_path: Path,
    target_size_mb: float | None = None,
    split_enabled: bool = False,
    pages_per_part: int = 10,
    on_progress: ProgressCallback = None,
) -> tuple[Path, dict, str]:
    job_id = str(uuid.uuid4())[:8]
    work_dir = OUTPUT_DIR / job_id
    work_dir.mkdir(parents=True, exist_ok=True)

    metadata: dict = {"job_id": job_id}
    current_path = input_path

    if target_size_mb is not None:
        target_bytes = int(target_size_mb * 1024 * 1024)
        current_path, compress_meta = _run_pipeline(
            input_path, target_bytes, work_dir, on_progress
        )
        metadata.update(compress_meta)
        metadata["compressed"] = True
    else:
        metadata["compressed"] = False

    reader = PdfReader(str(current_path))
    metadata["total_pages"] = len(reader.pages)

    if split_enabled:
        if on_progress:
            on_progress(93, "Découpage…")
        parts = split_pdf(current_path, pages_per_part, work_dir)
        if len(parts) == 1:
            metadata["parts_count"] = 1
            return parts[0], metadata, "single"
        zip_path = work_dir / f"{input_path.stem}_parties.zip"
        create_zip(parts, zip_path)
        metadata["parts_count"] = len(parts)
        metadata["pages_per_part"] = pages_per_part
        return zip_path, metadata, "zip"

    metadata["parts_count"] = 1
    return current_path, metadata, "single"
