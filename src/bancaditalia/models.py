"""
This module holds the export archive of the Banca d'Italia statistical database, unpacked.

Every answer of the export service is a ZIP archive of ``;``-separated CSV
files, sometimes nested: a publication's data come as one inner ZIP per table.
:class:`Export` holds the CSV texts by kind (data per table, legend, structure,
domains) and turns each kind into a :class:`pandas.DataFrame`.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import csv  # For reading the metadata CSVs
import io  # For reading files from memory
import re  # For the file-name patterns in the archive
import zipfile  # For unpacking the archives
from dataclasses import dataclass, field  # For the frozen export record
from typing import TYPE_CHECKING  # For imports needed only by the type checker

import pandas as pd  # For the frames built from the files
from wrapkit.frames import (
    empty_tidy,  # For an empty tidy frame
    tidy_frame,  # For the tidy shape shared by the wrappers
)
from wrapkit.log import package_logger  # For the package logger

if TYPE_CHECKING:
    from collections.abc import Iterable  # For the type of the series filter

# The package logger, the one of ``bancaditalia.client``.
_log = package_logger("bancaditalia")

#: The dimension columns of the tidy shape, between ``date`` and ``value``.
TIDY_DIMS = ("table", "series_code", "description")

#: The first column of a time-series table: the observation date.
DATE_COLUMN = "DATA_OSS"

# The ZIP magic number every export archive starts with.
ZIP_MAGIC = b"PK\x03\x04"

# A table's inner archive in a publication's data: "TCCE0325_EN.zip".
_INNER_TABLE = re.compile(r"^(?P<table>.+)_(?:EN|IT)\.zip$", re.IGNORECASE)

# A cube's data file in an ALL archive: "BMK0100_DATA.csv".
_ALL_DATA = re.compile(r"^(?P<table>.+)_DATA\.csv$", re.IGNORECASE)

# The kinds of metadata file, recognised by a word in the file name
# ("BMK0100_LEGEND.csv", "20261111_113258-LEGEND-TIMESERIES-MULTICUBE.csv").
_METADATA_KINDS = ("LEGEND", "STRUCTURE", "DOMAIN")

# Months in one period of each frequency code. Observations are dated by the
# last day of their period; the tidy ``date`` is the first day. Frequencies not
# listed here, such as fortnightly (code 24), keep the bank's date.
_PERIOD_MONTHS = {"M": 1, "Q": 3, "S": 6, "H": 6, "A": 12, "Y": 12}

# The ``SCALA`` code for "Information not determinable": the one positive code
# that is not a power of ten.
_UNKNOWN_SCALE = "99"

# How many codes a message names: a legend can list two thousand.
_MAX_NAMED = 10

# Each table's data, structure and domain columns, in file order (the header
# names differ between English and Italian, so they are set by position).
_LEGEND_COLUMNS = ("object_type", "code", "description")
_STRUCTURE_COLUMNS = (
    "series_code",
    "variable",
    "description",
    "type",
    "domain",
    "value",
)
_DOMAIN_COLUMNS = ("domain", "element", "description")


@dataclass(frozen=True)
class Export:
    """
    This class holds the CSV files of one export archive, by kind.

    Attributes:
        object_id: The table or publication code that was asked for.
        data: The data CSV of each table, keyed by table code. A table export
            holds one; a publication export one per table.
        legend: The legend CSVs (codes and descriptions of the publication,
            key family and series).
        structure: The structure CSVs (each series' variables, their domains
            and values).
        domain: The domain CSVs (the description of every code a variable
            takes).
    """

    object_id: str
    data: dict[str, str] = field(default_factory=dict)
    legend: tuple[str, ...] = ()
    structure: tuple[str, ...] = ()
    domain: tuple[str, ...] = ()

    @classmethod
    def from_zip(cls, raw: bytes, object_id: str) -> Export:
        """
        This method unpacks an export archive, nested archives included.

        Args:
            raw: The archive's bytes, as the service sent them.
            object_id: The code that was asked for; the table code of a data
                file that names no table of its own.

        Returns:
            The unpacked export.

        Raises:
            ValueError: If ``raw`` is not a ZIP archive.
        """
        if not raw.startswith(ZIP_MAGIC):
            msg = f"The Banca d'Italia export of {object_id} is not a ZIP archive."
            raise ValueError(msg)
        data: dict[str, str] = {}
        metadata: dict[str, list[str]] = {kind: [] for kind in _METADATA_KINDS}
        for name, table, text in _walk(raw, object_id):
            kind = next((k for k in _METADATA_KINDS if k in name.upper()), None)
            if kind is not None:
                metadata[kind].append(text)
            else:
                data[table] = text
        return cls(
            object_id=object_id,
            data=data,
            legend=tuple(metadata["LEGEND"]),
            structure=tuple(metadata["STRUCTURE"]),
            domain=tuple(metadata["DOMAIN"]),
        )

    # -- metadata ------------------------------------------------------------

    def legend_frame(self) -> pd.DataFrame:
        """
        This method returns the legend: the codes and descriptions of the objects.

        Returns:
            Columns ``object_type`` (``Publication``, ``Key Family``,
            ``Time series``; Italian in an Italian export), ``code`` and
            ``description``, in file order. The general definitions the file
            ends with are left out.
        """
        return _sections(self.legend, _LEGEND_COLUMNS)

    def structure_frame(self) -> pd.DataFrame:
        """
        This method returns the structure: each series' variables and their values.

        Returns:
            Columns ``series_code``, ``variable`` (``FREQ``, ``UNMIS``, ...),
            ``description``, ``type`` (``VC`` classification variable, ``AT``
            attribute, ``MS`` measure), ``domain`` and ``value`` (the code the
            series takes), in file order.
        """
        return _sections(self.structure, _STRUCTURE_COLUMNS)

    def domain_frame(self) -> pd.DataFrame:
        """
        This method returns the domains: the description of every code.

        Returns:
            Columns ``domain``, ``element`` (the code) and ``description``.
        """
        return _sections(self.domain, _DOMAIN_COLUMNS)

    # -- data ----------------------------------------------------------------

    def tables(self) -> dict[str, pd.DataFrame]:
        """
        This method returns each table's data file as it is, every cell as text.

        Returns:
            One DataFrame per table code, with the file's own header.
        """
        return {
            table: pd.read_csv(
                io.StringIO(text), sep=";", dtype=str, keep_default_na=False
            )
            for table, text in self.data.items()
        }

    def observations(
        self, *, decimal_comma: bool = False, series: Iterable[str] | None = None
    ) -> pd.DataFrame:
        """
        This method returns the time-series tables in the tidy long shape.

        Args:
            decimal_comma: Read ``3,73`` as 3.73 (Italian exports).
            series: Keep only these series codes; all when ``None``.

        Returns:
            Columns ``date``, ``table``, ``series_code``, ``description``,
            ``value`` and ``unit`` (see
            :meth:`bancaditalia.BdIClient.get_observations`), sorted by table,
            series code and date. Empty cells, which the service sends for
            dates before a series starts or after it ends, are left out.

        Raises:
            ValueError: If a table is not a time-series table, or the legend
                lists every code of ``series`` as something else. A code of
                that kind next to others is left out with a logged warning.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by the helpers
        legend = self.legend_frame()
        wanted = set(series) if series is not None else None
        if wanted is not None:
            _check_time_series(self.object_id, legend, wanted)
        descriptions = _descriptions(legend, self.structure_frame())
        units = _units(self.structure_frame(), self.domain_frame())
        frequencies = _frequencies(self.structure_frame())
        frames = [
            _table_frame(
                table,
                text,
                decimal_comma=decimal_comma,
                wanted=wanted,
                descriptions=descriptions,
                units=units,
                frequencies=frequencies,
            )
            for table, text in self.data.items()
        ]
        frames = [f for f in frames if not f.empty]
        if not frames:
            return empty_tidy(TIDY_DIMS)
        # wrapkit applies the shared column order, dtypes (a missing unit is
        # <NA>) and the sort by the dimensions, then date.
        return tidy_frame(pd.concat(frames, ignore_index=True), TIDY_DIMS)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _walk(
    raw: bytes, object_id: str, table: str | None = None
) -> list[tuple[str, str, str]]:
    """
    This function lists the CSV files of an archive, descending into nested archives.

    Args:
        raw: An archive's bytes.
        object_id: The code that was asked for.
        table: The table the archive belongs to, when its name says so.

    Returns:
        ``(file name, table code, text)`` for each CSV file. The table code is
        the inner archive's (``TCCE0325_EN.zip``), the file's own
        (``BMK0100_DATA.csv``), or ``object_id``.
    """
    files: list[tuple[str, str, str]] = []
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for name in archive.namelist():
            content = archive.read(name)
            base = name.rsplit("/", 1)[-1]
            if content.startswith(ZIP_MAGIC):
                inner = _INNER_TABLE.match(base)
                files.extend(
                    _walk(content, object_id, inner.group("table") if inner else table)
                )
                continue
            own = _ALL_DATA.match(base)
            code = own.group("table") if own else (table or object_id)
            files.append((base, code, _decode(content)))
    return files


def _decode(content: bytes) -> str:
    """
    This function decodes a CSV file: UTF-8 as the service sends it, Latin-1 as a fallback.

    Args:
        content: The file's bytes.

    Returns:
        The text, without a byte-order mark.
    """
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("latin-1")


def _sections(texts: tuple[str, ...], columns: tuple[str, ...]) -> pd.DataFrame:
    """
    This function reads the first section of metadata CSVs into one frame.

    The legend and structure files end with a blank row and a block of general
    definitions; only the rows before the first blank row are read.

    Args:
        texts: The CSV texts.
        columns: The names given to the leading columns, by position.

    Returns:
        The rows, one column per name, every cell as text.
    """
    rows: list[list[str]] = []
    for text in texts:
        reader = csv.reader(io.StringIO(text), delimiter=";")
        next(reader, None)  # the header, in the export's language
        for row in reader:
            if not any(cell.strip() for cell in row):
                break
            cells = [*row[: len(columns)], *([""] * (len(columns) - len(row)))]
            rows.append(cells)
    return pd.DataFrame(rows, columns=list(columns), dtype="object")


def _descriptions(legend: pd.DataFrame, structure: pd.DataFrame) -> dict[str, str]:
    """
    This function maps series codes to their descriptions.

    Args:
        legend: The legend frame (descriptions in the export's language).
        structure: The structure frame (its upper-case ``DESCRIPTION``
            attribute is the fallback).

    Returns:
        Series code to description.
    """
    found: dict[str, str] = {}
    if not structure.empty:
        rows = structure[structure["variable"] == "DESCRIPTION"]
        found.update(zip(rows["series_code"], rows["value"], strict=True))
    if not legend.empty:
        found.update(zip(legend["code"], legend["description"], strict=True))
    return found


def _units(structure: pd.DataFrame, domains: pd.DataFrame) -> dict[str, str]:
    """
    This function maps series codes to their unit, with the scale when it is a multiplier.

    The unit is the description of the series' ``UNMIS`` code ("Euros",
    "Percentage of gdp"), or of its ``UNIT_MEASURE`` code in the tables that
    name the unit there (``SHI0100``: "EURO"). A positive ``SCALA`` code is a
    power of ten whose description names it ("Millions"), and is added as the
    bank gives it: "Euros (Millions)". A negative one gives the number of
    decimals, and 99 says that the scale is not known; both are left out.

    Args:
        structure: The structure frame.
        domains: The domain frame.

    Returns:
        Series code to unit text, for the series whose unit is known.
    """
    if structure.empty:
        return {}
    names = {
        (str(d), str(e)): str(text)
        for d, e, text in domains[["domain", "element", "description"]].itertuples(
            index=False
        )
    }
    units: dict[str, str] = {}
    scales: dict[str, str] = {}
    for code, variable, domain, value in structure[
        ["series_code", "variable", "domain", "value"]
    ].itertuples(index=False):
        label = names.get((str(domain), str(value)), str(value))
        if variable == "UNMIS":
            units[str(code)] = label
        elif variable == "UNIT_MEASURE":
            units.setdefault(str(code), label)
        elif (
            variable == "SCALA"
            and str(value).isdigit()
            and int(value) > 0
            and value != _UNKNOWN_SCALE
        ):
            scales[str(code)] = label
    return {
        code: f"{unit} ({scales[code]})" if code in scales else unit
        for code, unit in units.items()
    }


def _frequencies(structure: pd.DataFrame) -> dict[str, str]:
    """
    This function maps series codes to their frequency code (``FREQ``).

    Args:
        structure: The structure frame.

    Returns:
        Series code to frequency code (``D``, ``M``, ``Q``, ``A``, ...).
    """
    if structure.empty:
        return {}
    rows = structure[structure["variable"] == "FREQ"]
    return dict(zip(rows["series_code"], rows["value"], strict=True))


def _frequency(code: str, frequencies: dict[str, str]) -> str:
    """
    This function returns a series' frequency: the structure's, else the key's second part.

    Series codes read ``<publication>_<key family>.<frequency>.<...>``, as
    ``MFN_BMK.M.020.922.0.EUR.210``.

    Args:
        code: The series code.
        frequencies: The structure's frequencies.

    Returns:
        The frequency code, or ``""`` when unknown.
    """
    if code in frequencies:
        return frequencies[code]
    parts = code.split(".")
    return parts[1] if len(parts) > 1 else ""


def _period_start(dates: pd.Series, frequency: str) -> pd.Series:
    """
    This function turns period-end dates into the first day of their period.

    Only month ends of a frequency in :data:`_PERIOD_MONTHS` move; other
    dates (daily, weekly and fortnightly series) are kept as they are.

    Args:
        dates: The observation dates.
        frequency: The series' frequency code.

    Returns:
        The tidy dates.
    """
    months = _PERIOD_MONTHS.get(frequency.upper())
    if months is None:
        return dates
    following = dates + pd.Timedelta(days=1)
    month_end = following.dt.day == 1
    start = following - pd.DateOffset(months=months)
    return start.where(month_end, dates)


def _is_time_series(columns: pd.Index) -> bool:
    """
    This function tells a time-series table from a table of dimensions and values.

    Both may start with ``DATA_OSS``. In a time-series table every other column
    is named by a series code, which has dots; the names of dimensions and
    values (``ENTE_SEGN``, ``VALORE``) have none. This is read off the files, all
    693 tables of eight publications, not taken from the manual. The legend
    cannot decide, as it leaves out some series (46 in ``MFN``).

    Args:
        columns: The table's column names.

    Returns:
        Whether the table holds time series.
    """
    names = [str(name) for name in columns]
    return names[:1] == [DATE_COLUMN] and all("." in name for name in names[1:])


def _check_time_series(object_id: str, legend: pd.DataFrame, wanted: set[str]) -> None:
    """
    This function reports codes that the legend lists, but not as time series.

    No column has the name of such a code, so it adds no rows, as if the bank
    had no data for it. Next to other codes it is named in a warning and the
    rows of the others are kept, as :meth:`bancaditalia.BdIClient.list_series`
    returns both kinds.

    Args:
        object_id: The table or publication code, for the message.
        legend: The legend frame.
        wanted: The series codes asked for.

    Raises:
        ValueError: If every code is a table of dimensions, a key family or a
            publication.
    """
    kinds = dict(zip(legend["code"], legend["object_type"], strict=True))
    others = sorted(c for c in wanted if c in kinds and "." not in c)
    if not others:
        return
    names = ", ".join(f"{code} ({kinds[code]})" for code in others[:_MAX_NAMED])
    if len(others) > _MAX_NAMED:
        names += f" and {len(others) - _MAX_NAMED} more"
    msg = (
        f"{object_id} does not list these codes as time series: {names}; read "
        "tables that are not time series with read_tables()."
    )
    if len(others) == len(wanted):
        raise ValueError(msg)
    _log.warning("%s", msg)


def _other_tables(data: dict[str, str]) -> list[str]:
    """
    This function lists the tables that are not time-series tables.

    Args:
        data: The data CSV of each table, keyed by table code.

    Returns:
        The codes of the tables that :func:`_is_time_series` does not accept.
    """
    heads = {
        table: pd.read_csv(io.StringIO(text), sep=";", dtype=str, nrows=0).columns
        for table, text in data.items()
    }
    return [table for table, head in heads.items() if not _is_time_series(head)]


def _table_frame(  # ruff: ignore[too-many-parameters] - keyword-only lookups
    table: str,
    text: str,
    *,
    decimal_comma: bool,
    wanted: set[str] | None,
    descriptions: dict[str, str],
    units: dict[str, str],
    frequencies: dict[str, str],
) -> pd.DataFrame:
    """
    This function melts one wide time-series table into tidy rows.

    Args:
        table: The table code.
        text: Its data CSV: ``DATA_OSS`` (``YYYY/MM/DD``) and one column per
            series.
        decimal_comma: Read a decimal comma.
        wanted: Series codes to keep, or ``None`` for all.
        descriptions: Series code to description.
        units: Series code to unit.
        frequencies: Series code to frequency code.

    Returns:
        The table's rows, not yet in wrapkit's tidy order.

    Raises:
        ValueError: If the table is not a time-series table, or a date or
            value cannot be read.
    """
    wide = pd.read_csv(io.StringIO(text), sep=";", dtype=str, keep_default_na=False)
    if not _is_time_series(wide.columns):
        msg = (
            f"Table {table} is not a time-series table ({DATE_COLUMN} and one "
            "column per series code); read it with read_tables()."
        )
        raise ValueError(msg)
    long = wide.melt(id_vars=DATE_COLUMN, var_name="series_code", value_name="raw")
    if wanted is not None:
        long = long[long["series_code"].isin(wanted)]
    long = long[long["raw"].str.strip() != ""]
    if long.empty:
        return long.iloc[0:0]
    raw = long["raw"].str.strip()
    if decimal_comma:
        raw = raw.str.replace(",", ".", regex=False)
    try:
        values = pd.to_numeric(raw)
        dates = pd.to_datetime(long[DATE_COLUMN], format="%Y/%m/%d")
    except ValueError as exc:
        msg = f"Table {table}: a date or value could not be read ({exc})."
        raise ValueError(msg) from exc
    frame = pd.DataFrame(
        {
            "date": dates,
            "table": table,
            "series_code": long["series_code"],
            "description": long["series_code"].map(descriptions),
            "value": values.astype("float64"),
            "unit": long["series_code"].map(units),
        }
    )
    parts = [
        group.assign(
            date=_period_start(group["date"], _frequency(str(code), frequencies))
        )
        for code, group in frame.groupby("series_code", sort=False)
    ]
    return pd.concat(parts)
