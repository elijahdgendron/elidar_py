# ELiDAR Tutorial

A step-by-step guide to finding peak and saddle elevations and calculating topographic prominence using ELiDAR.

---

## Getting Started

### Installing (if not using .exe)

```bash
cd elidar_py
python -m venv env
source env/bin/activate       # Linux/Mac
# env\Scripts\activate        # Windows
pip install -e ".[gui]"
```

### Launching

```bash
elidar          # or: python -m elidar
```

The first launch may take a minute or two while libraries initialize. Subsequent launches are faster.

### Getting LiDAR Data

Download LAS/LAZ files for your area of interest from a public LiDAR portal:

- **Colorado**: https://coloradohazardmapping.com/lidarDownload
- **Washington**: https://lidarportal.dnr.wa.gov/
- **USGS 3DEP (nationwide)**: https://apps.nationalmap.gov/downloader/

You only need the LAZ/LAS file. ELiDAR reads the coordinate reference system directly from the file header.

---

## Workflow: Finding Prominence

This tutorial walks through a typical session: loading data, finding a peak, finding its key saddle, and exporting the result.

### 1. Load Your Data

1. Click **Add Files** (for specific files) or **Add Folder** (to load all LAZ/LAS files in a directory).
2. (Dev) Leave **Use tile center** checked unless you need to target a specific coordinate.
3. (Dev) Set the **Search Radius** to control how much of the data to load. The default (0.05 degrees) covers roughly a 5 km area. Use a smaller radius for faster loading or a larger one to see more terrain.
4. Click **Load**.

The 3D viewer will display the point cloud colored by elevation. The red text "CLICK TO DOWNSELECT" means the view is subsampled for performance -- you'll need to zoom in before making precise selections.

### 2. Orient Yourself

- **Left-drag** to orbit the terrain (locked to the vertical axis).
- **Mouse wheel** to zoom the camera.
- **Middle-drag** to pan.
- Click **3D** to reset to an isometric view, or **Top** for a map-style overhead view.

Use the **Z Exaggeration** slider (right side) to amplify vertical relief. This makes subtle ridges and saddles easier to see. It resets to 1x when you accept a selection.

### 3. Find the Peak

**Option A -- Auto Peak:**
Click **Auto Peak** in the toolbar. ELiDAR finds the highest visible point and highlights it with a magenta marker.

**Option B -- Manual selection:**
Click directly on the point you want. The yellow status text shows the classification, coordinates, and elevation of your selection.

Either way, the point is now your active selection.

### 4. Zoom In

The initial view is usually subsampled. Zoom in to get full-resolution data around your selection:

- Press **Z** (or click **Zoom**) for a coarse zoom (default 2x).
- Press **F** (or click **Fine**) for a smaller zoom (default 1.3x).

Repeat until the status text changes from red "CLICK TO DOWNSELECT" to green "CLICK TO SELECT OR DOWNSELECT". This occurs when the number of points in the FOV falls below the maximum point limit, and all returns are being rendered.

If Auto Peak is available at full resolution, click it again to find the true highest point in the zoomed view. Note that this may not be the point you want to select. Look at additional data classifications, for cairns/man-made monuments, erronious returns, and reference pictures/satellite imagery.

### 5. Accept the Peak

Press **D** (or click **Done**) to accept your selection. This:
- Records the point in the **Results** tab.
- Resets the view to the full point cloud.
- Shows a labeled marker at the accepted point.

The result automatically appears in the Results table on the **Results** tab.

### 6. Find the Saddle

**Option A -- Auto Saddle:**
Click **Auto Saddle**. ELiDAR builds a Delaunay triangulation, identifies the two most prominent peaks, and traces the minimax path between them. The key col (saddle) is highlighted with a magenta marker, and the path is shown in cyan.

This works best when the view contains two clear peaks with a saddle between them.

**Option B -- Manual Saddle:**
If Auto Saddle picks the wrong peaks, use Manual Saddle:
1. Click **Manual Saddle** (it stays pressed).
2. Click a point on or near Peak A.
3. Click a point on or near Peak B.
4. ELiDAR automatically finds the saddle between them.

You don't need to click the exact summits -- any points on opposite sides of the saddle converge to the same col.

### 7. Zoom, Verify, and Accept the Saddle

Just like the peak:
1. Zoom in with **Z** / **F** to reach full resolution.
2. Press **D** to accept.

If you accidentally click away from the auto-found point, press **R** (Reselect) to restore it.

### 8. Review Results

Switch to the **Results** tab. You should see your accepted points in the table.

**Designate the peak and saddle:**
- In the **star** column, click the triangle-up radio button on the peak row.
- Click the triangle-down radio button on the saddle row.

If your results were typed "Peak" and "Saddle" during selection, they may be auto-designated already.

**Prominence** appears automatically below the table once both are designated.

### 9. Fill in Metadata and Export

At the top of the Results tab:
- **Peak Name**: Enter the peak name (defaults to the rounded elevation if left blank).
- **LoJ ID**: Enter the List of John ID if known.
- **Source**: Enter a data source identifier.

The **export string** at the bottom auto-generates in pipe-delimited format:
```
PeakName|LoJ_ID|summit_lat|summit_lon|summit_elev|saddle_lat|saddle_lon|saddle_elev|Source|Notes
```

This is the format preferred by John Kirk for ingestion by LoJ. If submitting to LoJ, email a list of these strings to him directly.

Click **Copy** to copy it to your clipboard.

---

## Tools Reference

### Slice

Filter the point cloud by elevation to isolate terrain features:

1. Click **Slice** (it toggles on).
2. Set the direction: **Above** (show points above the cutoff) or **Below** (show points below).
3. Type the cutoff elevation in the text field (in display units).
4. The view updates to hide the filtered points.

Click **Slice** again to toggle it off and restore all points.

Click **Keep** to permanently remove the hidden points and resample the display. This is useful when vegetation or noise obscures the terrain. Keep is undoable with **Undo**.

### Measure

Click **Measure**, then click two points. A line is drawn between them with horizontal and vertical distances annotated. Multiple measurements can be active at once.

### Color Focus

The **Color Focus** slider (right side of viewer) reallocates the color gradient:
- Values above 1.0x give more color differentiation at high elevations (useful for picking out summit details).
- Values below 1.0x give more differentiation at low elevations.
- 1.0x is linear (default).

Drag and release the slider -- the view re-renders when you let go.

### Undo / Redo

Each overlay operation (Auto Peak, Auto Saddle, Manual Saddle, Measure, Done, Keep) pushes a snapshot. Click **Undo** / **Redo** in the toolbar to step through the history.

### Screenshot

Click **Screenshot** to save the current 3D view as a PNG file.

### Surface Mesh

Check **Show Surface** in Display Options > Basic to replace the point cloud with a continuous triangulated surface. This connects the LiDAR returns into a mesh using Delaunay triangulation, filling in the gaps between points to show a continuous terrain.

- Each classification gets its own mesh with its own colormap.
- Point selection still works -- clicking the surface selects the nearest original LiDAR point.
- The surface updates with Z exaggeration, classification toggles, and zoom.
- Useful when zoomed in close, where individual point spacing makes terrain shape hard to read.

### Custom Result

The **Add Custom Result** section on the Results tab lets you manually enter a latitude, longitude, and elevation to add a result row. The row is assigned Type = "Custom" (which cannot be changed).

This is designed for island high points where the key col lies over open ocean with no LiDAR returns. Enter the estimated saddle coordinates with elevation 0 to complete the prominence calculation.

---

## Display Options

### Basic Tab

| Option | Description | Default |
|--------|-------------|---------|
| Coarse Zoom | Zoom factor for the Zoom button | 2.0x |
| Fine Zoom | Zoom factor for the Fine button | 1.3x |
| Display In | Elevation units: Feet, Feet (US Survey), or Meters | Feet |
| Point Size | LiDAR point rendering size (1--20) | 10 |
| Max Points | Max points per classification to display (1k--500k) | 50k |
| Background | Viewer background color | Black |
| Show Markers | Toggle overlay markers (selections, paths, labels) | On |
| Show Surface | Switch between point cloud and triangulated surface mesh | Off |
| Force Unit | Override CRS-based unit detection | Auto |

### Classifications Tab

After loading data, shows each LiDAR classification found in the file:

- **Checkbox**: Toggle visibility (applies instantly).
- **Colormap dropdown**: Choose a per-class color scale.

By default, only surface classes (Ground, Snow/Ice) are visible. Toggle other classes on to see vegetation, buildings, etc.

### Colors Tab

Customize overlay colors for picks, markers, paths, and measurement lines.

---

## Colormaps

| Name | Description |
|------|-------------|
| Jet | Classic rainbow (blue-cyan-green-yellow-red) |
| Turbo | Improved rainbow with better perceptual uniformity |
| Winter | Cool tones (blue to green) |
| Ice | Gray to steel blue to frost white |
| Greyscale | Black to white |
| BR | Blue to red |
| Forest | Dark green to bright canopy green (for vegetation) |

---

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| Z | Coarse zoom |
| F | Fine zoom |
| D / Enter | Accept selection (Done) |
| R | Reselect last auto-found point |
| Escape | Cancel and reset view |

