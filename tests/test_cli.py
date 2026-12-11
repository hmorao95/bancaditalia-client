"""Tests for the python-fire command line."""

from __future__ import annotations

import io
import sys

import pytest
import responses

import bancaditalia.cli as cli_module
from bancaditalia.cli import _series, cli, main
from tests.conftest import BMK, BTP10, FPI, add_route


def test_publications_needs_no_request():
    """The publication list is printed from the constant."""
    text = main(["publications"])
    assert text.splitlines()[0] == "code,title"
    assert 'FPI,"Public finance: borrowing requirement and debt"' in text


@responses.activate
def test_observations(capsys):
    """Observations print as CSV with ISO dates; flags work anywhere."""
    add_route(BMK, "bmk0100_all_en.zip")
    text = main(
        ["observations", "--wide", BMK, "--series", BTP10, "--start", "2026-10"]
    )
    assert text.splitlines() == ["date," + BTP10, "2026-10-01,4.67973"]
    assert "4.67973" in capsys.readouterr().out


@responses.activate
def test_observations_several_series_and_comma_tables():
    """``A,B`` reaches the client as two codes; ``--series`` takes a list."""
    add_route(BMK, "bmk0100_all_en.zip")
    text = main(
        [
            "observations",
            "BMK0100,bmk0100",
            "--series",
            f"{BTP10},MFN_BMK.M.020.922.0.EUR.230",
            "--end",
            "2025-01",
        ]
    )
    assert len(text.splitlines()) == 3


def test_series_flag_parsing():
    """``--series`` may be one code, a comma list or a Fire list."""
    assert _series(None) is None
    assert _series("A,B,") == ["A", "B"]
    assert _series(["A", "B"]) == ["A", "B"]


@responses.activate
def test_publication_command():
    """The publication subcommand fetches one archive."""
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    text = main(["publication", FPI, "--start", "2026-09"])
    assert "TCCE0325" in text
    assert len(responses.calls) == 1


@responses.activate
def test_metadata_commands():
    """series, structure and domains print CSV; --publication switches type."""
    add_route(BMK, "bmk0100_legend_en.zip", content="LEGEND")
    add_route(BMK, "bmk0100_structure_en.zip", content="STRUCTURE")
    add_route(BMK, "bmk0100_domain_en.zip", content="DOMAIN")
    add_route(FPI, "fpi_legend_en.zip", content="LEGEND", object_type="PUBLICATION")
    assert main(["series", BMK]).startswith("object_type,code,description")
    assert "DURORI" in main(["structure", BMK])
    assert "10 years" in main(["domains", BMK])
    assert "Municipalities" in main(["series", FPI, "--publication"])


@responses.activate
def test_metadata_commands_for_publications():
    """Structure and domains take --publication too."""
    add_route(FPI, "fpi_all_en.zip", content="STRUCTURE", object_type="PUBLICATION")
    add_route(FPI, "fpi_all_en.zip", content="DOMAIN", object_type="PUBLICATION")
    assert "FPI_FP" in main(["structure", FPI, "--publication"])
    assert "Millions" in main(["domains", FPI, "--publication"])


@responses.activate
def test_file_commands(tmp_path):
    """to-csv, to-excel, to-parquet and download report what they wrote."""
    add_route(BMK, "bmk0100_all_en.zip")
    add_route(BMK, "bmk0100_data_en.zip", content="DATA")
    csv_path = tmp_path / "y.csv"
    assert main(["to-csv", str(csv_path), BMK]) == f"Wrote 110 rows to {csv_path}"
    xlsx = tmp_path / "y.xlsx"
    assert main(["to-excel", str(xlsx), BMK, "--wide"]) == f"Wrote 22 rows to {xlsx}"
    parquet = tmp_path / "y.parquet"
    assert main(["to-parquet", str(parquet), BMK]) == f"Wrote {parquet}"
    archive = tmp_path / "bmk.zip"
    assert main(["download", str(archive), BMK, "--content", "DATA"]) == (
        f"Wrote {archive}"
    )
    assert archive.stat().st_size == 781


@responses.activate
def test_incremental_commands(tmp_path):
    """update-csv and new-observations work from the file's tables."""
    add_route(BMK, "bmk0100_all_en.zip")
    path = tmp_path / "y.csv"
    assert main(["update-csv", str(path), BMK]) == (
        f"Added or revised 110 observations in {path}"
    )
    assert (
        main(["update-csv", str(path)]) == f"Added or revised 0 observations in {path}"
    )
    assert main(["new-observations", str(path)]).strip() == (
        "date,table,series_code,description,value,unit"
    )


@responses.activate
def test_expected_error_exits_1(capsys):
    """A refused code prints one line and exits with status 1."""
    add_route(
        "NOPE", "error_400.html", content="LEGEND", status=400, content_type="text/html"
    )
    with pytest.raises(SystemExit) as info:
        main(["series", "NOPE"])
    assert info.value.code == 1
    assert "Error: " in capsys.readouterr().err


def test_invalid_language_exits_1(capsys):
    """An invalid global flag is an expected error too."""
    with pytest.raises(SystemExit):
        main(["--lang", "fr", "series", BMK])
    assert "lang must be one of" in capsys.readouterr().err


def test_cli_returns_none(monkeypatch):
    """The console-script entry point returns None, so success exits 0."""
    monkeypatch.setattr(sys, "argv", ["bancaditalia", "publications"])
    assert cli() is None


def test_utf8_pipes(monkeypatch):
    """Redirected streams are switched to UTF-8; consoles are left alone."""
    piped = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(console, "isatty", lambda: True)
    monkeypatch.setattr(sys, "__stdout__", piped)
    monkeypatch.setattr(sys, "__stderr__", console)
    cli_module._utf8_pipes()
    assert piped.encoding == "utf-8"
    assert console.encoding == "cp1252"


def test_module_entry_point_runs_cli():
    """``python -m bancaditalia`` runs the same ``cli`` as the console script."""
    import bancaditalia.__main__ as module_main

    assert module_main.cli is cli
