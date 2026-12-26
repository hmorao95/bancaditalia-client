"""This module tests the python-fire command line."""

from __future__ import annotations  # For postponed evaluation of annotations

import io  # For fake piped and console streams
import sys  # For patching ``sys.argv`` and the streams

import pytest  # For raised errors and exits
import responses  # For mocking the service

import bancaditalia.cli as cli_module  # For the UTF-8 pipe helper
from bancaditalia.cli import (
    _series,  # For the ``--series`` helper
    cli,  # For the console-script entry point
    main,  # For running the commands
)
from tests.conftest import (
    BMK,  # For the benchmark table code
    BTP10,  # For the ten-year BTP series
    FPI,  # For the public-finance publication
    add_route,  # For registering a recorded answer
    make_zip,  # For building an archive in memory
)


def test_publications_needs_no_request():
    """This function checks that the publication list is printed from the constant."""
    text = main(["publications"])
    assert text.splitlines()[0] == "code,title"
    assert 'FPI,"Public finance: borrowing requirement and debt"' in text


@responses.activate
def test_observations(capsys):
    """This function checks that observations print as CSV with ISO dates; flags work anywhere."""
    add_route(BMK, "bmk0100_all_en.zip")
    text = main(
        ["observations", "--wide", BMK, "--series", BTP10, "--start", "2026-10"]
    )
    assert text.splitlines() == ["date," + BTP10, "2026-10-01,1.1"]
    assert "2026-10-01,1.1" in capsys.readouterr().out


@responses.activate
def test_observations_several_series_and_comma_tables():
    """This function checks that ``A,B`` reaches the client as two codes; ``--series`` takes a list."""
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
    """This function checks that ``--series`` may be one code, a comma list or a Fire list."""
    assert _series(None) is None
    assert _series("A,B,") == ["A", "B"]
    assert _series(["A", "B"]) == ["A", "B"]


@responses.activate
@pytest.mark.parametrize(
    ("typed", "month"),
    [
        ("2025.1", "2025-01"),
        ("2025.01", "2025-01"),
        ("2025.10", "2025-10"),
        ("2025-10", "2025-10"),
        ("202510", "2025-10"),
        ('"2025.10"', "2025-10"),
        ("'2025.10'", "2025-10"),
    ],
)
def test_month_is_read_as_typed(tmp_path, typed, month):
    """This function checks that ``2025.10`` is October: read as a number, it would lose its last zero."""
    add_route(BMK, "bmk0100_all_en.zip")
    add_route(
        "PAY",
        make_zip(
            {"T1_DATA.csv": '"DATA_OSS";"S.M.1"\n"2025/10/31";"2"\n"2025/01/31";"1"\n'}
        ),
        object_type="PUBLICATION",
    )
    only = ["--series", BTP10, "--start", typed, "--end", typed]
    text = main(["observations", BMK, *only])
    assert [line[:7] for line in text.splitlines()[1:]] == [month]
    # By position: the code, the series and the two bounds.
    text = main(["publication", "PAY", "S.M.1", typed, typed])
    assert [line[:7] for line in text.splitlines()[1:]] == [month]
    path = tmp_path / "y.csv"
    assert main(["to-csv", str(path), BMK, *only]) == f"Wrote 1 rows to {path}"
    assert path.read_text("utf-8").splitlines()[1].startswith(month)


@responses.activate
def test_bound_none_means_no_bound():
    """This function checks that ``--start None`` still means that there is no bound."""
    add_route(BMK, "bmk0100_all_en.zip")
    text = main(["observations", BMK, "--series", BTP10, "--start", "None"])
    assert len(text.splitlines()) == 23


@responses.activate
def test_start_after_end_exits_1(tmp_path, capsys):
    """This function checks that exchanged bounds print one line, exit with status 1 and leave the file alone."""
    path = tmp_path / "y.csv"
    path.write_bytes(b"an earlier extract")
    with pytest.raises(SystemExit) as info:
        main(["to-csv", str(path), BMK, "--start", "2026", "--end", "2025"])
    assert info.value.code == 1
    assert capsys.readouterr().err.startswith("Error: start (2026) is after end (2025)")
    assert path.read_bytes() == b"an earlier extract"
    assert len(responses.calls) == 0


@responses.activate
def test_publication_command():
    """This function checks that the publication subcommand fetches one archive."""
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    text = main(["publication", FPI, "--start", "2026-09"])
    assert "TCCE0325" in text
    assert len(responses.calls) == 1


@responses.activate
def test_metadata_commands():
    """This function checks that series, structure and domains print CSV; --publication switches type."""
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
    """This function checks that structure and domains take --publication too."""
    add_route(FPI, "fpi_all_en.zip", content="STRUCTURE", object_type="PUBLICATION")
    add_route(FPI, "fpi_all_en.zip", content="DOMAIN", object_type="PUBLICATION")
    assert "FPI_FP" in main(["structure", FPI, "--publication"])
    assert "Millions" in main(["domains", FPI, "--publication"])


@pytest.mark.parametrize(
    "command",
    [
        ["series", BMK],
        ["structure", BMK],
        ["domains", BMK],
        ["observations", BMK, "--series", BTP10],
        ["publication", FPI, "--start", "2026"],
        ["new-observations", "old.csv", BMK],
    ],
)
@responses.activate
def test_redirected_output_has_no_blank_lines(command, tmp_path, monkeypatch):
    """This function checks that CSV text sent to a file has one line per row, on Windows too."""
    for content in ("LEGEND", "STRUCTURE", "DOMAIN"):
        name = f"bmk0100_{content.lower()}_en.zip"
        add_route(BMK, name, content=content)
    add_route(BMK, "bmk0100_all_en.zip")
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    monkeypatch.chdir(tmp_path)
    main(["to-csv", "old.csv", BMK, "--end", "2026-08"])
    out = tmp_path / "out.csv"
    with out.open("w", encoding="utf-8") as stream:
        monkeypatch.setattr(sys, "stdout", stream)
        main(command)

    # Bytes: reading as text would hide the "\r\r\n" line ends.
    lines = out.read_bytes().decode("utf-8").splitlines()
    assert len(lines) > 1
    assert all(lines)


@responses.activate
def test_file_commands(tmp_path):
    """This function checks that to-csv, to-excel, to-parquet and download report what they wrote."""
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
    assert archive.stat().st_size == 408


@responses.activate
def test_incremental_commands(tmp_path):
    """This function checks that update-csv and new-observations work from the file's tables."""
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
    """This function checks that a refused code prints one line and exits with status 1."""
    add_route(
        "NOPE", "error_400.html", content="LEGEND", status=400, content_type="text/html"
    )
    with pytest.raises(SystemExit) as info:
        main(["series", "NOPE"])
    assert info.value.code == 1
    assert "Error: " in capsys.readouterr().err


def test_invalid_language_exits_1(capsys):
    """This function checks that an invalid global flag is an expected error too."""
    with pytest.raises(SystemExit):
        main(["--lang", "fr", "series", BMK])
    assert "lang must be one of" in capsys.readouterr().err


def test_cli_returns_none(monkeypatch):
    """This function checks that the console-script entry point returns None, so success exits 0."""
    monkeypatch.setattr(sys, "argv", ["bancaditalia", "publications"])
    assert cli() is None


def test_utf8_pipes(monkeypatch):
    """This function checks that redirected streams are switched to UTF-8; consoles are left alone."""
    piped = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(console, "isatty", lambda: True)
    monkeypatch.setattr(sys, "__stdout__", piped)
    monkeypatch.setattr(sys, "__stderr__", console)
    cli_module._utf8_pipes()
    assert piped.encoding == "utf-8"
    assert console.encoding == "cp1252"


def test_module_entry_point_runs_cli():
    """This function checks that ``python -m bancaditalia`` runs the same ``cli`` as the console script."""
    import bancaditalia.__main__ as module_main  # For the ``__main__`` module

    assert module_main.cli is cli
