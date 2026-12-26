"""This module tests the incremental helpers: ``update_csv`` and ``new_observations``."""

from __future__ import annotations  # For postponed evaluation of annotations

import pandas as pd  # For reading the updated CSV
import pytest  # For approximations and raised errors
import responses  # For mocking the service
from wrapkit.incremental import SchemaChangeError  # For the column-change error

from tests.conftest import (
    BMK,  # For the benchmark table code
    BTP10,  # For the ten-year BTP series
    add_route,  # For registering a recorded answer
)


@responses.activate
def test_update_csv_first_run_then_current(client, tmp_path):
    """This function checks that the first run writes everything; a second finds nothing new."""
    add_route(BMK, "bmk0100_all_en.zip")
    path = tmp_path / "yields.csv"
    created = client.update_csv(path, BMK)
    assert len(created) == 110
    stamp = path.stat().st_mtime_ns

    unchanged = client.update_csv(path)
    assert unchanged.empty
    assert path.stat().st_mtime_ns == stamp
    assert [c.request.url for c in responses.calls] == [
        responses.calls[0].request.url
    ] * 2


@responses.activate
def test_update_csv_picks_up_revisions_and_new_dates(client, tmp_path):
    """This function checks that a revised old value and a missing recent date are both written."""
    add_route(BMK, "bmk0100_all_en.zip")
    path = tmp_path / "yields.csv"
    client.update_csv(path, BMK)
    stored = pd.read_csv(path)
    # Pretend the file had an outdated value in 2025 and lacked October 2026.
    old = (stored["series_code"] == BTP10) & (stored["date"] == "2025-01-01")
    stored.loc[old, "value"] = 9.99
    stored = stored[
        ~((stored["series_code"] == BTP10) & (stored["date"] == "2026-10-01"))
    ]
    stored.to_csv(path, index=False)

    changed = client.update_csv(path)
    assert sorted(changed["date"].dt.strftime("%Y-%m-%d")) == [
        "2025-01-01",
        "2026-10-01",
    ]
    final = pd.read_csv(path)
    assert len(final) == 110
    row = final[(final["series_code"] == BTP10) & (final["date"] == "2025-01-01")]
    assert row["value"].item() == pytest.approx(1.1)


@responses.activate
def test_update_csv_refuses_other_columns(client, tmp_path):
    """This function checks that a stored file with other columns raises and is left as it is."""
    add_route(BMK, "bmk0100_all_en.zip")
    path = tmp_path / "yields.csv"
    client.update_csv(path, BMK)
    stored = pd.read_csv(path)
    stored["note"] = "x"
    stored.to_csv(path, index=False)
    written = path.read_bytes()
    with pytest.raises(SchemaChangeError, match="note"):
        client.update_csv(path)
    assert path.read_bytes() == written


@responses.activate
@pytest.mark.parametrize(
    "stored_unit", ["", "Pure numbers (Information not determinable)"]
)
def test_update_csv_corrects_stored_units(client, tmp_path, stored_unit):
    """This function checks that a file with missing or wrong units gets them in place: no second row, no other change."""
    add_route(BMK, "bmk0100_all_en.zip")
    path = tmp_path / "yields.csv"
    client.update_csv(path, BMK)
    right = path.read_bytes()
    path.write_bytes(right.replace(b",Pure numbers\n", f",{stored_unit}\n".encode()))
    assert path.read_bytes() != right

    changed = client.update_csv(path)

    assert path.read_bytes() == right
    # The unit is one of the compared columns, so these rows are returned.
    assert len(changed) == 110
    assert client.update_csv(path).empty


def test_update_csv_needs_tables_on_first_run(client, tmp_path):
    """This function checks that without a file, the tables must be named."""
    with pytest.raises(ValueError, match="Provide table codes"):
        client.update_csv(tmp_path / "missing.csv")


@responses.activate
def test_new_observations(client, tmp_path):
    """This function checks that only rows after each series' last stored date come back."""
    add_route(BMK, "bmk0100_all_en.zip")
    full = client.get_observations(BMK)
    have = full[full["date"] < pd.Timestamp("2026-09-01")]
    have = have[have["series_code"] != BTP10]
    new = client.new_observations(have)
    # Two new months for four series, plus the whole BTP10 series.
    assert len(new) == 4 * 2 + 22
    assert set(new["table"]) == {BMK}


@responses.activate
def test_new_observations_first_run(client):
    """This function checks that with nothing stored, the whole table is new."""
    add_route(BMK, "bmk0100_all_en.zip")
    assert len(client.new_observations(None, BMK)) == 110


def test_existing_data_must_be_tidy(client):
    """This function checks that a frame without the tidy columns is refused."""
    with pytest.raises(ValueError, match="missing required column"):
        client.new_observations(pd.DataFrame({"date": ["2025-01-01"], "x": [1]}))


def test_empty_existing_file_is_a_first_run(client, tmp_path):
    """This function checks that a zero-byte file counts as no data."""
    path = tmp_path / "empty.csv"
    path.write_text("")
    with pytest.raises(ValueError, match="Provide table codes"):
        client.new_observations(path)
