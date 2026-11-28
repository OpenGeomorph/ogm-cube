"""Datacube format of OpenGeomorph.

A datacube holds the layers of an area on one common grid in a single NetCDF4/CF file,
together with the provenance of every layer.
"""

from __future__ import annotations

from importlib.metadata import version

from ogm_cube.grid import BBox, Bounds, Grid

__all__ = ["BBox", "Bounds", "Grid", "__version__"]

__version__: str = version("ogm-cube")
