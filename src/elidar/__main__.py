"""Allow running as `python -m elidar`."""

import os
from pathlib import Path

if "MPLCONFIGDIR" not in os.environ:
    mpl_cache = Path.home() / ".elidar" / "mpl_cache"
    mpl_cache.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(mpl_cache)

print("INFO: Starting ELiDAR, this may take a moment...")
print("      First launch may take several minutes.")
from elidar.cli import main

raise SystemExit(main())
