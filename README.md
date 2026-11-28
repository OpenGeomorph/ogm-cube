# ogm-cube <img src="https://github.com/OpenGeomorph/ogm-cube/raw/main/docs/logo.svg" align="right" height="139" alt="ogm-cube logo" />

[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](https://github.com/OpenGeomorph/ogm-cube/blob/main/LICENSE)
[![Status: design](https://img.shields.io/badge/status-design-lightgrey)](https://github.com/OpenGeomorph/ogm-cube#current-state)
[![CI](https://github.com/OpenGeomorph/ogm-cube/actions/workflows/ci.yml/badge.svg)](https://github.com/OpenGeomorph/ogm-cube/actions/workflows/ci.yml)

## About

ogm-cube defines the datacube format of OpenGeomorph and provides the tools to build, write, read and validate
datacubes. A datacube holds all layers of an area, such as optical imagery, elevation and radar, on one common grid
in a single file, together with the provenance of every layer.

## Current state

**Design.** The datacube format is being specified, and the first code is being ported from MorphoScape.

## Scope

* Define the datacube format, for data cubes and for embedding cubes
* Assemble a datacube from local rasters onto a grid given by the caller
* Write, read and validate datacubes, with the provenance stored in the file

Out of scope:

* Searching and downloading data (ogm-fetch)
* Model-specific encoding of the data
* Computing embeddings (ogm-embed)

## Part of OpenGeomorph

ogm-cube is the common format between the OpenGeomorph libraries: ogm-fetch builds datacubes with it, ogm-embed
reads them and writes embedding cubes.
See [OpenGeomorph](https://github.com/OpenGeomorph) for all packages.

## Links

* [Contributing](https://github.com/OpenGeomorph/.github/blob/main/CONTRIBUTING.md)
* License: GNU General Public License v3.0 or later
  ([GPL-3.0-or-later](https://github.com/OpenGeomorph/ogm-cube/blob/main/LICENSE))
