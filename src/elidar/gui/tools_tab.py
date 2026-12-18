"""Tools tab: results table, prominence calculator, and export."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QColor, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from elidar.core.types import ASPRS_CLASSIFICATION_NAMES
from elidar.gui.fonts import monospace_font

logger = logging.getLogger(__name__)

RESULT_COLORS = [
    "red", "lime", "cyan", "magenta", "yellow", "orange", "white", "pink",
]


def _color_icon(color_name: str, size: int = 12) -> QIcon:
    """Create a small square icon filled with the given color."""
    pm = QPixmap(size, size)
    pm.fill(QColor(color_name))
    return QIcon(pm)


class _DesignationWidget(QWidget):
    """Compact widget with ▲ Peak and ▼ Saddle radio buttons for one row."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(2)
        self.peak_rb = QRadioButton("▲")
        self.peak_rb.setToolTip("Designate as canonical peak")
        self.peak_rb.setAutoExclusive(False)
        self.saddle_rb = QRadioButton("▼")
        self.saddle_rb.setToolTip("Designate as canonical saddle")
        self.saddle_rb.setAutoExclusive(False)
        lay.addWidget(self.peak_rb)
        lay.addWidget(self.saddle_rb)


class ToolsTab(QWidget):
    """Tools tab with results table, auto-prominence, and export."""

    def __init__(self) -> None:
        super().__init__()
        self._unit_label: str = "ft"
        self._unit_scale: float = 1.0
        self._default_save_dir: str = os.path.expanduser("~")
        self._results: list[dict] = []
        self._peak_idx: int | None = None
        self._saddle_idx: int | None = None
        self._designation_widgets: list[_DesignationWidget] = []
        self._color_combos: list[QComboBox] = []
        self._project_dirty_cb: callable | None = None
        self._show_on_plot_cb: callable | None = None
        self._result_markers_shown: bool = False
        self._shown_rows: list[int] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._project_banner = QLabel("Current Project: None")
        self._project_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._project_banner.setFixedHeight(18)
        self._project_banner.setStyleSheet(
            "background-color: #2a4a6b; color: #7a9ab0; font-weight: bold;"
            "padding: 0px 4px; font-size: 11px;"
        )
        outer.addWidget(self._project_banner)

        layout = QVBoxLayout()
        outer.addLayout(layout)

        # --- Metadata fields ---
        meta_group = QGroupBox("Peak Metadata")
        meta_form = QFormLayout(meta_group)
        meta_form.setContentsMargins(4, 4, 4, 4)
        meta_form.setSpacing(4)

        self.peak_name_edit = QLineEdit()
        self.peak_name_edit.setPlaceholderText("(defaults to elevation)")
        self.peak_name_edit.textChanged.connect(self._on_meta_changed)
        meta_form.addRow("Peak Name:", self.peak_name_edit)

        self.loj_id_edit = QLineEdit()
        self.loj_id_edit.setPlaceholderText("<LoJ_ID>")
        self.loj_id_edit.textChanged.connect(self._on_meta_changed)
        meta_form.addRow("LoJ ID:", self.loj_id_edit)

        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("<Source>")
        self.source_edit.textChanged.connect(self._on_meta_changed)
        meta_form.addRow("Source:", self.source_edit)

        layout.addWidget(meta_group)

        # --- Results table ---
        self.results_table = QTableWidget(0, 8)
        self.results_table.setHorizontalHeaderLabels(
            ["★", "Type", "Elevation", "Lat", "Lon", "Class", "Color", "Note"]
        )
        header = self.results_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        header.resizeSection(1, 65)
        header.resizeSection(2, 95)
        header.resizeSection(3, 85)
        header.resizeSection(4, 95)
        header.resizeSection(5, 70)
        self.results_table.verticalHeader().setDefaultSectionSize(28)
        self.results_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.results_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.results_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.results_table.viewport().installEventFilter(self)
        self.results_table.currentCellChanged.connect(self._on_row_changed)
        layout.addWidget(self.results_table, stretch=1)

        action_row = QHBoxLayout()
        self.show_on_plot_btn = QPushButton("Show On Plot")
        self.show_on_plot_btn.setStyleSheet("background-color: #2a5a2a; color: white;")
        self.show_on_plot_btn.clicked.connect(self._on_show_on_plot)
        self.show_on_plot_btn.setEnabled(False)
        action_row.addWidget(self.show_on_plot_btn, stretch=1)

        self.clear_from_plot_btn = QPushButton("Clear From Plot")
        self.clear_from_plot_btn.setStyleSheet("color: #e06060;")
        self.clear_from_plot_btn.clicked.connect(self._on_clear_from_plot)
        self.clear_from_plot_btn.setEnabled(False)
        action_row.addWidget(self.clear_from_plot_btn, stretch=1)

        self.export_csv_btn = QPushButton("Export All CSV")
        self.export_csv_btn.clicked.connect(self._on_export_csv)
        action_row.addWidget(self.export_csv_btn, stretch=1)

        layout.addLayout(action_row)

        self._row_edit_group = QGroupBox("Row Edit")
        self._row_edit_group.setEnabled(False)
        row_edit_lay = QHBoxLayout(self._row_edit_group)
        row_edit_lay.setContentsMargins(4, 2, 4, 2)

        row_edit_lay.addWidget(QLabel("Type:"))
        self._row_type_combo = QComboBox()
        self._row_type_combo.addItems(["Peak", "Saddle", "Manual"])
        self._row_type_combo.setFixedWidth(80)
        self._row_type_combo.currentTextChanged.connect(self._on_row_type_changed)
        row_edit_lay.addWidget(self._row_type_combo)

        row_edit_lay.addWidget(QLabel("Note:"))
        self._row_note_edit = QLineEdit()
        self._row_note_edit.setPlaceholderText("Select a row")
        self._row_note_edit.textChanged.connect(self._on_row_note_changed)
        row_edit_lay.addWidget(self._row_note_edit)

        delete_row_btn = QPushButton("Delete")
        delete_row_btn.clicked.connect(self._on_delete_row)
        row_edit_lay.addWidget(delete_row_btn)

        clear_results_btn = QPushButton("Clear All")
        clear_results_btn.clicked.connect(self._on_clear_results)
        row_edit_lay.addWidget(clear_results_btn)
        layout.addWidget(self._row_edit_group)

        self._row_notes: list[str] = []

        # --- Add Custom Result ---
        custom_group = QGroupBox("Add Custom Result")
        custom_lay = QHBoxLayout(custom_group)
        custom_lay.setContentsMargins(4, 2, 4, 2)

        no_buttons = QDoubleSpinBox.ButtonSymbols.NoButtons

        custom_lay.addWidget(QLabel("Lat:"))
        self._custom_lat = QDoubleSpinBox()
        self._custom_lat.setRange(-90.0, 90.0)
        self._custom_lat.setDecimals(6)
        self._custom_lat.setValue(0.0)
        self._custom_lat.setButtonSymbols(no_buttons)
        custom_lay.addWidget(self._custom_lat)

        custom_lay.addWidget(QLabel("Lon:"))
        self._custom_lon = QDoubleSpinBox()
        self._custom_lon.setRange(-180.0, 180.0)
        self._custom_lon.setDecimals(6)
        self._custom_lon.setValue(0.0)
        self._custom_lon.setButtonSymbols(no_buttons)
        custom_lay.addWidget(self._custom_lon)

        custom_lay.addWidget(QLabel("Elev:"))
        self._custom_elev = QDoubleSpinBox()
        self._custom_elev.setRange(-2000.0, 50000.0)
        self._custom_elev.setDecimals(2)
        self._custom_elev.setValue(0.0)
        self._custom_elev.setButtonSymbols(no_buttons)
        custom_lay.addWidget(self._custom_elev)

        custom_add_btn = QPushButton("Add")
        custom_add_btn.clicked.connect(self._on_add_custom)
        custom_lay.addWidget(custom_add_btn)

        layout.addWidget(custom_group)

        # --- Notes ---
        notes_group = QGroupBox("Notes")
        notes_layout = QVBoxLayout(notes_group)

        self.notes_edit = QTextEdit()
        self.notes_edit.setMaximumHeight(55)
        self.notes_edit.setPlaceholderText("Free-form notes (included in export)")
        self.notes_edit.textChanged.connect(self._on_meta_changed)
        notes_layout.addWidget(self.notes_edit)

        layout.addWidget(notes_group)

        # --- Prominence ---
        prom_row = QHBoxLayout()
        prom_label = QLabel("Prominence:")
        prom_label.setStyleSheet("font-weight: bold;")
        prom_row.addWidget(prom_label)
        self.prom_value_label = QLabel("—")
        self.prom_value_label.setStyleSheet("font-weight: bold; font-size: 13px;")
        prom_row.addWidget(self.prom_value_label)
        prom_row.addStretch()
        layout.addLayout(prom_row)

        # --- Export preview ---
        export_row = QHBoxLayout()
        self.export_preview = QLineEdit()
        self.export_preview.setReadOnly(True)
        self.export_preview.setPlaceholderText(
            "Designate a ▲ Peak and ▼ Saddle to generate export string"
        )
        self.export_preview.setFont(monospace_font(11))
        export_row.addWidget(self.export_preview)

        self.copy_export_btn = QPushButton("Copy")
        self.copy_export_btn.ensurePolished()
        # At least the label width: larger platform fonts (macOS) clip at 50px.
        self.copy_export_btn.setFixedWidth(max(50, self.copy_export_btn.sizeHint().width()))
        self.copy_export_btn.setEnabled(False)
        self.copy_export_btn.clicked.connect(self._on_copy_export)
        export_row.addWidget(self.copy_export_btn)

        layout.addLayout(export_row)

    def eventFilter(self, obj: object, event: QEvent) -> bool:
        if obj is self.results_table.viewport() and event.type() == QEvent.Type.MouseButtonPress:
            index = self.results_table.indexAt(event.pos())
            if not index.isValid():
                self.results_table.clearSelection()
                self.results_table.setCurrentCell(-1, -1)
        return super().eventFilter(obj, event)

    def set_plot_active(self, active: bool) -> None:
        """Enable or disable plot-dependent buttons."""
        self.show_on_plot_btn.setEnabled(active)
        self.clear_from_plot_btn.setEnabled(active)

    # --- Public API ---

    def add_result(
        self,
        elevation_m: float,
        lat: float,
        lon: float,
        classification: int | None,
        select_type: str,
        unit_label: str,
        unit_scale: float,
    ) -> None:
        """Append a result row to the table.

        :param elevation_m: Elevation in meters.
        :param lat: Latitude in degrees.
        :param lon: Longitude in degrees.
        :param classification: ASPRS classification code, or ``None``.
        :param select_type: "Peak", "Saddle", or "Manual".
        :param unit_label: Display unit label.
        :param unit_scale: Multiply meters by this for display elevation.
        """
        elev_display = elevation_m * unit_scale
        cls_name = ""
        if classification is not None:
            cls_name = ASPRS_CLASSIFICATION_NAMES.get(
                classification, f"Class {classification}"
            )

        result = {
            "elevation_m": elevation_m,
            "elevation_display": elev_display,
            "lat": lat,
            "lon": lon,
            "classification": classification,
            "cls_name": cls_name,
            "type": select_type,
            "unit_label": unit_label,
            "unit_scale": unit_scale,
        }
        self._results.append(result)

        row = self.results_table.rowCount()
        self.results_table.insertRow(row)

        # Designation widget
        dw = _DesignationWidget()
        dw.peak_rb.toggled.connect(lambda checked, r=row: self._on_peak_toggled(r, checked))
        dw.saddle_rb.toggled.connect(lambda checked, r=row: self._on_saddle_toggled(r, checked))
        self._designation_widgets.append(dw)
        self.results_table.setCellWidget(row, 0, dw)

        # Type (read-only display, edited via combo below table)
        type_item = QTableWidgetItem(select_type)
        type_item.setFlags(type_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.results_table.setItem(row, 1, type_item)

        # Elevation
        elev_item = QTableWidgetItem(f"{elev_display:,.2f}")
        elev_item.setFlags(elev_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.results_table.setItem(row, 2, elev_item)

        # Lat
        lat_item = QTableWidgetItem(f"{lat:.6f}")
        lat_item.setFlags(lat_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.results_table.setItem(row, 3, lat_item)

        # Lon
        lon_item = QTableWidgetItem(f"{lon:.6f}")
        lon_item.setFlags(lon_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.results_table.setItem(row, 4, lon_item)

        # Classification
        cls_item = QTableWidgetItem(cls_name)
        cls_item.setFlags(cls_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.results_table.setItem(row, 5, cls_item)

        # Color selector
        default_color = RESULT_COLORS[row % len(RESULT_COLORS)]
        result["marker_color"] = default_color
        color_combo = QComboBox()
        for c in RESULT_COLORS:
            color_combo.addItem(_color_icon(c), "", c)
        color_combo.setCurrentIndex(RESULT_COLORS.index(default_color))
        color_combo.currentIndexChanged.connect(
            lambda _, r=row: self._on_result_color_changed(r)
        )
        self._color_combos.append(color_combo)
        self.results_table.setCellWidget(row, 6, color_combo)

        # Note (read-only display, edited via field below table)
        note_item = QTableWidgetItem("")
        note_item.setFlags(note_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.results_table.setItem(row, 7, note_item)

        self._row_notes.append("")

        # Auto-assign designation if type matches and none assigned yet
        if select_type == "Peak" and self._peak_idx is None:
            dw.peak_rb.setChecked(True)
        elif select_type == "Saddle" and self._saddle_idx is None:
            dw.saddle_rb.setChecked(True)

        self._notify_dirty()

    def set_display_unit(self, unit_label: str, unit_scale: float) -> None:
        """Update display units and refresh elevation column.

        :param unit_label: Short unit string.
        :param unit_scale: Multiply meters by this to get the display unit.
        """
        self._unit_label = unit_label
        self._unit_scale = unit_scale
        for i, result in enumerate(self._results):
            result["unit_label"] = unit_label
            result["unit_scale"] = unit_scale
            result["elevation_display"] = result["elevation_m"] * unit_scale
            item = self.results_table.item(i, 2)
            if item:
                item.setText(f"{result['elevation_display']:,.2f}")
        self._update_prominence()
        self._update_export_string()


    def _on_add_custom(self) -> None:
        """Add a manually entered custom result row."""
        lat = self._custom_lat.value()
        lon = self._custom_lon.value()
        elev_display = self._custom_elev.value()
        elev_m = elev_display / self._unit_scale if self._unit_scale else elev_display
        self.add_result(
            elevation_m=elev_m,
            lat=lat,
            lon=lon,
            classification=None,
            select_type="Custom",
            unit_label=self._unit_label,
            unit_scale=self._unit_scale,
        )

    def _on_row_changed(self, current_row: int, _col: int, _prev_row: int, _prev_col: int) -> None:
        if 0 <= current_row < len(self._results):
            self._row_edit_group.setEnabled(True)
            is_custom = self._results[current_row]["type"] == "Custom"

            self._row_type_combo.blockSignals(True)
            self._row_type_combo.setCurrentText(self._results[current_row]["type"])
            self._row_type_combo.setEnabled(not is_custom)
            self._row_type_combo.blockSignals(False)

            self._row_note_edit.blockSignals(True)
            self._row_note_edit.setText(self._row_notes[current_row])
            self._row_note_edit.blockSignals(False)
        else:
            self._row_edit_group.setEnabled(False)

            self._row_type_combo.blockSignals(True)
            self._row_type_combo.setCurrentIndex(0)
            self._row_type_combo.setEnabled(True)
            self._row_type_combo.blockSignals(False)

            self._row_note_edit.blockSignals(True)
            self._row_note_edit.clear()
            self._row_note_edit.blockSignals(False)

    def _on_row_type_changed(self, text: str) -> None:
        row = self.results_table.currentRow()
        if 0 <= row < len(self._results):
            self._on_type_changed(row, text)

    def _on_row_note_changed(self, text: str) -> None:
        row = self.results_table.currentRow()
        if 0 <= row < len(self._row_notes):
            self._row_notes[row] = text
            item = self.results_table.item(row, 7)
            if item:
                item.setText(text)
            self._notify_dirty()

    def _on_delete_row(self) -> None:
        row = self.results_table.currentRow()
        if row < 0 or row >= len(self._results):
            return
        self._results.pop(row)
        self._designation_widgets.pop(row)
        self._color_combos.pop(row)
        self._row_notes.pop(row)
        self.results_table.removeRow(row)

        # Fix up designation indices after removal
        if self._peak_idx is not None:
            if self._peak_idx == row:
                self._peak_idx = None
            elif self._peak_idx > row:
                self._peak_idx -= 1
        if self._saddle_idx is not None:
            if self._saddle_idx == row:
                self._saddle_idx = None
            elif self._saddle_idx > row:
                self._saddle_idx -= 1

        # Rebind designation lambdas to correct row indices
        for i, dw in enumerate(self._designation_widgets):
            dw.peak_rb.disconnect()
            dw.saddle_rb.disconnect()
            dw.peak_rb.toggled.connect(lambda checked, r=i: self._on_peak_toggled(r, checked))
            dw.saddle_rb.toggled.connect(lambda checked, r=i: self._on_saddle_toggled(r, checked))

        self._update_prominence()
        self._update_export_string()
        self._notify_dirty()

    def _on_clear_results(self) -> None:
        if not self._results:
            return
        reply = QMessageBox.question(
            self,
            "Clear Results",
            "Are you sure you want to clear all results?",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Ok:
            self.clear_results()

    def clear_results(self) -> None:
        """Remove all results from the table."""
        self._results.clear()
        self._designation_widgets.clear()
        self._color_combos.clear()
        self._row_notes.clear()
        self._peak_idx = None
        self._saddle_idx = None
        self.results_table.setRowCount(0)
        self._row_edit_group.setEnabled(False)
        self._row_type_combo.blockSignals(True)
        self._row_type_combo.setCurrentIndex(0)
        self._row_type_combo.blockSignals(False)
        self._row_note_edit.blockSignals(True)
        self._row_note_edit.clear()
        self._row_note_edit.blockSignals(False)
        self._update_prominence()
        self._update_export_string()

    # --- Designation handlers ---

    def _on_peak_toggled(self, row: int, checked: bool) -> None:
        if checked:
            if self._peak_idx is not None and self._peak_idx != row:
                old_dw = self._designation_widgets[self._peak_idx]
                old_dw.peak_rb.blockSignals(True)
                old_dw.peak_rb.setChecked(False)
                old_dw.peak_rb.blockSignals(False)
            self._peak_idx = row
        else:
            if self._peak_idx == row:
                self._peak_idx = None
        self._update_prominence()
        self._update_export_string()
        self._notify_dirty()

    def _on_saddle_toggled(self, row: int, checked: bool) -> None:
        if checked:
            if self._saddle_idx is not None and self._saddle_idx != row:
                old_dw = self._designation_widgets[self._saddle_idx]
                old_dw.saddle_rb.blockSignals(True)
                old_dw.saddle_rb.setChecked(False)
                old_dw.saddle_rb.blockSignals(False)
            self._saddle_idx = row
        else:
            if self._saddle_idx == row:
                self._saddle_idx = None
        self._update_prominence()
        self._update_export_string()
        self._notify_dirty()

    def _on_type_changed(self, row: int, new_type: str) -> None:
        if row < len(self._results):
            self._results[row]["type"] = new_type
            item = self.results_table.item(row, 1)
            if item:
                item.setText(new_type)
        dw = self._designation_widgets[row]
        if new_type == "Peak" and self._peak_idx is None:
            dw.peak_rb.setChecked(True)
        elif new_type == "Saddle" and self._saddle_idx is None:
            dw.saddle_rb.setChecked(True)

    # --- Prominence ---

    def _short_unit(self) -> str:
        label = self._unit_label.lower()
        if "survey" in label:
            return "ft-us"
        if "ft" in label or "feet" in label or "foot" in label:
            return "ft"
        return "m"

    def _update_prominence(self) -> None:
        if self._peak_idx is not None and self._saddle_idx is not None:
            peak = self._results[self._peak_idx]
            saddle = self._results[self._saddle_idx]
            prom = peak["elevation_display"] - saddle["elevation_display"]
            short = self._short_unit()
            self.prom_value_label.setText(f"{prom:,.2f} {short}")
        else:
            self.prom_value_label.setText("—")

    # --- Export ---

    def _on_meta_changed(self) -> None:
        self._update_export_string()
        self._notify_dirty()

    def _update_export_string(self) -> None:
        if self._peak_idx is None or self._saddle_idx is None:
            self.export_preview.clear()
            self.copy_export_btn.setEnabled(False)
            return

        peak = self._results[self._peak_idx]
        saddle = self._results[self._saddle_idx]

        peak_name = self.peak_name_edit.text().strip()
        if not peak_name:
            peak_name = str(round(peak["elevation_display"]))

        loj_id = self.loj_id_edit.text().strip() or "<LoJ_ID>"
        source = self.source_edit.text().strip() or "<Source>"

        notes = self.notes_edit.toPlainText().strip().replace("\n", " ")

        export = (
            f"{peak_name}|{loj_id}"
            f"|{peak['lat']:.6f}|{peak['lon']:.6f}"
            f"|{peak['elevation_display']:,.2f}"
            f"|{saddle['lat']:.6f}|{saddle['lon']:.6f}"
            f"|{saddle['elevation_display']:,.2f}"
            f"|{source}|{notes}"
        )
        self.export_preview.setText(export)
        self.copy_export_btn.setEnabled(True)

    def _on_copy_export(self) -> None:
        text = self.export_preview.text()
        if text:
            QApplication.clipboard().setText(text)

    def _on_export_csv(self) -> None:
        if not self._results:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Results CSV",
            str(Path(self._default_save_dir) / "elidar_results.csv"),
            "CSV Files (*.csv);;All Files (*)",
        )
        if not path:
            return
        header = "Type,Elevation_m,Elevation_display,Lat,Lon,Classification,Note"
        lines = [header]
        for i, r in enumerate(self._results):
            note = self._row_notes[i] if i < len(self._row_notes) else ""
            note = note.replace(",", ";")
            lines.append(
                f"{r['type']},{r['elevation_m']:.6f},{r['elevation_display']:.2f},"
                f"{r['lat']:.6f},{r['lon']:.6f},{r.get('cls_name', '')},{note}"
            )
        Path(path).write_text("\n".join(lines), encoding="utf-8")
        self._flash_button(self.export_csv_btn, "Saved!")

    # --- Show on plot ---

    def set_show_on_plot_callback(self, callback: callable | None) -> None:
        """Set the callback invoked with a list of result dicts to show on the plot."""
        self._show_on_plot_cb = callback

    def _on_result_color_changed(self, row: int) -> None:
        if row < len(self._results) and row < len(self._color_combos):
            self._results[row]["marker_color"] = self._color_combos[row].currentData()
            self._notify_dirty()
            if self._show_on_plot_cb is not None and self._result_markers_shown:
                self._refresh_plot_markers()

    def _build_markers(self, rows: list[int]) -> list[dict]:
        markers = []
        for i in rows:
            if i >= len(self._results):
                continue
            r = self._results[i]
            markers.append({
                "lat": r["lat"],
                "lon": r["lon"],
                "elevation_m": r["elevation_m"],
                "type": r["type"],
                "marker_color": r.get("marker_color", "white"),
                "row": i,
            })
        return markers

    def _refresh_plot_markers(self) -> None:
        if self._show_on_plot_cb is not None and self._shown_rows:
            self._show_on_plot_cb(self._build_markers(self._shown_rows))

    def _on_show_on_plot(self) -> None:
        if self._show_on_plot_cb is None or not self._results:
            return
        selected = self.results_table.currentRow()
        if 0 <= selected < len(self._results):
            rows = [selected]
        else:
            rows = list(range(len(self._results)))
        self._shown_rows = rows
        self._show_on_plot_cb(self._build_markers(rows))
        self._result_markers_shown = True
        self._flash_button(self.show_on_plot_btn, "Shown!")

    def _on_clear_from_plot(self) -> None:
        if self._show_on_plot_cb is not None:
            self._show_on_plot_cb([])
        self._result_markers_shown = False
        self._shown_rows = []
        self._flash_button(self.clear_from_plot_btn, "Cleared!")

    @staticmethod
    def _flash_button(btn: QPushButton, text: str) -> None:
        """Briefly change button text as click feedback."""
        from PyQt6.QtCore import QTimer
        original = btn.text()
        btn.setText(text)
        btn.setEnabled(False)
        QTimer.singleShot(600, lambda: (btn.setText(original), btn.setEnabled(True)))

    # --- Project persistence ---

    def set_project_dirty_callback(self, callback: callable | None) -> None:
        """Set a callback that is invoked whenever results state changes."""
        self._project_dirty_cb = callback

    def _notify_dirty(self) -> None:
        if self._project_dirty_cb is not None:
            self._project_dirty_cb()

    def update_project_banner(self, name: str | None, saved: bool = True) -> None:
        """Refresh the project banner to match the main tab's state."""
        if name is not None:
            dot = "#5a5" if saved else "#da3"
            self._project_banner.setText(
                f'<span style="color:{dot};">●</span> Current Project: {name}'
            )
            self._project_banner.setStyleSheet(
                "background-color: #2a4a6b; color: #c0ddf0; font-weight: bold;"
                "padding: 0px 4px; font-size: 11px;"
            )
        else:
            self._project_banner.setText("Current Project: None")
            self._project_banner.setStyleSheet(
                "background-color: #2a4a6b; color: #7a9ab0; font-weight: bold;"
                "padding: 0px 4px; font-size: 11px;"
            )

    def collect_results_state(self) -> dict:
        """Snapshot the full results state for project persistence."""
        rows = []
        for i, r in enumerate(self._results):
            note = self._row_notes[i] if i < len(self._row_notes) else ""
            rows.append({
                "elevation_m": r["elevation_m"],
                "lat": r["lat"],
                "lon": r["lon"],
                "classification": r.get("classification"),
                "type": r["type"],
                "note": note,
                "marker_color": r.get("marker_color", RESULT_COLORS[i % len(RESULT_COLORS)]),
            })
        return {
            "rows": rows,
            "peak_idx": self._peak_idx,
            "saddle_idx": self._saddle_idx,
            "metadata": {
                "peak_name": self.peak_name_edit.text(),
                "loj_id": self.loj_id_edit.text(),
                "source": self.source_edit.text(),
                "notes": self.notes_edit.toPlainText(),
            },
        }

    def apply_results_state(self, data: dict) -> None:
        """Restore results state from a project dict."""
        self.clear_results()

        metadata = data.get("metadata", {})
        self.peak_name_edit.blockSignals(True)
        self.peak_name_edit.setText(metadata.get("peak_name", ""))
        self.peak_name_edit.blockSignals(False)
        self.loj_id_edit.blockSignals(True)
        self.loj_id_edit.setText(metadata.get("loj_id", ""))
        self.loj_id_edit.blockSignals(False)
        self.source_edit.blockSignals(True)
        self.source_edit.setText(metadata.get("source", ""))
        self.source_edit.blockSignals(False)
        self.notes_edit.blockSignals(True)
        self.notes_edit.setPlainText(metadata.get("notes", ""))
        self.notes_edit.blockSignals(False)

        for row_data in data.get("rows", []):
            self.add_result(
                elevation_m=row_data["elevation_m"],
                lat=row_data["lat"],
                lon=row_data["lon"],
                classification=row_data.get("classification"),
                select_type=row_data.get("type", "Manual"),
                unit_label=self._unit_label,
                unit_scale=self._unit_scale,
            )
            idx = len(self._row_notes) - 1
            if row_data.get("note"):
                self._row_notes[idx] = row_data["note"]
                note_item = self.results_table.item(idx, 7)
                if note_item:
                    note_item.setText(row_data["note"])
            saved_color = row_data.get("marker_color")
            if saved_color and idx < len(self._color_combos):
                ci = self._color_combos[idx].findData(saved_color)
                if ci >= 0:
                    self._color_combos[idx].setCurrentIndex(ci)
                self._results[idx]["marker_color"] = saved_color

        peak_idx = data.get("peak_idx")
        saddle_idx = data.get("saddle_idx")
        if peak_idx is not None and peak_idx < len(self._designation_widgets):
            self._designation_widgets[peak_idx].peak_rb.setChecked(True)
        if saddle_idx is not None and saddle_idx < len(self._designation_widgets):
            self._designation_widgets[saddle_idx].saddle_rb.setChecked(True)
