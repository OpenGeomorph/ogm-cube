# ogm-cube <img src="https://github.com/OpenGeomorph/ogm-cube/raw/main/docs/logo.svg" align="right" height="139" alt="ogm-cube logo" />

[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](https://github.com/OpenGeomorph/ogm-cube/blob/main/LICENSE)
[![Status: alpha](https://img.shields.io/badge/status-alpha-lightgrey)](https://github.com/OpenGeomorph/ogm-cube#current-state)
[![CI](https://github.com/OpenGeomorph/ogm-cube/actions/workflows/ci.yml/badge.svg)](https://github.com/OpenGeomorph/ogm-cube/actions/workflows/ci.yml)

## About

ogm-cube defines the datacube format of OpenGeomorph and provides the tools to build, write, read and validate
datacubes. A datacube holds the layers of an area, such as optical imagery, elevation and radar, on one common grid
in a single file, together with the provenance of every layer.

## Current state

**Alpha.** Version 0.3.0 builds layers from rasters at any path GDAL can open, local or on a web server, writes and
reads cubes with the description and source of every layer, and validates them. The API may still change before
1.0. Embedding cubes are not specified yet.

## Scope

* Define the datacube format, for data cubes and, planned, for embedding cubes
* Assemble a datacube from local rasters onto a grid given by the caller
* Write, read and validate datacubes, with the provenance stored in the file

Out of scope:

* Searching and downloading data (ogm-fetch)
* Model-specific encoding of the data
* Computing embeddings (ogm-embed)

## Installation

```bash
uv add "ogm-cube @ git+https://github.com/OpenGeomorph/ogm-cube@v0.3.0"
```

Without `@v0.3.0`, the latest state of `main` is installed.

## Usage

```python
from ogm_cube import CubeWriter, Grid, Window, open_cube, validate

grid = Grid("EPSG:32633", (10.0, 10.0), (500_000.0, 4_990_000.0, 510_000.0, 5_000_000.0))

with CubeWriter("area.nc", grid) as cube:
    cube.add_layer_from_rasters(
        "dem",
        ["dem.tif"],  # any local raster with a CRS
        long_name="Surface elevation",
        units="m",
        source="copernicus-dem-glo30",
        resampling="bilinear",
    )

report = validate("area.nc")
print(report.passed, report.valid_fractions)

with open_cube("area.nc") as cube:
    elevation = cube.read(["dem"], Window(0, 0, 256, 256))  # shape (1, 256, 256)
```

## Part of OpenGeomorph

ogm-cube is the common format between the OpenGeomorph libraries: ogm-fetch builds datacubes with it, ogm-embed
reads them and writes embedding cubes.
See [OpenGeomorph](https://github.com/OpenGeomorph) for all packages.

## Links

* [Documentation](https://opengeomorph.github.io/ogm-cube/)
* [Changelog](https://github.com/OpenGeomorph/ogm-cube/blob/main/CHANGELOG.md)
* [How to cite](https://github.com/OpenGeomorph/ogm-cube/blob/main/CITATION.cff)
* [Contributing](https://github.com/OpenGeomorph/.github/blob/main/CONTRIBUTING.md)
* License: GNU General Public License v3.0 or later
  ([GPL-3.0-or-later](https://github.com/OpenGeomorph/ogm-cube/blob/main/LICENSE))
