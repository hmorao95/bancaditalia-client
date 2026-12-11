# Test fixtures: source and terms

These files are answers of the Banca d'Italia statistical database export
service (`https://a2a.bancaditalia.it/infostat/dataservices/export`), recorded
on 11 December 2026 for this package's tests, and trimmed:

| File | Request | Trimmed |
|---|---|---|
| `bmk0100_all_en.zip` | `EN/CSV/ALL/CUBE/BANKITALIA/DIFF/BMK0100` | data rows before January 2025 removed |
| `bmk0100_all_it.zip` | `IT/CSV/ALL/CUBE/BANKITALIA/DIFF/BMK0100` | data rows before January 2025 removed |
| `bmk0100_data_en.zip` | `EN/CSV/DATA/CUBE/BANKITALIA/DIFF/BMK0100` | data rows before January 2025 removed |
| `bmk0100_legend_en.zip` | `EN/CSV/LEGEND/CUBE/BANKITALIA/DIFF/BMK0100` | no |
| `bmk0100_structure_en.zip` | `EN/CSV/STRUCTURE/CUBE/BANKITALIA/DIFF/BMK0100` | no |
| `bmk0100_domain_en.zip` | `EN/CSV/DOMAIN/CUBE/BANKITALIA/DIFF/BMK0100` | no |
| `fpi_all_en.zip` | `EN/CSV/ALL/PUBLICATION/BANKITALIA/DIFF/FPI` | only tables `TCCE0325` (rows from October 2025) and `TCCE0400` (rows from 2016) kept in `FPI_DATA.zip`; legend, structure and domains whole |
| `fpi_legend_en.zip` | `EN/CSV/LEGEND/PUBLICATION/BANKITALIA/DIFF/FPI` | no |
| `error_400.html` | `EN/CSV/DATA/CUBE/BANKITALIA/DIFF/NOPE9999` (no such table; HTTP 400) | no |

Trimming removed whole rows and archive members only: every value, code,
description, file name and timestamp that remains is as received. The
archives were rewritten to hold the trimmed files, so their bytes differ from
the service's.

Made up, not recorded: the web-firewall rejection page (`BLOCKED_PAGE` in
`tests/conftest.py`, the usual F5 wording, no real support ID) and the small
archives `make_zip` builds in the tests.

Source: Banca d'Italia, Base dati statistica (BDS),
<https://www.bancaditalia.it/statistiche/basi-dati/bds/>. The bank's
[copyright and reuse notice](https://www.bancaditalia.it/footer/copyright/)
(read 11 December 2026) releases its statistical data under the Creative
Commons Attribution 4.0 International licence (CC BY 4.0,
<https://creativecommons.org/licenses/by/4.0/>). Changes: rows removed as
listed above. The fixtures are kept for the tests only and are left out of
the published package.
