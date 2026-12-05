# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-05

### Changed

- **Breaking:** the rasters of one layer may differ in CRS and resolution, for example tiles
  from two UTM zones. `LayerInfo.source_crs` and `source_resolution` are now tuples with one
  entry per combination of CRS and resolution: `("EPSG:32632",)` instead of `"EPSG:32632"` and
  `((10.0, 10.0),)` instead of `(10.0, 10.0)`. A single value is still accepted when a
  `LayerInfo` is created. Cubes are written in format 0.2; a layer from one CRS and resolution
  is stored as in 0.1, and `open_cube` reads both versions (#51)

### Added

- `scale` and `offset` in `CubeWriter.add_layer_from_rasters`: decode the band with them instead of
  the values stored in the rasters, for products that keep them only in their catalogue (#50)

## [0.2.0] - 2026-12-04

### Added

- `flag_values` and `flag_meanings` in `LayerInfo` and `CubeWriter.add_layer_from_rasters`: mark a
  layer as classes and name them, as in CF. The format version stays 0.1 (#35)
- `acquisition_end` in `LayerInfo` and `CubeWriter.add_layer_from_rasters`: the end of the period a
  layer was acquired in, for example for a mosaic of several days (#42)

### Fixed

- `source` and `source_items` no longer store user names and passwords in URLs, access tokens in
  `/vsicurl/`, `s3://` and other non-HTTP URLs, or the directories of `file://` URLs. Cubes written
  with 0.1.0 from such sources still contain them: write them again, and replace credentials in
  files that were passed on (#38)

## [0.1.0] - 2026-11-30

### Added

- `Grid`: the grid of a cube, given by CRS, resolution and bounds, with its shape, affine transform
  and WGS84 bounding box, and the type aliases `Bounds` and `BBox` (#9)
- `CubeWriter` and `open_cube`: write named float32 layers on a `Grid` to one NetCDF4/CF file block
  by block, and read windows back, optionally with a halo; NaN marks missing values, and a file
  appears only once it is complete (#13)
- `LayerInfo`: what a layer represents and where its values came from, with required and optional
  fields; URLs are stored without query string, absolute paths as file name only (#15)
- Every cube records its format version 0.1, the ogm-cube version, its creation time, and UUIDs for
  the cube and each layer; `open_cube` rejects other formats and files lacking a required attribute
  (#15, #26)
- `CubeWriter.add_layer_from_rasters`: reproject one band of local rasters onto the grid and write
  it as a layer, block by block and only where each raster reaches the grid; nodata becomes NaN,
  band scale and offset are applied, and source CRS, resolution and files are recorded (#23)
- `file_sha256`: the SHA-256 of a cube file, to tie a result to exactly these bytes (#25)
- `validate`: check a cube and report every problem at once, with format, layers, structure,
  pixels holding data and infinite values per layer, and the file's SHA-256 (#26)
- Documentation at https://opengeomorph.github.io/ogm-cube/ with installation, user guide,
  specification of the cube format and API reference (#11, #15, #20)

[Unreleased]: https://github.com/OpenGeomorph/ogm-cube/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/OpenGeomorph/ogm-cube/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/OpenGeomorph/ogm-cube/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/OpenGeomorph/ogm-cube/releases/tag/v0.1.0
