"""Tests for checking a cube: a sound cube, every kind of problem, and the report."""

from __future__ import annotations

from pathlib import Path

import netCDF4
import numpy as np
import pytest
from numpy.typing import NDArray

from ogm_cube import CheckResult, CubeWriter, Grid, LayerInfo, Window, file_sha256, validate

#: 30 x 30 pixels of 30 m in UTM 32N.
GRID = Grid(32632, (30.0, 30.0), (300_000.0, 7_799_100.0, 300_900.0, 7_800_000.0))
INFO = LayerInfo(
    long_name="Surface elevation",
    units="m",
    source="test-source",
    source_crs="EPSG:4326",
    source_resolution=(1 / 3600, 1 / 3600),
    resampling="bilinear",
)


def _whole() -> Window:
    return Window(0, 0, GRID.height, GRID.width)


def _write(path: Path, layers: dict[str, NDArray[np.float32]], info: LayerInfo = INFO) -> Path:
    with CubeWriter(path, GRID) as cube:
        for name, data in layers.items():
            cube.add_layer(name, info)
            cube.write(name, _whole(), data)
    return path


def _filled(value: float) -> NDArray[np.float32]:
    return np.full(GRID.shape, value, dtype=np.float32)


@pytest.fixture
def cube_path(tmp_path: Path) -> Path:
    return _write(tmp_path / "cube.nc", {"dem": _filled(120.0), "slope": _filled(0.0)})


def _names(checks: tuple[CheckResult, ...]) -> list[tuple[str, str | None]]:
    return [(c.name, c.layer) for c in checks]


def _add_variable(path: Path, name: str, dtype: str, dimensions: tuple[str, ...]) -> None:
    """Add a variable carrying a layer's attributes but not its structure."""
    with netCDF4.Dataset(path, "a") as ds:
        attributes = {k: ds["dem"].getncattr(k) for k in ds["dem"].ncattrs() if k != "_FillValue"}
        variable = ds.createVariable(name, dtype, dimensions)
        variable.setncatts(attributes)


class TestSoundCube:
    def test_every_check_passes(self, cube_path: Path) -> None:
        report = validate(cube_path)
        assert report.passed
        assert report.failed == ()
        assert _names(report.checks) == [
            ("format", None),
            ("layers", None),
            ("structure", "dem"),
            ("valid_pixels", "dem"),
            ("finite", "dem"),
            ("structure", "slope"),
            ("valid_pixels", "slope"),
            ("finite", "slope"),
        ]

    def test_zeros_are_data(self, cube_path: Path) -> None:
        assert validate(cube_path).valid_fractions["slope"] == 1.0

    def test_valid_fraction_counts_pixels_without_nan(self, tmp_path: Path) -> None:
        data = _filled(1.0)
        data[:10] = np.nan  # 10 of 30 rows
        report = validate(_write(tmp_path / "part.nc", {"dem": data}))
        assert report.passed
        assert report.valid_fractions["dem"] == pytest.approx(2 / 3)

    def test_counts_are_the_same_across_blocks(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        data = _filled(1.0)
        data[3:17, 5:29] = np.nan
        data[25, 27] = np.inf
        path = _write(tmp_path / "blocks.nc", {"dem": data})
        whole = validate(path)
        monkeypatch.setattr("ogm_cube.assemble._BLOCK", 7)
        blocked = validate(path)
        assert blocked.valid_fractions == whole.valid_fractions
        assert blocked.checks == whole.checks

    def test_report_carries_the_hash_of_the_file(self, cube_path: Path) -> None:
        assert validate(cube_path).sha256 == file_sha256(cube_path)


class TestProblems:
    def test_a_layer_without_data_fails(self, tmp_path: Path) -> None:
        report = validate(_write(tmp_path / "empty.nc", {"dem": _filled(np.nan)}))
        (failed,) = report.failed
        assert (failed.name, failed.layer, failed.detail) == (
            "valid_pixels",
            "dem",
            "no pixel holds data",
        )
        assert report.valid_fractions["dem"] == 0.0

    def test_an_empty_incomplete_layer_names_the_reason(self, tmp_path: Path) -> None:
        info = LayerInfo(**{**vars(INFO), "incomplete": "source failed: timeout"})
        report = validate(_write(tmp_path / "empty.nc", {"dem": _filled(np.nan)}, info))
        (failed,) = report.failed
        assert failed.detail.endswith("marked incomplete: source failed: timeout")

    def test_infinite_values_fail(self, tmp_path: Path) -> None:
        data = _filled(1.0)
        data[0, :2] = [np.inf, -np.inf]
        (failed,) = validate(_write(tmp_path / "inf.nc", {"dem": data})).failed
        assert (failed.name, failed.detail) == ("finite", "2 infinite value(s)")

    def test_a_cube_without_layers_fails(self, tmp_path: Path) -> None:
        (failed,) = validate(_write(tmp_path / "none.nc", {})).failed
        assert (failed.name, failed.detail) == ("layers", "the cube has no layers")

    def test_a_layer_of_another_data_type_fails(self, cube_path: Path) -> None:
        _add_variable(cube_path, "wide", "f8", ("y", "x"))
        report = validate(cube_path)
        (failed,) = report.failed
        assert (failed.name, failed.layer) == ("structure", "wide")
        assert "data type float64" in failed.detail
        assert "fill value None, expected NaN" in failed.detail
        assert "wide" not in report.valid_fractions

    def test_a_layer_with_other_dimensions_fails(self, cube_path: Path) -> None:
        _add_variable(cube_path, "row", "f4", ("x",))
        with netCDF4.Dataset(cube_path, "a") as ds:
            ds["row"].delncattr("grid_mapping")
        (failed,) = validate(cube_path).failed
        assert "dimensions ('x',), expected ('y', 'x')" in failed.detail
        assert "grid_mapping is not 'spatial_ref'" in failed.detail

    def test_every_problem_is_reported_at_once(self, tmp_path: Path) -> None:
        data = _filled(1.0)
        data[0, 0] = np.inf
        path = _write(tmp_path / "many.nc", {"dem": _filled(np.nan), "b": data})
        _add_variable(path, "wide", "f8", ("y", "x"))
        report = validate(path)
        assert _names(report.failed) == [
            ("valid_pixels", "dem"),
            ("finite", "b"),
            ("structure", "wide"),
        ]


class TestUnreadableFiles:
    def _only_format_failed(self, path: Path, message: str) -> None:
        report = validate(path)
        (check,) = report.checks
        assert (check.name, check.passed) == ("format", False)
        assert message in check.detail
        assert report.sha256 == file_sha256(path)

    def test_a_netcdf_file_that_is_no_cube(self, tmp_path: Path) -> None:
        path = tmp_path / "foreign.nc"
        with netCDF4.Dataset(path, "w") as ds:
            ds.title = "not a cube"
        self._only_format_failed(path, "not an ogm-cube file")

    def test_an_unknown_format_version(self, cube_path: Path) -> None:
        with netCDF4.Dataset(cube_path, "a") as ds:
            ds.ogm_cube_format = "9.0"
        self._only_format_failed(cube_path, "unsupported format version '9.0'")

    def test_a_layer_without_its_identifier(self, cube_path: Path) -> None:
        with netCDF4.Dataset(cube_path, "a") as ds:
            ds["dem"].delncattr("layer_id")
        self._only_format_failed(cube_path, "layer 'dem' lacks the required attribute layer_id")

    def test_a_grid_without_its_transform(self, cube_path: Path) -> None:
        with netCDF4.Dataset(cube_path, "a") as ds:
            ds["spatial_ref"].delncattr("GeoTransform")
        self._only_format_failed(cube_path, "lacks the required attribute GeoTransform")

    def test_a_file_that_is_not_netcdf(self, tmp_path: Path) -> None:
        path = tmp_path / "text.nc"
        path.write_bytes(b"just text")
        self._only_format_failed(path, "Unknown file format")

    def test_a_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            validate(tmp_path / "missing.nc")
