"""Custom colormap definitions for ELiDAR scatter plots.

Ports the MATLAB colormaps:
  - 'BR': blue (low) -> red (high)
  - 'Greyscale': black (low) -> white (high)
  - 'jet', 'turbo', 'winter': standard matplotlib colormaps

All matplotlib imports are deferred to first use to avoid triggering
the font manager at startup (which takes ~60s in PyInstaller bundles).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from elidar.core.types import ColorScale

if TYPE_CHECKING:
    from matplotlib.colors import Colormap

_COLORMAP_REGISTRY: dict[ColorScale, str | Colormap] | None = None


def _build_registry() -> dict[ColorScale, str | Colormap]:
    """Construct the colormap registry on first access.

    :return: Mapping from ColorScale enum to colormap.
    """
    from matplotlib.colors import LinearSegmentedColormap

    br = LinearSegmentedColormap.from_list(
        "elidar_br",
        [(0.0, 0.0, 1.0), (1.0, 0.0, 0.0)],
    )
    greyscale = LinearSegmentedColormap.from_list(
        "elidar_greyscale",
        [(0.0, 0.0, 0.0), (1.0, 1.0, 1.0)],
    )
    ice = LinearSegmentedColormap.from_list(
        "elidar_ice",
        [
            (0.45, 0.45, 0.48),
            (0.30, 0.50, 0.70),
            (0.40, 0.70, 0.90),
            (0.75, 0.90, 0.97),
            (0.95, 0.98, 1.00),
        ],
    )
    forest = LinearSegmentedColormap.from_list(
        "elidar_forest",
        [
            (0.14, 0.24, 0.12),
            (0.18, 0.38, 0.15),
            (0.25, 0.52, 0.22),
            (0.40, 0.65, 0.30),
            (0.60, 0.78, 0.40),
            (0.78, 0.88, 0.55),
        ],
    )

    return {
        ColorScale.JET: "jet",
        ColorScale.TURBO: "turbo",
        ColorScale.WINTER: "winter",
        ColorScale.ICE: ice,
        ColorScale.BR: br,
        ColorScale.GREYSCALE: greyscale,
        ColorScale.FOREST: forest,
    }


def get_colormap(scale: ColorScale) -> str | Colormap:
    """Get the matplotlib colormap for a ColorScale enum value.

    :param scale: The desired color scale.
    :return: A matplotlib colormap name or Colormap object usable by pyvista.
    """
    global _COLORMAP_REGISTRY
    if _COLORMAP_REGISTRY is None:
        _COLORMAP_REGISTRY = _build_registry()
    return _COLORMAP_REGISTRY[scale]


def stretch_colormap(cmap: str | Colormap, stretch: float) -> Colormap:
    """Resample a colormap with a power curve for non-linear color mapping.

    Stretch > 1 gives more color differentiation at high values (peaks).
    Stretch = 1 is linear (no change).
    Stretch < 1 gives more differentiation at low values.

    :param cmap: Matplotlib colormap name or object.
    :param stretch: Power curve exponent (applied as ``t^(1/stretch)``).
    :return: Resampled Colormap.
    """
    import matplotlib
    import numpy as np
    from matplotlib.colors import LinearSegmentedColormap

    if isinstance(cmap, str):
        cmap = matplotlib.colormaps[cmap]

    n = 256
    t = np.linspace(0, 1, n)
    t_stretched = t ** stretch
    colors = cmap(t_stretched)
    return LinearSegmentedColormap.from_list(f"{cmap.name}_s{stretch:.1f}", colors, N=n)
