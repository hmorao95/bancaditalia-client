"""
This module is the HTTP client for the export service of the Banca d'Italia statistical database.

The public entry point is :class:`BdIClient`. It wraps the database's
application-to-application (A2A) export service, documented in section 5.2 of
the BDS user manual::

    https://a2a.bancaditalia.it/infostat/dataservices/export/
        {lang}/CSV/{content}/{object type}/BANKITALIA/DIFF/{code}

Every answer is a ZIP archive of ``;``-separated CSV files: the data of a
statistical table (a "cube") or of a whole publication, its legend, its
structure or its domains. The client unpacks them into typed
:class:`~bancaditalia.models.Export` objects and tidy
:class:`pandas.DataFrame` objects.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import re  # For spotting the firewall's rejection page
from dataclasses import replace  # For an archive without some of its tables
from pathlib import Path  # For the output file paths
from typing import (
    TYPE_CHECKING,  # For imports needed only by the type checker
    Any,  # For loose keyword types
    Literal,  # For the content and object types
    overload,  # For the pandas or polars return types
    override,  # For the hooks that override the base client
)
from urllib.parse import urlsplit  # For the host and path of a URL

import pandas as pd  # For the DataFrames the client returns
from wrapkit.client import BaseClient  # For the shared HTTP client base
from wrapkit.frames import as_polars as _to_polars  # For polars frames; name is a kwarg
from wrapkit.frames import (
    empty_tidy,  # For an empty tidy frame
    period_end,  # For the last day of a period bound
    period_start,  # For the first day of a period bound
    tidy_frame,  # For the tidy shape shared by the wrappers
)
from wrapkit.http import (
    RateLimit,  # For the request rate limit
    RetryPolicy,  # For the retry rules
)
from wrapkit.incremental import (
    read_existing,  # For reading a stored CSV
    update_frame,  # For updating a stored CSV in place
)
from wrapkit.io import write_frame  # For writing CSV, Excel and Parquet files
from wrapkit.log import package_logger  # For the package logger

from bancaditalia.exceptions import (
    BdIError,  # For the base error
    BdIHTTPError,  # For error answers
    BlockedError,  # For the firewall's rejections
    NotFoundError,  # For refused codes
)
from bancaditalia.models import (
    TIDY_DIMS,  # For the tidy dimensions
    ZIP_MAGIC,  # For telling a ZIP archive from an error page
    Export,  # For the unpacked archive
    _other_tables,  # For the tables that are not time series
)

if TYPE_CHECKING:
    from collections.abc import Iterable  # For the code arguments

    import polars as pl  # For the polars return types
    import requests  # For the type of the session argument

DEFAULT_BASE_URL = "https://a2a.bancaditalia.it/infostat/dataservices/export"

#: Seconds to wait for an answer. The service builds each archive on request:
#: a table takes up to about 10 s, a whole publication about 30 s (11 December
#: 2026); a repeat is served from its own cache in under 2 s.
DEFAULT_TIMEOUT = 120.0

#: The languages the service answers in (``EN`` or ``IT`` in the URL).
LANGUAGES = ("en", "it")

#: The content types of an export: the data, the legend (codes and
#: descriptions), the domains (every code's description), the structure (each
#: series' variables) or all four in one archive.
CONTENTS = ("DATA", "LEGEND", "DOMAIN", "STRUCTURE", "ALL")

#: The object types: one statistical table (``CUBE``) or a ``PUBLICATION``.
OBJECT_TYPES = ("CUBE", "PUBLICATION")

#: The publication codes the BDS user manual lists (section 5.2, January
#: 2020), with their titles in English (the manual gives them in Italian).
PUBLICATIONS = {
    "STABOL": "Banks and other financial intermediaries: structure and "
    "activity (Statistical Bulletin), quarterly",
    "STAMEN": "Banks and other financial intermediaries: structure and "
    "activity (Statistical Bulletin), monthly",
    "STACORIS": "Banks and financial institutions: credit conditions and risk "
    "by sector and territory",
    "STAFINRA": "Banks and financial institutions: lending and funding by "
    "sector and territory",
    "STAATER": "Banks and financial institutions: territorial breakdown",
    "BAM": "Money and banking: national series",
    "MFN": "The financial market",
    "CFI": "Financial accounts",
    "BOP": "Balance of payments and international investment position",
    "FPI": "Public finance: borrowing requirement and debt",
    "FPR": "Local government debt",
    "FPE": "Public finance statistics in the European Union countries",
    "SDDS": "IMF Special Data Dissemination Standard Plus (SDDS Plus) statistics",
    "STASDP": "Payment system statistics",
    "IBF": "Survey on household income and wealth",
    "SST": "Historical tables: monetary and financial indicators",
    "EXSTA": "Tables no longer updated",
}

# The bank publishes no request limit: neither the BDS user manual (January
# 2020) nor the site's copyright and reuse page (read 2026-12-11) names one.
# Each answer is an archive the service builds on request, so the client keeps
# to one request every five seconds. Every client of the host shares it.
RATE_LIMIT = RateLimit(
    per_minute=12,
    source=(
        "no published limit; client default (none is stated in the BDS user "
        "manual, https://www.bancaditalia.it/statistiche/basi-dati/bds/"
        "manuale_BDS_ita.pdf, or at https://www.bancaditalia.it/footer/"
        "copyright/, read 2026-12-11)"
    ),
)

# Retries for transient failures (429, 5xx, dropped connections). A numeric
# Retry-After is honoured in full up to two minutes; every attempt waits on
# the throttle.
RETRY_POLICY = RetryPolicy()

# The package logger. As a library it only emits records; its NullHandler keeps
# them silent until an application (or the CLI, see ``bancaditalia.__main__``)
# attaches a handler. The service is public and keyless: nothing to redact.
_log = package_logger("bancaditalia")

# The web firewall's rejection page: "The requested URL was rejected. ...
# Your support ID is: 1234567890".
_SUPPORT_ID = re.compile(rb"support ID is:?\s*(\d+)", re.IGNORECASE)
_REJECTED = re.compile(rb"requested URL was rejected", re.IGNORECASE)

# The status of the service's answer to an unknown code.
_BAD_REQUEST = 400

# A table or publication code: letters, digits and underscores.
_CODE = re.compile(r"^[A-Z0-9_]+$")

Content = Literal["DATA", "LEGEND", "DOMAIN", "STRUCTURE", "ALL"]
ObjectType = Literal["CUBE", "PUBLICATION"]


class BdIClient(BaseClient):
    """
    This class is a thin, typed wrapper over the Banca d'Italia statistical database.

    Example:
        >>> client = BdIClient()
        >>> df = client.get_observations("BMK0100")
        >>> df.columns.tolist()
        ['date', 'table', 'series_code', 'description', 'value', 'unit']

    The client can be used as a context manager to ensure the underlying HTTP
    session is closed::

        with BdIClient(lang="it") as client:
            debt = client.get_publication("FPI")
    """

    distribution = "bancaditalia-client"
    project_url = "https://github.com/hmorao95/bancaditalia-client"
    default_base_url = DEFAULT_BASE_URL
    default_timeout = DEFAULT_TIMEOUT
    rate_limit = RATE_LIMIT
    retry_policy = RETRY_POLICY
    logger = _log
    error_class = BdIError
    # Archives are bytes; the error pages are read by download_bytes.
    response_encoding = None
    # The client's User-Agent replaces the one of a session passed in.
    force_user_agent = True

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        lang: str = "en",
        timeout: float = DEFAULT_TIMEOUT,
        session: requests.Session | None = None,
        requests_per_second: float | None = None,
    ) -> None:
        """
        This method configures the client.

        There is no answer cache: every call asks the service.

        Args:
            base_url: Root URL of the export service.
            lang: Language of descriptions and metadata, ``"en"`` (default) or
                ``"it"`` (case-insensitive).
            timeout: Per-request timeout in seconds.
            session: An existing :class:`requests.Session` to reuse. When
                omitted, the client creates and owns one.
            requests_per_second: Request rate. ``None`` (default) or ``0``
                means :data:`RATE_LIMIT`, one request every five seconds; a
                slower rate is allowed. Every client of the same host shares
                one budget.

        Raises:
            ValueError: If ``lang`` is not ``"en"`` or ``"it"``.
            RateLimitError: If ``requests_per_second`` is faster than
                :data:`RATE_LIMIT` (``wrapkit.http.RateLimitError``).
        """  # ruff: ignore[extraneous-docstring-exception] - RateLimitError propagates from wrapkit Throttle
        language = str(lang).strip().lower()
        if language not in LANGUAGES:
            msg = f"lang must be one of {', '.join(LANGUAGES)}, got {lang!r}."
            raise ValueError(msg)
        self.lang = language
        # BaseClient owns the session (closed by close() and ``with`` when it
        # created it), the User-Agent, the timeout, the retries and the
        # throttle: one per host, shared by every client in the process,
        # gating every request, retries included. It is given no cache
        # folder: every call asks the service.
        super().__init__(
            # Strip a trailing slash so path joins never produce a double slash.
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            session=session,
            requests_per_second=requests_per_second,
        )

    @override
    def _repr_fields(self) -> dict[str, object]:
        """
        This method shows the language and the timeout in ``repr``.

        Returns:
            ``lang``, then BaseClient's fields (``timeout``).
        """
        return {"lang": self.lang, **super()._repr_fields()}

    @override
    def _throttle_key(self) -> str | None:
        """
        This method shares the request budget by the base URL's host and port.

        Returns:
            The base URL's network location, or the base URL itself when it
            has none.
        """
        return urlsplit(self.base_url).netloc or self.base_url

    # -- low-level ---------------------------------------------------------

    @override
    def _announce(
        self,
        method: str,
        label: str,
        pairs: list[tuple[str, Any]],
        body: object = None,
    ) -> None:
        """
        This method logs a request at DEBUG as ``GET <path below /export/>``.

        Args:
            method: The HTTP method.
            label: The export path (``EN/CSV/ALL/CUBE/BANKITALIA/DIFF/...``).
            pairs: The query parameters (none: the path carries everything).
            body: Always ``None``: every request is a GET.
        """
        del pairs, body
        self.logger.debug("%s %s", method, label)

    @override
    def _check(self, resp: requests.Response, label: str) -> None:
        """
        This method leaves every answer to :meth:`download_bytes`.

        What an answer means depends on what was asked for: the web
        firewall's rejection page may come with any status, a 400 names the
        refused code, and a success must be a ZIP archive. The errors carry
        the URL and the code, which only :meth:`download_bytes` knows, so it
        reads every answer itself.

        Args:
            resp: The answer.
            label: The export path.
        """
        del resp, label

    def url(
        self,
        object_id: str,
        *,
        content: str = "ALL",
        object_type: str = "CUBE",
    ) -> str:
        """
        This method builds the export URL of a table or publication.

        Args:
            object_id: A table code (``BMK0100``) or publication code
                (``FPI``); case-insensitive.
            content: One of :data:`CONTENTS` (default ``ALL``).
            object_type: ``CUBE`` (a table, default) or ``PUBLICATION``.

        Returns:
            The URL.
        """
        code, kind, what = _normalise(object_id, content, object_type)
        return (
            f"{self.base_url}/{self.lang.upper()}/CSV/{what}/{kind}"
            f"/BANKITALIA/DIFF/{code}"
        )

    def download_bytes(
        self,
        object_id: str,
        *,
        content: str = "ALL",
        object_type: str = "CUBE",
    ) -> bytes:
        """
        This method fetches an export archive, unchanged.

        Args:
            object_id: A table or publication code.
            content: One of :data:`CONTENTS` (default ``ALL``).
            object_type: ``CUBE`` (default) or ``PUBLICATION``.

        Returns:
            The ZIP archive's bytes.

        Raises:
            NotFoundError: If the service refuses the code (HTTP 400).
            BlockedError: If the bank's web firewall rejects the request.
            BdIHTTPError: If the service answers with another error status.
            ValueError: If a success answer is not a ZIP archive, or an
                argument is not valid.
        """
        code, kind, _ = _normalise(object_id, content, object_type)
        url = self.url(code, content=content, object_type=kind)
        label = urlsplit(url).path.rsplit("/export/", 1)[-1]
        response = self._send("GET", url, label=label)
        body = response.content
        if response.ok and body.startswith(ZIP_MAGIC):
            _log.debug("%s: %d bytes", label, len(body))
            return body
        # Not an archive: the firewall's rejection page (whatever its status),
        # the error page of an unknown code, or something unexpected.
        if _REJECTED.search(body) or _SUPPORT_ID.search(body):
            match = _SUPPORT_ID.search(body)
            raise BlockedError(url, match.group(1).decode() if match else None)
        if response.status_code == _BAD_REQUEST:
            raise NotFoundError(code, kind, url)
        if not response.ok:
            detail = " ".join(response.text.split())[:200]
            raise BdIHTTPError(response.status_code, url, detail)
        msg = (
            f"Banca d'Italia answered {url} with "
            f"{response.headers.get('Content-Type', 'no content type')}, "
            "not a ZIP archive."
        )
        raise ValueError(msg)

    def export(
        self,
        object_id: str,
        *,
        content: str = "ALL",
        object_type: str = "CUBE",
    ) -> Export:
        """
        This method fetches and unpacks an export archive.

        Args:
            object_id: A table or publication code.
            content: One of :data:`CONTENTS` (default ``ALL``).
            object_type: ``CUBE`` (default) or ``PUBLICATION``.

        Returns:
            The CSV files, by kind.
        """
        code, kind, _ = _normalise(object_id, content, object_type)
        raw = self.download_bytes(code, content=content, object_type=kind)
        return Export.from_zip(raw, code)

    def download(
        self,
        path: str | Path,
        object_id: str,
        *,
        content: str = "ALL",
        object_type: str = "CUBE",
    ) -> Path:
        """
        This method saves an export archive, unchanged, to a file.

        Args:
            path: Destination ``.zip`` path; missing folders are created.
            object_id: A table or publication code.
            content: One of :data:`CONTENTS` (default ``ALL``).
            object_type: ``CUBE`` (default) or ``PUBLICATION``.

        Returns:
            The path that was written.
        """
        raw = self.download_bytes(object_id, content=content, object_type=object_type)
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        _log.info("Wrote %d bytes to %s", len(raw), target)
        return target

    # -- metadata ----------------------------------------------------------

    def list_series(self, object_id: str, *, object_type: str = "CUBE") -> pd.DataFrame:
        """
        This method lists the series of a table or publication, with their descriptions.

        One ``LEGEND`` request.

        Args:
            object_id: A table or publication code.
            object_type: ``CUBE`` (default) or ``PUBLICATION``.

        Returns:
            Columns ``object_type`` (``Publication``, ``Key Family`` or
            ``Time series``; Italian with ``lang="it"``), ``code`` and
            ``description``.
        """
        return self.export(
            object_id, content="LEGEND", object_type=object_type
        ).legend_frame()

    def get_structure(
        self, object_id: str, *, object_type: str = "CUBE"
    ) -> pd.DataFrame:
        """
        This method fetches the structure of a table or publication: each series' variables.

        One ``STRUCTURE`` request.

        Args:
            object_id: A table or publication code.
            object_type: ``CUBE`` (default) or ``PUBLICATION``.

        Returns:
            Columns ``series_code``, ``variable``, ``description``, ``type``
            (``VC``, ``AT`` or ``MS``), ``domain`` and ``value``.
        """
        return self.export(
            object_id, content="STRUCTURE", object_type=object_type
        ).structure_frame()

    def get_domains(self, object_id: str, *, object_type: str = "CUBE") -> pd.DataFrame:
        """
        This method fetches the domains of a table or publication: every code's description.

        One ``DOMAIN`` request.

        Args:
            object_id: A table or publication code.
            object_type: ``CUBE`` (default) or ``PUBLICATION``.

        Returns:
            Columns ``domain``, ``element`` and ``description``.
        """
        return self.export(
            object_id, content="DOMAIN", object_type=object_type
        ).domain_frame()

    def read_tables(
        self, object_id: str, *, object_type: str = "CUBE"
    ) -> dict[str, pd.DataFrame]:
        """
        This method fetches the data files of a table or publication as they are.

        For tables :meth:`get_observations` cannot read (any table that is not
        a time-series table). One ``DATA`` request.

        Args:
            object_id: A table or publication code.
            object_type: ``CUBE`` (default) or ``PUBLICATION``.

        Returns:
            One DataFrame per table code, every cell as text.
        """
        return self.export(object_id, content="DATA", object_type=object_type).tables()

    # -- observations ------------------------------------------------------

    @overload
    def get_observations(
        self,
        tables: str | Iterable[str],
        *,
        series: str | Iterable[str] | None = ...,
        start: str | None = ...,
        end: str | None = ...,
        wide: bool = ...,
        as_polars: Literal[False] = ...,
    ) -> pd.DataFrame: ...

    @overload
    def get_observations(
        self,
        tables: str | Iterable[str],
        *,
        series: str | Iterable[str] | None = ...,
        start: str | None = ...,
        end: str | None = ...,
        wide: bool = ...,
        as_polars: Literal[True],
    ) -> pl.DataFrame: ...

    def get_observations(
        self,
        tables: str | Iterable[str],
        *,
        series: str | Iterable[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
        as_polars: bool = False,
    ) -> pd.DataFrame | pl.DataFrame:
        """
        This method fetches the time series of one or more tables as a tidy DataFrame.

        One ``ALL`` request per table brings its data, legend, structure and
        domains. The service always sends a table's full history; ``start``
        and ``end`` trim it afterwards.

        Args:
            tables: A table code (``BMK0100``), a comma-separated string of
                codes, or an iterable of codes.
            series: Keep only these series codes (one, a comma-separated
                string or an iterable); all when ``None``.
            start: Keep observations on or after this date or period
                (``"2020"``, ``"2020-Q2"``, ``"2020-06"``, ``"2020-06-15"``).
            end: Keep observations up to this date or period; a period covers
                all of it (``"2024"`` keeps all of 2024).
            wide: When ``True``, pivot to ``date`` plus one column per series
                code.
            as_polars: When ``True``, return a :class:`polars.DataFrame`
                (requires the ``polars`` extra).

        Returns:
            The tidy long shape: ``date`` (``datetime64[ns]``, the first day of
            the month, quarter, half-year or year; the day for daily series;
            the bank's own date, the period's last day, for fortnightly ones),
            ``table``, ``series_code``, ``description``, ``value``
            (``float64``) and ``unit`` (the series' unit, with the scale when
            it is a multiplier, as "Euros (Millions)"), sorted by table, series
            code and date. Dates on which a series has no value are left out.
            With ``wide=True``, one column per series code.

        Raises:
            NotFoundError: If the service refuses a table code.
            ValueError: If a table is not a time-series table, if the table
                lists every code of ``series`` as something else (one such code
                next to others is named in a logged warning), if ``start`` lies
                after ``end``, or if a bound cannot be parsed.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by download_bytes and the helpers
        wanted = _normalise_codes(tables, "table")
        keep = _normalise_codes(series, "series") if series is not None else None
        bounds = _bounds(start, end)
        frames = [
            self.export(table, content="ALL").observations(
                decimal_comma=self.lang == "it", series=keep
            )
            for table in wanted
        ]
        frame = _combine(frames)
        frame = _filter_dates(frame, bounds)
        _log.info("Fetched %d observations from %d table(s)", len(frame), len(wanted))
        return self._shape(frame, wide=wide, as_polars=as_polars)

    @overload
    def get_publication(
        self,
        publication: str,
        *,
        series: str | Iterable[str] | None = ...,
        start: str | None = ...,
        end: str | None = ...,
        wide: bool = ...,
        as_polars: Literal[False] = ...,
    ) -> pd.DataFrame: ...

    @overload
    def get_publication(
        self,
        publication: str,
        *,
        series: str | Iterable[str] | None = ...,
        start: str | None = ...,
        end: str | None = ...,
        wide: bool = ...,
        as_polars: Literal[True],
    ) -> pl.DataFrame: ...

    def get_publication(
        self,
        publication: str,
        *,
        series: str | Iterable[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
        as_polars: bool = False,
    ) -> pd.DataFrame | pl.DataFrame:
        """
        This method fetches every time-series table of a publication as a tidy DataFrame.

        One ``ALL`` request for the whole publication (see
        :data:`PUBLICATIONS`). A series that appears in several of its tables
        appears once per table. Tables that are not time series (``BAM`` has
        two, and all tables of ``STASDP``, ``STACORIS`` and ``EXSTA`` are of that
        kind) are left out, and a logged warning names them; read them with
        :meth:`read_tables`.

        Args:
            publication: A publication code (``FPI``).
            series: Keep only these series codes; all when ``None``.
            start: Lower date or period bound (see :meth:`get_observations`).
            end: Upper date or period bound (see :meth:`get_observations`).
            wide: When ``True``, pivot to ``date`` plus one column per series
                code (a series in several tables keeps its first value).
            as_polars: When ``True``, return a :class:`polars.DataFrame`.

        Returns:
            The tidy shape of :meth:`get_observations`.

        Raises:
            NotFoundError: If the service refuses the publication code.
            ValueError: If none of the tables is a time-series table, if the
                publication lists every code of ``series`` as something else
                (one such code next to others is named in a logged warning), if
                ``start`` lies after ``end``, or if a bound cannot be parsed.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by download_bytes and the helpers
        keep = _normalise_codes(series, "series") if series is not None else None
        bounds = _bounds(start, end)
        export = self.export(publication, content="ALL", object_type="PUBLICATION")
        others = _other_tables(export.data)
        # With no time-series table at all, observations() raises.
        if others and len(others) < len(export.data):
            _log.warning(
                "Left out %d table(s) of %s that are not time series: %s; "
                "read them with read_tables()",
                len(others),
                export.object_id,
                ", ".join(others),
            )
            kept = {t: text for t, text in export.data.items() if t not in others}
            export = replace(export, data=kept)
        frame = export.observations(decimal_comma=self.lang == "it", series=keep)
        frame = _filter_dates(frame, bounds)
        _log.info(
            "Fetched %d observations from %d table(s) of %s",
            len(frame),
            len(export.data),
            export.object_id,
        )
        return self._shape(frame, wide=wide, as_polars=as_polars)

    @staticmethod
    def _shape(
        frame: pd.DataFrame, *, wide: bool, as_polars: bool
    ) -> pd.DataFrame | pl.DataFrame:
        """
        This method pivots and converts a tidy frame as asked.

        Args:
            frame: A tidy frame.
            wide: Pivot to one column per series code.
            as_polars: Convert to polars.

        Returns:
            The frame in the asked shape.
        """
        if wide:
            frame = _to_wide(frame)
        return _to_polars(frame, "bancaditalia-client") if as_polars else frame

    def to_csv(
        self,
        path: str | Path,
        tables: str | Iterable[str],
        *,
        series: str | Iterable[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> int:
        """
        This method fetches observations and writes them to a CSV file.

        Args:
            path: Destination CSV path.
            tables: Table codes (see :meth:`get_observations`).
            series: Series codes to keep; all when ``None``.
            start: Lower date bound (see :meth:`get_observations`).
            end: Upper date bound (see :meth:`get_observations`).
            wide: Write one column per series code.

        Returns:
            The number of rows written.
        """
        frame = self.get_observations(
            tables, series=series, start=start, end=end, wide=wide
        )
        write_frame(frame, path, "csv")
        _log.info("Wrote %d rows to %s", len(frame), path)
        return len(frame)

    def to_excel(
        self,
        path: str | Path,
        tables: str | Iterable[str],
        *,
        series: str | Iterable[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> int:
        """
        This method fetches observations and writes them to an Excel workbook (sheet ``data``).

        Args:
            path: Destination ``.xlsx`` path.
            tables: Table codes (see :meth:`get_observations`).
            series: Series codes to keep; all when ``None``.
            start: Lower date bound (see :meth:`get_observations`).
            end: Upper date bound (see :meth:`get_observations`).
            wide: Write one column per series code.

        Returns:
            The number of rows written.
        """
        frame = self.get_observations(
            tables, series=series, start=start, end=end, wide=wide
        )
        write_frame(frame, path, "excel")
        _log.info("Wrote %d rows to %s", len(frame), path)
        return len(frame)

    def to_parquet(
        self,
        path: str | Path,
        tables: str | Iterable[str],
        *,
        series: str | Iterable[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> Path:
        """
        This method fetches observations and writes them to a Parquet file.

        Args:
            path: Destination ``.parquet`` path.
            tables: Table codes (see :meth:`get_observations`).
            series: Series codes to keep; all when ``None``.
            start: Lower date bound (see :meth:`get_observations`).
            end: Upper date bound (see :meth:`get_observations`).
            wide: Write one column per series code.

        Returns:
            The path that was written.
        """
        frame = self.get_observations(
            tables, series=series, start=start, end=end, wide=wide
        )
        written = write_frame(frame, path, "parquet")
        _log.info("Wrote %d rows to %s", len(frame), written)
        return written

    # -- incremental -------------------------------------------------------

    def new_observations(
        self,
        existing: pd.DataFrame | str | Path | None,
        tables: str | Iterable[str] | None = None,
    ) -> pd.DataFrame:
        """
        This method returns only the observations newer than what ``existing`` holds.

        For each table and series the latest stored ``date`` is the cutoff and
        only strictly later rows are returned; series absent from ``existing``
        come in full. Unlike :meth:`update_csv`, revised older values are not
        looked for.

        Args:
            existing: A tidy DataFrame, a CSV written by this library, or
                ``None`` for a first run.
            tables: Tables to refresh; inferred from ``existing`` when ``None``.

        Returns:
            Only the new rows, in the tidy shape.
        """
        existing_df = _load_existing(existing)
        fresh = self.get_observations(_tables_for(existing_df, tables))
        if fresh.empty or existing_df.empty:
            return fresh
        keys = ["table", "series_code"]
        last = existing_df.groupby(keys)["date"].max().rename("_last").reset_index()
        merged = fresh.merge(last, on=keys, how="left")
        newer = merged["_last"].isna() | (merged["date"] > merged["_last"])
        return tidy_frame(
            merged[newer.to_numpy()].drop(columns="_last").reset_index(drop=True),
            TIDY_DIMS,
        )

    def update_csv(
        self, path: str | Path, tables: str | Iterable[str] | None = None
    ) -> pd.DataFrame:
        """
        This method incrementally updates a tidy CSV file in place.

        On the first run (file missing) the tables are written in full. Later
        runs fetch the tables again (the service always sends the full
        history) and compare every row with the file: new dates are appended,
        and revised values, units or descriptions overwrite the stored ones,
        whatever their date. Tables not yet in the file are added. The file is
        left untouched when nothing is new or revised. The update is wrapkit's
        ``update_frame``: the file is sorted by table, series, description and
        date, and has the same bytes on every run. A stored file with columns other
        than the tidy ones raises ``wrapkit.incremental.SchemaChangeError``.

        Args:
            path: The CSV file to create or update.
            tables: Tables to refresh; required on the first run, otherwise
                inferred from the file's ``table`` column.

        Returns:
            The rows newly added or revised (empty when the file was current).
        """
        csv_path = Path(path)
        fresh = self.get_observations(_tables_for(_load_existing(csv_path), tables))
        result = update_frame(
            csv_path,
            fresh,
            ["table", "series_code", "date"],
            [*TIDY_DIMS, "date"],
            value_cols=["value", "unit", "description"],
            number_cols=["value"],
        )
        if result.created:
            _log.info("Created %s with %d rows", csv_path, result.rows)
        elif not result.written:
            _log.info("%s is already up to date", csv_path)
        else:
            _log.info(
                "Added or revised %d observations in %s (%d rows total)",
                len(result.changes),
                csv_path,
                result.rows,
            )
        return result.changes


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _normalise(object_id: str, content: str, object_type: str) -> tuple[str, str, str]:
    """
    This function validates and upper-cases the parts of an export URL.

    The service is case-sensitive; codes, content and object types are upper
    case.

    Args:
        object_id: A table or publication code.
        content: A content type.
        object_type: An object type.

    Returns:
        The code, object type and content type, upper-cased.

    Raises:
        ValueError: If a part is empty or not one the service knows.
    """
    code = str(object_id).strip().upper()
    if not _CODE.match(code):
        msg = (
            "A table or publication code holds only letters, digits and "
            f"underscores, got {object_id!r}."
        )
        raise ValueError(msg)
    kind = str(object_type).strip().upper()
    if kind not in OBJECT_TYPES:
        msg = f"object_type must be one of {', '.join(OBJECT_TYPES)}, got {object_type!r}."
        raise ValueError(msg)
    what = str(content).strip().upper()
    if what not in CONTENTS:
        msg = f"content must be one of {', '.join(CONTENTS)}, got {content!r}."
        raise ValueError(msg)
    return code, kind, what


def _normalise_codes(codes: str | Iterable[str], what: str) -> list[str]:
    """
    This function turns a codes argument into a list of distinct codes.

    Args:
        codes: One code, a comma-separated string, or an iterable of codes.
        what: ``"table"`` or ``"series"``, for the error message.

    Returns:
        The codes, stripped, without duplicates, in their first order. Table
        codes are upper-cased; series codes are kept as given.

    Raises:
        ValueError: If no code is given.
    """
    raw = codes.split(",") if isinstance(codes, str) else [str(c) for c in codes]
    stripped = (c.strip() for c in raw if c.strip())
    if what == "table":
        stripped = (c.upper() for c in stripped)
    wanted = list(dict.fromkeys(stripped))
    if not wanted:
        msg = f"Give at least one Banca d'Italia {what} code."
        raise ValueError(msg)
    return wanted


def _bounds(
    start: str | None, end: str | None
) -> tuple[pd.Timestamp | None, tuple[pd.Timestamp, bool] | None]:
    """
    This function parses the ``start`` and ``end`` bounds, and refuses a start after the end.

    Exchanged bounds would leave no rows, and a file writer would put that in
    the place of an earlier file.

    Args:
        start: Lower bound text, or ``None``.
        end: Upper bound text, or ``None``.

    Returns:
        The first instant of ``start``, and the upper bound with whether it is
        inclusive: a period (year, quarter, month) ends at the exclusive start
        of the next one; a full date is inclusive.

    Raises:
        ValueError: If ``start`` lies after the period that ``end`` names, or a
            bound is a number with decimals or cannot be parsed.
    """
    for name, given in (("start", start), ("end", end)):
        if isinstance(given, float):
            msg = (
                f"{name}={given} is a number with decimals, in which month 10 "
                "looks like month 1; give it as text, such as '2025' or '2025-10'."
            )
            raise ValueError(msg)  # ruff: ignore[type-check-without-type-error] - an invalid argument is a ValueError here
    low = period_start(str(start)) if start is not None else None
    high: tuple[pd.Timestamp, bool] | None = None
    if end is not None:
        label = str(end)
        bound = period_end(label)
        high = (bound, bound == period_start(label))
        if low is not None and (low > bound or (low == bound and not high[1])):
            msg = f"start ({start}) is after end ({end})."
            raise ValueError(msg)
    return low, high


def _filter_dates(
    frame: pd.DataFrame,
    bounds: tuple[pd.Timestamp | None, tuple[pd.Timestamp, bool] | None],
) -> pd.DataFrame:
    """
    This function keeps the rows of a tidy frame between the bounds.

    Args:
        frame: A tidy frame.
        bounds: As :func:`_bounds` returns.

    Returns:
        The rows within the bounds (the frame itself when there are none).
    """
    low, high = bounds
    if frame.empty or (low is None and high is None):
        return frame
    mask = pd.Series(data=True, index=frame.index)
    if low is not None:
        mask &= frame["date"] >= low
    if high is not None:
        bound, inclusive = high
        mask &= frame["date"] <= bound if inclusive else frame["date"] < bound
    return frame[mask].reset_index(drop=True)


def _combine(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """
    This function concatenates tidy frames into one.

    Args:
        frames: Tidy frames, one per table.

    Returns:
        One tidy frame (an empty one when every frame is empty).
    """
    parts = [f for f in frames if not f.empty]
    if not parts:
        return empty_tidy(TIDY_DIMS)
    return tidy_frame(pd.concat(parts, ignore_index=True), TIDY_DIMS)


def _to_wide(frame: pd.DataFrame) -> pd.DataFrame:
    """
    This function pivots a tidy frame to ``date`` plus one column per series code.

    Args:
        frame: A tidy frame.

    Returns:
        The wide frame, sorted by date.
    """
    if frame.empty:
        return pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]")})
    wide = frame.pivot_table(
        index="date",
        columns="series_code",
        values="value",
        aggfunc="first",
        dropna=False,
    )
    wide.columns = [str(c) for c in wide.columns]
    return wide.reset_index()


def _load_existing(existing: pd.DataFrame | str | Path | None) -> pd.DataFrame:
    """
    This function reads the ``existing`` argument into a tidy frame.

    Args:
        existing: A tidy DataFrame, a CSV path, or ``None``.

    Returns:
        The stored rows in the tidy shape; an empty tidy frame for ``None``
        and for a missing or empty (zero-byte) file.

    Raises:
        ValueError: If a non-empty input lacks a tidy column.
    """
    like = empty_tidy(TIDY_DIMS)
    if existing is None:
        return like
    frame = read_existing(existing, like, value_cols=["value"])
    if frame.empty:
        return like
    missing = {"date", *TIDY_DIMS, "value"} - set(frame.columns)
    if missing:
        msg = f"existing data is missing required column(s): {sorted(missing)}"
        raise ValueError(msg)
    return tidy_frame(frame, TIDY_DIMS)


def _tables_for(
    existing_df: pd.DataFrame, tables: str | Iterable[str] | None
) -> list[str]:
    """
    This function returns the tables to refresh: the given ones, else those stored.

    Args:
        existing_df: The stored rows.
        tables: Table codes, or ``None``.

    Returns:
        The table codes.

    Raises:
        ValueError: If no table can be determined.
    """
    if tables is not None:
        return _normalise_codes(tables, "table")
    if not existing_df.empty:
        return [str(t) for t in existing_df["table"].dropna().unique()]
    msg = "Provide table codes when there is no existing data to update."
    raise ValueError(msg)
