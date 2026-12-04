"""Allow running as `python -m elidar`."""

import matplotlib
matplotlib.use("Agg")

from elidar.cli import main

raise SystemExit(main())
