"""Helpers shared by the statement parsers."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from argparse import ArgumentParser, RawDescriptionHelpFormatter
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

DATE_FORMATS = ("%m/%d/%y", "%m/%d/%Y", "%B %d, %Y", "%b %d, %Y", "%d-%b-%Y")
KIND_CHANGE_IN_VALUE = "change in value"

Row = Mapping[str, object]
Statement = tuple[str | None, Sequence[Row]]


def check_balances(
    text: str,
    pdf_path: Path,
    previous_balance_pattern: re.Pattern[str],
    new_balance_pattern: re.Pattern[str],
    rows: Sequence[Row],
) -> None:
    """
    Exit unless the rows' amounts take the previous balance to the new one.

    Args:
        text: The statement's text.
        pdf_path: The statement, for error messages.
        previous_balance_pattern: A pattern capturing the previous balance.
        new_balance_pattern: A pattern capturing the new balance.
        rows: The statement's rows, each with an amount.
    """
    previous_balance = search_or_exit(
        previous_balance_pattern,
        text,
        pdf_path,
        "the previous balance",
    )
    new_balance = search_or_exit(
        new_balance_pattern,
        text,
        pdf_path,
        "the new balance",
    )
    gap = (
        parse_amount(previous_balance.group(1))
        + sum((Decimal(str(row["amount"])) for row in rows), Decimal(0))
        - parse_amount(new_balance.group(1))
    )
    if gap != 0:
        raise SystemExit(
            f"{pdf_path}: transactions do not reconcile with the balances: "
            + f"{gap} unexplained"
        )


def collapse_whitespace(text: str) -> str:
    """
    Replace each run of whitespace with one space, trimming the ends.

    Args:
        text: The text to collapse.

    Returns:
        The collapsed text.
    """
    return " ".join(text.split())


def combine_changes_in_value(rows: Sequence[Row]) -> list[Row]:
    """
    Combine each account's changes in value within a quarter into one row.

    Args:
        rows: Parsed rows, some of kind `KIND_CHANGE_IN_VALUE`.

    Returns:
        The other rows, then the sums, each dated as the latest it combines.
    """
    totals: dict[tuple[object, int, int], tuple[str, Decimal]] = {}
    others: list[Row] = []
    for row in rows:
        if row.get("kind") != KIND_CHANGE_IN_VALUE:
            others.append(row)
            continue
        day = date.fromisoformat(str(row["date"]))
        account_quarter = (row.get("account"), day.year, (day.month - 1) // 3)
        latest, total = totals.get(account_quarter, ("", Decimal(0)))
        totals[account_quarter] = (
            max(latest, str(row["date"])),
            total + Decimal(str(row["amount"])),
        )
    return others + [
        {
            **({"account": account} if account is not None else {}),
            "date": latest,
            "kind": KIND_CHANGE_IN_VALUE,
            "amount": str(total),
        }
        for (account, _, _), (latest, total) in totals.items()
    ]


def extract_pdf_text(pdf_path: Path) -> str:
    """
    Extract a PDF's text as laid out on the page, exiting on failure.

    Args:
        pdf_path: The PDF to read.

    Returns:
        The text, with columns kept in place.
    """
    try:
        return subprocess.run(
            ["pdftotext", "-layout", str(pdf_path), "-"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except FileNotFoundError:
        raise SystemExit("pdftotext is not installed (it comes with poppler)")
    except subprocess.CalledProcessError as error:
        raise SystemExit(
            error.stderr.strip() or f"{pdf_path}: pdftotext failed"
        )


def label_with_account(
    statements: Sequence[Statement],
    account: str,
) -> list[Row]:
    """
    Put `account` on every row, exiting if the account numbers differ.

    Args:
        statements: Each statement's account number (or `None`) and rows.
        account: The ledger account to put on every row.

    Returns:
        The rows of every statement, labeled with `account`.
    """
    account_numbers = sorted(
        {
            account_number
            for account_number, _ in statements
            if account_number is not None
        }
    )
    if len(account_numbers) > 1:
        raise SystemExit(
            "the statements are for different accounts "
            + f"({', '.join(account_numbers)}); "
            + "run the parser once per account"
        )
    return [
        {"account": account, **row} for _, rows in statements for row in rows
    ]


def make_argument_parser(
    description: str | None,
    needs_account: bool,
) -> ArgumentParser:
    """
    Make a parser for the statement paths and, if needed, `--account`.

    Args:
        description: The help text, usually the script's docstring.
        needs_account: Whether to require `--account`.

    Returns:
        The parser.
    """
    parser = ArgumentParser(
        description=description,
        formatter_class=RawDescriptionHelpFormatter,
    )
    parser.add_argument("statements", nargs="+", type=Path)
    if needs_account:
        parser.add_argument(
            "--account",
            required=True,
            help="ledger account the statements are for",
        )
    return parser


def parse_amount(text: str) -> Decimal:
    """
    Read an amount such as `$1,234.56`, `- $52.76`, or `711.89-`.

    Args:
        text: The amount as printed.

    Returns:
        The amount, negative if it has a minus sign at either end.
    """
    compact = "".join(text.split()).replace("$", "").replace(",", "")
    is_negative = compact.startswith("-") or compact.endswith("-")
    magnitude = Decimal(compact.strip("-"))
    return -magnitude if is_negative else magnitude


def parse_date(text: str, source: Path) -> date:
    """
    Read a date in one of `DATE_FORMATS`, such as `9/1/26` or `15-Aug-2026`.

    Args:
        text: The date as printed.
        source: The file it came from, for error messages.

    Returns:
        The date.
    """
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            continue
    raise SystemExit(f"{source}: could not read the date {text!r}")


def parse_month_day(text: str, period_end: date) -> date:
    """
    Find the full date of an `MM/DD` in a period that may span two years.

    Args:
        text: The date as `MM/DD`; any year after it is ignored.
        period_end: The last day of the period.

    Returns:
        The date, in the year before `period_end` if its month is later.
    """
    month, day = (int(part) for part in text.split("/")[:2])
    year = period_end.year - 1 if month > period_end.month else period_end.year
    return date(year, month, day)


def run_parser(
    parse_statement: Callable[[Path], Statement],
    description: str | None,
    needs_account: bool = False,
) -> None:
    """
    Parse the statements named on the command line and print their rows.

    Args:
        parse_statement: Reads a PDF's account number (or `None`) and rows.
        description: The help text, usually the script's docstring.
        needs_account: Whether to label the rows with `--account`.
    """
    arguments = make_argument_parser(description, needs_account).parse_args()
    statements = [
        parse_statement(statement) for statement in arguments.statements
    ]
    rows = (
        label_with_account(statements, arguments.account)
        if needs_account
        else [row for _, rows in statements for row in rows]
    )
    write_json(combine_changes_in_value(rows))


def search_date(
    pattern: re.Pattern[str],
    text: str,
    pdf_path: Path,
    description: str,
) -> date:
    """
    Search text for a date, exiting if it is absent or unreadable.

    Args:
        pattern: A pattern capturing the date.
        text: The text to search.
        pdf_path: The statement, for error messages.
        description: What the pattern finds, for error messages.

    Returns:
        The date.
    """
    match = search_or_exit(pattern, text, pdf_path, description)
    return parse_date(match.group(1), pdf_path)


def search_or_exit(
    pattern: re.Pattern[str],
    text: str,
    pdf_path: Path,
    description: str,
) -> re.Match[str]:
    """
    Search text for a pattern, exiting if it is absent.

    Args:
        pattern: The pattern to search for.
        text: The text to search.
        pdf_path: The statement, for error messages.
        description: What the pattern finds, for error messages.

    Returns:
        The first match.
    """
    match = pattern.search(text)
    if match is None:
        raise SystemExit(f"{pdf_path}: could not find {description}")
    return match


def write_json(rows: Sequence[Row]) -> None:
    """
    Print rows as a JSON array with one compact object per line.

    Args:
        rows: The rows to print.
    """
    lines = ",\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    sys.stdout.write(f"[\n{lines}\n]\n")
