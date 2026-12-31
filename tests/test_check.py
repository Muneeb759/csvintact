import json

import pandas as pd
import polars as pl
import pytest

from csvintact import CheckError, check
from csvintact.cli import main


@pytest.fixture
def write(tmp_path):
    def _write(text, encoding="utf-8"):
        path = tmp_path / "data.csv"
        path.write_bytes(text.encode(encoding))
        return str(path)

    return _write


def kinds(report):
    return {(finding.column, finding.kind): finding.count for finding in report.findings}


def run_fix(report):
    """Run the suggested call as a user would after pasting it."""
    return eval(report.fix, {"pd": pd, "pl": pl})


@pytest.mark.parametrize("reader", ["pandas", "polars"])
def test_clean_file(write, reader):
    path = write("id,name,price,ok\n1,Amina,2.50,true\n2,Bilal,-3,false\n")
    report = check(path, reader)
    assert report.findings == []
    assert report.fix is None
    assert report.rows == 2


@pytest.mark.parametrize("reader", ["pandas", "polars"])
def test_leading_zeros(write, reader):
    report = check(write('zip,n\n00501,0\n"02134",10\n75500,7\n'), reader)
    assert kinds(report) == {("zip", "leading-zeros"): 2}
    assert (report.findings[0].line, report.findings[0].before) == (2, "00501")
    assert list(run_fix(report)["zip"]) == ["00501", "02134", "75500"]


def test_large_integers_with_a_blank(write):
    path = write("id,n\n9007199254740993,1\n,2\n")
    report = check(path)
    assert kinds(report) == {("id", "precision"): 1}
    assert run_fix(report)["id"][0] == "9007199254740993"
    # Polars has integers with missing values, so it keeps them
    assert check(path, "polars").findings == []


def test_text_read_as_missing(write):
    path = write("country,n\nUS,1\nNA,2\n,3\n")
    report = check(path)
    assert kinds(report) == {("country", "missing"): 1}
    frame = run_fix(report)
    assert frame["country"][1] == "NA"
    assert frame["country"].isna().tolist() == [False, False, True]


def test_missing_token_between_numbers_is_not_reported(write):
    assert check(write("price\n1.5\nNA\n2.5\n")).findings == []


def test_fix_keeps_missing_tokens_of_number_columns(write):
    report = check(write("country,price\nNA,1.5\nUS,N/A\n"))
    frame = run_fix(report)
    assert frame["country"].tolist() == ["NA", "US"]
    assert frame["price"].dtype == "float64"
    assert frame["price"].isna().tolist() == [False, True]


def test_missing_token_in_a_code_column(write):
    report = check(write("zip\n00501\nNA\n"))
    assert kinds(report) == {("zip", "leading-zeros"): 1}
    assert run_fix(report)["zip"].isna().tolist() == [False, True]


def test_accepted_missing_text(write):
    path = write("country\nUS\nNA\nN/A\n")
    report = check(path, missing=["N/A"])
    assert kinds(report) == {("country", "missing"): 1}
    frame = run_fix(report)
    assert frame["country"][1] == "NA"
    assert frame["country"].isna().tolist() == [False, False, True]


@pytest.mark.parametrize("reader", ["pandas", "polars"])
def test_leading_zeros_of_decimal_codes(write, reader):
    report = check(write("icd9,n\n003.1,0.5\n427.3,0.25\n"), reader)
    assert kinds(report) == {("icd9", "leading-zeros"): 1}
    assert list(run_fix(report)["icd9"]) == ["003.1", "427.3"]


@pytest.mark.parametrize("reader", ["pandas", "polars"])
def test_trailing_zeros_of_version_numbers(write, reader):
    report = check(write("python\n3.9\n3.10\n3.11\n3.1\n"), reader)
    assert kinds(report) == {("python", "trailing-zeros"): 1}
    assert (report.findings[0].before, report.findings[0].after) == ("3.10", "3.1")
    assert list(run_fix(report)["python"]) == ["3.9", "3.10", "3.11", "3.1"]


@pytest.mark.parametrize(
    "values",
    [
        ["2.50", "10.00", "7.25"],  # the same number of decimals, as in prices
        ["3", "3.50", "2.25"],
        ["2.5", "1.75", "1.0", "20"],  # no zeros at the end, as programs write them
        ["-2.5", "2.50"],  # codes have no minus sign
        ["2.5", "2.50", "1e-05"],
    ],
)
@pytest.mark.parametrize("reader", ["pandas", "polars"])
def test_trailing_zeros_of_measurements_are_not_reported(write, reader, values):
    assert check(write("\n".join(["x", *values, ""])), reader).findings == []


@pytest.mark.parametrize("reader", ["pandas", "polars"])
def test_exponent_codes(write, reader):
    report = check(write("part,size\n12E4,1e5\n31E7,-2.5\n"), reader)
    # "1e5" next to "-2.5" is a measurement
    assert kinds(report) == {("part", "exponent"): 2}
    assert list(run_fix(report)["part"]) == ["12E4", "31E7"]


def test_plus_sign_of_phone_numbers(write):
    report = check(write("phone,change\n+923001234567,+5\n+923011234567,-3\n"))
    assert kinds(report) == {("phone", "plus-sign"): 2}
    assert run_fix(report)["phone"][0] == "+923001234567"


def test_whole_numbers_with_a_blank_are_a_note(write):
    report = check(write("orders,price\n3,3\n,2.5\n"))
    assert kinds(report) == {("orders", "int-as-float"): 1}
    assert report.losses == []
    assert run_fix(report)["orders"].dtype == "Int64"


def test_column_with_mixed_types(write):
    # pandas reads large files in parts, so the same text can become 7 and "007"
    path = write("a\n" + "007\n" * 600_000 + "abc\n")
    report = check(path)
    assert 0 < report.findings[0].count < 600_000
    assert set(run_fix(report)["a"]) == {"007", "abc"}


def test_line_numbers_count_line_breaks_in_fields(write):
    report = check(write('note,zip\n"two\nlines",10\n\nx,007\n'))
    assert report.findings[0].line == 5


def test_separator_and_encoding(write):
    path = write("città;cap\nForlì;00118\n", encoding="latin-1")
    report = check(path, sep=";", encoding="latin-1")
    frame = run_fix(report)
    assert frame["cap"].tolist() == ["00118"]
    assert frame["città"].tolist() == ["Forlì"]


@pytest.mark.parametrize("reader", ["pandas", "polars"])
def test_byte_order_mark(write, reader):
    report = check(write("zip\n007\n", encoding="utf-8-sig"), reader)
    assert kinds(report) == {("zip", "leading-zeros"): 1}


@pytest.mark.parametrize(
    "text, message",
    [("", "column names"), ("a,b\n1,2\n1,2,3\n", "line 3 has 3 fields but the header has 2")],
)
def test_file_that_cannot_be_checked(write, text, message):
    with pytest.raises(CheckError, match=message):
        check(write(text))


def test_unknown_reader(write):
    with pytest.raises(CheckError, match="unknown reader"):
        check(write("a\n1\n"), "excel")


def test_command_line(write, capsys):
    path = write("zip\n00501\n")
    assert main([path]) == 1
    output = capsys.readouterr().out
    assert "leading zeros removed: 1x, first on line 2: '00501' -> 501" in output
    assert "dtype={'zip': 'str'}" in output

    assert main([path, "--json"]) == 1
    (result,) = json.loads(capsys.readouterr().out)
    assert result["findings"][0]["kind"] == "leading-zeros"

    assert main([write("a\n1\n")]) == 0
    assert "OK: every value is kept" in capsys.readouterr().out

    assert main(["no-such-file.csv"]) == 2
    assert "no-such-file.csv" in capsys.readouterr().err
