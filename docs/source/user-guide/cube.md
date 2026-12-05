# Writing and reading a cube

A cube is one NetCDF4 file that follows the CF conventions. It holds named layers on one
{class}`~ogm_cube.Grid`, each a float32 variable that states what it represents and where its
values came from. GIS software that reads NetCDF through GDAL, such as QGIS, opens every layer
directly and shows that information as metadata. The structure of the file is described in
{doc}`../reference/format`.

## Describing a layer

Every layer is added with a {class}`~ogm_cube.LayerInfo`:

```python
from ogm_cube import LayerInfo

dem = LayerInfo(
    long_name="Surface elevation",
    units="m",
    source="copernicus-dem-glo30",
    source_crs=("EPSG:4326",),
    source_resolution=((1 / 3600, 1 / 3600),),
    resampling="bilinear",
    standard_name="surface_altitude",
    vertical_datum="EGM2008",
)
```

The first six fields are required, and ogm-cube checks them:

long_name, units
: What the values are and their physical units.

source, source_crs, source_resolution
: The product or file the values come from, its CRS and its pixel size `(x, y)` in the units of
  that CRS. A source coarser than the grid has been resampled to a finer resolution than it
  really has; tools that compute terrain indices need `source_resolution` to notice that. Sources
  in several CRS or resolutions, such as tiles from two UTM zones, give one entry each, in the
  same order: `source_crs=("EPSG:32632", "EPSG:32633")` with
  `source_resolution=((10, 10), (10, 10))`. These fields only record where the values came from;
  the pixels of every layer lie on the grid of the cube. A single CRS and a single pair are
  accepted as well and stored as tuples.

resampling
: How the source was brought onto the grid: one of {data}`~ogm_cube.RESAMPLING`, or `"none"`
  when it already lay on the grid.

The other fields are stored when given: `standard_name` from the CF standard name table,
`platform`, `instrument`, `band`, `wavelength` and `bandwidth` in nm, `polarisation`,
`vertical_datum`, `acquisition_time`, `acquisition_end` and `source_items`. Which of them a layer must
have depends on whoever reads the cube, not on ogm-cube: a layer can hold anything, from reflectance
to slope.

A mosaic of several days has no single acquisition time. Give the first as `acquisition_time` and the
last as `acquisition_end`, and the images it is made of as `source_items`.

If a source failed while a layer was written, set `incomplete`, for example to
`"source failed: timeout"`. Missing values in that layer then mean an outage, not missing coverage.

A URL in `source` or `source_items` is stored without user name, password and query string, so that
credentials and the access tokens of signed URLs do not end up in the file. This also holds for a URL
inside a GDAL path such as `/vsicurl/https://…`, which is stored as the URL alone. An absolute path,
the URL of a local file (`file://…`) and any other GDAL `/vsi…` path are stored as the file name only.

Other text is stored as given. This includes GDAL subdataset names such as `NETCDF:"C:/…/a.nc":dem`
and the text in `incomplete`, so keep credentials and private paths out of them.

## Writing

{class}`~ogm_cube.CubeWriter` writes a cube block by block, so a cube never has to fit into memory
as a whole:

```python
import numpy as np

from ogm_cube import CubeWriter, Grid, Window

grid = Grid("EPSG:32633", (10.0, 10.0), (500_000.0, 4_964_000.0, 536_000.0, 5_000_000.0))

with CubeWriter("area.nc", grid) as cube:
    cube.add_layer("dem", dem)
    for row in range(0, grid.height, 512):
        height = min(512, grid.height - row)
        block = Window(row, 0, height, grid.width)
        cube.write("dem", block, np.zeros((height, grid.width)))
```

The layer name is an identifier chosen freely; it must be unique in the file. A
{class}`~ogm_cube.Window` is any rectangle of pixels, given as `row, col, height, width` from the
top-left pixel. Blocks do not have to be whole rows, and a layer can be written in any order.
Pixels that are never written hold the fill value, NaN.

## Building a layer from rasters

{meth}`~ogm_cube.CubeWriter.add_layer_from_rasters` reprojects one band of rasters onto the grid
and writes it as a layer:

```python
with CubeWriter("area.nc", grid) as cube:
    cube.add_layer_from_rasters(
        "dem",
        ["tiles/N44E014.tif", "tiles/N44E015.tif"],
        long_name="Surface elevation",
        units="m",
        source="copernicus-dem-glo30",
        resampling="bilinear",
        vertical_datum="EGM2008",
    )
```

The resampling method is always given explicitly: which one fits depends on what the layer holds,
`nearest` or `mode` for classes, `bilinear`, `cubic` or `average` for continuous values. `"none"`
copies pixels unchanged and is only accepted for rasters that lie exactly on the pixels of the
grid.

A raster can be any path GDAL can open: a local file, or a path of a GDAL virtual file system. A
cloud-optimised GeoTIFF on a web server is read in place with `/vsicurl/`, and only the parts that
cover the grid are transferred:

```python
cube.add_layer_from_rasters(
    "dem",
    ["/vsicurl/https://example.org/dem/N44E014.tif"],
    long_name="Surface elevation",
    units="m",
    source="copernicus-dem-glo30",
    resampling="bilinear",
)
```

Credentials and the query string of a URL, such as an access token, are not stored in
`source_items`.

The rasters of one layer can differ in CRS and resolution, for example tiles from two UTM zones;
each is brought onto the grid on its own. Where they overlap, a later raster replaces an earlier
one. `source_crs`, `source_resolution` and `source_items` are taken from the files.

Each raster is processed only where it reaches the grid, block by block, so memory stays bounded
even for a global raster on a large grid. The coordinate transformation is exact, and the
resampling kernel is the same for every block, so the result does not depend on how the work is
split.

A raster's nodata value becomes NaN. A raster that declares no nodata value has data in every
pixel: a 0 in a class map stays the class 0. Scale and offset stored with the band are applied
after resampling, so a band stored as integers with a scale factor arrives as physical values.

Some products keep scale and offset in their catalogue, not in the raster. `scale` and `offset`
replace the stored values; each one given replaces its counterpart, the other stays as stored.
For a Sentinel-2 L2A band of processing baseline 04.00 or later, whose catalogue states an offset
of −1000 digital numbers:

```python
cube.add_layer_from_rasters(
    "B04",
    ["B04_10m.tif"],
    long_name="Sentinel-2 MSI B04 surface reflectance",
    units="1",
    source="sentinel-2-l2a",
    resampling="bilinear",
    scale=0.0001,
    offset=-0.1,
)
```

ogm-cube only decodes stored numbers this way. It converts no values otherwise, for example from
linear backscatter to dB; that is left to whoever uses the cube. The scale and offset applied are
not stored in the cube.

## Layers of classes

A layer can hold classes instead of measurements, for example a land cover map or the scene
classification of Sentinel-2, which marks clouds and shadows. `flag_values` and `flag_meanings` say
so and name the classes:

```python
with CubeWriter("area.nc", grid) as cube:
    cube.add_layer_from_rasters(
        "SCL",
        ["SCL_20m.jp2"],
        long_name="Sentinel-2 scene classification",
        units="1",
        source="sentinel-2-l2a",
        resampling="nearest",
        flag_values=(3, 4, 5, 6, 8, 9),
        flag_meanings=(
            "cloud_shadow",
            "vegetation",
            "not_vegetated",
            "water",
            "cloud_medium_probability",
            "cloud_high_probability",
        ),
    )
```

Both are given together, one name per value. A name is a single word, as CF requires. The layer
stays float32, and a missing value stays NaN, so it needs no class. ogm-cube does not check that
every pixel holds one of the classes; the example names only some of them.

The quality of an observation is stored in the same way, as a layer of its own. GDAL and QGIS show
the two attributes with the other metadata of the layer; they do not label the pixels with them.

## Finishing a cube

The file appears only when the `with` block ends without an error. Until then the data go into
`area.nc.partial`; if writing fails, that file is removed and an existing `area.nc` stays as it
was.

## Reading

{func}`~ogm_cube.open_cube` opens a cube for reading:

```python
from ogm_cube import Window, open_cube

with open_cube("area.nc") as cube:
    cube.grid  # the Grid the cube was written on
    cube.layers["dem"].source_resolution  # ((0.0002777..., 0.0002777...),)
    data = cube.read(["dem"], Window(0, 0, 256, 256))
```

{meth}`~ogm_cube.Cube.read` returns a float32 array of shape `(layers, height, width)`, with the
layers in the order they were asked for. `cube.layers` gives the {class}`~ogm_cube.LayerInfo` of
every layer, in the order the layers were added.

Each process opens the file on its own, so several processes can read one cube at the same time.

## Identifiers and versions

Every cube gets a new `cube_id` and every layer a new `layer_id` when it is written, both UUIDs.
Other cubes, for example embedding cubes computed from this one, use them to refer to exactly
these layers; a layer name like `dem` cannot do that, since many cubes have one.

Every cube also records the format version and the version of ogm-cube that wrote it. A cube in a
format version this package does not read is rejected with an error rather than misread.

Because of the identifiers and the creation time, writing the same data twice gives two different
files; the order of writing and the library versions can change the bytes as well. To compare cubes,
compare their values and layer information, not their checksums.

## Checking a cube

{func}`~ogm_cube.validate` checks a written cube and reports every problem it finds, not only the
first:

```python
from ogm_cube import validate

report = validate("area.nc")
report.passed  # True if every check passed
for check in report.failed:
    print(check.layer, check.name, check.detail)
```

format
: The file opens as a cube: a supported format version, the grid, and the required attributes of
  the cube and of every layer. If this fails, the report holds only this check, since every other
  check needs an open cube.

layers
: The cube has at least one layer.

structure
: Each layer is a float32 variable on the dimensions `y` and `x`, with NaN as fill value and the
  grid mapping of the cube, as {class}`~ogm_cube.CubeWriter` writes it.

valid_pixels
: At least one pixel of the layer holds data. A layer marked `incomplete` names the reason in the
  detail.

finite
: No pixel is infinite. Missing values are NaN; an infinite value is neither data nor missing.

How much of a layer must hold data depends on what the cube is used for, so `validate` sets no
threshold. `report.valid_fractions` gives the share of pixels holding data per layer for a
threshold of your own. Each layer is read block by block, so checking a large cube needs little
memory.

`report.sha256` is the hash of the file that was checked; see the next section.

## Checksums

{func}`~ogm_cube.file_sha256` gives the SHA-256 of a file:

```python
from ogm_cube import file_sha256

file_sha256("area.nc")  # '3f5a…', 64 hexadecimal digits
```

The hash ties a result to exactly these bytes, for example the report of
{func}`~ogm_cube.validate` recorded in an index: if the file is replaced or changed, the hash no
longer matches and the result no longer applies. The cube does not store its own hash; whoever
needs it keeps it. As said above, two cubes written from the same data have different hashes.

## Reading with a halo

Methods that look at the neighbourhood of a pixel, such as terrain indices with a radius, need
pixels beyond the edge of the window. `halo` widens the window by that many pixels on every side:

```python
with open_cube("area.nc") as cube:
    data = cube.read(["dem"], Window(0, 0, 256, 256), halo=16)  # shape (1, 288, 288)
```

Where the halo reaches beyond the edge of the cube, the pixels are NaN, so the edge is never
mistaken for real data.

## Missing values

The fill value is NaN ({data}`~ogm_cube.FILL_VALUE`). It cannot collide with a measured value: an
elevation of 0 m or a reflectance of 0 stays distinguishable from a pixel without data. Replacing
NaN with 0 before computing with the values loses exactly that distinction.
