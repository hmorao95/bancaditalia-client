# Installation

Requires Python 3.12 or newer.

```bash
uv add bancaditalia-client
# or
pip install bancaditalia-client
```

To work on the package itself, clone it and let uv create the environment:

```bash
git clone https://github.com/hmorao95/bancaditalia-client.git
cd bancaditalia-client
uv sync
uv run bancaditalia series BMK0100
```

## Optional extras

`as_polars=True` needs [polars](https://pola.rs/), an optional extra:

```bash
uv add "bancaditalia-client[polars]"
# or
pip install "bancaditalia-client[polars]"
```

`pyarrow` (Parquet export) is a regular dependency; Excel export uses
`openpyxl`, which comes with `wrapkit`.

## No API key

The export service is public: no key, registration or other secret is
needed, for live use or for the test suite.

## Building these docs

```bash
uv run --group docs sphinx-build docs docs/_build/html
```

Then open `docs/_build/html/index.html`.
