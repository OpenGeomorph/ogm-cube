"""Writing and reading a datacube: named float32 layers on one grid in a NetCDF4/CF file."""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Sequence
from contextlib import ExitStack
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any, Final, Self, Unpack

import netCDF4
import numpy as np
from affine import Affine
from numpy.typing import ArrayLike, NDArray
from pyproj import CRS

from ogm_cube.assemble import (
    OptionalLayerFields,
    _check_aligned,
    _check_decoding,
    _check_sources,
    _overlaps,
    _source_blocks,
)
from ogm_cube.grid import Grid, Window
from ogm_cube.layer import LayerInfo, _from_attributes, _to_attributes

__all__ = ["FILL_VALUE", "FORMAT_VERSION", "Cube", "CubeWriter", "open_cube"]

FORMAT_VERSION: Final = "0.2"
"""Version of the file format this package writes, stored in every cube."""

_READABLE_FORMATS: Final = ("0.1", FORMAT_VERSION)

FILL_VALUE = np.float32(np.nan)
"""Value of every pixel without data, and of the halo beyond the edge of the cube."""

_CRS_VARIABLE = "spatial_ref"
_RESERVED_NAMES = frozenset({"x", "y", _CRS_VARIABLE})
#: Letters, digits and underscores, starting with a letter, as CF recommends for variable names.
_LAYER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_CHUNK_SIZE: Final = 256
_COMPRESSION_LEVEL: Final = 4


class CubeWriter:
    """Writes a cube block by block; the file appears only once it is complete.

    The data go into ``<path>.partial`` first, which is renamed to ``path`` on :meth:`close`,
    replacing an existing file there. If writing fails inside a ``with`` block, the partial file
    is removed and ``path`` is left as it was.

    Example:
        >>> with CubeWriter("area.nc", grid) as cube:  # doctest: +SKIP
        ...     cube.add_layer("dem", info)
        ...     cube.write("dem", Window(0, 0, grid.height, grid.width), elevation)
    """

    def __init__(self, path: str | os.PathLike[str], grid: Grid) -> None:
        self._path = Path(path)
        self._partial = self._path.with_name(self._path.name + ".partial")
        self._grid = grid
        self._dataset = netCDF4.Dataset(self._partial, "w", format="NETCDF4")
        self._dataset.set_auto_mask(False)
        _write_header(self._dataset, grid)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: type[BaseException] | None, *_: object) -> None:
        if exc_type is None:
            self.close()
        else:
            self._discard()

    def add_layer(self, name: str, info: LayerInfo) -> None:
        """Add an empty layer; every pixel holds :data:`FILL_VALUE` until it is written.

        The layer gets a new ``layer_id`` (a UUID) besides the attributes from ``info``.

        Args:
            name: Identifier of the layer in this file, chosen freely.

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
        variable.setncatts(_to_attributes(info))
        variable.layer_id = str(uuid.uuid4())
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

    def add_layer_from_rasters(
        self,
        name: str,
        paths: Sequence[str | os.PathLike[str]],
        *,
        long_name: str,
        units: str,
        source: str,
        resampling: str,
        band_index: int = 1,
        scale: float | None = None,
        offset: float | None = None,
        **optional: Unpack[OptionalLayerFields],
    ) -> None:
        """Reproject one band of rasters onto the grid and write it as a new layer.

        The rasters can differ in CRS and resolution, for example tiles from two UTM zones. Each
        raster is brought onto the grid on its own, only where it reaches the grid and block by
        block, so memory stays bounded; a remote cloud-optimised GeoTIFF is therefore read only
        where it covers the grid. Where rasters overlap, a later one replaces an earlier one. A
        raster's nodata value becomes NaN; a raster without one has data in every pixel. Scale
        and offset stored with the band are applied after resampling, so a band of integers with
        a scale factor arrives as physical values. ``scale`` and ``offset`` replace them for
        rasters that do not store the right ones, for example a product whose catalogue holds
        them; they are not stored in the cube.

        ``source_crs``, ``source_resolution`` and ``source_items`` of the layer are taken from
        the rasters.

        Args:
            name: Identifier of the layer in this file.
            paths: Rasters as any path GDAL can open: a local file, or a path of a GDAL
                virtual file system such as ``/vsicurl/https://...`` or ``/vsimem/...``.
            resampling: One of :data:`~ogm_cube.RESAMPLING`. ``"none"`` copies pixels and is
                only accepted for rasters that lie exactly on the grid.
            band_index: Band of the rasters to read, counted from 1.
            scale: Factor for the values of the band, replacing the one stored in the rasters.
            offset: Value added after ``scale``, replacing the one stored in the rasters.
            optional: Optional fields of :class:`~ogm_cube.LayerInfo`.

        Raises:
            ValueError: If a raster lacks the band or a CRS, the rasters are not aligned with
                the grid for ``"none"``, or none of them reaches the grid; if ``scale`` is 0 or
                not finite or ``offset`` is not finite; or if a field of the layer information
                is invalid.
        """
        _check_decoding(scale, offset)
        sources = _check_sources(paths, band_index)
        info = LayerInfo(
            long_name=long_name,
            units=units,
            source=source,
            source_crs=sources.crs_wkts,
            source_resolution=sources.resolutions,
            resampling=resampling,
            source_items=sources.paths,
            **optional,
        )
        if resampling == "none":
            _check_aligned(sources, self._grid)
        if not _overlaps(sources, self._grid):
            raise ValueError("none of the rasters reaches the grid")
        self.add_layer(name, info)
        variable = self._dataset.variables[name]
        for path in sources.paths:
            blocks = _source_blocks(path, band_index, self._grid, resampling, scale, offset)
            for block, data in blocks:
                rows, cols = _slices(block)
                current = np.asarray(variable[rows, cols], dtype=np.float32)
                valid = ~np.isnan(data)
                current[valid] = data[valid]
                variable[rows, cols] = current

    def close(self) -> None:
        """Finish the file and move it to its final path."""
        self._dataset.close()
        os.replace(self._partial, self._path)

    def _discard(self) -> None:
        self._dataset.close()
        self._partial.unlink(missing_ok=True)


class Cube:
    """An open cube for reading. Each process opens the file on its own.

    Raises:
        ValueError: If the file was not written by ogm-cube, in a format version this package
            does not read, or the file or a layer lacks a required attribute.
    """

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._dataset = netCDF4.Dataset(Path(path), "r")
        with ExitStack() as cleanup:
            # Closes the file if reading its header fails; pop_all() keeps it open otherwise.
            cleanup.callback(self._dataset.close)
            self._dataset.set_auto_mask(False)
            self.format_version = _check_format(self._dataset)
            """Version of the file format the cube was written in."""
            self.software_version = _required(self._dataset, "ogm_cube_version", "the cube")
            """Version of ogm-cube that wrote the cube."""
            self.cube_id = _required(self._dataset, "cube_id", "the cube")
            """UUID of the cube, new for every file written."""
            self.grid = _read_grid(self._dataset)
            """The grid all layers are placed on."""
            self.layers = {
                name: _from_attributes(name, _attributes(variable))
                for name, variable in self._layer_variables()
            }
            """Description and source of every layer, in the order the layers were added."""
            self.layer_ids = {
                name: _required(variable, "layer_id", f"layer {name!r}")
                for name, variable in self._layer_variables()
            }
            """UUID of every layer, for references from other cubes."""
            cleanup.pop_all()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _layer_variables(self) -> list[tuple[str, netCDF4.Variable[Any]]]:
        return [
            (name, variable)
            for name, variable in self._dataset.variables.items()
            if name not in _RESERVED_NAMES
        ]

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


def _write_header(dataset: netCDF4.Dataset, grid: Grid) -> None:
    """Global attributes, dimensions, pixel-centre coordinates and the CF grid mapping."""
    created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    software = version("ogm-cube")
    dataset.setncatts(
        {
            "Conventions": "CF-1.11, ACDD-1.3",
            "ogm_cube_format": FORMAT_VERSION,
            "ogm_cube_version": software,
            "date_created": created,
            "history": f"{created} written by ogm-cube {software}",
            "cube_id": str(uuid.uuid4()),
        }
    )
    _write_grid(dataset, grid)


def _write_grid(dataset: netCDF4.Dataset, grid: Grid) -> None:
    """Dimensions, pixel-centre coordinates and the CF grid mapping, readable by GDAL."""
    left, _, _, top = grid.bounds
    res_x, res_y = grid.resolution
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
    missing = [name for name in ("y", "x") if name not in dataset.dimensions]
    if _CRS_VARIABLE not in dataset.variables:
        missing.append(_CRS_VARIABLE)
    if missing:
        raise ValueError(f"the cube lacks the grid {', '.join(missing)}")
    crs_variable = dataset.variables[_CRS_VARIABLE]
    owner = f"the grid variable {_CRS_VARIABLE}"
    geo_transform = _required(crs_variable, "GeoTransform", owner)
    wkt = _required(crs_variable, "spatial_ref", owner)
    transform = Affine.from_gdal(*(float(v) for v in geo_transform.split()))
    height, width = len(dataset.dimensions["y"]), len(dataset.dimensions["x"])
    left, top = transform.c, transform.f
    res_x, res_y = transform.a, -transform.e
    bounds = (left, top - height * res_y, left + width * res_x, top)
    return Grid(CRS.from_wkt(wkt), (res_x, res_y), bounds)


def _check_format(dataset: netCDF4.Dataset) -> str:
    if "ogm_cube_format" not in dataset.ncattrs():
        raise ValueError("not an ogm-cube file: the attribute ogm_cube_format is missing")
    found = str(dataset.getncattr("ogm_cube_format"))
    if found not in _READABLE_FORMATS:
        readable = ", ".join(repr(v) for v in _READABLE_FORMATS)
        raise ValueError(f"unsupported format version {found!r}; this ogm-cube reads {readable}")
    return found


def _required(item: netCDF4.Dataset | netCDF4.Variable[Any], name: str, owner: str) -> str:
    """The text attribute ``name`` of a file or a layer, which ``owner`` names in the error."""
    if name not in item.ncattrs():
        raise ValueError(f"{owner} lacks the required attribute {name}")
    return str(item.getncattr(name))


def _attributes(variable: netCDF4.Variable[Any]) -> dict[str, Any]:
    return {name: variable.getncattr(name) for name in variable.ncattrs()}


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
