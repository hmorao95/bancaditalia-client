"""
This module is the command-line interface for the :mod:`bancaditalia` package, powered by python-fire.

`Fire <https://github.com/google/python-fire>`_ turns the :class:`BdICLI`
class into a CLI: each public method becomes a subcommand and its parameters
become flags. ``--lang``, ``--log-level``, ``--log-file`` and
``--requests-per-second`` are constructor flags shared by every subcommand.

Examples:
    The publication codes, and the series of a table::

        bancaditalia publications
        bancaditalia series BMK0100
        bancaditalia series FPI --publication

    Observations to stdout, or to a CSV / Excel / Parquet file::

        bancaditalia observations BMK0100 --start 2020
        bancaditalia publication FPI --start 2024
        bancaditalia to-csv yields.csv BMK0100 --wide

    Keep a CSV up to date, or save an export archive unchanged::

        bancaditalia update-csv yields.csv BMK0100
        bancaditalia download bmk.zip BMK0100

    Italian descriptions, progress on stderr and a full debug log::

        bancaditalia --lang it series BMK0100 --log-level info --log-file bdi.log
"""

from __future__ import annotations  # For postponed evaluation of annotations

import io  # For spotting text streams to switch to UTF-8
import sys  # For the command-line arguments and standard streams
from typing import TYPE_CHECKING, Any  # For type-checking imports and loose Fire values

import requests  # For the network errors printed as one line
from wrapkit.cli import (
    run,  # For running Fire with one-line errors
    set_parse_fns,  # For reading the bounds as typed
)
from wrapkit.log import (
    configure_logging,  # For the CLI's console and file handlers
    package_logger,  # For the package logger
)

from bancaditalia.client import (
    PUBLICATIONS,  # For the publication codes
    BdIClient,  # For the client the commands call
)
from bancaditalia.exceptions import BdIError  # For the package error shown as one line

if TYPE_CHECKING:
    import pandas as pd  # For the type of the frames rendered as CSV

# The package logger (the client logs to it); the CLI attaches its handlers here.
_log = package_logger("bancaditalia")

# Marks the handlers the CLI installs, so reconfiguring replaces them instead of
# stacking duplicates.
_CLI_HANDLER_FLAG = "_bancaditalia_cli_handler"

# Boolean flags, pinned to ``True`` so a bare flag works in any position
# (``bancaditalia observations --wide BMK0100``).
_BOOL_FLAGS = ("wide", "publication")


def _codes(values: tuple[Any, ...]) -> list[str]:
    """
    This function flattens the positional codes Fire hands over into a list of text.

    Fire reads ``bancaditalia observations A,B`` (or ``[A,B]``) as one tuple
    (list) argument rather than two codes, so nested tuples and lists are
    unpacked.

    Args:
        values: The positional codes, each a code or a tuple/list of codes.

    Returns:
        The codes, in order, as text.
    """
    flat: list[str] = []
    for value in values:
        if isinstance(value, (tuple, list)):
            flat.extend(str(v) for v in value)
        else:
            flat.append(str(value))
    return flat


def _series(value: Any) -> list[str] | None:
    """
    This function reads the ``--series`` flag: one code, a comma-separated string or a list.

    Args:
        value: What Fire parsed, or ``None``.

    Returns:
        The series codes, or ``None`` for all.
    """
    if value is None:
        return None
    if isinstance(value, (tuple, list)):
        return [str(v) for v in value]
    return [c for c in str(value).split(",") if c.strip()]


def _bound(text: str) -> str | None:
    """
    This function reads the ``--start`` and ``--end`` flags as typed.

    Fire on its own reads the month ``2025.10`` as the number 2025.1, which
    is January. Quotes around the text and the word ``None`` keep the meaning
    Fire gives them.

    Args:
        text: What was typed.

    Returns:
        The bound, or ``None`` for no bound.
    """
    bare = text.strip("\"'")
    return None if bare == "None" else bare


def _csv(frame: pd.DataFrame) -> str:
    r"""
    This function renders a frame as the CSV text a command prints, with ISO dates.

    pandas ends lines with ``"\r\n"`` on Windows, which redirected output turns
    into ``"\r\r\n"``: a blank line after every row. The last line end is left
    out, as Fire's ``print`` adds one.

    Args:
        frame: The frame.

    Returns:
        The CSV text.
    """
    text = frame.to_csv(index=False, date_format="%Y-%m-%d", lineterminator="\n")
    return text.removesuffix("\n")


def _object_type(publication: bool) -> str:
    """
    This function returns the object type a ``--publication`` flag selects.

    Args:
        publication: Whether the code is a publication's.

    Returns:
        ``PUBLICATION`` or ``CUBE``.
    """
    return "PUBLICATION" if publication else "CUBE"


class BdICLI:
    """This class queries the Banca d'Italia statistical database from the command line."""

    def __init__(
        self,
        lang: str = "en",
        log_level: str = "WARNING",
        log_file: str | None = None,
        requests_per_second: float | None = None,
    ) -> None:
        """
        This method captures options shared by every subcommand and sets up logging.

        Args:
            lang: Language of descriptions and metadata (``en`` or ``it``).
            log_level: Console log threshold: ``DEBUG``, ``INFO``, ``WARNING``
                (default, quiet) or ``ERROR``. Log lines go to stderr, so command
                output on stdout stays clean.
            log_file: Append a full DEBUG log with timestamps to this file.
            requests_per_second: Request rate; default one request every five
                seconds, the most allowed. A slower rate is fine; a faster one
                is an error.
        """
        configure_logging(
            _log, log_level, str(log_file) if log_file else None, flag=_CLI_HANDLER_FLAG
        )
        # Stored privately so Fire does not expose them as their own subcommands.
        self._lang = str(lang)
        self._requests_per_second = requests_per_second

    def _client(self) -> BdIClient:
        """
        This method builds a client configured with the shared options.

        Returns:
            A new :class:`BdIClient`.
        """
        return BdIClient(lang=self._lang, requests_per_second=self._requests_per_second)

    def publications(self) -> str:  # ruff: ignore[unused-self] - a Fire subcommand must be a method
        """
        This method lists the publication codes the BDS manual names (no request).

        Returns:
            One CSV row per publication: code and title.
        """
        lines = ["code,title"] + [
            f'{code},"{title}"' for code, title in PUBLICATIONS.items()
        ]
        return "\n".join(lines)

    def series(self, code: str, publication: bool = False) -> str:
        """
        This method lists the series of a table or publication (its legend).

        Args:
            code: A table code, or a publication code with ``--publication``.
            publication: The code is a publication's.

        Returns:
            CSV text: object type, code and description.
        """
        with self._client() as client:
            frame = client.list_series(str(code), object_type=_object_type(publication))
        return _csv(frame)

    def structure(self, code: str, publication: bool = False) -> str:
        """
        This method shows the structure of a table or publication: each series' variables.

        Args:
            code: A table code, or a publication code with ``--publication``.
            publication: The code is a publication's.

        Returns:
            CSV text: series code, variable, description, type, domain, value.
        """
        with self._client() as client:
            frame = client.get_structure(
                str(code), object_type=_object_type(publication)
            )
        return _csv(frame)

    def domains(self, code: str, publication: bool = False) -> str:
        """
        This method shows the domains of a table or publication: every code's description.

        Args:
            code: A table code, or a publication code with ``--publication``.
            publication: The code is a publication's.

        Returns:
            CSV text: domain, element, description.
        """
        with self._client() as client:
            frame = client.get_domains(str(code), object_type=_object_type(publication))
        return _csv(frame)

    def observations(
        self,
        *tables: str,
        series: Any = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method fetches the time series of tables and returns them as CSV text.

        Args:
            *tables: Table codes.
            series: Keep only these series codes (comma-separated).
            start: Optional lower date or period bound.
            end: Optional upper date or period bound (a period covers all of it).
            wide: Pivot to one column per series code.

        Returns:
            The observations rendered as CSV text.
        """
        with self._client() as client:
            frame = client.get_observations(
                _codes(tables),
                series=_series(series),
                start=start,
                end=end,
                wide=wide,
            )
        return _csv(frame)

    def publication(
        self,
        code: str,
        series: Any = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method fetches every time-series table of a publication as CSV text.

        Args:
            code: A publication code (see ``publications``).
            series: Keep only these series codes (comma-separated).
            start: Optional lower date or period bound.
            end: Optional upper date or period bound.
            wide: Pivot to one column per series code.

        Returns:
            The observations rendered as CSV text.
        """
        with self._client() as client:
            frame = client.get_publication(
                str(code),
                series=_series(series),
                start=start,
                end=end,
                wide=wide,
            )
        return _csv(frame)

    def to_csv(
        self,
        output: str,
        *tables: str,
        series: Any = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to a CSV file (``bancaditalia to-csv PATH TABLES...``).

        Args:
            output: Destination CSV path.
            *tables: Table codes.
            series: Keep only these series codes (comma-separated).
            start: Optional lower date or period bound.
            end: Optional upper date or period bound.
            wide: Pivot to one column per series code.

        Returns:
            A status line with the number of rows written.
        """
        with self._client() as client:
            rows = client.to_csv(
                output,
                _codes(tables),
                series=_series(series),
                start=start,
                end=end,
                wide=wide,
            )
        return f"Wrote {rows} rows to {output}"

    def to_excel(
        self,
        output: str,
        *tables: str,
        series: Any = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to an Excel workbook (``to-excel PATH TABLES...``).

        Args:
            output: Destination ``.xlsx`` path.
            *tables: Table codes.
            series: Keep only these series codes (comma-separated).
            start: Optional lower date or period bound.
            end: Optional upper date or period bound.
            wide: Pivot to one column per series code.

        Returns:
            A status line with the number of rows written.
        """
        with self._client() as client:
            rows = client.to_excel(
                output,
                _codes(tables),
                series=_series(series),
                start=start,
                end=end,
                wide=wide,
            )
        return f"Wrote {rows} rows to {output}"

    def to_parquet(
        self,
        output: str,
        *tables: str,
        series: Any = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to a Parquet file (``to-parquet PATH TABLES...``).

        Args:
            output: Destination ``.parquet`` path.
            *tables: Table codes.
            series: Keep only these series codes (comma-separated).
            start: Optional lower date or period bound.
            end: Optional upper date or period bound.
            wide: Pivot to one column per series code.

        Returns:
            A status line naming the file written.
        """
        with self._client() as client:
            path = client.to_parquet(
                output,
                _codes(tables),
                series=_series(series),
                start=start,
                end=end,
                wide=wide,
            )
        return f"Wrote {path}"

    def update_csv(self, path: str, *tables: str) -> str:
        """
        This method incrementally updates a tidy CSV in place.

        Args:
            path: The CSV to create or extend.
            *tables: Tables to refresh; defaults to those already in the file.

        Returns:
            A status line with the number of observations added or revised.
        """
        wanted = _codes(tables) or None
        with self._client() as client:
            changed = client.update_csv(path, wanted)
        return f"Added or revised {len(changed)} observations in {path}"

    def new_observations(self, existing: str, *tables: str) -> str:
        """
        This method prints (as CSV) only the observations newer than those in a CSV.

        Args:
            existing: A CSV previously written by this library.
            *tables: Tables to check; defaults to those already in the file.

        Returns:
            The missing observations rendered as CSV text.
        """
        wanted = _codes(tables) or None
        with self._client() as client:
            new_rows = client.new_observations(existing, wanted)
        return _csv(new_rows)

    def download(
        self,
        output: str,
        code: str,
        content: str = "ALL",
        publication: bool = False,
    ) -> str:
        """
        This method saves an export archive unchanged (``download PATH CODE``).

        Args:
            output: Destination ``.zip`` path.
            code: A table code, or a publication code with ``--publication``.
            content: ``ALL`` (default), ``DATA``, ``LEGEND``, ``STRUCTURE`` or
                ``DOMAIN``.
            publication: The code is a publication's.

        Returns:
            A status line naming the file written.
        """
        with self._client() as client:
            path = client.download(
                output,
                str(code),
                content=str(content),
                object_type=_object_type(publication),
            )
        return f"Wrote {path}"


def main(argv: list[str] | None = None) -> Any:
    """
    This function is the entry point for the ``bancaditalia`` console script.

    Args:
        argv: Optional argument list; defaults to ``sys.argv`` when ``None``.
            Passing a list lets tests drive the CLI without touching argv.

    Returns:
        Whatever the invoked subcommand returns (also printed by Fire).

    Raises:
        SystemExit: With code 1 after printing a concise message for an expected
            error (service failure, unknown code, firewall rejection, network
            failure, invalid arguments, an output path that cannot be written).
    """  # ruff: ignore[extraneous-docstring-exception] - raised by wrapkit's run
    # Set here, not on import: it loads fire.
    set_parse_fns(BdICLI, {"start": _bound, "end": _bound})
    return run(
        BdICLI,
        name="bancaditalia",
        logger=_log,
        expected=(BdIError, ValueError, requests.RequestException, OSError),
        argv=argv,
        bool_flags=_BOOL_FLAGS,
    )


def _utf8_pipes() -> None:
    """
    This function writes UTF-8 to stdout and stderr when they are pipes or files.

    On Windows, Python writes to a pipe or a file in the ANSI code page
    (cp1252), so Italian text and the dashes in some descriptions, piped to
    another program or redirected to a file, arrive garbled. An interactive
    console is left alone: Python already writes Unicode to it. The original
    streams are changed, as colorama (imported with colorlog) wraps
    ``sys.stdout`` on Windows and writes through to them.
    """
    for stream in (sys.__stdout__, sys.__stderr__):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")


def cli() -> None:
    """
    This function runs the ``bancaditalia`` console script (and ``python -m bancaditalia``).

    The console-script wrapper passes the entry point's return value to
    ``sys.exit``, which would print a command's output a second time, to
    stderr, and exit with status 1. Fire has already printed it, so it is
    dropped here and a successful command exits 0. Piped output is UTF-8.
    """
    _utf8_pipes()
    main()
