"""Bringing rasters onto the grid of a cube."""

from __future__ import annotations

import math
import os
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Final, TypedDict

import numpy as np
import rasterio
from affine import Affine
from numpy.typing import NDArray
from pyproj import CRS
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import from_bounds

from ogm_cube.grid import Grid, Window

__all__ = ["OptionalLayerFields"]

#: Edge length of the blocks a source is reprojected in, which bounds the memory per step.
_BLOCK: Final = 1024
#: Pixels added around the reprojected footprint of a source, for the resampling kernel and for
#: edges that curve between the transformed points.
_MARGIN: Final = 2
_DENSIFY_PTS: Final = 21
_RELATIVE_TOLERANCE: Final = 1e-9


class OptionalLayerFields(TypedDict, total=False):
    """The optional fields of :class:`~ogm_cube.LayerInfo`, given as keyword arguments."""

    standard_name: str
    platform: str
    instrument: str
    band: str
    wavelength: float
    bandwidth: float
    polarisation: str
    vertical_datum: str
    acquisition_time: str
    incomplete: str
    flag_values: tuple[float, ...]
    flag_meanings: tuple[str, ...]
    acquisition_end: str


@dataclass(frozen=True)
class _Sources:
    """The rasters of one layer, checked to share CRS and resolution."""

    paths: tuple[str, ...]
    crs_wkt: str
    resolution: tuple[float, float]


def _check_sources(paths: Sequence[str | os.PathLike[str]], band_index: int) -> _Sources:
    """Open every raster once and check band, CRS and resolution against the first one.

    Raises:
        ValueError: If there is no raster, the band does not exist, a raster has no CRS, or the
            rasters differ in CRS or resolution.
    """
    if not paths:
        raise ValueError("at least one raster is needed")
    texts = tuple(os.fspath(p) for p in paths)
    first_crs: Any = None
    first_res: tuple[float, float] = (0.0, 0.0)
    for text in texts:
        with rasterio.open(text) as src:
            if not 1 <= band_index <= src.count:
                raise ValueError(f"{text} has {src.count} band(s), not band {band_index}")
            if src.crs is None:
                raise ValueError(f"{text} has no CRS")
            res = (float(src.res[0]), float(src.res[1]))
            if first_crs is None:
                first_crs, first_res = src.crs, res
            elif src.crs != first_crs or not _same_resolution(res, first_res):
                raise ValueError(
                    f"{text} differs from {texts[0]} in CRS or resolution; the rasters of one "
                    "layer must share both"
                )
    return _Sources(texts, str(first_crs.to_wkt()), first_res)


def _same_resolution(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return all(math.isclose(x, y, rel_tol=_RELATIVE_TOLERANCE) for x, y in zip(a, b, strict=True))


def _check_aligned(sources: _Sources, grid: Grid) -> None:
    """Raise unless every raster lies exactly on the grid, as ``resampling="none"`` claims."""
    if not CRS.from_wkt(sources.crs_wkt).equals(grid.crs) or not _same_resolution(
        sources.resolution, grid.resolution
    ):
        raise ValueError(
            'resampling "none" needs rasters in the CRS and resolution of the grid; '
            "choose a resampling method"
        )
    left, _, _, top = grid.bounds
    res_x, res_y = grid.resolution
    for path in sources.paths:
        with rasterio.open(path) as src:
            transform = src.transform
            shift_x = (transform.c - left) / res_x
            shift_y = (top - transform.f) / res_y
            aligned = (
                transform.b == 0
                and transform.d == 0
                and math.isclose(shift_x, round(shift_x), abs_tol=1e-6)
                and math.isclose(shift_y, round(shift_y), abs_tol=1e-6)
            )
            if not aligned:
                raise ValueError(
                    f'resampling "none" needs {path} to be aligned with the pixels of the grid; '
                    "choose a resampling method"
                )


def _footprint(src: Any, grid: Grid) -> Window | None:
    """The part of the grid a raster can reach, or ``None`` if it lies outside the grid.

    The grid's bounds are transformed into the raster's CRS and intersected with the raster
    there; only that intersection is transformed back. Transforming a large raster's bounds
    into the grid's CRS instead can give finite but wrong values, for example for a global
    raster and a UTM zone. Where a transformation is not finite, or the grid crosses the
    antimeridian of the raster's CRS, the whole grid is returned, which costs time but not
    correctness.
    """
    whole = Window(0, 0, grid.height, grid.width)
    grid_crs = grid.crs.to_wkt()
    west, south, east, north = transform_bounds(
        grid_crs, src.crs, *grid.bounds, densify_pts=_DENSIFY_PTS
    )
    if not all(math.isfinite(v) for v in (west, south, east, north)) or west > east:
        return whole
    left, bottom, right, top = src.bounds
    inner = (max(west, left), max(south, bottom), min(east, right), min(north, top))
    if inner[0] >= inner[2] or inner[1] >= inner[3]:
        return None
    back = transform_bounds(src.crs, grid_crs, *inner, densify_pts=_DENSIFY_PTS)
    window = from_bounds(*back, transform=grid.transform)
    row0 = max(0, math.floor(window.row_off) - _MARGIN)
    col0 = max(0, math.floor(window.col_off) - _MARGIN)
    row1 = min(grid.height, math.ceil(window.row_off + window.height) + _MARGIN)
    col1 = min(grid.width, math.ceil(window.col_off + window.width) + _MARGIN)
    return Window(row0, col0, row1 - row0, col1 - col0)


def _blocks(window: Window) -> Iterator[Window]:
    for row in range(window.row, window.row + window.height, _BLOCK):
        for col in range(window.col, window.col + window.width, _BLOCK):
            height = min(_BLOCK, window.row + window.height - row)
            width = min(_BLOCK, window.col + window.width - col)
            yield Window(row, col, height, width)


def _check_decoding(scale: float | None, offset: float | None) -> None:
    """Raise unless a given scale is finite and not 0 and a given offset is finite."""
    if scale is not None and not (math.isfinite(scale) and scale != 0):
        raise ValueError(f"scale must be a finite number other than 0, got {scale}")
    if offset is not None and not math.isfinite(offset):
        raise ValueError(f"offset must be a finite number, got {offset}")


def _source_blocks(
    path: str,
    band_index: int,
    grid: Grid,
    resampling: str,
    scale: float | None = None,
    offset: float | None = None,
) -> Iterator[tuple[Window, NDArray[np.float32]]]:
    """Blocks of one raster on the grid, NaN where the raster has no data.

    The raster's own nodata value is respected; a raster that declares none has data in every
    pixel, so a value of 0 stays 0. Scale and offset are applied after resampling, so the values
    are physical quantities: ``scale`` and ``offset`` where given, otherwise those stored with
    the band.
    """
    method = Resampling.nearest if resampling == "none" else Resampling[resampling]
    grid_crs = grid.crs.to_wkt()
    with rasterio.open(path) as src:
        footprint = _footprint(src, grid)
        if footprint is None:
            return
        scale = float(src.scales[band_index - 1]) if scale is None else scale
        offset = float(src.offsets[band_index - 1]) if offset is None else offset
        x_scale, y_scale = _kernel_scales(src, grid, footprint)
        for block in _blocks(footprint):
            data = np.full((block.height, block.width), np.nan, dtype=np.float32)
            reproject(
                source=rasterio.band(src, band_index),
                destination=data,
                src_nodata=src.nodata,
                dst_transform=grid.transform @ Affine.translation(block.col, block.row),
                dst_crs=grid_crs,
                dst_nodata=np.nan,
                resampling=method,
                # GDAL approximates the transformation and sizes the resampling kernel for each
                # piece it processes; fixed values keep the result independent of the blocks.
                tolerance=0,
                XSCALE=x_scale,
                YSCALE=y_scale,
            )
            if (scale, offset) != (1.0, 0.0):
                data = data * np.float32(scale) + np.float32(offset)
            yield block, data


def _kernel_scales(src: Any, grid: Grid, footprint: Window) -> tuple[float, float]:
    """Grid pixels per source pixel along x and y, over the whole footprint of the source.

    Below 1 the source is reduced, and GDAL widens the resampling kernel accordingly.
    """
    left, _, _, top = grid.bounds
    res_x, res_y = grid.resolution
    west = left + footprint.col * res_x
    north = top - footprint.row * res_y
    east = west + footprint.width * res_x
    south = north - footprint.height * res_y
    bounds = transform_bounds(grid.crs.to_wkt(), src.crs, west, south, east, north)
    if not all(math.isfinite(v) for v in bounds):
        return 1.0, 1.0
    src_x, src_y = src.res
    source_width = (bounds[2] - bounds[0]) / src_x
    source_height = (bounds[3] - bounds[1]) / src_y
    return footprint.width / source_width, footprint.height / source_height


def _overlaps(sources: _Sources, grid: Grid) -> bool:
    for path in sources.paths:
        with rasterio.open(path) as src:
            if _footprint(src, grid) is not None:
                return True
    return False
