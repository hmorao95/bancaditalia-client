"""This module runs the ``bancaditalia`` command-line interface with ``python -m bancaditalia``."""

from __future__ import annotations  # For postponed evaluation of annotations

from bancaditalia.cli import cli  # For the console-script entry point

if __name__ == "__main__":
    cli()
