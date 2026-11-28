# Writing and reading a cube

A cube is one NetCDF4 file that follows the CF conventions. It holds named layers on one
{class}`~ogm_cube.Grid`, each a float32 variable with its physical units. GIS software that reads
NetCDF through GDAL, such as QGIS, opens every layer directly.

## Writing

{class}`~ogm_cube.CubeWriter` writes a cube block by block, so a cube never has to fit into memory
as a whole:

```python
import numpy as np

from ogm_cube import CubeWriter, Grid, Window

grid = Grid("EPSG:32633", (10.0, 10.0), (500_000.0, 4_964_000.0, 536_000.0, 5_000_000.0))

with CubeWriter("area.nc", grid) as cube:
    cube.add_layer("dem", units="m")
    cube.add_layer("B04", units="1")
    for row in range(0, grid.height, 512):
        height = min(512, grid.height - row)
        block = Window(row, 0, height, grid.width)
        cube.write("dem", block, np.zeros((height, grid.width)))
```

A {class}`~ogm_cube.Window` is any rectangle of pixels, given as `row, col, height, width` from the
top-left pixel. Blocks do not have to be whole rows, and a layer can be written in any order.
Pixels that are never written hold the fill value, NaN.

The file appears only when the `with` block ends without an error. Until then the data go into
`area.nc.partial`; if writing fails, that file is removed and an existing `area.nc` stays as it
was.

## Reading

{func}`~ogm_cube.open_cube` opens a cube for reading:

```python
from ogm_cube import Window, open_cube

with open_cube("area.nc") as cube:
    cube.grid  # the Grid the cube was written on
    cube.layers  # {"dem": "m", "B04": "1"}
    data = cube.read(["dem", "B04"], Window(0, 0, 256, 256))
```

{meth}`~ogm_cube.Cube.read` returns a float32 array of shape `(layers, height, width)`, with the
layers in the order they were asked for.

Each process opens the file on its own, so several processes can read one cube at the same time.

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
