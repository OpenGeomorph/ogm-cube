"""Datacube format of OpenGeomorph.

A datacube holds the layers of an area on one common grid in a single NetCDF4/CF file,
together with the provenance of every layer.
"""

from __future__ import annotations

from importlib.metadata import version

from ogm_cube.assemble import OptionalLayerFields
from ogm_cube.checksum import file_sha256
from ogm_cube.cube import FILL_VALUE, FORMAT_VERSION, Cube, CubeWriter, open_cube
from ogm_cube.grid import BBox, Bounds, Grid, Window
from ogm_cube.layer import RESAMPLING, LayerInfo
from ogm_cube.validation import CheckResult, ValidationReport, validate

__all__ = [
    "FILL_VALUE",
    "FORMAT_VERSION",
    "RESAMPLING",
    "BBox",
    "Bounds",
    "CheckResult",
    "Cube",
    "CubeWriter",
    "Grid",
    "LayerInfo",
    "OptionalLayerFields",
    "ValidationReport",
    "Window",
    "__version__",
    "file_sha256",
    "open_cube",
    "validate",
]

__version__: str = version("ogm-cube")
