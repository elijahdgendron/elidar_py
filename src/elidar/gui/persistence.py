"""Lightweight JSON persistence for user settings in ``~/.elidar/``."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def elidar_user_dir() -> Path:
    """Return ``~/.elidar/``, creating it if it does not exist."""
    p = Path.home() / ".elidar"
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_json(filename: str) -> dict | None:
    """Read a JSON file from the user directory.

    :param filename: File name relative to ``~/.elidar/``.
    :return: Parsed dict, or ``None`` if the file is missing or unreadable.
    """
    path = elidar_user_dir() / filename
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not read %s: %s", path, exc)
        return None


def save_json(filename: str, data: dict) -> bool:
    """Atomically write a dict as JSON to the user directory.

    :param filename: File name relative to ``~/.elidar/``.
    :param data: Data to serialise.
    :return: ``True`` on success.
    """
    try:
        path = elidar_user_dir() / filename
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(path))
        return True
    except OSError:
        logger.warning("Failed to save %s", filename, exc_info=True)
        return False
