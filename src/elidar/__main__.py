"""Allow running as `python -m elidar`."""

import os
from pathlib import Path

if "MPLCONFIGDIR" not in os.environ:
    mpl_cache = Path.home() / ".elidar" / "mpl_cache"
    mpl_cache.mkdir(parents=True, exist_ok=True)
    os.environ["MPLCONFIGDIR"] = str(mpl_cache)

from elidar.cli import main

raise SystemExit(main())
