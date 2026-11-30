# Installation

ogm-cube needs Python 3.12 or later. It has not been released on PyPI yet, so it is installed from
GitHub.

With [uv](https://docs.astral.sh/uv/):

```bash
uv add "ogm-cube @ git+https://github.com/OpenGeomorph/ogm-cube"
```

With pip:

```bash
pip install "ogm-cube @ git+https://github.com/OpenGeomorph/ogm-cube"
```

The runtime dependencies are [netCDF4](https://unidata.github.io/netcdf4-python/),
[rasterio](https://rasterio.readthedocs.io/), [pyproj](https://pyproj4.github.io/pyproj/),
[affine](https://github.com/rasterio/affine) and [NumPy](https://numpy.org/). All of them come as
wheels with their own copies of GDAL, PROJ, HDF5 and netCDF-C; no separate GDAL installation is
needed.

Check the installation:

```python
import ogm_cube

print(ogm_cube.__version__)
```
