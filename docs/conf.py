"""Sphinx configuration for ogm-cube."""

from __future__ import annotations

from importlib.metadata import version as _version

project = "ogm-cube"
author = "OpenGeomorph contributors"
copyright = "OpenGeomorph contributors"
release = _version("ogm-cube")
version = ".".join(release.split(".")[:2])

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.intersphinx",
]

napoleon_google_docstring = True
napoleon_numpy_docstring = False

autodoc_typehints = "description"

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

exclude_patterns = ["_build"]

html_logo = "logo.svg"
