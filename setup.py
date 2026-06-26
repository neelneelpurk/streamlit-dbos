# Thin shim — all project metadata now lives in pyproject.toml (PEP 621).
# Kept so that `pip install -e .` works on older pip without PEP 660 support.
from setuptools import setup

setup()
