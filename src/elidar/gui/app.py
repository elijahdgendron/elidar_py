"""ELiDAR main GUI application window."""

from __future__ import annotations

import logging
import sys
import time as _time

_TOTAL_STEPS = 5
_t0 = _time.perf_counter()

def _step(n: int, label: str) -> None:
    elapsed = _time.perf_counter() - _t0
    print(f"  [{elapsed:.0f}s] ({n}/{_TOTAL_STEPS}) {label}")

_step(1, "Loading UI framework...")
from PyQt6.QtCore import QSettings, QSize, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMessageBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

_step(2, "Loading 3D engine...")
from elidar.gui.main_tab import FACTORY_DEFAULTS, MainTab

_step(3, "Loading tools...")
from elidar.gui.tools_tab import ToolsTab
from elidar.gui.project_manager import ProjectManager
from elidar.gui.projects_tab import ProjectsTab

logger = logging.getLogger(__name__)

_DARK_STYLESHEET = """
QWidget {
    background-color: #2b2b2b;
    color: #e0e0e0;
}
QMainWindow {
    background-color: #2b2b2b;
}
QTabWidget::pane {
    border: 1px solid #555;
    background-color: #2b2b2b;
}
QTabBar::tab {
    background-color: #3c3c3c;
    color: #e0e0e0;
    padding: 6px 16px;
    border: 1px solid #555;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
}
QTabBar::tab:selected {
    background-color: #2b2b2b;
    border-bottom: 1px solid #2b2b2b;
}
QTabBar::tab:hover:!selected {
    background-color: #444;
}
QPushButton {
    background-color: #3c3c3c;
    color: #e0e0e0;
    border: 1px solid #555;
    padding: 4px 12px;
    border-radius: 3px;
}
QPushButton:hover {
    background-color: #4a4a4a;
}
QPushButton:pressed {
    background-color: #555;
}
QPushButton:checked {
    background-color: #4a6a8a;
    border-color: #6a9aca;
}
QPushButton:disabled {
    background-color: #333;
    color: #666;
}
QLineEdit, QDoubleSpinBox, QSpinBox, QTextEdit {
    background-color: #1e1e1e;
    color: #e0e0e0;
    border: 1px solid #555;
    border-radius: 2px;
    padding: 2px 4px;
}
QLineEdit:read-only {
    background-color: #2b2b2b;
}
QComboBox {
    background-color: #3c3c3c;
    color: #e0e0e0;
    border: 1px solid #555;
    padding: 2px 6px;
    border-radius: 2px;
}
QComboBox::drop-down {
    border: none;
}
QComboBox QAbstractItemView {
    background-color: #2b2b2b;
    color: #e0e0e0;
    selection-background-color: #4a6a8a;
}
QGroupBox {
    border: 1px solid #555;
    border-radius: 4px;
    margin-top: 8px;
    padding-top: 8px;
    color: #e0e0e0;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
}
QListWidget {
    background-color: #1e1e1e;
    color: #e0e0e0;
    border: 1px solid #555;
}
QTableWidget {
    background-color: #1e1e1e;
    color: #e0e0e0;
    gridline-color: #444;
    border: 1px solid #555;
}
QTableWidget::item:selected {
    background-color: #4a6a8a;
}
QHeaderView::section {
    background-color: #3c3c3c;
    color: #e0e0e0;
    border: 1px solid #555;
    padding: 4px;
}
QCheckBox, QRadioButton {
    color: #e0e0e0;
}


QRadioButton::indicator:checked {
    background-color: #5a9fd4;
    border: 2px solid #7fbfee;
    border-radius: 7px;
    width: 10px;
    height: 10px;
}
QRadioButton::indicator:unchecked {
    background-color: #1e1e1e;
    border: 2px solid #666;
    border-radius: 7px;
    width: 10px;
    height: 10px;
}
QLabel {
    color: #e0e0e0;
}
QSlider::groove:vertical {
    background: #555;
    width: 6px;
    border-radius: 3px;
}
QSlider::handle:vertical {
    background: #888;
    height: 14px;
    margin: 0 -4px;
    border-radius: 7px;
}
QScrollBar:vertical {
    background-color: #2b2b2b;
    width: 12px;
}
QScrollBar::handle:vertical {
    background-color: #555;
    border-radius: 4px;
    min-height: 20px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background-color: #2b2b2b;
    height: 12px;
}
QScrollBar::handle:horizontal {
    background-color: #555;
    border-radius: 4px;
    min-width: 20px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
QToolTip {
    background-color: #3c3c3c;
    color: #e0e0e0;
    border: 1px solid #666;
}
"""


class ELiDARApp(QMainWindow):
    """Main application window."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("ELiDAR - Point Cloud Peak/Saddle Analysis and Visualization for Peakbaggers")

        self.settings = QSettings("ELiDAR", "ELiDAR")

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        self.project_manager = ProjectManager()

        self.main_tab = MainTab(self.settings)
        self.tools_tab = ToolsTab()
        self.projects_tab = ProjectsTab(self.project_manager)

        self.main_tab.set_tools_tab(self.tools_tab)
        self.main_tab.set_project_manager(self.project_manager)
        self.tools_tab.set_project_dirty_callback(self.main_tab._mark_project_dirty)
        self.tools_tab.set_show_on_plot_callback(self.main_tab._on_show_results_on_plot)

        self.projects_tab.project_created.connect(self._on_project_created)
        self.projects_tab.project_opened.connect(self._on_project_opened)
        self.projects_tab.project_closed.connect(self._on_project_closed)

        self.tabs.addTab(self.main_tab, "Analysis")
        self.tabs.addTab(self.tools_tab, "Results")
        self.tabs.addTab(self.projects_tab, "Projects")

        # The 950x750 floor fits the layout with Windows' default font, but
        # larger platform fonts (e.g. macOS's 13pt system font) need more room.
        # An explicit minimum stops Qt from enforcing the layout's own minimum,
        # so take the larger of the two or buttons get clipped.
        min_size = central.minimumSizeHint().expandedTo(QSize(950, 750))
        self.setMinimumSize(min_size)
        self.resize(min_size)

    def _has_unsaved_work(self) -> bool:
        """Check if there is work that would be lost by switching projects."""
        if self.project_manager.is_active:
            return False
        has_data = self.main_tab.embedded_search.is_active
        has_results = bool(self.tools_tab._results)
        has_files = self.main_tab.file_list.topLevelItemCount() > 0
        return has_data or has_results or has_files

    def _confirm_discard(self) -> bool:
        """Show a warning if unsaved work exists. Returns True if safe to proceed."""
        if not self._has_unsaved_work():
            return True
        reply = QMessageBox.question(
            self,
            "Unsaved Work",
            "You have unsaved work that is not in a project.\n\n"
            "Opening a project will discard it. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _on_project_created(self, name: str) -> None:
        """Collect current state and finalize project creation."""
        data = self.main_tab.collect_project_state()
        self.projects_tab.finish_create(data)
        self._update_title()
        self.main_tab.update_project_banner()
        self.tabs.setCurrentWidget(self.main_tab)

    def _on_project_opened(self, data: dict) -> None:
        """Apply loaded project state to both tabs."""
        if not self._confirm_discard():
            return
        self.main_tab.reset_session()
        self.main_tab.apply_project_state(data)
        self._update_title()
        self.main_tab.update_project_banner()
        self.tabs.setCurrentWidget(self.main_tab)

    def _on_project_closed(self) -> None:
        """Fully reset the GUI back to initial state."""
        self.main_tab.reset_session()
        self.main_tab._apply_display_defaults(FACTORY_DEFAULTS)
        self.tools_tab.clear_results()
        self._update_title()
        self.main_tab.update_project_banner()

    def _update_title(self) -> None:
        self.setWindowTitle("ELiDAR - Point Cloud Peak/Saddle Analysis and Visualization for Peakbaggers")

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("windowState", self.saveState())
        super().closeEvent(event)

    def _restore_geometry(self) -> None:
        geom = self.settings.value("geometry")
        if geom:
            self.restoreGeometry(geom)
        state = self.settings.value("windowState")
        if state:
            self.restoreState(state)


def run_gui() -> int:
    """Launch the ELiDAR GUI application.

    :return: Exit code.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    _step(4, "Creating application...")
    app = QApplication(sys.argv)
    app.setApplicationName("ELiDAR")
    app.setOrganizationName("ELiDAR")

    app.setStyleSheet(_DARK_STYLESHEET)

    _step(5, "Opening window...")
    window = ELiDARApp()
    window.show()
    print(f"  [{_time.perf_counter() - _t0:.0f}s] Ready.")

    return app.exec()
