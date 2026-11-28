"""Tests for Grid: geometry, input checks and the WGS84 bounding box.

The 36 km scenes at three latitudes show why the bounding box follows the edges: the error of
the corners-only box grows with latitude.
"""

from __future__ import annotations

import math

import pytest
from affine import Affine
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError

from ogm_cube import BBox, Grid

#: 36 km scenes in UTM, keyed by approximate latitude.
_SCENES = {
    "45N": Grid(32633, (10.0, 10.0), (500_000.0, 4_964_000.0, 536_000.0, 5_000_000.0)),
    "70N": Grid(32632, (30.0, 30.0), (300_000.0, 7_764_000.0, 336_000.0, 7_800_000.0)),
    "75N": Grid(32633, (10.0, 10.0), (400_000.0, 8_364_000.0, 436_000.0, 8_400_000.0)),
}

_METRES_PER_DEGREE = 111_000


def _densely_sampled_envelope(grid: Grid, points_per_edge: int = 2001) -> BBox:
    """Envelope in WGS84 from many points along every edge, computed without transform_bounds."""
    left, bottom, right, top = grid.bounds
    steps = [i / (points_per_edge - 1) for i in range(points_per_edge)]
    xs = [left + s * (right - left) for s in steps]
    ys = [bottom + s * (top - bottom) for s in steps]
    edge = (
        [(x, bottom) for x in xs]
        + [(x, top) for x in xs]
        + [(left, y) for y in ys]
        + [(right, y) for y in ys]
    )
    transformer = Transformer.from_crs(grid.crs, 4326, always_xy=True)
    lons, lats = transformer.transform([p[0] for p in edge], [p[1] for p in edge])
    return min(lons), min(lats), max(lons), max(lats)


def _corners_only(grid: Grid) -> BBox:
    """The bottom-left and top-right corners transformed, without the edges between them."""
    left, bottom, right, top = grid.bounds
    transformer = Transformer.from_crs(grid.crs, 4326, always_xy=True)
    lon_a, lat_a = transformer.transform(left, bottom)
    lon_b, lat_b = transformer.transform(right, top)
    return min(lon_a, lon_b), min(lat_a, lat_b), max(lon_a, lon_b), max(lat_a, lat_b)


def _largest_difference_m(a: BBox, b: BBox) -> float:
    return max(abs(x - y) for x, y in zip(a, b, strict=True)) * _METRES_PER_DEGREE


class TestGeometry:
    def test_shape_is_height_then_width(self) -> None:
        grid = Grid("EPSG:32633", (10.0, 10.0), (0.0, 0.0, 300.0, 200.0))
        assert grid.shape == (20, 30)
        assert (grid.height, grid.width) == (20, 30)

    def test_pixels_may_differ_in_x_and_y(self) -> None:
        grid = Grid(4326, (0.5, 0.25), (10.0, 50.0, 12.0, 51.0))
        assert grid.shape == (4, 4)

    def test_transform_maps_pixel_edges_from_the_top_left_corner(self) -> None:
        grid = Grid(32633, (10.0, 20.0), (1000.0, 2000.0, 1100.0, 2200.0))
        assert grid.transform == Affine(10.0, 0.0, 1000.0, 0.0, -20.0, 2200.0)
        assert grid.transform @ (0, 0) == (1000.0, 2200.0)
        assert grid.transform @ (grid.width, grid.height) == (1100.0, 2000.0)

    def test_crs_accepts_epsg_code_string_and_crs_alike(self) -> None:
        bounds = (0.0, 0.0, 100.0, 100.0)
        crs_inputs = (32633, "EPSG:32633", CRS.from_epsg(32633))
        grids = {Grid(crs, (10.0, 10.0), bounds) for crs in crs_inputs}
        assert len(grids) == 1
        assert next(iter(grids)).crs == CRS.from_epsg(32633)

    def test_integer_input_is_stored_as_float(self) -> None:
        grid = Grid(32633, (10, 10), (0, 0, 100, 100))
        assert grid.resolution == (10.0, 10.0)
        assert all(isinstance(v, float) for v in grid.bounds)

    def test_floating_point_noise_in_the_bounds_is_tolerated(self) -> None:
        grid = Grid(4326, (0.1, 0.1), (0.0, 0.0, 0.1 * 3, 0.7))
        assert grid.shape == (7, 3)


class TestEqualityAndHash:
    def test_grid_is_immutable(self) -> None:
        grid = Grid(32633, (10.0, 10.0), (0.0, 0.0, 100.0, 100.0))
        with pytest.raises(AttributeError):
            grid.resolution = (20.0, 20.0)  # type: ignore[misc]

    def test_equal_grids_hash_equally_whatever_the_crs_text(self) -> None:
        bounds = (0.0, 0.0, 100.0, 100.0)
        from_epsg = Grid(32633, (10.0, 10.0), bounds)
        from_proj4 = Grid("+proj=utm +zone=33 +datum=WGS84 +units=m +no_defs", (10.0, 10.0), bounds)
        assert from_epsg == from_proj4
        assert hash(from_epsg) == hash(from_proj4)
        assert len({from_epsg, from_proj4}) == 1

    def test_grids_with_different_crs_are_not_equal(self) -> None:
        bounds = (0.0, 0.0, 100.0, 100.0)
        assert Grid(32633, (10.0, 10.0), bounds) != Grid(32632, (10.0, 10.0), bounds)


class TestInvalidInput:
    @pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan])
    def test_resolution_must_be_finite(self, value: float) -> None:
        with pytest.raises(ValueError, match="must be finite"):
            Grid(32633, (value, 10.0), (0.0, 0.0, 100.0, 100.0))

    @pytest.mark.parametrize("value", [math.inf, math.nan])
    def test_bounds_must_be_finite(self, value: float) -> None:
        with pytest.raises(ValueError, match="must be finite"):
            Grid(32633, (10.0, 10.0), (0.0, 0.0, value, 100.0))

    @pytest.mark.parametrize("resolution", [(0.0, 10.0), (10.0, -10.0)])
    def test_resolution_must_be_positive(self, resolution: tuple[float, float]) -> None:
        with pytest.raises(ValueError, match="resolution must be positive"):
            Grid(32633, resolution, (0.0, 0.0, 100.0, 100.0))

    @pytest.mark.parametrize(
        "bounds",
        [(100.0, 0.0, 0.0, 100.0), (0.0, 100.0, 100.0, 0.0), (0.0, 0.0, 0.0, 100.0)],
        ids=["x reversed", "y reversed", "empty"],
    )
    def test_bounds_must_not_be_empty_or_reversed(
        self, bounds: tuple[float, float, float, float]
    ) -> None:
        with pytest.raises(ValueError, match="left < right and bottom < top"):
            Grid(32633, (10.0, 10.0), bounds)

    def test_extent_off_the_x_resolution_names_the_axis_and_both_fitting_ends(self) -> None:
        with pytest.raises(
            ValueError, match=r"along x \(1001\) .* an end of 1000 or 1010 would fit"
        ):
            Grid(32633, (10.0, 10.0), (0.0, 0.0, 1001.0, 1000.0))

    def test_extent_off_the_y_resolution_names_the_axis(self) -> None:
        with pytest.raises(ValueError, match="along y"):
            Grid(32633, (10.0, 10.0), (0.0, 0.0, 1000.0, 1001.0))

    def test_extent_below_one_pixel_names_a_single_fitting_end(self) -> None:
        with pytest.raises(ValueError, match=r"an end of 10 would fit$"):
            Grid(32633, (10.0, 10.0), (0.0, 0.0, 4.0, 10.0))

    def test_message_hides_floating_point_noise(self) -> None:
        with pytest.raises(ValueError, match=r"an end of 0\.3 or 0\.4 would fit$"):
            Grid(4326, (0.1, 0.1), (0.0, 0.0, 0.35, 1.0))

    def test_unknown_crs_is_rejected(self) -> None:
        with pytest.raises(CRSError):
            Grid("EPSG:0", (10.0, 10.0), (0.0, 0.0, 100.0, 100.0))


class TestBboxWgs84:
    def test_order_is_west_south_east_north(self) -> None:
        west, south, east, north = _SCENES["45N"].bbox_wgs84
        assert west < east
        assert south < north
        assert 14.0 < west < 16.0
        assert 44.0 < south < 46.0

    @pytest.mark.parametrize("scene", _SCENES)
    def test_is_the_envelope_of_the_densified_edges(self, scene: str) -> None:
        grid = _SCENES[scene]
        assert grid.bbox_wgs84 == pytest.approx(_densely_sampled_envelope(grid), abs=1e-6)

    def test_two_corners_fall_kilometres_short_at_high_latitude(self) -> None:
        grid = _SCENES["70N"]
        envelope, corners = grid.bbox_wgs84, _corners_only(grid)
        assert _largest_difference_m(envelope, corners) > 1_000
        assert envelope[0] <= corners[0]
        assert envelope[2] >= corners[2]

    def test_two_corners_are_close_at_mid_latitude(self) -> None:
        grid = _SCENES["45N"]
        assert _largest_difference_m(grid.bbox_wgs84, _corners_only(grid)) < 500

    def test_west_exceeds_east_across_the_antimeridian(self) -> None:
        grid = Grid(32660, (1000.0, 1000.0), (700_000.0, 5_000_000.0, 900_000.0, 5_100_000.0))
        west, _, east, _ = grid.bbox_wgs84
        assert west > 179.0
        assert east < -177.0

    def test_a_grid_around_the_pole_reaches_90_and_spans_all_longitudes(self) -> None:
        grid = Grid(3413, (1000.0, 1000.0), (-100_000.0, -100_000.0, 100_000.0, 100_000.0))
        west, _, east, north = grid.bbox_wgs84
        assert north == pytest.approx(90.0)
        assert (west, east) == pytest.approx((-180.0, 180.0))

    @pytest.mark.parametrize("crs", ["EPSG:4326", "OGC:CRS84"])
    def test_a_grid_in_wgs84_returns_its_own_bounds(self, crs: str) -> None:
        bounds = (10.0, 50.0, 10.1, 50.1)
        assert Grid(crs, (0.001, 0.001), bounds).bbox_wgs84 == pytest.approx(bounds)

    def test_is_computed_once(self) -> None:
        grid = Grid(32633, (10.0, 10.0), (500_000.0, 4_999_000.0, 501_000.0, 5_000_000.0))
        assert grid.bbox_wgs84 is grid.bbox_wgs84
