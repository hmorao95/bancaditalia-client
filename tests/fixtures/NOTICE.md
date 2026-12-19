# Test fixtures: source and terms

These files are built from answers of the Banca d'Italia statistical database
export service (`https://a2a.bancaditalia.it/infostat/dataservices/export`),
recorded on 11 December 2026 for this package's tests, trimmed, and with every
data value replaced by a made-up one (19 December 2026):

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

Trimming removed whole rows and archive members only. In every data table
(`*_DATA.csv` and the `TIMESERIES-MULTICUBE` data files, including those
nested in `FPI_DATA.zip`), each value was then replaced with a made-up number
of the same sign, order of magnitude, number of decimals and decimal
separator; dates, series codes and empty cells are unchanged. These values are
not Banca d'Italia statistics. The legend, structure and domain files (codes,
descriptions, units) are kept as received. The archives were rewritten, so
their bytes differ from the service's.

Made up, not recorded: the web-firewall rejection page (`BLOCKED_PAGE` in
`tests/conftest.py`, the usual F5 wording, no real support ID) and the small
archives `make_zip` builds in the tests.

Source of the layout, codes and descriptions: Banca d'Italia, Base dati
statistica (BDS), <https://www.bancaditalia.it/statistiche/basi-dati/bds/>.
They are reused under the bank's general reuse conditions
(<https://www.bancaditalia.it/footer/copyright/>, "Statistical data"; read
19 December 2026): credited, reproduced accurately, and marked here as
adapted (rows removed, values replaced). This adapted version is not the
Banca d'Italia's and is not endorsed by it. The fixtures are kept for the
tests only and are left out of the published package.

Earlier commits (from 11 December 2026 up to this change, including the
v0.2.0 tag) held the trimmed archives with the real values as received.
