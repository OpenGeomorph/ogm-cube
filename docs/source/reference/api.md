# API reference

```{eval-rst}
.. automodule:: ogm_cube

Grid
----

.. autoclass:: ogm_cube.Grid
   :members:
   :special-members: __init__

.. autodata:: ogm_cube.Bounds

.. autodata:: ogm_cube.BBox

Cube
----

.. autoclass:: ogm_cube.CubeWriter
   :members:

.. autofunction:: ogm_cube.open_cube

.. autoclass:: ogm_cube.Cube
   :members:

.. autoclass:: ogm_cube.Window

.. autodata:: ogm_cube.FILL_VALUE

.. autodata:: ogm_cube.FORMAT_VERSION

Layer information
-----------------

.. autoclass:: ogm_cube.LayerInfo

.. autodata:: ogm_cube.RESAMPLING

.. autoclass:: ogm_cube.OptionalLayerFields
   :members:

Checking a cube
---------------

.. autofunction:: ogm_cube.validate

.. autoclass:: ogm_cube.ValidationReport
   :members: passed, failed

.. autoclass:: ogm_cube.CheckResult

Checksums
---------

.. autofunction:: ogm_cube.file_sha256
```
