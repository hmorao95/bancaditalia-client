# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0] - 2026-12-26

### Fixed

- `unit` is filled in for table `SHI0100` (securities holdings by sector), also
  in `get_publication("MFN")`: `EURO (Millions)`. The bank names the unit of these
  series in the variable `UNIT_MEASURE`, and only `UNMIS` was read, so every row
  had an empty unit and nothing said that the values are in millions. Values,
  dates and codes were right. **Files with this table have an empty `unit` in its
  rows, in every version so far.** `update_csv()` fills it in, in place: the
  number of rows and the values stay as they are, and these rows are returned once
  as revised, because `unit` is one of the compared columns. Rows for dates that
  the bank no longer sends keep an empty unit, and `new_observations()` does not
  correct stored rows. Fetch files made in another way again.
- `get_publication("STASDP", series="TSP00224_1700818")` returned an empty frame,
  as if the bank had no data, although `list_series()` shows the code and its table
  has values. The code belongs to a table of dimensions and values, not to a time
  series. `series` with only such codes (or the code of a publication or key
  family) now raises `ValueError`, which points to `read_tables()`, in
  `get_publication()`, `get_observations()`, the file writers and the command
  line. Next to other codes, as in the full list that `list_series()` returns, they
  are named in a logged warning and the rows of the others come as before. A code
  that the bank does not list still gives no rows.
- A `start` after the `end` raises `ValueError` before any request, in Python and
  on the command line. `to_csv()`, `to_excel()` and `to_parquet()` found no rows
  and wrote that over an existing file of the same name: only the header was left,
  and the command exited with 0. `start` is compared with the end of the period
  that `end` names, so `start="2025-03", end="2025"` is valid. **A file written
  with exchanged dates holds only the header**: fetch it again.
- `--start 2025.10` and `--end 2025.10` mean October. The command line read the
  month as the number 2025.1 and took it for January. The documented `2025-10` was
  right. **Fetch again files made with a month written with a dot that ends in
  10**: they start, or end, in January of that year. In Python, a bound given as a
  number with decimals raises `ValueError`: `start=2025.10` was read as January, as
  its last zero is lost before the client sees it. This also refuses numbers that
  were read correctly, such as `start=2025.5`; write `start="2025-05"`. Whole
  numbers (`start=2025`) are valid as before.
- Command output redirected to a file on Windows has no blank line after each row,
  and none at the end on any system. pandas skips such lines, so files read with
  it were right; `to-csv` and `update-csv` always wrote correct files.
- Tables of dimensions and values that start with the date column, as time series
  do, are recognised. Payment system statistics (`STASDP`), credit conditions by
  sector (`STACORIS`) and the tables no longer updated (`EXSTA`) hold no time
  series, and failed with `a date or value could not be read`; they now raise the
  documented `not a time-series table`, which names `read_tables()`. In a
  publication that also has time series, such a table is left out with the usual
  warning instead of stopping the whole call. In the eight publications looked at,
  no file that holds rows is affected.
- The scale `Information not determinable` is no longer added to a unit as if it
  were a multiplier. This concerns one series, `BAM_BMON.M.ROB02.770.939.777` in
  table `BMON0100` (final day of the reserve base maintenance period), whose unit is
  now `INFORMAZIONE NON PREVISTA`, the bank's own words. **Files with this table
  have `(Information not determinable)` after it**; the next `update_csv()` corrects
  them in the same way. The values were right.

### Documentation

- The README, the usage guide and `get_observations()` say how fortnightly series
  are dated: by the last day of the period (the 15th or the last day of the
  month), as the bank does, not by the first day as months, quarters and years
  are. This concerns `BOT0100` and `TAME0130`. The dates have not changed.
- The README says that the scale `Ten` of the survey on household income and wealth
  (`IBF`) is the bank's and does not fit the values: do not multiply them by ten.

## [0.3.0] - 2026-12-24

### Fixed

- `get_publication("BAM")` (Money and banking: national series) works; it always
  raised `ValueError: Table TUFF0100 is not a time-series table`, also when
  `series` named a series of another table. Two of that publication's 48 tables,
  `OPM0100` and `TUFF0100`, are not time series. `get_publication()`, and
  `bancaditalia publication` on the command line, now leave such tables out and
  log a warning with their codes; `read_tables()` returns them. A publication
  without any time-series table still raises, and so does `get_observations()`,
  where you name the table.

### Changed

- `update_csv()` runs on wrapkit's shared update, `update_frame`, instead of
  chaining `read_existing`, `select_new`, `upsert` and `write_frame` itself.
  What it adds, keeps and returns is unchanged, and so are the file's bytes
  (sorted by table, series, description and date, `\n` line endings). A
  stored file with columns other than the tidy ones now raises
  `wrapkit.incremental.SchemaChangeError` and is left as it is; it used to be
  rewritten without the extra columns.
- Require wrapkit 0.11 (`wrapkit>=0.11,<0.12`).
- Require wrapkit 0.10 (`wrapkit>=0.10,<0.11`). Every answer the client receives is now recorded with its time and hashes, the client can record and replay snapshots, and files written through `wrapkit.io.write_frame` are now the same bytes on every run and OS (CSV with `\n` line endings).
- "Data and terms", AGENTS.md and `tests/fixtures/NOTICE.md` state the terms
  that apply to the BDS: the bank's general reuse conditions and its
  conditions for ESCB statistics (credit the source, do not modify). CC BY
  4.0 covers only the bank's open-data catalogue, not most BDS tables.
- The test fixtures' data values are made up; layout, codes and descriptions
  are kept, with credit.

## [0.2.0] - 2026-12-18

### Changed

- Require wrapkit 0.9 (`wrapkit>=0.9,<0.10`).
- Require wrapkit 0.8 (`wrapkit>=0.8,<0.9`).
- `BdIClient` is built on wrapkit's `BaseClient` (`wrapkit.client`), which
  now provides the session handling (`close`, `with`), the User-Agent, the
  timeout, the retries and the throttle. `download_bytes` still reads every
  answer itself (the firewall page, an unknown code, other errors, a success
  that is not a ZIP archive). No cache folder is passed: every call asks the
  service. The constructor, methods, return values, exceptions and their
  messages, the limit, the log lines and the CLI are unchanged. Small
  differences:
  - `repr(client)` reads `BdIClient(lang='en', timeout=120.0)`;
  - the client gains a `session` property and `user_agent` and `retries`
    attributes;
  - `base_url=""` falls back to the default URL;
  - a connection error is re-raised as the same `requests` exception type,
    without the original chained to it.
- Require wrapkit 0.7 (`wrapkit>=0.7,<0.8`).
- Require wrapkit 0.6 (`wrapkit>=0.6,<0.7`), whose `write_frame`
  refuses Excel output to a `.xls` name instead of writing an `.xlsx`
  workbook under it.
- The documentation is published to GitHub Pages, at
  <https://hmorao95.github.io/bancaditalia-client/>: the Docs workflow deploys
  the site on pushes to `main` instead of keeping it as a run artifact.
- Every pre-commit hook is pinned to a commit SHA, and new hooks check
  `pyproject.toml` (validate-pyproject), keep `uv.lock` in step (uv-lock) and
  check the workflows (zizmor, actionlint, check-github-workflows). Git
  normalises line endings to LF and treats the ZIP fixtures as binary
  (`.gitattributes`); an `.editorconfig` and a pull request template were
  added. `CLAUDE.md` now only points to `AGENTS.md`, which gained guidance on
  writing for readers and on code review.
- Code moved to the standard wrapper layout (`cli.py`, `client.py`,
  `exceptions.py`, `models.py`): the Fire CLI (`BdICLI`, `main`, `cli`) moved
  from `__main__.py` to `cli.py`, and `__version__` from `_version.py`
  (removed) to `__init__.py`; the console script now targets
  `bancaditalia.cli:cli`. Public imports from `bancaditalia` are unchanged.
- Every import carries a comment on what the module uses it for, and every
  docstring summary starts with "This module", "This class", "This method" or
  "This function".

### Security

- The workflows check out the repository without keeping the GitHub token in
  the Git configuration (`persist-credentials: false`), and Dependabot waits
  seven days after a release before proposing it.

## [0.1.0] - 2026-12-11

### Added

- `BdIClient`, a typed wrapper over the export (A2A) service of the Banca
  d'Italia statistical database
  (`https://a2a.bancaditalia.it/infostat/dataservices/export`), in English or
  Italian (`lang="en"` or `"it"`), usable as a context manager.
- `get_observations()`: the time series of one or more statistical tables in
  the tidy shape shared with the author's other wrappers (`date`, `table`,
  `series_code`, `description`, `value`, `unit`), one `ALL` request per table,
  with a `series` filter, `start` / `end` bounds, `wide=True` and
  `as_polars=True`. Dates are the first day of each period; units carry the
  scale when it is a multiplier ("Euros (Millions)").
- `get_publication()`: every time-series table of a publication in one
  request; `PUBLICATIONS` lists the codes the BDS user manual names.
- `list_series()`, `get_structure()` and `get_domains()`: a table's or
  publication's legend, structure and domains as DataFrames.
- `read_tables()` (data files as they are, for tables that are not time
  series), `export()` (an unpacked archive as an `Export`), `download()` and
  `download_bytes()` (the archive unchanged) and `url()`.
- `to_csv()`, `to_excel()` and `to_parquet()`, written through
  `wrapkit.io.write_frame`.
- `update_csv()` (incremental, picking up revisions at any date) and
  `new_observations()`.
- Retries with backoff and a one-request-every-five-seconds throttle
  (`RATE_LIMIT`; no published limit). No answer cache. A rejection by the
  bank's web firewall raises `BlockedError` without retrying.
- `BdIError`, `BdIHTTPError`, `NotFoundError` and `BlockedError`.
- The `bancaditalia` command line (python-fire): `publications`, `series`,
  `structure`, `domains`, `observations`, `publication`, `to-csv`,
  `to-excel`, `to-parquet`, `update-csv`, `new-observations` and `download`,
  with `--lang`, `--log-level`, `--log-file` and `--requests-per-second`;
  piped output is UTF-8.
- Network-free test suite on trimmed recorded answers, one opt-in live smoke
  test, Sphinx docs, CI, docs and release-triggered publish workflows.

[Unreleased]: https://github.com/hmorao95/bancaditalia-client/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/hmorao95/bancaditalia-client/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/hmorao95/bancaditalia-client/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/hmorao95/bancaditalia-client/compare/0cba0b7ed56c...v0.2.0
[0.1.0]: https://github.com/hmorao95/bancaditalia-client/tree/0cba0b7ed56c
