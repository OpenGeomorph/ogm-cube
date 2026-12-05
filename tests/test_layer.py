"""Tests for LayerInfo: required fields, normalisation, cleaning, attribute round trip."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import pytest
from pyproj import CRS
from pyproj.exceptions import CRSError

from ogm_cube import RESAMPLING, LayerInfo
from ogm_cube.layer import _from_attributes, _to_attributes

REQUIRED: dict[str, Any] = {
    "long_name": "Surface elevation",
    "units": "m",
    "source": "copernicus-dem-glo30",
    "source_crs": "EPSG:4326",
    "source_resolution": (1 / 3600, 1 / 3600),
    "resampling": "bilinear",
}


def _info(**overrides: Any) -> LayerInfo:
    return LayerInfo(**{**REQUIRED, **overrides})


class TestRequiredFields:
    @pytest.mark.parametrize("name", ["long_name", "units", "source", "resampling"])
    def test_required_text_must_not_be_empty(self, name: str) -> None:
        with pytest.raises(ValueError, match=f"{name} must not be empty"):
            _info(**{name: ""})

    def test_resampling_must_be_a_known_method(self) -> None:
        with pytest.raises(ValueError, match="resampling 'smooth' is not one of"):
            _info(resampling="smooth")

    @pytest.mark.parametrize("method", sorted(RESAMPLING))
    def test_every_known_resampling_method_is_accepted(self, method: str) -> None:
        assert _info(resampling=method).resampling == method

    @pytest.mark.parametrize(
        "resolution", [(0.0, 30.0), (30.0, -1.0), (math.nan, 30.0), (math.inf, 30.0)]
    )
    def test_source_resolution_must_be_positive_and_finite(
        self, resolution: tuple[float, float]
    ) -> None:
        with pytest.raises(ValueError, match="source_resolution must be two positive numbers"):
            _info(source_resolution=resolution)

    def test_source_resolution_is_stored_as_floats(self) -> None:
        assert _info(source_resolution=(30, 30)).source_resolution == ((30.0, 30.0),)


class TestSourceCrs:
    @pytest.mark.parametrize("text", ["EPSG:4326", "epsg:4326", CRS.from_epsg(4326).to_wkt()])
    def test_an_exact_epsg_match_is_stored_as_its_code(self, text: str) -> None:
        assert _info(source_crs=text).source_crs == ("EPSG:4326",)

    def test_a_crs_without_exact_epsg_match_is_stored_as_wkt(self) -> None:
        stored = _info(source_crs="+proj=laea +lat_0=52 +lon_0=10 +ellps=GRS80").source_crs[0]
        assert stored.startswith("PROJCRS")
        operation = CRS.from_wkt(stored).coordinate_operation
        assert operation is not None
        assert operation.method_name == "Lambert Azimuthal Equal Area"

    def test_an_invalid_crs_is_rejected(self) -> None:
        with pytest.raises(CRSError):
            _info(source_crs="no such crs")


class TestSeveralSources:
    def test_each_source_has_its_crs_and_resolution(self) -> None:
        info = _info(
            source_crs=("EPSG:32632", "epsg:32633"), source_resolution=((10, 10), (20.0, 20.0))
        )
        assert info.source_crs == ("EPSG:32632", "EPSG:32633")
        assert info.source_resolution == ((10.0, 10.0), (20.0, 20.0))

    def test_a_repeated_combination_is_kept_once(self) -> None:
        info = _info(
            source_crs=("EPSG:32632", "EPSG:32633", "EPSG:32632", "EPSG:32632"),
            source_resolution=((10, 10), (10, 10), (10, 10), (20, 20)),
        )
        assert info.source_crs == ("EPSG:32632", "EPSG:32633", "EPSG:32632")
        assert info.source_resolution == ((10.0, 10.0), (10.0, 10.0), (20.0, 20.0))

    def test_crs_and_resolutions_must_describe_the_same_sources(self) -> None:
        with pytest.raises(ValueError, match="got 2 CRS and 1 resolutions"):
            _info(source_crs=("EPSG:32632", "EPSG:32633"), source_resolution=((10, 10),))
        with pytest.raises(ValueError, match="got 0 CRS and 1 resolutions"):
            _info(source_crs=(), source_resolution=(10.0, 10.0))

    @pytest.mark.parametrize("resolution", [(10.0,), (10.0, 10.0, 10.0), ((10.0, 10.0, 10.0),)])
    def test_a_resolution_must_be_pairs(self, resolution: Any) -> None:
        with pytest.raises(ValueError, match="one pair"):
            _info(source_resolution=resolution)


class TestOptionalFields:
    @pytest.mark.parametrize("name", ["wavelength", "bandwidth"])
    @pytest.mark.parametrize("value", [0.0, -665.0, math.nan])
    def test_wavelength_and_bandwidth_must_be_positive(self, name: str, value: float) -> None:
        with pytest.raises(ValueError, match=f"{name} must be a positive number of nm"):
            _info(**{name: value})

    @pytest.mark.parametrize(
        "text", ["2025-07-14", "2025-07-14T10:30:31", "2025-07-14T10:30:31+00:00"]
    )
    def test_iso_dates_and_times_are_accepted(self, text: str) -> None:
        assert _info(acquisition_time=text).acquisition_time == text

    def test_a_time_that_is_not_iso_8601_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="not an ISO 8601"):
            _info(acquisition_time="14.07.2025")


class TestPeriod:
    @pytest.mark.parametrize(
        ("start", "end"),
        [
            ("2025-07-14", "2025-07-17"),
            ("2025-07-14", "2025-07-14"),
            ("2025-07-14T10:30:31", "2025-07-14T10:30:45"),
            ("2025-07-14T10:30:31", "2025-07-14"),  # the date includes the whole day
            ("2025-07-14T12:00:00+02:00", "2025-07-14T10:30:00+00:00"),
        ],
    )
    def test_a_period_is_stored_as_given(self, start: str, end: str) -> None:
        info = _info(acquisition_time=start, acquisition_end=end)
        assert (info.acquisition_time, info.acquisition_end) == (start, end)
        assert _from_attributes("dem", _to_attributes(info)) == info

    @pytest.mark.parametrize(
        ("start", "end"),
        [
            ("2025-07-14", "2025-07-13"),
            ("2025-07-14T10:30:31", "2025-07-14T10:30:30"),
            ("2025-07-14T10:30:31", "2025-07-13"),
            ("2025-07-14T12:00:00+00:00", "2025-07-14T13:00:00+02:00"),
        ],
    )
    def test_the_end_must_not_be_earlier(self, start: str, end: str) -> None:
        with pytest.raises(ValueError, match="is earlier than acquisition_time"):
            _info(acquisition_time=start, acquisition_end=end)

    def test_an_end_needs_a_start(self) -> None:
        with pytest.raises(ValueError, match="acquisition_end needs acquisition_time"):
            _info(acquisition_end="2025-07-14")

    def test_times_with_and_without_utc_offset_are_not_mixed(self) -> None:
        with pytest.raises(ValueError, match="both have a UTC offset"):
            _info(
                acquisition_time="2025-07-14T10:30:31",
                acquisition_end="2025-07-15T10:30:31+00:00",
            )

    def test_an_end_that_is_not_iso_8601_is_rejected(self) -> None:
        with pytest.raises(ValueError, match=r"acquisition_end .* is not an ISO 8601"):
            _info(acquisition_time="2025-07-14", acquisition_end="17.07.2025")


class TestFlags:
    def test_values_and_meanings_are_stored_as_tuples(self) -> None:
        info = _info(flag_values=[4, 5], flag_meanings=["vegetation", "not_vegetated"])
        assert info.flag_values == (4.0, 5.0)
        assert info.flag_meanings == ("vegetation", "not_vegetated")

    @pytest.mark.parametrize(
        ("values", "meanings"), [((4,), ()), ((), ("water",)), ((4, 5), ("water",))]
    )
    def test_every_value_needs_a_meaning(
        self, values: tuple[float, ...], meanings: tuple[str, ...]
    ) -> None:
        with pytest.raises(ValueError, match="must have the same length"):
            _info(flag_values=values, flag_meanings=meanings)

    @pytest.mark.parametrize("value", [math.nan, math.inf, 0.1, 2**24 + 1])
    def test_a_value_no_pixel_can_hold_is_rejected(self, value: float) -> None:
        with pytest.raises(ValueError, match="float32 holds exactly"):
            _info(flag_values=(value,), flag_meanings=("water",))

    def test_a_repeated_value_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="must not repeat"):
            _info(flag_values=(1, 1), flag_meanings=("water", "snow"))

    @pytest.mark.parametrize("meaning", ["", "bare soil", "snow,ice", "water\n"])
    def test_a_meaning_must_be_one_word(self, meaning: str) -> None:
        with pytest.raises(ValueError, match="must be one word"):
            _info(flag_values=(1,), flag_meanings=(meaning,))


class TestCleaning:
    def test_the_query_of_a_signed_url_is_removed(self) -> None:
        url = "https://example.blob.core.windows.net/cop/dem.tif?sv=2021&sig=SECRET#part"
        assert _info(source=url).source == "https://example.blob.core.windows.net/cop/dem.tif"

    @pytest.mark.parametrize(
        "path",
        [
            r"C:\Users\someone\data\dem.tif",
            "C:/Users/someone/data/dem.tif",
            r"\\server\share\dem.tif",
            "/home/someone/dem.tif",
        ],
    )
    def test_an_absolute_path_keeps_only_its_file_name(self, path: str) -> None:
        assert _info(source=path).source == "dem.tif"

    @pytest.mark.parametrize("text", ["cop-dem-glo-30", "sentinel-2-l2a", "tiles/dem.tif"])
    def test_names_and_relative_paths_stay_unchanged(self, text: str) -> None:
        assert _info(source=text).source == text

    @pytest.mark.parametrize(
        ("text", "stored"),
        [
            ("https://user:SECRET@x.org:8080/a.tif", "https://x.org:8080/a.tif"),
            ("s3://bucket/a.tif?sig=SECRET", "s3://bucket/a.tif"),
            ("zip+https://x.org/a.zip?sig=SECRET", "zip+https://x.org/a.zip"),
            ("/vsicurl/https://x.org/a.tif?sig=SECRET", "https://x.org/a.tif"),
            ("/vsicurl/https://user:SECRET@x.org/a.tif", "https://x.org/a.tif"),
            ("/vsizip//vsicurl/https://x.org/a.zip/b.tif", "https://x.org/a.zip/b.tif"),
            ("/vsicurl?url=https://x.org/a.tif&sig=SECRET", "vsicurl"),
            ("/vsis3/bucket/a.tif", "a.tif"),
            ("/vsizip/C:/Users/someone/a.zip/b.tif", "b.tif"),
            (r"/vsizip/C:\Users\someone\a.zip", "a.zip"),
            ("file:///C:/Users/someone/a.tif", "a.tif"),
            ("file:///home/someone/a.tif", "a.tif"),
            ("zip:///home/someone/a.zip!b.tif", "a.zip!b.tif"),
            (r"zip://C:\Users\someone\a.zip", "a.zip"),
        ],
    )
    def test_credentials_and_local_directories_are_removed(self, text: str, stored: str) -> None:
        assert _info(source=text).source == stored
        # Reading a cube cleans the stored text again, which must not change it.
        assert _info(source=stored).source == stored

    def test_source_items_are_cleaned_like_the_source(self) -> None:
        info = _info(source_items=("/home/someone/a.tif", "https://x.org/b.tif?token=1", "S2A_X"))
        assert info.source_items == ("a.tif", "https://x.org/b.tif", "S2A_X")


class TestAttributes:
    def test_unset_fields_are_left_out(self) -> None:
        assert set(_to_attributes(_info())) == set(REQUIRED)

    def test_attributes_round_trip(self) -> None:
        info = _info(
            standard_name="surface_altitude",
            vertical_datum="EGM2008",
            wavelength=665.0,
            source_items=("a", "b"),
            incomplete="source failed: timeout",
        )
        assert _from_attributes("dem", _to_attributes(info)) == info

    def test_several_sources_round_trip(self) -> None:
        info = _info(
            source_crs=("EPSG:32632", "EPSG:32633"), source_resolution=((10, 10), (10, 10))
        )
        attributes = _to_attributes(info)
        assert attributes["source_crs"] == ["EPSG:32632", "EPSG:32633"]
        assert attributes["source_resolution"].tolist() == [10.0, 10.0, 10.0, 10.0]
        assert _from_attributes("dem", attributes) == info

    def test_one_source_is_stored_as_in_format_0_1(self) -> None:
        attributes = _to_attributes(_info(source_crs="EPSG:4326", source_resolution=(1.0, 2.0)))
        assert attributes["source_crs"] == "EPSG:4326"
        assert attributes["source_resolution"].tolist() == [1.0, 2.0]

    def test_an_odd_number_of_resolution_values_is_rejected(self) -> None:
        attributes = _to_attributes(_info())
        attributes["source_resolution"] = attributes["source_resolution"][:1]
        with pytest.raises(ValueError, match="two values per CRS"):
            _from_attributes("dem", attributes)

    def test_a_missing_required_attribute_is_named(self) -> None:
        attributes = _to_attributes(_info())
        del attributes["source_crs"], attributes["units"]
        with pytest.raises(
            ValueError, match="'dem' lacks the required attributes units, source_crs"
        ):
            _from_attributes("dem", attributes)

    def test_info_is_immutable(self) -> None:
        info = _info()
        with pytest.raises(AttributeError):
            info.units = "km"  # type: ignore[misc]
        assert replace(info, units="km").units == "km"
