"""Command-line interface for ELiDAR."""

from __future__ import annotations

import argparse
import logging
import sys


def main(argv: list[str] | None = None) -> int:
    """CLI entry point.

    :param argv: Command-line arguments (defaults to sys.argv[1:]).
    :return: Exit code.
    """
    parser = argparse.ArgumentParser(
        prog="elidar",
        description="ELiDAR - LiDAR analysis for peak and saddle prominence",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose logging",
    )

    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    from elidar.gui.app import run_gui
    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
