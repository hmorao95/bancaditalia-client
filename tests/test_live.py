"""This module holds one live smoke test of the real export service (opt in with ``-m live``)."""

from __future__ import annotations  # For postponed evaluation of annotations

import pandas as pd  # For the date of the latest row
import pytest  # For the live marker

from bancaditalia import BdIClient  # For the client under test


@pytest.mark.live
def test_live_benchmark_yields():
    """This function checks live that the benchmark BTP yields table, one request."""
    with BdIClient() as client:
        frame = client.get_observations("BMK0100", start="2024")
    assert not frame.empty
    assert set(frame["table"]) == {"BMK0100"}
    assert frame["date"].max() >= pd.Timestamp("2026-01-01")
