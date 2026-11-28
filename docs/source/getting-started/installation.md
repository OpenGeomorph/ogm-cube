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

The runtime dependencies are [pyproj](https://pyproj4.github.io/pyproj/) and
[affine](https://github.com/rasterio/affine). Both come as wheels; GDAL is not required.

Check the installation:

```python
import ogm_cube

print(ogm_cube.__version__)
```
