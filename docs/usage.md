# Usage

```python
from bancaditalia import PUBLICATIONS, BdIClient

# Use as a context manager so the HTTP session is closed for you.
with BdIClient(lang="en") as client:
    # The series of a table: codes and descriptions.
    client.list_series("BMK0100")

    # A table's full history in the tidy shape
    # (date, table, series_code, description, value, unit).
    client.get_observations("BMK0100")

    # One series since 2020, one column per series.
    client.get_observations(
        "BMK0100", series="MFN_BMK.M.020.922.0.EUR.210", start="2020", wide=True
    )

    # Every time-series table of a publication (public finance and debt).
    client.get_publication("FPI", start="2024")

    # Metadata: each series' variables, and every code's description.
    client.get_structure("BMK0100")
    client.get_domains("BMK0100")

    # One-liners to files.
    client.to_csv("yields.csv", "BMK0100")
    client.to_excel("yields.xlsx", "BMK0100", start="2020")
    client.to_parquet("yields.parquet", "BMK0100")

    # The export archive, unchanged.
    client.download("bmk0100.zip", "BMK0100")
```

What the options mean:

- `tables` accepts one table code (`"BMK0100"`), a comma-separated string or a
  list. Codes are case-insensitive (the client upper-cases them).
- `series` keeps only some series codes (`"MFN_BMK.M.020.922.0.EUR.210"`):
  one, a comma-separated string or a list. Series codes are kept as given.
- `start` and `end` trim the result: `start="2020"`, `end="2024-Q2"`,
  `end="2024-06-15"`. A period (year, quarter, month) covers all of it, so
  `end="2024"` keeps all of 2024; a full date is inclusive. The service always
  sends a table's full history; the bounds are applied afterwards. A `start` after
  the `end` is an error, and so is a number with decimals: 2025.1 and 2025.10 are
  the same number, so give a month as text.
- `lang` selects the language of descriptions and metadata, `"en"` (default) or
  `"it"`. Italian exports write decimals with a comma; the client reads both.
- `PUBLICATIONS` holds the publication codes the user manual lists, with their
  titles (`bancaditalia publications` prints them).

## Finding table codes

The export service has **no search or catalogue request**. Table codes
(`BMK0100`, `TCCE0325`, ...) appear in the
[Infostat](https://infostat.bancaditalia.it/inquiry/home) application (the
"Statistical table" code of each table) and in the PDF statistical
publications. Two ways in through this client:

- `get_publication(code)` fetches every time-series table of a publication in
  one request; its `table` column names each table.
- `list_series(code, object_type="PUBLICATION")` lists a publication's series
  with their descriptions.

## Tidy output

`get_observations()` and `get_publication()` return one row per table, series
and date:

| Column | Content |
|---|---|
| `date` | `datetime64[ns]`: the first day of the month, quarter, half-year or year (the service dates periods by their last day); the day for daily series; for other frequencies the bank's own date, see below |
| `table` | The table code (string) |
| `series_code` | The Banca d'Italia series code (string), for example `MFN_BMK.M.020.922.0.EUR.210` |
| `description` | The series' description from the legend (string, in the client's language) |
| `value` | `float64` |
| `unit` | The series' unit, with the scale when it is a multiplier (for example `Euros (Millions)`, `Percentage of gdp`, `Pure numbers`); for `IBF`, see below |

Fortnightly series keep the bank's date, the last day of the period: the 15th or
the last day of the month. This concerns the Treasury bill auctions (`BOT0100`)
and table `TAME0130`. They do not match monthly series, dated the 1st, on `date`:
compare months instead (`frame["date"].dt.to_period("M")`).

`unit` repeats the bank's own metadata, scale included. For the survey on
household income and wealth (`IBF`) they give the scale `Ten` for every series
(`Euros (Ten)`, `Pure numbers (Ten)`), which does not fit the values: times ten,
the Gini index would exceed 100, and the mean household income of 2022 would
exceed 350,000 euros. Use those values as they are.

The export pads every series of a table to the same dates and leaves a cell
empty where a series has no value (before it starts, after it ends); those
rows are left out. Rows are sorted by `table`, `series_code`, then `date`.
`wide=True` gives `date` plus one column per series code. `as_polars=True`
returns a `polars.DataFrame` (install the `polars` extra:
`pip install "bancaditalia-client[polars]"`).

A table that is not a time-series table (its data file is not the `DATA_OSS`
date column followed by one column per series code) raises a `ValueError` in
`get_observations()`; read it with `read_tables()`, which returns every data file
as it is, cells as text. `get_publication()` leaves such tables out and logs a
warning with their codes (`BAM` has two, `OPM0100` and `TUFF0100`). It raises when
the publication has no time-series table, as `STASDP`, `STACORIS` and `EXSTA` did
on 25 December 2026; use `read_tables("STASDP", object_type="PUBLICATION")`.

`list_series()` also lists codes that are not time series: the publication, its
key families and the tables of dimensions (`Multidimensional Cube`). In `series`
they have no rows: a logged warning names them, and a `ValueError` is raised when
no other code is asked for. A code that is not in the legend at all matches
nothing and gives no rows.

## Incremental updates

`update_csv()` keeps a tidy CSV current. The first run writes the tables in
full; later runs fetch them again (the service always sends the whole
history), append new dates and overwrite any value, unit or description the
bank has revised, whatever its date. Tables not yet in the file are added; if
nothing changed, the file is not touched. The update is wrapkit's
`update_frame`: the file is sorted by table, series, description and date and
has the same bytes on every run, and a stored file with columns other than the
tidy ones raises `wrapkit.incremental.SchemaChangeError` instead of being
rewritten.

```python
client = BdIClient()
client.update_csv("yields.csv", "BMK0100")  # first run
changed = client.update_csv("yields.csv")  # later: the rows added or revised
```

`new_observations(existing)` returns only the rows newer than each series'
last date in `existing` (a tidy DataFrame or a CSV written by this library),
without looking for revisions.

## Cache

There is no cache: every call asks the service, so you always get the bank's
current data. To keep a copy, save the archive with `download()`.

## Request limits

The Banca d'Italia publishes no request limit: neither the BDS user manual nor
the site's copyright and reuse page (read 11 December 2026) names one. The
service builds each archive on request (up to about 10 s for a table and 30 s
for a publication, on 11 December 2026), so this client sends at most **one
request every five seconds** (`bancaditalia.RATE_LIMIT`), with a 120-second
timeout. Every request waits its turn, retries included. All clients in one
Python process share the budget; separate processes are not coordinated.

Failed requests (HTTP 429 and 5xx, dropped connections) are retried up to four
times with a growing pause; a numeric `Retry-After` is waited out in full, up
to two minutes. If the bank's web firewall rejects a request (a page saying
the URL was rejected, with a support ID), the client raises
`bancaditalia.BlockedError` at once and does not retry.

To go slower, pass a lower rate; asking for more than the limit raises
`wrapkit.http.RateLimitError` (a `ValueError`), and `None` or `0` means the
default:

```python
BdIClient(requests_per_second=0.1)  # one request every 10 s
```

## Command line

The CLI is generated from the library with
[python-fire](https://github.com/google/python-fire). Run `bancaditalia --help`
to see every subcommand (`python -m bancaditalia` works too; inside a uv
project, prefix with `uv run`).

```bash
# Publication codes (no request) and the series of a table or publication
bancaditalia publications
bancaditalia series BMK0100
bancaditalia series FPI --publication

# Structure and domains
bancaditalia structure BMK0100
bancaditalia domains BMK0100

# Observations to stdout as CSV, with a series filter, bounds or a wide pivot
bancaditalia observations BMK0100 --start 2020
bancaditalia observations BMK0100 --series MFN_BMK.M.020.922.0.EUR.210 --wide
bancaditalia publication FPI --start 2024

# Files (path first, then the tables)
bancaditalia to-csv yields.csv BMK0100 --start 2024
bancaditalia to-excel yields.xlsx BMK0100
bancaditalia to-parquet yields.parquet BMK0100

# Incremental updates
bancaditalia update-csv yields.csv BMK0100
bancaditalia new-observations yields.csv

# The export archive, unchanged (--content DATA|LEGEND|STRUCTURE|DOMAIN|ALL)
bancaditalia download bmk0100.zip BMK0100
bancaditalia download fpi.zip FPI --publication --content DATA

# Italian text, progress on stderr and a full debug log
bancaditalia --lang it series BMK0100 --log-level info --log-file bdi.log
```

An unknown code, a service error or an invalid argument prints a one-line
`Error: ...` message and exits with status 1; the traceback goes to the log.
Output piped or redirected to a file is UTF-8.

## Logging

The library logs to the `bancaditalia` logger and stays silent until you
attach a handler: each request (its path, HTTP status, time and size) at
`DEBUG`, one summary per fetch, export or update at `INFO`.

```python
import logging

logging.basicConfig(format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("bancaditalia").setLevel(logging.INFO)
```

## Errors

Every package error derives from `bancaditalia.BdIError`. A table or
publication code the service refuses raises `bancaditalia.NotFoundError` (with
`object_id` and `object_type`); a firewall rejection raises
`bancaditalia.BlockedError` (with the `support_id` the page gives); any other
refused request raises `bancaditalia.BdIHTTPError` (with `status_code`, `url`
and `detail`). Invalid arguments raise `ValueError`.
