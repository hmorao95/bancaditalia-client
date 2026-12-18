"""This module defines the exception types raised by the :mod:`bancaditalia` package."""

from __future__ import annotations  # For postponed evaluation of annotations


class BdIError(Exception):
    """This class is the base class for all errors raised by this package."""


class BdIHTTPError(BdIError):
    """This class is raised when the Banca d'Italia export service answers with an error status."""

    def __init__(self, status_code: int, url: str, message: str = "") -> None:
        """
        This method stores request context alongside the human-readable message.

        Args:
            status_code: HTTP status code returned by the service.
            url: URL that produced the error.
            message: Optional detail extracted from the response body.
        """
        # Kept as attributes so callers can branch on them programmatically
        # instead of parsing the formatted message.
        self.status_code = status_code
        self.url = url
        self.detail = message
        # Only append the body detail when there is one, to avoid a dangling ": ".
        detail = f": {message}" if message else ""
        super().__init__(
            f"Banca d'Italia request to {url} failed [{status_code}]{detail}"
        )


class NotFoundError(BdIHTTPError):
    """
    This class is raised when the service refuses a table or publication code.

    The service answers an unknown code with HTTP 400 and an HTML error page
    ("Richiesta non Valida"), the same answer as for a malformed request. The
    client builds every other part of the URL itself, so a 400 means the code.
    """

    def __init__(self, object_id: str, object_type: str, url: str) -> None:
        """
        This method records the refused code.

        Args:
            object_id: The table or publication code that was asked for.
            object_type: ``"CUBE"`` (a table) or ``"PUBLICATION"``.
            url: URL that produced the error.
        """
        # Retained so callers catching the error know which code was refused.
        self.object_id = object_id
        self.object_type = object_type
        kind = "publication" if object_type == "PUBLICATION" else "table"
        super().__init__(
            400, url, f"no Banca d'Italia {kind} with the code {object_id!r}"
        )


class BlockedError(BdIError):
    """
    This class is raised when the bank's web firewall rejects a request.

    The firewall answers with an HTML page that says the URL was rejected and
    gives a support ID. The client does not retry or try to get past it: wait,
    slow down, and contact the bank's statistics service with the support ID if
    it persists.
    """

    def __init__(self, url: str, support_id: str | None = None) -> None:
        """
        This method records the rejected request.

        Args:
            url: URL that was rejected.
            support_id: The support ID the rejection page gives, if any.
        """
        self.url = url
        self.support_id = support_id
        ticket = f" (support ID {support_id})" if support_id else ""
        super().__init__(
            f"The Banca d'Italia web firewall rejected the request to {url}{ticket}. "
            "Wait before trying again, at a slower rate."
        )
