"""A typed Python wrapper for the Banca d'Italia statistical database (BDS)."""

from __future__ import annotations

# Re-export the public surface so callers can do `from bancaditalia import
# BdIClient` without reaching into the private submodules.
from bancaditalia._version import __version__
from bancaditalia.client import PUBLICATIONS, RATE_LIMIT, BdIClient
from bancaditalia.exceptions import BdIError, BdIHTTPError, BlockedError, NotFoundError
from bancaditalia.models import Export

# __all__ defines the supported API and what `from bancaditalia import *` exposes.
__all__ = [
    "PUBLICATIONS",
    "RATE_LIMIT",
    "BdIClient",
    "BdIError",
    "BdIHTTPError",
    "BlockedError",
    "Export",
    "NotFoundError",
    "__version__",
]
