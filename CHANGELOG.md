# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Project scaffold: package layout, pre-commit checks, CI, dependency audit and documentation build (#4)
- `Grid`: the target grid given by the caller, with its shape, affine transform and WGS84 bounding box, and the
  type aliases `Bounds` and `BBox` (#9)
- Documentation with installation, a user guide for `Grid`, development notes, the API reference
  and this changelog (#11)
- `CubeWriter` and `open_cube`: write named float32 layers on a `Grid` to one NetCDF4/CF file block
  by block, and read windows back, optionally with a halo; NaN marks missing values (#13)
- `LayerInfo`: what a layer represents and where its values came from, with required and optional
  fields; URLs are stored without query string, absolute paths as file name only (#15)
- Every cube records its format version, the ogm-cube version, its creation time, and UUIDs for the
  cube and each layer (#15)
- Specification of the cube format, version 0.1, in the documentation (#15)
- The documentation is published at https://opengeomorph.github.io/ogm-cube/ (#20)
- `CubeWriter.add_layer_from_rasters`: reproject one band of local rasters onto the grid and write
  it as a layer, block by block and only where each raster reaches the grid; nodata becomes NaN,
  band scale and offset are applied, and source CRS, resolution and files are recorded (#23)
- `file_sha256`: the SHA-256 of a cube file, to tie a result to exactly these bytes (#25)
- `validate`: check a cube and report every problem at once, with format, layers, structure,
  pixels holding data and infinite values per layer, and the file's SHA-256 (#26)

### Changed

- rasterio is a runtime dependency (#23)
- `CubeWriter.add_layer` takes a `LayerInfo` instead of `units`, and `Cube.layers` returns
  `LayerInfo` objects instead of units (#15)
- `open_cube` rejects files without a supported `ogm_cube_format`, including cubes written before
  this change (#15)
- `open_cube` raises `ValueError` when `cube_id`, `ogm_cube_version`, a `layer_id` or part of the
  grid is missing, instead of `AttributeError` or `KeyError` (#26)
