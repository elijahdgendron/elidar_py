"""Projects tab — create, open, and manage ELiDAR projects."""

from __future__ import annotations

import logging
from pathlib import Path

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from elidar.gui.project_manager import ProjectManager

logger = logging.getLogger(__name__)


class ProjectsTab(QWidget):
    """Tab for managing ELiDAR projects.

    :param project_manager: Shared project manager instance.
    """

    project_opened = pyqtSignal(dict)
    project_created = pyqtSignal(str)
    project_closed = pyqtSignal()

    def __init__(self, project_manager: ProjectManager) -> None:
        super().__init__()
        self._pm = project_manager
        self._pending_name: str = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        header = QLabel("Projects")
        header.setStyleSheet("font-weight: bold; font-size: 16px;")
        layout.addWidget(header)

        desc = QLabel(
            "Save your session (files, settings, and results) as a project "
            "so you can resume later. Data is not stored — click Load to "
            "reload after opening a project."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #aaa; margin-bottom: 4px;")
        layout.addWidget(desc)

        self._status_label = QLabel("No project active")
        self._status_label.setStyleSheet("font-style: italic; color: #888;")
        layout.addWidget(self._status_label)

        btn_row = QHBoxLayout()
        self.new_btn = QPushButton("New Project")
        self.new_btn.clicked.connect(self._on_new)
        btn_row.addWidget(self.new_btn)

        self.close_btn = QPushButton("Close Project")
        self.close_btn.clicked.connect(self._on_close)
        self.close_btn.setEnabled(False)
        btn_row.addWidget(self.close_btn)

        layout.addLayout(btn_row)

        projects_group = QGroupBox("Saved Projects")
        projects_layout = QVBoxLayout(projects_group)
        projects_layout.setContentsMargins(4, 4, 4, 4)

        self.project_list = QListWidget()
        self.project_list.setMaximumHeight(300)
        self.project_list.setSpacing(2)
        self.project_list.itemDoubleClicked.connect(self._on_list_double_click)
        projects_layout.addWidget(self.project_list)

        btn_row2 = QHBoxLayout()
        open_btn = QPushButton("Open Selected")
        open_btn.clicked.connect(self._on_open_selected)
        btn_row2.addWidget(open_btn)

        delete_btn = QPushButton("Delete Selected")
        delete_btn.setStyleSheet("color: #e06060;")
        delete_btn.clicked.connect(self._on_delete_selected)
        btn_row2.addWidget(delete_btn)

        projects_layout.addLayout(btn_row2)

        layout.addWidget(projects_group)
        layout.addStretch()

        self._refresh_list()

    def _refresh_list(self) -> None:
        """Reload the projects list from disk."""
        self.project_list.clear()
        for entry in self._pm.list_projects():
            name = entry.get("name", "Unnamed")
            modified = entry.get("modified", "")[:10]
            item = QListWidgetItem(f"{name}  ({modified})")
            item.setToolTip(entry.get("path", ""))
            item.setData(256, entry.get("path", ""))
            self.project_list.addItem(item)

    def _update_status(self) -> None:
        if self._pm.is_active:
            self._status_label.setText(f"Active project: {self._pm.name}")
            self._status_label.setStyleSheet("font-style: italic; color: #8f8;")
            self.close_btn.setEnabled(True)
        else:
            self._status_label.setText("No project active")
            self._status_label.setStyleSheet("font-style: italic; color: #888;")
            self.close_btn.setEnabled(False)

    def _on_new(self) -> None:
        name, ok = QInputDialog.getText(
            self, "New Project", "Enter a name for the project:",
        )
        if not ok or not name.strip():
            return
        name = name.strip()
        existing = {p["name"] for p in self._pm.list_projects()}
        if name in existing:
            QMessageBox.warning(
                self, "Name Taken",
                f'A project named "{name}" already exists.\n'
                "Please choose a different name.",
            )
            return
        self._pending_name = name
        self.project_created.emit(self._pending_name)

    def finish_create(self, data: dict) -> None:
        """Called by app.py after collecting state to finalize creation."""
        name = self._pending_name
        if self._pm.create(name, data):
            self._update_status()
            self._refresh_list()
            logger.info("Project created: %s", name)
        else:
            QMessageBox.warning(self, "Error", "Could not create project.")

    def _on_open_selected(self) -> None:
        item = self.project_list.currentItem()
        if item is None:
            return
        path = item.data(256)
        if path:
            self._open_project(path)

    def _on_list_double_click(self, item: QListWidgetItem) -> None:
        path = item.data(256)
        if path:
            self._open_project(path)

    def _open_project(self, path: str) -> None:
        data = self._pm.open(path)
        if data is None:
            QMessageBox.warning(
                self, "Error",
                f"Could not open project:\n{path}",
            )
            return
        self._update_status()
        self._refresh_list()
        self.project_opened.emit(data)

    def _on_delete_selected(self) -> None:
        item = self.project_list.currentItem()
        if item is None:
            return
        path = item.data(256)
        name = item.text().split("  (")[0]
        reply = QMessageBox.question(
            self,
            "Delete Project",
            f'Are you sure you want to delete "{name}"?\n\nThis cannot be undone.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if self._pm.is_active and str(self._pm.path) == path:
            self._pm.close()
            self._update_status()
            self.project_closed.emit()
        try:
            Path(path).unlink()
        except OSError:
            logger.warning("Could not delete %s", path, exc_info=True)
        self._refresh_list()

    def _on_close(self) -> None:
        self._pm.close()
        self._update_status()
        self.project_closed.emit()
