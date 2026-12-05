"""PyInstaller runtime hook — runs before any application imports."""

import os
import sys
from pathlib import Path

# Persistent matplotlib font cache to avoid 60s+ rebuild on every launch.
if "MPLCONFIGDIR" not in os.environ:
    mpl_cache = Path.home() / ".elidar" / "mpl_cache"
    mpl_cache.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(mpl_cache)

# pyproj PROJ data: PyInstaller bundles the files but pyproj may not
# find them automatically inside the frozen bundle.
if getattr(sys, "frozen", False):
    bundle_dir = Path(sys._MEIPASS)
    proj_dir = bundle_dir / "pyproj" / "proj_dir" / "share" / "proj"
    if not proj_dir.exists():
        proj_dir = bundle_dir / "proj_dir" / "share" / "proj"
    if not proj_dir.exists():
        proj_dir = bundle_dir / "share" / "proj"
    if proj_dir.exists():
        os.environ["PROJ_DATA"] = str(proj_dir)
        os.environ["PROJ_LIB"] = str(proj_dir)
