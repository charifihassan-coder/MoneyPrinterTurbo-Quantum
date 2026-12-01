"""Atomic pipeline stage checkpointing and resume artifact resolution."""

from __future__ import annotations

import json
import os
import tempfile
import time
from typing import Any

from loguru import logger

from app.utils import utils

PIPELINE_STAGES: tuple[str, ...] = (
    "script",
    "terms",
    "audio",
    "subtitle",
    "materials",
    "video",
)

_CHECKPOINTS_FILENAME = "checkpoints.json"


def stage_index(stage: str) -> int:
    normalized = (stage or "").strip().lower()
    if normalized not in PIPELINE_STAGES:
        raise ValueError(
            f"invalid pipeline stage {stage!r}; expected one of {', '.join(PIPELINE_STAGES)}"
        )
    return PIPELINE_STAGES.index(normalized)


def checkpoint_file_path(task_id: str) -> str:
    return os.path.join(utils.task_dir(task_id), _CHECKPOINTS_FILENAME)


def load_checkpoints(task_id: str) -> dict[str, Any]:
    path = checkpoint_file_path(task_id)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        logger.warning(f"failed to load checkpoints for task {task_id}: {exc}")
        return {}


def save_stage_checkpoint(
    task_id: str,
    stage: str,
    artifacts: dict[str, Any],
) -> str:
    """Atomically record completed *stage* artifacts into ``checkpoints.json``."""
    stage_index(stage)
    target_path = checkpoint_file_path(task_id)
    task_directory = os.path.dirname(target_path)
    os.makedirs(task_directory, exist_ok=True)

    current = load_checkpoints(task_id)
    stages = current.setdefault("stages", {})
    stages[stage] = {
        "completed_at": time.time(),
        **artifacts,
    }
    current["task_id"] = task_id
    current["last_completed_stage"] = stage
    current["updated_at"] = time.time()

    fd, temp_path = tempfile.mkstemp(
        prefix=".checkpoints-", suffix=".json.tmp", dir=task_directory
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(current, fh, ensure_ascii=False, indent=2, default=str)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp_path, target_path)
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
    return target_path


def resolve_resume_artifacts(
    task_id: str,
    start_from: str | None = None,
) -> dict[str, Any]:
    """Return verified artifacts from completed stages prior to *start_from*.

    If *start_from* is ``None``, automatically resumes right after the last
    verified completed stage in ``checkpoints.json``.
    """
    data = load_checkpoints(task_id)
    stages = data.get("stages")
    if not isinstance(stages, dict):
        return {}

    cutoff_idx = stage_index(start_from) if start_from else len(PIPELINE_STAGES)
    resolved: dict[str, Any] = {}

    for idx, stage_name in enumerate(PIPELINE_STAGES):
        if idx >= cutoff_idx:
            break
        entry = stages.get(stage_name)
        if not isinstance(entry, dict):
            break

        if stage_name == "script":
            script = entry.get("script")
            if not isinstance(script, str) or not script.strip():
                break
            resolved["script"] = script
        elif stage_name == "terms":
            terms = entry.get("terms")
            if not isinstance(terms, list):
                break
            resolved["terms"] = terms
        elif stage_name == "audio":
            audio_file = entry.get("audio_file")
            audio_duration = entry.get("audio_duration")
            if (
                not isinstance(audio_file, str)
                or not os.path.isfile(audio_file)
                or not isinstance(audio_duration, (int, float))
                or audio_duration <= 0
            ):
                break
            resolved["audio_file"] = audio_file
            resolved["audio_duration"] = float(audio_duration)
        elif stage_name == "subtitle":
            subtitle_path = entry.get("subtitle_path", "")
            if subtitle_path and not os.path.isfile(subtitle_path):
                break
            resolved["subtitle_path"] = subtitle_path
        elif stage_name == "materials":
            materials = entry.get("materials")
            if (
                not isinstance(materials, list)
                or not materials
                or not all(isinstance(p, str) and os.path.isfile(p) for p in materials)
            ):
                break
            resolved["materials"] = materials

    return resolved
