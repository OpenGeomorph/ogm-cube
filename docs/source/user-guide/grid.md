# The grid

Every layer of a datacube is placed on one common grid. The caller always chooses that grid:
ogm-cube reprojects and resamples layers onto it, but never picks a projection, resolution or
extent on its own.

A {class}`~ogm_cube.Grid` has three parts:

crs
: The coordinate reference system, given as anything
  {meth}`pyproj.crs.CRS.from_user_input` accepts, such as `32633`, `"EPSG:32633"` or a
  {class}`pyproj.crs.CRS`.

resolution
: The pixel size `(x, y)` in the units of the CRS. The two values may differ.

bounds
: The extent `(left, bottom, right, top)` in the units of the CRS.

```python
from ogm_cube import Grid

grid = Grid("EPSG:32633", (10.0, 10.0), (500_000.0, 4_964_000.0, 536_000.0, 5_000_000.0))

grid.shape  # (3600, 3600), as (height, width)
grid.transform  # Affine(10.0, 0.0, 500000.0, 0.0, -10.0, 5000000.0)
```

## Bounds are pixel edges

The bounds are the outer edges of the outer pixels, not the centres of the outer pixels. The
{attr}`~ogm_cube.Grid.transform` maps a pixel `(column, row)` to the top-left corner of that pixel,
the convention GDAL and rasterio use as well.

## The extent is a whole number of pixels

Along each axis, the extent must be a whole number of pixels. A grid that does not fit is rejected
rather than silently enlarged, and the error names the ends that would fit:

```python
Grid("EPSG:32633", (10.0, 10.0), (0.0, 0.0, 1001.0, 1000.0))
# ValueError: extent along x (1001) is not a whole number of pixels of 10;
#             an end of 1000 or 1010 would fit
```

Small floating-point differences, such as `0.1 * 3` instead of `0.3`, are tolerated.

## Bounds and BBox

Two type aliases keep the two kinds of extent apart:

| Alias | Order | Units |
|---|---|---|
| {data}`~ogm_cube.Bounds` | `(left, bottom, right, top)` | units of the grid's CRS |
| {data}`~ogm_cube.BBox` | `(west, south, east, north)` | WGS84 degrees |

## The bounding box in WGS84

{attr}`~ogm_cube.Grid.bbox_wgs84` gives the smallest box in WGS84 degrees that contains the whole
grid, for example to search a catalogue for data covering it.

```python
grid.bbox_wgs84  # (west, south, east, north)
```

A straight edge in a projected CRS is curved in WGS84. The box is therefore computed from points
along every edge, not only from the corners. Transforming the two corners alone gives a box that is
too small: about 100 m for a 36 km grid at 45° N, but about 9 km at 70° N.

Two special cases:

- A grid that crosses the antimeridian gets a box with `west` greater than `east`.
- A grid that contains a pole reaches latitude 90 there, and its box spans all longitudes.

A grid that is already in WGS84 returns its own bounds.
