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
