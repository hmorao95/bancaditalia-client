"""Tests for the library's logging."""

from __future__ import annotations

import logging

import responses

from tests.conftest import BMK, add_route


def test_library_is_silent_by_default():
    """Importing the package only attaches a NullHandler to its logger."""
    log = logging.getLogger("bancaditalia")
    assert any(isinstance(h, logging.NullHandler) for h in log.handlers)


@responses.activate
def test_requests_and_summaries_are_logged(client, caplog):
    """Each GET logs its path at DEBUG; each fetch a summary at INFO."""
    add_route(BMK, "bmk0100_all_en.zip")
    with caplog.at_level(logging.DEBUG, logger="bancaditalia"):
        client.get_observations(BMK)

    assert f"GET EN/CSV/ALL/CUBE/BANKITALIA/DIFF/{BMK}" in caplog.text
    info = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert info == ["Fetched 110 observations from 1 table(s)"]
