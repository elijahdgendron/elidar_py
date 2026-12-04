"""PyInstaller runtime hook — runs before any application imports."""

import os
from pathlib import Path

if "MPLCONFIGDIR" not in os.environ:
    mpl_cache = Path.home() / ".elidar" / "mpl_cache"
    mpl_cache.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(mpl_cache)
