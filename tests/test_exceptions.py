"""This module tests the exception classes."""

from __future__ import annotations  # For postponed evaluation of annotations

from bancaditalia.exceptions import (
    BdIError,  # For the base error
    BdIHTTPError,  # For the HTTP error
    BlockedError,  # For the firewall error
    NotFoundError,  # For the refused-code error
)


def test_hierarchy():
    """This function checks that every package error derives from BdIError; a refused code is an HTTP error."""
    assert issubclass(BdIHTTPError, BdIError)
    assert issubclass(NotFoundError, BdIHTTPError)
    assert issubclass(BlockedError, BdIError)
    assert not issubclass(BlockedError, BdIHTTPError)


def test_http_error_message_and_attributes():
    """This function checks that the status, URL and detail are kept; an empty detail adds no colon."""
    error = BdIHTTPError(500, "https://example.org/x", "boom")
    assert (error.status_code, error.url, error.detail) == (
        500,
        "https://example.org/x",
        "boom",
    )
    assert str(error).endswith("[500]: boom")
    assert str(BdIHTTPError(502, "https://example.org/x")).endswith("[502]")


def test_not_found_names_the_kind():
    """This function checks that a refused code is a 400 naming a table or a publication."""
    table = NotFoundError("NOPE", "CUBE", "https://example.org/x")
    assert table.status_code == 400
    assert "table with the code 'NOPE'" in str(table)
    publication = NotFoundError("NOPE", "PUBLICATION", "https://example.org/x")
    assert "publication with the code 'NOPE'" in str(publication)


def test_blocked_error_support_id():
    """This function checks that the support ID is in the message only when the page gave one."""
    assert "support ID 42" in str(BlockedError("https://example.org/x", "42"))
    assert "support ID" not in str(BlockedError("https://example.org/x"))
