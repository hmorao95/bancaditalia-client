"""This module tests :class:`bancaditalia.BdIClient` against recorded answers."""

from __future__ import annotations  # For postponed evaluation of annotations

import logging  # For the log level caplog captures
import math  # For checking a value is not NaN

import pandas as pd  # For the expected timestamps
import polars as pl  # For checking the polars frames
import pytest  # For parameters, approximations and raised errors
import requests  # For sessions and connection errors
import responses  # For mocking the service
from wrapkit.http import RateLimitError  # For the rate-limit error

from bancaditalia import (
    PUBLICATIONS,  # For the publication codes
    RATE_LIMIT,  # For the request rate limit
    BdIClient,  # For the client under test
    BdIHTTPError,  # For the HTTP error
    BlockedError,  # For the firewall error
    NotFoundError,  # For the refused-code error
)
from tests.conftest import (
    BLOCKED_PAGE,  # For the firewall's rejection page
    BMK,  # For the benchmark table code
    BTP10,  # For the ten-year BTP series
    CTZ,  # For the CTZ series
    DEBT,  # For the public-debt series
    FPI,  # For the public-finance publication
    add_route,  # For registering a recorded answer
    make_zip,  # For building an archive in memory
    url,  # For the export URL of a code
)

TIDY_COLUMNS = ["date", "table", "series_code", "description", "value", "unit"]


# -- configuration -----------------------------------------------------------


def test_rejects_unknown_language():
    """This function checks that only English and Italian are offered."""
    with pytest.raises(ValueError, match="lang must be one of en, it"):
        BdIClient(lang="fr")


def test_language_is_case_insensitive():
    """This function checks that ``IT`` is read as ``it`` and goes out upper-cased in the URL."""
    with BdIClient(lang=" IT ") as client:
        assert client.lang == "it"
        assert "/IT/CSV/" in client.url(BMK)


def test_rate_limit_is_published_and_enforced():
    """This function checks that the default is one request every five seconds; faster is refused."""
    assert RATE_LIMIT.interval == pytest.approx(5.0)
    assert "no published limit" in RATE_LIMIT.source
    with pytest.raises(RateLimitError):
        BdIClient(requests_per_second=1)
    BdIClient(requests_per_second=0.1).close()


def test_url_building_and_validation(client):
    """This function checks that codes, content and object types are upper-cased and checked."""
    assert client.url(" bmk0100 ") == url(BMK)
    assert client.url("fpi", content="data", object_type="publication") == url(
        FPI, "DATA", "PUBLICATION"
    )
    with pytest.raises(ValueError, match="letters, digits and underscores"):
        client.url("BMK/0100")
    with pytest.raises(ValueError, match="object_type must be one of"):
        client.url(BMK, object_type="TABLE")
    with pytest.raises(ValueError, match="content must be one of"):
        client.url(BMK, content="CSV")


def test_session_ownership():
    """This function checks that a caller's session is left open; the client's own one is closed."""
    session = requests.Session()
    with BdIClient(session=session) as client:
        assert client._session is session
    assert not client._owns_session


def test_repr_shows_language_and_timeout():
    """This function checks that ``repr`` names the language and the timeout."""
    with BdIClient(lang="it", timeout=30) as client:
        assert repr(client) == "BdIClient(lang='it', timeout=30)"


def test_throttle_is_shared_by_host_and_port():
    """This function checks that clients of one host share a budget; the port is part of the host."""
    with BdIClient() as client:
        assert client._throttle_key() == "a2a.bancaditalia.it"
    with BdIClient(base_url="https://localhost:8443/export/") as local:
        assert local.base_url == "https://localhost:8443/export"
        assert local._throttle_key() == "localhost:8443"


@responses.activate
def test_own_user_agent_wins_over_a_sessions(caplog):
    """This function checks that the client's User-Agent replaces a session's; the path is logged."""
    add_route(BMK, "bmk0100_all_en.zip")
    session = requests.Session()
    session.headers["User-Agent"] = "custom/1.0"
    with (
        BdIClient(session=session) as client,
        caplog.at_level(logging.DEBUG, logger="bancaditalia"),
    ):
        client.download_bytes(BMK)
    agent = responses.calls[0].request.headers["User-Agent"]
    assert agent.startswith("Mozilla/5.0 (compatible; bancaditalia-client/")
    assert "GET EN/CSV/ALL/CUBE/BANKITALIA/DIFF/BMK0100" in caplog.messages


@responses.activate
def test_connection_error_keeps_its_type(client):
    """This function checks that a dropped connection, once retries are spent, keeps its requests type."""
    for _ in range(5):
        responses.add(responses.GET, url(BMK), body=requests.ConnectionError("down"))
    with pytest.raises(requests.ConnectionError, match="down"):
        client.download_bytes(BMK)
    assert len(responses.calls) == 5


def test_publications_constant():
    """This function checks that the manual's publication codes are all listed."""
    assert {"BAM", "MFN", "FPI", "BOP", "EXSTA"} <= set(PUBLICATIONS)
    assert len(PUBLICATIONS) == 17


# -- observations ------------------------------------------------------------


@responses.activate
def test_get_observations_tidy(client, sleeps):
    """This function checks that a table's ALL export becomes the tidy shape, dated by period start."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations("bmk0100")

    assert frame.columns.tolist() == TIDY_COLUMNS
    assert str(frame["date"].dtype) == "datetime64[ns]"
    assert frame["value"].dtype == "float64"
    btp = frame[frame["series_code"] == BTP10].reset_index(drop=True)
    assert btp["date"].iloc[0] == pd.Timestamp("2025-01-01")
    assert btp["date"].iloc[-1] == pd.Timestamp("2026-10-01")
    assert btp["value"].iloc[-1] == pytest.approx(1.1)
    assert btp["description"].iloc[0] == "Gross yield of benchmark 10-year BTP"
    assert btp["unit"].iloc[0] == "Pure numbers"
    assert set(frame["table"]) == {BMK}
    # The CTZ benchmark has no value since 2025: its empty cells are left out.
    assert CTZ not in set(frame["series_code"])
    assert len(frame) == 5 * 22
    # The request carries the wrappers' User-Agent; the first one never waits.
    agent = responses.calls[0].request.headers["User-Agent"]
    assert agent.startswith("Mozilla/5.0 (compatible; bancaditalia-client/")
    assert sleeps == []


@responses.activate
def test_get_observations_italian_decimal_comma():
    """This function checks that Italian exports write a decimal comma; values and texts are Italian."""
    add_route(BMK, "bmk0100_all_it.zip", lang="IT")
    with BdIClient(lang="it") as client:
        frame = client.get_observations(BMK, series=BTP10)
    assert frame["value"].iloc[-1] == pytest.approx(1.1)
    assert frame["description"].iloc[0] == "Rendimento lordo BTP decennale benchmark"
    assert frame["unit"].iloc[0] == "Numero puro"


@responses.activate
def test_series_filter_bounds_and_wide(client):
    """This function checks that ``series``, ``start``/``end`` and ``wide`` shape the result."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations(
        BMK,
        series=f"{BTP10}, MFN_BMK.M.020.922.0.EUR.230",
        start="2026-Q1",
        end="2026-03",
        wide=True,
    )
    assert frame.columns.tolist() == ["date", BTP10, "MFN_BMK.M.020.922.0.EUR.230"]
    assert frame["date"].tolist() == [
        pd.Timestamp("2026-01-01"),
        pd.Timestamp("2026-02-01"),
        pd.Timestamp("2026-03-01"),
    ]


@responses.activate
def test_inclusive_full_date_end(client):
    """This function checks that a full-date ``end`` is inclusive."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations(BMK, series=[BTP10], end="2025-02-01")
    assert frame["date"].tolist() == [
        pd.Timestamp("2025-01-01"),
        pd.Timestamp("2025-02-01"),
    ]


@responses.activate
@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2026-09", "2025-01"),
        ("2026", "2025"),
        ("2025-03", "2025-02"),
        ("2025-Q2", "2025-Q1"),
        ("2025-02-02", "2025-02-01"),
        (2026, 2025),
    ],
)
def test_start_after_end_keeps_the_file(client, tmp_path, start, end):
    """This function checks that exchanged bounds raise before any request, and a file of that name stays as it was."""
    add_route(BMK, "bmk0100_all_en.zip")
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    message = rf"start \({start}\) is after end \({end}\)"
    for write, name in (
        (client.to_csv, "y.csv"),
        (client.to_excel, "y.xlsx"),
        (client.to_parquet, "y.parquet"),
    ):
        path = tmp_path / name
        path.write_bytes(b"an earlier extract")
        with pytest.raises(ValueError, match=message):
            write(path, BMK, start=start, end=end)
        assert path.read_bytes() == b"an earlier extract"
    with pytest.raises(ValueError, match=message):
        client.get_publication(FPI, start=start, end=end)
    assert len(responses.calls) == 0


@responses.activate
@pytest.mark.parametrize(
    ("start", "end", "months"),
    [
        ("2025-03", "2025-03", 1),
        ("2025-03-01", "2025-03-01", 1),
        ("2025-03", "2025", 10),
        ("2025", "2025-03", 3),
        ("2025", "2025", 12),
        ("2025-Q2", "2025-04", 1),
        # After the last month the bank has: no error, and no rows.
        ("2030", None, 0),
    ],
)
def test_bounds_that_overlap_are_valid(client, start, end, months):
    """This function checks that a start is compared with the end of the period that ``end`` names."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations(BMK, series=BTP10, start=start, end=end)
    assert len(frame) == months


@responses.activate
def test_a_number_with_decimals_is_not_a_bound(client):
    """This function checks that 2025.10, the number 2025.1, is refused: it may be January or October."""
    add_route(BMK, "bmk0100_all_en.zip")
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    with pytest.raises(ValueError, match=r"start=2025\.1 is a number.*'2025-10'"):
        client.get_observations(BMK, start=2025.10)
    with pytest.raises(ValueError, match=r"end=2025\.1 is a number.*'2025-10'"):
        client.get_publication(FPI, end=2025.10)


@responses.activate
def test_empty_selection(client):
    """This function checks that no matching series gives an empty tidy frame, and an empty wide one."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations(BMK, series="NOPE")
    assert frame.empty
    assert frame.columns.tolist() == TIDY_COLUMNS
    add_route(BMK, "bmk0100_all_en.zip")
    wide = client.get_observations(BMK, series="NOPE", wide=True)
    assert wide.columns.tolist() == ["date"]


@responses.activate
def test_as_polars(client):
    """This function checks that ``as_polars=True`` returns a polars frame."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations(BMK, as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.columns == TIDY_COLUMNS


@responses.activate
def test_several_tables_wait_on_the_throttle(client, sleeps):
    """This function checks one request per table, five seconds apart; duplicates asked once."""
    add_route(BMK, "bmk0100_all_en.zip")
    add_route(
        "TCCE0400",
        make_zip(
            {
                "TCCE0400_DATA.csv": '"DATA_OSS";"FPI_FP.A.X"\n"2025/12/31";"1.5"\n',
            }
        ),
    )
    frame = client.get_observations([BMK, "tcce0400", BMK])
    assert len(responses.calls) == 2
    assert sleeps
    assert sleeps[0] == pytest.approx(5.0, abs=0.5)
    extra = frame[frame["table"] == "TCCE0400"]
    assert extra["date"].tolist() == [pd.Timestamp("2025-01-01")]
    # No legend or structure: no description or unit.
    assert extra["description"].isna().all()
    assert extra["unit"].isna().all()


def test_no_table_code(client):
    """This function checks that an empty codes argument is refused before any request."""
    with pytest.raises(ValueError, match="at least one Banca d'Italia table code"):
        client.get_observations(" , ")


# -- publications ------------------------------------------------------------


@responses.activate
def test_get_publication(client):
    """This function checks that a publication's nested archives give one table per inner archive."""
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    frame = client.get_publication("fpi", start="2025")

    assert sorted(set(frame["table"])) == ["TCCE0325", "TCCE0400"]
    debt = frame[frame["series_code"] == DEBT].reset_index(drop=True)
    assert debt["date"].iloc[-1] == pd.Timestamp("2026-09-01")
    assert debt["value"].iloc[-1] == pytest.approx(1700000.0)
    assert debt["unit"].iloc[0] == "Euros (Millions)"
    assert debt["description"].iloc[0] == "General Government: gross debt"
    annual = frame[frame["table"] == "TCCE0400"]
    assert annual["date"].tolist()[:1] == [pd.Timestamp("2025-01-01")]
    assert annual["unit"].iloc[0] == "Percentage of gdp"


@responses.activate
def test_get_publication_series_wide_polars(client):
    """This function checks that the publication fetch takes the same shaping options."""
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    frame = client.get_publication(FPI, series=DEBT, wide=True, as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.columns == ["date", DEBT]
    assert frame.height == 12


def _mixed_publication(*, time_series: bool = True) -> bytes:
    """This function builds a made-up publication with a table that is not a time series."""
    tables: dict[str, str | bytes] = {
        "T2_EN.zip": make_zip({"x-MULTIDIM.csv": '"DATA_PROV";"TASSO"\n"A";"4.5"\n'})
    }
    if time_series:
        data = '"DATA_OSS";"S.M.1"\n"2026/10/31";"12.5"\n"2026/09/30";"11.5"\n'
        tables["T1_EN.zip"] = make_zip({"x-TIMESERIES.csv": data})
    return make_zip({"BAM_DATA.zip": make_zip(tables)})


@responses.activate
@pytest.mark.parametrize("series", [None, "S.M.1"])
def test_get_publication_leaves_other_tables_out(client, caplog, series):
    """This function checks that a table that is not a time series is skipped, with a warning."""
    add_route("BAM", _mixed_publication(), object_type="PUBLICATION")
    with caplog.at_level("WARNING", logger="bancaditalia"):
        frame = client.get_publication("BAM", series=series)
    assert frame["table"].tolist() == ["T1", "T1"]
    assert frame["value"].tolist() == [11.5, 12.5]
    assert "Left out 1 table(s) of BAM that are not time series: T2" in caplog.text


@responses.activate
def test_get_publication_without_time_series(client):
    """This function checks that a publication with no time-series table at all is an error."""
    body = _mixed_publication(time_series=False)
    add_route("BAM", body, object_type="PUBLICATION")
    with pytest.raises(ValueError, match="Table T2 is not a time-series table"):
        client.get_publication("BAM")


# The legend of a publication with a table of dimensions; the time series is S.M.1.
_CUBE_LEGEND = (
    '"Object Type";"Code";"Description"\n'
    '"Publication";"PAY";"Payments"\n'
    '"Multidimensional Cube";"T2_170";"Users"\n'
    '"Time series";"S.M.1";"A series"\n'
)

# Tables that start with DATA_OSS as a time-series table does, but go on with
# dimensions and values.
_CUBES = {
    "one value": '"DATA_OSS";"ENTE";"VALORE"\n"2020-12-31";"110";"5"\n',
    "two values": '"DATA_OSS";"ENTE";"ACCORDATO";"UTILIZZATO"\n"2020-12-31";"110";"5";"4"\n',
    "readable dates": '"DATA_OSS";"ENTE";"VALORE"\n"2020/12/31";"110";"5"\n',
}


def _publication_with_cube(cube: str, *, time_series: bool) -> bytes:
    """This function builds a made-up publication whose table T2 starts with DATA_OSS and holds dimensions."""
    tables: dict[str, str | bytes] = {"T2_EN.zip": make_zip({"x-CUBE.csv": cube})}
    if time_series:
        data = '"DATA_OSS";"S.M.1"\n"2026/10/31";"12.5"\n"2026/09/30";"11.5"\n'
        tables["T1_EN.zip"] = make_zip({"x-TIMESERIES.csv": data})
    return make_zip({"PAY_DATA.zip": make_zip(tables), "PAY_LEGEND.csv": _CUBE_LEGEND})


@responses.activate
@pytest.mark.parametrize("series", [None, "S.M.1", "NOPE"])
@pytest.mark.parametrize("cube", _CUBES.values(), ids=_CUBES.keys())
def test_cube_that_starts_with_the_date_raises(client, cube, series):
    """This function checks that a table of dimensions is refused by name, whatever ``series`` asks for."""
    body = _publication_with_cube(cube, time_series=False)
    add_route("PAY", body, object_type="PUBLICATION")
    add_route("T2", make_zip({"T2_DATA.csv": cube}))
    expected = r"Table T2 is not a time-series table .*read_tables\(\)"
    with pytest.raises(ValueError, match=expected):
        client.get_publication("PAY", series=series)
    with pytest.raises(ValueError, match=expected):
        client.get_observations("T2", series=series)


@responses.activate
@pytest.mark.parametrize("cube", _CUBES.values(), ids=_CUBES.keys())
def test_get_publication_leaves_out_a_cube_that_starts_with_the_date(
    client, caplog, cube
):
    """This function checks that such a table does not stop the publication's time series, or add to them."""
    body = _publication_with_cube(cube, time_series=True)
    add_route("PAY", body, object_type="PUBLICATION")
    with caplog.at_level("WARNING", logger="bancaditalia"):
        frame = client.get_publication("PAY")
    assert frame["series_code"].tolist() == ["S.M.1", "S.M.1"]
    assert frame["value"].tolist() == [11.5, 12.5]
    assert "Left out 1 table(s) of PAY that are not time series: T2" in caplog.text


@responses.activate
@pytest.mark.parametrize("series", ["T2_170", ["PAY", "T2_170"]])
def test_listed_code_that_is_not_a_time_series_raises(client, series):
    """This function checks that asking only for codes of the legend that have no time series is an error, not an empty frame."""
    cube = _CUBES["one value"]
    legend = {"T2_LEGEND.csv": _CUBE_LEGEND}
    for time_series in (True, False):
        body = _publication_with_cube(cube, time_series=time_series)
        add_route("PAY", body, object_type="PUBLICATION")
    add_route("T2", make_zip({"T2_DATA.csv": cube, **legend}))
    for call in (
        lambda: client.get_publication("PAY", series=series),
        lambda: client.get_publication("PAY", series=series),
        lambda: client.get_observations("T2", series=series),
    ):
        with pytest.raises(ValueError, match=r"T2_170.*read_tables\(\)"):
            call()


@responses.activate
@pytest.mark.parametrize(
    ("series", "named"),
    [
        (["S.M.1", "T2_170"], "T2_170 (Multidimensional Cube);"),
        # Every code that list_series() returns.
        (
            ["PAY", "T2_170", "S.M.1"],
            "PAY (Publication), T2_170 (Multidimensional Cube);",
        ),
    ],
)
def test_other_codes_next_to_a_time_series_are_named(client, caplog, series, named):
    """This function checks that a code without a time series does not stop the others: a warning names it."""
    body = _publication_with_cube(_CUBES["one value"], time_series=True)
    add_route("PAY", body, object_type="PUBLICATION")
    data = '"DATA_OSS";"S.M.1"\n"2026/10/31";"12.5"\n"2026/09/30";"11.5"\n'
    legend = {"T1_LEGEND.csv": _CUBE_LEGEND}
    add_route("T1", make_zip({"T1_DATA.csv": data, **legend}))
    for call, asked in (
        (client.get_publication, "PAY"),
        (client.get_observations, "T1"),
    ):
        caplog.clear()
        with caplog.at_level("WARNING", logger="bancaditalia"):
            frame = call(asked, series=series)
        assert frame["value"].tolist() == [11.5, 12.5]
        assert (
            f"{asked} does not list these codes as time series: {named}" in caplog.text
        )


@responses.activate
def test_message_names_ten_codes_at_most(client):
    """This function checks that a long legend asked for as a whole does not give a page of codes."""
    codes = [f"T{number}" for number in range(100, 112)]
    legend = '"Object Type";"Code";"Description"\n' + "".join(
        f'"Multidimensional Cube";"{code}";""\n' for code in codes
    )
    data = '"DATA_OSS";"S.M.1"\n"2026/10/31";"12.5"\n'
    add_route("T1", make_zip({"T1_DATA.csv": data, "T1_LEGEND.csv": legend}))
    expected = r"T100 \(Multidimensional Cube\), .*, T109 \(\S+ Cube\) and 2 more;"
    with pytest.raises(ValueError, match=expected):
        client.get_observations("T1", series=codes)


@responses.activate
def test_get_publication_without_other_tables_is_quiet(client, caplog):
    """This function checks that nothing is logged when every table is a time series."""
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    with caplog.at_level("WARNING", logger="bancaditalia"):
        client.get_publication(FPI)
    assert not caplog.records


# -- metadata ----------------------------------------------------------------


@responses.activate
def test_list_series(client):
    """This function checks that the legend lists the publication, key family and series."""
    add_route(BMK, "bmk0100_legend_en.zip", content="LEGEND")
    frame = client.list_series(BMK)
    assert frame.columns.tolist() == ["object_type", "code", "description"]
    assert frame["object_type"].tolist()[:3] == [
        "Publication",
        "Key Family",
        "Time series",
    ]
    assert len(frame) == 8  # the general definitions are left out
    assert frame.loc[frame["code"] == BTP10, "description"].item() == (
        "Gross yield of benchmark 10-year BTP"
    )


@responses.activate
def test_list_series_of_publication(client):
    """This function checks that a publication's legend is one request too."""
    add_route(FPI, "fpi_legend_en.zip", content="LEGEND", object_type="PUBLICATION")
    frame = client.list_series(FPI, object_type="PUBLICATION")
    assert frame["code"].iloc[0] == "FPI"
    assert (frame["object_type"] == "Time series").sum() > 100


@responses.activate
def test_structure_and_domains(client):
    """This function checks that structure rows name each series' variables; domains describe codes."""
    add_route(BMK, "bmk0100_structure_en.zip", content="STRUCTURE")
    add_route(BMK, "bmk0100_domain_en.zip", content="DOMAIN")
    structure = client.get_structure(BMK)
    domains = client.get_domains(BMK)
    assert structure.columns.tolist() == [
        "series_code",
        "variable",
        "description",
        "type",
        "domain",
        "value",
    ]
    row = structure[
        (structure["series_code"] == BTP10) & (structure["variable"] == "DURORI")
    ]
    assert row["value"].item() == "210"
    assert len(structure) == 6 * 15
    named = domains[(domains["domain"] == "DURATA") & (domains["element"] == "210")]
    assert named["description"].item() == "10 years"


@responses.activate
def test_read_tables(client):
    """This function checks that the data files come back as they are, cells as text."""
    add_route(BMK, "bmk0100_data_en.zip", content="DATA")
    tables = client.read_tables(BMK)
    assert list(tables) == [BMK]
    table = tables[BMK]
    assert table.columns[0] == "DATA_OSS"
    assert table["DATA_OSS"].iloc[0] == "2026/10/31"
    assert not table[CTZ].iloc[0]


@responses.activate
def test_download(client, tmp_path):
    """This function checks that the archive is saved unchanged, folders created."""
    add_route(BMK, "bmk0100_data_en.zip", content="DATA")
    path = client.download(tmp_path / "sub" / "bmk.zip", BMK, content="data")
    assert path.read_bytes().startswith(b"PK\x03\x04")
    assert path.stat().st_size == 408


# -- errors ------------------------------------------------------------------


@responses.activate
def test_unknown_code(client):
    """This function checks that an unknown code gets the HTML error page with HTTP 400."""
    add_route(
        "NOPE9999",
        "error_400.html",
        content="DATA",
        status=400,
        content_type="text/html",
    )
    with pytest.raises(NotFoundError) as info:
        client.read_tables("nope9999")
    assert info.value.object_id == "NOPE9999"
    assert info.value.object_type == "CUBE"
    assert info.value.status_code == 400
    assert "no Banca d'Italia table with the code 'NOPE9999'" in str(info.value)


@responses.activate
def test_unknown_publication(client):
    """This function checks that the message names a publication when one was asked for."""
    add_route(
        "NOPE",
        "error_400.html",
        object_type="PUBLICATION",
        status=400,
        content_type="text/html",
    )
    with pytest.raises(NotFoundError, match="no Banca d'Italia publication"):
        client.get_publication("NOPE")


@responses.activate
@pytest.mark.parametrize("status", [200, 403])
def test_firewall_rejection(client, status):
    """This function checks that the firewall's page raises BlockedError at once, with the support ID."""
    add_route(BMK, BLOCKED_PAGE, status=status, content_type="text/html")
    with pytest.raises(BlockedError) as info:
        client.get_observations(BMK)
    assert info.value.support_id == "1234567890123456789"
    assert "support ID 1234567890123456789" in str(info.value)
    assert len(responses.calls) == 1


@responses.activate
def test_firewall_rejection_without_support_id(client):
    """This function checks that a rejection page without a support ID still raises BlockedError."""
    add_route(BMK, b"<html>The requested URL was rejected.</html>", status=403)
    with pytest.raises(BlockedError) as info:
        client.get_observations(BMK)
    assert info.value.support_id is None


@responses.activate
def test_server_error_after_retries(client, sleeps):
    """This function checks that a persistent 5xx is retried, then raised as BdIHTTPError."""
    for _ in range(5):
        add_route(BMK, b"<html> Service   unavailable </html>", status=503)
    with pytest.raises(BdIHTTPError) as info:
        client.get_observations(BMK)
    assert info.value.status_code == 503
    assert info.value.detail == "<html> Service unavailable </html>"
    assert len(responses.calls) == 5


@responses.activate
def test_success_that_is_not_an_archive(client):
    """This function checks that a 200 answer that is not a ZIP archive is a ValueError."""
    add_route(BMK, b"<html>hello</html>", content_type="text/html")
    with pytest.raises(ValueError, match="text/html, not a ZIP archive"):
        client.get_observations(BMK)


@responses.activate
def test_table_that_is_not_a_time_series(client):
    """This function checks that a table without the DATA_OSS column cannot be tidied."""
    body = make_zip({"X1_DATA.csv": '"ENTE";"VALORE"\n"A";"1"\n'})
    add_route("X1", body)
    with pytest.raises(ValueError, match="not a time-series table"):
        client.get_observations("X1")
    add_route("X1", body, content="DATA")
    assert client.read_tables("X1")["X1"]["ENTE"].tolist() == ["A"]


@responses.activate
def test_files_written(client, tmp_path):
    """This function checks that to_csv, to_excel and to_parquet write the tidy frame."""
    for _ in range(3):
        add_route(BMK, "bmk0100_all_en.zip")
    rows = client.to_csv(tmp_path / "y.csv", BMK, series=BTP10)
    assert rows == 22
    assert (
        (tmp_path / "y.csv")
        .read_text("utf-8")
        .startswith("date,table,series_code,description,value,unit")
    )
    assert client.to_excel(tmp_path / "y.xlsx", BMK, wide=True) == 22
    written = client.to_parquet(tmp_path / "y.parquet", BMK, start="2026")
    back = pd.read_parquet(written)
    assert len(back) == 5 * 10
    assert not math.isnan(back["value"].iloc[0])
