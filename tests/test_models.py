"""This module tests :class:`bancaditalia.Export` and its parsing helpers."""

from __future__ import annotations  # For postponed evaluation of annotations

import pandas as pd  # For dates and expected timestamps
import pytest  # For raised errors

from bancaditalia import Export  # For the export record under test
from bancaditalia.models import (
    _decode,  # For the CSV decoder
    _frequency,  # For a series' frequency
    _period_start,  # For period-start dates
)
from tests.conftest import (
    BMK,  # For the benchmark table code
    fixture,  # For a recorded answer's bytes
    make_zip,  # For building an archive in memory
)


def test_from_zip_sorts_files_by_kind():
    """This function checks that an ALL archive holds one file of each kind."""
    export = Export.from_zip(fixture("bmk0100_all_en.zip"), BMK)
    assert list(export.data) == [BMK]
    assert len(export.legend) == len(export.structure) == len(export.domain) == 1


def test_publication_tables_come_from_inner_archives():
    """This function checks that a publication's data archive nests one archive per table."""
    export = Export.from_zip(fixture("fpi_all_en.zip"), "FPI")
    assert sorted(export.data) == ["TCCE0325", "TCCE0400"]


def test_data_only_archive_is_the_asked_table():
    """This function checks that a timestamped data file is the asked table's."""
    export = Export.from_zip(fixture("bmk0100_data_en.zip"), BMK)
    assert list(export.data) == [BMK]
    assert export.legend == ()


def test_not_a_zip():
    """This function checks that bytes that are not an archive are refused."""
    with pytest.raises(ValueError, match="not a ZIP archive"):
        Export.from_zip(b"<html/>", BMK)


def test_period_start_by_frequency():
    """This function checks that month ends move to the period's first day; other dates stay."""
    ends = pd.Series(pd.to_datetime(["2026-03-31", "2026-06-30", "2026-02-28"]))
    assert _period_start(ends, "Q").tolist()[:2] == [
        pd.Timestamp("2026-01-01"),
        pd.Timestamp("2026-04-01"),
    ]
    assert _period_start(ends, "A").iloc[0] == pd.Timestamp("2025-04-01")
    assert _period_start(ends, "M").iloc[2] == pd.Timestamp("2026-02-01")
    assert _period_start(ends, "S").iloc[1] == pd.Timestamp("2026-01-01")
    daily = pd.Series(pd.to_datetime(["2026-03-17"]))
    assert _period_start(daily, "D").iloc[0] == pd.Timestamp("2026-03-17")
    # Fortnightly series (code 24) keep the bank's date, the period's last day.
    assert _period_start(ends, "24").equals(ends)
    # A date that is not a month end is kept, whatever the frequency.
    assert _period_start(daily, "M").iloc[0] == pd.Timestamp("2026-03-17")


def test_frequency_falls_back_on_the_key():
    """This function checks that without a structure, the key's second part is the frequency."""
    assert _frequency("MFN_BMK.Q.1", {}) == "Q"
    assert _frequency("MFN_BMK.Q.1", {"MFN_BMK.Q.1": "M"}) == "M"
    assert not _frequency("NOKEY", {})


def test_decode_falls_back_on_latin1():
    """This function checks that a file that is not UTF-8 is read as Latin-1."""
    assert _decode("Città".encode("latin-1")) == "Città"
    assert _decode("﻿Città".encode()) == "Città"


def test_bad_value_names_the_table():
    """This function checks that a value that is not a number is reported with its table."""
    raw = make_zip({"T1_DATA.csv": '"DATA_OSS";"S.M.1"\n"2026/01/31";"n/a"\n'})
    with pytest.raises(ValueError, match="Table T1: a date or value"):
        Export.from_zip(raw, "T1").observations()


def test_short_metadata_rows_are_padded():
    """This function checks that a metadata row with fewer cells than columns is padded with blanks."""
    raw = make_zip(
        {"T1_LEGEND.csv": '"Object Type";"Code";"Description"\n"Time series";"S.M.1"\n'}
    )
    legend = Export.from_zip(raw, "T1").legend_frame()
    assert legend.iloc[0].tolist() == ["Time series", "S.M.1", ""]


def test_units_and_descriptions_from_structure_alone():
    """This function checks that without a legend, the structure's DESCRIPTION attribute is used."""
    raw = make_zip(
        {
            "T1_DATA.csv": '"DATA_OSS";"S.A.1"\n"2025/12/31";"2"\n',
            "T1_STRUCTURE.csv": (
                '"Cube";"Variable";"Description";"Type";"Domain";"Domain values"\n'
                '"S.A.1";"DESCRIPTION";"DESCRIPTION";"AT";"AUTODESCRIPTIVE";"A SERIES"\n'
                '"S.A.1";"UNMIS";"Unit";"AT";"UNMIS";"EUR"\n'
                '"S.A.1";"SCALA";"Scale";"AT";"SCALA";"3"\n'
            ),
        }
    )
    frame = Export.from_zip(raw, "T1").observations()
    assert frame["description"].item() == "A SERIES"
    # No domain file: the codes stand in for their descriptions.
    assert frame["unit"].item() == "EUR (3)"
    assert frame["date"].item() == pd.Timestamp("2025-01-01")


def _with_attributes(*attributes: tuple[str, str, str]) -> bytes:
    """This function builds a made-up table whose one series has these attributes (variable, domain, value)."""
    rows = "".join(
        f'"S.Q.1";"{variable}";"";"AT";"{domain}";"{value}"\n'
        for variable, domain, value in attributes
    )
    return make_zip(
        {
            "T1_DATA.csv": '"DATA_OSS";"S.Q.1"\n"2026/06/30";"2.5"\n',
            "T1_STRUCTURE.csv": (
                '"Cube";"Variable";"Description";"Type";"Domain";"Domain values"\n'
                + rows
            ),
            "T1_DOMAIN.csv": (
                '"Domain";"Element";"Description"\n'
                '"UNMIS";"EUR";"Euros"\n'
                '"UNMIS";"0";"NOT GIVEN"\n'
                '"CL_UNIT";"EUR";"EURO"\n'
                '"SCALA";"-2";"Hundredths"\n'
                '"SCALA";"0";"Unit"\n'
                '"SCALA";"1";"Ten"\n'
                '"SCALA";"6";"Millions"\n'
                '"SCALA";"99";"Information not determinable"\n'
            ),
        }
    )


@pytest.mark.parametrize(
    ("attributes", "unit"),
    [
        # Some tables name the unit in UNIT_MEASURE, which has its own code list.
        (
            [("SCALA", "SCALA", "6"), ("UNIT_MEASURE", "CL_UNIT", "EUR")],
            "EURO (Millions)",
        ),
        ([("UNIT_MEASURE", "CL_UNIT", "EUR")], "EURO"),
        # UNMIS comes first, in whatever order the file has them.
        ([("UNMIS", "UNMIS", "EUR"), ("UNIT_MEASURE", "CL_UNIT", "EUR")], "Euros"),
        ([("UNIT_MEASURE", "CL_UNIT", "EUR"), ("UNMIS", "UNMIS", "EUR")], "Euros"),
        # 99 says that the scale is not known; every other positive code is a multiplier.
        ([("UNMIS", "UNMIS", "0"), ("SCALA", "SCALA", "99")], "NOT GIVEN"),
        ([("UNMIS", "UNMIS", "EUR"), ("SCALA", "SCALA", "1")], "Euros (Ten)"),
        ([("UNMIS", "UNMIS", "EUR"), ("SCALA", "SCALA", "0")], "Euros"),
        ([("UNMIS", "UNMIS", "EUR"), ("SCALA", "SCALA", "-2")], "Euros"),
    ],
)
def test_unit_of_a_series(attributes, unit):
    """This function checks which attributes give the unit, and which scales are added to it."""
    frame = Export.from_zip(_with_attributes(*attributes), "T1").observations()
    assert frame["unit"].tolist() == [unit]
    assert frame["value"].tolist() == [2.5]


def test_no_unit_without_a_unit_attribute():
    """This function checks that a scale alone gives no unit."""
    raw = _with_attributes(("SCALA", "SCALA", "6"))
    assert Export.from_zip(raw, "T1").observations()["unit"].isna().all()
