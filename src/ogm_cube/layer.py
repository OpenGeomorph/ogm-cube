"""What a layer of a cube represents and where its values came from."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from datetime import date, datetime
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Final
from urllib.parse import urlsplit, urlunsplit

import numpy as np
from pyproj import CRS

__all__ = ["RESAMPLING", "LayerInfo"]

RESAMPLING: Final = frozenset(
    {
        "none",
        "nearest",
        "bilinear",
        "cubic",
        "cubic_spline",
        "lanczos",
        "average",
        "mode",
        "min",
        "max",
        "med",
        "sum",
        "rms",
    }
)
"""Resampling methods a layer can record; GDAL's names, and ``"none"`` for a source already on
the grid."""

_REQUIRED_TEXT: Final = ("long_name", "units", "source", "resampling")
_OPTIONAL_TEXT: Final = (
    "standard_name",
    "platform",
    "instrument",
    "band",
    "polarisation",
    "vertical_datum",
    "acquisition_time",
    "acquisition_end",
    "incomplete",
)
_OPTIONAL_NUMBERS: Final = ("wavelength", "bandwidth")
#: One word per class, of the characters CF allows in flag_meanings.
_FLAG_MEANING = re.compile(r"[A-Za-z0-9_.+@-]+")
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
#: URL schemes of local files and archives; rasterio joins them with "+", as in zip+file://.
_LOCAL_SCHEMES: Final = frozenset({"file", "zip", "tar", "gzip"})
_WINDOWS_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


@dataclass(frozen=True)
class LayerInfo:
    """What a layer represents and where its values came from, stored as attributes of the layer.

    The first six fields are required. The others are stored when given; which of them a layer
    must have depends on who reads it, not on ogm-cube.

    Attributes:
        long_name: What the values are, for people, e.g. ``"Sentinel-2 MSI B04 surface
            reflectance"``.
        units: Physical units as a UDUNITS string, e.g. ``"m"``, ``"1"`` or ``"dB"``.
        source: The product or file the values come from, e.g. ``"copernicus-dem-glo30"``.
            A URL is stored without user name, password and query string, an absolute path or
            the URL of a local file as its file name only.
        source_crs: CRS of each source, e.g. ``("EPSG:32632", "EPSG:32633")`` for tiles from two
            UTM zones, as any text pyproj understands (``"EPSG:4326"``, WKT, PROJ string);
            stored as ``"EPSG:<code>"`` when it matches an EPSG code exactly and as WKT
            otherwise. The pixels of the layer always lie on the grid of the cube; this field
            only records where they came from.
        source_resolution: Pixel size ``(x, y)`` of each source in the units of its CRS, in the
            order of ``source_crs``. Combinations of CRS and resolution that repeat are kept
            once. A single CRS and a single pair are accepted for a layer from one source.
        resampling: How the source was brought onto the grid, one of :data:`RESAMPLING`.
        standard_name: Name from the CF standard name table, e.g. ``"surface_altitude"``.
        platform: Satellite or aircraft, e.g. ``"Sentinel-2A"``.
        instrument: Sensor, e.g. ``"MSI"``.
        band: Band name of the sensor, e.g. ``"B04"``.
        wavelength: Central wavelength in nm.
        bandwidth: Width of the band in nm.
        polarisation: Radar polarisation, e.g. ``"VV"``.
        vertical_datum: Reference of elevations, e.g. ``"EGM2008"``.
        acquisition_time: When the source was recorded, as an ISO 8601 date or date and time; the
            start of the period if ``acquisition_end`` is given.
        source_items: Catalogue item IDs or file names of the source, cleaned like ``source``.
        incomplete: Set when a source failed while the layer was written, e.g. ``"source failed:
            timeout"``; missing values then mean an outage, not missing coverage.
        flag_values: For a layer of classes, the value of each class, e.g. ``(4, 5)``. Needs
            ``flag_meanings``.
        flag_meanings: The name of each class in the order of ``flag_values``, e.g.
            ``("vegetation", "not_vegetated")``. A name is one word of letters, digits and
            ``_ - . + @``, as in CF.
        acquisition_end: End of the period the sources were recorded in, e.g. for a mosaic of
            several days, as an ISO 8601 date or date and time. Needs ``acquisition_time``. A
            date includes the whole day.
    """

    long_name: str
    units: str
    source: str
    source_crs: tuple[str, ...]
    source_resolution: tuple[tuple[float, float], ...]
    resampling: str
    standard_name: str | None = None
    platform: str | None = None
    instrument: str | None = None
    band: str | None = None
    wavelength: float | None = None
    bandwidth: float | None = None
    polarisation: str | None = None
    vertical_datum: str | None = None
    acquisition_time: str | None = None
    source_items: tuple[str, ...] = ()
    incomplete: str | None = None
    flag_values: tuple[float, ...] = ()
    flag_meanings: tuple[str, ...] = ()
    acquisition_end: str | None = None

    def __post_init__(self) -> None:
        _check_required(self)
        _check_optional(self)
        _check_flags(self.flag_values, self.flag_meanings)
        # The dataclass is frozen, so normalised values can only be set through object.__setattr__.
        object.__setattr__(self, "source", _cleaned(self.source))
        object.__setattr__(self, "source_items", tuple(_cleaned(i) for i in self.source_items))
        crs, resolution = _origins(self.source_crs, self.source_resolution)
        object.__setattr__(self, "source_crs", crs)
        object.__setattr__(self, "source_resolution", resolution)
        object.__setattr__(self, "flag_values", tuple(float(v) for v in self.flag_values))
        object.__setattr__(self, "flag_meanings", tuple(self.flag_meanings))


def _check_required(info: LayerInfo) -> None:
    for name in _REQUIRED_TEXT:
        if not getattr(info, name):
            raise ValueError(f"{name} must not be empty")
    if info.resampling not in RESAMPLING:
        raise ValueError(
            f"resampling {info.resampling!r} is not one of {', '.join(sorted(RESAMPLING))}"
        )


def _check_optional(info: LayerInfo) -> None:
    _check_period(info.acquisition_time, info.acquisition_end)
    for name in _OPTIONAL_NUMBERS:
        value = getattr(info, name)
        if value is not None and not (math.isfinite(value) and value > 0):
            raise ValueError(f"{name} must be a positive number of nm, got {value}")


def _check_flags(values: Sequence[float], meanings: Sequence[str]) -> None:
    if len(values) != len(meanings):
        raise ValueError(
            "flag_values and flag_meanings must have the same length, "
            f"got {len(values)} and {len(meanings)}"
        )
    for value in values:
        # A layer is float32, so no pixel could equal a value that float32 rounds.
        if not math.isfinite(value) or float(np.float32(value)) != value:
            raise ValueError(f"flag value {value} is not a finite number float32 holds exactly")
    if len(set(values)) != len(values):
        raise ValueError("flag_values must not repeat a value")
    for meaning in meanings:
        if not _FLAG_MEANING.fullmatch(meaning):
            raise ValueError(
                f"flag meaning {meaning!r} must be one word of letters, digits and _ - . + @"
            )


def _check_period(start: str | None, end: str | None) -> None:
    first = None if start is None else _iso_time("acquisition_time", start)
    if end is None:
        return
    last = _iso_time("acquisition_end", end)
    if first is None:
        raise ValueError("acquisition_end needs acquisition_time, the start of the period")
    if isinstance(first, datetime) and isinstance(last, datetime):
        if (first.utcoffset() is None) != (last.utcoffset() is None):
            raise ValueError(
                "acquisition_time and acquisition_end must both have a UTC offset or both have none"
            )
        ordered = first <= last
    else:
        # A date stands for the whole day, so only the days can be compared.
        ordered = _day(first) <= _day(last)
    if not ordered:
        raise ValueError(f"acquisition_end {end!r} is earlier than acquisition_time {start!r}")


def _iso_time(name: str, text: str) -> date:
    """A ``date`` for a date alone, a ``datetime`` for a date and time."""
    for parse in (date.fromisoformat, datetime.fromisoformat):
        try:
            return parse(text)
        except ValueError:
            continue
    raise ValueError(f"{name} {text!r} is not an ISO 8601 date or date and time")


def _day(value: date) -> date:
    return value.date() if isinstance(value, datetime) else value


def _origins(
    crs: str | Sequence[str], resolution: Sequence[float] | Sequence[Sequence[float]]
) -> tuple[tuple[str, ...], tuple[tuple[float, float], ...]]:
    """CRS and resolution of each source, normalised, with repeated combinations kept once."""
    texts = (crs,) if isinstance(crs, str) else tuple(crs)
    shape = np.shape(resolution)
    if shape == (2,):
        pairs: Sequence[Any] = (resolution,)
    elif len(shape) == 2 and shape[1] == 2:
        pairs = resolution
    else:
        raise ValueError(
            f"source_resolution must be one pair (x, y) or one pair per CRS, got {resolution!r}"
        )
    if not texts or len(texts) != len(pairs):
        raise ValueError(
            "source_crs and source_resolution must describe the same sources, "
            f"got {len(texts)} CRS and {len(pairs)} resolutions"
        )
    origins = dict.fromkeys(zip(map(_crs_text, texts), map(_resolution, pairs), strict=True))
    return tuple(c for c, _ in origins), tuple(r for _, r in origins)


def _crs_text(value: str) -> str:
    """``"EPSG:<code>"`` for an exact EPSG match, WKT otherwise, so the CRS is never changed."""
    crs = CRS.from_user_input(value)
    authority = crs.to_authority(min_confidence=100)
    if authority is not None and authority[0] == "EPSG":
        return f"EPSG:{authority[1]}"
    return str(crs.to_wkt())


def _resolution(value: Sequence[float]) -> tuple[float, float]:
    res_x, res_y = (float(v) for v in value)
    if not all(math.isfinite(v) and v > 0 for v in (res_x, res_y)):
        raise ValueError(f"source_resolution must be two positive numbers, got ({res_x}, {res_y})")
    return res_x, res_y


def _cleaned(text: str) -> str:
    """``text`` without access tokens, credentials and local directories.

    Signed URLs carry access tokens in their query, URLs can hold a user name and password, and
    paths name users and machines; none of these belongs in a file that is passed on.
    """
    if text.startswith("/vsi"):
        return _cleaned_gdal_path(text)
    if _URL.match(text):
        return _cleaned_url(text)
    if _WINDOWS_ABSOLUTE.match(text):
        return PureWindowsPath(text).name
    if text.startswith("/"):
        return PurePosixPath(text).name
    return text


def _cleaned_gdal_path(text: str) -> str:
    """The URL inside a path of a GDAL virtual file system, or the file name if there is none."""
    # Options such as /vsicurl?url=... can hold tokens anywhere after the question mark.
    path = text.partition("?")[0]
    url = _URL.search(path)
    # Windows rules split at both kinds of slash, and either can follow the /vsi prefix.
    return _cleaned_url(path[url.start() :]) if url else PureWindowsPath(path).name


def _cleaned_url(url: str) -> str:
    """The file name for a URL of a local file, otherwise the URL without credentials and query."""
    parts = urlsplit(url)
    if _LOCAL_SCHEMES.issuperset(parts.scheme.split("+")):
        return PureWindowsPath(parts.netloc + parts.path).name
    host = parts.netloc.rpartition("@")[2]
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def _to_attributes(info: LayerInfo) -> dict[str, Any]:
    """The netCDF attributes of a layer; fields that are not set are left out."""
    attributes: dict[str, Any] = {}
    for field in fields(info):
        value = getattr(info, field.name)
        if value is None or value == ():
            continue
        if field.name == "source_crs":
            # One CRS stays a plain text, as in format 0.1.
            value = value[0] if len(value) == 1 else list(value)
        elif field.name == "source_resolution":
            value = np.array(value, dtype=np.float64).ravel()
        elif field.name == "source_items":
            value = list(value)
        elif field.name == "flag_values":
            value = np.array(value, dtype=np.float32)
        elif field.name == "flag_meanings":
            value = " ".join(value)
        attributes[field.name] = value
    return attributes


def _from_attributes(layer: str, attributes: Mapping[str, Any]) -> LayerInfo:
    """The :class:`LayerInfo` stored in the attributes of ``layer``.

    Raises:
        ValueError: If a required attribute is missing.
    """
    required = (*_REQUIRED_TEXT, "source_crs", "source_resolution")
    missing = [name for name in required if name not in attributes]
    if missing:
        raise ValueError(f"layer {layer!r} lacks the required attributes {', '.join(missing)}")
    values: dict[str, Any] = {
        name: str(attributes[name])
        for name in (*_REQUIRED_TEXT, *_OPTIONAL_TEXT)
        if name in attributes
    }
    values.update(
        {name: float(attributes[name]) for name in _OPTIONAL_NUMBERS if name in attributes}
    )
    values["source_crs"] = _texts(attributes["source_crs"])
    resolution = np.atleast_1d(attributes["source_resolution"]).astype(np.float64)
    if resolution.size % 2:
        raise ValueError(f"layer {layer!r}: source_resolution must hold two values per CRS")
    values["source_resolution"] = tuple(map(tuple, resolution.reshape(-1, 2).tolist()))
    values["source_items"] = _texts(attributes.get("source_items", ()))
    # netCDF4 returns an array with one element as a scalar.
    values["flag_values"] = tuple(np.atleast_1d(attributes.get("flag_values", ())).tolist())
    values["flag_meanings"] = tuple(str(attributes.get("flag_meanings", "")).split())
    return LayerInfo(**values)


def _texts(value: Any) -> tuple[str, ...]:
    # netCDF4 returns a list of texts with one element as a plain string.
    return (str(value),) if isinstance(value, str) else tuple(map(str, value))
