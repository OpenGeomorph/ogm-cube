"""What a layer of a cube represents and where its values came from."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from datetime import datetime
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
    "incomplete",
)
_OPTIONAL_NUMBERS: Final = ("wavelength", "bandwidth")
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
        source_crs: CRS of the source as any text pyproj understands (``"EPSG:4326"``, WKT,
            PROJ string); stored as ``"EPSG:<code>"`` when it matches an EPSG code exactly and as
            WKT otherwise.
        source_resolution: Pixel size ``(x, y)`` of the source in the units of ``source_crs``.
        resampling: How the source was brought onto the grid, one of :data:`RESAMPLING`.
        standard_name: Name from the CF standard name table, e.g. ``"surface_altitude"``.
        platform: Satellite or aircraft, e.g. ``"Sentinel-2A"``.
        instrument: Sensor, e.g. ``"MSI"``.
        band: Band name of the sensor, e.g. ``"B04"``.
        wavelength: Central wavelength in nm.
        bandwidth: Width of the band in nm.
        polarisation: Radar polarisation, e.g. ``"VV"``.
        vertical_datum: Reference of elevations, e.g. ``"EGM2008"``.
        acquisition_time: When the source was recorded, as an ISO 8601 date or date and time.
        source_items: Catalogue item IDs or file names of the source, cleaned like ``source``.
        incomplete: Set when a source failed while the layer was written, e.g. ``"source failed:
            timeout"``; missing values then mean an outage, not missing coverage.
    """

    long_name: str
    units: str
    source: str
    source_crs: str
    source_resolution: tuple[float, float]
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

    def __post_init__(self) -> None:
        _check_required(self)
        _check_optional(self)
        # The dataclass is frozen, so normalised values can only be set through object.__setattr__.
        object.__setattr__(self, "source", _cleaned(self.source))
        object.__setattr__(self, "source_items", tuple(_cleaned(i) for i in self.source_items))
        object.__setattr__(self, "source_crs", _crs_text(self.source_crs))
        object.__setattr__(self, "source_resolution", _resolution(self.source_resolution))


def _check_required(info: LayerInfo) -> None:
    for name in _REQUIRED_TEXT:
        if not getattr(info, name):
            raise ValueError(f"{name} must not be empty")
    if info.resampling not in RESAMPLING:
        raise ValueError(
            f"resampling {info.resampling!r} is not one of {', '.join(sorted(RESAMPLING))}"
        )


def _check_optional(info: LayerInfo) -> None:
    if info.acquisition_time is not None:
        _check_iso_time(info.acquisition_time)
    for name in _OPTIONAL_NUMBERS:
        value = getattr(info, name)
        if value is not None and not (math.isfinite(value) and value > 0):
            raise ValueError(f"{name} must be a positive number of nm, got {value}")


def _check_iso_time(text: str) -> None:
    try:
        datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"acquisition_time {text!r} is not an ISO 8601 date or date and time"
        ) from None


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
        if field.name == "source_resolution":
            value = np.array(value, dtype=np.float64)
        elif field.name == "source_items":
            value = list(value)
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
        for name in (*_REQUIRED_TEXT, "source_crs", *_OPTIONAL_TEXT)
        if name in attributes
    }
    values.update(
        {name: float(attributes[name]) for name in _OPTIONAL_NUMBERS if name in attributes}
    )
    resolution = attributes["source_resolution"]
    values["source_resolution"] = (float(resolution[0]), float(resolution[1]))
    items = attributes.get("source_items", ())
    # netCDF4 returns a list with one element as a plain string.
    values["source_items"] = (str(items),) if isinstance(items, str) else tuple(map(str, items))
    return LayerInfo(**values)
