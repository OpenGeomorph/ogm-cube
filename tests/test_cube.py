"""Tests for writing and reading a cube: round trip, GDAL, halo, input checks, atomic writes."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
import rasterio
from numpy.typing import NDArray

from ogm_cube import FILL_VALUE, CubeWriter, Grid, Window, open_cube

#: 40 x 30 pixels of 30 m in UTM 32N.
GRID = Grid(32632, (30.0, 30.0), (300_000.0, 7_799_100.0, 300_900.0, 7_800_000.0))
LAYERS = {"dem": "m", "B04": "1", "VV": "dB"}


def _values(name: str) -> NDArray[np.float32]:
    """Distinct, position-dependent values per layer, so that a swapped window shows up."""
    rows, cols = np.indices(GRID.shape, dtype=np.float32)
    offset = {"dem": 0.0, "B04": 0.25, "VV": -20.0}[name]
    return rows * 100.0 + cols + offset


def _whole() -> Window:
    return Window(0, 0, GRID.height, GRID.width)


@pytest.fixture
def cube_path(tmp_path: Path) -> Path:
    path = tmp_path / "cube.nc"
    with CubeWriter(path, GRID) as cube:
        for name, units in LAYERS.items():
            cube.add_layer(name, units=units)
        for start in range(0, GRID.height, 7):  # uneven blocks, the last one shorter
            height = min(7, GRID.height - start)
            block = Window(start, 0, height, GRID.width)
            for name in LAYERS:
                cube.write(name, block, _values(name)[start : start + height])
    return path


class TestRoundTrip:
    def test_values_come_back_unchanged(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube:
            data = cube.read(list(LAYERS), _whole())
        assert data.dtype == np.float32
        for index, name in enumerate(LAYERS):
            np.testing.assert_array_equal(data[index], _values(name))

    def test_grid_is_reconstructed_exactly(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube:
            assert cube.grid == GRID
            assert cube.grid.transform == GRID.transform

    def test_layers_keep_their_order_and_units(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube:
            assert cube.layers == LAYERS
            assert list(cube.layers) == list(LAYERS)

    def test_layers_are_read_in_the_requested_order(self, cube_path: Path) -> None:
        window = Window(3, 4, 5, 6)
        with open_cube(cube_path) as cube:
            data = cube.read(["VV", "dem"], window)
        np.testing.assert_array_equal(data[0], _values("VV")[3:8, 4:10])
        np.testing.assert_array_equal(data[1], _values("dem")[3:8, 4:10])

    def test_a_rectangle_can_be_written_anywhere(self, tmp_path: Path) -> None:
        path = tmp_path / "patch.nc"
        with CubeWriter(path, GRID) as cube:
            cube.add_layer("dem", units="m")
            cube.write("dem", Window(10, 5, 4, 3), np.ones((4, 3)))
        with open_cube(path) as cube:
            data = cube.read(["dem"], _whole())[0]
        assert np.all(data[10:14, 5:8] == 1.0)
        data[10:14, 5:8] = FILL_VALUE
        assert np.all(np.isnan(data))

    def test_unwritten_pixels_are_the_fill_value(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.nc"
        with CubeWriter(path, GRID) as cube:
            cube.add_layer("dem", units="m")
        with open_cube(path) as cube:
            assert np.all(np.isnan(cube.read(["dem"], _whole())))

    def test_a_geographic_grid_round_trips(self, tmp_path: Path) -> None:
        grid = Grid(4326, (0.5, 0.25), (10.0, 50.0, 12.0, 51.0))
        path = tmp_path / "wgs84.nc"
        with CubeWriter(path, grid) as cube:
            cube.add_layer("dem", units="m")
        with open_cube(path) as cube:
            assert cube.grid == grid


class TestGdal:
    """GDAL is how QGIS and other GIS software read the cube."""

    @pytest.mark.parametrize("name", list(LAYERS))
    def test_gdal_reads_crs_transform_nodata_and_values(self, cube_path: Path, name: str) -> None:
        with rasterio.open(f"NETCDF:{cube_path}:{name}") as src:
            assert src.crs is not None
            assert GRID.crs.equals(src.crs.to_wkt())
            assert src.transform.almost_equals(GRID.transform)
            assert src.nodata is not None and math.isnan(src.nodata)
            np.testing.assert_array_equal(src.read(1), _values(name))


class TestHalo:
    @pytest.mark.parametrize(
        ("row", "col"),
        [(0, 10), (GRID.height - 5, 10), (10, 0), (10, GRID.width - 5), (0, 0)],
        ids=["top", "bottom", "left", "right", "top-left corner"],
    )
    def test_halo_beyond_the_edge_is_the_fill_value(
        self, cube_path: Path, row: int, col: int
    ) -> None:
        halo, size = 3, 5
        with open_cube(cube_path) as cube:
            block = cube.read(["dem"], Window(row, col, size, size), halo=halo)[0]
        assert block.shape == (size + 2 * halo, size + 2 * halo)
        rows = np.arange(row - halo, row + size + halo)
        cols = np.arange(col - halo, col + size + halo)
        inside = ((rows >= 0) & (rows < GRID.height))[:, None] & ((cols >= 0) & (cols < GRID.width))
        expected = _values("dem")[np.clip(rows, 0, GRID.height - 1)][
            :, np.clip(cols, 0, GRID.width - 1)
        ]
        np.testing.assert_array_equal(block[inside], expected[inside])
        assert np.all(np.isnan(block[~inside]))

    def test_halo_inside_the_cube_reads_neighbours(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube:
            block = cube.read(["dem"], Window(10, 10, 4, 4), halo=2)[0]
        np.testing.assert_array_equal(block, _values("dem")[8:16, 8:16])

    def test_negative_halo_is_rejected(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube, pytest.raises(ValueError, match="halo"):
            cube.read(["dem"], Window(0, 0, 2, 2), halo=-1)


class TestInvalidInput:
    @pytest.mark.parametrize(
        "window",
        [
            Window(-1, 0, 2, 2),
            Window(0, 0, GRID.height + 1, 2),
            Window(0, 29, 1, 2),
            Window(0, 0, 0, 2),
        ],
        ids=["negative row", "too tall", "too wide", "empty"],
    )
    def test_writing_outside_the_grid_is_rejected(self, tmp_path: Path, window: Window) -> None:
        with CubeWriter(tmp_path / "c.nc", GRID) as cube:
            cube.add_layer("dem", units="m")
            with pytest.raises(ValueError, match="does not lie inside"):
                cube.write("dem", window, np.zeros((max(window.height, 1), max(window.width, 1))))

    def test_reading_outside_the_grid_is_rejected(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube, pytest.raises(ValueError, match="does not lie inside"):
            cube.read(["dem"], Window(GRID.height - 1, 0, 2, 2))

    def test_data_must_fit_the_window(self, tmp_path: Path) -> None:
        with CubeWriter(tmp_path / "c.nc", GRID) as cube:
            cube.add_layer("dem", units="m")
            with pytest.raises(ValueError, match="does not fit"):
                cube.write("dem", Window(0, 0, 2, 3), np.zeros((3, 2)))

    def test_unknown_layer_is_rejected_on_write_and_read(
        self, tmp_path: Path, cube_path: Path
    ) -> None:
        with CubeWriter(tmp_path / "c.nc", GRID) as cube, pytest.raises(KeyError, match="slope"):
            cube.write("slope", Window(0, 0, 1, 1), np.zeros((1, 1)))
        with open_cube(cube_path) as cube, pytest.raises(KeyError, match="x"):
            cube.read(["x"], Window(0, 0, 1, 1))

    def test_a_layer_cannot_be_added_twice(self, tmp_path: Path) -> None:
        with CubeWriter(tmp_path / "c.nc", GRID) as cube:
            cube.add_layer("dem", units="m")
            with pytest.raises(ValueError, match="already exists"):
                cube.add_layer("dem", units="m")

    @pytest.mark.parametrize("name", ["x", "spatial_ref", "1dem", "dem-1", ""])
    def test_invalid_or_reserved_names_are_rejected(self, tmp_path: Path, name: str) -> None:
        with (
            CubeWriter(tmp_path / "c.nc", GRID) as cube,
            pytest.raises(ValueError, match="layer name"),
        ):
            cube.add_layer(name, units="m")


class TestAtomicWrite:
    def test_a_failure_leaves_no_file(self, tmp_path: Path) -> None:
        path = tmp_path / "c.nc"
        with pytest.raises(RuntimeError), CubeWriter(path, GRID) as cube:
            cube.add_layer("dem", units="m")
            raise RuntimeError("source raster could not be read")
        assert list(tmp_path.iterdir()) == []

    def test_a_failure_keeps_an_existing_file(self, cube_path: Path) -> None:
        before = cube_path.read_bytes()
        with pytest.raises(RuntimeError), CubeWriter(cube_path, GRID):
            raise RuntimeError("interrupted")
        assert cube_path.read_bytes() == before

    def test_the_file_appears_only_after_close(self, tmp_path: Path) -> None:
        path = tmp_path / "c.nc"
        cube = CubeWriter(path, GRID)
        cube.add_layer("dem", units="m")
        assert not path.exists()
        cube.close()
        assert path.exists()
        assert not path.with_name("c.nc.partial").exists()
