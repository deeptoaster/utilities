#!/usr/bin/env python3
"""
Format ledger rows as TSV to paste into the Transactions sheet.

Usage:
    format_ledger_rows.py {expenses,income,transfers} ROWS.json --first-row N
        [--first-column B]

`ROWS.json` is a list of objects with the keys `date` (such as `2026-09-25`),
`debit`, and `credit`, plus these for each ledger:

- `expenses`: `category`, `total`, `tax_rate` (such as `0.08875`), and
  optionally `tax` (the exact amount from a receipt), `cash_back` (a
  percentage), and `is_date_night` (`true` for a date night)
- `income`: `subtotal` or `total`, and optionally `tax` (0 by default)
- `transfers`: `total`, and optionally `cash_back`

Amounts should be given as strings so that they are read exactly. The accounts
referenced by the output are listed on stderr.
"""

from __future__ import annotations

import json
import sys
from argparse import ArgumentParser, RawDescriptionHelpFormatter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import (
    ROUND_DOWN,
    ROUND_HALF_UP,
    ROUND_UP,
    Decimal,
    InvalidOperation,
)

CENT = Decimal("0.01")
LEDGER_ACCOUNT_KEYS = {
    "expenses": ["credit"],
    "income": ["debit"],
    "transfers": ["debit", "credit"],
}
LEDGER_COLUMNS = {
    "expenses": [
        "Date",
        "Debit account",
        "Credit account",
        "Category",
        "Subtotal",
        "Tax",
        "Total",
        "Cash back",
    ],
    "income": [
        "Date",
        "Debit account",
        "Credit account",
        "Subtotal",
        "Tax",
        "Total",
    ],
    "transfers": [
        "Date",
        "Debit account",
        "Credit account",
        "Total",
        "Cash back",
    ],
}
LEDGER_FIRST_COLUMNS = {"expenses": "B", "income": "K", "transfers": "R"}

InputRow = Mapping[str, str | bool]
Row = dict[str, str]


@dataclass
class TaxSplit:
    """
    A total split into subtotal and tax.

    Attributes:
        subtotal: The total less tax.
        tax: The tax.
        is_formula_safe: Whether the Tax cell can be a `ROUND` formula.
    """

    subtotal: Decimal
    tax: Decimal
    is_formula_safe: bool


def round_cents(
    value: Decimal | str,
    rounding: str = ROUND_HALF_UP,
) -> Decimal:
    """
    Round an amount to the cent.

    Args:
        value: The amount.
        rounding: A decimal rounding mode, half up by default.

    Returns:
        The rounded amount.
    """
    return Decimal(value).quantize(CENT, rounding=rounding)


def is_formula_safe(
    subtotal: Decimal,
    tax: Decimal,
    tax_rate: Decimal,
) -> bool:
    """
    Check whether `ROUND(subtotal * tax_rate, 2)` reproduces the tax.

    Args:
        subtotal: The subtotal.
        tax: The tax to reproduce.
        tax_rate: The tax rate, such as `0.08875`.

    Returns:
        Whether the formula gives the tax without a half-cent tie.
    """
    exact_tax = subtotal * tax_rate
    is_tie = abs(exact_tax * 100) % 1 == Decimal("0.5")
    return tax_rate != 0 and round_cents(exact_tax) == tax and not is_tie


def split_total(
    total: Decimal | str,
    tax_rate: Decimal | str,
    tax: Decimal | str | None = None,
) -> TaxSplit:
    """
    Split a total into subtotal and tax (see **Tax** in `SKILL.md`).

    Args:
        total: The total, including tax.
        tax_rate: The tax rate, such as `0.08875`.
        tax: The exact tax from a receipt, if known.

    Returns:
        The subtotal, the tax, and whether the Tax cell can be a formula.
    """
    total, tax_rate = Decimal(total), Decimal(tax_rate)
    exact_subtotal = total / (1 + tax_rate)
    subtotal = (
        total - Decimal(tax)
        if tax is not None
        else round_cents(exact_subtotal)
    )
    is_tax_formula_safe = is_formula_safe(subtotal, total - subtotal, tax_rate)
    if tax is None and not is_tax_formula_safe:
        subtotal = round_cents(exact_subtotal, ROUND_DOWN)
    return TaxSplit(subtotal, total - subtotal, is_tax_formula_safe)


def format_amount(value: Decimal | str) -> str:
    """
    Format an amount with thousands separators and two decimal places.

    Args:
        value: The amount.

    Returns:
        The amount, such as `1,234.50`.
    """
    return f"{Decimal(value):,.2f}"


def format_date(value: str) -> str:
    """
    Format an ISO date as the sheet shows it, exiting on any other format.

    Args:
        value: The date, such as `2026-09-25`.

    Returns:
        The date, such as `25 Sep`.
    """
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise SystemExit(f"{value!r} is not an ISO date such as 2026-09-25")
    return f"{parsed.day} {parsed:%b}"


def format_cash_back(value: str) -> str:
    """
    Format cash back as a whole percentage.

    Args:
        value: The percentage, with or without a percent sign.

    Returns:
        The rounded percentage, such as `12%`.
    """
    try:
        percent = Decimal(value.removesuffix("%"))
    except InvalidOperation:
        raise SystemExit(f"invalid cash back: {value!r}")
    return f"{percent.quantize(Decimal(1), rounding=ROUND_HALF_UP)}%"


def split_date_night_rows(rows: Sequence[InputRow]) -> list[Row]:
    """
    Split date-night rows (see **Date-night splits** in `SKILL.md`).

    Args:
        rows: The input rows, some with `is_date_night`.

    Returns:
        The rows, without `is_date_night` and with date nights split.
    """
    expanded: list[Row] = []
    for row in rows:
        row_without_flags = {
            field: value
            for field, value in row.items()
            if isinstance(value, str)
        }
        if row.get("is_date_night"):
            half_total = Decimal(row_without_flags["total"]) / 2
            for rounding, category in [
                (ROUND_UP, row_without_flags["category"]),
                (ROUND_DOWN, "Gifts"),
            ]:
                half_row = {
                    **row_without_flags,
                    "total": str(round_cents(half_total, rounding)),
                    "category": category,
                }
                if "tax" in row_without_flags:
                    half_row["tax"] = str(
                        round_cents(
                            Decimal(row_without_flags["tax"]) / 2,
                            rounding,
                        )
                    )
                expanded.append(half_row)
        else:
            expanded.append(row_without_flags)
    return expanded


def format_cell_reference(
    ledger: str,
    column_name: str,
    first_column: str,
    sheet_row: int,
) -> str:
    """
    Name a cell in a ledger row in A1 notation.

    Args:
        ledger: One of `expenses`, `income`, or `transfers`.
        column_name: The ledger's column, such as `Tax`.
        first_column: The sheet column of the ledger's Date column.
        sheet_row: The sheet row.

    Returns:
        The reference, such as `G4`.
    """
    column_offset = LEDGER_COLUMNS[ledger].index(column_name)
    return f"{chr(ord(first_column) + column_offset)}{sheet_row}"


def build_expense_cells(
    row: Row,
    sheet_row: int,
    first_column: str,
) -> list[str]:
    """
    Build the cells of an expense row that follow its accounts.

    Args:
        row: The expense row.
        sheet_row: The sheet row it will be pasted into.
        first_column: The sheet column of the Date column.

    Returns:
        The category, subtotal, tax, total, and cash back cells.
    """
    subtotal_cell = format_cell_reference(
        "expenses",
        "Subtotal",
        first_column,
        sheet_row,
    )
    tax_cell = format_cell_reference(
        "expenses",
        "Tax",
        first_column,
        sheet_row,
    )
    tax_rate = row.get("tax_rate", "0")
    tax_split = split_total(row["total"], tax_rate, row.get("tax"))
    tax_text = (
        f"=ROUND({subtotal_cell}*{Decimal(tax_rate)},2)"
        if tax_split.is_formula_safe
        else format_amount(tax_split.tax)
    )
    return [
        row["category"],
        format_amount(tax_split.subtotal),
        tax_text,
        f"={subtotal_cell}+{tax_cell}",
        format_cash_back(row.get("cash_back", "0")),
    ]


def build_income_cells(
    row: Row,
    sheet_row: int,
    first_column: str,
) -> list[str]:
    """
    Build the cells of an income row that follow its accounts.

    Args:
        row: The income row.
        sheet_row: The sheet row it will be pasted into.
        first_column: The sheet column of the Date column.

    Returns:
        The subtotal, tax, and total cells.
    """
    subtotal_cell = format_cell_reference(
        "income",
        "Subtotal",
        first_column,
        sheet_row,
    )
    tax_cell = format_cell_reference("income", "Tax", first_column, sheet_row)
    tax = Decimal(row.get("tax", "0"))
    subtotal = (
        Decimal(row["subtotal"])
        if "subtotal" in row
        else Decimal(row["total"]) + tax
    )
    return [
        format_amount(subtotal),
        format_amount(tax),
        f"={subtotal_cell}-{tax_cell}",
    ]


def build_transfer_cells(
    row: Row,
    sheet_row: int,
    first_column: str,
) -> list[str]:
    """
    Build the cells of a transfer row that follow its accounts.

    Args:
        row: The transfer row.
        sheet_row: Unused; taken for the same signature as the others.
        first_column: Unused; taken for the same signature as the others.

    Returns:
        The total and cash back cells.
    """
    return [
        format_amount(row["total"]),
        format_cash_back(row.get("cash_back", "0")),
    ]


LEDGER_CELL_BUILDERS: dict[str, Callable[[Row, int, str], list[str]]] = {
    "expenses": build_expense_cells,
    "income": build_income_cells,
    "transfers": build_transfer_cells,
}


def format_rows(
    ledger: str,
    rows: Sequence[InputRow],
    first_row: int,
    first_column: str | None = None,
) -> str:
    """
    Format rows as TSV for one ledger.

    Args:
        ledger: One of `expenses`, `income`, or `transfers`.
        rows: The input rows.
        first_row: The sheet row the first row will be pasted into.
        first_column: The sheet column of the Date column, if not the default.

    Returns:
        The TSV, one line per row.
    """
    date_column = first_column or LEDGER_FIRST_COLUMNS[ledger]
    return "".join(
        "\t".join(
            [format_date(row["date"]), row["debit"], row["credit"]]
            + LEDGER_CELL_BUILDERS[ledger](
                row,
                first_row + offset,
                date_column,
            )
        )
        + "\n"
        for offset, row in enumerate(split_date_night_rows(rows))
    )


def report_accounts(ledger: str, rows: Sequence[InputRow]) -> None:
    """
    Print on stderr the user's accounts that the rows reference.

    Args:
        ledger: One of `expenses`, `income`, or `transfers`.
        rows: The input rows.
    """
    accounts = sorted(
        {
            str(row[account_key])
            for row in rows
            for account_key in LEDGER_ACCOUNT_KEYS[ledger]
        }
    )
    print(f"Accounts referenced: {', '.join(accounts)}", file=sys.stderr)


def load_rows(path: str) -> list[InputRow]:
    """
    Load input rows, reading numbers as strings to keep them exact.

    Args:
        path: A JSON file, or `-` for stdin.

    Returns:
        The rows.
    """
    with open(path) if path != "-" else sys.stdin as handle:
        return json.load(handle, parse_float=str, parse_int=str)


def main() -> None:
    """Print a ledger's rows as TSV and the accounts they reference."""
    parser = ArgumentParser(
        description=__doc__,
        formatter_class=RawDescriptionHelpFormatter,
    )
    parser.add_argument("ledger", choices=sorted(LEDGER_COLUMNS))
    parser.add_argument("rows", help="JSON file of rows, or - for stdin")
    parser.add_argument(
        "--first-row",
        type=int,
        required=True,
        help="sheet row the first output row will be pasted into",
    )
    parser.add_argument(
        "--first-column",
        help="sheet column of the Date column (default: per ledger)",
    )
    arguments = parser.parse_args()
    rows = load_rows(arguments.rows)
    sys.stdout.write(
        format_rows(
            arguments.ledger,
            rows,
            arguments.first_row,
            arguments.first_column,
        )
    )
    report_accounts(arguments.ledger, rows)


if __name__ == "__main__":
    main()
