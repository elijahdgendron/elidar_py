"""Projects tab — create, open, and manage ELiDAR projects."""

from __future__ import annotations

import logging
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from elidar.gui.project_manager import ProjectManager

logger = logging.getLogger(__name__)

_SORT_ALPHA = "alpha"
_SORT_MODIFIED = "modified"
_SORT_CREATED = "created"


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
        self._all_projects: list[dict] = []
        self._sort_key: str = _SORT_MODIFIED
        self._sort_ascending: bool = False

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

        self.close_btn = QPushButton("Close Current Project")
        self.close_btn.clicked.connect(self._on_close)
        self.close_btn.setEnabled(False)
        btn_row.addWidget(self.close_btn)

        layout.addLayout(btn_row)

        projects_group = QGroupBox("Saved Projects")
        projects_layout = QVBoxLayout(projects_group)
        projects_layout.setContentsMargins(4, 4, 4, 4)

        # --- Search + Sort row ---
        filter_row = QHBoxLayout()
        filter_row.setSpacing(4)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search projects...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self._search_edit, stretch=1)

        pressed = (
            "QPushButton { border: 1px solid #888; background-color: #444;"
            " padding: 2px 6px; font-weight: bold; }"
        )
        normal = (
            "QPushButton { border: 1px solid #555; background-color: #2b2b2b;"
            " padding: 2px 6px; }"
        )

        self._sort_alpha_btn = QPushButton("A ↓")
        self._sort_alpha_btn.setToolTip("Sort alphabetically by name\nClick again to reverse")
        self._sort_alpha_btn.setFixedWidth(36)
        self._sort_alpha_btn.clicked.connect(lambda: self._on_sort(_SORT_ALPHA))
        filter_row.addWidget(self._sort_alpha_btn)

        self._sort_modified_btn = QPushButton("✎ ↓")
        self._sort_modified_btn.setToolTip("Sort by date last edited\nClick again to reverse")
        self._sort_modified_btn.setFixedWidth(36)
        self._sort_modified_btn.clicked.connect(lambda: self._on_sort(_SORT_MODIFIED))
        filter_row.addWidget(self._sort_modified_btn)

        self._sort_created_btn = QPushButton("+ ↓")
        self._sort_created_btn.setToolTip("Sort by date created\nClick again to reverse")
        self._sort_created_btn.setFixedWidth(36)
        self._sort_created_btn.clicked.connect(lambda: self._on_sort(_SORT_CREATED))
        filter_row.addWidget(self._sort_created_btn)

        self._sort_buttons = {
            _SORT_ALPHA: self._sort_alpha_btn,
            _SORT_MODIFIED: self._sort_modified_btn,
            _SORT_CREATED: self._sort_created_btn,
        }
        self._sort_labels = {
            _SORT_ALPHA: "A",
            _SORT_MODIFIED: "✎",
            _SORT_CREATED: "+",
        }
        self._pressed_style = pressed
        self._normal_style = normal

        projects_layout.addLayout(filter_row)

        # --- Project list ---
        self.project_list = QListWidget()
        self.project_list.setMaximumHeight(300)
        self.project_list.setSpacing(2)
        self.project_list.itemDoubleClicked.connect(self._on_list_double_click)
        projects_layout.addWidget(self.project_list)

        btn_row2 = QHBoxLayout()
        open_btn = QPushButton("Open Selected Project")
        open_btn.clicked.connect(self._on_open_selected)
        btn_row2.addWidget(open_btn)

        rename_btn = QPushButton("Rename")
        rename_btn.clicked.connect(self._on_rename_selected)
        btn_row2.addWidget(rename_btn)

        delete_btn = QPushButton("Delete Selected Project")
        delete_btn.setStyleSheet("color: #e06060;")
        delete_btn.clicked.connect(self._on_delete_selected)
        btn_row2.addWidget(delete_btn)

        projects_layout.addLayout(btn_row2)

        layout.addWidget(projects_group)
        layout.addStretch()

        self._refresh_list()

    # --- Sort ---

    def _on_sort(self, key: str) -> None:
        if self._sort_key == key:
            self._sort_ascending = not self._sort_ascending
        else:
            self._sort_key = key
            self._sort_ascending = key == _SORT_ALPHA
        self._apply_filter()

    def _update_sort_buttons(self) -> None:
        arrow = "↑" if self._sort_ascending else "↓"
        for key, btn in self._sort_buttons.items():
            label = self._sort_labels[key]
            if key == self._sort_key:
                btn.setText(f"{label} {arrow}")
                btn.setStyleSheet(self._pressed_style)
            else:
                btn.setText(label)
                btn.setStyleSheet(self._normal_style)

    # --- List ---

    def _refresh_list(self) -> None:
        """Reload the projects list from disk and apply current filter/sort."""
        self._all_projects = self._pm.list_projects()
        self._apply_filter()

    def _apply_filter(self) -> None:
        """Filter and sort the project list based on current search and sort state."""
        self._update_sort_buttons()
        query = self._search_edit.text().strip().lower()

        filtered = self._all_projects
        if query:
            filtered = [p for p in filtered if query in p.get("name", "").lower()]

        if self._sort_key == _SORT_ALPHA:
            filtered.sort(key=lambda p: p.get("name", "").lower(), reverse=not self._sort_ascending)
        else:
            filtered.sort(key=lambda p: p.get(self._sort_key, ""), reverse=not self._sort_ascending)

        self.project_list.clear()
        for entry in filtered:
            name = entry.get("name", "Unnamed")
            modified = entry.get("modified", "")[:10] or "unknown"
            created = entry.get("created", "")[:10] or "unknown"

            row_widget = QWidget()
            row_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(4, 2, 4, 2)
            row_layout.setSpacing(0)

            name_label = QLabel(name)
            name_label.setStyleSheet("font-weight: bold; background: transparent;")
            row_layout.addWidget(name_label)

            row_layout.addStretch()

            dates_label = QLabel(f"Edited: {modified}  |  Created: {created}")
            dates_label.setStyleSheet("color: #888; font-size: 10px; background: transparent;")
            row_layout.addWidget(dates_label)

            item = QListWidgetItem()
            item.setData(256, entry.get("path", ""))
            item.setSizeHint(row_widget.sizeHint())
            self.project_list.addItem(item)
            self.project_list.setItemWidget(item, row_widget)

    # --- Status ---

    def _update_status(self) -> None:
        if self._pm.is_active:
            self._status_label.setText(f"Active project: {self._pm.name}")
            self._status_label.setStyleSheet("font-style: italic; color: #8f8;")
            self.close_btn.setEnabled(True)
        else:
            self._status_label.setText("No project active")
            self._status_label.setStyleSheet("font-style: italic; color: #888;")
            self.close_btn.setEnabled(False)

    def _on_rename_selected(self) -> None:
        item = self.project_list.currentItem()
        if item is None:
            return
        path = item.data(256)
        old_name = ""
        for p in self._all_projects:
            if p.get("path") == path:
                old_name = p.get("name", "")
                break
        new_name, ok = QInputDialog.getText(
            self, "Rename Project", "Enter a new name:", text=old_name,
        )
        if not ok or not new_name.strip() or new_name.strip() == old_name:
            return
        new_name = new_name.strip()
        existing = {p["name"] for p in self._all_projects}
        if new_name in existing:
            QMessageBox.warning(
                self, "Name Taken",
                f'A project named "{new_name}" already exists.',
            )
            return
        if self._pm.rename(path, new_name):
            self._update_status()
            self._refresh_list()
        else:
            QMessageBox.warning(self, "Error", "Could not rename project.")

    # --- Actions ---

    def _on_new(self) -> None:
        name, ok = QInputDialog.getText(
            self, "New Project", "Enter a name for the project:",
        )
        if not ok or not name.strip():
            return
        name = name.strip()
        existing = {p["name"] for p in self._all_projects}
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
