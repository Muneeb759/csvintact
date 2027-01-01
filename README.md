# csvintact

[![Tests](https://github.com/Muneeb759/csvintact/actions/workflows/test.yml/badge.svg)](https://github.com/Muneeb759/csvintact/actions/workflows/test.yml)

Find the values that pandas, Polars or DuckDB silently change when they read your CSV file.

`pd.read_csv` guesses the type of each column. When the guess is wrong, there is no error:
the zip code `00501` becomes `501`, the country code `NA` (Namibia) becomes a missing value,
and a long ID can get different last digits. You often notice it much later, when a join
finds no match.

csvintact reads the file with the library you use, compares each value with the text in the
file, and shows what changed. It then suggests a `read_csv` call that keeps the values, and
tries that call on your file before it shows it.

## Install

It isn't on PyPI yet. Install it from GitHub, in the environment that has pandas, Polars or DuckDB:

```
pip install git+https://github.com/Muneeb759/csvintact
```

It needs Python 3.10 or newer, and pandas 2.0, Polars 1.0 or DuckDB 1.2, or a newer version
of them. It has no other dependencies.

## Example

[`customers.csv`](examples/customers.csv):

```
customer_id,name,country,zip,phone,orders,balance
9007199254740993,Amina,NA,00501,+923001234567,3,10.50
9007199254740995,Sara,US,02134,+923011234567,,N/A
,Bilal,PK,75500,+923021234567,12,7.25
```

```
$ csvintact customers.csv
customers.csv (pandas 3.1.2, 3 rows)
  LOST  customer_id  digits changed: 2x, first on line 2: '9007199254740993' -> 9007199254740992.0
  LOST  country      text read as a missing value: 1x, first on line 2: 'NA' -> missing
  LOST  zip          leading zeros removed: 2x, first on line 2: '00501' -> 501
  LOST  phone        plus sign removed: 3x, first on line 2: '+923001234567' -> 923001234567
  NOTE  orders       whole numbers read as decimals: 2x, first on line 2: '3' -> 3.0

This call was tried on the file and keeps these values:

pd.read_csv(
    'customers.csv',
    dtype={'customer_id': 'str', 'zip': 'str', 'phone': 'str', 'orders': 'Int64'},
    keep_default_na=False,
    na_values={'customer_id': [''], 'name': [''], 'country': [''], 'zip': [''], 'phone': [''], 'orders': [''], 'balance': ['', 'N/A']},
)
```

Polars makes fewer changes to the same file:

```
$ csvintact customers.csv --reader polars
customers.csv (Polars 2.2.0, 3 rows)
  LOST  zip  leading zeros removed: 2x, first on line 2: '00501' -> 501

This call was tried on the file and keeps these values:

pl.read_csv(
    'customers.csv',
    schema_overrides={'zip': pl.String},
)
```

### DuckDB

DuckDB keeps the zip codes, but it guesses more types, such as dates and true or false.
[`parcels.csv`](examples/parcels.csv):

```
parcel,shipped,country,shelf,app_version
1,03/04/2024,NO,12E4,3.9
2,05/06/2024,NO,31E7,3.10
```

```
$ csvintact parcels.csv --reader duckdb
parcels.csv (DuckDB 2.0.1, 2 rows)
  LOST  shipped      order of day, month and year guessed: 2x, first on line 2: '03/04/2024' -> 2024-04-03
  LOST  country      code read as true or false: 2x, first on line 2: 'NO' -> False
  LOST  shelf        code read as a number with an exponent: 2x, first on line 2: '12E4' -> 120000.0
  LOST  app_version  zeros at the end removed: 1x, first on line 3: '3.10' -> 3.1

This call was tried on the file and keeps these values:

duckdb.read_csv(
    'parcels.csv',
    dtype={'shipped': 'VARCHAR', 'country': 'VARCHAR', 'shelf': 'VARCHAR', 'app_version': 'VARCHAR'},
)
```

It also takes the type of a column from the first 20,480 rows. If they are all whole numbers,
a `3.7` further down is read as `4`, without an error. csvintact compares every row, so it
reports that too.

## What it reports

| Kind | Example | Read as |
| --- | --- | --- |
| `leading-zeros` | `00501`, or the ICD-9 code `003.1` | `501`, `3.1` |
| `trailing-zeros` | the version `3.10` in a column with `3.9` | `3.1` |
| `precision` | `9007199254740993` in a column with a blank | `9007199254740992.0` |
| `missing` | `NA` or `None` in a text column | missing value |
| `exponent` | the part number `12E4` | `120000.0` |
| `plus-sign` | `+923001234567` | `923001234567` |
| `rounded` | `3.7`, far down in a column of whole numbers (DuckDB) | `4` |
| `date-order` | `03/04/2024`, if no date in the column shows the order (DuckDB) | `2024-04-03` |
| `boolean` | `NO` or `F`, if the column has no other value (DuckDB) | `False` |
| `text` | any other change to a text | |
| `int-as-float` | `3` in a column with a blank | `3.0` |

`int-as-float` is only a note, because the original text can still be worked out. The others
are losses.

Some cases depend on what the data means:

- `NA` in a column of numbers is taken as a missing value, and is not reported.
- `NA` in a text column is reported. If a text does mean "missing" in your file, say so with
  `--missing "N/A"`.
- `3.10` is reported if another value has fewer digits after the point, such as `3.9`. It
  is not reported if all of them have the same number, as in prices, or if the column has
  negative numbers or exponents.
- `03/04/2024` is not reported if the column also has a date such as `25/04/2024`, because
  then only one order is possible.
- `1e5` is taken as a measurement if the column also has decimals or negative numbers.

## In scripts and CI

The exit code is 0 if nothing is lost, 1 if values are lost, and 2 if a file could not be
checked. `--json` prints the result as JSON. Use `--sep` and `--encoding` for other formats.

From Python:

```python
from csvintact import check

report = check("customers.csv", reader="pandas", missing=["N/A"])
for finding in report.losses:
    print(finding.column, finding.kind, finding.count, finding.line)
print(report.fix)
```

## Limits

- It checks the default settings of the reader, plus the separator and encoding you give.
- The first line must have the column names, and each line must have the same number of fields.
- The whole file is read into memory. A file with 1 million rows and 5 columns took about 10
  seconds.
- Decimals with more digits than a 64-bit float can hold are not reported.
- With DuckDB, it checks `duckdb.read_csv` from Python, which only reads UTF-8 files. Times with
  a time zone are not compared.
- It doesn't check how Excel opens a file.

## Development

```
pip install -e ".[dev]"
python -m pytest
ruff check . && ruff format --check .
```

## License

MIT
