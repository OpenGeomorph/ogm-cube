"""Datacube format of OpenGeomorph.

A datacube holds the layers of an area on one common grid in a single NetCDF4/CF file,
together with the provenance of every layer.
"""

from __future__ import annotations

from importlib.metadata import version

from ogm_cube.cube import FILL_VALUE, FORMAT_VERSION, Cube, CubeWriter, Window, open_cube
from ogm_cube.grid import BBox, Bounds, Grid
from ogm_cube.layer import RESAMPLING, LayerInfo

__all__ = [
    "FILL_VALUE",
    "FORMAT_VERSION",
    "RESAMPLING",
    "BBox",
    "Bounds",
    "Cube",
    "CubeWriter",
    "Grid",
    "LayerInfo",
    "Window",
    "__version__",
    "open_cube",
]

__version__: str = version("ogm-cube")
