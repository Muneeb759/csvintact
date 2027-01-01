"""Read a CSV file with a dataframe library and return plain Python values."""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class ReaderError(Exception):
    """The library is missing, or it could not read the file."""


@dataclass
class Table:
    """What the library returned. Missing values are None."""

    names: list[str]
    columns: list[list[Any]]
    library: str


class Code:
    """An argument value that is printed as code, such as ``pl.String``."""

    def __init__(self, text: str, value: Any) -> None:
        self.text = text
        self.value = value

    def __repr__(self) -> str:
        return self.text


def _unwrap(value: Any) -> Any:
    if isinstance(value, Code):
        return value.value
    if isinstance(value, dict):
        return {key: _unwrap(item) for key, item in value.items()}
    return value


def read_pandas(path: str, sep: str, encoding: str, extra: dict[str, Any]) -> Table:
    try:
        import pandas as pd
    except ImportError as error:
        raise ReaderError("pandas is not installed") from error
    try:
        with warnings.catch_warnings():
            # A column with mixed types is compared value by value, so it needs no warning
            warnings.simplefilter("ignore", pd.errors.DtypeWarning)
            frame = pd.read_csv(path, sep=sep, encoding=encoding, **_unwrap(extra))
    except Exception as error:
        raise ReaderError(f"pandas could not read the file: {error}") from error
    columns = []
    for position in range(frame.shape[1]):
        series = frame.iloc[:, position]
        columns.append(
            [
                None if missing else value
                for value, missing in zip(series.tolist(), series.isna().tolist(), strict=True)
            ]
        )
    return Table([str(name) for name in frame.columns], columns, f"pandas {pd.__version__}")


def read_polars(path: str, sep: str, encoding: str, extra: dict[str, Any]) -> Table:
    try:
        import polars as pl
    except ImportError as error:
        raise ReaderError("Polars is not installed") from error
    if encoding.lower().replace("_", "-") in ("utf-8", "utf8", "utf-8-sig"):
        encoding = "utf8"
    try:
        frame = pl.read_csv(path, separator=sep, encoding=encoding, **_unwrap(extra))
    except Exception as error:
        message = str(error).strip().splitlines()[0]
        raise ReaderError(f"Polars could not read the file: {message}") from error
    columns = [column.to_list() for column in frame.get_columns()]
    return Table(frame.columns, columns, f"Polars {pl.__version__}")


def read_duckdb(path: str, sep: str, encoding: str, extra: dict[str, Any]) -> Table:
    try:
        import duckdb
    except ImportError as error:
        raise ReaderError("DuckDB is not installed") from error
    if encoding.lower().replace("_", "-") not in ("utf-8", "utf8", "utf-8-sig"):
        raise ReaderError("duckdb.read_csv only reads UTF-8 files")
    try:
        with duckdb.connect() as connection:
            relation = connection.read_csv(path, sep=sep, **extra)
            names = relation.columns
            # Older versions need another package to return these as Python values
            selected = [
                f"epoch_us({quoted})" if str(kind) == "TIMESTAMP WITH TIME ZONE" else quoted
                for quoted, kind in zip(map(_quote, names), relation.types, strict=True)
            ]
            rows = relation.project(", ".join(selected)).fetchall()
    except Exception as error:
        message = str(error).strip().splitlines()[0]
        raise ReaderError(f"DuckDB could not read the file: {message}") from error
    columns = [list(column) for column in zip(*rows, strict=True)] or [[] for _ in names]
    return Table(names, columns, f"DuckDB {duckdb.__version__}")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def polars_string() -> Code:
    import polars as pl

    return Code("pl.String", pl.String)


READERS: dict[str, Callable[[str, str, str, dict[str, Any]], Table]] = {
    "pandas": read_pandas,
    "polars": read_polars,
    "duckdb": read_duckdb,
}
