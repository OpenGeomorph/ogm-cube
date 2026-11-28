from __future__ import annotations

from importlib.metadata import version

import ogm_cube


def test_version_matches_installed_metadata() -> None:
    assert ogm_cube.__version__ == version("ogm-cube")
