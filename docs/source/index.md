# ogm-cube

ogm-cube defines the datacube format of OpenGeomorph and provides the tools to build, write, read
and validate datacubes. A datacube holds the layers of an area, such as optical imagery, elevation
and radar, on one common grid in a single NetCDF4/CF file, together with the provenance of every
layer.

The package is in alpha, and its API may still change. It builds layers from rasters at any path
GDAL can open, local or on a web server, writes and reads cubes with the description and source of
every layer, and validates them.

```{image} _static/cube.svg
:alt: CubeWriter puts rasters in any CRS onto a Grid as layers described by LayerInfo and writes one NetCDF4/CF cube file, which open_cube reads by window, validate checks and file_sha256 fingerprints.
```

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
