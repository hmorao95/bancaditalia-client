"""Tests for :class:`bancaditalia.BdIClient` against recorded answers."""

from __future__ import annotations

import logging
import math

import pandas as pd
import polars as pl
import pytest
import requests
import responses
from wrapkit.http import RateLimitError

from bancaditalia import (
    PUBLICATIONS,
    RATE_LIMIT,
    BdIClient,
    BdIHTTPError,
    BlockedError,
    NotFoundError,
)
from tests.conftest import (
    BLOCKED_PAGE,
    BMK,
    BTP10,
    CTZ,
    DEBT,
    FPI,
    add_route,
    make_zip,
    url,
)

TIDY_COLUMNS = ["date", "table", "series_code", "description", "value", "unit"]


# -- configuration -----------------------------------------------------------


def test_rejects_unknown_language():
    """Only English and Italian are offered."""
    with pytest.raises(ValueError, match="lang must be one of en, it"):
        BdIClient(lang="fr")


def test_language_is_case_insensitive():
    """``IT`` is read as ``it`` and goes out upper-cased in the URL."""
    with BdIClient(lang=" IT ") as client:
        assert client.lang == "it"
        assert "/IT/CSV/" in client.url(BMK)


def test_rate_limit_is_published_and_enforced():
    """The default is one request every five seconds; faster is refused."""
    assert RATE_LIMIT.interval == pytest.approx(5.0)
    assert "no published limit" in RATE_LIMIT.source
    with pytest.raises(RateLimitError):
        BdIClient(requests_per_second=1)
    BdIClient(requests_per_second=0.1).close()


def test_url_building_and_validation(client):
    """Codes, content and object types are upper-cased and checked."""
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
    """A caller's session is left open; the client's own one is closed."""
    session = requests.Session()
    with BdIClient(session=session) as client:
        assert client._session is session
    assert not client._owns_session


def test_repr_shows_language_and_timeout():
    """``repr`` names the language and the timeout."""
    with BdIClient(lang="it", timeout=30) as client:
        assert repr(client) == "BdIClient(lang='it', timeout=30)"


def test_throttle_is_shared_by_host_and_port():
    """Clients of one host share a budget; the port is part of the host."""
    with BdIClient() as client:
        assert client._throttle_key() == "a2a.bancaditalia.it"
    with BdIClient(base_url="https://localhost:8443/export/") as local:
        assert local.base_url == "https://localhost:8443/export"
        assert local._throttle_key() == "localhost:8443"


@responses.activate
def test_own_user_agent_wins_over_a_sessions(caplog):
    """The client's User-Agent replaces a session's; the path is logged."""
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
    """A dropped connection, once retries are spent, keeps its requests type."""
    for _ in range(5):
        responses.add(responses.GET, url(BMK), body=requests.ConnectionError("down"))
    with pytest.raises(requests.ConnectionError, match="down"):
        client.download_bytes(BMK)
    assert len(responses.calls) == 5


def test_publications_constant():
    """The manual's publication codes are all listed."""
    assert {"BAM", "MFN", "FPI", "BOP", "EXSTA"} <= set(PUBLICATIONS)
    assert len(PUBLICATIONS) == 17


# -- observations ------------------------------------------------------------


@responses.activate
def test_get_observations_tidy(client, sleeps):
    """A table's ALL export becomes the tidy shape, dated by period start."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations("bmk0100")

    assert frame.columns.tolist() == TIDY_COLUMNS
    assert str(frame["date"].dtype) == "datetime64[ns]"
    assert frame["value"].dtype == "float64"
    btp = frame[frame["series_code"] == BTP10].reset_index(drop=True)
    assert btp["date"].iloc[0] == pd.Timestamp("2025-01-01")
    assert btp["date"].iloc[-1] == pd.Timestamp("2026-10-01")
    assert btp["value"].iloc[-1] == pytest.approx(4.67973)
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
    """Italian exports write a decimal comma; values and texts are Italian."""
    add_route(BMK, "bmk0100_all_it.zip", lang="IT")
    with BdIClient(lang="it") as client:
        frame = client.get_observations(BMK, series=BTP10)
    assert frame["value"].iloc[-1] == pytest.approx(4.67973)
    assert frame["description"].iloc[0] == "Rendimento lordo BTP decennale benchmark"
    assert frame["unit"].iloc[0] == "Numero puro"


@responses.activate
def test_series_filter_bounds_and_wide(client):
    """``series``, ``start``/``end`` and ``wide`` shape the result."""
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
    """A full-date ``end`` is inclusive."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations(BMK, series=[BTP10], end="2025-02-01")
    assert frame["date"].tolist() == [
        pd.Timestamp("2025-01-01"),
        pd.Timestamp("2025-02-01"),
    ]


@responses.activate
def test_empty_selection(client):
    """No matching series gives an empty tidy frame, and an empty wide one."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations(BMK, series="NOPE")
    assert frame.empty
    assert frame.columns.tolist() == TIDY_COLUMNS
    add_route(BMK, "bmk0100_all_en.zip")
    wide = client.get_observations(BMK, series="NOPE", wide=True)
    assert wide.columns.tolist() == ["date"]


@responses.activate
def test_as_polars(client):
    """``as_polars=True`` returns a polars frame."""
    add_route(BMK, "bmk0100_all_en.zip")
    frame = client.get_observations(BMK, as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.columns == TIDY_COLUMNS


@responses.activate
def test_several_tables_wait_on_the_throttle(client, sleeps):
    """One request per table, five seconds apart; duplicates asked once."""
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
    """An empty codes argument is refused before any request."""
    with pytest.raises(ValueError, match="at least one Banca d'Italia table code"):
        client.get_observations(" , ")


# -- publications ------------------------------------------------------------


@responses.activate
def test_get_publication(client):
    """A publication's nested archives give one table per inner archive."""
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    frame = client.get_publication("fpi", start="2025")

    assert sorted(set(frame["table"])) == ["TCCE0325", "TCCE0400"]
    debt = frame[frame["series_code"] == DEBT].reset_index(drop=True)
    assert debt["date"].iloc[-1] == pd.Timestamp("2026-09-01")
    assert debt["value"].iloc[-1] == pytest.approx(3211587.2)
    assert debt["unit"].iloc[0] == "Euros (Millions)"
    assert debt["description"].iloc[0] == "General Government: gross debt"
    annual = frame[frame["table"] == "TCCE0400"]
    assert annual["date"].tolist()[:1] == [pd.Timestamp("2025-01-01")]
    assert annual["unit"].iloc[0] == "Percentage of gdp"


@responses.activate
def test_get_publication_series_wide_polars(client):
    """The publication fetch takes the same shaping options."""
    add_route(FPI, "fpi_all_en.zip", object_type="PUBLICATION")
    frame = client.get_publication(FPI, series=DEBT, wide=True, as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.columns == ["date", DEBT]
    assert frame.height == 12


# -- metadata ----------------------------------------------------------------


@responses.activate
def test_list_series(client):
    """The legend lists the publication, key family and series."""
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
    """A publication's legend is one request too."""
    add_route(FPI, "fpi_legend_en.zip", content="LEGEND", object_type="PUBLICATION")
    frame = client.list_series(FPI, object_type="PUBLICATION")
    assert frame["code"].iloc[0] == "FPI"
    assert (frame["object_type"] == "Time series").sum() > 100


@responses.activate
def test_structure_and_domains(client):
    """Structure rows name each series' variables; domains describe codes."""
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
    """The data files come back as they are, cells as text."""
    add_route(BMK, "bmk0100_data_en.zip", content="DATA")
    tables = client.read_tables(BMK)
    assert list(tables) == [BMK]
    table = tables[BMK]
    assert table.columns[0] == "DATA_OSS"
    assert table["DATA_OSS"].iloc[0] == "2026/10/31"
    assert not table[CTZ].iloc[0]


@responses.activate
def test_download(client, tmp_path):
    """The archive is saved unchanged, folders created."""
    add_route(BMK, "bmk0100_data_en.zip", content="DATA")
    path = client.download(tmp_path / "sub" / "bmk.zip", BMK, content="data")
    assert path.read_bytes().startswith(b"PK\x03\x04")
    assert path.stat().st_size == 781


# -- errors ------------------------------------------------------------------


@responses.activate
def test_unknown_code(client):
    """An unknown code gets the HTML error page with HTTP 400."""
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
    """The message names a publication when one was asked for."""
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
    """The firewall's page raises BlockedError at once, with the support ID."""
    add_route(BMK, BLOCKED_PAGE, status=status, content_type="text/html")
    with pytest.raises(BlockedError) as info:
        client.get_observations(BMK)
    assert info.value.support_id == "1234567890123456789"
    assert "support ID 1234567890123456789" in str(info.value)
    assert len(responses.calls) == 1


@responses.activate
def test_firewall_rejection_without_support_id(client):
    """A rejection page without a support ID still raises BlockedError."""
    add_route(BMK, b"<html>The requested URL was rejected.</html>", status=403)
    with pytest.raises(BlockedError) as info:
        client.get_observations(BMK)
    assert info.value.support_id is None


@responses.activate
def test_server_error_after_retries(client, sleeps):
    """A persistent 5xx is retried, then raised as BdIHTTPError."""
    for _ in range(5):
        add_route(BMK, b"<html> Service   unavailable </html>", status=503)
    with pytest.raises(BdIHTTPError) as info:
        client.get_observations(BMK)
    assert info.value.status_code == 503
    assert info.value.detail == "<html> Service unavailable </html>"
    assert len(responses.calls) == 5


@responses.activate
def test_success_that_is_not_an_archive(client):
    """A 200 answer that is not a ZIP archive is a ValueError."""
    add_route(BMK, b"<html>hello</html>", content_type="text/html")
    with pytest.raises(ValueError, match="text/html, not a ZIP archive"):
        client.get_observations(BMK)


@responses.activate
def test_table_that_is_not_a_time_series(client):
    """A table without the DATA_OSS column cannot be tidied."""
    body = make_zip({"X1_DATA.csv": '"ENTE";"VALORE"\n"A";"1"\n'})
    add_route("X1", body)
    with pytest.raises(ValueError, match="not a time-series table"):
        client.get_observations("X1")
    add_route("X1", body, content="DATA")
    assert client.read_tables("X1")["X1"]["ENTE"].tolist() == ["A"]


@responses.activate
def test_files_written(client, tmp_path):
    """to_csv, to_excel and to_parquet write the tidy frame."""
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
