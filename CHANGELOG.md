# Changelog

## 0.1.0 (unreleased)

First version.

- Compare the text of a CSV file with the values that pandas or Polars returns, and report
  leading zeros, digits, plus signs and codes that are lost, and text that is read as a
  missing value.
- Report codes with a decimal point that lose zeros: `3.10` read as `3.1` in a column of
  version numbers, and `003.1` read as `3.1`.
- Suggest a `read_csv` call that keeps the values. The call is tried on the file first.
- Command line tool with text and JSON output, and a Python function.
