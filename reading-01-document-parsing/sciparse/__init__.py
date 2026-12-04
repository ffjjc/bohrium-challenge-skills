"""SciParse-Pro: adaptive scientific PDF parsing with evidence tracing.

The package is deliberately dependency-light: it needs only the Python standard
library plus (optionally) numpy/Pillow for raster work.  All PDF text and raster
access goes through Poppler command line tools, which the evaluation image is
expected to provide (`pdf-text-tool` / `pdf-render-tool`).
"""

__version__ = "1.1.0"
__all__ = ["__version__"]
