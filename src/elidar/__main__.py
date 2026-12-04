"""Allow running as `python -m elidar`."""

import matplotlib
matplotlib.use("Agg")

try:
    import pyi_splash  # type: ignore[import-not-found]
    pyi_splash.close()
except ImportError:
    pass

from elidar.cli import main

raise SystemExit(main())
