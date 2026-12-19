"""Project save/load manager for ELiDAR sessions."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from elidar.gui.persistence import elidar_user_dir

logger = logging.getLogger(__name__)

MAX_RECENT = 10


def _projects_dir() -> Path:
    """Return ``~/.elidar/projects/``, creating it if needed."""
    p = elidar_user_dir() / "projects"
    p.mkdir(exist_ok=True)
    return p


def _slugify(name: str) -> str:
    """Convert a project name to a safe filename stem."""
    slug = re.sub(r"[^\w\s-]", "", name).strip()
    slug = re.sub(r"[\s-]+", "_", slug)
    return slug or "project"


def _project_path(name: str) -> Path:
    """Return the ``<projects_dir>/<slug>.json`` path for a project name."""
    return _projects_dir() / f"{_slugify(name)}.json"


class ProjectManager:
    """Manages project lifecycle: create, open, save, close.

    Each project is a single JSON file in ``~/.elidar/projects/``.
    """

    def __init__(self) -> None:
        self._path: Path | None = None
        self._name: str | None = None

    @property
    def is_active(self) -> bool:
        return self._path is not None

    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def name(self) -> str | None:
        return self._name

    def create(self, name: str, data: dict) -> bool:
        """Create a new project with initial state *data*.

        :param name: Human-readable project name.
        :param data: Initial project state dict.
        :return: ``True`` on success.
        """
        path = _project_path(name)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        data["name"] = name
        data["created"] = now
        data["modified"] = now
        data["version"] = 1

        if not self._write(path, data):
            return False

        self._path = path
        self._name = name
        return True

    def open(self, path: str | Path) -> dict | None:
        """Open an existing project file and return its data.

        :param path: Absolute path to the project JSON file.
        :return: Parsed project dict, or ``None`` on error.
        """
        p = Path(path)
        if not p.is_file():
            logger.warning("Project file not found: %s", p)
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Cannot read project %s: %s", p, exc)
            return None

        self._path = p
        self._name = data.get("name", p.stem)
        return data

    def save(self, data: dict) -> bool:
        """Save project state to the active project file.

        :param data: Full project state dict.
        :return: ``True`` on success.
        """
        if self._path is None:
            return False
        data["modified"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        data["name"] = self._name
        return self._write(self._path, data)

    def rename(self, old_path: str | Path, new_name: str) -> bool:
        """Rename a project: update the JSON name and rename the file.

        :param old_path: Current path to the project JSON file.
        :param new_name: New human-readable name.
        :return: ``True`` on success.
        """
        old = Path(old_path)
        if not old.is_file():
            return False
        try:
            data = json.loads(old.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return False
        new_path = _project_path(new_name)
        if new_path.exists() and new_path != old:
            return False
        data["name"] = new_name
        if not self._write(old, data):
            return False
        if new_path != old:
            try:
                old.rename(new_path)
            except OSError:
                logger.warning("Could not rename file %s -> %s", old, new_path, exc_info=True)
                return False
        if self._path is not None and Path(self._path) == old:
            self._path = new_path
            self._name = new_name
        return True

    def close(self) -> None:
        """Deactivate the current project (does not delete anything)."""
        self._path = None
        self._name = None

    def list_projects(self) -> list[dict]:
        """Return all projects.

        Each entry has ``name``, ``path``, ``modified``, and ``created`` keys.
        """
        projects = []
        for f in _projects_dir().glob("*.json"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                projects.append({
                    "name": data.get("name", f.stem),
                    "path": str(f),
                    "modified": data.get("modified", ""),
                    "created": data.get("created", ""),
                })
            except (json.JSONDecodeError, OSError):
                continue
        return projects

    @staticmethod
    def _write(path: Path, data: dict) -> bool:
        """Atomically write a project JSON file."""
        try:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(str(tmp), str(path))
            return True
        except OSError:
            logger.warning("Failed to write project to %s", path, exc_info=True)
            return False
