# Changelog

## 0.1.0 (unreleased)

First version.

- Compare the text of a CSV file with the values that pandas or Polars returns, and report
  leading zeros, digits, plus signs and codes that are lost, and text that is read as a
  missing value.
- Suggest a `read_csv` call that keeps the values. The call is tried on the file first.
- Command line tool with text and JSON output, and a Python function.
