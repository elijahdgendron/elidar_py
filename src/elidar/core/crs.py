"""CRS (Coordinate Reference System) resolution from LAZ files and DEM fallback.

This is the key improvement over the MATLAB version: CRS is read directly from
the LAZ file's VLR headers, eliminating the mandatory DEM file requirement.

Resolution priority:
  1. User override (force_unit with explicit EPSG)
  2. LAZ file VLRs (GeoKeyDirectoryTag or WKT)
  3. DEM file fallback (rasterio)
  4. LLA_ filename convention (already in lat/lon/meters)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import laspy
import numpy as np
import pyproj

from elidar.core.types import CrsInfo

logger = logging.getLogger(__name__)

# GeoTIFF key IDs used in LAS GeoKeyDirectoryTag VLRs
_PROJECTED_CS_TYPE_GEO_KEY = 3072
_GEOGRAPHIC_TYPE_GEO_KEY = 2048
_PROJ_LINEAR_UNITS_GEO_KEY = 3076
_VERTICAL_UNITS_GEO_KEY = 4099

# EPSG unit codes -> unit names
_EPSG_UNIT_CODES: dict[int, str] = {
    9001: "metre",
    9002: "foot",
    9003: "US survey foot",
}

# LASF_Projection VLR identifiers
_GEO_KEY_DIRECTORY_TAG_RECORD_ID = 34735
_GEO_ASCII_PARAMS_RECORD_ID = 34737
_WKT_RECORD_ID = 2112
_LASF_PROJECTION_USER_ID = "LASF_Projection"


def resolve_crs(
    las_path: str | Path,
    dem_path: str | Path | None = None,
    force_unit: str | None = None,
) -> CrsInfo:
    """Resolve the coordinate reference system for a LAS/LAZ file.

    :param las_path: Path to the LAS/LAZ file.
    :param dem_path: Optional path to a DEM file (.tif/.img) as CRS fallback.
    :param force_unit: Override unit detection ("ft" or "m").
    :return: CrsInfo describing the resolved CRS.
    :raises ValueError: If no CRS can be determined.
    """
    las_path = Path(las_path)

    if _is_lla_file(las_path):
        logger.info("LLA_ prefix detected, assuming lat/lon/meters convention")
        return CrsInfo(
            crs=None,
            unit_name="metre",
            is_geographic=True,
            source="lla_convention",
        )

    crs_info = _try_crs_from_laz(las_path)
    if crs_info is None and dem_path is not None:
        crs_info = _try_crs_from_dem(dem_path)
    if crs_info is None:
        raise ValueError(
            f"Could not determine CRS for {las_path.name}. "
            "Provide a DEM file or specify force_unit."
        )

    if force_unit is not None:
        crs_info = _apply_unit_override(crs_info, force_unit)

    return crs_info


def _is_lla_file(las_path: Path) -> bool:
    """Check if the file uses the LLA_ naming convention from combineLAS."""
    return las_path.stem.startswith("LLA_") or las_path.stem.startswith("LLA")


def _try_crs_from_laz(las_path: Path) -> CrsInfo | None:
    """Attempt to read CRS from LAZ file VLR headers.

    :param las_path: Path to the LAS/LAZ file.
    :return: CrsInfo if CRS found, None otherwise.
    """
    try:
        with laspy.open(las_path) as reader:
            header = reader.header
            vlrs = header.vlrs

            crs = _try_wkt_vlr(vlrs)
            if crs is None:
                crs = _try_geokey_vlr(vlrs)

            if crs is not None:
                unit_name = _extract_unit_name(crs)
                logger.info("CRS from LAZ VLR: %s, unit: %s", crs.name, unit_name)
                return CrsInfo(
                    crs=crs,
                    unit_name=unit_name,
                    is_geographic=crs.is_geographic,
                    source="laz_vlr",
                )
    except Exception:
        logger.warning("Failed to read CRS from LAZ VLRs", exc_info=True)

    return None


def _try_wkt_vlr(vlrs: list) -> pyproj.CRS | None:
    """Try to extract CRS from a WKT VLR (LAS 1.4+).

    Handles both laspy's parsed WktCoordinateSystemVlr (has .string) and
    raw VLR records (have .record_data bytes).
    """
    for vlr in vlrs:
        # laspy's parsed WKT VLR type (LAS 1.4)
        if hasattr(vlr, "string") and vlr.string:
            wkt = vlr.string.strip()
            if wkt:
                return pyproj.CRS.from_wkt(wkt)

        # Raw VLR record fallback (LAS 1.2/1.3)
        if (
            getattr(vlr, "user_id", "").strip() == _LASF_PROJECTION_USER_ID
            and vlr.record_id == _WKT_RECORD_ID
            and hasattr(vlr, "record_data")
        ):
            wkt = vlr.record_data.decode("utf-8", errors="replace").rstrip("\x00")
            if wkt.strip():
                return pyproj.CRS.from_wkt(wkt)
    return None


def _try_geokey_vlr(vlrs: list) -> pyproj.CRS | None:
    """Try to extract CRS from GeoKeyDirectoryTag VLR."""
    for vlr in vlrs:
        # laspy's parsed GeoKeyDirectoryVlr has a geo_keys attribute
        if hasattr(vlr, "geo_keys"):
            keys: dict[int, int] = {}
            for entry in vlr.geo_keys:
                keys[entry.id] = entry.value_offset
            return _crs_from_geokeys(keys)

        # Raw VLR fallback
        if (
            getattr(vlr, "user_id", "").strip() == _LASF_PROJECTION_USER_ID
            and vlr.record_id == _GEO_KEY_DIRECTORY_TAG_RECORD_ID
            and hasattr(vlr, "record_data")
        ):
            data = np.frombuffer(vlr.record_data, dtype=np.uint16)
            if len(data) < 4:
                continue

            n_keys = data[3]
            keys = {}
            for i in range(n_keys):
                offset = 4 + i * 4
                if offset + 3 >= len(data):
                    break
                key_id = data[offset]
                value = data[offset + 3]
                keys[key_id] = value
            return _crs_from_geokeys(keys)

    return None


def _crs_from_geokeys(keys: dict[int, int]) -> pyproj.CRS | None:
    """Look up a CRS from parsed GeoKey entries.

    Respects ProjLinearUnitsGeoKey (3076): when the EPSG code defines one
    linear unit but the GeoKey overrides it (common in LAStools output),
    the CRS is rebuilt with the correct unit so reprojection works.

    :param keys: Mapping of GeoKey IDs to values.
    :return: pyproj CRS if a valid EPSG code is found, None otherwise.
    """
    epsg = keys.get(_PROJECTED_CS_TYPE_GEO_KEY)
    if epsg and epsg != 0 and epsg != 32767:
        try:
            crs = pyproj.CRS.from_epsg(epsg)
        except pyproj.exceptions.CRSError:
            logger.debug("Invalid projected EPSG code: %d", epsg)
        else:
            return _apply_geokey_unit_override(crs, keys)

    epsg = keys.get(_GEOGRAPHIC_TYPE_GEO_KEY)
    if epsg and epsg != 0 and epsg != 32767:
        try:
            return pyproj.CRS.from_epsg(epsg)
        except pyproj.exceptions.CRSError:
            logger.debug("Invalid geographic EPSG code: %d", epsg)

    return None


def _apply_geokey_unit_override(
    crs: pyproj.CRS, keys: dict[int, int],
) -> pyproj.CRS:
    """Rebuild a projected CRS if GeoKeys specify a different linear unit.

    :param crs: CRS from the EPSG code.
    :param keys: GeoKey dictionary.
    :return: Original CRS, or a rebuilt one with the correct unit.
    """
    unit_code = keys.get(_PROJ_LINEAR_UNITS_GEO_KEY)
    if unit_code is None:
        return crs

    geokey_unit = _EPSG_UNIT_CODES.get(unit_code)
    if geokey_unit is None:
        logger.debug("Unknown linear unit code %d in GeoKeys", unit_code)
        return crs

    crs_unit = _extract_unit_name(crs)
    if geokey_unit.lower() == crs_unit.lower():
        return crs

    logger.info(
        "GeoKey linear unit (%s) overrides EPSG unit (%s), rebuilding CRS",
        geokey_unit, crs_unit,
    )
    return _rebuild_crs_with_unit(crs, geokey_unit)


def _try_crs_from_dem(dem_path: str | Path) -> CrsInfo | None:
    """Fallback: read CRS from a DEM file using rasterio.

    :param dem_path: Path to DEM file (.tif/.img).
    :return: CrsInfo if CRS found, None otherwise.
    """
    try:
        import rasterio

        dem_path = Path(dem_path)
        if not dem_path.exists():
            logger.warning("DEM file does not exist: %s", dem_path)
            return None

        with rasterio.open(dem_path) as dataset:
            if dataset.crs is None:
                return None
            crs = pyproj.CRS(dataset.crs)
            unit_name = _extract_unit_name(crs)
            logger.info("CRS from DEM: %s, unit: %s", crs.name, unit_name)
            return CrsInfo(
                crs=crs,
                unit_name=unit_name,
                is_geographic=crs.is_geographic,
                source="dem",
            )
    except ImportError:
        logger.warning("rasterio not installed, cannot read DEM CRS")
        return None
    except Exception:
        logger.debug("Failed to read CRS from DEM", exc_info=True)
        return None


def _extract_unit_name(crs: pyproj.CRS) -> str:
    """Extract the linear unit name from a CRS.

    :param crs: pyproj CRS object.
    :return: Unit name string.
    """
    if crs.is_projected:
        axis_info = crs.axis_info
        if axis_info:
            return axis_info[0].unit_name
    if crs.is_geographic:
        return "degree"
    return "unknown"


_UNIT_TO_PROJ4 = {
    "US survey foot": "us-ft",
    "foot": "ft",
    "metre": "m",
}


def _apply_unit_override(crs_info: CrsInfo, force_unit: str) -> CrsInfo:
    """Override the detected unit in a CrsInfo.

    Rebuilds the CRS via proj4 so that both X/Y reprojection and Z
    conversion use the correct unit.

    :param crs_info: Original CRS info.
    :param force_unit: "ft", "ftUS", or "m".
    :return: New CrsInfo with overridden unit.
    """
    if force_unit.lower() in ("ftus", "us survey foot"):
        unit_name = "US survey foot"
    elif force_unit.lower() in ("ft", "foot", "feet"):
        unit_name = "foot"
    elif force_unit.lower() in ("m", "metre", "meter"):
        unit_name = "metre"
    else:
        logger.warning("Unknown force_unit '%s', ignoring", force_unit)
        return crs_info

    crs = crs_info.crs
    if crs is not None and not crs_info.is_geographic:
        crs = _rebuild_crs_with_unit(crs, unit_name)

    return CrsInfo(
        crs=crs,
        unit_name=unit_name,
        is_geographic=crs_info.is_geographic,
        source="override",
    )


def _rebuild_crs_with_unit(crs: pyproj.CRS, unit_name: str) -> pyproj.CRS:
    """Rebuild a projected CRS with a different linear unit.

    :param crs: Original projected CRS.
    :param unit_name: Target unit name (key in ``_UNIT_TO_PROJ4``).
    :return: New CRS with the target unit.
    """
    target = _UNIT_TO_PROJ4.get(unit_name)
    if target is None:
        return crs

    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        p4 = crs.to_proj4()

    import re
    p4_new = re.sub(r"\+units=\S+", f"+units={target}", p4)
    if f"+units={target}" not in p4_new:
        p4_new += f" +units={target}"

    try:
        return pyproj.CRS(p4_new)
    except Exception:
        logger.warning("Could not rebuild CRS with unit %s, using original", unit_name)
        return crs


def make_transformer(crs_info: CrsInfo) -> pyproj.Transformer | None:
    """Create a pyproj Transformer from the CRS to WGS84 geographic.

    :param crs_info: Resolved CRS information.
    :return: Transformer for native CRS -> (lon, lat), or None if already geographic.
    """
    if crs_info.is_geographic or crs_info.crs is None:
        return None

    return pyproj.Transformer.from_crs(
        crs_info.crs,
        pyproj.CRS("EPSG:4326"),
        always_xy=True,
    )
