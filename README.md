# ELiDAR_py

Free, open-source tool for analyzing LiDAR point cloud data to find precise peak and saddle elevations and compute topographic prominence. Built for peakbaggers.

## Quick Start

```bash
cd elidar_py
source env/bin/activate   # Linux/Mac
elidar                    # Launch GUI
```

## Installation

```bash
cd elidar_py
python -m venv env
source env/bin/activate       # Linux/Mac
# env\Scripts\activate        # Windows
pip install -e ".[gui]"       # Full install with GUI
```

### macOS app

If the [latest release](https://github.com/elijahdgendron/elidar_py/releases)
includes a macOS build, you can run ELiDAR without installing Python:

1. Download `ELiDAR-macOS-arm64.zip` for an Apple Silicon Mac (M1 or later)
   or `ELiDAR-macOS-x86_64.zip` for an Intel Mac, and double-click it to unzip.
2. Drag `ELiDAR.app` into your Applications folder.
3. Open it. The first time, macOS says Apple could not verify the app, because
   it isn't notarized. Click **Done**, open **System Settings > Privacy &
   Security**, scroll down to the ELiDAR message, click **Open Anyway** and
   confirm. You only have to do this once. (Or, in Terminal:
   `xattr -dr com.apple.quarantine /Applications/ELiDAR.app`)
4. The first launch takes a minute or two while libraries initialize.

Not sure which Mac you have? Apple menu > About This Mac: "Chip: Apple M..."
means Apple Silicon, "Processor: ... Intel" means Intel.

### macOS (from source)

ELiDAR runs natively on Apple Silicon and Intel Macs. Use Python 3.10-3.12
(3.12 recommended): Open3D only publishes Intel Mac wheels up to 3.12.

```bash
brew install python@3.12      # or use the python.org installer
cd elidar_py
python3.12 -m venv env
source env/bin/activate
pip install -e ".[gui]"
elidar
```

The first launch takes a minute while matplotlib builds its font cache.
On a trackpad, **Shift + drag** pans the 3D view (the default controls use
middle-drag, which trackpads don't have) and two-finger scroll zooms.

To build a standalone `ELiDAR.app`, see
[Building a macOS App](FEATURES.md#building-a-macos-app).


## Data Sources

Download LAS/LAZ files from your state's public LiDAR portal:
- **Colorado**: https://coloradohazardmapping.com/lidarDownload
- **Washington**: https://lidarportal.dnr.wa.gov/
- **USGS 3DEP**: https://apps.nationalmap.gov/downloader/

You only need the LAZ/LAS file. CRS is read directly from the file.

## Documentation

- [User Guide & Tutorial](docs/ELiDAR_User_Guide_and_Tutorial.docx) -- step-by-step guide to finding prominence
- [Features](FEATURES.md) -- full reference for the GUI, tools, display options, and saddle analysis

## Dependencies

- `laspy[lazrs]` -- LAS/LAZ file reading
- `pyproj` -- Coordinate reprojection
- `numpy`, `scipy` -- Array operations, Delaunay triangulation
- `open3d` -- Point cloud denoising
- `pyvista` + `pyvistaqt` -- 3D interactive visualization
- `PyQt6` -- Desktop GUI
- `rasterio` -- DEM reading (optional CRS fallback)
