"""This module is a typed Python wrapper for the Banca d'Italia statistical database (BDS)."""

from __future__ import annotations  # For postponed evaluation of annotations

# Re-export the public surface so callers can do `from bancaditalia import
# BdIClient` without reaching into the private submodules.
from bancaditalia.client import (
    PUBLICATIONS,  # For re-exporting the publication codes
    RATE_LIMIT,  # For re-exporting the request rate limit
    BdIClient,  # For re-exporting the client
)
from bancaditalia.exceptions import (
    BdIError,  # For re-exporting the base error
    BdIHTTPError,  # For re-exporting the HTTP error
    BlockedError,  # For re-exporting the firewall error
    NotFoundError,  # For re-exporting the refused-code error
)
from bancaditalia.models import Export  # For re-exporting the export archive record

# Keep in sync with [project.version] in pyproject.toml and CITATION.cff. The
# client reads it (when a client is built) for its User-Agent.
__version__ = "0.1.0"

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
