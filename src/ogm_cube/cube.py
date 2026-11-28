"""Writing and reading a datacube: named float32 layers on one grid in a NetCDF4/CF file."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final, NamedTuple, Self

import netCDF4
import numpy as np
from affine import Affine
from numpy.typing import ArrayLike, NDArray
from pyproj import CRS

from ogm_cube.grid import Grid

__all__ = ["FILL_VALUE", "Cube", "CubeWriter", "Window", "open_cube"]

FILL_VALUE = np.float32(np.nan)
"""Value of every pixel without data, and of the halo beyond the edge of the cube."""

_CRS_VARIABLE = "spatial_ref"
_RESERVED_NAMES = frozenset({"x", "y", _CRS_VARIABLE})
#: Letters, digits and underscores, starting with a letter, as CF recommends for variable names.
_LAYER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_CHUNK_SIZE: Final = 256
_COMPRESSION_LEVEL: Final = 4


class Window(NamedTuple):
    """A rectangle of pixels on a grid, counted from the top-left pixel."""

    row: int
    col: int
    height: int
    width: int


class CubeWriter:
    """Writes a cube block by block; the file appears only once it is complete.

    The data go into ``<path>.partial`` first, which is renamed to ``path`` on :meth:`close`,
    replacing an existing file there. If writing fails inside a ``with`` block, the partial file
    is removed and ``path`` is left as it was.

    Example:
        >>> with CubeWriter("area.nc", grid) as cube:  # doctest: +SKIP
        ...     cube.add_layer("dem", units="m")
        ...     cube.write("dem", Window(0, 0, grid.height, grid.width), elevation)
    """

    def __init__(self, path: str | os.PathLike[str], grid: Grid) -> None:
        self._path = Path(path)
        self._partial = self._path.with_name(self._path.name + ".partial")
        self._grid = grid
        self._dataset = netCDF4.Dataset(self._partial, "w", format="NETCDF4")
        _write_grid(self._dataset, grid)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, *_: object) -> None:
        if exc_type is None:
            self.close()
        else:
            self._discard()

    def add_layer(self, name: str, *, units: str) -> None:
        """Add an empty layer; every pixel holds :data:`FILL_VALUE` until it is written.

        Args:
            units: Physical units of the values, as a UDUNITS string such as ``"m"`` or ``"1"``.

        Raises:
            ValueError: If the name is not a valid layer name, reserved, or already taken.
        """
        _check_layer_name(name)
        if name in self._dataset.variables:
            raise ValueError(f"layer {name!r} already exists")
        chunks = (min(_CHUNK_SIZE, self._grid.height), min(_CHUNK_SIZE, self._grid.width))
        variable = self._dataset.createVariable(
            name,
            "f4",
            ("y", "x"),
            fill_value=FILL_VALUE,
            compression="zlib",
            complevel=_COMPRESSION_LEVEL,
            chunksizes=chunks,
        )
        variable.units = units
        variable.grid_mapping = _CRS_VARIABLE

    def write(self, name: str, window: Window, data: ArrayLike) -> None:
        """Write ``data`` into ``window`` of a layer, converted to float32.

        Raises:
            KeyError: If the layer does not exist.
            ValueError: If the window does not lie inside the grid or ``data`` does not have
                the shape ``(window.height, window.width)``.
        """
        variable = _layer(self._dataset, name)
        _check_window(window, self._grid)
        values = np.asarray(data, dtype=np.float32)
        if values.shape != (window.height, window.width):
            raise ValueError(
                f"data of shape {values.shape} does not fit a window of "
                f"{(window.height, window.width)}"
            )
        rows, cols = _slices(window)
        variable[rows, cols] = values

    def close(self) -> None:
        """Finish the file and move it to its final path."""
        self._dataset.close()
        os.replace(self._partial, self._path)

    def _discard(self) -> None:
        self._dataset.close()
        self._partial.unlink(missing_ok=True)


class Cube:
    """An open cube for reading. Each process opens the file on its own."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._dataset = netCDF4.Dataset(Path(path), "r")
        self._dataset.set_auto_mask(False)
        self.grid = _read_grid(self._dataset)
        """The grid all layers are placed on."""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def layers(self) -> dict[str, str]:
        """Layer names, in the order they were added, mapped to their units."""
        return {
            name: str(variable.units)
            for name, variable in self._dataset.variables.items()
            if name not in _RESERVED_NAMES
        }

    def read(self, names: Sequence[str], window: Window, *, halo: int = 0) -> NDArray[np.float32]:
        """Read ``window`` of the named layers, widened by ``halo`` pixels on every side.

        Pixels of the halo that lie beyond the edge of the cube are :data:`FILL_VALUE`.

        Returns:
            Array of shape ``(len(names), window.height + 2 * halo, window.width + 2 * halo)``,
            layers in the order of ``names``.

        Raises:
            KeyError: If a layer does not exist.
            ValueError: If the window does not lie inside the grid or ``halo`` is negative.
        """
        _check_window(window, self.grid)
        if halo < 0:
            raise ValueError(f"halo must not be negative, got {halo}")
        variables = [_layer(self._dataset, name) for name in names]
        wide = Window(
            window.row - halo, window.col - halo, window.height + 2 * halo, window.width + 2 * halo
        )
        inside = _clip(wide, self.grid)
        out = np.full((len(names), wide.height, wide.width), FILL_VALUE, dtype=np.float32)
        target_rows = slice(inside.row - wide.row, inside.row - wide.row + inside.height)
        target_cols = slice(inside.col - wide.col, inside.col - wide.col + inside.width)
        rows, cols = _slices(inside)
        for index, variable in enumerate(variables):
            out[index, target_rows, target_cols] = variable[rows, cols]
        return out

    def close(self) -> None:
        """Close the file."""
        self._dataset.close()


def open_cube(path: str | os.PathLike[str]) -> Cube:
    """Open a cube for reading; use it in a ``with`` block or call :meth:`Cube.close`."""
    return Cube(path)


def _write_grid(dataset: netCDF4.Dataset, grid: Grid) -> None:
    """Dimensions, pixel-centre coordinates and the CF grid mapping, readable by GDAL."""
    left, _, _, top = grid.bounds
    res_x, res_y = grid.resolution
    dataset.Conventions = "CF-1.11"
    dataset.createDimension("y", grid.height)
    dataset.createDimension("x", grid.width)
    x = dataset.createVariable("x", "f8", ("x",))
    y = dataset.createVariable("y", "f8", ("y",))
    x[:] = left + (np.arange(grid.width) + 0.5) * res_x
    y[:] = top - (np.arange(grid.height) + 0.5) * res_y
    if grid.crs.is_geographic:
        x.standard_name, x.units = "longitude", "degrees_east"
        y.standard_name, y.units = "latitude", "degrees_north"
    else:
        unit = grid.crs.axis_info[0].unit_name
        units = "m" if unit == "metre" else unit
        x.standard_name, x.units = "projection_x_coordinate", units
        y.standard_name, y.units = "projection_y_coordinate", units
    crs = dataset.createVariable(_CRS_VARIABLE, "i4")
    crs.setncatts(grid.crs.to_cf())
    # GDAL reads the CRS and the exact transform from these two attributes.
    crs.spatial_ref = grid.crs.to_wkt()
    crs.GeoTransform = " ".join(repr(v) for v in grid.transform.to_gdal())


def _read_grid(dataset: netCDF4.Dataset) -> Grid:
    """The grid as written by :func:`_write_grid`; the GDAL transform is exact, unlike the
    pixel-centre coordinates."""
    crs_variable = dataset.variables[_CRS_VARIABLE]
    transform = Affine.from_gdal(*(float(v) for v in str(crs_variable.GeoTransform).split()))
    height, width = len(dataset.dimensions["y"]), len(dataset.dimensions["x"])
    left, top = transform.c, transform.f
    res_x, res_y = transform.a, -transform.e
    bounds = (left, top - height * res_y, left + width * res_x, top)
    return Grid(CRS.from_wkt(str(crs_variable.spatial_ref)), (res_x, res_y), bounds)


def _layer(dataset: netCDF4.Dataset, name: str) -> netCDF4.Variable[Any]:
    if name in _RESERVED_NAMES or name not in dataset.variables:
        raise KeyError(f"no layer {name!r}")
    return dataset.variables[name]


def _check_layer_name(name: str) -> None:
    if not _LAYER_NAME.match(name):
        raise ValueError(
            f"layer name {name!r} must start with a letter and contain only letters, "
            "digits and underscores"
        )
    if name in _RESERVED_NAMES:
        raise ValueError(f"layer name {name!r} is reserved")


def _check_window(window: Window, grid: Grid) -> None:
    inside = (
        window.height > 0
        and window.width > 0
        and window.row >= 0
        and window.col >= 0
        and window.row + window.height <= grid.height
        and window.col + window.width <= grid.width
    )
    if not inside:
        raise ValueError(f"{window} does not lie inside a grid of shape {grid.shape}")


def _clip(window: Window, grid: Grid) -> Window:
    """The part of ``window`` that lies inside the grid."""
    row0, col0 = max(window.row, 0), max(window.col, 0)
    row1 = min(window.row + window.height, grid.height)
    col1 = min(window.col + window.width, grid.width)
    return Window(row0, col0, row1 - row0, col1 - col0)


def _slices(window: Window) -> tuple[slice, slice]:
    return (
        slice(window.row, window.row + window.height),
        slice(window.col, window.col + window.width),
    )
