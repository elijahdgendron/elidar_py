# ELiDAR_py Features Guide

## Overview

ELiDAR_py is a desktop application for manually analyzing LiDAR point cloud data to determine precise peak and saddle (key col) elevations for topographic prominence calculation. It reads LAS/LAZ files directly, reprojects coordinates automatically, and provides an interactive 3D viewer for point selection.

---

## GUI Layout

```
+------------------+----------------------------------------------------------+
| Current Project: None (or ● Project Name)                                    |
+------------------+----------------------------------------------------------+
| Data Files       | [View: 3D|Top|Clear] status text                         |
|  File|Load|Vis   |    [Util: Auto Peak|Auto Saddle|Manual Saddle]           |
| Display Options  |    [      Measure |Undo        |Redo         ]           |
|   [Basic]        |              3D LiDAR Viewer                     Z  Color|
|   [Classifications]             (pyvista embedded)                  Exag Focus|
|   [Markers]      |                                                   |   |  |
|                  +----------------------------------------------------------+
| [    Load    ]   | [Zoom] [Fine] [Done] [Reselect] [Screenshot] [Reset View]|
| [   Restart  ]   | Result: Elev | Unit | Lat | Lon                         |
|                  |         Class | CRS | Type                               |
|                  | Log                                                      |
+------------------+----------------------------------------------------------+
```

The application has three top-level tabs: **Analysis** (main workspace), **Results** (table and export), and **Projects** (save/load sessions).

---

## Loading Data

1. Click **Add Files** or **Add Folder** to select LAS/LAZ files
2. Multiple files can be loaded simultaneously (each with its own CRS)
3. CRS is read directly from the LAZ file headers -- no DEM file needed
4. Each file has **Load** and **Visible** checkboxes:
   - **Load**: Whether the file is included when clicking Load (unchecked files are skipped)
   - **Visible**: Toggle file visibility in real time after loading (without reloading)
5. Click **Load** to process and display the point cloud
6. When multiple files are loaded, no spatial filter is applied -- all points from all checked files are included

This per-file control lets you keep peak and saddle tiles in the same project even if they are geographically distant, loading only what you need.

---

## 3D Viewer

### Navigation

Configurable via **Controls** in the Basic tab:

| Action | PyVista Terrain (default) | PyVista Standard | GIS |
|--------|--------------------------|------------------|-----|
| Orbit  | Left drag (Z-locked)     | Left drag (free) | Right drag (free) |
| Pan    | Middle drag / Shift + left drag | Middle drag / Shift + left drag | Left drag  |
| Zoom   | Right drag / wheel       | Right drag / wheel | Middle drag / wheel |

On a Mac trackpad: right drag is a two-finger click-drag, wheel is two-finger scroll, and Shift + drag stands in for the middle button.
- **[3D] button**: Reset to default isometric view
- **[Top] button**: Switch to top-down map view
- **[Clear] button**: Remove all markers, paths, and selections

### Point Selection
- **Click** on a point to select it
- The yellow status text shows classification, coordinates, and elevation
- Selected points persist through zoom operations
- **[Reselect (R)]**: Restore the last Auto Peak / Auto Saddle selection after accidentally clicking away

### Zooming
- **[Zoom (Z)]**: Coarse zoom -- halves the view radius (default 2x)
- **[Fine (F)]**: Fine zoom -- small reduction (default 1.3x)
- Zoom always centers on your selected point
- Camera orientation is preserved across zooms
- Both zoom factors are adjustable in Display Options

### Accepting a Selection
- **[Done (D)]**: Accept the current point, reset to full view with a persistent label
- Multiple results can be accepted in a single session -- each Done adds a labeled marker to the full view and a row to the Results tab
- **[Reset View (Esc)]**: Reset to the original unzoomed view, clearing overlays and zoom state

---

## Auto Peak

Located in the **Util** toolbar group. Automatically selects the highest visible point in the current view.

- Uses only points from visible classifications
- Highlights with a magenta marker
- Does not auto-zoom -- click Zoom/Fine to drill in and verify
- The selection persists across zooms so you can inspect the point up close

---

## Saddle Analysis

### Auto Saddle
Finds the key col (saddle point) between the two most prominent peaks in the view.

**Algorithm:**
1. Builds a Delaunay triangulation of visible points
2. Identifies local maxima (points higher than all neighbors) as peak candidates
3. Selects the two highest peaks that are well-separated
4. Constructs a Maximum Spanning Tree (edges weighted by minimum endpoint elevation)
5. Traces the minimax path between the peaks through the MST
6. The lowest point on this path is the key col by definition

**What you see:**
- Green dots at the two reference peaks
- Cyan line showing the minimax path between them
- Magenta marker at the key col
- Log shows col elevation and both peak elevations

This algorithm is exact -- it uses actual LiDAR point elevations with no curve fitting or interpolation.

### Manual Saddle
Click **[Manual Saddle]** to enter two-click mode:
1. Click a point on/near Peak A
2. Click a point on/near Peak B
3. The saddle search runs automatically after the second click

You don't need to click the exact summits -- any points on opposite sides of the saddle converge to the same col. This is useful when auto-detection picks the wrong peaks.

---

## Measure

Click **[Measure]** to enter two-click mode:
1. Click Point A
2. Click Point B
3. A line is drawn between the points with horizontal and vertical distances annotated
4. Multiple measurements can be active simultaneously -- each new measurement adds to the view

Distances are shown in the current display unit (feet or meters). The annotation on the plot shows values without units; the log includes units. The line color is configurable in Display Options > Colors.

---

## Undo / Redo

Located in the **Util** toolbar group. Each overlay operation (Auto Peak, Auto Saddle, Manual Saddle, Measure, Done) pushes a snapshot onto the undo stack.

- **[Undo]**: Reverts the last overlay operation
- **[Redo]**: Re-applies the last undone operation
- Performing a new operation after an undo clears the redo stack
- Both stacks are cleared on Load, Clear, and Cancel

---

## Restart

Located below the **Load** button in the left panel.

- Unloads all data and clears the file list, results, and overlays
- Returns to the start screen with a new randomly-selected background image
- Shows a confirmation dialog before proceeding

---

## Display Options

### Basic Tab
| Option | Description |
|--------|-------------|
| Coarse Zoom | Zoom factor for the Zoom button (default 2.0x) |
| Fine Zoom | Zoom factor for the Fine button (default 1.3x) |
| Display In | Feet, Feet (US Survey), or Meters |
| Point Size | LiDAR point rendering size (1--20, default 10) |
| Max Points | Maximum points per classification to display (1k--500k, default 50k) |
| Background | Black (default), Gray, or White |
| Controls | Mouse button scheme: PyVista Terrain (default), PyVista Standard, or GIS |
| Show Markers | Toggle visibility of all overlay markers (selections, paths, labels) |
| Show Surface | Toggle between point cloud and triangulated surface mesh (see Surface Mesh below) |
| Force Unit | Override CRS unit detection (Auto/Feet/Meters) |

### Classifications Tab

Three classifications are **always present** regardless of loaded data:
- **Unclassified** (class 1) -- not visible by default, Greyscale colormap
- **Ground** (class 2) -- visible by default, Turbo colormap
- **Snow/Ice** (class 21) -- visible by default, Ice colormap

When data loads, additional classifications appear below these. Dynamic classes default to not visible.

Each classification has:
- **Checkbox**: Toggle visibility (triggers re-render)
- **Colormap dropdown**: Per-class elevation coloring

Available colormaps: Jet, Turbo, Winter, Ice, Greyscale, BR (blue-red), Forest

### Markers Tab
Configurable overlay colors and selection tolerance:
| Element | Default | Description |
|---------|---------|-------------|
| Current Pick | Red | The click highlight |
| Selection | Magenta | The persistent selection marker |
| Peak Markers | Lime | Reference peaks for saddle analysis |
| Saddle Path | Cyan | The minimax path line |
| Measure Line | Yellow | The distance measurement line |
| Selection Tolerance | Default | Pick precision: Coarse, Default, or Fine |

**Selection Tolerance** controls the screen-space radius for point picking. Use Fine when nearby points from different classifications are hard to select individually.

### Saving Defaults

Below the Display Options tabs, three buttons manage default settings:

| Button | Action |
|--------|--------|
| **Reset to Defaults** | Reset all settings to your saved defaults (or factory if none saved) |
| **Save Current as Default** | Save current settings to `~/.elidar/defaults.json` for future sessions |
| **Factory Defaults** | Reset all settings to the built-in factory defaults |

Saved defaults are loaded on startup. They include all Basic, Markers, and Classifications tab settings plus the Z Exaggeration and Color Focus sliders.

---

## Elevation Slice

Filter the point cloud by elevation to isolate terrain features:

1. Click **[Slice]** to toggle slicing on.
2. Set the direction: **Above** (show points above the cutoff) or **Below** (show points below).
3. Enter the cutoff elevation in the text field (in display units).
4. Click **[Slice]** again to toggle off and restore all points.

The colorbar updates to reflect the min/max of the visible (sliced) data.

### Keep

Click **[Keep]** to permanently remove the hidden (sliced-away) points and resample the display. This is useful when vegetation or noise obscures the terrain. Keep is undoable with **Undo**.

---

## Sliders

### Z Exaggeration (right of viewer)
Multiplies the vertical axis (1x-10x) to make subtle terrain features visible. Updates in real-time. Resets to 1x when Done is clicked.

### Color Focus (right of viewer)
Reallocates the color gradient using a power curve (0.1x-5.0x). Values above 1x give more color differentiation at high elevations; values below 1x give more differentiation at low elevations. At 1x the mapping is linear. The view re-renders when the slider is released, not while dragging.

---

## Colorbars

When both Ground and Snow/Ice classifications are visible, two vertical colorbars appear side-by-side:
- Left bar: Ground colormap (e.g. Turbo) with "Elev (ft)" title
- Right bar: Snow/Ice colormap (e.g. Ice) with min/max labels

The colorbars share the same elevation range for consistent comparison.

---

## Surface Mesh

Check **Show Surface** in Display Options > Basic to replace the point cloud with a continuous triangulated surface. This uses 2D Delaunay triangulation (via `scipy.spatial.Delaunay`) to connect the points into a mesh, draping the Z values over the resulting triangles.

- Each classification gets its own mesh with its own colormap, matching the point cloud coloring.
- The surface rebuilds when toggled on, when classifications are toggled, and on zoom/re-render.
- Point selection still works -- clicking on the surface selects the nearest vertex (which is an original LiDAR point).
- Z exaggeration updates the surface in real-time along with the points.
- Unchecking the box returns to the normal point cloud view.

This is useful when zoomed in, where gaps between points make it hard to see terrain shape. The mesh fills in between returns to show a continuous terrain surface.

---

## Result Fields

After selecting a point (manually, via Auto Peak, or via saddle analysis):

| Field | Description |
|-------|-------------|
| Elev | Elevation in the current display unit |
| Unit | Current display unit (ft, ft (US survey), m) |
| Lat | Latitude in degrees |
| Lon | Longitude in degrees |
| Class | ASPRS classification name and code, e.g. "Ground (2)" |
| CRS | Coordinate reference system name from the source file |
| Type | How the point was selected (Manual, Peak, Saddle) |

Pressing **[Done]** automatically adds the result to the Results tab table.

---

## Results Tab

### Peak Metadata
Fields at the top of the tab for the peak being analyzed:
- **Peak Name**: Defaults to the rounded elevation if left blank.
- **LoJ ID**: List of John identifier. Defaults to `<LoJ_ID>` in the export if blank.
- **Source**: Data source identifier. Defaults to `<Source>` in the export if blank.

### Results Table
Each accepted result appears as a row with columns: star (designation), Type, Elevation, Lat, Lon, Class, Color, Note.

- The **star** column contains radio buttons to designate one row as the canonical Peak and one as the Saddle.
- Only one Peak and one Saddle can be designated at a time.
- Results typed "Peak" or "Saddle" during selection are auto-designated if no designation exists yet.
- The **Color** column has a dropdown per row for choosing a marker color. Colors cycle through a default palette (red, lime, cyan, magenta, yellow, orange, white, pink).

Click empty space below the rows to deselect.

### Row Edit
Select a row to edit its Type (Peak/Saddle/Manual) and Note in the editing section below the table. **Delete** removes the selected row. **Clear All** removes all rows (with confirmation).

### Add Custom Result
Manually enter a lat/lon/elevation to add a result row with Type = "Custom". This is useful for island high points where the key col lies over open ocean with no LiDAR returns -- enter the coordinates of the saddle point manually with elevation 0. Custom rows cannot have their Type changed.

### Auto-Prominence
When both a Peak and Saddle are designated, prominence is calculated and displayed automatically.

### Export String
A pipe-delimited string is generated automatically when both designations exist:
```
PeakName|LoJ_ID|summit_lat|summit_lon|summit_elev|saddle_lat|saddle_lon|saddle_elev|Source|Notes
```
Click **Copy** to copy it to the clipboard.

### Show On Plot

Click **Show On Plot** to display result markers on the 3D viewer:
- If a row is selected, only that result is shown.
- If no row is selected, all results are shown.
- Each marker appears as a colored sphere at the point's location with a vertical line and label showing the row number, type, and elevation.
- Marker colors match the Color column in the table. Changing a color updates the plot immediately.
- Click **Clear From Plot** to remove all result markers.

### Notes
Free-form text area at the bottom. Content is included in the export string's Notes field. Notes are saved automatically when using Projects.

---

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| Z | Coarse zoom |
| F | Fine zoom |
| D / Enter | Accept selection (Done) |
| R | Reselect last Auto Peak / Saddle result |
| Escape | Reset view |

---

## Screenshot

Click **[Screenshot]** to save the current 3D view as a PNG file. The save dialog defaults to the directory containing the loaded LAZ files.

---

## Projects

The **Projects** tab lets you save and restore full sessions (files, settings, and results) across launches. Data is not stored in the project -- click Load to reload after opening a project.

### Creating a Project
Click **New Project** and enter a name. The current session state is saved immediately. Project files are stored in `~/.elidar/projects/` as individual JSON files.

### Opening a Project
Double-click a project in the list, or select it and click **Open Selected**. The GUI resets and restores the project's files, settings, and results.

### Auto-Save
Every change (file additions, setting changes, results) is saved to the active project immediately. The project banner at the top of the Analysis and Results tabs shows a green indicator (●) when saved. If a save fails, the indicator turns orange as a warning.

### Closing a Project
Click **Close Project** to deactivate auto-save and reset the GUI to its default state. The project file is not deleted.

### Deleting a Project
Select a project and click **Delete Selected** (red button). A confirmation dialog appears before deletion. This permanently removes the project file.

### Project Banner
A thin banner at the top of the Analysis and Results tabs shows the active project name with a save-status indicator, or "Current Project: None" when no project is active.

---

## Technical Notes

### CRS Handling
CRS is read from the LAZ file's VLR headers (WKT or GeoKeyDirectoryTag). Supports LAS 1.0-1.4 formats. Falls back to a DEM file if the LAZ has no CRS metadata (rare with modern data).

### Unit Handling
Distinguishes US survey foot (1200/3937 m) from international foot (0.3048 m). The difference is ~0.02 ft at 10,000 ft -- small but systematic. All internal math is in meters; display conversion uses the correct factor for the selected unit.

### Point Cloud Cleaning
Statistical outlier removal (Open3D) followed by voxel deduplication. Both operate in local meters regardless of the file's native CRS. Controlled by the Clean Data checkbox.

### Multi-Tile Support
Multiple LAZ files can be loaded simultaneously. Each is read with its own CRS, reprojected to lat/lon independently, and Z normalized to meters before merging. No separate "combine" step needed.

---

## Building a Windows Executable

ELiDAR can be packaged as a standalone Windows .exe using [Nuitka](https://nuitka.net/). The resulting executable runs on any Windows 10/11 x64 machine with no Python installation required.

### Prerequisites

- **Windows** -- the build must run on Windows (no cross-compilation)
- **Python 3.10 or 3.11** -- recommended for Open3D compatibility
- **A C compiler** -- Nuitka uses MSVC (Visual Studio Build Tools) or MinGW64. MSVC is recommended; Nuitka will offer to download MinGW64 automatically if no compiler is found.

### Steps

```bash
# 1. Install build dependencies
pip install -e ".[gui,build]"

# 2. Run the build script
python build_exe.py
```

The build takes 10-30 minutes on the first run (Nuitka compiles Python to C, then compiles the C code). Subsequent builds are faster thanks to Nuitka's compilation cache.

### Output

- `dist/ELiDAR.exe` -- a single standalone executable (expected 500MB-1GB due to VTK and Open3D)
- Double-click to launch the GUI

### Troubleshooting

- If the build fails with missing modules, check that all dependencies are installed: `pip install -e ".[gui]"`
- If the .exe crashes on launch, try building with `--standalone` instead of `--onefile` (edit `build_exe.py`) -- this produces a folder instead of a single file but avoids temp-extraction issues
- Open3D requires Python 3.10 or 3.11. If using a newer Python version, Open3D may not be installable

---

## Building a macOS App

ELiDAR can be packaged as a standalone `ELiDAR.app` using [PyInstaller](https://pyinstaller.org/). The app runs on Macs of the same architecture as the build machine with no Python installation required.

Releases get macOS builds automatically: the **macOS release build** GitHub Actions workflow (`.github/workflows/macos-release.yml`) runs when a release is published, builds the app on GitHub-hosted Apple Silicon and Intel runners (free for public repositories), launches it as a smoke test, and attaches `ELiDAR-macOS-arm64.zip` and `ELiDAR-macOS-x86_64.zip` to the release. To add the builds to an existing release, run the workflow from the Actions tab with the release's tag (the tag must include `build_macos.sh`). You only need the steps below to build on your own Mac.

### Prerequisites

- **macOS** -- the build must run on a Mac (no cross-compilation). Build on Apple Silicon for an arm64 app, on an Intel Mac for an x86_64 app.
- **Python 3.10-3.12** -- 3.12 recommended; Open3D only publishes Intel Mac wheels up to 3.12

### Steps

```bash
# 1. Create an environment and install build dependencies
python3.12 -m venv env
source env/bin/activate
pip install -e ".[gui,build]"

# 2. Run the build script
./build_macos.sh
```

The build takes a few minutes.

### Output

- `dist/ELiDAR.app` -- the application bundle (about 900MB due to VTK, Open3D and Qt)
- `dist/ELiDAR-macOS-<arch>.zip` -- the bundle zipped with `ditto` (about 250MB), ready to attach to a GitHub release. Use this zip rather than zipping the app yourself: plain `zip` can break the bundle's symlinks and code signature, and macOS then reports the app as damaged.

### Notes

- The app is ad-hoc signed but not notarized, so on first launch users have to allow it under **System Settings > Privacy & Security > Open Anyway** (see the README). Notarizing requires a paid Apple Developer account.
- Launch `dist/ELiDAR.app/Contents/MacOS/ELiDAR` from Terminal to see startup output and errors.
