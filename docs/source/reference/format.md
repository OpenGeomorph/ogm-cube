# Cube format, version 0.2

This page specifies the file that {class}`~ogm_cube.CubeWriter` writes and {func}`~ogm_cube.open_cube`
reads. A reader that does not use ogm-cube can rely on it. A new optional attribute that a reader can
ignore leaves the version in `ogm_cube_format` as it is; every other change to the format raises it.

Version 0.2 differs from 0.1 in one point: a layer can come from sources in several CRS and
resolutions, and `source_crs` and `source_resolution` then hold one entry per combination. A layer
from one CRS and resolution is stored as in 0.1. ogm-cube reads both versions.

## Container

One NetCDF4 file (HDF5-based) following the CF conventions 1.11 and the ACDD conventions 1.3.

## Dimensions and coordinates

| Name | Type | Content |
|---|---|---|
| `y` | dimension | rows, from top to bottom |
| `x` | dimension | columns, from left to right |
| `y` | float64 variable on `y` | y of the pixel centres |
| `x` | float64 variable on `x` | x of the pixel centres |

The coordinate variables have `standard_name` `projection_y_coordinate`/`projection_x_coordinate`
and the units of the CRS (`m` for metres), or `latitude`/`longitude` with `degrees_north`/
`degrees_east` for a geographic CRS.

## Grid mapping

A scalar int32 variable `spatial_ref` holds the CRS:

| Attribute | Content |
|---|---|
| CF grid mapping attributes | as produced by `pyproj.CRS.to_cf()`, including `crs_wkt` |
| `spatial_ref` | the CRS as WKT, read by GDAL |
| `GeoTransform` | the six GDAL transform coefficients, separated by spaces |

`GeoTransform` is the exact grid: the top-left corner of the top-left pixel and the pixel size.
The pixel-centre coordinates are derived from it.

## Global attributes

| Attribute | Content |
|---|---|
| `Conventions` | `CF-1.11, ACDD-1.3` |
| `ogm_cube_format` | format version, `0.2` |
| `ogm_cube_version` | version of ogm-cube that wrote the file |
| `date_created` | UTC time of writing, ISO 8601, e.g. `2026-11-29T09:12:03Z` |
| `history` | one line per writing step, e.g. `2026-11-29T09:12:03Z written by ogm-cube 0.1.0` |
| `cube_id` | UUID, new for every file |

## Layers

Every other variable is a layer: float32 on `(y, x)`, `_FillValue` NaN, zlib compression level 4,
chunks of 256 × 256 pixels (smaller for smaller grids), `grid_mapping = "spatial_ref"`.
A layer name starts with a letter and contains only letters, digits and underscores; `x`, `y` and
`spatial_ref` are reserved.

### Required attributes

| Attribute | Type | Content |
|---|---|---|
| `long_name` | text | what the values are |
| `units` | text | UDUNITS units, e.g. `m`, `1`, `dB` |
| `source` | text | product or file name; URLs without credentials and query, absolute paths as file name |
| `source_crs` | text, or list of text | CRS of the sources: `EPSG:<code>` for an exact EPSG match, otherwise WKT; a list for sources in several CRS or resolutions |
| `source_resolution` | float64, two per entry of `source_crs` | pixel size `(x, y)` of the sources in the units of the CRS at the same position |
| `resampling` | text | one of `none`, `nearest`, `bilinear`, `cubic`, `cubic_spline`, `lanczos`, `average`, `mode`, `min`, `max`, `med`, `sum`, `rms` |
| `layer_id` | text | UUID, new for every layer written |

### Optional attributes

| Attribute | Type | Content |
|---|---|---|
| `standard_name` | text | CF standard name |
| `platform` | text | satellite or aircraft (ACDD) |
| `instrument` | text | sensor (ACDD) |
| `band` | text | band name of the sensor |
| `wavelength` | float64 | central wavelength in nm |
| `bandwidth` | float64 | width of the band in nm |
| `polarisation` | text | radar polarisation |
| `vertical_datum` | text | reference of elevations, e.g. `EGM2008` |
| `acquisition_time` | text | ISO 8601 date or date and time; the start if `acquisition_end` is given |
| `acquisition_end` | text | end of the period, like `acquisition_time`; a date includes the whole day |
| `flag_values` | float32, one or more | value of each class, for a layer of classes (CF); only together with `flag_meanings` |
| `flag_meanings` | text | name of each class in the order of `flag_values`, separated by spaces (CF) |
| `source_items` | list of text | catalogue item IDs or file names, cleaned like `source` |
| `incomplete` | text | set when a source failed; NaN then means an outage, not missing coverage |

An attribute that does not apply is left out, never written empty.

## Limits

Time
: A layer describes one point in time, given by `acquisition_time`, or one period, given by
  `acquisition_time` and `acquisition_end`. There is no time dimension; a time series is several
  layers or several cubes.

Mosaics
: `source_items` lists the sources of a layer, but not which pixel comes from which source.
  `source_crs` and `source_resolution` name each combination of CRS and resolution among the
  sources once, without saying which item has which.

Reproducibility
: The same data do not give the same bytes. `cube_id` and `layer_id` are new for every file, and
  `date_created` and `history` hold the time of writing. Beyond that, the bytes depend on the order in
  which blocks are written and on the versions of ogm-cube, netCDF and HDF5, which the file records. A
  checksum therefore identifies a file, not its data.
