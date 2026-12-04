"""Allow running as `python -m elidar`."""

import time
_t0 = time.perf_counter()

def _elapsed() -> str:
    return f"{time.perf_counter() - _t0:.2f}s"

print(f"[{_elapsed()}] Python started")

from elidar.cli import main
print(f"[{_elapsed()}] elidar.cli imported (argparse, types)")

raise SystemExit(main())
