"""
This module holds shared pytest fixtures for the bancaditalia test-suite.

The archives in ``tests/fixtures`` are real answers of the Banca d'Italia
export service, recorded on 2026-12-11 and trimmed (see
``tests/fixtures/NOTICE.md``). The tests never touch the network: ``responses``
serves these answers, and any request to an unregistered URL fails the test.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import io  # For building archives in memory
import zipfile  # For writing the test archives
from pathlib import Path  # For the fixtures folder and home directory
from typing import TYPE_CHECKING  # For imports needed only by the type checker

import pytest  # For the fixture decorators
import responses  # For registering mocked routes
from wrapkit.testing import cli_logger_fixture  # For the CLI logger cleanup fixture

from bancaditalia import BdIClient  # For the client the fixture builds
from bancaditalia.cli import _CLI_HANDLER_FLAG  # For the CLI handler flag

if TYPE_CHECKING:
    from collections.abc import Iterator  # For the type of the generator fixture

# wrapkit's fixtures: fresh throttles, recorded sleeps, a fake home.
pytest_plugins = ["wrapkit.testing"]

# Root URL every mocked ``responses`` route is registered against.
BASE = "https://a2a.bancaditalia.it/infostat/dataservices/export"

# Where the recorded answers live.
FIXTURES = Path(__file__).parent / "fixtures"

# Codes used across the tests.
BMK = "BMK0100"
FPI = "FPI"
BTP10 = "MFN_BMK.M.020.922.0.EUR.210"
CTZ = "MFN_BMK.M.001A.922.0.EUR.9"
DEBT = "FPI_FP.M.IT.S13.MGD.SBI3.101.112.FAV.EUR.EDP"

# A made-up rejection page of the bank's web firewall (the usual F5 wording).
BLOCKED_PAGE = (
    b"<html><head><title>Request Rejected</title></head><body>"
    b"The requested URL was rejected. Please consult with your administrator."
    b"<br><br>Your support ID is: 1234567890123456789</body></html>"
)


def fixture(name: str) -> bytes:
    """
    This function returns a recorded answer's bytes.

    Args:
        name: The fixture's file name.

    Returns:
        The file's bytes.
    """
    return (FIXTURES / name).read_bytes()


def make_zip(files: dict[str, str | bytes]) -> bytes:
    """
    This function builds a ZIP archive in memory.

    Args:
        files: Member name to text (UTF-8 encoded) or bytes.

    Returns:
        The archive's bytes.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(
                name, content.encode("utf-8") if isinstance(content, str) else content
            )
    return buffer.getvalue()


def url(
    code: str,
    content: str = "ALL",
    object_type: str = "CUBE",
    lang: str = "EN",
) -> str:
    """
    This function returns the export URL of a code.

    Args:
        code: The table or publication code.
        content: The content type.
        object_type: ``CUBE`` or ``PUBLICATION``.
        lang: ``EN`` or ``IT``.

    Returns:
        The URL.
    """
    return f"{BASE}/{lang}/CSV/{content}/{object_type}/BANKITALIA/DIFF/{code}"


def add_route(  # ruff: ignore[too-many-parameters] - keyword-only route options
    code: str,
    body: str | bytes,
    *,
    content: str = "ALL",
    object_type: str = "CUBE",
    lang: str = "EN",
    status: int = 200,
    content_type: str = "application/zip",
) -> None:
    """
    This function registers an answer of the export service.

    Args:
        code: The table or publication code.
        body: The bytes to serve, or a fixture file name.
        content: The content type of the request.
        object_type: ``CUBE`` or ``PUBLICATION``.
        lang: ``EN`` or ``IT``.
        status: The HTTP status.
        content_type: The answer's Content-Type.
    """
    data = fixture(body) if isinstance(body, str) else body
    responses.add(
        responses.GET,
        url(code, content, object_type, lang),
        body=data,
        status=status,
        content_type=content_type,
    )


@pytest.fixture
def client() -> Iterator[BdIClient]:
    """This function returns an English client."""
    with BdIClient() as instance:
        yield instance


@pytest.fixture(autouse=True)
def _home(isolated_home: Path) -> None:
    """This function points the home directory at a temporary folder."""


# Undo any CLI logging setup a test made, so tests stay independent.
_reset_package_logger = cli_logger_fixture("bancaditalia", _CLI_HANDLER_FLAG)


@pytest.fixture(autouse=True)
def sleeps(wrapkit_fresh_throttles: None, wrapkit_sleeps: list[float]) -> list[float]:
    """
    This function records wrapkit's throttle and retry sleeps instead of sleeping.

    The throttle's request history is shared per host across clients, so it
    is also cleared, letting each test start with a fresh budget. The clock
    moves only by the recorded sleeps.

    Returns:
        The seconds each sleep asked for, in order.
    """
    return wrapkit_sleeps
