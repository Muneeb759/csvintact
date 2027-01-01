"""Command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

import csvintact
from csvintact.compare import CheckError, Report, check
from csvintact.readers import READERS


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="csvintact",
        description="Find the values that pandas, Polars or DuckDB silently change "
        "when they read a CSV file.",
        epilog="Exit code: 0 if nothing is lost, 1 if values are lost, "
        "2 if a file could not be checked.",
    )
    parser.add_argument("files", nargs="+", metavar="FILE", help="CSV file with a header line")
    parser.add_argument("--reader", choices=list(READERS), default="pandas")
    parser.add_argument("--sep", default=",", help="field separator (default: ',')")
    parser.add_argument("--encoding", default="utf-8")
    parser.add_argument(
        "--missing",
        action="append",
        default=[],
        metavar="TEXT",
        help="text that does mean a missing value in this file, such as N/A (repeatable)",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--version", action="version", version=csvintact.__version__)
    return parser


def _format(report: Report) -> str:
    title = f"{report.path} ({report.library}, {report.rows} rows)"
    if not report.findings:
        return f"{title}\n  OK: every value is kept"
    width = max(len(finding.column) for finding in report.findings)
    lines = [title]
    for finding in report.findings:
        label = "LOST" if finding.is_loss else "NOTE"
        lines.append(
            f"  {label}  {finding.column:<{width}}  {finding.description}: "
            f"{finding.count}x, first on line {finding.line}: "
            f"{finding.before!r} -> {finding.after}"
        )
    if report.fix:
        lines += ["", "This call was tried on the file and keeps these values:", "", report.fix]
    else:
        lines += ["", "No setting was found that keeps all of these values."]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    reports, failed = [], False
    for path in arguments.files:
        try:
            report = check(
                path,
                arguments.reader,
                sep=arguments.sep.replace("\\t", "\t"),
                encoding=arguments.encoding,
                missing=arguments.missing,
            )
        except CheckError as error:
            print(f"csvintact: {path}: {error}", file=sys.stderr)
            failed = True
            continue
        reports.append(report)
    if arguments.json:
        print(json.dumps([report.to_dict() for report in reports], indent=2))
    elif reports:
        print("\n\n".join(_format(report) for report in reports))
    if failed:
        return 2
    return 1 if any(report.losses for report in reports) else 0
