"""Compare the text in a CSV file with the values that a reader returns."""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from os import PathLike, fspath
from typing import Any

from csvintact.readers import READERS, ReaderError, Table, polars_string

LEADING_ZEROS = "leading-zeros"
TRAILING_ZEROS = "trailing-zeros"
PRECISION = "precision"
MISSING = "missing"
EXPONENT = "exponent"
PLUS_SIGN = "plus-sign"
ROUNDED = "rounded"
DATE_ORDER = "date-order"
BOOLEAN = "boolean"
TEXT = "text"
INT_AS_FLOAT = "int-as-float"

DESCRIPTIONS = {
    LEADING_ZEROS: "leading zeros removed",
    TRAILING_ZEROS: "zeros at the end removed",
    PRECISION: "digits changed",
    MISSING: "text read as a missing value",
    EXPONENT: "code read as a number with an exponent",
    PLUS_SIGN: "plus sign removed",
    ROUNDED: "decimals rounded",
    DATE_ORDER: "order of day, month and year guessed",
    BOOLEAN: "code read as true or false",
    TEXT: "text changed",
    INT_AS_FLOAT: "whole numbers read as decimals",
}

_INTEGER = re.compile(r"[+-]?\d+")
_ZEROS = re.compile(r"[+-]?0\d+(\.\d*)?")
_DECIMAL = re.compile(r"\d+\.(\d+)")
_EXPONENT = re.compile(r"\d+[eE]\d+")
_PHONE = re.compile(r"\+\d{7,}")
_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_DATE = re.compile(r"(\d{1,4})[-/. ](\d{1,2})[-/. ](\d{1,4})(?!\d)")

# Where the year, the month and the day are in a date
_DATE_ORDERS = [(0, 1, 2), (2, 1, 0), (2, 0, 1)]
# DuckDB reads these as true or false, but "F" can be a sex and "NO" is Norway
_BOOLEAN_CODES = {"t", "f", "no"}


class CheckError(Exception):
    """The file could not be checked."""


@dataclass
class Finding:
    """One kind of change in one column."""

    column: str
    kind: str
    count: int
    line: int
    before: str
    after: str

    @property
    def description(self) -> str:
        return DESCRIPTIONS[self.kind]

    @property
    def is_loss(self) -> bool:
        """False if the original text can still be worked out from the value."""
        return self.kind != INT_AS_FLOAT


@dataclass
class Report:
    path: str
    reader: str
    library: str
    rows: int
    findings: list[Finding] = field(default_factory=list)
    #: a call that reads the file without the changes, or None
    fix: str | None = None

    @property
    def losses(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.is_loss]

    def to_dict(self) -> dict[str, Any]:
        findings = [
            {**asdict(finding), "description": finding.description, "loss": finding.is_loss}
            for finding in self.findings
        ]
        return {
            "path": self.path,
            "reader": self.reader,
            "library": self.library,
            "rows": self.rows,
            "findings": findings,
            "fix": self.fix,
        }


@dataclass
class _Source:
    """The text of the file, by column."""

    columns: list[list[str]]
    lines: list[int]


def check(
    path: str | PathLike[str],
    reader: str = "pandas",
    *,
    sep: str = ",",
    encoding: str = "utf-8",
    missing: Iterable[str] = (),
) -> Report:
    """Read ``path`` with the default settings of ``reader`` and report changed values.

    ``missing`` lists texts, such as ``"N/A"``, that do mean a missing value in this
    file. They are not reported.
    """
    if reader not in READERS:
        raise CheckError(f"unknown reader {reader!r}, use one of: {', '.join(READERS)}")
    path = fspath(path)
    accepted = set(missing)
    source = _read_source(path, sep, encoding, reader)
    table = _read_table(reader, path, sep, encoding, {}, source)

    report = Report(path, reader, table.library, len(source.lines))
    report.findings = _compare(source, table, accepted)
    if report.findings:
        extra = _ARGUMENTS[reader](source, table, report.findings, accepted)
        # Only suggest a call that was tried on this file and that works
        try:
            fixed = _read_table(reader, path, sep, encoding, extra, source)
        except CheckError:
            return report
        # "NA" was a missing value between numbers, and still is if they are now text
        texts_lost = {finding.column for finding in report.findings if finding.kind == MISSING}
        remaining = [
            finding
            for finding in _compare(source, fixed, accepted)
            if finding.kind != MISSING or finding.column in texts_lost
        ]
        if not remaining:
            report.fix = _format_call(reader, path, sep, encoding, extra)
    return report


def _read_source(path: str, sep: str, encoding: str, reader: str) -> _Source:
    if encoding.lower().replace("_", "-") in ("utf-8", "utf8"):
        encoding = "utf-8-sig"  # the same, but skips a byte order mark
    rows: list[list[str]] = []
    lines: list[int] = []
    try:
        with open(path, newline="", encoding=encoding) as file:
            rows_in_file = csv.reader(file, delimiter=sep)
            header = next(rows_in_file, None)
            if not header:
                raise CheckError("the first line of the file must have the column names")
            # A blank line is a row with missing values for Polars. For DuckDB, it is one
            # only if the file has a single column.
            keep_blank_lines = reader == "polars" or (reader == "duckdb" and len(header) == 1)
            line = rows_in_file.line_num + 1
            for row in rows_in_file:
                start, line = line, rows_in_file.line_num + 1
                if not row:
                    if not keep_blank_lines:
                        continue
                    row = [""] * len(header)
                if len(row) != len(header):
                    raise CheckError(
                        f"line {start} has {len(row)} fields but the header has {len(header)}"
                    )
                rows.append(row)
                lines.append(start)
    except (OSError, UnicodeError, LookupError, csv.Error, TypeError) as error:
        raise CheckError(f"could not read {path}: {error}") from error
    columns = [list(column) for column in zip(*rows, strict=True)] or [[] for _ in header]
    return _Source(columns, lines)


def _read_table(
    reader: str, path: str, sep: str, encoding: str, extra: dict[str, Any], source: _Source
) -> Table:
    try:
        table = READERS[reader](path, sep, encoding, extra)
    except ReaderError as error:
        raise CheckError(str(error)) from error
    rows = len(table.columns[0]) if table.columns else 0
    if reader == "duckdb" and rows == len(source.lines) + 1:
        raise CheckError(
            f"{table.library} takes the line with the column names for data. "
            "Add header=True to your read_csv call"
        )
    if len(table.columns) != len(source.columns) or rows != len(source.lines):
        raise CheckError(
            f"{table.library} found {rows} rows and {len(table.columns)} columns, but the "
            f"file has {len(source.lines)} rows and {len(source.columns)} columns"
        )
    return table


def _compare(source: _Source, table: Table, accepted: set[str]) -> list[Finding]:
    findings = []
    for name, texts, values in zip(table.names, source.columns, table.columns, strict=True):
        found: dict[str, Finding] = {}
        for kind, row in _changes(texts, values, accepted):
            if kind in found:
                found[kind].count += 1
            else:
                value = values[row]
                after = "missing" if value is None else str(value)
                found[kind] = Finding(name, kind, 1, source.lines[row], texts[row], after)
        findings.extend(found.values())
    return findings


def _changes(
    texts: list[str], values: list[Any], accepted: set[str]
) -> Iterable[tuple[str, int]]:
    """Yield the kind of change and the row, for each changed value in a column."""
    present = [text for text, value in zip(texts, values, strict=True) if value is not None]
    # "NA" between numbers means a missing value. Between other texts it can be a real
    # one, such as the country code of Namibia.
    is_text = not present or any(isinstance(value, str) for value in values)
    # "1e5" next to "-2.5" is a measurement. In a column of "12E4" and "31E7" it is a code.
    is_measured = any("." in text or text.startswith("-") for text in present)
    is_whole = all(_INTEGER.fullmatch(text.strip()) for text in present)
    shortest = _shortest_decimals(present)
    words = {text.lower() for text in present}
    is_code = len(words) == 1 and words <= _BOOLEAN_CODES
    if any(isinstance(value, date) for value in values):
        for row in _ambiguous_dates(texts):
            yield DATE_ORDER, row

    for row, (text, value) in enumerate(zip(texts, values, strict=True)):
        if value is None:
            if is_text and text and text not in accepted:
                yield MISSING, row
        elif isinstance(value, str):
            if value != text:
                yield TEXT, row
        elif isinstance(value, bool):
            if is_code:
                yield BOOLEAN, row
        elif isinstance(value, (int, float)):
            text = text.strip()
            if _ZEROS.fullmatch(text):
                yield LEADING_ZEROS, row
            elif _INTEGER.fullmatch(text):
                if _PHONE.fullmatch(text):
                    yield PLUS_SIGN, row
                elif int(text) != value:
                    yield PRECISION, row
                elif isinstance(value, float) and is_whole:
                    yield INT_AS_FLOAT, row
            elif _EXPONENT.fullmatch(text) and not is_measured:
                yield EXPONENT, row
            elif isinstance(value, int) and _NUMBER.fullmatch(text) and Decimal(text) != value:
                yield ROUNDED, row
            elif shortest and text.endswith("0") and len(text.partition(".")[2]) > shortest:
                yield TRAILING_ZEROS, row


def _shortest_decimals(texts: list[str]) -> int:
    """Return the fewest decimals in a column of codes such as "3.9" and "3.10", or 0.

    Prices have the same number of decimals in each row ("2.50"), and numbers written by
    a program have no zeros at the end ("2.5"). A column that fits neither can hold
    codes, where "3.1" and "3.10" are different.
    """
    shortest = 0
    for text in texts:
        text = text.strip()
        if match := _DECIMAL.fullmatch(text):
            decimals = len(match[1])
            shortest = min(shortest, decimals) if shortest else decimals
        elif not _INTEGER.fullmatch(text) or text.startswith("-"):
            return 0  # negative numbers and exponents are measurements
    return shortest


def _ambiguous_dates(texts: list[str]) -> Iterable[int]:
    """Yield the rows with a date that is another day in another order.

    An order is only possible if it fits the whole column: one "25/04/2024" is enough to
    know that the day comes first.
    """
    dates = [(row, text) for row, text in enumerate(texts) if text]
    orders = [
        order for order in _DATE_ORDERS if all(_read_date(text, order) for _, text in dates)
    ]
    if len(orders) > 1:
        for row, text in dates:
            if len({_read_date(text, order) for order in orders}) > 1:
                yield row


def _read_date(text: str, order: tuple[int, int, int]) -> date | None:
    match = _DATE.match(text.strip())
    if not match:
        return None
    year, month, day = (match.group(position + 1) for position in order)
    if len(year) not in (2, 4) or len(day) > 2:
        return None
    try:
        return date(int(year) + (2000 if len(year) == 2 else 0), int(month), int(day))
    except ValueError:
        return None


def _pandas_arguments(
    source: _Source, table: Table, findings: list[Finding], accepted: set[str]
) -> dict[str, Any]:
    dtype: dict[str, str] = {}
    for finding in findings:
        if finding.kind == INT_AS_FLOAT:
            dtype.setdefault(finding.column, "Int64")
        elif finding.kind != MISSING:
            dtype[finding.column] = "str"
    arguments: dict[str, Any] = {"dtype": dtype} if dtype else {}

    kept_as_text = {finding.column for finding in findings if finding.kind == MISSING}
    if kept_as_text:
        # The texts that still mean a missing value, for each column
        na_values = {}
        for name, texts, values in zip(table.names, source.columns, table.columns, strict=True):
            tokens = {
                text
                for text, value in zip(texts, values, strict=True)
                if value is None and (name not in kept_as_text or text in accepted)
            }
            na_values[name] = sorted(tokens | {""})
        arguments["keep_default_na"] = False
        same = all(tokens == [""] for tokens in na_values.values())
        arguments["na_values"] = [""] if same else na_values
    return arguments


def _polars_arguments(
    source: _Source, table: Table, findings: list[Finding], accepted: set[str]
) -> dict[str, Any]:
    return {"schema_overrides": {finding.column: polars_string() for finding in findings}}


def _duckdb_arguments(
    source: _Source, table: Table, findings: list[Finding], accepted: set[str]
) -> dict[str, Any]:
    return {"dtype": {finding.column: "VARCHAR" for finding in findings}}


_ARGUMENTS = {
    "pandas": _pandas_arguments,
    "polars": _polars_arguments,
    "duckdb": _duckdb_arguments,
}
_MODULES = {"pandas": "pd", "polars": "pl", "duckdb": "duckdb"}


def _format_call(reader: str, path: str, sep: str, encoding: str, extra: dict[str, Any]) -> str:
    arguments = dict(extra)
    if encoding != "utf-8":
        arguments = {"encoding": encoding, **arguments}
    if sep != ",":
        arguments = {"separator" if reader == "polars" else "sep": sep, **arguments}
    lines = [f"{_MODULES[reader]}.read_csv(", f"    {path!r},"]
    lines += [f"    {name}={value!r}," for name, value in arguments.items()]
    return "\n".join([*lines, ")"])
