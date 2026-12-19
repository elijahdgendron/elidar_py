"""Embedded 3D point cloud viewer with point picking, zoom, and saddle analysis."""

from __future__ import annotations

import logging
from dataclasses import dataclass
import numpy as np
import pyvista as pv
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from elidar.core.crs import CrsInfo
from elidar.core.types import ColorScale, DEFAULT_CMAP, DEFAULT_CLASS_CMAPS, PointCloudData, QueryOptions, SURFACE_CLASSES
from elidar.viz.colormaps import get_colormap, stretch_colormap

logger = logging.getLogger(__name__)

CONTROLS_PYVISTA_TERRAIN = "pyvista_terrain"
CONTROLS_PYVISTA_STANDARD = "pyvista_standard"
CONTROLS_GIS = "gis"

DISPLAY_THRESHOLD = 50_000


def _always_on_top(actor: object) -> None:
    """Push actor toward the camera so it renders on top of coincident geometry."""
    actor.SetPickable(False)
    mapper = actor.GetMapper()
    if mapper is not None:
        mapper.SetResolveCoincidentTopologyToPolygonOffset()
        mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(-2, -2)


def _z_bump(base_plot_z: np.ndarray | None) -> float:
    """Small Z offset to push overlay markers above terrain points."""
    if base_plot_z is None or len(base_plot_z) == 0:
        return 1.0
    z_range = float(base_plot_z.max() - base_plot_z.min())
    return max(z_range * 0.01, 0.1)


@dataclass
class PickResult:
    """Result from interactive point selection.

    :param z: Elevation in meters.
    :param x_local: X coordinate (lat after merge).
    :param y_local: Y coordinate (lon after merge).
    :param lat: Latitude in degrees.
    :param lon: Longitude in degrees.
    :param index: Index into the point cloud arrays.
    """

    z: float
    x_local: float
    y_local: float
    lat: float
    lon: float
    index: int
    classification: int | None = None


def _subsample(cloud: PointCloudData, n: int) -> PointCloudData:
    """Randomly subsample a point cloud to at most n points.

    :param cloud: Input point cloud.
    :param n: Maximum number of points to keep.
    :return: Subsampled point cloud.
    """
    if cloud.n_points <= n:
        return cloud
    rng = np.random.default_rng(42)
    indices = rng.choice(cloud.n_points, size=n, replace=False)
    mask = np.zeros(cloud.n_points, dtype=bool)
    mask[indices] = True
    return cloud.subset(mask)


def _world_to_screen(
    renderer: object,
    display_x: np.ndarray,
    display_y: np.ndarray,
    display_z: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Project world coordinates to screen pixel coordinates via the view matrix."""
    cam = renderer.GetActiveCamera()
    view_mat = cam.GetCompositeProjectionTransformMatrix(
        renderer.GetTiledAspectRatio(), 0.0, 1.0,
    )
    m = np.array([
        [view_mat.GetElement(r, c) for c in range(4)]
        for r in range(4)
    ])
    n = len(display_x)
    ones = np.ones(n)
    pts = np.vstack([display_x, display_y, display_z, ones])
    clip = m @ pts
    w = clip[3]
    w[w == 0] = 1e-12
    ndc_x = clip[0] / w
    ndc_y = clip[1] / w
    vp = renderer.GetViewport()
    size = renderer.GetRenderWindow().GetSize()
    sx = (ndc_x + 1.0) * 0.5 * size[0] * (vp[2] - vp[0]) + size[0] * vp[0]
    sy = (ndc_y + 1.0) * 0.5 * size[1] * (vp[3] - vp[1]) + size[1] * vp[1]
    return sx, sy


def _find_picked_index(
    renderer: object,
    click_screen: tuple[float, float],
    display_x: np.ndarray,
    display_y: np.ndarray,
    display_z: np.ndarray,
    visible_mask: np.ndarray | None = None,
) -> int:
    """Find the display-cloud index nearest to the click in screen space.

    :param renderer: The VTK renderer for world-to-display projection.
    :param click_screen: (x, y) pixel position of the click.
    :param display_x: World x array (local meters).
    :param display_y: World y array (local meters).
    :param display_z: World z array (rendered, with unit scaling + exaggeration).
    :param visible_mask: Boolean mask; only visible points are candidates.
    :return: Index into the cloud arrays.
    """
    sx, sy = _world_to_screen(renderer, display_x, display_y, display_z)
    dist = (sx - click_screen[0]) ** 2 + (sy - click_screen[1]) ** 2
    if visible_mask is not None:
        dist = np.where(visible_mask, dist, np.inf)
    return int(np.argmin(dist))


_M_PER_DEG_LAT = 111_320.0


class EmbeddedSearch:
    """Manages the search workflow inside an embedded pyvista plotter.

    Event-driven: the GUI calls ``load()``, then ``zoom()``
    / ``done()`` / ``cancel()`` in response to button clicks or key presses.

    :param plotter: A pyvista plotter (``pyvistaqt.QtInteractor`` or ``pv.Plotter``).
    :param on_status: Callback invoked with a status string on each pick / zoom.
    :param on_result: Callback invoked with the final ``PickResult`` on done.
    """

    def __init__(
        self,
        plotter: pv.Plotter,
        on_status: callable | None = None,
        on_result: callable | None = None,
        on_render: callable | None = None,
    ) -> None:
        self.plotter = plotter
        self.on_status = on_status
        self.on_result = on_result
        self.on_render = on_render

        self._working_cloud: PointCloudData | None = None
        self._display_cloud: PointCloudData | None = None
        self._display_x: np.ndarray | None = None
        self._display_y: np.ndarray | None = None
        self._display_z: np.ndarray | None = None
        self._picked_point: np.ndarray | None = None
        self._pick_idx: int | None = None
        self._selected_lat: float | None = None
        self._selected_lon: float | None = None
        self._selected_z: float | None = None
        self._zoom_radius: float = 0.0
        self._options: QueryOptions | None = None
        self._crs_info: CrsInfo | None = None
        self._is_subsampled: bool = False
        self._center_lat: float = 0.0
        self._center_lon: float = 0.0
        self._m_per_deg_lon: float = 0.0
        self._active: bool = False
        self._max_points: int = DISPLAY_THRESHOLD
        self._display_unit: str = "m"
        self._unit_scale: float = 1.0
        self._z_exaggeration: float = 1.0
        self._color_stretch: float = 1.0
        self._slice_elevation: float | None = None
        self._slice_show_above: bool = True
        self._point_size: int = 10
        self._font_color: str = "white"
        self._base_plot_z: np.ndarray | None = None
        self._polydatas: list[pv.PolyData] = []
        self._class_cmaps: dict[int, ColorScale] = {}
        self._class_actors: dict[int, object] = {}
        self._visible_classes: set[int] | None = None
        self._visible_files: set[int] | None = None
        self._marker_actors: list[object] = []
        self._markers_visible: bool = True
        self._surface_visible: bool = False
        self._surface_actors: list[object] = []
        self._surface_polydatas: list[pv.PolyData] = []
        self._surface_class_actors: dict[int, object] = {}
        self._path_latlons: list[tuple[float, float]] | None = None
        self._peak_a_latlon: tuple[float, float] | None = None
        self._peak_b_latlon: tuple[float, float] | None = None
        self._saved_selection: tuple[float, float, float] | None = None
        self._dist_lines: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
        self._accepted_results: list[PickResult] = []
        self._undo_stack: list[dict] = []
        self._redo_stack: list[dict] = []
        # Configurable colors
        self.marker_color: str = "magenta"
        self.pick_color: str = "red"
        self.peak_color: str = "lime"
        self.path_color: str = "cyan"
        self.dist_color: str = "yellow"
        self._controls: str = CONTROLS_PYVISTA_TERRAIN
        self._pick_tolerance: float = 0.015
        self._last_result_markers: list[dict] = []
        self._polydata: pv.PolyData | None = None

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def is_subsampled(self) -> bool:
        return self._is_subsampled

    @property
    def visible_point_count(self) -> int:
        """Number of visible points in the working cloud."""
        wc = self._working_cloud
        if wc is None:
            return 0
        mask = np.ones(wc.n_points, dtype=bool)
        if self._visible_files is not None and wc.file_id is not None:
            mask &= np.isin(wc.file_id, list(self._visible_files))
        if self._visible_classes is not None and wc.classification is not None:
            mask &= np.isin(wc.classification, list(self._visible_classes))
        return int(mask.sum())

    def set_controls(self, controls: str) -> None:
        """Set the mouse control scheme and apply it immediately if a scene is loaded.

        :param controls: ``"pyvista"`` or ``"gis"``.
        """
        self._controls = controls
        if self._display_cloud is not None:
            self._apply_controls()

    def _apply_controls(self) -> None:
        """Set the VTK interactor style based on the current controls setting."""
        if self._controls == CONTROLS_GIS:
            self.plotter.enable_custom_trackball_style(
                left="pan", middle="dolly", right="rotate",
            )
        elif self._controls == CONTROLS_PYVISTA_STANDARD:
            self.plotter.enable_trackball_style()
        else:
            self.plotter.enable_terrain_style(mouse_wheel_zooms=True)

    def load(
        self,
        cloud: PointCloudData,
        crs_info: CrsInfo,
        options: QueryOptions,
        display_unit: str = "m",
        unit_scale: float = 1.0,
        class_cmaps: dict[int, ColorScale] | None = None,
        visible_classes: set[int] | None = None,
        max_points: int = DISPLAY_THRESHOLD,
    ) -> None:
        """Load a point cloud and render it.

        :param cloud: Cleaned point cloud with lat/lon populated.
        :param crs_info: CRS info for display.
        :param options: Query options.
        :param display_unit: Unit label ("ft", "ftUS", "m").
        :param unit_scale: Meters-to-display-unit factor.
        :param class_cmaps: Per-classification colormap overrides.
        :param visible_classes: Set of classification codes to display. None = all.
        :param max_points: Maximum points per classification to display.
        """
        self._working_cloud = cloud
        self._original_cloud = cloud
        self._options = options
        self._crs_info = crs_info
        # Zoom radius in meters for circular (not elliptical) cropping.
        center_lat = float(np.mean(cloud.lat))
        m_per_deg_lon = _M_PER_DEG_LAT * np.cos(np.radians(center_lat))
        lat_span_m = float(cloud.lat.max() - cloud.lat.min()) * _M_PER_DEG_LAT
        lon_span_m = float(cloud.lon.max() - cloud.lon.min()) * m_per_deg_lon
        data_radius_m = max(lat_span_m, lon_span_m) / 2
        config_radius_m = options.query_radius_deg / 2 * _M_PER_DEG_LAT
        self._zoom_radius_m = min(config_radius_m, data_radius_m)
        self._initial_zoom_radius_m = self._zoom_radius_m
        self._picked_point = None
        self._pick_idx = None
        self._selected_lat = None
        self._selected_lon = None
        self._selected_z = None
        self._path_latlons = None
        self._peak_a_latlon = None
        self._peak_b_latlon = None
        self._dist_lines = []
        self._accepted_results = []
        self._undo_stack = []
        self._redo_stack = []
        self._active = True
        self._max_points = max_points
        self._preserve_camera = False
        self._display_unit = display_unit
        self._unit_scale = unit_scale
        self._class_cmaps = class_cmaps if class_cmaps is not None else {}
        self._visible_classes = visible_classes
        self._render()

    def zoom(self, scale: float | None = None) -> None:
        """Zoom around the currently picked/selected point.

        :param scale: Radius multiplier (0-1). None uses options.zoom_scale.
        """
        if not self._active or self._selected_lat is None:
            return

        if scale is None:
            scale = self._options.zoom_scale
        self._zoom_radius_m *= scale
        clat = self._selected_lat
        clon = self._selected_lon
        # Distance in meters so the crop is a true circle on the ground
        m_per_deg_lon = _M_PER_DEG_LAT * np.cos(np.radians(clat))
        dlat_m = (self._working_cloud.lat - clat) * _M_PER_DEG_LAT
        dlon_m = (self._working_cloud.lon - clon) * m_per_deg_lon
        dist_m = np.sqrt(dlat_m ** 2 + dlon_m ** 2)
        mask = dist_m <= self._zoom_radius_m
        self._working_cloud = self._working_cloud.subset(mask)

        if self._working_cloud.n_points == 0:
            self._emit_status("Zoom resulted in empty cloud")
            self.cancel()
            return

        logger.info(
            "Zoomed: radius=%.1f m, %d points remaining",
            self._zoom_radius_m,
            self._working_cloud.n_points,
        )

        # Clear overlays — indices are stale after zoom resamples
        self._path_latlons = None
        self._peak_a_latlon = None
        self._peak_b_latlon = None
        self._dist_lines = []

        self._preserve_camera = True
        self._render()

    def clear_overlays(self) -> None:
        """Remove all overlay markers, path, and selections. Terrain stays."""
        for a in self._marker_actors:
            self.plotter.remove_actor(a)
        self._marker_actors = []
        self._picked_point = None
        self._pick_idx = None
        self._selected_lat = None
        self._selected_lon = None
        self._selected_z = None
        self._path_latlons = None
        self._peak_a_latlon = None
        self._peak_b_latlon = None
        # Remove named actors
        for name in ("saddle_path", "peak_marker_0", "peak_marker_1"):
            try:
                self.plotter.remove_actor(name)
            except (KeyError, ValueError):
                pass
        for i in range(len(self._dist_lines)):
            for prefix in ("dist_line_", "dist_label_"):
                try:
                    self.plotter.remove_actor(f"{prefix}{i}")
                except (KeyError, ValueError):
                    pass
        self._dist_lines = []
        for i in range(len(self._accepted_results)):
            for prefix in ("accepted_marker_", "accepted_label_"):
                try:
                    self.plotter.remove_actor(f"{prefix}{i}")
                except (KeyError, ValueError):
                    pass
        self._accepted_results = []
        self._undo_stack = []
        self._redo_stack = []
        self.clear_result_markers()
        self.plotter.render()

    def _snapshot(self) -> dict:
        return {
            "path_latlons": self._path_latlons,
            "peak_a": self._peak_a_latlon,
            "peak_b": self._peak_b_latlon,
            "dist_lines": list(self._dist_lines),
            "accepted": list(self._accepted_results),
            "working_cloud": self._working_cloud,
        }

    def _restore_snapshot(self, state: dict) -> None:
        self._path_latlons = state["path_latlons"]
        self._peak_a_latlon = state["peak_a"]
        self._peak_b_latlon = state["peak_b"]
        self._dist_lines = state["dist_lines"]
        self._accepted_results = state["accepted"]
        if "working_cloud" in state:
            self._working_cloud = state["working_cloud"]
        self._preserve_camera = True
        self._render()

    def _push_undo(self) -> None:
        """Snapshot the current overlay state onto the undo stack."""
        self._undo_stack.append(self._snapshot())
        self._redo_stack.clear()

    def undo(self) -> bool:
        """Pop the last overlay state and restore it.

        :return: True if something was undone, False if stack empty.
        """
        if not self._undo_stack:
            return False
        self._redo_stack.append(self._snapshot())
        self._restore_snapshot(self._undo_stack.pop())
        return True

    def redo(self) -> bool:
        """Re-apply the last undone operation.

        :return: True if something was redone, False if stack empty.
        """
        if not self._redo_stack:
            return False
        self._undo_stack.append(self._snapshot())
        self._restore_snapshot(self._redo_stack.pop())
        return True

    @property
    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    def reselect(self) -> None:
        """Restore the last Find Peak / Find Saddle selection."""
        if self._saved_selection is None:
            return
        self._selected_lat, self._selected_lon, self._selected_z = self._saved_selection
        self._restore_selection()

    def find_peak(self) -> None:
        """Select the highest visible point and highlight it."""
        if not self._active or self._display_cloud is None:
            return
        self._push_undo()

        cloud = self._display_cloud

        # Build visible mask
        visible_mask = None
        if self._visible_classes is not None and cloud.classification is not None:
            visible_mask = np.isin(cloud.classification, list(self._visible_classes))
            if not np.any(visible_mask):
                self._emit_status("No visible points to search")
                return

        z = cloud.z.copy()
        if visible_mask is not None:
            z[~visible_mask] = -np.inf
        idx = int(np.argmax(z))

        # Set as the current selection and save for reselect
        self._pick_idx = idx
        self._selected_lat = float(cloud.lat[idx])
        self._selected_lon = float(cloud.lon[idx])
        self._selected_z = float(cloud.z[idx])
        self._saved_selection = (self._selected_lat, self._selected_lon, self._selected_z)

        # Build a fake display-space picked point for consistency
        s = self._unit_scale
        self._picked_point = np.array([
            self._display_x[idx],
            self._display_y[idx],
            cloud.z[idx] * s * self._z_exaggeration,
        ])

        self._show_selection_marker()

        # Emit status
        from elidar.core.types import ASPRS_CLASSIFICATION_NAMES
        cls_name = ""
        if cloud.classification is not None:
            cls_name = ASPRS_CLASSIFICATION_NAMES.get(
                int(cloud.classification[idx]), f"Class {cloud.classification[idx]}"
            )
        z_m = self._selected_z
        if self._display_unit != "m":
            elev_display = f"{z_m * self._unit_scale:.2f} {self._display_unit}"
        else:
            elev_display = f"{z_m:.2f} m"
        self._emit_status(
            f"Peak found: {cls_name}  {self._selected_lat:.6f}, "
            f"{self._selected_lon:.6f}  Elev: {elev_display}"
        )

    def find_saddle(
        self,
        peak_a: tuple[float, float] | None = None,
        peak_b: tuple[float, float] | None = None,
    ) -> None:
        """Find the key col using minimax pathfinding between two peaks.

        Uses Kruskal's Maximum Spanning Tree approach: builds a Delaunay
        graph, sorts edges by minimum endpoint elevation descending, then
        merges components until the two peaks connect. The connecting
        edge's lower endpoint is the key col by definition.

        :param peak_a: (lat, lon) of first peak, or None for auto.
        :param peak_b: (lat, lon) of second peak, or None for auto.
        """
        from scipy.spatial import Delaunay

        if not self._active or self._display_cloud is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._find_saddle_inner(peak_a, peak_b)
        finally:
            QApplication.restoreOverrideCursor()

    def _find_saddle_inner(
        self,
        peak_a: tuple[float, float] | None,
        peak_b: tuple[float, float] | None,
    ) -> None:
        from scipy.spatial import Delaunay

        self._push_undo()

        cloud = self._display_cloud

        # Build visible mask and index mapping
        visible_mask = None
        if self._visible_classes is not None and cloud.classification is not None:
            visible_mask = np.isin(cloud.classification, list(self._visible_classes))
            if not np.any(visible_mask):
                self._emit_status("No visible points for saddle search")
                return

        if visible_mask is not None:
            vis_indices = np.where(visible_mask)[0]
        else:
            vis_indices = np.arange(cloud.n_points)

        n_vis = len(vis_indices)
        if n_vis < 50:
            self._emit_status("Too few points for saddle search (need >= 50)")
            return

        x_m = (cloud.lat[vis_indices] - self._center_lat) * _M_PER_DEG_LAT
        y_m = (cloud.lon[vis_indices] - self._center_lon) * self._m_per_deg_lon
        z_m = cloud.z[vis_indices].astype(np.float64)

        # Delaunay triangulation (needed for both peak detection and pathfinding)
        pts_2d = np.column_stack([x_m, y_m])
        try:
            tri = Delaunay(pts_2d)
        except Exception:
            self._emit_status("Triangulation failed — points may be collinear")
            return

        # Build neighbor adjacency from triangulation
        neighbors: dict[int, set[int]] = {i: set() for i in range(n_vis)}
        for simplex in tri.simplices:
            for i in range(3):
                for j in range(i + 1, 3):
                    neighbors[int(simplex[i])].add(int(simplex[j]))
                    neighbors[int(simplex[j])].add(int(simplex[i]))

        # Determine peaks in the visible subset's local index space
        if peak_a is not None and peak_b is not None:
            # Find nearest visible point to each (lat, lon)
            lat_vis = cloud.lat[vis_indices]
            lon_vis = cloud.lon[vis_indices]
            da = (lat_vis - peak_a[0]) ** 2 + (lon_vis - peak_a[1]) ** 2
            db = (lat_vis - peak_b[0]) ** 2 + (lon_vis - peak_b[1]) ** 2
            a_local = int(np.argmin(da))
            b_local = int(np.argmin(db))
        else:
            # Find local maxima: points higher than all Delaunay neighbors
            local_maxima = []
            for i in range(n_vis):
                if all(z_m[i] >= z_m[nb] for nb in neighbors[i]):
                    local_maxima.append(i)

            # Sort by elevation descending
            local_maxima.sort(key=lambda i: z_m[i], reverse=True)

            if len(local_maxima) >= 2:
                a_local = local_maxima[0]
                # Pick the second-highest local max that's not too close
                extent = max(x_m.max() - x_m.min(), y_m.max() - y_m.min())
                min_sep = 0.1 * extent
                b_local = local_maxima[1]
                for candidate in local_maxima[1:]:
                    d = np.sqrt((x_m[candidate] - x_m[a_local]) ** 2
                                + (y_m[candidate] - y_m[a_local]) ** 2)
                    if d > min_sep:
                        b_local = candidate
                        break
            elif len(local_maxima) == 1:
                a_local = local_maxima[0]
                z_copy = z_m.copy()
                z_copy[a_local] = -np.inf
                b_local = int(np.argmax(z_copy))
            else:
                a_local = int(np.argmax(z_m))
                z_copy = z_m.copy()
                z_copy[a_local] = -np.inf
                b_local = int(np.argmax(z_copy))

        self._emit_status(
            f"Finding saddle between peaks at "
            f"{z_m[a_local]:.1f} m and {z_m[b_local]:.1f} m..."
        )

        # Extract unique edges with min-elevation weights
        edge_set: set[tuple[int, int]] = set()
        edges: list[tuple[float, int, int]] = []
        for simplex in tri.simplices:
            for i in range(3):
                for j in range(i + 1, 3):
                    a_e, b_e = int(simplex[i]), int(simplex[j])
                    key = (min(a_e, b_e), max(a_e, b_e))
                    if key not in edge_set:
                        edge_set.add(key)
                        w = min(z_m[a_e], z_m[b_e])
                        edges.append((w, a_e, b_e))

        # Sort edges by weight descending (highest first)
        edges.sort(reverse=True)

        # Union-Find with MST adjacency tracking
        parent = list(range(n_vis))
        uf_rank = [0] * n_vis
        mst_adj: dict[int, list[int]] = {i: [] for i in range(n_vis)}

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x: int, y: int) -> bool:
            px, py = find(x), find(y)
            if px == py:
                return False
            if uf_rank[px] < uf_rank[py]:
                px, py = py, px
            parent[py] = px
            if uf_rank[px] == uf_rank[py]:
                uf_rank[px] += 1
            mst_adj[x].append(y)
            mst_adj[y].append(x)
            return True

        for w, ea, eb in edges:
            union(ea, eb)
            if find(a_local) == find(b_local):
                break

        if find(a_local) != find(b_local):
            self._emit_status("Could not find a connecting path between peaks")
            return

        # BFS to find the path from peak A to peak B through the MST
        from collections import deque
        visited = {a_local}
        queue = deque([(a_local, [a_local])])
        path_local: list[int] = []
        while queue:
            node, path = queue.popleft()
            if node == b_local:
                path_local = path
                break
            for nb in mst_adj[node]:
                if nb not in visited:
                    visited.add(nb)
                    queue.append((nb, path + [nb]))

        if not path_local:
            self._emit_status("Path tracing failed")
            return

        # The saddle is the lowest point on the path
        path_z = z_m[path_local]
        saddle_path_idx = int(np.argmin(path_z))
        saddle_local = path_local[saddle_path_idx]

        # Map back to display cloud index
        saddle_idx = int(vis_indices[saddle_local])
        path_display_indices = [int(vis_indices[i]) for i in path_local]

        # Set as current selection and save for reselect
        self._pick_idx = saddle_idx
        self._selected_lat = float(cloud.lat[saddle_idx])
        self._selected_lon = float(cloud.lon[saddle_idx])
        self._selected_z = float(cloud.z[saddle_idx])
        self._saved_selection = (self._selected_lat, self._selected_lon, self._selected_z)

        s = self._unit_scale
        self._picked_point = np.array([
            self._display_x[saddle_idx],
            self._display_y[saddle_idx],
            cloud.z[saddle_idx] * s * self._z_exaggeration,
        ])

        self._show_selection_marker()

        # Store lat/lon for path and peaks (index-independent)
        self._peak_a_latlon = (float(cloud.lat[vis_indices[a_local]]), float(cloud.lon[vis_indices[a_local]]))
        self._peak_b_latlon = (float(cloud.lat[vis_indices[b_local]]), float(cloud.lon[vis_indices[b_local]]))
        self._path_latlons = [
            (float(cloud.lat[vis_indices[i]]), float(cloud.lon[vis_indices[i]]))
            for i in path_local
        ]
        self._show_peak_markers_ll()
        self._show_path_ll()

        # Emit result
        if self._display_unit != "m":
            elev = f"{self._selected_z * self._unit_scale:.2f}"
        else:
            elev = f"{self._selected_z:.2f}"

        self._emit_status(
            f"Key col found: {self._selected_lat:.6f}, {self._selected_lon:.6f}  "
            f"Elev: {elev} {self._display_unit}  "
            f"(minimax path between {z_m[a_local]:.1f} m and {z_m[b_local]:.1f} m peaks, "
            f"{len(path_local)} points on path)"
        )

    def _latlon_to_display(self, lat: float, lon: float) -> tuple[float, float, float]:
        """Convert lat/lon to display coordinates with Z from nearest point."""
        cloud = self._display_cloud
        s = self._unit_scale
        dist = (cloud.lat - lat) ** 2 + (cloud.lon - lon) ** 2
        idx = int(np.argmin(dist))
        mx = self._display_x[idx]
        my = self._display_y[idx]
        mz = cloud.z[idx] * s * self._z_exaggeration + _z_bump(self._base_plot_z)
        return mx, my, mz

    def _show_peak_markers_ll(self) -> None:
        """Show upward arrow markers at peak lat/lon positions."""
        if self._peak_a_latlon is None or self._peak_b_latlon is None:
            return
        bump = _z_bump(self._base_plot_z)
        arrow_h = bump * 4
        for idx, latlon in enumerate((self._peak_a_latlon, self._peak_b_latlon)):
            mx, my, mz = self._latlon_to_display(*latlon)
            cone = pv.Cone(
                center=(mx, my, mz + arrow_h * 0.5),
                direction=(0, 0, 1),
                height=arrow_h,
                radius=arrow_h * 0.3,
                resolution=20,
            )
            a = self.plotter.add_mesh(
                cone,
                color=self.peak_color,
                opacity=0.6,
                show_scalar_bar=False,
                name=f"peak_marker_{idx}",
            )
            _always_on_top(a)
            a.SetVisibility(self._markers_visible)
        self.plotter.render()

    def _show_path_ll(self) -> None:
        """Render the minimax path from stored lat/lon positions."""
        if self._path_latlons is None or len(self._path_latlons) < 2:
            return
        pts = np.array([self._latlon_to_display(lat, lon) for lat, lon in self._path_latlons])
        line = pv.PolyData(pts, lines=np.hstack([
            np.full((len(pts) - 1, 1), 2, dtype=int),
            np.arange(len(pts) - 1).reshape(-1, 1),
            np.arange(1, len(pts)).reshape(-1, 1),
        ]).ravel())
        actor = self.plotter.add_mesh(
            line,
            color=self.path_color,
            line_width=5,
            show_scalar_bar=False,
            name="saddle_path",
        )
        _always_on_top(actor)
        actor.SetVisibility(self._markers_visible)
        self.plotter.render()

    def _show_dist_line_ll(self) -> None:
        """Render all distance measurement lines and labels from stored positions."""
        if not self._dist_lines:
            return
        for i, (pt_a, pt_b) in enumerate(self._dist_lines):
            lat_a, lon_a, z_a = pt_a
            lat_b, lon_b, z_b = pt_b
            pa = self._latlon_to_display(lat_a, lon_a)
            pb = self._latlon_to_display(lat_b, lon_b)
            pts = np.array([pa, pb])
            line = pv.PolyData(pts, lines=np.array([2, 0, 1]))
            actor = self.plotter.add_mesh(
                line,
                color=self.dist_color,
                line_width=4,
                show_scalar_bar=False,
                name=f"dist_line_{i}",
            )
            _always_on_top(actor)
            actor.SetVisibility(self._markers_visible)

            dlat_m = (lat_b - lat_a) * _M_PER_DEG_LAT
            m_per_deg_lon = _M_PER_DEG_LAT * np.cos(np.radians((lat_a + lat_b) / 2))
            dlon_m = (lon_b - lon_a) * m_per_deg_lon
            h_dist_m = np.sqrt(dlat_m ** 2 + dlon_m ** 2)
            v_dist_m = abs(z_b - z_a)

            s = self._unit_scale
            h_display = h_dist_m * s
            v_display = v_dist_m * s

            mid = (pts[0] + pts[1]) / 2
            bump = _z_bump(self._base_plot_z)
            mid[2] += bump * 2

            label_pt = pv.PolyData(mid.reshape(1, 3))
            label_pt["labels"] = [f" H: {h_display:.1f}  V: {v_display:.1f}"]
            self.plotter.add_point_labels(
                label_pt,
                "labels",
                font_size=12,
                text_color=self.dist_color,
                bold=True,
                shadow=True,
                shape=None,
                show_points=False,
                name=f"dist_label_{i}",
            )
        self.plotter.render()

    def measure_distance(
        self,
        point_a: tuple[float, float, float],
        point_b: tuple[float, float, float],
    ) -> None:
        """Measure and display horizontal/vertical distance between two points.

        :param point_a: (lat, lon, z_meters) of first point.
        :param point_b: (lat, lon, z_meters) of second point.
        """
        self._push_undo()
        self._dist_lines.append((point_a, point_b))

        lat_a, lon_a, z_a = point_a
        lat_b, lon_b, z_b = point_b

        dlat_m = (lat_b - lat_a) * _M_PER_DEG_LAT
        m_per_deg_lon = _M_PER_DEG_LAT * np.cos(np.radians((lat_a + lat_b) / 2))
        dlon_m = (lon_b - lon_a) * m_per_deg_lon
        h_dist_m = np.sqrt(dlat_m ** 2 + dlon_m ** 2)
        v_dist_m = abs(z_b - z_a)

        s = self._unit_scale
        h_display = h_dist_m * s
        v_display = v_dist_m * s

        logger.info(
            "Distance: H=%.1f %s, V=%.1f %s",
            h_display, self._display_unit, v_display, self._display_unit,
        )
        if self.on_status:
            self.on_status(
                f"Distance: H={h_display:.1f} {self._display_unit}, "
                f"V={v_display:.1f} {self._display_unit}"
            )

        self._show_dist_line_ll()

    def _restore_selection(self) -> None:
        """Re-highlight the persisted selection and saddle overlays after a re-render."""
        if self._selected_lat is None:
            return

        cloud = self._display_cloud
        if cloud is None or cloud.n_points == 0:
            return

        # Find the closest point in the new display cloud
        dist = (
            (cloud.lat - self._selected_lat) ** 2
            + (cloud.lon - self._selected_lon) ** 2
            + (cloud.z - self._selected_z) ** 2
        )
        idx = int(np.argmin(dist))
        self._pick_idx = idx

        s = self._unit_scale
        self._picked_point = np.array([
            self._display_x[idx],
            self._display_y[idx],
            cloud.z[idx] * s * self._z_exaggeration,
        ])

        self._show_selection_marker()

        # Re-draw overlays from stored lat/lon
        self._show_path_ll()
        self._show_peak_markers_ll()
        self._show_dist_line_ll()
        self._show_accepted_labels()

    def _show_selection_marker(self) -> None:
        """Show a marker at the current _selected_lat/lon/z."""
        if self._selected_lat is None:
            return

        # Remove old markers
        for a in self._marker_actors:
            self.plotter.remove_actor(a)
        self._marker_actors = []

        s = self._unit_scale
        mx = (self._selected_lon - self._center_lon) * self._m_per_deg_lon * s
        my = (self._selected_lat - self._center_lat) * _M_PER_DEG_LAT * s
        mz = self._selected_z * s * self._z_exaggeration + _z_bump(self._base_plot_z)

        bump = _z_bump(self._base_plot_z)
        arrow_h = bump * 5
        cone = pv.Cone(
            center=(mx, my, mz + arrow_h * 0.5),
            direction=(0, 0, 1),
            height=arrow_h,
            radius=arrow_h * 0.3,
            resolution=20,
        )
        a2 = self.plotter.add_mesh(
            cone,
            color=self.marker_color,
            opacity=0.6,
            show_scalar_bar=False,
        )
        _always_on_top(a2)
        a2.SetVisibility(self._markers_visible)
        self._marker_actors.append(a2)
        self.plotter.render()

    def done(self) -> PickResult | None:
        """Accept the current selection.

        :return: PickResult, or None if subsampled or no selection.
        """
        if not self._active or self._picked_point is None:
            return None

        if self._is_subsampled:
            self._emit_status("Still subsampled — zooming instead")
            self.zoom()
            return None

        cloud = self._display_cloud
        # Re-lookup from lat/lon in case display cloud was rebuilt
        if self._selected_lat is not None:
            dist = (
                (cloud.lat - self._selected_lat) ** 2
                + (cloud.lon - self._selected_lon) ** 2
            )
            idx = int(np.argmin(dist))
        else:
            idx = self._pick_idx
        cls = int(cloud.classification[idx]) if cloud.classification is not None else None
        result = PickResult(
            z=float(cloud.z[idx]),
            x_local=float(cloud.x[idx]),
            y_local=float(cloud.y[idx]),
            lat=float(cloud.lat[idx]),
            lon=float(cloud.lon[idx]),
            index=idx,
            classification=cls,
        )
        logger.info(
            "Point selected: z=%.4f at lat=%.6f, lon=%.6f",
            result.z, result.lat, result.lon,
        )
        if self.on_result:
            self.on_result(result)

        self._push_undo()
        self._accepted_results.append(result)

        # Clear selection state so _render's _restore_selection is a no-op
        self._selected_lat = None
        self._selected_lon = None
        self._selected_z = None
        self._picked_point = None
        self._pick_idx = None
        self._path_latlons = None
        self._peak_a_latlon = None
        self._peak_b_latlon = None
        self._dist_lines = []
        for a in self._marker_actors:
            try:
                self.plotter.remove_actor(a)
            except (KeyError, ValueError):
                pass
        self._marker_actors = []

        # Re-render the full original cloud with all accepted results labeled
        self._working_cloud = self._original_cloud
        self._zoom_radius_m = self._initial_zoom_radius_m
        self._z_exaggeration = 1.0
        self._render()
        self._show_accepted_labels()

        return result

    def _show_accepted_labels(self) -> None:
        """Draw arrow markers and labels for all accepted results."""
        if not self._accepted_results:
            return

        from elidar.core.types import ASPRS_CLASSIFICATION_NAMES

        s = self._unit_scale
        bump = _z_bump(self._base_plot_z)
        arrow_h = bump * 5

        for i, result in enumerate(self._accepted_results):
            mx = (result.lon - self._center_lon) * self._m_per_deg_lon * s
            my = (result.lat - self._center_lat) * _M_PER_DEG_LAT * s
            mz = result.z * s * self._z_exaggeration + _z_bump(self._base_plot_z)

            cone = pv.Cone(
                center=(mx, my, mz + arrow_h * 0.5),
                direction=(0, 0, 1),
                height=arrow_h,
                radius=arrow_h * 0.3,
                resolution=20,
            )
            a = self.plotter.add_mesh(
                cone,
                color=self.marker_color,
                opacity=0.6,
                show_scalar_bar=False,
                name=f"accepted_marker_{i}",
            )
            _always_on_top(a)
            a.SetVisibility(self._markers_visible)

            if self._display_unit != "m":
                elev_str = f"{result.z * self._unit_scale:.1f} {self._display_unit}"
            else:
                elev_str = f"{result.z:.1f} m"

            cls_name = ""
            if result.classification is not None:
                cls_name = ASPRS_CLASSIFICATION_NAMES.get(
                    result.classification, f"Class {result.classification}",
                )

            label = f" {cls_name}  {elev_str}" if cls_name else f" {elev_str}"
            label_pt = pv.PolyData(np.array([[mx, my, mz + arrow_h]]))
            label_pt["labels"] = [label]
            self.plotter.add_point_labels(
                label_pt,
                "labels",
                font_size=14,
                text_color="magenta",
                bold=True,
                shadow=True,
                shape=None,
                show_points=False,
                name=f"accepted_label_{i}",
            )
        self.plotter.render()

    _RESULT_MARKER_MAX = 100

    def show_result_markers(self, results: list[dict]) -> None:
        """Place colored cone markers with labels for saved results.

        :param results: List of dicts with keys ``lat``, ``lon``,
            ``elevation_m``, ``type``, ``marker_color``, ``row``.
        """
        self.clear_result_markers(forget=False)
        self._last_result_markers = list(results)
        if not results or self._display_cloud is None:
            return

        s = self._unit_scale
        bump = _z_bump(self._base_plot_z)
        arrow_h = bump * 5

        for i, r in enumerate(results[:self._RESULT_MARKER_MAX]):
            mx = (r["lon"] - self._center_lon) * self._m_per_deg_lon * s
            my = (r["lat"] - self._center_lat) * _M_PER_DEG_LAT * s
            mz = r["elevation_m"] * s * self._z_exaggeration + bump

            color = r.get("marker_color", "white")

            # Small sphere at the actual point
            pt = pv.PolyData(np.array([[mx, my, mz]]))
            a_pt = self.plotter.add_points(
                pt, color=color, point_size=12,
                render_points_as_spheres=True,
                name=f"result_marker_{i}",
            )
            _always_on_top(a_pt)

            # Arrow line from label down to the point
            label_z = mz + arrow_h
            line = pv.Line((mx, my, label_z), (mx, my, mz))
            a_line = self.plotter.add_mesh(
                line, color=color, line_width=4,
                name=f"result_arrow_{i}",
            )
            _always_on_top(a_line)

            if self._display_unit != "m":
                elev_str = f"{r['elevation_m'] * s:.1f} {self._display_unit}"
            else:
                elev_str = f"{r['elevation_m']:.1f} m"
            label = f" #{r['row'] + 1} {r['type']}  {elev_str}"
            label_pt = pv.PolyData(np.array([[mx, my, label_z]]))
            label_pt["labels"] = [label]
            a_label = self.plotter.add_point_labels(
                label_pt, "labels", font_size=14,
                text_color=color, bold=True, shadow=True,
                shape=None, show_points=False,
                name=f"result_label_{i}",
                always_visible=True,
            )

        self._result_marker_count = len(results[:self._RESULT_MARKER_MAX])
        self.plotter.render()

    def clear_result_markers(self, forget: bool = True) -> None:
        """Remove all result markers placed by :meth:`show_result_markers`.

        :param forget: If ``True``, also clear the stored markers so they
            are not redrawn after the next render.
        """
        for i in range(getattr(self, "_result_marker_count", 0)):
            for prefix in ("result_marker_", "result_label_", "result_arrow_"):
                for suffix in ("", "-labels", "-points"):
                    name = f"{prefix}{i}{suffix}"
                    if name in self.plotter.actors:
                        self.plotter.remove_actor(name)
        self._result_marker_count = 0
        if forget:
            self._last_result_markers = []
        self.plotter.render()

    def set_max_points(self, max_points: int) -> None:
        """Update the max points per class and re-render.

        :param max_points: Maximum points per classification to display.
        """
        self._max_points = max_points
        if self._active and self._working_cloud is not None:
            self._preserve_camera = True
            self._render()

    def reset_view(self) -> None:
        """Restore the original unzoomed cloud without clearing state."""
        if self._original_cloud is None:
            return
        self._working_cloud = self._original_cloud
        self._picked_point = None
        self._pick_idx = None
        self._selected_lat = None
        self._selected_lon = None
        self._selected_z = None
        self._path_latlons = None
        self._peak_a_latlon = None
        self._peak_b_latlon = None
        self._dist_lines = []
        self._undo_stack = []
        self._redo_stack = []
        for a in self._marker_actors:
            try:
                self.plotter.remove_actor(a)
            except (KeyError, ValueError):
                pass
        self._marker_actors = []
        self._zoom_radius_m = self._initial_zoom_radius_m
        self._z_exaggeration = 1.0
        self._color_stretch = 1.0
        self._slice_elevation = None
        self._slice_show_above = True
        self._render()
        self._show_accepted_labels()

    def cancel(self) -> None:
        """Clear state and blank the viewer."""
        self._active = False
        self._original_cloud = None
        self._working_cloud = None
        self._display_cloud = None
        self._picked_point = None
        self._pick_idx = None
        self._selected_lat = None
        self._selected_lon = None
        self._selected_z = None
        self._path_latlons = None
        self._peak_a_latlon = None
        self._peak_b_latlon = None
        self._dist_lines = []
        self._accepted_results = []
        self._undo_stack = []
        self._redo_stack = []
        self._marker_actors = []
        self._polydata = None
        self._polydatas = []
        self._class_actors = {}
        self._base_plot_z = None
        self._surface_actors = []
        self._surface_polydatas = []
        self._surface_class_actors = {}
        self._zoom_radius_m = self._initial_zoom_radius_m
        self._slice_elevation = None
        self._slice_show_above = True
        self.plotter.clear()
        self.plotter.render()

    def set_z_exaggeration(self, factor: float) -> None:
        """Update the vertical exaggeration factor and re-render in place.

        :param factor: Multiplier for the Z axis (1.0 = no exaggeration).
        """
        self._z_exaggeration = max(factor, 0.01)
        if self._base_plot_z is None:
            return

        new_z = self._base_plot_z * factor
        offset = 0
        for pd in self._polydatas:
            n = pd.n_points
            pts = pd.points.copy()
            pts[:, 2] = new_z[offset:offset + n]
            pd.points = pts
            offset += n

        for spd in self._surface_polydatas:
            pts = spd.points.copy()
            pts[:, 2] = spd["elevation"] * factor
            spd.points = pts

        self._show_selection_marker()
        self._show_peak_markers_ll()
        self._show_path_ll()
        self._show_dist_line_ll()
        self._show_accepted_labels()
        self.plotter.reset_camera()
        self.plotter.render()

    def set_color_stretch(self, stretch: float) -> None:
        """Update color stretch and re-render.

        :param stretch: Values > 1 give more differentiation at high elevations.
        """
        self._color_stretch = stretch
        if self._active and self._working_cloud is not None:
            self._preserve_camera = True
            self._render()

    def set_elevation_slice(
        self, elevation: float | None, show_above: bool = True
    ) -> None:
        """Slice the point cloud at a given elevation.

        :param elevation: Cutoff elevation in display units, or ``None`` to
            clear the slice and show all points.
        :param show_above: If ``True``, keep points above *elevation*;
            if ``False``, keep points below it.
        """
        self._slice_elevation = elevation
        self._slice_show_above = show_above
        if self._active and self._working_cloud is not None:
            self._preserve_camera = True
            self._render()

    def keep_elevation_slice(self) -> bool:
        """Permanently apply the current slice to the working cloud.

        Removes points outside the slice from ``_working_cloud``, clears
        the visual slice, and re-renders with fresh subsampling.

        :return: ``True`` if points were removed, ``False`` if no slice
            was active or the slice had no effect.
        """
        if self._slice_elevation is None or self._working_cloud is None:
            return False
        wc = self._working_cloud
        s = self._unit_scale
        wc_z = wc.z.astype(np.float64) * s
        if self._slice_show_above:
            mask = wc_z >= self._slice_elevation
        else:
            mask = wc_z <= self._slice_elevation
        if mask.all() or not np.any(mask):
            return False
        self._push_undo()
        self._working_cloud = wc.subset(mask)
        self._slice_elevation = None
        self._slice_show_above = True
        self._preserve_camera = True
        self._render()
        return True

    def set_class_visible(self, cls: int, visible: bool) -> None:
        """Toggle visibility of a classification's points.

        :param cls: Classification code.
        :param visible: Whether to show or hide.
        """
        if self._visible_classes is None:
            self._visible_classes = set()
        if visible:
            self._visible_classes.add(cls)
        else:
            self._visible_classes.discard(cls)
        actor = self._class_actors.get(cls)
        if actor is not None:
            if not visible:
                actor.SetVisibility(False)
            elif self._surface_visible:
                actor.SetVisibility(True)
                actor.GetProperty().SetOpacity(0.0)
            else:
                actor.SetVisibility(True)
                actor.GetProperty().SetOpacity(1.0)
        if self._surface_visible:
            for a in self._surface_actors:
                self.plotter.remove_actor(a)
            self._build_surface_mesh()
        self.plotter.render()

    def set_file_visible(self, file_idx: int, visible: bool) -> None:
        """Toggle visibility of a source file's points and re-render.

        :param file_idx: File index (matches order passed to the loader).
        :param visible: Whether to show or hide.
        """
        if self._visible_files is None:
            wc = self._working_cloud
            if wc is not None and wc.file_id is not None:
                self._visible_files = set(int(f) for f in np.unique(wc.file_id))
            else:
                self._visible_files = set()
        if visible:
            self._visible_files.add(file_idx)
        else:
            self._visible_files.discard(file_idx)
        if self._display_cloud is not None:
            self._preserve_camera = True
            self._render()

    def set_pick_tolerance(self, tolerance: float) -> None:
        """Update the point picking tolerance.

        :param tolerance: Fraction of the render window diagonal.
        """
        self._pick_tolerance = tolerance
        if self._display_cloud is not None:
            self.plotter.disable_picking()
            self.plotter.enable_point_picking(
                callback=self._on_pick,
                left_clicking=True,
                picker="point",
                show_point=False,
                color=self.pick_color,
                point_size=15,
                show_message=False,
                tolerance=self._pick_tolerance,
            )
            self._apply_controls()

    def set_point_size(self, size: int) -> None:
        """Update point size for all actors in place.

        :param size: Point size in pixels.
        """
        self._point_size = size
        for actor in self._class_actors.values():
            actor.GetProperty().SetPointSize(size)
        self.plotter.render()

    def set_markers_visible(self, visible: bool) -> None:
        """Toggle visibility of all overlay markers.

        :param visible: Whether markers should be shown.
        """
        self._markers_visible = visible
        for a in self._marker_actors:
            a.SetVisibility(visible)
        named_prefixes = (
            "saddle_path",
            "peak_marker_0", "peak_marker_1",
        )
        for name in named_prefixes:
            if name in self.plotter.actors:
                self.plotter.actors[name].SetVisibility(visible)
        for i in range(len(self._dist_lines)):
            for prefix in ("dist_line_", "dist_label_"):
                key = f"{prefix}{i}"
                if key in self.plotter.actors:
                    self.plotter.actors[key].SetVisibility(visible)
        for i in range(len(self._accepted_results)):
            for prefix in ("accepted_marker_", "accepted_label_"):
                key = f"{prefix}{i}"
                if key in self.plotter.actors:
                    self.plotter.actors[key].SetVisibility(visible)
        if not visible:
            self.clear_result_markers(forget=False)
        elif self._last_result_markers:
            self.show_result_markers(self._last_result_markers)
        self.plotter.render()

    def set_surface_visible(self, visible: bool) -> None:
        """Toggle between point cloud and triangulated surface mesh.

        When the surface is shown, point cloud actors are made fully
        transparent (opacity 0) rather than hidden so they remain
        pickable for elevation selection.

        :param visible: ``True`` shows the surface and hides points;
            ``False`` shows points and hides the surface.
        """
        self._surface_visible = visible
        if visible:
            for a in self._surface_actors:
                self.plotter.remove_actor(a)
            self._build_surface_mesh()
        else:
            for a in self._surface_actors:
                a.SetVisibility(False)
        for cls, a in self._class_actors.items():
            cls_visible = self._visible_classes is None or cls in self._visible_classes
            if not cls_visible:
                a.SetVisibility(False)
            elif visible:
                a.SetVisibility(True)
                a.GetProperty().SetOpacity(0.0)
            else:
                a.SetVisibility(True)
                a.GetProperty().SetOpacity(1.0)
        self.plotter.render()

    def set_background(self, color: str) -> None:
        """Change the background color and adapt text colors.

        :param color: Background color name ("black", "gray", "white").
        """
        self._font_color = "white" if color == "black" else "black"
        self.plotter.set_background(color)
        if self._active and self._working_cloud is not None:
            self._preserve_camera = True
            self._render()

    def set_class_cmaps(self, class_cmaps: dict[int, ColorScale]) -> None:
        """Update colormaps and re-render.

        :param class_cmaps: Per-classification colormap mapping.
        """
        self._class_cmaps = class_cmaps
        if self._active and self._working_cloud is not None:
            self._preserve_camera = True
            self._render()

    def set_display_unit(self, display_unit: str, unit_scale: float) -> None:
        """Switch display unit and re-render.

        :param display_unit: Unit label ("ft", "ftUS", "m").
        :param unit_scale: Meters-to-display-unit factor.
        """
        self._display_unit = display_unit
        self._unit_scale = unit_scale
        if self._active and self._working_cloud is not None:
            self._preserve_camera = True
            self._render()

    def _render(self) -> None:
        """Re-render the current working cloud into the plotter.

        Each classification is subsampled independently (up to
        DISPLAY_THRESHOLD each) so minority classes like Ground are
        always well-represented. Visibility is set per-actor so
        toggling is instant with no re-render.
        """
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._render_inner()
        finally:
            QApplication.restoreOverrideCursor()

    def _build_surface_mesh(self) -> None:
        """Build per-classification triangulated surface meshes.

        Each visible classification gets its own Delaunay triangulation
        and mesh actor with the matching colormap so the surface view
        faithfully mirrors the point cloud coloring.
        """
        from scipy.spatial import Delaunay

        self._surface_actors = []
        self._surface_polydatas = []
        self._surface_class_actors: dict[int, object] = {}

        if self._base_plot_z is not None and len(self._base_plot_z) > 0:
            global_clim = [float(self._base_plot_z.min()), float(self._base_plot_z.max())]
        else:
            global_clim = [0.0, 1.0]

        for i, pd in enumerate(self._polydatas):
            if pd.n_points < 3:
                continue
            cls = self._polydata_classes[i] if i < len(self._polydata_classes) else -1
            if self._visible_classes is not None and cls not in self._visible_classes:
                continue

            pts = pd.points
            try:
                tri = Delaunay(pts[:, :2])
            except Exception:
                logger.debug("Delaunay failed for class %s, skipping", cls)
                continue

            simplices = tri.simplices
            if len(simplices) == 0:
                continue

            n_tri = len(simplices)
            faces = np.empty((n_tri, 4), dtype=np.int64)
            faces[:, 0] = 3
            faces[:, 1:] = simplices

            mesh = pv.PolyData(pts.copy(), faces.ravel())
            mesh["elevation"] = pd["elevation"].copy()
            self._surface_polydatas.append(mesh)

            if cls == -1 and self._options is not None:
                cmap_enum = self._options.colorscale
            else:
                cmap_enum = self._class_cmaps.get(cls, DEFAULT_CMAP)
            cmap = get_colormap(cmap_enum)
            if self._color_stretch != 1.0:
                cmap = stretch_colormap(cmap, self._color_stretch)

            actor = self.plotter.add_mesh(
                mesh,
                scalars="elevation",
                cmap=cmap,
                clim=global_clim,
                show_scalar_bar=False,
                lighting=True,
            )
            actor.SetVisibility(self._surface_visible)
            self._surface_actors.append(actor)
            self._surface_class_actors[cls] = actor

    def _render_inner(self) -> None:
        wc = self._working_cloud

        if self._visible_files is not None and wc.file_id is not None:
            file_mask = np.isin(wc.file_id, list(self._visible_files))
            wc = wc.subset(file_mask)
            if wc.n_points == 0:
                self.plotter.clear()
                return

        s = self._unit_scale
        # Short label for colorbar; full label is in _display_unit for results
        unit = "ft" if "ft" in self._display_unit else "m"

        # Center on surface classes (Ground + Snow/Ice) if available so
        # the view frames the terrain of interest, not the full tile.
        if wc.classification is not None:
            surface_mask = np.isin(wc.classification, list(SURFACE_CLASSES))
            if np.any(surface_mask):
                self._center_lat = float(np.mean(wc.lat[surface_mask]))
                self._center_lon = float(np.mean(wc.lon[surface_mask]))
            else:
                self._center_lat = float(np.mean(wc.lat))
                self._center_lon = float(np.mean(wc.lon))
        else:
            self._center_lat = float(np.mean(wc.lat))
            self._center_lon = float(np.mean(wc.lon))
        self._m_per_deg_lon = _M_PER_DEG_LAT * np.cos(np.radians(self._center_lat))

        self.plotter.disable_picking()
        self.plotter.clear()
        self._polydatas = []
        self._polydata_classes: list[int] = []
        self._class_actors = {}

        has_classes = (
            wc.classification is not None
            and len(self._class_cmaps) > 0
        )

        if has_classes:
            from elidar.core.types import ASPRS_CLASSIFICATION_NAMES

            unique_classes = sorted(int(c) for c in np.unique(wc.classification))

            # Subsample each class independently, then concatenate
            class_clouds: list[tuple[int, PointCloudData]] = []
            any_subsampled = False
            for cls in unique_classes:
                mask = wc.classification == cls
                cls_cloud = wc.subset(mask)
                if cls_cloud.n_points > self._max_points:
                    cls_cloud = _subsample(cls_cloud, self._max_points)
                    any_subsampled = True
                class_clouds.append((cls, cls_cloud))

            self._is_subsampled = any_subsampled

            # Merge into display_cloud for pick-index mapping
            all_arrays = {
                "x": [], "y": [], "z": [], "lat": [], "lon": [], "cls": [],
            }
            for _, cc in class_clouds:
                all_arrays["x"].append(cc.x)
                all_arrays["y"].append(cc.y)
                all_arrays["z"].append(cc.z)
                all_arrays["lat"].append(cc.lat)
                all_arrays["lon"].append(cc.lon)
                all_arrays["cls"].append(cc.classification)

            self._display_cloud = PointCloudData(
                x=np.concatenate(all_arrays["x"]),
                y=np.concatenate(all_arrays["y"]),
                z=np.concatenate(all_arrays["z"]),
                lat=np.concatenate(all_arrays["lat"]),
                lon=np.concatenate(all_arrays["lon"]),
                classification=np.concatenate(all_arrays["cls"]),
            )
            cloud = self._display_cloud

            self._display_x = (cloud.lon - self._center_lon) * self._m_per_deg_lon * s
            self._display_y = (cloud.lat - self._center_lat) * _M_PER_DEG_LAT * s
            self._base_plot_z = cloud.z.astype(np.float64) * s
            plot_z = self._base_plot_z * self._z_exaggeration
            self._display_z = plot_z

            if self._slice_elevation is not None:
                if self._slice_show_above:
                    smask = self._base_plot_z >= self._slice_elevation
                else:
                    smask = self._base_plot_z <= self._slice_elevation
                if np.any(smask):
                    self._display_x = self._display_x[smask]
                    self._display_y = self._display_y[smask]
                    self._base_plot_z = self._base_plot_z[smask]
                    plot_z = plot_z[smask]
                    self._display_z = plot_z
                    cloud = cloud.subset(smask)
                    self._display_cloud = cloud

            if self._visible_classes is not None and cloud.classification is not None:
                vis_mask = np.isin(cloud.classification, list(self._visible_classes))
                vis_z = self._base_plot_z[vis_mask] if np.any(vis_mask) else self._base_plot_z
            else:
                vis_z = self._base_plot_z
            z_min = float(vis_z.min())
            z_max = float(vis_z.max())

            # Determine which surface classes are present for colorbars
            present_surface = sorted(sc for sc in SURFACE_CLASSES if sc in unique_classes)
            # Primary gets title + labels; secondary gets just the gradient
            primary_cls = present_surface[0] if present_surface else unique_classes[0]

            for cls in unique_classes:
                cls_mask = cloud.classification == cls
                if not np.any(cls_mask):
                    continue
                px = self._display_x[cls_mask]
                py = self._display_y[cls_mask]
                pz = plot_z[cls_mask]
                elev = self._base_plot_z[cls_mask]

                cmap_enum = self._class_cmaps.get(cls, DEFAULT_CMAP)
                cmap = get_colormap(cmap_enum)
                if self._color_stretch != 1.0:
                    cmap = stretch_colormap(cmap, self._color_stretch)

                pts = np.column_stack([px, py, pz])
                pd = pv.PolyData(pts)
                pd["elevation"] = elev
                self._polydatas.append(pd)
                self._polydata_classes.append(cls)

                add_kwargs: dict = {
                    "scalars": "elevation",
                    "cmap": cmap,
                    "clim": [z_min, z_max],
                    "point_size": self._point_size,
                    "render_points_as_spheres": True,
                }
                dual = len(present_surface) >= 2
                fc = self._font_color
                if cls == primary_cls:
                    title = f"   Elev ({unit})" if dual else f"Elev ({unit})"
                    add_kwargs["scalar_bar_args"] = {
                        "title": title,
                        "title_font_size": 10,
                        "vertical": True,
                        "n_labels": 0 if dual else 2,
                        "fmt": "%.0f",
                        "label_font_size": 10,
                        "color": fc,
                        "position_x": 0.89 if dual else 0.93,
                        "position_y": 0.05,
                        "width": 0.03,
                        "height": 0.8,
                    }
                elif cls in present_surface:
                    add_kwargs["scalar_bar_args"] = {
                        "title": " ",
                        "title_font_size": 10,
                        "vertical": True,
                        "n_labels": 2,
                        "fmt": "%.0f",
                        "label_font_size": 10,
                        "color": fc,
                        "position_x": 0.93,
                        "position_y": 0.05,
                        "width": 0.03,
                        "height": 0.8,
                    }
                else:
                    add_kwargs["show_scalar_bar"] = False

                actor = self.plotter.add_points(pd, **add_kwargs)
                self._class_actors[cls] = actor

                cls_visible = (
                    self._visible_classes is None or cls in self._visible_classes
                )
                if cls_visible and self._surface_visible:
                    actor.GetProperty().SetOpacity(0.0)
                else:
                    actor.SetVisibility(cls_visible)
        else:
            self._is_subsampled = wc.n_points > self._max_points
            if self._is_subsampled:
                self._display_cloud = _subsample(wc, self._max_points)
            else:
                self._display_cloud = wc

            cloud = self._display_cloud
            self._display_x = (cloud.lon - self._center_lon) * self._m_per_deg_lon * s
            self._display_y = (cloud.lat - self._center_lat) * _M_PER_DEG_LAT * s
            self._base_plot_z = cloud.z.astype(np.float64) * s
            plot_z = self._base_plot_z * self._z_exaggeration
            self._display_z = plot_z

            if self._slice_elevation is not None:
                if self._slice_show_above:
                    smask = self._base_plot_z >= self._slice_elevation
                else:
                    smask = self._base_plot_z <= self._slice_elevation
                if np.any(smask):
                    self._display_x = self._display_x[smask]
                    self._display_y = self._display_y[smask]
                    self._base_plot_z = self._base_plot_z[smask]
                    plot_z = plot_z[smask]
                    self._display_z = plot_z

            cmap = get_colormap(self._options.colorscale)
            if self._color_stretch != 1.0:
                cmap = stretch_colormap(cmap, self._color_stretch)
            pts = np.column_stack([self._display_x, self._display_y, plot_z])
            pd = pv.PolyData(pts)
            pd["elevation"] = self._base_plot_z
            self._polydatas.append(pd)
            self._polydata_classes.append(-1)

            actor = self.plotter.add_points(
                pd,
                scalars="elevation",
                cmap=cmap,
                point_size=self._point_size,
                render_points_as_spheres=True,
                scalar_bar_args={
                    "title": f"Elevation ({unit})",
                    "n_labels": 2,
                    "fmt": "%.0f",
                },
            )
            self._class_actors[-1] = actor
            if self._surface_visible:
                actor.GetProperty().SetOpacity(0.0)

        # Cyan Z-axis on dark backgrounds for visibility
        z_ax_color = "cyan" if self._font_color == "white" else None
        self.plotter.add_axes(
            xlabel="E",
            ylabel="N",
            zlabel="Up",
            line_width=2,
            color=self._font_color,
            z_color=z_ax_color,
        )

        self.plotter.enable_point_picking(
            callback=self._on_pick,
            left_clicking=True,
            picker="point",
            show_point=True,
            color=self.pick_color,
            point_size=15,
            show_message=False,
            tolerance=self._pick_tolerance,
        )
        self._build_surface_mesh()

        # Interactor style AFTER point picking — enable_point_picking
        # can reset the interactor style, so this must come last.
        self._apply_controls()

        if self._preserve_camera:
            # Compare the user's current camera distance to what a re-fit
            # would produce. Keep the tighter of the two so we auto-zoom
            # when the data shrinks a lot but don't zoom OUT if the user
            # was already in close.
            cam = self.plotter.camera
            old_pos = np.array(cam.position)
            old_fp = np.array(cam.focal_point)
            old_up = cam.up
            old_dist = np.linalg.norm(old_pos - old_fp)
            direction = (old_pos - old_fp) / (old_dist + 1e-12)

            self.plotter.reset_camera()
            fit_pos = np.array(self.plotter.camera.position)
            fit_fp = np.array(self.plotter.camera.focal_point)
            fit_dist = np.linalg.norm(fit_pos - fit_fp)

            # Use whichever is closer (tighter view)
            use_dist = min(old_dist, fit_dist)
            cam.focal_point = tuple(fit_fp)
            cam.position = tuple(fit_fp + direction * use_dist)
            cam.up = old_up
            self._preserve_camera = False
        else:
            # Default: frame on surface classes with isometric view
            surface_bounds = []
            for sc in SURFACE_CLASSES:
                actor = self._class_actors.get(sc)
                if actor is not None:
                    surface_bounds.append(actor.GetBounds())
            if surface_bounds:
                merged = [
                    min(b[0] for b in surface_bounds),
                    max(b[1] for b in surface_bounds),
                    min(b[2] for b in surface_bounds),
                    max(b[3] for b in surface_bounds),
                    min(b[4] for b in surface_bounds),
                    max(b[5] for b in surface_bounds),
                ]
                self.plotter.reset_camera(bounds=merged)
            else:
                self.plotter.reset_camera()
            self.plotter.camera_position = "xz"
            self.plotter.camera.elevation = 25
            self.plotter.camera.azimuth = -60
        if self.on_render:
            self.on_render()
        self._restore_selection()
        if self._last_result_markers:
            self.show_result_markers(self._last_result_markers)
        self.plotter.render()

    def _on_pick(self, point: np.ndarray) -> None:
        """Callback when the user clicks a point in the embedded view."""
        if self._display_cloud is None or self._display_cloud.n_points == 0:
            return
        self._picked_point = point

        # Only match against visible classes
        visible_mask = None
        cloud = self._display_cloud
        if self._visible_classes is not None and cloud.classification is not None:
            visible_mask = np.isin(cloud.classification, list(self._visible_classes))
            if not np.any(visible_mask):
                return

        iren = self.plotter.iren.interactor
        click_pos = iren.GetEventPosition()
        renderer = self.plotter.renderer
        self._pick_idx = _find_picked_index(
            renderer, click_pos,
            self._display_x, self._display_y, self._display_z,
            visible_mask=visible_mask,
        )

        # Derive coordinates from the matched point, not VTK's pick
        idx = self._pick_idx
        s = self._unit_scale
        real_lon = float(cloud.lon[idx])
        real_lat = float(cloud.lat[idx])
        z_m = float(cloud.z[idx])

        # Place selection marker at the correct screen-space matched point
        matched_pos = np.array([
            float(self._display_x[idx]),
            float(self._display_y[idx]),
            float(self._display_z[idx]),
        ])
        self._picked_point = matched_pos
        for marker_name in ("_picked_point", "_elidar_pick_marker"):
            if marker_name in self.plotter.actors:
                self.plotter.remove_actor(marker_name)
        self.plotter.add_points(
            pv.PolyData(matched_pos),
            color=self.pick_color,
            point_size=15,
            name="_elidar_pick_marker",
            render_points_as_spheres=True,
        )

        # Persist selection for re-highlighting after zoom
        self._selected_lat = real_lat
        self._selected_lon = real_lon
        self._selected_z = z_m

        # Classification name
        from elidar.core.types import ASPRS_CLASSIFICATION_NAMES
        cls_name = ""
        if cloud.classification is not None:
            cls_code = int(cloud.classification[self._pick_idx])
            cls_name = ASPRS_CLASSIFICATION_NAMES.get(cls_code, f"Class {cls_code}")

        if self._display_unit != "m":
            elev_display = f"{z_m * self._unit_scale:.2f} {self._display_unit}"
        else:
            elev_display = f"{z_m:.2f} m"
        status = f"Selected: {cls_name}  {real_lat:.6f}, {real_lon:.6f}  Elev: {elev_display}"
        self._emit_status(status)

    def _emit_status(self, msg: str) -> None:
        if self.on_status:
            self.on_status(msg)
