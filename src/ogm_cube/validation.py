"""Checking a written cube and reporting every problem at once."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import netCDF4
import numpy as np

from ogm_cube.assemble import _blocks
from ogm_cube.checksum import file_sha256
from ogm_cube.cube import _CRS_VARIABLE, Cube, _slices
from ogm_cube.grid import Window

__all__ = ["CheckResult", "ValidationReport", "validate"]


@dataclass(frozen=True)
class CheckResult:
    """The outcome of one check.

    Attributes:
        name: What was checked: ``format``, ``layers``, or per layer ``structure``,
            ``valid_pixels`` and ``finite``.
        passed: Whether the check passed.
        detail: What was found, readable by a person.
        layer: The layer the check is about, ``None`` for checks of the whole cube.
    """

    name: str
    passed: bool
    detail: str
    layer: str | None = None


@dataclass(frozen=True)
class ValidationReport:
    """The outcome of :func:`validate`.

    Attributes:
        checks: Every check in the order it ran.
        valid_fractions: Share of pixels holding data, per layer whose structure is sound, so
            that callers can apply their own threshold.
        sha256: SHA-256 of the file the checks were made on, see :func:`file_sha256`.
    """

    checks: tuple[CheckResult, ...]
    valid_fractions: Mapping[str, float]
    sha256: str

    @property
    def passed(self) -> bool:
        """Whether every check passed."""
        return all(check.passed for check in self.checks)

    @property
    def failed(self) -> tuple[CheckResult, ...]:
        """The checks that did not pass."""
        return tuple(check for check in self.checks if not check.passed)


def validate(path: str | os.PathLike[str]) -> ValidationReport:
    """Check a cube and report every problem found, not only the first.

    The file is hashed before it is checked, so the report belongs to exactly these bytes. If
    the file cannot be opened as a cube, the report holds only the failed ``format`` check,
    since every further check needs an open cube. Each layer is read block by block, so memory
    stays bounded for large cubes.

    Raises:
        FileNotFoundError: If the file does not exist.
    """
    sha256 = file_sha256(path)
    try:
        with Cube(path) as cube:
            infos = cube.layers
            version = cube.format_version
    except (OSError, ValueError) as error:
        return ValidationReport((CheckResult("format", False, str(error)),), {}, sha256)
    checks = [
        CheckResult("format", True, f"format version {version}"),
        CheckResult(
            "layers", bool(infos), f"{len(infos)} layer(s)" if infos else "the cube has no layers"
        ),
    ]
    fractions: dict[str, float] = {}
    with netCDF4.Dataset(Path(path), "r") as dataset:
        dataset.set_auto_mask(False)
        for name, info in infos.items():
            variable = dataset.variables[name]
            problems = _structure_problems(variable)
            checks.append(
                CheckResult("structure", not problems, "; ".join(problems) or "sound", name)
            )
            if problems:
                continue
            valid, infinite = _count(variable)
            fractions[name] = valid / variable.size
            checks.append(_valid_pixels(name, fractions[name], info.incomplete))
            checks.append(
                CheckResult(
                    "finite",
                    infinite == 0,
                    f"{infinite} infinite value(s)" if infinite else "no infinite values",
                    name,
                )
            )
    return ValidationReport(tuple(checks), fractions, sha256)


def _structure_problems(variable: netCDF4.Variable[Any]) -> list[str]:
    """What sets the variable apart from a layer as :class:`~ogm_cube.CubeWriter` writes it."""
    problems = []
    if variable.dimensions != ("y", "x"):
        problems.append(f"dimensions {variable.dimensions}, expected ('y', 'x')")
    if variable.dtype != np.float32:
        problems.append(f"data type {variable.dtype}, expected float32")
    fill = getattr(variable, "_FillValue", None)
    if fill is None or not np.isnan(fill):
        problems.append(f"fill value {fill}, expected NaN")
    if getattr(variable, "grid_mapping", None) != _CRS_VARIABLE:
        problems.append(f"grid_mapping is not {_CRS_VARIABLE!r}")
    return problems


def _count(variable: netCDF4.Variable[Any]) -> tuple[int, int]:
    """Number of pixels holding data and number of infinite pixels, read block by block."""
    height, width = variable.shape
    valid = infinite = 0
    for block in _blocks(Window(0, 0, height, width)):
        data = np.asarray(variable[_slices(block)])
        valid += int(np.count_nonzero(~np.isnan(data)))
        infinite += int(np.count_nonzero(np.isinf(data)))
    return valid, infinite


def _valid_pixels(name: str, fraction: float, incomplete: str | None) -> CheckResult:
    if fraction > 0:
        return CheckResult("valid_pixels", True, f"{fraction:.1%} of pixels hold data", name)
    detail = "no pixel holds data"
    if incomplete is not None:
        detail += f"; the layer is marked incomplete: {incomplete}"
    return CheckResult("valid_pixels", False, detail, name)
