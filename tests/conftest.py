"""Shared pytest fixtures for the bancaditalia test-suite.

The archives in ``tests/fixtures`` are real answers of the Banca d'Italia
export service, recorded on 2026-12-11 and trimmed (see
``tests/fixtures/NOTICE.md``). The tests never touch the network: ``responses``
serves these answers, and any request to an unregistered URL fails the test.
"""

from __future__ import annotations

import io
import logging
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
import responses
import wrapkit.http

from bancaditalia import BdIClient
from bancaditalia.__main__ import _CLI_HANDLER_FLAG

if TYPE_CHECKING:
    from collections.abc import Iterator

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
    """Return a recorded answer's bytes.

    Args:
        name: The fixture's file name.

    Returns:
        The file's bytes.
    """
    return (FIXTURES / name).read_bytes()


def make_zip(files: dict[str, str | bytes]) -> bytes:
    """Build a ZIP archive in memory.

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
    """Return the export URL of a code.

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
    """Register an answer of the export service.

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
    """Return an English client."""
    with BdIClient() as instance:
        yield instance


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the home directory at a temporary folder."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))


@pytest.fixture(autouse=True)
def _reset_package_logger() -> Iterator[None]:
    """Undo any CLI logging setup a test made, so tests stay independent."""
    yield
    log = logging.getLogger("bancaditalia")
    for handler in list(log.handlers):
        if getattr(handler, _CLI_HANDLER_FLAG, False):
            log.removeHandler(handler)
            handler.close()
    log.setLevel(logging.NOTSET)


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record wrapkit's throttle and retry sleeps instead of sleeping.

    The throttle's request history is shared per host across clients, so it
    is also cleared, letting each test start with a fresh budget.

    Returns:
        The seconds each sleep asked for, in order.
    """
    recorded: list[float] = []
    fake_time = SimpleNamespace(
        sleep=recorded.append, monotonic=time.monotonic, time=time.time
    )
    monkeypatch.setattr(wrapkit.http, "time", fake_time)
    monkeypatch.setattr(wrapkit.http, "_SHARED", {})
    return recorded
