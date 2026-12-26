# Agent guide

Instructions for AI coding agents working in this repository. Human contributors
may find it useful too.

## What this is

`bancaditalia-client` (import name `bancaditalia`, command `bancaditalia`) is a
small, typed Python wrapper around the export (A2A) service of the Banca
d'Italia statistical database, BDS
(`https://a2a.bancaditalia.it/infostat/dataservices/export`, documented in
section 5.2 of the BDS user manual,
<https://www.bancaditalia.it/statistiche/basi-dati/bds/manuale_BDS_ita.pdf>).
The service has one request shape and answers with ZIP archives of CSV files.
The client returns the tidy long DataFrame shared with the author's other
wrappers, plus legend, structure and domain frames, with a series filter, date
bounds, a wide pivot, CSV/Excel/Parquet export, incremental updates and a
python-fire CLI.

Layout:

- `src/bancaditalia/`: the package.
  - `client.py`: `BdIClient`, a subclass of wrapkit's `BaseClient` (which
    brings the session, `close` and `with`, the User-Agent, the timeout, the
    retries and the throttle), the HTTP layer (the single `download_bytes`
    choke point), the public methods, and the bound, wide and incremental
    helpers; `PUBLICATIONS` and `RATE_LIMIT`.
  - `models.py`: `Export`, an unpacked archive (nested archives included),
    and the parsing of its legend, structure, domain and data files into
    frames.
  - `exceptions.py`: `BdIError` and its subclasses.
  - `cli.py`: the Fire CLI (`BdICLI`; `main`, which returns the command's
    value for callers and tests; `cli`, the console-script entry point
    (`bancaditalia.cli:cli`), which switches piped stdout and stderr to UTF-8
    and returns `None` so a successful command exits 0).
  - `__main__.py`: only runs `cli()`, for `python -m bancaditalia`.
  - `__init__.py`: re-exports the public API and defines `__version__`;
    `py.typed` marks the package typed.
- `tests/`: network-mocked pytest suite; `tests/fixtures/` holds trimmed real
  answers of the service recorded on 2026-12-11 (see `NOTICE.md` there).
  `test_live.py` is the one live smoke test, deselected by default.
- `docs/`: the Sphinx site (built in CI, published to GitHub Pages).
- `examples/`: runnable examples (they call the live service).

Shared plumbing comes from [`wrapkit`](https://github.com/hmorao95/wrapkit),
from PyPI (`wrapkit>=0.11,<0.12` in `pyproject.toml`): the client base class
(`wrapkit.client.BaseClient`), the package logger and CLI logging, the CLI runner (`wrapkit.cli.run`) and `set_parse_fns` (bounds as typed), retries, the
throttle and the User-Agent, the tidy shape's column order/dtypes/sort, period
bounds (`period_start`/`period_end`), polars conversion, the incremental
helpers (`read_existing`, and `update_frame` for `update_csv`) and every frame write
(`wrapkit.io.write_frame`). Fix shared bugs there, release it to PyPI, then
raise the bound here. The service is not SDMX, so `wrapkit.sdmx` is not used.
These stay here: URL building, the archive walk, the BDS CSV layouts, the
period-end to period-start rule and the unit-with-scale rule.

## Setup

Managed with [uv](https://docs.astral.sh/uv/). One command:

```bash
uv sync
```

`.python-version` pins the local environment to Python 3.12, the minimum
supported version. CI sets `UV_PYTHON` for each job (3.12 for the checks,
3.12 and 3.13 for the tests). Keep that variable.

On Windows, deep checkout paths break mypy and deptry ("filename too long"):
run `git config core.longpaths true`, and if needed point uv at a short
environment path with `UV_PROJECT_ENVIRONMENT`.

Run anything through `uv run`:

```bash
uv run bancaditalia series BMK0100
uv run python -m bancaditalia --help
```

The service is public: no API key, registration or other secret is needed,
for live use or for the tests.

## Quality gate (must pass before every commit)

CI runs exactly these; run them locally first:

```bash
uv run ruff check .
uv run ruff format --check .
uv run codespell src tests docs README.md CHANGELOG.md
uv run deptry src
uv run interrogate -c pyproject.toml src tests         # docstring coverage >= 95%
uv run mypy                                             # strict
uv run ty check
uv run pytest                                           # also checks pyproject == CITATION == README
uv run --group docs sphinx-build -W --keep-going -b html docs docs/_build/html   # docs build, warnings are errors
uv lock --check
```

`uv run pytest` also enforces test coverage >= 95% (`fail_under` in
`[tool.coverage.report]`) and deselects the `live` test; run that one alone
with `uv run pytest -m live` (one request). The docs build runs in its own
workflow (`.github/workflows/docs.yml`). `docs/usage.md` mirrors the README
from "Usage" to "Errors": keep them in step when a feature changes.

`uvx pre-commit run --all-files` runs the hooks in `.pre-commit-config.yaml`
(install them once with `uvx pre-commit install`). Besides ruff, codespell,
mypy, ty and the whitespace checks, they validate `pyproject.toml`
(validate-pyproject), keep `uv.lock` in step with it (uv-lock), and check the
workflows with zizmor, actionlint and check-github-workflows. Every hook is
pinned to a commit SHA; the ruff and codespell hooks match the versions in
`uv.lock`.

Do not weaken the gate to make it pass. Fix the code, or if a rule is genuinely
wrong for a case, add a narrowly-scoped ignore with a comment explaining why.
Italian words that codespell mistakes for typos go in
`[tool.codespell] ignore-words-list`.

## Conventions

- **Docstrings**: Google style: a summary line, an explanatory paragraph where
  useful, then `Args:` / `Returns:` / `Raises:`. `interrogate` and the ruff
  `D`/`DOC` rules enforce this. Comment non-obvious lines.
- **Typing**: `mypy --strict` and `ty check` must pass; annotate everything.
  `from __future__ import annotations` is on.
- **Exceptions**: assign the message to a `msg` variable, then `raise` (ruff
  `EM`). Package errors derive from `BdIError`: a refused code is
  `NotFoundError`, a firewall rejection `BlockedError`, any other error status
  `BdIHTTPError`; a malformed success answer or an invalid argument is a
  `ValueError`.
- **HTTP**: every request goes through `BdIClient.download_bytes`: URL
  validation, then `BaseClient._send`, which waits on the shared throttle
  (`RATE_LIMIT`, one request every five seconds, no published limit; keyed by
  the base URL's host and port, `_throttle_key`), retries with
  `RETRY_POLICY` and sends the wrappers' User-Agent, even through a caller's
  session (`force_user_agent`). `_check` lets every answer through, and
  `download_bytes` maps the errors itself, because they carry the code and
  the URL it asked for. `_announce` logs `GET <path below /export/>`. Never retry or work around a
  `BlockedError`.
- **Cache**: none, by the owner's rule and because answers are binary ZIP
  archives (wrapkit's `DiskCache` stores JSON). `download()` is the way to
  keep a copy. Do not add a default cache.
- **Secrets**: none are needed today. If credentials are ever required, read
  them from environment variables; never commit, log or cache them.
- **Line length**: formatter targets 88; `E501` allows up to 150.
- **Imports**: fire is imported lazily (inside wrapkit's `run`) on purpose.

## Writing for human readers

Code comments, docstrings, docs, changelog entries, commit messages and PR
descriptions are read later by people who were not in the session that wrote
them. Write for those readers.

- Base public text on the final code and on facts you have checked. Describe
  the behaviour a user sees, or the problem being fixed, before the
  implementation, and use the real names of functions, files and parameters.
- Leave out abandoned approaches, intermediate edits, tool use, the local
  commands you ran, branch or draft status and the history of the session,
  unless the reader needs them to understand the change.
- A PR description says what changed and why. Do not list the checks CI
  already runs; do mention what CI cannot show, such as a run against the live
  service or a decision about the data terms.
- Keep existing comments that are still useful; change them only when the
  change makes them wrong.
- Before finishing, reread every text you changed as someone who has none of
  the session's context.

## Code review

- Be thorough: report bugs, regressions, weak or missing tests, unclear code,
  needless complexity and departures from this guide.
- Number the findings and order them by severity. Give the file and line for
  each, and mark it blocking or non-blocking.
- Review the change, not the codebase: do not report unrelated issues that
  were there before it. Do not hold human authors to rules meant only for
  agent sessions.

## The API, as found

Checked live on 11 December 2026 with ten sequential requests, a few seconds
apart, plus the documentation pages and the live smoke runs.

### Limits and terms

- **No published request limit.** Neither the BDS user manual (January 2020,
  the only documentation of the service) nor the copyright and reuse page
  (<https://www.bancaditalia.it/footer/copyright/>) names one, and there is no
  API key or registration for the export service (registration exists only
  for the Infostat "MySpace" workspace). `RATE_LIMIT =
  RateLimit(per_minute=12)` (one request every 5 s), throttle key
  `a2a.bancaditalia.it`. Keep every request behind the throttle.
- **Terms:** the copyright page puts the BDS under the bank's general reuse
  conditions (reproduce accurately, credit the Banca d'Italia, mark adapted
  versions, no implied endorsement, no framing, tell buyers it is free); the
  ESCB conditions allow free use, commercial included, with "Source: Banca
  d'Italia" and the content not modified. CC BY 4.0 covers only the
  open-data catalogue, which most BDS tables are not in. Fixtures therefore
  keep layout, codes and descriptions but carry made-up data values; never
  commit real values.
- **Firewall:** the host sits behind a web firewall (F5 cookies `TS01...` on
  every answer). No rejection was met; its page ("The requested URL was
  rejected ... Your support ID is: N") is detected by `_REJECTED` /
  `_SUPPORT_ID` and raises `BlockedError` without retry. The `blocked` test
  page is made up from the usual F5 wording.

### Endpoint

- One GET, no query string:
  `https://a2a.bancaditalia.it/infostat/dataservices/export/{EN|IT}/CSV/{DATA|LEGEND|DOMAIN|STRUCTURE|ALL}/{CUBE|PUBLICATION}/BANKITALIA/DIFF/{CODE}`.
  Path parts are case-sensitive and upper case (the manual says so); the
  client upper-cases them. `CSV` is the only format; `BANKITALIA` and `DIFF`
  are fixed.
- `PUBLICATION` codes are the 17 in the manual's table (`PUBLICATIONS`).
  `CUBE` codes are table codes (`BMK0100`, `TCCE0325`); there is no catalogue
  or search request. The table codes found inside a publication's data
  archive (`TCCE0325_EN.zip`) work as `CUBE` codes (`TCCE0400` fetched as a
  cube on 11 December 2026), which `update_csv` relies on.
- Answers are `application/zip` with `Content-Disposition: attachment;
  filename=BANKITALIA_DIFF_{CODE}.zip`, no `ETag` or `Last-Modified`. Archives
  are built on request: 10 s for a table's first `LEGEND`, 27 s for the `FPI`
  publication's `DATA` (430 kB); repeats of the same object within minutes
  came back in under 2 s, so the server caches them.

### Archive layouts

- `DATA` of a `CUBE`: one file `YYYYMMDD_HHMMSS-TIMESERIES-MULTICUBE.csv`
  (the build time of the table, not of the request).
- `LEGEND`/`STRUCTURE`/`DOMAIN` of a `CUBE`: one file
  `YYYYMMDD_HHMMSS-{KIND}-TIMESERIES-MULTICUBE.csv`.
- `ALL` of a `CUBE`: `{CODE}_DATA.csv`, `{CODE}_LEGEND.csv`,
  `{CODE}_STRUCTURE.csv`, `{CODE}_DOMAIN.csv`.
- `DATA` of a `PUBLICATION`: one inner archive per table, `{TABLE}_EN.zip`
  (`_IT` in Italian), each holding one timestamped data file.
- `ALL` of a `PUBLICATION`: `{CODE}_DATA.zip` (the nested archive above),
  `{CODE}_LEGEND.zip`, `{CODE}_STRUCTURE.zip`, `{CODE}_DOMAIN.zip`.
  `Export.from_zip` walks all of these; a file is metadata when its name holds
  `LEGEND`, `STRUCTURE` or `DOMAIN`, otherwise data of the table its inner
  archive (or `{CODE}_DATA.csv`) names, else of the asked code.
- Not every table is a time series: in the `BAM` publication (23 December
  2026, 48 tables) `TUFF0100` starts with `DATA_PROV` and `OPM0100` with
  `DATA_REGOLAM`. Others list their columns alphabetically and so start with
  `DATA_OSS` too, followed by dimensions and values (`ENTE_SEGN`, `FENEC`,
  `VALORE`), with dates written `2020-12-31`: 34 of the 43 tables of `STASDP`, 26
  of 96 in `STACORIS` and 283 of 401 in `EXSTA` (25 December 2026; these three
  publications have no time-series table). Only the columns of a time-series
  table all have a dot in their name (`_is_time_series`). This is true of all 693
  tables of the eight publications looked at, but is read off the files, not taken
  from the manual; `STABOL`, `STAMEN`, `STAFINRA`, `STAATER`, `CFI`, `FPR`, `FPE`,
  `SDDS` and most of `FPI` were not looked at. `get_publication` leaves the other
  tables out with a warning; `get_observations`, where the user names the table,
  raises `ValueError`; `read_tables()` returns them as text.
- The legend lists such a table as `Multidimensional Cube`, with a code without
  dots (`TUFF0100`, `TSP00224_1700818`). `series` with only such codes raises
  `ValueError` (`_check_time_series`): they name no column, and an empty frame
  would look like missing data. Next to other codes they are named in a warning,
  because `list_series()` returns both kinds.

### CSV format

- UTF-8 without BOM, LF line ends, `;` separator, every field quoted.
- Data: `"DATA_OSS";"<series code>";...`, one row per date, **newest first**,
  dates `YYYY/MM/DD` at the **last day of the period** (monthly `2026/10/31`,
  annual `2025/12/31`; fortnightly, `FREQ` code `24`, on the 15th and the last
  day of the month, in `BOT0100` and `TAME0130`). `_period_start` moves months,
  quarters, half-years and years to their first day and keeps every other date:
  moving the fortnightly ones would add a second set of rows to stored files.
  Every series of a table is padded to the same dates with empty strings (`""`)
  before it starts and after it ends; the tidy frame leaves those out. History
  can be long (`TCCE0325` debt back to 1861).
- English exports use a decimal point (`3.73177`), Italian ones a decimal
  comma (`3,73177`). No thousands separators were seen (`3211587.2`), but only
  small Italian values were checked.
- No observation status in the data file, although the structure lists a
  `STATUS` attribute (`STATOSSERV` domain).
- Legend: header `Object Type;Code;Description` (Italian `Tipologia di
  oggetto;Codice;Descrizione`), rows `Publication`, `Key Family`, `Time
  series` (`Pubblicazione`, `Famiglia`, `Serie storica`), then two blank rows
  and a "General definitions" block. Headers and labels follow the language,
  so the client reads columns by position and stops at the first blank row.
  The key family name stays Italian in English exports ("Titoli di Stato
  Guida").
- Structure: `Cube;Variable;Description;Type;Domain;Domain values`, one row
  per series and variable. `Cube` holds the **series** code. Types `VC`
  (classification variable), `AT` (attribute), `MS` (measure). Useful
  variables: `FREQ` (`FREQUENZA`: `M`, `A`, ...), `UNMIS` (unit; an `AT` in
  `BMK0100`, absent as an `AT` but present as a key `VC` in some `FPI`
  series), `UNIT_MEASURE` (unit, domain `CL_UNIT`, instead of `UNMIS` in
  `SHI0100`; no series of the publications looked at has both), `SCALA` (`-2` =
  two decimals, `6` = millions, `99` = not known, in one series of `BMON0100`;
  `1` = ten in all of `IBF`, where it does not fit the values), `DESCRIPTION`
  (upper-case title). Ends with a blank row and a type legend.
- Domain: `Domain;Element;Description`; some descriptions stay Italian in
  English exports ("NORMALE").
- Series codes read `{publication}_{key family}.{FREQ}.{...}`.

### Error shapes

- An unknown code (`NOPE9999`) gets **HTTP 400** with an HTML page titled
  ":: Banca d'Italia | Risorsa Protetta ::", "Richiesta non Valida / Bad
  request ... The request not respect the HTTP protocol". The client builds
  every other path part, so 400 maps to `NotFoundError`.
- No 404, 429 or 5xx was seen.

### Not this client

- `https://a2a.bancaditalia.it/infostat/api/v1/sdmx/...` answered 404 (probed
  by the owner before this build); no SDMX web service of the bank was found,
  in the manual or elsewhere. Whether the ECB's SDMX service carries any BDS
  table was not checked; `pyecb-client` covers the ECB.
- `https://tassidicambio.bancaditalia.it/` (exchange rates) is a separate
  service with its own API, not covered here.

## Tests

- Never hit the network. HTTP is stubbed with `responses`, serving the
  trimmed recorded archives in `tests/fixtures/`. Register routes through
  `tests/conftest.py`'s `add_route` (code, fixture file or bytes, content,
  object type, language, status); unregistered URLs fail the test.
- `make_zip` builds a small synthetic archive in memory for layouts the
  fixtures lack (non-time-series tables, structure-only metadata).
- CLI tests drive `bancaditalia.cli.main([...])` with an argv list.
- `tests/conftest.py` loads `wrapkit.testing` (`pytest_plugins`); its autouse
  fixtures turn on `wrapkit_sleeps` (sleeps recorded, not slept; the clock
  moves only by them), `wrapkit_fresh_throttles` (fresh throttle state) and
  `isolated_home` (a temporary home directory); `cli_logger_fixture` undoes
  any CLI logging setup after each test.
- Add tests for every new behavior; keep coverage healthy.

## Dependencies

- Add runtime deps with `uv add <pkg>`; dev/typing deps go in the `dev`/`typing`
  groups in `pyproject.toml`.
- A dependency used only at runtime by pandas (e.g. `pyarrow`) must be added to
  `[tool.deptry.per_rule_ignores] DEP002`, since it is not imported directly.

## Citation and data terms

Keep `CITATION.cff` and the README citation in step with each release (the
author e-mail is the GitHub no-reply address), and keep the README "Data and
terms" section true: the MIT License covers the code only, the data are the
Banca d'Italia's under its general reuse conditions and the ESCB conditions
(credit the bank, do not modify; CC BY 4.0 only for the open-data catalogue),
and no data is shipped in the package (the sdist and wheel leave `tests/`
out). Credit the source in `tests/fixtures/NOTICE.md` for any new fixture, and
make its data values up.

## Git and releases

- Work on a branch (`feature/…`, `fix/…`, `chore/…`), open a PR, and squash-merge
  once CI is green. Reference issues with `Closes #N`.
- **Commit as the repo owner.** Do not skip hooks or bypass signing.
- **Releasing** (SemVer): after merging to `main`,
  1. move the `[Unreleased]` changelog items under a new `## [X.Y.Z] - <date>`
     section and update the compare links at the bottom;
  2. bump the version in **`pyproject.toml`**, **`CITATION.cff`** (`version` and
     `date-released`), **`src/bancaditalia/__init__.py`** (`__version__`), the
     README citation line, and **`uv.lock`** (`uv lock`);
  3. commit, push, wait for CI;
  4. `git tag -a vX.Y.Z` and `gh release create vX.Y.Z`.
- Releases publish to PyPI as `bancaditalia-client`: publishing a GitHub
  release runs `.github/workflows/publish.yml` (there is no manual trigger),
  which checks that the tag, `pyproject`, `CITATION` and `__version__` agree,
  then runs `uv build` and `uv publish` through PyPI Trusted Publishing (needs
  the Trusted Publisher and the `pypi` environment). Actions are pinned to
  commit SHAs; Dependabot keeps them current.
