"""
This module is a runnable tour of bancaditalia-client (calls the live export service).

Run with ``uv run python examples/quickstart.py``. It sends four requests, five
seconds apart.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from bancaditalia import (
    PUBLICATIONS,  # For the publication codes
    BdIClient,  # For the client the tour uses
)

YIELDS = "BMK0100"  # gross yields of the benchmark government bonds, monthly
BTP10 = "MFN_BMK.M.020.922.0.EUR.210"  # the 10-year BTP

print(PUBLICATIONS["FPI"])

with BdIClient(lang="en") as client:
    # What the table holds: its series and their descriptions.
    print(client.list_series(YIELDS))

    # The table in the tidy shape, since 2024.
    print(client.get_observations(YIELDS, start="2024").tail())

    # One series, one column.
    print(client.get_observations(YIELDS, series=BTP10, wide=True).tail())

    # A whole publication: public finance, borrowing requirement and debt.
    debt = client.get_publication("FPI", start="2025")
    print(debt.groupby("table").size())
