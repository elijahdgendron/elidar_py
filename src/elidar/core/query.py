"""Core LiDAR data loading and spatial filtering.

Loads one or more LAS/LAZ files, resolves each file's CRS independently,
reprojects to lat/lon, normalizes elevation to meters, and filters the
merged point cloud spatially.
"""

from __future__ import annotations

import logging
from pathlib import Path

import laspy
import numpy as np

from elidar.core.crs import make_transformer, resolve_crs
from elidar.core.types import (
    CrsInfo,
    PointCloudData,
    QueryOptions,
)

logger = logging.getLogger(__name__)


def _normalize_paths(las_path: str | Path | list[str | Path]) -> list[Path]:
    """Validate and normalize file path(s).

    :param las_path: Single path or list of paths.
    :return: List of validated Path objects.
    """
    if isinstance(las_path, (str, Path)):
        paths = [Path(las_path)]
    else:
        paths = [Path(p) for p in las_path]

    for p in paths:
        if not p.exists():
            raise FileNotFoundError(f"LAS file not found: {p}")
        if p.suffix.lower() not in (".las", ".laz"):
            raise ValueError(f"Expected .las or .laz file, got: {p.suffix}")

    return paths


def _load_and_merge(
    paths: list[Path],
    options: QueryOptions,
) -> tuple[PointCloudData, CrsInfo]:
    """Load one or more LAS/LAZ files and merge into a single cloud.

    Each file is read with its own CRS, reprojected to lat/lon, and
    elevation is normalized to meters. The merged cloud uses lat/lon as
    its x/y coordinates.

    :param paths: List of LAS/LAZ file paths.
    :param options: Query options (for filter_ground, dem_path, force_unit).
    :return: Tuple of (merged PointCloudData in meters, CrsInfo for display).
    """
    all_lat: list[np.ndarray] = []
    all_lon: list[np.ndarray] = []
    all_z_m: list[np.ndarray] = []
    all_cls: list[np.ndarray] = []
    all_int: list[np.ndarray] = []
    all_fid: list[np.ndarray] = []
    first_crs: CrsInfo | None = None

    for file_idx, p in enumerate(paths):
        crs_info = resolve_crs(p, dem_path=options.dem_path, force_unit=options.force_unit)
        logger.info("  %s: CRS=%s, unit=%s", p.name, crs_info.source, crs_info.unit_name)

        cloud = _read_point_cloud(p, filter_ground=options.filter_ground)
        logger.info("  %s: %d points loaded", p.name, cloud.n_points)

        cloud = _reproject(cloud, crs_info)

        # Normalize Z to meters
        if crs_info.is_foot:
            z_m = cloud.z.astype(np.float64) * crs_info.unit_to_meters
        else:
            z_m = cloud.z.astype(np.float64)

        all_lat.append(cloud.lat)
        all_lon.append(cloud.lon)
        all_z_m.append(z_m)

        n = len(z_m)
        if cloud.classification is not None:
            all_cls.append(cloud.classification)
        else:
            all_cls.append(np.zeros(n, dtype=np.uint8))
        if cloud.intensity is not None:
            all_int.append(cloud.intensity)
        else:
            all_int.append(np.zeros(n, dtype=np.uint16))

        all_fid.append(np.full(n, file_idx, dtype=np.int32))

        if first_crs is None:
            first_crs = crs_info

    lat = np.concatenate(all_lat)
    lon = np.concatenate(all_lon)
    z_m = np.concatenate(all_z_m)

    merged = PointCloudData(
        x=lat,
        y=lon,
        z=z_m,
        lat=lat,
        lon=lon,
        classification=np.concatenate(all_cls),
        intensity=np.concatenate(all_int),
        file_id=np.concatenate(all_fid),
    )

    # Z is always meters after merge; track original unit for axis labeling
    original_is_foot = first_crs.is_foot if first_crs is not None else False
    display_crs = CrsInfo(
        crs=first_crs.crs if first_crs is not None else None,
        unit_name="metre",
        is_geographic=True,
        source=first_crs.source if first_crs is not None else "merged",
    )
    display_crs._original_is_foot = original_is_foot

    return merged, display_crs


def _read_point_cloud(
    las_path: Path,
    filter_ground: bool = False,
) -> PointCloudData:
    """Read a LAS/LAZ file into a PointCloudData.

    :param las_path: Path to the file.
    :param filter_ground: If True, keep only classification == 2 points.
    :return: PointCloudData with x, y, z (and optionally classification/intensity).
    """
    las = laspy.read(las_path)

    x = np.asarray(las.x, dtype=np.float64)
    y = np.asarray(las.y, dtype=np.float64)
    z = np.asarray(las.z, dtype=np.float64)

    classification = None
    if hasattr(las, "classification"):
        classification = np.asarray(las.classification, dtype=np.uint8)

    intensity = None
    if hasattr(las, "intensity"):
        intensity = np.asarray(las.intensity, dtype=np.uint16)

    cloud = PointCloudData(
        x=x, y=y, z=z,
        classification=classification,
        intensity=intensity,
    )

    if filter_ground and classification is not None:
        ground_mask = classification == 2
        cloud = cloud.subset(ground_mask)
        logger.info(
            "Ground filter: %d -> %d points",
            len(x),
            cloud.n_points,
        )

    return cloud


def _reproject(cloud: PointCloudData, crs_info: CrsInfo) -> PointCloudData:
    """Reproject point cloud coordinates to lat/lon.

    :param cloud: Point cloud in native CRS.
    :param crs_info: Resolved CRS information.
    :return: Point cloud with lat/lon populated.
    """
    transformer = make_transformer(crs_info)

    if transformer is None:
        cloud.lat = cloud.x.copy()
        cloud.lon = cloud.y.copy()
    else:
        # pyproj with always_xy=True: input is (x, y), output is (lon, lat)
        lon, lat = transformer.transform(cloud.x, cloud.y)
        cloud.lat = lat
        cloud.lon = lon

    return cloud


_M_PER_DEG_LAT = 111_320.0


def _spatial_filter(
    cloud: PointCloudData,
    query_lat: float,
    query_lon: float,
    radius_deg: float,
) -> PointCloudData:
    """Filter point cloud to points within a radius of the query location.

    Distance is computed in meters so the filter is a true circle on
    the ground, not an ellipse from degree-space Euclidean distance.

    :param cloud: Point cloud with lat/lon populated.
    :param query_lat: Query latitude in degrees.
    :param query_lon: Query longitude in degrees.
    :param radius_deg: Search radius in degrees (converted to meters internally).
    :return: Filtered point cloud.
    """
    radius_m = radius_deg * _M_PER_DEG_LAT
    m_per_deg_lon = _M_PER_DEG_LAT * np.cos(np.radians(query_lat))
    dlat_m = (cloud.lat - query_lat) * _M_PER_DEG_LAT
    dlon_m = (cloud.lon - query_lon) * m_per_deg_lon
    dist_m = np.sqrt(dlat_m ** 2 + dlon_m ** 2)
    mask = dist_m <= radius_m
    return cloud.subset(mask)
