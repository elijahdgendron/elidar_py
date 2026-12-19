"""Main analysis tab for the ELiDAR GUI."""

from __future__ import annotations

import logging
import os
import random
import sys
from pathlib import Path


def _resource_dir() -> Path:
    """Return the path to the gui/resources directory, frozen or not."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "elidar" / "gui" / "resources"
    return Path(__file__).parent / "resources"

from PyQt6.QtCore import QObject, Qt, QSettings, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from pyvistaqt import QtInteractor

from elidar.core.types import (
    ASPRS_CLASSIFICATION_NAMES,
    ColorScale,
    DEFAULT_CLASS_CMAPS,
    DEFAULT_CMAP,
    M2FT,
    M2FT_SURVEY,
    QueryOptions,
    QueryResult,
    QueryType,
    SURFACE_CLASSES,
)
from elidar.gui.fonts import monospace_font
from elidar.gui.project_manager import ProjectManager
from elidar.viz.scatter3d import EmbeddedSearch, PickResult

logger = logging.getLogger(__name__)

PERMANENT_CLASSES = [1, 2, 21]

FACTORY_DEFAULTS: dict = {
    "version": 1,
    "basic": {
        "coarse_zoom": 2.0,
        "fine_zoom": 1.3,
        "display_unit": "Feet",
        "point_size": 10,
        "max_points": 50000,
        "background": "Black",
        "controls": "PyVista Terrain (default)",
        "show_markers": True,
        "show_surface": False,
    },
    "markers": {
        "pick_color": "Red",
        "selection_color": "Magenta",
        "peak_color": "Lime",
        "path_color": "Cyan",
        "measure_color": "Yellow",
        "selection_tolerance": "Default",
    },
    "sliders": {
        "z_exaggeration": 10,
        "color_focus": 10,
    },
    "classifications": {
        "1": {"visible": False, "colormap": "Greyscale"},
        "2": {"visible": True, "colormap": "Turbo"},
        "21": {"visible": True, "colormap": "Ice"},
    },
}


class _LoadWorker(QThread):
    """Background thread for loading and processing LiDAR data."""

    finished = pyqtSignal(object, object)  # (cloud, crs_info)
    error = pyqtSignal(str)

    def __init__(
        self,
        lat: float,
        lon: float,
        las_paths: list[str],
        options: QueryOptions,
    ) -> None:
        super().__init__()
        self.lat = lat
        self.lon = lon
        self.las_paths = las_paths
        self.options = options

    def run(self) -> None:
        try:
            from elidar.core.query import _load_and_merge, _normalize_paths, _spatial_filter
            from elidar.core import cleaning
            import numpy as np

            paths = _normalize_paths(
                self.las_paths if len(self.las_paths) > 1 else self.las_paths[0]
            )
            cloud, crs_info = _load_and_merge(paths, self.options)

            lat, lon = self.lat, self.lon
            if self.options.center:
                lat = float(np.mean(cloud.lat))
                lon = float(np.mean(cloud.lon))

            if len(self.las_paths) == 1:
                cloud = _spatial_filter(cloud, lat, lon, self.options.query_radius_deg)
                if cloud.n_points == 0:
                    self.error.emit("Query point is not within the LAS data extent")
                    return

            if self.options.clean_data:
                cloud = cleaning.clean(
                    cloud,
                    num_neighbors=self.options.filter_num_neighbors,
                    std_ratio=self.options.filter_threshold,
                )

            if cloud.n_points == 0:
                self.error.emit("No points remaining after cleaning")
                return

            self.finished.emit(cloud, crs_info)
        except Exception as e:
            self.error.emit(str(e))


class _AspectRatioWidget(QWidget):
    """Wrapper that enforces a fixed aspect ratio on its child widget."""

    def __init__(self, child: QWidget, ratio: float = 4 / 3) -> None:
        super().__init__()
        self._ratio = ratio
        self._child = child
        child.setParent(self)

    def resizeEvent(self, event: object) -> None:
        w = self.width()
        h = self.height()
        target_h = int(w / self._ratio)
        if target_h > h:
            # Height-limited: fit width to height
            cw = int(h * self._ratio)
            x = (w - cw) // 2
            self._child.setGeometry(x, 0, cw, h)
        else:
            # Width-limited: fit height to width
            y = (h - target_h) // 2
            self._child.setGeometry(0, y, w, target_h)
        super().resizeEvent(event)


class _LogSignalBridge(QObject):
    """Thread-safe bridge: emits a signal so the append happens on the main thread."""

    message = pyqtSignal(str)


class _LogHandler(logging.Handler):
    """Routes log records to a QTextEdit widget via a thread-safe signal."""

    def __init__(self, text_widget: QTextEdit) -> None:
        super().__init__()
        self._bridge = _LogSignalBridge()
        self._bridge.message.connect(text_widget.append)
        self.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        msg = self.format(record)
        self._bridge.message.emit(msg)


class MainTab(QWidget):
    """Primary analysis tab with embedded 3D viewer."""

    def __init__(self, settings: QSettings) -> None:
        super().__init__()
        self.settings = settings
        self._worker: QThread | None = None
        self._last_result = None
        self._last_crs_name: str = ""
        self._last_select_type: str = ""
        self._saved_select_type: str = ""
        self._last_result_string: str = ""
        self._tools_tab = None
        self._done_allowed: bool = False
        self._project_manager: ProjectManager | None = None
        self._slider_save_timer = QTimer(self)
        self._slider_save_timer.setSingleShot(True)
        self._slider_save_timer.setInterval(500)
        self._slider_save_timer.timeout.connect(self._mark_project_dirty)
        self._loaded_file_indices: dict[int, int] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._project_banner = QLabel("Current Project: None")
        self._project_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._project_banner.setFixedHeight(18)
        self._project_banner.setStyleSheet(
            "background-color: #2a4a6b; color: #c0ddf0; font-weight: bold;"
            "padding: 0px 4px; font-size: 11px;"
        )
        outer.addWidget(self._project_banner)

        layout = QHBoxLayout()

        # Left panel: controls (narrow)
        left = QWidget()
        left.setMaximumWidth(340)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)

        left_layout.addWidget(self._build_file_group())
        left_layout.addWidget(self._build_options_group(), stretch=1)
        left_layout.addWidget(self._build_action_group())

        # Right panel: 3D view on top, results/prominence on bottom
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        # 3D viewer area with placeholder
        self.viewer_stack = QStackedWidget()
        self.viewer_stack.setMinimumHeight(300)

        # Page 0: placeholder with background image (randomly chosen)
        self._bg_dir = _resource_dir()
        bg_files = sorted(self._bg_dir.glob("background_*.png"))
        bg_path = random.choice(bg_files) if bg_files else self._bg_dir / "background_1.png"
        placeholder = QFrame()
        placeholder.setObjectName("placeholder")
        placeholder.setFrameStyle(QFrame.Shape.StyledPanel | QFrame.Shadow.Sunken)
        placeholder.setStyleSheet(
            f"QFrame#placeholder {{ "
            f"  border-image: url({bg_path.as_posix()}) 0 0 0 0 stretch stretch; "
            f"  border: 1px solid #444; border-radius: 4px; "
            f"}}"
        )
        ph_layout = QVBoxLayout(placeholder)
        # Dark wash over the image to dull it
        wash = QWidget()
        wash.setStyleSheet("background: rgba(0, 0, 0, 120); border: none;")
        wash_layout = QVBoxLayout(wash)
        # Text with transparent grey box
        overlay = QLabel("3D LiDAR Viewer\n\nAdd files and click Load\nto begin analysis")
        overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        overlay.setStyleSheet(
            "color: white; font-size: 16px; font-weight: bold; "
            "background: rgba(80, 80, 80, 150); border: none; border-radius: 8px; "
            "padding: 20px;"
        )
        wash_layout.addStretch()
        wash_layout.addWidget(overlay, alignment=Qt.AlignmentFlag.AlignCenter)
        wash_layout.addStretch()
        ph_layout.setContentsMargins(0, 0, 0, 0)
        ph_layout.addWidget(wash)
        self._placeholder = placeholder
        self.viewer_stack.addWidget(placeholder)

        # Page 1: pyvista plotter
        self.plotter = QtInteractor(self)
        self.plotter.set_background("black")
        self.viewer_stack.addWidget(self.plotter)

        # Qt overlay labels (VTK add_text is invisible on some Windows configs)
        self._mode_overlay = QLabel(self.plotter)
        self._mode_overlay.setStyleSheet(
            "color: red; font-size: 13px; font-weight: bold; background: transparent;"
        )
        self._mode_overlay.move(8, 4)
        self._mode_overlay.hide()

        self.embedded_search = EmbeddedSearch(
            self.plotter,
            on_status=self._on_search_status,
            on_result=self._on_search_result,
            on_render=self._update_mode_label,
        )
        self.embedded_search.set_controls("pyvista_terrain")

        # Search control buttons
        btn_bar = QHBoxLayout()

        self.zoom_btn = QPushButton("Zoom (Z)")
        self.zoom_btn.clicked.connect(self._on_zoom)
        self.zoom_btn.setEnabled(False)
        btn_bar.addWidget(self.zoom_btn)

        self.fine_zoom_btn = QPushButton("Fine (F)")
        self.fine_zoom_btn.clicked.connect(self._on_fine_zoom)
        self.fine_zoom_btn.setEnabled(False)
        btn_bar.addWidget(self.fine_zoom_btn)

        self.done_btn = QPushButton("Done (D)")
        self.done_btn.clicked.connect(self._on_done)
        self.done_btn.setEnabled(False)
        btn_bar.addWidget(self.done_btn)

        self.reselect_btn = QPushButton("Reselect (R)")
        self.reselect_btn.setToolTip("Restore last Auto Peak / Auto Saddle selection")
        self.reselect_btn.clicked.connect(self._on_reselect)
        self.reselect_btn.setEnabled(False)
        btn_bar.addWidget(self.reselect_btn)

        self.screenshot_btn = QPushButton("Screenshot")
        self.screenshot_btn.clicked.connect(self._on_screenshot)
        btn_bar.addWidget(self.screenshot_btn)

        self.cancel_btn = QPushButton("Reset View (Esc)")
        self.cancel_btn.setStyleSheet("color: #e06060;")
        self.cancel_btn.clicked.connect(self._on_cancel)
        self.cancel_btn.setEnabled(False)
        btn_bar.addWidget(self.cancel_btn)

        # --- Result fields ---
        result_header = QLabel("Result")
        result_header.setStyleSheet("font-weight: bold; font-size: 11px; color: #ccc;")

        result_row1 = QHBoxLayout()
        result_row1.setContentsMargins(0, 0, 0, 0)

        self.result_elev_edit = QLineEdit()
        self.result_elev_edit.setReadOnly(True)
        self.result_elev_edit.setPlaceholderText("—")
        result_row1.addWidget(QLabel("Elev:"))
        result_row1.addWidget(self.result_elev_edit)

        self.result_units_edit = QLineEdit()
        self.result_units_edit.setReadOnly(True)
        self.result_units_edit.setPlaceholderText("—")
        result_row1.addWidget(QLabel("Unit:"))
        result_row1.addWidget(self.result_units_edit)

        self.result_lat_edit = QLineEdit()
        self.result_lat_edit.setReadOnly(True)
        self.result_lat_edit.setPlaceholderText("—")
        result_row1.addWidget(QLabel("Lat:"))
        result_row1.addWidget(self.result_lat_edit)

        self.result_lon_edit = QLineEdit()
        self.result_lon_edit.setReadOnly(True)
        self.result_lon_edit.setPlaceholderText("—")
        result_row1.addWidget(QLabel("Lon:"))
        result_row1.addWidget(self.result_lon_edit)

        result_row2 = QHBoxLayout()
        result_row2.setContentsMargins(0, 0, 0, 0)

        self.result_class_edit = QLineEdit()
        self.result_class_edit.setReadOnly(True)
        self.result_class_edit.setPlaceholderText("—")
        result_row2.addWidget(QLabel("Class:"))
        result_row2.addWidget(self.result_class_edit)

        self.result_crs_edit = QLineEdit()
        self.result_crs_edit.setReadOnly(True)
        self.result_crs_edit.setPlaceholderText("—")
        result_row2.addWidget(QLabel("CRS:"))
        result_row2.addWidget(self.result_crs_edit)

        self.result_type_edit = QLineEdit()
        self.result_type_edit.setReadOnly(True)
        self.result_type_edit.setPlaceholderText("—")
        result_row2.addWidget(QLabel("Type:"))
        result_row2.addWidget(self.result_type_edit)

        # --- Log ---
        log_header = QLabel("Log")
        log_header.setStyleSheet("font-weight: bold; font-size: 11px; color: #ccc;")

        self.results_text = QTextEdit()
        self.results_text.setReadOnly(True)
        self.results_text.setMaximumHeight(120)
        self.results_text.setFont(monospace_font(11))

        # Route elidar.* log messages to the GUI log widget
        gui_handler = _LogHandler(self.results_text)
        gui_handler.setLevel(logging.INFO)
        logging.getLogger("elidar").addHandler(gui_handler)

        # Vertical sliders to the right of the viewer
        sliders = QHBoxLayout()

        # Z exaggeration slider
        exag_col = QVBoxLayout()
        exag_label = QLabel("Z\nExag")
        exag_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        exag_label.setStyleSheet("font-size: 10px;")
        exag_col.addWidget(exag_label)

        self.exag_slider = QSlider(Qt.Orientation.Vertical)
        self.exag_slider.setRange(10, 100)
        self.exag_slider.setValue(10)
        self.exag_slider.setTickPosition(QSlider.TickPosition.TicksRight)
        self.exag_slider.setTickInterval(10)
        self.exag_slider.setFixedWidth(30)
        self.exag_slider.valueChanged.connect(self._on_exag_changed)
        exag_col.addWidget(self.exag_slider)

        self.exag_value_label = QLabel("1.0x")
        self.exag_value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.exag_value_label.setStyleSheet("font-size: 10px;")
        exag_col.addWidget(self.exag_value_label)
        sliders.addLayout(exag_col)

        # Color stretch slider
        stretch_col = QVBoxLayout()
        stretch_label = QLabel("Color\nFocus")
        stretch_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stretch_label.setStyleSheet("font-size: 10px;")
        stretch_col.addWidget(stretch_label)

        self.stretch_slider = QSlider(Qt.Orientation.Vertical)
        self.stretch_slider.setRange(1, 50)
        self.stretch_slider.setValue(10)
        self.stretch_slider.setTickPosition(QSlider.TickPosition.TicksRight)
        self.stretch_slider.setTickInterval(5)
        self.stretch_slider.setFixedWidth(30)
        self.stretch_slider.valueChanged.connect(self._on_stretch_preview)
        self.stretch_slider.sliderReleased.connect(self._on_stretch_released)
        stretch_col.addWidget(self.stretch_slider)

        self.stretch_value_label = QLabel("1.0x")
        self.stretch_value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stretch_value_label.setStyleSheet("font-size: 10px;")
        stretch_col.addWidget(self.stretch_value_label)
        sliders.addLayout(stretch_col)

        # Viewer row: stack (aspect-locked) + sliders
        viewer_wrapper = _AspectRatioWidget(self.viewer_stack, ratio=16 / 9)
        viewer_row = QHBoxLayout()
        viewer_row.addWidget(viewer_wrapper, stretch=1)
        viewer_row.addLayout(sliders)

        # Toolbar above the plot: View group | mode label | Util group
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(4)

        # View group
        view_group = QGroupBox("View")
        view_group.setStyleSheet(
            "QGroupBox { padding-top: 14px; border: 1px solid #666; border-radius: 3px; }"
            "QGroupBox::title { subcontrol-origin: margin; padding: 0 4px; }"
        )
        view_vbox = QVBoxLayout(view_group)
        view_vbox.setContentsMargins(4, 2, 4, 2)
        view_vbox.setSpacing(4)

        view_row1 = QHBoxLayout()
        self.view_iso_btn = QPushButton("3D")
        self.view_iso_btn.setToolTip("Isometric view")
        self.view_iso_btn.clicked.connect(lambda: self._set_camera_view("iso"))
        view_row1.addWidget(self.view_iso_btn)

        self.view_top_btn = QPushButton("Top")
        self.view_top_btn.setToolTip("Top-down view")
        self.view_top_btn.clicked.connect(lambda: self._set_camera_view("top"))
        view_row1.addWidget(self.view_top_btn)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setToolTip("Remove all overlays (markers, path, selection)")
        self.clear_btn.clicked.connect(self._on_clear_overlays)
        view_row1.addWidget(self.clear_btn)
        view_vbox.addLayout(view_row1)

        view_row2 = QHBoxLayout()
        self.slice_btn = QPushButton("Slice")
        self.slice_btn.setToolTip("Hide points above or below an elevation")
        self.slice_btn.setCheckable(True)
        self.slice_btn.setEnabled(False)
        self.slice_btn.toggled.connect(self._on_slice_toggled)
        view_row2.addWidget(self.slice_btn)

        self.slice_dir_btn = QPushButton("⬆ Above")
        self.slice_dir_btn.setToolTip("Toggle slicing above or below the cutoff")
        # Fixed width so the button doesn't jump when toggled, sized to the
        # wider label so it isn't clipped by larger platform fonts (macOS).
        self.slice_dir_btn.ensurePolished()
        dir_widths = []
        for label in ("⬇ Below", "⬆ Above"):
            self.slice_dir_btn.setText(label)
            dir_widths.append(self.slice_dir_btn.sizeHint().width())
        self.slice_dir_btn.setFixedWidth(max(70, *dir_widths))
        self.slice_dir_btn.setEnabled(False)
        self.slice_dir_btn.clicked.connect(self._on_slice_direction_clicked)
        view_row2.addWidget(self.slice_dir_btn)

        self.slice_elev_edit = QLineEdit()
        self.slice_elev_edit.setFixedWidth(60)
        self.slice_elev_edit.setPlaceholderText("elev")
        self.slice_elev_edit.setToolTip("Cutoff elevation (in display units)")
        self.slice_elev_edit.setEnabled(False)
        self.slice_elev_edit.editingFinished.connect(self._on_slice_value_changed)
        view_row2.addWidget(self.slice_elev_edit)

        self.slice_keep_btn = QPushButton("Keep")
        self.slice_keep_btn.setToolTip(
            "Permanently remove sliced points and resample"
        )
        self.slice_keep_btn.setEnabled(False)
        self.slice_keep_btn.clicked.connect(self._on_slice_keep)
        view_row2.addWidget(self.slice_keep_btn)
        view_vbox.addLayout(view_row2)

        toolbar.addWidget(view_group)

        # Util group — 2 rows x 3 columns
        util_group = QGroupBox("Util")
        util_group.setStyleSheet(
            "QGroupBox { padding-top: 14px; border: 1px solid #666; border-radius: 3px; }"
            "QGroupBox::title { subcontrol-origin: margin; padding: 0 4px; }"
        )
        util_grid = QGridLayout(util_group)
        util_grid.setContentsMargins(4, 2, 4, 2)
        util_grid.setSpacing(4)

        self.find_peak_btn = QPushButton("Auto Peak")
        self.find_peak_btn.setEnabled(False)
        self.find_peak_btn.clicked.connect(self._on_find_peak)
        util_grid.addWidget(self.find_peak_btn, 0, 0)

        self.find_saddle_btn = QPushButton("Auto Saddle")
        self.find_saddle_btn.setToolTip("Find key col via minimax path (auto-detects peaks)")
        self.find_saddle_btn.setEnabled(False)
        self.find_saddle_btn.clicked.connect(self._on_find_saddle)
        util_grid.addWidget(self.find_saddle_btn, 0, 1)

        self.select_peaks_btn = QPushButton("Manual Saddle")
        self.select_peaks_btn.setToolTip("Click two points as peak references, then find saddle")
        self.select_peaks_btn.setCheckable(True)
        self.select_peaks_btn.setEnabled(False)
        self.select_peaks_btn.toggled.connect(self._on_select_peaks_toggled)
        util_grid.addWidget(self.select_peaks_btn, 0, 2)

        self.measure_btn = QPushButton("Measure")
        self.measure_btn.setToolTip("Click two points to measure horizontal and vertical distance")
        self.measure_btn.setCheckable(True)
        self.measure_btn.setEnabled(False)
        self.measure_btn.toggled.connect(self._on_measure_toggled)
        util_grid.addWidget(self.measure_btn, 1, 0)

        self.undo_btn = QPushButton("Undo")
        self.undo_btn.setToolTip("Undo the last overlay operation")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self._on_undo)
        util_grid.addWidget(self.undo_btn, 1, 1)

        self.redo_btn = QPushButton("Redo")
        self.redo_btn.setToolTip("Redo the last undone operation")
        self.redo_btn.setEnabled(False)
        self.redo_btn.clicked.connect(self._on_redo)
        util_grid.addWidget(self.redo_btn, 1, 2)

        toolbar.addWidget(util_group)

        # State for manual peak selection (store lat/lon, not indices)
        self._manual_peak_a: tuple[float, float] | None = None
        self._manual_peak_b: tuple[float, float] | None = None
        self._peak_select_mode: bool = False

        # State for distance measurement (store lat/lon/z)
        self._measure_a: tuple[float, float, float] | None = None
        self._measure_b: tuple[float, float, float] | None = None
        self._measure_mode: bool = False

        # Assemble right side
        right_layout.addLayout(toolbar)
        right_layout.addSpacing(4)
        right_layout.addLayout(viewer_row, stretch=1)
        right_layout.addLayout(btn_bar)
        right_layout.addWidget(result_header)
        right_layout.addLayout(result_row1)
        right_layout.addLayout(result_row2)
        right_layout.addWidget(log_header)
        right_layout.addWidget(self.results_text)

        # Main splitter
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([300, 600])
        layout.addWidget(splitter)
        outer.addLayout(layout)

        # Keyboard shortcuts on the plotter widget
        self.plotter.add_key_event("z", self._on_zoom)
        self.plotter.add_key_event("f", self._on_fine_zoom)
        self.plotter.add_key_event("r", self._on_reselect)
        self.plotter.add_key_event("d", self._on_done)
        self.plotter.add_key_event("Return", self._on_done)
        self.plotter.add_key_event("Escape", self._on_cancel)

        # Restore saved display defaults (if any)
        from elidar.gui.persistence import load_json

        saved = load_json("defaults.json")
        if saved is not None:
            self._apply_display_defaults(saved)

    def set_tools_tab(self, tools_tab: object) -> None:
        """Set the tools tab reference for forwarding results."""
        self._tools_tab = tools_tab
        unit_label, scale = self.display_unit_combo.currentData()
        tools_tab.set_display_unit(unit_label, scale)  # type: ignore[union-attr]

    def _build_file_group(self) -> QGroupBox:
        group = QGroupBox("Data Files")
        layout = QVBoxLayout(group)

        btn_row = QHBoxLayout()
        self.add_files_btn = QPushButton("Add Files...")
        self.add_files_btn.clicked.connect(self._on_add_files)
        btn_row.addWidget(self.add_files_btn)

        self.add_folder_btn = QPushButton("Add Folder...")
        self.add_folder_btn.clicked.connect(self._on_add_folder)
        btn_row.addWidget(self.add_folder_btn)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self._on_clear_files)
        btn_row.addWidget(self.clear_btn)
        layout.addLayout(btn_row)

        self.file_list = QTreeWidget()
        self.file_list.setHeaderLabels(["File", "Load", "Visible"])
        self.file_list.setMaximumHeight(100)
        self.file_list.setRootIsDecorated(False)
        self.file_list.setStyleSheet("QTreeWidget { background-color: #1e1e1e; }")
        header = self.file_list.header()
        header.setStyleSheet("QHeaderView::section { color: #777; padding: 0px 4px; }")
        header.setFixedHeight(18)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.file_list.itemChanged.connect(self._on_file_item_changed)
        layout.addWidget(self.file_list)

        self.clean_check = QCheckBox("Clean Data")
        self.clean_check.setChecked(True)
        layout.addWidget(self.clean_check)

        unit_row = QHBoxLayout()
        unit_row.addWidget(QLabel("Force Unit:"))
        self.unit_combo = QComboBox()
        self.unit_combo.setToolTip(
            "Override the file's CRS unit.\n"
            "Use when the file's metadata is wrong.\n"
            "select the unit the raw elevation values are actually in."
        )
        self.unit_combo.addItem("Auto", None)
        self.unit_combo.addItem("Feet", "ft")
        self.unit_combo.addItem("Feet (US Survey)", "ftUS")
        self.unit_combo.addItem("Meters", "m")
        unit_row.addWidget(self.unit_combo)
        layout.addLayout(unit_row)

        return group

    def _build_options_group(self) -> QGroupBox:
        group = QGroupBox("Display Options")
        outer = QVBoxLayout(group)
        outer.setContentsMargins(2, 2, 2, 2)

        self.options_tabs = QTabWidget()
        outer.addWidget(self.options_tabs)

        # --- Basic tab ---
        basic = QWidget()
        form = QFormLayout(basic)
        form.setContentsMargins(4, 4, 4, 4)

        self.zoom_spin = QDoubleSpinBox()
        self.zoom_spin.setRange(1.5, 10.0)
        self.zoom_spin.setDecimals(1)
        self.zoom_spin.setSingleStep(0.5)
        self.zoom_spin.setValue(2.0)
        self.zoom_spin.setSuffix("x")
        form.addRow("Coarse Zoom:", self.zoom_spin)

        self.fine_zoom_spin = QDoubleSpinBox()
        self.fine_zoom_spin.setRange(1.1, 3.0)
        self.fine_zoom_spin.setDecimals(1)
        self.fine_zoom_spin.setSingleStep(0.1)
        self.fine_zoom_spin.setValue(1.3)
        self.fine_zoom_spin.setSuffix("x")
        form.addRow("Fine Zoom:", self.fine_zoom_spin)

        self.display_unit_combo = QComboBox()
        self.display_unit_combo.addItem("Feet", ("ft", M2FT))
        self.display_unit_combo.addItem("Feet (US Survey)", ("ft (US survey)", M2FT_SURVEY))
        self.display_unit_combo.addItem("Meters", ("m", 1.0))
        self.display_unit_combo.currentIndexChanged.connect(self._on_display_unit_changed)
        form.addRow("Display In:", self.display_unit_combo)

        self.point_size_spin = QSpinBox()
        self.point_size_spin.setRange(1, 20)
        self.point_size_spin.setValue(10)
        self.point_size_spin.valueChanged.connect(self._on_point_size_changed)
        form.addRow("Point Size:", self.point_size_spin)

        self.max_points_spin = QSpinBox()
        self.max_points_spin.setRange(1000, 500000)
        self.max_points_spin.setSingleStep(10000)
        self.max_points_spin.setValue(50000)
        self.max_points_spin.valueChanged.connect(self._on_max_points_changed)
        form.addRow("Max Points:", self.max_points_spin)

        self.bg_combo = QComboBox()
        self.bg_combo.addItem("Black", "black")
        self.bg_combo.addItem("Gray", "gray")
        self.bg_combo.addItem("White", "white")
        self.bg_combo.currentIndexChanged.connect(self._on_bg_changed)
        form.addRow("Background:", self.bg_combo)

        self.controls_combo = QComboBox()
        self.controls_combo.addItem("PyVista Terrain (default)", "pyvista_terrain")
        self.controls_combo.addItem("PyVista Standard", "pyvista_standard")
        self.controls_combo.addItem("GIS", "gis")
        self.controls_combo.setToolTip(
            "PyVista Terrain: left=rotate (Z-locked), middle=pan, right/wheel=zoom\n"
            "PyVista Standard: left=rotate (free), middle=pan, right/wheel=zoom\n"
            "GIS: left=pan, right=rotate (free), middle/wheel=zoom"
        )
        self.controls_combo.currentIndexChanged.connect(self._on_controls_changed)
        form.addRow("Controls:", self.controls_combo)

        self.markers_check = QCheckBox("Show Markers")
        self.markers_check.setChecked(True)
        self.markers_check.toggled.connect(self._on_markers_toggled)
        form.addRow(self.markers_check)

        self.surface_check = QCheckBox("Show Surface")
        self.surface_check.setChecked(False)
        self.surface_check.toggled.connect(self._on_surface_toggled)
        form.addRow(self.surface_check)

        self.options_tabs.addTab(basic, "Basic")

        # --- Classifications tab ---
        self._adv_widget = QWidget()
        self._class_color_combos: dict[int, QComboBox] = {}
        self._class_visible_checks: dict[int, QCheckBox] = {}
        self.class_color_layout = QFormLayout(self._adv_widget)
        self.class_color_layout.setContentsMargins(4, 4, 4, 4)
        self._build_permanent_class_rows()
        self.options_tabs.addTab(self._adv_widget, "Classifications")

        # --- Colors tab ---
        colors_widget = QWidget()
        colors_form = QFormLayout(colors_widget)
        colors_form.setContentsMargins(4, 4, 4, 4)

        color_choices = [
            "magenta", "cyan", "lime", "yellow", "red", "orange", "white", "pink",
        ]

        self.pick_color_combo = QComboBox()
        for c in color_choices:
            self.pick_color_combo.addItem(c.capitalize(), c)
        self.pick_color_combo.setCurrentText("Red")
        self.pick_color_combo.currentIndexChanged.connect(self._on_overlay_color_changed)
        colors_form.addRow("Current Pick:", self.pick_color_combo)

        self.marker_color_combo = QComboBox()
        for c in color_choices:
            self.marker_color_combo.addItem(c.capitalize(), c)
        self.marker_color_combo.setCurrentText("Magenta")
        self.marker_color_combo.currentIndexChanged.connect(self._on_overlay_color_changed)
        colors_form.addRow("Selection:", self.marker_color_combo)

        self.peak_color_combo = QComboBox()
        for c in color_choices:
            self.peak_color_combo.addItem(c.capitalize(), c)
        self.peak_color_combo.setCurrentText("Lime")
        self.peak_color_combo.currentIndexChanged.connect(self._on_overlay_color_changed)
        colors_form.addRow("Peak Markers:", self.peak_color_combo)

        self.path_color_combo = QComboBox()
        for c in color_choices:
            self.path_color_combo.addItem(c.capitalize(), c)
        self.path_color_combo.setCurrentText("Cyan")
        self.path_color_combo.currentIndexChanged.connect(self._on_overlay_color_changed)
        colors_form.addRow("Saddle Path:", self.path_color_combo)

        self.dist_color_combo = QComboBox()
        for c in color_choices:
            self.dist_color_combo.addItem(c.capitalize(), c)
        self.dist_color_combo.setCurrentText("Yellow")
        self.dist_color_combo.currentIndexChanged.connect(self._on_overlay_color_changed)
        colors_form.addRow("Measure Line:", self.dist_color_combo)

        self.tolerance_combo = QComboBox()
        self.tolerance_combo.addItem("Coarse", 0.025)
        self.tolerance_combo.addItem("Default", 0.015)
        self.tolerance_combo.addItem("Fine", 0.005)
        self.tolerance_combo.setCurrentIndex(1)
        self.tolerance_combo.currentIndexChanged.connect(self._on_tolerance_changed)
        colors_form.addRow("Selection Tolerance:", self.tolerance_combo)

        self.options_tabs.addTab(colors_widget, "Markers")

        self.class_color_group = QWidget()
        self.class_color_group.setVisible(False)

        self.color_combo = None

        self.reset_defaults_btn = QPushButton("Reset to Defaults")
        self.reset_defaults_btn.setToolTip("Reset all display settings to your saved defaults")
        self.reset_defaults_btn.clicked.connect(self._on_reset_defaults)
        outer.addWidget(self.reset_defaults_btn)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 4, 0, 0)

        self.save_defaults_btn = QPushButton("Save Current as Default")
        self.save_defaults_btn.setToolTip(
            "Save the current display settings as defaults for future sessions\n"
            "(stored in ~/.elidar/defaults.json)"
        )
        self.save_defaults_btn.clicked.connect(self._on_save_defaults)
        bottom_row.addWidget(self.save_defaults_btn)

        self.factory_defaults_btn = QPushButton("Factory Defaults")
        self.factory_defaults_btn.setToolTip("Reset all display settings to built-in factory defaults")
        self.factory_defaults_btn.clicked.connect(self._on_factory_defaults)
        bottom_row.addWidget(self.factory_defaults_btn)

        outer.addLayout(bottom_row)

        return group

    def _add_class_row(self, cls: int, visible: bool, colormap: ColorScale) -> None:
        """Add a single classification row (checkbox + colormap combo) to the tab."""
        row = QHBoxLayout()

        check = QCheckBox()
        check.setChecked(visible)
        check.toggled.connect(lambda checked, c=cls: self._on_class_visibility_toggled(c, checked))
        self._class_visible_checks[cls] = check
        row.addWidget(check)

        combo = QComboBox()
        for cs in ColorScale:
            combo.addItem(cs.value.capitalize(), cs)
        combo.setCurrentText(colormap.value.capitalize())
        combo.currentIndexChanged.connect(self._on_live_option_changed)
        self._class_color_combos[cls] = combo
        row.addWidget(combo, stretch=1)

        name = ASPRS_CLASSIFICATION_NAMES.get(cls, f"Class {cls}")
        self.class_color_layout.addRow(f"{name}:", row)

    def _build_permanent_class_rows(self) -> None:
        """Create the always-visible classification rows (Ground, Snow/Ice, Unclassified)."""
        for cls in PERMANENT_CLASSES:
            visible = cls in SURFACE_CLASSES
            cmap = DEFAULT_CLASS_CMAPS.get(cls, DEFAULT_CMAP)
            self._add_class_row(cls, visible, cmap)

    def _populate_class_colors(self, classifications: list[int]) -> None:
        """Rebuild classification rows: permanent first, then dynamic from loaded data."""
        # Snapshot current permanent-class settings before clearing
        perm_state: dict[int, tuple[bool, ColorScale]] = {}
        for cls in PERMANENT_CLASSES:
            if cls in self._class_visible_checks:
                perm_state[cls] = (
                    self._class_visible_checks[cls].isChecked(),
                    self._class_color_combos[cls].currentData(),
                )

        while self.class_color_layout.rowCount() > 0:
            self.class_color_layout.removeRow(0)
        self._class_color_combos.clear()
        self._class_visible_checks.clear()

        # Rebuild permanent rows, preserving user choices
        for cls in PERMANENT_CLASSES:
            if cls in perm_state:
                visible, cmap = perm_state[cls]
            else:
                visible = cls in SURFACE_CLASSES
                cmap = DEFAULT_CLASS_CMAPS.get(cls, DEFAULT_CMAP)
            self._add_class_row(cls, visible, cmap)

        # Dynamic classes (not already permanent) — not visible by default
        dynamic = sorted(c for c in classifications if c not in PERMANENT_CLASSES)
        if dynamic:
            divider = QLabel("— Loaded from data —")
            divider.setStyleSheet("color: #666; font-size: 9px;")
            divider.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.class_color_layout.addRow(divider)
        for cls in dynamic:
            cmap = DEFAULT_CLASS_CMAPS.get(cls, DEFAULT_CMAP)
            self._add_class_row(cls, False, cmap)

    def _get_class_cmaps(self) -> dict[int, ColorScale]:
        """Read the current per-classification colormap selections."""
        return {cls: combo.currentData() for cls, combo in self._class_color_combos.items()}

    def _on_class_visibility_toggled(self, cls: int, visible: bool) -> None:
        self.embedded_search.set_class_visible(cls, visible)
        self._mark_project_dirty()

    def _on_live_option_changed(self) -> None:
        """Re-render with updated colormaps when color combo changes."""
        if self.embedded_search.is_active:
            QTimer.singleShot(0, lambda: self.embedded_search.set_class_cmaps(self._get_class_cmaps()))
        self._mark_project_dirty()

    def _on_display_unit_changed(self) -> None:
        unit_label, scale = self.display_unit_combo.currentData()
        if self._tools_tab is not None:
            self._tools_tab.set_display_unit(unit_label, scale)
        if self.embedded_search.is_active:
            QTimer.singleShot(0, lambda: self.embedded_search.set_display_unit(unit_label, scale))
        self._mark_project_dirty()

    def _on_point_size_changed(self, value: int) -> None:
        if self.embedded_search.is_active:
            QTimer.singleShot(0, lambda: self.embedded_search.set_point_size(value))
        self._mark_project_dirty()

    def _on_tolerance_changed(self) -> None:
        tolerance = self.tolerance_combo.currentData()
        self.embedded_search.set_pick_tolerance(tolerance)
        self._mark_project_dirty()

    def _on_overlay_color_changed(self) -> None:
        self.embedded_search.pick_color = self.pick_color_combo.currentData()
        self.embedded_search.marker_color = self.marker_color_combo.currentData()
        self.embedded_search.peak_color = self.peak_color_combo.currentData()
        self.embedded_search.path_color = self.path_color_combo.currentData()
        self.embedded_search.dist_color = self.dist_color_combo.currentData()
        if self.embedded_search.is_active:
            self.embedded_search._preserve_camera = True
            QTimer.singleShot(0, self.embedded_search._render)
        self._mark_project_dirty()

    def _on_clear_overlays(self) -> None:
        self.embedded_search.clear_overlays()

        self._clear_result_fields()
        self._update_undo_redo_btns()

    def _on_max_points_changed(self, value: int) -> None:
        if self.embedded_search.is_active:
            QTimer.singleShot(0, lambda: self.embedded_search.set_max_points(value))
        self._mark_project_dirty()

    def _set_camera_view(self, view: str) -> None:
        """Set camera to a preset view, keeping the current focal point."""
        fp = self.plotter.camera.focal_point
        if view == "top":
            self.plotter.camera_position = "xy"
            self.plotter.camera.focal_point = fp
        elif view == "iso":
            self.plotter.camera_position = "xz"
            self.plotter.camera.focal_point = fp
            self.plotter.camera.elevation = 25
            self.plotter.camera.azimuth = -60
        self.plotter.enable_terrain_style(mouse_wheel_zooms=True)
        self.plotter.render()

    def _on_markers_toggled(self, visible: bool) -> None:
        if self.embedded_search.is_active:
            QTimer.singleShot(0, lambda: self.embedded_search.set_markers_visible(visible))
        self._mark_project_dirty()

    def _on_surface_toggled(self, visible: bool) -> None:
        if self.embedded_search.is_active:
            QTimer.singleShot(0, lambda: self.embedded_search.set_surface_visible(visible))
        self.done_btn.setEnabled(not visible and self._done_allowed)
        self.done_btn.setToolTip(
            "Surface view must be turned off" if visible else ""
        )

    def _on_bg_changed(self) -> None:
        color = self.bg_combo.currentData()
        if self.embedded_search.is_active:
            QTimer.singleShot(0, lambda: self.embedded_search.set_background(color))
        else:
            QTimer.singleShot(0, lambda: self.plotter.set_background(color))
        self._mark_project_dirty()

    def _on_controls_changed(self) -> None:
        controls = self.controls_combo.currentData()
        self.embedded_search.set_controls(controls)
        self._mark_project_dirty()

    # --- Default settings persistence ---

    def _collect_display_defaults(self) -> dict:
        """Read current widget values into a dict for JSON persistence."""
        return {
            "version": 1,
            "basic": {
                "coarse_zoom": self.zoom_spin.value(),
                "fine_zoom": self.fine_zoom_spin.value(),
                "display_unit": self.display_unit_combo.currentText(),
                "point_size": self.point_size_spin.value(),
                "max_points": self.max_points_spin.value(),
                "background": self.bg_combo.currentText(),
                "controls": self.controls_combo.currentText(),
                "show_markers": self.markers_check.isChecked(),
                "show_surface": self.surface_check.isChecked(),
            },
            "markers": {
                "pick_color": self.pick_color_combo.currentText(),
                "selection_color": self.marker_color_combo.currentText(),
                "peak_color": self.peak_color_combo.currentText(),
                "path_color": self.path_color_combo.currentText(),
                "measure_color": self.dist_color_combo.currentText(),
                "selection_tolerance": self.tolerance_combo.currentText(),
            },
            "sliders": {
                "z_exaggeration": self.exag_slider.value(),
                "color_focus": self.stretch_slider.value(),
            },
            "classifications": {
                str(cls): {
                    "visible": self._class_visible_checks[cls].isChecked(),
                    "colormap": self._class_color_combos[cls].currentData().value.capitalize(),
                }
                for cls in PERMANENT_CLASSES
                if cls in self._class_visible_checks
            },
        }

    def _apply_display_defaults(self, data: dict) -> None:
        """Restore widget values from a saved-defaults dict, blocking signals."""
        basic = data.get("basic", {})
        markers = data.get("markers", {})
        sliders = data.get("sliders", {})

        widgets = [
            self.zoom_spin, self.fine_zoom_spin, self.display_unit_combo,
            self.point_size_spin, self.max_points_spin, self.bg_combo,
            self.controls_combo, self.markers_check, self.surface_check,
            self.pick_color_combo, self.marker_color_combo,
            self.peak_color_combo, self.path_color_combo, self.dist_color_combo,
            self.tolerance_combo, self.exag_slider, self.stretch_slider,
        ]
        for w in widgets:
            w.blockSignals(True)
        try:
            if "coarse_zoom" in basic:
                self.zoom_spin.setValue(basic["coarse_zoom"])
            if "fine_zoom" in basic:
                self.fine_zoom_spin.setValue(basic["fine_zoom"])
            if "display_unit" in basic:
                self.display_unit_combo.setCurrentText(basic["display_unit"])
            if "point_size" in basic:
                self.point_size_spin.setValue(basic["point_size"])
            if "max_points" in basic:
                self.max_points_spin.setValue(basic["max_points"])
            if "background" in basic:
                self.bg_combo.setCurrentText(basic["background"])
            if "controls" in basic:
                self.controls_combo.setCurrentText(basic["controls"])
            if "show_markers" in basic:
                self.markers_check.setChecked(basic["show_markers"])
            if "show_surface" in basic:
                self.surface_check.setChecked(basic["show_surface"])
            if "pick_color" in markers:
                self.pick_color_combo.setCurrentText(markers["pick_color"])
            if "selection_color" in markers:
                self.marker_color_combo.setCurrentText(markers["selection_color"])
            if "peak_color" in markers:
                self.peak_color_combo.setCurrentText(markers["peak_color"])
            if "path_color" in markers:
                self.path_color_combo.setCurrentText(markers["path_color"])
            if "measure_color" in markers:
                self.dist_color_combo.setCurrentText(markers["measure_color"])
            if "selection_tolerance" in markers:
                self.tolerance_combo.setCurrentText(markers["selection_tolerance"])
            if "z_exaggeration" in sliders:
                self.exag_slider.setValue(sliders["z_exaggeration"])
            if "color_focus" in sliders:
                self.stretch_slider.setValue(sliders["color_focus"])

            self.exag_value_label.setText(f"{self.exag_slider.value() / 10.0:.1f}x")
            self.stretch_value_label.setText(f"{self.stretch_slider.value() / 10.0:.1f}x")
            self.embedded_search.set_controls(self.controls_combo.currentData())
            self.embedded_search._pick_tolerance = self.tolerance_combo.currentData()

            classifications = data.get("classifications", {})
            for cls in PERMANENT_CLASSES:
                key = str(cls)
                if key not in classifications:
                    continue
                entry = classifications[key]
                if cls in self._class_visible_checks:
                    self._class_visible_checks[cls].blockSignals(True)
                    self._class_visible_checks[cls].setChecked(entry.get("visible", True))
                    self._class_visible_checks[cls].blockSignals(False)
                if cls in self._class_color_combos:
                    self._class_color_combos[cls].blockSignals(True)
                    self._class_color_combos[cls].setCurrentText(entry.get("colormap", "Jet"))
                    self._class_color_combos[cls].blockSignals(False)
        except Exception:
            logger.warning("Error restoring display defaults", exc_info=True)
        finally:
            for w in widgets:
                w.blockSignals(False)

    def _on_save_defaults(self) -> None:
        from elidar.gui.persistence import elidar_user_dir, save_json

        defaults_path = elidar_user_dir() / "defaults.json"
        if defaults_path.exists():
            reply = QMessageBox.question(
                self,
                "Overwrite Defaults",
                "A saved defaults file already exists.\n\n"
                "Do you want to overwrite it with the current settings?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        if save_json("defaults.json", self._collect_display_defaults()):
            self._log("Display defaults saved.")
        else:
            QMessageBox.warning(
                self,
                "Save Failed",
                "Could not save defaults. Check the log for details.",
            )

    def _on_reset_defaults(self) -> None:
        from elidar.gui.persistence import load_json

        saved = load_json("defaults.json")
        defaults = saved if saved is not None else FACTORY_DEFAULTS
        self._apply_display_defaults(defaults)
        if self.embedded_search.is_active:
            self._sync_viewer_to_widgets()
        self._log("Display settings reset to defaults.")
        self._mark_project_dirty()

    def _on_factory_defaults(self) -> None:
        self._apply_display_defaults(FACTORY_DEFAULTS)
        if self.embedded_search.is_active:
            self._sync_viewer_to_widgets()
        self._log("Display settings reset to factory defaults.")
        self._mark_project_dirty()

    def _sync_viewer_to_widgets(self) -> None:
        """Push all current widget values into the viewer and re-render."""
        es = self.embedded_search
        es.set_point_size(self.point_size_spin.value())
        es.set_max_points(self.max_points_spin.value())
        es.set_controls(self.controls_combo.currentData())
        es.set_pick_tolerance(self.tolerance_combo.currentData())
        es.set_background(self.bg_combo.currentData())
        es.pick_color = self.pick_color_combo.currentData()
        es.marker_color = self.marker_color_combo.currentData()
        es.peak_color = self.peak_color_combo.currentData()
        es.path_color = self.path_color_combo.currentData()
        es.dist_color = self.dist_color_combo.currentData()
        es.set_markers_visible(self.markers_check.isChecked())
        es.set_surface_visible(self.surface_check.isChecked())
        es.set_z_exaggeration(self.exag_slider.value() / 10.0)
        es.set_color_stretch(self.stretch_slider.value() / 10.0)
        unit_label, unit_scale = self.display_unit_combo.currentData()
        es.set_display_unit(unit_label, unit_scale)
        for cls, check in self._class_visible_checks.items():
            es.set_class_visible(cls, check.isChecked())
        es.set_class_cmaps(self._get_class_cmaps())
        es._preserve_camera = True
        QTimer.singleShot(0, es._render)

    # --- Project persistence ---

    def set_project_manager(self, pm: ProjectManager) -> None:
        """Store the shared project manager reference."""
        self._project_manager = pm

    def update_project_banner(self, saved: bool = True) -> None:
        """Refresh the project banner from the current project manager state.

        :param saved: If ``True`` the indicator is green (saved); orange (unsaved).
        """
        pm = self._project_manager
        if pm is not None and pm.is_active:
            dot = "#5a5" if saved else "#da3"
            self._project_banner.setText(
                f'<span style="color:{dot};">●</span> Current Project: {pm.name}'
            )
            self._project_banner.setStyleSheet(
                "background-color: #2a4a6b; color: #c0ddf0; font-weight: bold;"
                "padding: 0px 4px; font-size: 11px;"
            )
            if self._tools_tab is not None:
                self._tools_tab.update_project_banner(pm.name, saved)
        else:
            self._project_banner.setText("Current Project: None")
            self._project_banner.setStyleSheet(
                "background-color: #2a4a6b; color: #7a9ab0; font-weight: bold;"
                "padding: 0px 4px; font-size: 11px;"
            )
            if self._tools_tab is not None:
                self._tools_tab.update_project_banner(None)

    def _mark_project_dirty(self) -> None:
        """Save the project state immediately."""
        pm = self._project_manager
        if pm is None or not pm.is_active:
            return
        data = self.collect_project_state()
        if pm.save(data):
            self.update_project_banner(saved=True)
            logger.debug("Project saved to %s", pm.path)
        else:
            self.update_project_banner(saved=False)
            self._log("WARNING: Project failed to save. Changes may be lost.\n")

    def collect_project_state(self) -> dict:
        """Snapshot the full project state (files + settings + results)."""
        files = []
        for i in range(self.file_list.topLevelItemCount()):
            item = self.file_list.topLevelItem(i)
            files.append({
                "path": item.data(0, 256),
                "load": item.checkState(1) == Qt.CheckState.Checked,
                "visible": item.checkState(2) == Qt.CheckState.Checked,
            })
        state: dict = {
            "version": 1,
            "files": files,
            "settings": self._collect_display_defaults(),
        }
        if self._tools_tab is not None:
            state["results"] = self._tools_tab.collect_results_state()
        return state

    def apply_project_state(self, data: dict) -> None:
        """Restore project state from a loaded dict."""
        # Always start from a clean slate
        self.file_list.clear()
        self._apply_display_defaults(FACTORY_DEFAULTS)
        if self._tools_tab is not None:
            self._tools_tab.clear_results()

        # Restore file list (supports both old string format and new dict format)
        for entry in data.get("files", []):
            if isinstance(entry, str):
                self._add_file_to_list(entry)
            else:
                self._add_file_to_list(
                    entry["path"],
                    load=entry.get("load", True),
                    visible=entry.get("visible", True),
                )

        # Restore settings (overrides factory defaults above)
        settings = data.get("settings")
        if settings:
            self._apply_display_defaults(settings)

        # Restore results
        results = data.get("results")
        if results and self._tools_tab is not None:
            self._tools_tab.apply_results_state(results)

        # Set file browser default to the first file's directory
        all_paths = self._get_all_file_paths()
        if all_paths:
            self.settings.setValue("last_dir", str(Path(all_paths[0]).parent))

    def _build_action_group(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)

        self.analyze_btn = QPushButton("Load")
        self.analyze_btn.setMinimumHeight(36)
        self.analyze_btn.setStyleSheet("font-weight: bold; font-size: 14px; background-color: #2a5a2a; color: white;")
        self.analyze_btn.clicked.connect(self._on_analyze)
        layout.addWidget(self.analyze_btn)

        self.restart_btn = QPushButton("Restart")
        self.restart_btn.setToolTip("Unload data and return to start screen")
        self.restart_btn.setStyleSheet("background-color: #6b2222; color: white;")
        self.restart_btn.clicked.connect(self._on_restart)
        layout.addWidget(self.restart_btn)

        return widget

    # --- File slots ---

    def _on_add_files(self) -> None:
        last_dir = self.settings.value("last_dir", os.path.expanduser("~"))
        files, _ = QFileDialog.getOpenFileNames(
            self, "Select LAS/LAZ Files", str(last_dir),
            "LiDAR Files (*.las *.laz);;All Files (*)",
        )
        for f in files:
            self._add_file_to_list(f)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self._mark_project_dirty()

    def _on_add_folder(self) -> None:
        last_dir = self.settings.value("last_dir", os.path.expanduser("~"))
        folder = QFileDialog.getExistingDirectory(self, "Select Folder", str(last_dir))
        if folder:
            self.settings.setValue("last_dir", folder)
            # Match extensions case-insensitively: glob is case-sensitive on
            # macOS/Linux, so "*.la[sz]" would skip files named *.LAZ there.
            las_files = sorted(
                f for f in Path(folder).iterdir()
                if f.is_file() and f.suffix.lower() in (".las", ".laz")
            )
            for f in las_files:
                self._add_file_to_list(str(f))
            self._mark_project_dirty()

    def _add_file_to_list(
        self, path: str, load: bool = True, visible: bool = True,
    ) -> None:
        """Add a file to the tree with Load and Visible checkboxes."""
        if self._file_in_list(path):
            return
        item = QTreeWidgetItem([Path(path).name, "", ""])
        item.setToolTip(0, path)
        item.setData(0, 256, path)
        item.setCheckState(1, Qt.CheckState.Checked if load else Qt.CheckState.Unchecked)
        item.setCheckState(2, Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
        self.file_list.addTopLevelItem(item)

    def _on_file_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column == 2 and self.embedded_search.is_active:
            idx = self.file_list.indexOfTopLevelItem(item)
            file_idx = self._loaded_file_indices.get(idx)
            if file_idx is not None:
                visible = item.checkState(2) == Qt.CheckState.Checked
                self.embedded_search.set_file_visible(file_idx, visible)
        self._mark_project_dirty()

    def _on_clear_files(self) -> None:
        self.file_list.clear()
        self._loaded_file_indices = {}
        self._mark_project_dirty()

    def _file_in_list(self, path: str) -> bool:
        for i in range(self.file_list.topLevelItemCount()):
            if self.file_list.topLevelItem(i).data(0, 256) == path:
                return True
        return False

    def _get_las_paths(self) -> list[str]:
        """Return paths of files with the Load checkbox checked."""
        paths = []
        for i in range(self.file_list.topLevelItemCount()):
            item = self.file_list.topLevelItem(i)
            if item.checkState(1) == Qt.CheckState.Checked:
                paths.append(item.data(0, 256))
        return paths

    def _get_all_file_paths(self) -> list[str]:
        """Return all file paths regardless of checkbox state."""
        return [
            self.file_list.topLevelItem(i).data(0, 256)
            for i in range(self.file_list.topLevelItemCount())
        ]

    # --- Analyze ---

    def _get_options(self) -> QueryOptions:
        return QueryOptions(
            clean_data=self.clean_check.isChecked(),
            colorscale=ColorScale.TURBO,
            filter_ground=False,
            query_radius_deg=0.05,
            zoom_scale=1.0 / self.zoom_spin.value(),
            force_unit=self.unit_combo.currentData(),
            dem_path=None,
            center=True,
        )

    def _on_analyze(self) -> None:
        paths = self._get_las_paths()
        if not paths:
            QMessageBox.warning(self, "No Files", "Add at least one LAS/LAZ file.")
            return

        # Map tree widget row → file_id for loaded files
        self._loaded_file_indices = {}
        file_idx = 0
        for row in range(self.file_list.topLevelItemCount()):
            item = self.file_list.topLevelItem(row)
            if item.checkState(1) == Qt.CheckState.Checked:
                self._loaded_file_indices[row] = file_idx
                file_idx += 1

        options = self._get_options()

        self.analyze_btn.setEnabled(False)
        self.analyze_btn.setText("Loading...")
        self._log("Loading data...\n")

        # Disconnect any stale worker signals
        if self._worker is not None:
            try:
                self._worker.disconnect()
            except (TypeError, RuntimeError):
                pass

        self._worker = _LoadWorker(0.0, 0.0, paths, options)
        self._worker.finished.connect(self._on_data_loaded)
        self._worker.error.connect(self._on_query_error)
        self._worker.start()

    def _on_data_loaded(self, cloud: object, crs_info: object) -> None:
        """Search mode: data loaded, render into embedded viewer."""
        self.analyze_btn.setEnabled(True)
        self.analyze_btn.setText("Load")
        if crs_info and crs_info.crs is not None:
            self._last_crs_name = str(crs_info.crs.name)
        elif crs_info:
            self._last_crs_name = crs_info.source
        else:
            self._last_crs_name = ""

        # Populate classification color dropdowns from detected classes
        import numpy as np
        if cloud.classification is not None:
            unique_cls = sorted(int(c) for c in np.unique(cloud.classification))
        else:
            unique_cls = []
        self._populate_class_colors(unique_cls)

        options = self._get_options()
        unit_label, unit_scale = self.display_unit_combo.currentData()
        class_cmaps = self._get_class_cmaps()
        visible_classes = {
            cls for cls, check in self._class_visible_checks.items()
            if check.isChecked()
        }
        self.viewer_stack.setCurrentIndex(1)
        self.embedded_search.load(
            cloud, crs_info, options,
            display_unit=unit_label,
            unit_scale=unit_scale,
            class_cmaps=class_cmaps,
            visible_classes=visible_classes,
            max_points=self.max_points_spin.value(),
        )

        self.embedded_search.set_point_size(self.point_size_spin.value())

        # Bold loaded files, apply initial file visibility
        for row in range(self.file_list.topLevelItemCount()):
            item = self.file_list.topLevelItem(row)
            if item is None:
                continue
            font = item.font(0)
            font.setBold(row in self._loaded_file_indices)
            item.setFont(0, font)
            if row in self._loaded_file_indices:
                visible = item.checkState(2) == Qt.CheckState.Checked
                if not visible:
                    self.embedded_search.set_file_visible(
                        self._loaded_file_indices[row], False,
                    )

        self._set_search_controls(True)
        self._update_mode_label()
        if self._tools_tab is not None:
            self._tools_tab.set_plot_active(True)
        self._log(f"Loaded {cloud.n_points:,} points. Click to select.")

        # Point save dialogs at the LAZ file directory
        paths = self._get_las_paths()
        if paths and self._tools_tab is not None:
            self._tools_tab._default_save_dir = str(Path(paths[0]).parent)

    def _on_query_error(self, msg: str) -> None:
        self.analyze_btn.setEnabled(True)
        self.analyze_btn.setText("Load")
        self._log(f"ERROR: {msg}\n")
        logger.error("Query failed: %s", msg)

    def _on_screenshot(self) -> None:
        """Save the current 3D view as a PNG."""
        last_dir = self.settings.value("last_dir", os.path.expanduser("~"))
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Screenshot", str(Path(last_dir) / "elidar_screenshot.png"),
            "PNG Images (*.png);;All Files (*)",
        )
        if path:
            self.plotter.screenshot(path)
            self._log(f"Screenshot saved: {path}")

    # --- Search controls ---

    def _set_search_controls(self, enabled: bool) -> None:
        self.find_peak_btn.setEnabled(enabled)
        self.zoom_btn.setEnabled(enabled)
        self.fine_zoom_btn.setEnabled(enabled)
        self._done_allowed = enabled
        surface_on = self.surface_check.isChecked()
        self.done_btn.setEnabled(enabled and not surface_on)
        self.done_btn.setToolTip(
            "Surface view must be turned off" if surface_on else ""
        )
        self.reselect_btn.setEnabled(enabled)
        self.cancel_btn.setEnabled(enabled)
        self.measure_btn.setEnabled(enabled)
        self.slice_btn.setEnabled(enabled)
        self.slice_elev_edit.setEnabled(enabled)
        self.slice_dir_btn.setEnabled(enabled)
        self.slice_keep_btn.setEnabled(enabled)
        if not enabled:
            self.measure_btn.setChecked(False)
            self.slice_btn.setChecked(False)

    def _update_mode_label(self) -> None:
        if not self.embedded_search.is_active:
            self._mode_overlay.hide()
            return
        if self.embedded_search.is_subsampled:
            text = "CLICK TO DOWNSELECT"
            color = "red"
        else:
            text = "CLICK TO SELECT OR DOWNSELECT"
            color = "lime"
        self._mode_overlay.setText(text)
        self._mode_overlay.setStyleSheet(
            f"color: {color}; font-size: 13px; font-weight: bold; background: transparent;"
        )
        self._mode_overlay.adjustSize()
        self._mode_overlay.show()

        # Enable saddle when at full resolution (not subsampled) and enough points
        n = self.embedded_search.visible_point_count
        saddle_ok = n >= 10
        self.find_saddle_btn.setEnabled(saddle_ok)
        self.select_peaks_btn.setEnabled(saddle_ok)

    def _on_reselect(self) -> None:
        if self._saved_select_type:
            self._last_select_type = self._saved_select_type
        self.embedded_search.reselect()

    def _on_find_peak(self) -> None:
        self._last_select_type = "Peak"
        self._saved_select_type = "Peak"
        self.embedded_search.find_peak()
        self._update_undo_redo_btns()

    def _on_find_saddle(self) -> None:
        self._last_select_type = "Saddle"
        self._saved_select_type = "Saddle"
        if self._manual_peak_a is not None and self._manual_peak_b is not None:
            self.embedded_search.find_saddle(self._manual_peak_a, self._manual_peak_b)
        else:
            self.embedded_search.find_saddle()
        # Reset peak selection mode
        self._manual_peak_a = None
        self._manual_peak_b = None
        self._peak_select_mode = False
        self.select_peaks_btn.setChecked(False)
        self._update_undo_redo_btns()

    def _run_measure(self) -> None:
        a = self._measure_a
        b = self._measure_b
        if a is None or b is None:
            return
        self.embedded_search.measure_distance(a, b)
        self._measure_a = None
        self._measure_b = None
        self._measure_mode = False
        self.measure_btn.setChecked(False)
        self._update_undo_redo_btns()

    def _on_undo(self) -> None:
        if self.embedded_search.undo():
            self._log("Undo.\n")
        self._update_undo_redo_btns()

    def _on_redo(self) -> None:
        if self.embedded_search.redo():
            self._log("Redo.\n")
        self._update_undo_redo_btns()

    def _update_undo_redo_btns(self) -> None:
        self.undo_btn.setEnabled(self.embedded_search.can_undo)
        self.redo_btn.setEnabled(self.embedded_search.can_redo)

    def _on_select_peaks_toggled(self, checked: bool) -> None:
        self._peak_select_mode = checked
        if checked:
            self._measure_mode = False
            self.measure_btn.setChecked(False)
            self._manual_peak_a = None
            self._manual_peak_b = None
            self._log("Peak selection mode: click Peak A, then Peak B, then Find Saddle")
        else:
            self._manual_peak_a = None
            self._manual_peak_b = None

    def _on_measure_toggled(self, checked: bool) -> None:
        self._measure_mode = checked
        if checked:
            self._peak_select_mode = False
            self.select_peaks_btn.setChecked(False)
            self._measure_a = None
            self._measure_b = None
            self._log("Measure mode: click Point A, then Point B")
        else:
            self._measure_a = None
            self._measure_b = None

    def _on_zoom(self) -> None:
        scale = 1.0 / self.zoom_spin.value()
        self.embedded_search.zoom(scale)
        self._update_mode_label()

    def _on_fine_zoom(self) -> None:
        scale = 1.0 / self.fine_zoom_spin.value()
        self.embedded_search.zoom(scale)
        self._update_mode_label()

    def _on_done(self) -> None:
        if self.surface_check.isChecked():
            return
        result = self.embedded_search.done()
        if result is not None:
    
            self._update_mode_label()
            self.exag_slider.setValue(10)  # Reset to 1.0x
            self._update_undo_redo_btns()

    def _on_cancel(self) -> None:
        self.embedded_search.reset_view()

        self._update_mode_label()
        self._update_undo_redo_btns()
        self.exag_slider.setValue(10)
        self.stretch_slider.setValue(10)
        self.slice_btn.blockSignals(True)
        self.slice_btn.setChecked(False)
        self.slice_btn.blockSignals(False)
        self.slice_elev_edit.clear()
        self._log("Reset to original view.\n")

    def reset_session(self) -> None:
        """Unload data and return the viewer to the start screen."""
        if self.embedded_search.is_active:
            self.embedded_search.cancel()
        self._set_search_controls(False)
        self.find_saddle_btn.setEnabled(False)

        self._mode_overlay.hide()
        self._update_mode_label()
        self._clear_result_fields()
        self.file_list.clear()
        if self._tools_tab is not None:
            self._tools_tab.set_plot_active(False)
        self._loaded_file_indices = {}

        bg_files = sorted(self._bg_dir.glob("background_*.png"))
        if bg_files:
            bg_path = random.choice(bg_files)
            self._placeholder.setStyleSheet(
                f"QFrame#placeholder {{ "
                f"  border-image: url({bg_path.as_posix()}) 0 0 0 0 stretch stretch; "
                f"  border: 1px solid #444; border-radius: 4px; "
                f"}}"
            )

        self.viewer_stack.setCurrentIndex(0)

    def _on_restart(self) -> None:
        reply = QMessageBox.question(
            self,
            "Restart",
            "Are you sure you want to restart? All loaded data, results, "
            "and overlays will be cleared.",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Ok:
            return
        self.reset_session()
        self._log("Session restarted.\n")

    def _on_exag_changed(self, value: int) -> None:
        factor = value / 10.0
        self.exag_value_label.setText(f"{factor:.1f}x")
        self.embedded_search.set_z_exaggeration(factor)
        self._slider_save_timer.start()

    def _on_slice_toggled(self, checked: bool) -> None:
        if not self.embedded_search.is_active:
            return
        if checked:
            self._apply_slice()
        else:
            self.embedded_search.set_elevation_slice(None)

    def _on_slice_value_changed(self) -> None:
        if self.slice_btn.isChecked() and self.embedded_search.is_active:
            self._apply_slice()

    def _on_slice_direction_clicked(self) -> None:
        if self.slice_dir_btn.text().endswith("Above"):
            self.slice_dir_btn.setText("⬇ Below")
        else:
            self.slice_dir_btn.setText("⬆ Above")
        if self.slice_btn.isChecked() and self.embedded_search.is_active:
            self._apply_slice()

    def _apply_slice(self) -> None:
        text = self.slice_elev_edit.text().strip()
        try:
            elev = float(text)
        except ValueError:
            return
        show_above = self.slice_dir_btn.text().endswith("Above")
        self.embedded_search.set_elevation_slice(elev, show_above=show_above)

    def _on_slice_keep(self) -> None:
        if not self.slice_btn.isChecked():
            self._apply_slice()
        if self.embedded_search.keep_elevation_slice():
            self.slice_btn.blockSignals(True)
            self.slice_btn.setChecked(False)
            self.slice_btn.blockSignals(False)
            self.slice_elev_edit.clear()
            self._update_undo_redo_btns()
            self._log("Slice applied permanently.\n")

    def _on_stretch_preview(self, value: int) -> None:
        self.stretch_value_label.setText(f"{value / 10.0:.1f}x")

    def _on_stretch_released(self) -> None:
        stretch = self.stretch_slider.value() / 10.0
        if self.embedded_search.is_active:
            self.embedded_search.set_color_stretch(stretch)
        self._slider_save_timer.start()

    # --- Search callbacks ---

    def _on_search_status(self, msg: str) -> None:
        if msg.startswith("Selected:") and self._peak_select_mode:
            es = self.embedded_search
            latlon = (es._selected_lat, es._selected_lon)
            if self._manual_peak_a is None:
                self._manual_peak_a = latlon
                self._log("Peak A set. Now click Peak B.\n")
                return
            elif self._manual_peak_b is None:
                self._manual_peak_b = latlon
                self._log("Peak B set. Finding saddle...\n")
                self._on_find_saddle()
                return
        elif msg.startswith("Selected:") and self._measure_mode:
            es = self.embedded_search
            latlonz = (es._selected_lat, es._selected_lon, es._selected_z)
            if self._measure_a is None:
                self._measure_a = latlonz
                self._log("Point A set. Now click Point B.\n")
                return
            elif self._measure_b is None:
                self._measure_b = latlonz
                self._log("Point B set. Measuring...\n")
                self._run_measure()
                return
        elif msg.startswith("Selected:"):
            self._last_select_type = "Manual"
        self._log(msg + "\n")

    def _on_search_result(self, pick: PickResult) -> None:
        result = QueryResult(
            elevation_m=pick.z,
            elevation_ft=pick.z * M2FT,
            location_local=(pick.x_local, pick.y_local),
            location_deg=(pick.lat, pick.lon),
            query_type=QueryType.SEARCH,
            classification=pick.classification,
        )
        self._display_result(result)
        self._mark_project_dirty()

    def _on_show_results_on_plot(self, results: list[dict]) -> None:
        """Show or clear result markers on the 3D plot."""
        if not self.embedded_search.is_active:
            return
        if results:
            self.embedded_search.show_result_markers(results)
        else:
            self.embedded_search.clear_result_markers()

    # --- Results ---

    def _log(self, msg: str) -> None:
        """Append a message to the info terminal."""
        self.results_text.append(msg)

    def _clear_result_fields(self) -> None:
        self.result_class_edit.clear()
        self.result_elev_edit.clear()
        self.result_lat_edit.clear()
        self.result_lon_edit.clear()
        self.result_units_edit.clear()
        self.result_crs_edit.clear()
        self.result_type_edit.clear()
        self._last_result_string = ""

    def _display_result(self, result: object) -> None:
        if result is None:
            self._log("No result (point not in data or cancelled)")
            return

        self._last_result = result

        # Populate result fields
        if result.classification is not None:
            cls_name = ASPRS_CLASSIFICATION_NAMES.get(result.classification, f"Class {result.classification}")
            cls_display = f"{cls_name} ({result.classification})"
        else:
            cls_display = "N/A"
        self.result_class_edit.setText(cls_display)

        unit_label, unit_scale = self.display_unit_combo.currentData()
        elev_display = f"{result.elevation_m * unit_scale:,.2f}"
        self.result_elev_edit.setText(elev_display)
        self.result_lat_edit.setText(f"{result.location_deg[0]:.6f}")
        self.result_lon_edit.setText(f"{result.location_deg[1]:.6f}")

        # Second row
        select_type = self._last_select_type or "Manual"
        self.result_units_edit.setText(unit_label)
        self.result_crs_edit.setText(self._last_crs_name)
        self.result_type_edit.setText(select_type)

        # Build formatted result string for Save to Notes
        self._last_result_string = (
            f"Result ({select_type}): {elev_display} {unit_label}, "
            f"{result.location_deg[0]:.6f},{result.location_deg[1]:.6f}, "
            f"Classification: {cls_display}, CRS: {self._last_crs_name}"
        )
        # Log to terminal (always both units)
        self._log(
            f"[{result.query_type.value.upper()}] "
            f"{result.elevation_ft:,.2f} ft  ({result.elevation_m:,.2f} m)  "
            f"at ({result.location_deg[0]:.6f}, {result.location_deg[1]:.6f})"
        )
        if self._tools_tab is not None:
            self._tools_tab.add_result(
                elevation_m=result.elevation_m,
                lat=result.location_deg[0],
                lon=result.location_deg[1],
                classification=result.classification,
                select_type=select_type,
                unit_label=unit_label,
                unit_scale=unit_scale,
            )
