# Changelog

## 0.1.0 (unreleased)

First version.

- Compare the text of a CSV file with the values that pandas, Polars or DuckDB returns, and report
  leading zeros, digits, plus signs and codes that are lost, and text that is read as a
  missing value.
- Report codes with a decimal point that lose zeros: `3.10` read as `3.1` in a column of
  version numbers, and `003.1` read as `3.1`.
- Check how DuckDB reads a file, with `--reader duckdb`. It also reports decimals that are
  rounded to whole numbers, dates whose order is a guess, and codes such as `NO` that are
  read as true or false.
- Suggest a `read_csv` call that keeps the values. The call is tried on the file first.
- Command line tool with text and JSON output, and a Python function.
