"""ELiDAR main GUI application window."""

from __future__ import annotations

import logging
import sys

import time as _time
_t0 = _time.perf_counter()
_t = _t0
print("INFO: Starting ELiDAR, this may take a moment...")
def _lap(label: str) -> None:
    global _t
    now = _time.perf_counter()
    print(f"  [{now - _t0:.1f}s] import {label} (+{now - _t:.2f}s)")
    _t = now

from PyQt6.QtCore import Qt, QSettings
_lap("PyQt6.QtCore")
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
_lap("PyQt6.QtWidgets")

import numpy
_lap("numpy")
import pyvista
_lap("pyvista")
import matplotlib
_lap("matplotlib (core)")
from elidar.gui.main_tab import MainTab
_lap("main_tab")
from elidar.gui.tools_tab import ToolsTab
_lap("tools_tab")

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

    def _total() -> str:
        return f"{_time.perf_counter() - _t0:.1f}s"

    print(f"  [{_total()}] Creating application...")
    app = QApplication(sys.argv)
    app.setApplicationName("ELiDAR")
    app.setOrganizationName("ELiDAR")

    print(f"  [{_total()}] Creating window...")
    window = ELiDARApp()
    window.show()
    print(f"  [{_total()}] Ready.")

    return app.exec()
