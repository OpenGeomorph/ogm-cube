"""The grid every layer of a datacube is placed on.

The caller always chooses the grid; ogm-cube never derives one on its own.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cached_property
from typing import NamedTuple

from affine import Affine
from pyproj import CRS, Transformer

__all__ = ["BBox", "Bounds", "Grid", "Window"]

Bounds = tuple[float, float, float, float]
"""``(left, bottom, right, top)`` in the units of a CRS."""

BBox = tuple[float, float, float, float]
"""``(west, south, east, north)`` in WGS84 degrees."""

_WGS84 = CRS.from_epsg(4326)

#: Points added along each edge when bounds are transformed, so that the curved edges of a
#: projected grid are followed rather than cut off between the corners.
_DENSIFY_PTS = 21

#: Relative slack when checking that an extent is a whole number of pixels.
_PIXEL_TOLERANCE = 1e-9


class Window(NamedTuple):
    """A rectangle of pixels on a grid, counted from the top-left pixel."""

    row: int
    col: int
    height: int
    width: int


@dataclass(frozen=True, init=False)
class Grid:
    """Projection, resolution and extent of a datacube.

    The bounds are the outer edges of the outer pixels, not pixel centres.

    Attributes:
        crs: Coordinate reference system of ``resolution`` and ``bounds``.
        resolution: Pixel size ``(x, y)`` in the units of ``crs``, both positive.
        bounds: Extent in the units of ``crs``.
    """

    crs: CRS
    resolution: tuple[float, float]
    bounds: Bounds

    def __init__(
        self,
        crs: CRS | str | int,
        resolution: tuple[float, float],
        bounds: Bounds,
    ) -> None:
        """Create a grid.

        Args:
            crs: Anything :meth:`pyproj.crs.CRS.from_user_input` accepts, such as
                ``"EPSG:32633"`` or ``32633``.
            resolution: Pixel size ``(x, y)`` in the units of ``crs``.
            bounds: Extent in the units of ``crs``.

        Raises:
            ValueError: If a value is not finite, a resolution is not positive, the bounds are
                empty or reversed, or the extent along an axis is not a whole number of pixels.
            pyproj.exceptions.CRSError: If ``crs`` is not a valid CRS.
        """
        checked_resolution, checked_bounds = _checked(resolution, bounds)
        # The dataclass is frozen, so its fields can only be set through object.__setattr__.
        object.__setattr__(self, "crs", CRS.from_user_input(crs))
        object.__setattr__(self, "resolution", checked_resolution)
        object.__setattr__(self, "bounds", checked_bounds)

    def __hash__(self) -> int:
        # pyproj hashes a CRS by its WKT text but compares CRS by content, so two equal grids
        # could hash differently. Resolution and bounds alone keep hash and equality consistent.
        return hash((self.resolution, self.bounds))

    @property
    def width(self) -> int:
        """Number of pixel columns."""
        left, _, right, _ = self.bounds
        return round((right - left) / self.resolution[0])

    @property
    def height(self) -> int:
        """Number of pixel rows."""
        _, bottom, _, top = self.bounds
        return round((top - bottom) / self.resolution[1])

    @property
    def shape(self) -> tuple[int, int]:
        """``(height, width)``, the order of a raster array."""
        return self.height, self.width

    @property
    def transform(self) -> Affine:
        """Maps pixel ``(column, row)`` to the top-left corner of that pixel in ``crs``."""
        left, _, _, top = self.bounds
        res_x, res_y = self.resolution
        return Affine(res_x, 0.0, left, 0.0, -res_y, top)

    @cached_property
    def bbox_wgs84(self) -> BBox:
        """The smallest box in WGS84 degrees that contains the whole grid.

        Each edge is densified before it is transformed, because a projected edge is curved in
        WGS84; the two corners alone give a box that is too small, by kilometres at high
        latitudes. ``west`` exceeds ``east`` when the grid crosses the antimeridian. A grid that
        contains a pole reaches latitude 90 there and spans all longitudes.
        """
        if self.crs.equals(_WGS84, ignore_axis_order=True):
            return self.bounds
        transformer = Transformer.from_crs(self.crs, _WGS84, always_xy=True)
        west, south, east, north = transformer.transform_bounds(
            *self.bounds, densify_pts=_DENSIFY_PTS
        )
        return west, south, east, north


def _checked(resolution: tuple[float, float], bounds: Bounds) -> tuple[tuple[float, float], Bounds]:
    """Resolution and bounds as floats, after checking that they describe whole pixels."""
    res_x, res_y = (float(r) for r in resolution)
    left, bottom, right, top = (float(b) for b in bounds)
    if not all(math.isfinite(v) for v in (res_x, res_y, left, bottom, right, top)):
        raise ValueError(
            "resolution and bounds must be finite, "
            f"got ({res_x}, {res_y}) and ({left}, {bottom}, {right}, {top})"
        )
    if res_x <= 0 or res_y <= 0:
        raise ValueError(f"resolution must be positive on both axes, got ({res_x}, {res_y})")
    if left >= right or bottom >= top:
        raise ValueError(
            "bounds must satisfy left < right and bottom < top, "
            f"got ({left}, {bottom}, {right}, {top})"
        )
    _require_whole_pixels("x", left, right, res_x)
    _require_whole_pixels("y", bottom, top, res_y)
    return (res_x, res_y), (left, bottom, right, top)


def _require_whole_pixels(axis: str, start: float, end: float, resolution: float) -> None:
    """Raise unless ``end - start`` is a whole number of pixels, naming the ends that fit."""
    pixels = (end - start) / resolution
    nearest = round(pixels)
    if nearest >= 1 and math.isclose(pixels, nearest, rel_tol=_PIXEL_TOLERANCE):
        return
    fitting = sorted(
        {start + max(1, n) * resolution for n in (math.floor(pixels), math.ceil(pixels))}
    )
    ends = " or ".join(f"{e:.12g}" for e in fitting)
    raise ValueError(
        f"extent along {axis} ({end - start:.12g}) is not a whole number of pixels "
        f"of {resolution:.12g}; an end of {ends} would fit"
    )
