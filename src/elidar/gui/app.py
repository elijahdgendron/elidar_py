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
from PyQt6.QtCore import Qt, QSettings
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

_step(2, "Loading 3D engine...")
from elidar.gui.main_tab import MainTab

_step(3, "Loading tools...")
from elidar.gui.tools_tab import ToolsTab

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
        self.setMinimumSize(950, 750)

        self.settings = QSettings("ELiDAR", "ELiDAR")
        self.resize(950, 750)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        self.main_tab = MainTab(self.settings)
        self.tools_tab = ToolsTab()
        self.main_tab.set_tools_tab(self.tools_tab)

        self.tabs.addTab(self.main_tab, "Analysis")
        self.tabs.addTab(self.tools_tab, "Results")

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
