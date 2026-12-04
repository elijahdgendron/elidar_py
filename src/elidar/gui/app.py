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


class ELiDARApp(QMainWindow):
    """Main application window."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("ELiDAR - Point Cloud Peak/Saddle Analysis and Visualization for Peakbaggers")
        self.setMinimumSize(950, 700)

        self.settings = QSettings("ELiDAR", "ELiDAR")
        self.resize(950, 700)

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

    _step(5, "Opening window...")
    window = ELiDARApp()
    window.show()
    print(f"  [{_time.perf_counter() - _t0:.0f}s] Ready.")

    return app.exec()
