"""Tests for building a layer from rasters: reprojection, tiles, nodata, scaling, checks."""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import rasterio
from affine import Affine
from numpy.typing import NDArray
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform_bounds

from ogm_cube import CubeWriter, Grid, Window, assemble, open_cube

#: 60 x 50 pixels of 30 m in UTM 32N, near 70 deg N.
GRID = Grid(32632, (30.0, 30.0), (300_000.0, 7_798_500.0, 301_800.0, 7_800_000.0))
DESCRIPTION: dict[str, Any] = {"long_name": "Surface elevation", "units": "m", "source": "test-dem"}


def _write_tif(
    path: Path,
    data: NDArray[Any],
    crs: str | int,
    transform: Affine,
    *,
    nodata: float | None = None,
    scale: float = 1.0,
    offset: float = 0.0,
) -> Path:
    bands = data if data.ndim == 3 else data[None]
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=bands.shape[1],
        width=bands.shape[2],
        count=bands.shape[0],
        dtype=bands.dtype,
        crs=crs if isinstance(crs, str) else f"EPSG:{crs}",
        transform=transform,
        nodata=nodata,
    ) as dst:
        dst.write(bands)
        if (scale, offset) != (1.0, 0.0):
            dst.scales = (scale,) * bands.shape[0]
            dst.offsets = (offset,) * bands.shape[0]
    return path


def _on_grid(path: Path, data: NDArray[Any], **kwargs: Any) -> Path:
    """A raster in the CRS and resolution of GRID, its top-left pixel at ``row, col``."""
    row, col = kwargs.pop("at", (0, 0))
    left, _, _, top = GRID.bounds
    transform = Affine(30.0, 0.0, left + col * 30.0, 0.0, -30.0, top - row * 30.0)
    return _write_tif(path, data, 32632, transform, **kwargs)


def _wgs84_raster(path: Path) -> Path:
    """A smooth field in EPSG:4326 that covers GRID with a margin."""
    west, south, east, north = GRID.bbox_wgs84
    res = 0.0005
    width = int((east - west + 0.02) / res)
    height = int((north - south + 0.01) / res)
    rows, cols = np.indices((height, width), dtype=np.float32)
    data = 500.0 + rows * 0.7 + cols * 0.3
    transform = Affine(res, 0.0, west - 0.01, 0.0, -res, north + 0.005)
    return _write_tif(path, data, 4326, transform)


def _build(tmp_path: Path, paths: list[Path], **kwargs: Any) -> NDArray[np.float32]:
    out = tmp_path / "cube.nc"
    with CubeWriter(out, GRID) as cube:
        cube.add_layer_from_rasters("dem", paths, **{**DESCRIPTION, **kwargs})
    with open_cube(out) as cube:
        return cube.read(["dem"], Window(0, 0, GRID.height, GRID.width))[0]


def _oracle(path: Path, method: Resampling) -> NDArray[np.float32]:
    """The whole grid reprojected in one call, as rasterio does it without ogm-cube."""
    expected = np.full(GRID.shape, np.nan, dtype=np.float32)
    with rasterio.open(path) as src:
        reproject(
            source=rasterio.band(src, 1),
            destination=expected,
            src_nodata=src.nodata,
            dst_transform=GRID.transform,
            dst_crs=GRID.crs.to_wkt(),
            dst_nodata=np.nan,
            resampling=method,
            tolerance=0,
        )
    return expected


class TestReprojection:
    @pytest.mark.parametrize("method", ["nearest", "bilinear", "cubic", "average"])
    def test_matches_a_direct_rasterio_reprojection(self, tmp_path: Path, method: str) -> None:
        path = _wgs84_raster(tmp_path / "src.tif")
        layer = _build(tmp_path, [path], resampling=method)
        np.testing.assert_array_equal(layer, _oracle(path, Resampling[method]))
        assert not np.isnan(layer).any()

    def test_blocks_do_not_change_the_result(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = _wgs84_raster(tmp_path / "src.tif")
        whole = _build(tmp_path, [path], resampling="bilinear")
        monkeypatch.setattr(assemble, "_BLOCK", 16)
        blocked = _build(tmp_path, [path], resampling="bilinear")
        np.testing.assert_array_equal(blocked, whole)

    def test_an_aligned_raster_is_copied_with_none(self, tmp_path: Path) -> None:
        data = np.arange(GRID.height * GRID.width, dtype=np.float32).reshape(GRID.shape)
        layer = _build(tmp_path, [_on_grid(tmp_path / "a.tif", data)], resampling="none")
        np.testing.assert_array_equal(layer, data)


class TestSeveralRasters:
    def test_two_tiles_fill_the_grid(self, tmp_path: Path) -> None:
        half = GRID.width // 2
        left = _on_grid(tmp_path / "l.tif", np.full((GRID.height, half), 1.0, np.float32))
        right = _on_grid(
            tmp_path / "r.tif", np.full((GRID.height, half), 2.0, np.float32), at=(0, half)
        )
        layer = _build(tmp_path, [left, right], resampling="none")
        assert np.all(layer[:, :half] == 1.0)
        assert np.all(layer[:, half:] == 2.0)

    def test_a_later_raster_replaces_an_earlier_one_where_they_overlap(
        self, tmp_path: Path
    ) -> None:
        first = _on_grid(tmp_path / "1.tif", np.full(GRID.shape, 1.0, np.float32))
        second = _on_grid(tmp_path / "2.tif", np.full((10, 10), 2.0, np.float32), at=(5, 5))
        layer = _build(tmp_path, [first, second], resampling="none")
        assert np.all(layer[5:15, 5:15] == 2.0)
        layer[5:15, 5:15] = 1.0
        assert np.all(layer == 1.0)

    def test_a_raster_in_a_corner_leaves_the_rest_missing(self, tmp_path: Path) -> None:
        corner = _on_grid(tmp_path / "c.tif", np.full((10, 10), 3.0, np.float32), at=(40, 40))
        layer = _build(tmp_path, [corner], resampling="none")
        assert np.all(layer[40:50, 40:50] == 3.0)
        assert np.isnan(layer).sum() == layer.size - 100

    def test_tiles_from_two_utm_zones_fill_one_layer(self, tmp_path: Path) -> None:
        # A raster in UTM 33N that covers the whole grid, and a tile on the grid in UTM 32N that
        # covers its left half and, coming later, replaces it there.
        west, south, east, north = transform_bounds(GRID.crs, "EPSG:32633", *GRID.bounds)
        margin = 1_000.0
        width = int((east - west + 2 * margin) / 30)
        height = int((north - south + 2 * margin) / 30)
        zone_33 = _write_tif(
            tmp_path / "z33.tif",
            np.full((height, width), 2.0, np.float32),
            32633,
            Affine(30, 0, west - margin, 0, -30, north + margin),
        )
        half = GRID.width // 2
        zone_32 = _on_grid(tmp_path / "z32.tif", np.full((GRID.height, half), 1.0, np.float32))
        out = tmp_path / "cube.nc"
        with CubeWriter(out, GRID) as cube:
            cube.add_layer_from_rasters(
                "dem", [zone_33, zone_32], resampling="nearest", **DESCRIPTION
            )
        with open_cube(out) as cube:
            layer = cube.read(["dem"], Window(0, 0, GRID.height, GRID.width))[0]
            info = cube.layers["dem"]
        assert np.all(layer[:, :half] == 1.0)
        assert np.all(layer[:, half:] == 2.0)
        assert info.source_crs == ("EPSG:32633", "EPSG:32632")
        assert info.source_resolution == ((30.0, 30.0), (30.0, 30.0))
        assert info.source_items == ("z33.tif", "z32.tif")

    def test_tiles_of_different_resolution_record_both(self, tmp_path: Path) -> None:
        fine = _on_grid(tmp_path / "f.tif", np.ones((5, 5), np.float32))
        left, _, _, top = GRID.bounds
        coarse = _write_tif(
            tmp_path / "c.tif", np.ones((5, 5), np.float32), 32632, Affine(60, 0, left, 0, -60, top)
        )
        out = tmp_path / "cube.nc"
        with CubeWriter(out, GRID) as cube:
            cube.add_layer_from_rasters("dem", [fine, coarse], resampling="nearest", **DESCRIPTION)
        with open_cube(out) as cube:
            info = cube.layers["dem"]
        assert info.source_crs == ("EPSG:32632", "EPSG:32632")
        assert info.source_resolution == ((30.0, 30.0), (60.0, 60.0))

    def test_tiles_of_one_product_record_their_origin_once(self, tmp_path: Path) -> None:
        half = GRID.width // 2
        left = _on_grid(tmp_path / "l.tif", np.ones((GRID.height, half), np.float32))
        right = _on_grid(tmp_path / "r.tif", np.ones((GRID.height, half), np.float32), at=(0, half))
        out = tmp_path / "cube.nc"
        with CubeWriter(out, GRID) as cube:
            cube.add_layer_from_rasters("dem", [left, right], resampling="none", **DESCRIPTION)
        with open_cube(out) as cube:
            info = cube.layers["dem"]
        assert info.source_crs == ("EPSG:32632",)
        assert info.source_resolution == ((30.0, 30.0),)
        assert info.source_items == ("l.tif", "r.tif")

    def test_none_is_rejected_if_one_of_several_rasters_is_in_another_crs(
        self, tmp_path: Path
    ) -> None:
        on_grid = _on_grid(tmp_path / "u.tif", np.ones((5, 5), np.float32))
        other = _wgs84_raster(tmp_path / "w.tif")
        with pytest.raises(ValueError, match="CRS and resolution of the grid"):
            _build(tmp_path, [on_grid, other], resampling="none")


class TestValues:
    def test_nodata_of_the_source_becomes_nan(self, tmp_path: Path) -> None:
        data = np.full(GRID.shape, 5.0, np.float32)
        data[:10] = -9999.0
        layer = _build(
            tmp_path, [_on_grid(tmp_path / "n.tif", data, nodata=-9999.0)], resampling="none"
        )
        assert np.all(np.isnan(layer[:10]))
        assert np.all(layer[10:] == 5.0)

    def test_without_declared_nodata_a_zero_stays_a_value(self, tmp_path: Path) -> None:
        classes = np.zeros(GRID.shape, np.uint8)
        classes[:, ::2] = 255
        layer = _build(tmp_path, [_on_grid(tmp_path / "k.tif", classes)], resampling="none")
        assert not np.isnan(layer).any()
        assert set(np.unique(layer)) == {0.0, 255.0}

    def test_scale_and_offset_of_the_band_are_applied(self, tmp_path: Path) -> None:
        digital = np.full(GRID.shape, 20_000, np.uint16)
        path = _on_grid(tmp_path / "s.tif", digital, scale=0.0000275, offset=-0.2)
        layer = _build(tmp_path, [path], resampling="none")
        np.testing.assert_allclose(layer, 20_000 * 0.0000275 - 0.2, rtol=1e-6)

    def test_given_scale_and_offset_decode_a_raster_without_them(self, tmp_path: Path) -> None:
        digital = np.full(GRID.shape, 2_500, np.uint16)
        path = _on_grid(tmp_path / "raw.tif", digital)
        layer = _build(tmp_path, [path], resampling="none", scale=0.0001, offset=-0.1)
        np.testing.assert_allclose(layer, 2_500 * 0.0001 - 0.1, rtol=1e-6)

    def test_given_scale_and_offset_replace_the_stored_ones(self, tmp_path: Path) -> None:
        digital = np.full(GRID.shape, 2_500, np.uint16)
        path = _on_grid(tmp_path / "s.tif", digital, scale=0.0000275, offset=-0.2)
        layer = _build(tmp_path, [path], resampling="none", scale=0.0001, offset=-0.1)
        np.testing.assert_allclose(layer, 2_500 * 0.0001 - 0.1, rtol=1e-6)

    @pytest.mark.parametrize(
        ("given", "expected"),
        [({"scale": 0.0001}, 2_500 * 0.0001 - 0.2), ({"offset": 0.0}, 2_500 * 0.0000275)],
    )
    def test_a_value_not_given_stays_as_stored(
        self, tmp_path: Path, given: dict[str, float], expected: float
    ) -> None:
        digital = np.full(GRID.shape, 2_500, np.uint16)
        path = _on_grid(tmp_path / "s.tif", digital, scale=0.0000275, offset=-0.2)
        layer = _build(tmp_path, [path], resampling="none", **given)
        np.testing.assert_allclose(layer, expected, rtol=1e-6)

    def test_scale_and_offset_apply_after_resampling(self, tmp_path: Path) -> None:
        path = _wgs84_raster(tmp_path / "src.tif")
        plain = _build(tmp_path, [path], resampling="bilinear")
        decoded = _build(tmp_path, [path], resampling="bilinear", scale=2.0, offset=-1.0)
        np.testing.assert_allclose(decoded, plain * 2.0 - 1.0, rtol=1e-6)

    def test_another_band_can_be_read(self, tmp_path: Path) -> None:
        data = np.stack(
            [np.full(GRID.shape, 1.0, np.float32), np.full(GRID.shape, 2.0, np.float32)]
        )
        layer = _build(
            tmp_path, [_on_grid(tmp_path / "m.tif", data)], resampling="none", band_index=2
        )
        assert np.all(layer == 2.0)


class TestChecks:
    def test_none_is_rejected_for_a_raster_off_the_pixel_grid(self, tmp_path: Path) -> None:
        left, _, _, top = GRID.bounds
        shifted = _write_tif(
            tmp_path / "s.tif",
            np.ones((5, 5), np.float32),
            32632,
            Affine(30, 0, left + 15, 0, -30, top),
        )
        with pytest.raises(ValueError, match="aligned with the pixels of the grid"):
            _build(tmp_path, [shifted], resampling="none")

    def test_none_is_rejected_for_another_crs(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="CRS and resolution of the grid"):
            _build(tmp_path, [_wgs84_raster(tmp_path / "w.tif")], resampling="none")

    def test_a_missing_band_is_rejected(self, tmp_path: Path) -> None:
        path = _on_grid(tmp_path / "a.tif", np.ones((5, 5), np.float32))
        with pytest.raises(ValueError, match="has 1 band"):
            _build(tmp_path, [path], resampling="none", band_index=2)

    def test_a_raster_without_crs_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "nocrs.tif"
        with rasterio.open(
            path,
            "w",
            driver="GTiff",
            height=5,
            width=5,
            count=1,
            dtype="float32",
            transform=Affine(30, 0, 300_000, 0, -30, 7_800_000),
        ) as dst:
            dst.write(np.ones((1, 5, 5), np.float32))
        with pytest.raises(ValueError, match="has no CRS"):
            _build(tmp_path, [path], resampling="nearest")

    def test_at_least_one_raster_is_needed(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="at least one raster"):
            _build(tmp_path, [], resampling="nearest")

    def test_a_raster_outside_the_grid_is_rejected(self, tmp_path: Path) -> None:
        far = _write_tif(
            tmp_path / "far.tif",
            np.ones((5, 5), np.float32),
            32632,
            Affine(30, 0, 900_000, 0, -30, 1_000_000),
        )
        with pytest.raises(ValueError, match="none of the rasters reaches the grid"):
            _build(tmp_path, [far], resampling="bilinear")

    def test_a_failed_layer_is_not_added(self, tmp_path: Path) -> None:
        out = tmp_path / "cube.nc"
        far = _write_tif(
            tmp_path / "far.tif",
            np.ones((5, 5), np.float32),
            32632,
            Affine(30, 0, 900_000, 0, -30, 1_000_000),
        )
        with CubeWriter(out, GRID) as cube, pytest.raises(ValueError):
            cube.add_layer_from_rasters("dem", [far], resampling="bilinear", **DESCRIPTION)
        with open_cube(out) as cube:
            assert cube.layers == {}

    @pytest.mark.parametrize(
        "given",
        [
            {"scale": 0.0},
            {"scale": float("nan")},
            {"scale": float("inf")},
            {"offset": float("nan")},
        ],
    )
    def test_an_unusable_scale_or_offset_is_rejected(
        self, tmp_path: Path, given: dict[str, float]
    ) -> None:
        path = _on_grid(tmp_path / "a.tif", np.ones(GRID.shape, np.float32))
        out = tmp_path / "cube.nc"
        with CubeWriter(out, GRID) as cube, pytest.raises(ValueError, match="finite number"):
            cube.add_layer_from_rasters("dem", [path], resampling="none", **DESCRIPTION, **given)
        with open_cube(out) as cube:
            assert cube.layers == {}


class TestLayerInfo:
    def test_source_crs_resolution_and_items_come_from_the_rasters(self, tmp_path: Path) -> None:
        path = _wgs84_raster(tmp_path / "N69E009.tif")
        out = tmp_path / "cube.nc"
        with CubeWriter(out, GRID) as cube:
            cube.add_layer_from_rasters(
                "dem", [path], resampling="bilinear", vertical_datum="EGM2008", **DESCRIPTION
            )
        with open_cube(out) as cube:
            info = cube.layers["dem"]
        assert info.source_crs == ("EPSG:4326",)
        assert info.source_resolution[0] == pytest.approx((0.0005, 0.0005))
        assert info.source_items == ("N69E009.tif",)
        assert info.resampling == "bilinear"
        assert info.vertical_datum == "EGM2008"
        assert info.source == "test-dem"


def _infinite_bounds(*_: object, **__: object) -> tuple[float, ...]:
    return (np.inf,) * 4


class TestFootprint:
    def test_a_global_raster_reaches_a_utm_grid(self, tmp_path: Path) -> None:
        res = 0.25
        rows, cols = np.indices((int(180 / res), int(360 / res)), dtype=np.float32)
        path = _write_tif(
            tmp_path / "global.tif", rows + cols, 4326, Affine(res, 0, -180, 0, -res, 90)
        )
        layer = _build(tmp_path, [path], resampling="bilinear")
        np.testing.assert_array_equal(layer, _oracle(path, Resampling.bilinear))
        assert not np.isnan(layer).any()

    def test_a_raster_outside_the_grid_is_skipped_among_others(self, tmp_path: Path) -> None:
        inside = _on_grid(tmp_path / "in.tif", np.full(GRID.shape, 4.0, np.float32))
        # On the pixels of the grid, but far away.
        far = _on_grid(tmp_path / "far.tif", np.ones((5, 5), np.float32), at=(-20_000, 20_000))
        assert np.all(_build(tmp_path, [inside, far], resampling="none") == 4.0)

    def test_an_untransformable_footprint_falls_back_to_the_whole_grid(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = _wgs84_raster(tmp_path / "src.tif")
        expected = _build(tmp_path, [path], resampling="bilinear")
        monkeypatch.setattr(assemble, "transform_bounds", _infinite_bounds)
        with rasterio.open(path) as src:
            assert assemble._footprint(src, GRID) == Window(0, 0, GRID.height, GRID.width)
            assert assemble._kernel_scales(src, GRID, Window(0, 0, 1, 1)) == (1.0, 1.0)
        monkeypatch.undo()
        np.testing.assert_array_equal(_build(tmp_path, [path], resampling="bilinear"), expected)


class _RangeHandler(BaseHTTPRequestHandler):
    """Serves the files it was given and answers range requests, as GDAL's /vsicurl/ needs.

    Files come from a mapping of URL paths to bytes, never from the file system, so a request
    cannot reach other files.
    """

    files: dict[str, bytes]
    ranges: list[str]

    def do_HEAD(self) -> None:
        self._serve(with_body=False)

    def do_GET(self) -> None:
        self._serve(with_body=True)

    def _serve(self, *, with_body: bool) -> None:
        data = self.files.get(self.path)
        if data is None:
            self.send_error(404)
            return
        start, end = 0, len(data) - 1
        requested = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if requested:
            start = int(requested[1])
            end = min(int(requested[2] or end), end)
            self.ranges.append(requested[0])
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        else:
            self.send_response(200)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        if with_body:
            self.wfile.write(data[start : end + 1])

    def log_message(self, *_: Any) -> None:
        pass


@dataclass
class _WebServer:
    url: str
    files: dict[str, bytes]
    ranges: list[str]


@pytest.fixture
def web_server() -> Iterator[_WebServer]:
    """A web server on the loopback interface for the files put into ``files``."""
    web = _WebServer("", {}, [])
    handler = type("Handler", (_RangeHandler,), {"files": web.files, "ranges": web.ranges})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    web.url = f"http://127.0.0.1:{server.server_address[1]}"
    yield web
    server.shutdown()
    server.server_close()


class TestGdalPaths:
    def test_a_raster_in_memory_is_read(self, tmp_path: Path) -> None:
        path = _wgs84_raster(tmp_path / "src.tif")
        expected = _build(tmp_path, [path], resampling="bilinear")
        with rasterio.MemoryFile(path.read_bytes(), filename="src.tif") as memory:
            assert memory.name.startswith("/vsimem/")
            layer = _build(tmp_path, [memory.name], resampling="bilinear")
        np.testing.assert_array_equal(layer, expected)

    def test_a_raster_on_a_web_server_is_read_in_ranges(
        self, tmp_path: Path, web_server: _WebServer
    ) -> None:
        path = _wgs84_raster(tmp_path / "src.tif")
        web_server.files["/src.tif"] = path.read_bytes()
        expected = _build(tmp_path, [path], resampling="bilinear")
        out = tmp_path / "remote.nc"
        with (
            rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="0"),
            CubeWriter(out, GRID) as cube,
        ):
            cube.add_layer_from_rasters(
                "dem", [f"/vsicurl/{web_server.url}/src.tif"], resampling="bilinear", **DESCRIPTION
            )
        with open_cube(out) as cube:
            layer = cube.read(["dem"], Window(0, 0, GRID.height, GRID.width))[0]
            assert cube.layers["dem"].source_items == (f"{web_server.url}/src.tif",)
        np.testing.assert_array_equal(layer, expected)
        assert web_server.ranges
