#!/usr/bin/env bash
# Build ELiDAR.app for macOS with PyInstaller.
#
# Run from an activated venv that has the GUI and build extras installed:
#
#     python3.12 -m venv env
#     source env/bin/activate
#     pip install -e ".[gui,build]"
#     ./build_macos.sh
#
# Output: dist/ELiDAR.app and dist/ELiDAR-macOS-<arch>.zip
#
# The app targets the architecture of the Mac that builds it (arm64 on Apple
# Silicon, x86_64 on Intel). It is ad-hoc signed, not notarized, so the first
# launch of a downloaded copy has to be allowed in System Settings > Privacy &
# Security ("Open Anyway").

set -euo pipefail

cd "$(dirname "$0")"

if [[ "$(uname)" != "Darwin" ]]; then
    echo "This script builds a macOS .app. Run it on macOS." >&2
    exit 1
fi

if ! command -v pyinstaller >/dev/null 2>&1; then
    echo "pyinstaller not found. Run: pip install -e \".[gui,build]\"" >&2
    exit 1
fi

pyinstaller --noconfirm --clean \
    --windowed \
    --name ELiDAR \
    --osx-bundle-identifier io.github.elidar \
    --runtime-hook runtime_hook.py \
    --add-data "src/elidar/gui/resources:elidar/gui/resources" \
    src/elidar/__main__.py

arch="$(uname -m)"
zip_path="dist/ELiDAR-macOS-${arch}.zip"
rm -f "$zip_path"
# ditto keeps the bundle's symlinks and code signature intact; plain zip does not.
ditto -c -k --keepParent dist/ELiDAR.app "$zip_path"

echo
echo "Built dist/ELiDAR.app"
echo "Release archive: $zip_path"
echo "Smoke test: open dist/ELiDAR.app"
