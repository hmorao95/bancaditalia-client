# bancaditalia-client

A typed Python wrapper around the export service of the Banca d'Italia
[statistical database](https://www.bancaditalia.it/statistiche/basi-dati/bds/)
(BDS).

It fetches statistical tables and whole publications with their legend,
structure and domains, and returns tidy [pandas](https://pandas.pydata.org/)
DataFrames (`date`, `table`, `series_code`, `description`, `value`, `unit`),
with a series filter, date bounds, a wide pivot, CSV/Excel/Parquet export,
incremental updates and a [python-fire](https://github.com/google/python-fire)
command line. Descriptions come in English or Italian. No API key is required.

```python
from bancaditalia import BdIClient

with BdIClient(lang="en") as client:
    client.list_series("BMK0100")  # benchmark government bond yields
    client.get_observations("BMK0100", start="2020")
```

The import name is `bancaditalia`; the distribution is `bancaditalia-client`.

```{toctree}
:maxdepth: 2
:caption: Guide

installation
usage
```

```{toctree}
:maxdepth: 2
:caption: Reference

api
glossary
changelog
```
