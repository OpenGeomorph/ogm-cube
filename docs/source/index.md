# ogm-cube

ogm-cube defines the datacube format of OpenGeomorph and provides the tools to build, write, read
and validate datacubes. A datacube holds the layers of an area, such as optical imagery, elevation
and radar, on one common grid in a single NetCDF4/CF file, together with the provenance of every
layer.

The package is in its design phase. Today it provides the grid that every layer is placed on and
writes and reads cubes of float32 layers that describe what they represent and where they came
from; assembling cubes from rasters follows.

```{toctree}
:caption: Getting started
:maxdepth: 2

getting-started/installation
```

```{toctree}
:caption: User guide
:maxdepth: 2

user-guide/grid
user-guide/cube
```

```{toctree}
:caption: Development
:maxdepth: 2

development/index
```

```{toctree}
:caption: Reference
:maxdepth: 2

reference/format
reference/api
reference/changelog
```
