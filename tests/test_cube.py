"""Tests for writing and reading a cube: round trip, GDAL, halo, input checks, atomic writes."""

from __future__ import annotations

import math
import uuid
from pathlib import Path

import netCDF4
import numpy as np
import pytest
import rasterio
from numpy.typing import NDArray

import ogm_cube
from ogm_cube import FILL_VALUE, FORMAT_VERSION, CubeWriter, Grid, LayerInfo, Window, open_cube

#: 30 x 30 pixels of 30 m in UTM 32N.
GRID = Grid(32632, (30.0, 30.0), (300_000.0, 7_799_100.0, 300_900.0, 7_800_000.0))


def _info(long_name: str = "Surface elevation", units: str = "m") -> LayerInfo:
    return LayerInfo(
        long_name=long_name,
        units=units,
        source="test-source",
        source_crs="EPSG:4326",
        source_resolution=(1 / 3600, 1 / 3600),
        resampling="bilinear",
    )


INFO = _info()
LAYERS = {
    "dem": INFO,
    "B04": _info("Sentinel-2 MSI B04 surface reflectance", "1"),
    "VV": _info("Sentinel-1 C-band VV backscatter", "dB"),
}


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
        for name, info in LAYERS.items():
            cube.add_layer(name, info)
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

    def test_layers_keep_their_order_and_description(self, cube_path: Path) -> None:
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
            cube.add_layer("dem", INFO)
            cube.write("dem", Window(10, 5, 4, 3), np.ones((4, 3)))
        with open_cube(path) as cube:
            data = cube.read(["dem"], _whole())[0]
        assert np.all(data[10:14, 5:8] == 1.0)
        data[10:14, 5:8] = FILL_VALUE
        assert np.all(np.isnan(data))

    def test_unwritten_pixels_are_the_fill_value(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.nc"
        with CubeWriter(path, GRID) as cube:
            cube.add_layer("dem", INFO)
        with open_cube(path) as cube:
            assert np.all(np.isnan(cube.read(["dem"], _whole())))

    def test_a_geographic_grid_round_trips(self, tmp_path: Path) -> None:
        grid = Grid(4326, (0.5, 0.25), (10.0, 50.0, 12.0, 51.0))
        path = tmp_path / "wgs84.nc"
        with CubeWriter(path, grid) as cube:
            cube.add_layer("dem", INFO)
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
            cube.add_layer("dem", INFO)
            with pytest.raises(ValueError, match="does not lie inside"):
                cube.write("dem", window, np.zeros((max(window.height, 1), max(window.width, 1))))

    def test_reading_outside_the_grid_is_rejected(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube, pytest.raises(ValueError, match="does not lie inside"):
            cube.read(["dem"], Window(GRID.height - 1, 0, 2, 2))

    def test_data_must_fit_the_window(self, tmp_path: Path) -> None:
        with CubeWriter(tmp_path / "c.nc", GRID) as cube:
            cube.add_layer("dem", INFO)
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
            cube.add_layer("dem", INFO)
            with pytest.raises(ValueError, match="already exists"):
                cube.add_layer("dem", INFO)

    @pytest.mark.parametrize("name", ["x", "spatial_ref", "1dem", "dem-1", ""])
    def test_invalid_or_reserved_names_are_rejected(self, tmp_path: Path, name: str) -> None:
        with (
            CubeWriter(tmp_path / "c.nc", GRID) as cube,
            pytest.raises(ValueError, match="layer name"),
        ):
            cube.add_layer(name, INFO)


class TestAtomicWrite:
    def test_a_failure_leaves_no_file(self, tmp_path: Path) -> None:
        path = tmp_path / "c.nc"
        with pytest.raises(RuntimeError), CubeWriter(path, GRID) as cube:
            cube.add_layer("dem", INFO)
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
        cube.add_layer("dem", INFO)
        assert not path.exists()
        cube.close()
        assert path.exists()
        assert not path.with_name("c.nc.partial").exists()


FULL_INFO = LayerInfo(
    long_name="Sentinel-2 MSI B04 surface reflectance",
    units="1",
    source="sentinel-2-l2a",
    source_crs="EPSG:32632",
    source_resolution=(10.0, 10.0),
    resampling="average",
    standard_name="surface_bidirectional_reflectance",
    platform="Sentinel-2A",
    instrument="MSI",
    band="B04",
    wavelength=665.0,
    bandwidth=38.0,
    acquisition_time="2025-07-14T10:30:31",
    acquisition_end="2025-07-14T10:30:45",
    source_items=(
        "S2A_MSIL2A_20250714T103031_N0511_R108_T32WNS",
        "S2A_MSIL2A_20250714T103031_T32WNT",
    ),
    incomplete="source failed: timeout",
)


def _write_minimal(path: Path, info: LayerInfo = INFO) -> None:
    with CubeWriter(path, GRID) as cube:
        cube.add_layer("dem", info)


class TestMetadata:
    def test_all_fields_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "full.nc"
        _write_minimal(path, FULL_INFO)
        with open_cube(path) as cube:
            assert cube.layers["dem"] == FULL_INFO

    def test_a_single_source_item_round_trips(self, tmp_path: Path) -> None:
        path = tmp_path / "one.nc"
        info = LayerInfo(**{**vars(INFO), "source_items": ("tile_1",)})
        _write_minimal(path, info)
        with open_cube(path) as cube:
            assert cube.layers["dem"].source_items == ("tile_1",)

    @pytest.mark.parametrize(
        ("values", "meanings"), [((4.0, 6.0), ("vegetation", "water")), ((6.0,), ("water",))]
    )
    def test_classes_round_trip_as_cf_attributes(
        self, tmp_path: Path, values: tuple[float, ...], meanings: tuple[str, ...]
    ) -> None:
        path = tmp_path / "classes.nc"
        info = LayerInfo(**{**vars(INFO), "flag_values": values, "flag_meanings": meanings})
        _write_minimal(path, info)
        with netCDF4.Dataset(path) as dataset:
            variable = dataset.variables["dem"]
            assert variable.flag_values.dtype == variable.dtype  # as CF requires
            assert variable.flag_meanings == " ".join(meanings)
        with open_cube(path) as cube:
            assert cube.layers["dem"] == info

    def test_credentials_of_a_source_do_not_reach_the_file(self, tmp_path: Path) -> None:
        path = tmp_path / "signed.nc"
        url = "/vsicurl/https://user:SECRET@x.org/a.tif?sig=SECRET"
        _write_minimal(path, LayerInfo(**{**vars(INFO), "source": url, "source_items": (url,)}))
        assert b"SECRET" not in path.read_bytes()
        with open_cube(path) as cube:
            assert cube.layers["dem"].source_items == ("https://x.org/a.tif",)

    def test_file_records_format_and_software_version(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube:
            assert cube.format_version == FORMAT_VERSION == "0.2"
            assert cube.software_version == ogm_cube.__version__

    def test_cube_and_layer_ids_are_uuids(self, cube_path: Path) -> None:
        with open_cube(cube_path) as cube:
            ids = [cube.cube_id, *cube.layer_ids.values()]
        assert all(uuid.UUID(i).version == 4 for i in ids)
        assert len(set(ids)) == len(ids)

    def test_ids_stay_the_same_when_read_again(self, cube_path: Path) -> None:
        with open_cube(cube_path) as first, open_cube(cube_path) as second:
            assert (first.cube_id, first.layer_ids) == (second.cube_id, second.layer_ids)

    def test_every_written_cube_gets_a_new_id(self, tmp_path: Path) -> None:
        _write_minimal(tmp_path / "a.nc")
        _write_minimal(tmp_path / "b.nc")
        with open_cube(tmp_path / "a.nc") as a, open_cube(tmp_path / "b.nc") as b:
            assert a.cube_id != b.cube_id
            assert a.layer_ids["dem"] != b.layer_ids["dem"]

    def test_gdal_shows_layer_and_file_metadata(self, tmp_path: Path) -> None:
        path = tmp_path / "full.nc"
        _write_minimal(path, FULL_INFO)
        with rasterio.open(f"NETCDF:{path}:dem") as src:
            tags = src.tags()
        assert tags["dem#long_name"] == FULL_INFO.long_name
        assert tags["dem#source"] == "sentinel-2-l2a"
        assert tags["dem#resampling"] == "average"
        assert tags["dem#source_resolution"] == "{10,10}"
        assert tags["dem#source_items"].startswith("{S2A_MSIL2A")
        assert uuid.UUID(tags["dem#layer_id"])
        assert tags["NC_GLOBAL#ogm_cube_format"] == "0.2"


class TestForeignFiles:
    def test_a_file_without_format_version_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "foreign.nc"
        with netCDF4.Dataset(path, "w") as ds:
            ds.title = "not a cube"
        with pytest.raises(ValueError, match="not an ogm-cube file"):
            open_cube(path)

    def test_a_file_of_format_0_1_is_read(self, cube_path: Path) -> None:
        # A layer from one source is stored as in format 0.1, so only the version differs.
        with netCDF4.Dataset(cube_path, "a") as ds:
            ds.ogm_cube_format = "0.1"
        with open_cube(cube_path) as cube:
            assert cube.format_version == "0.1"
            assert cube.layers["dem"].source_crs == ("EPSG:4326",)

    def test_an_unknown_format_version_is_rejected(self, cube_path: Path) -> None:
        with netCDF4.Dataset(cube_path, "a") as ds:
            ds.ogm_cube_format = "9.0"
        with pytest.raises(ValueError, match=r"unsupported format version '9\.0'"):
            open_cube(cube_path)

    def test_a_layer_without_a_required_attribute_is_rejected(self, cube_path: Path) -> None:
        with netCDF4.Dataset(cube_path, "a") as ds:
            ds["dem"].delncattr("resampling")
        with pytest.raises(ValueError, match="'dem' lacks the required attributes resampling"):
            open_cube(cube_path)

    @pytest.mark.parametrize(
        ("attribute", "owner"),
        [("cube_id", "the cube"), ("ogm_cube_version", "the cube"), ("layer_id", "layer 'dem'")],
    )
    def test_a_missing_identifier_is_rejected(
        self, cube_path: Path, attribute: str, owner: str
    ) -> None:
        with netCDF4.Dataset(cube_path, "a") as ds:
            (ds["dem"] if attribute == "layer_id" else ds).delncattr(attribute)
        with pytest.raises(ValueError, match=f"{owner} lacks the required attribute {attribute}"):
            open_cube(cube_path)

    @pytest.mark.parametrize("attribute", ["GeoTransform", "spatial_ref"])
    def test_a_grid_without_its_transform_or_crs_is_rejected(
        self, cube_path: Path, attribute: str
    ) -> None:
        with netCDF4.Dataset(cube_path, "a") as ds:
            ds["spatial_ref"].delncattr(attribute)
        message = f"the grid variable spatial_ref lacks the required attribute {attribute}"
        with pytest.raises(ValueError, match=message):
            open_cube(cube_path)

    def test_a_file_without_the_grid_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "gridless.nc"
        with netCDF4.Dataset(path, "w") as ds:
            ds.setncatts(
                {"ogm_cube_format": FORMAT_VERSION, "ogm_cube_version": "0", "cube_id": "id"}
            )
            ds.createDimension("y", 3)
        with pytest.raises(ValueError, match="the cube lacks the grid x, spatial_ref"):
            open_cube(path)
