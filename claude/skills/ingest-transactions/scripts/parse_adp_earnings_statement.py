#!/usr/bin/env python3
"""
Turn ADP earnings statement PDFs into Income rows for `format_ledger_rows.py`.

Usage:
    parse_adp_earnings_statement.py STATEMENT.pdf [STATEMENT.pdf ...]
        [--stock-plan-statement STOCK_PLAN_STATEMENT.pdf ...]

The deposit account, and items with no entry in `ITEM_ACCOUNTS`, are emitted
with a `TODO` debit account and reported on stderr. A statement for a stock
release has no deposit, and the script refuses it unless the Morgan Stanley
statement listing the release is passed with `--stock-plan-statement`. The
rules this script applies are under **Earnings statements** in `SKILL.md`.
"""

from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TypedDict

from common import (
    extract_pdf_text,
    make_argument_parser,
    parse_amount,
    search_date,
    write_json,
)
from parse_morgan_stanley_stock_plan_statement import Release, parse_releases

ADVICE_DATE_PATTERN = re.compile(r"Advice Date: (\d\d/\d\d/\d{4})")
DEPOSIT_PATTERN = re.compile(r"X+(\d{4}) \d+ \$(-?[\d,]+\.\d\d)")
EMPLOYER_ACCOUNTS = {"CoStar Realty Information, Inc.": "CoStar"}
ITEMS_OF_IMPUTED_INCOME = {"GTL", "LTD Imputed Inc"}
ITEM_ACCOUNTS = {
    "Vision": "VSP",
    "Dental": "Aetna",
    "GTL": "Unum",
    "LTD Imputed Inc": "Unum",
    "401K-Pretax": "T. Rowe Price 401(k)",
    "Roth": "T. Rowe Price 401(k)",
    "Stock Offset": "Morgan Stanley Grant",
}
ITEM_EARNINGS_TOTAL = "Earnings Total"
ITEM_STOCK_OFFSET = "Stock Offset"
ITEM_STOCK_RELEASE = "Restc Stk Rls"
ITEM_TAXES_TOTAL = "Taxes Total"
NUMBER_PATTERN = re.compile(r"^-?\d[\d,]*(\.\d+)?$")
RELEASE_LAG_DAYS_MAX = 7
TABLES_LEFT = ["earnings", "pre_tax_deductions"]
TABLES_RIGHT = ["employee_taxes", "post_tax_deductions", "taxable_wages"]
TABLE_HEADER = "Description"

Row = dict[str, str]
Table = dict[str, Decimal]


class EarningsStatement(TypedDict):
    """
    The figures read from an earnings statement.

    Attributes:
        date: The advice date.
        deposit_suffix: The deposit account's last four digits, if any.
        net_pay: The amount deposited.
        employer: The employer's ledger account.
        earnings_total: The total earnings.
        taxes_total: The total taxes withheld.
        stock_release: The value of a stock release in the earnings, or 0.
        items: The deductions and imputed income by description.
    """

    date: str
    deposit_suffix: str | None
    net_pay: Decimal
    employer: str
    earnings_total: Decimal
    taxes_total: Decimal
    stock_release: Decimal
    items: Table


def split_columns(
    lines: list[str],
    pdf_path: Path,
) -> list[tuple[list[str], list[str]]]:
    """
    Split lines where the right-hand tables start.

    Args:
        lines: The statement's nonblank lines.
        pdf_path: The statement, for error messages.

    Returns:
        The words left and right of the split on each line.
    """
    header = next(
        (line for line in lines if line.count(TABLE_HEADER) == 2),
        None,
    )
    if header is None:
        raise SystemExit(f"{pdf_path}: could not find the table headers")
    column_split = header.index(TABLE_HEADER, header.index(TABLE_HEADER) + 1)
    return [
        (line[:column_split].split(), line[column_split:].split())
        for line in lines
    ]


def parse_item(words: list[str]) -> tuple[str, Decimal | None]:
    """
    Read a table line's description and current amount.

    Args:
        words: The line's words, ending with the current and YTD amounts.

    Returns:
        The description, and the current amount or `None` if there is none.
    """
    amount_words = [word for word in words if NUMBER_PATTERN.match(word)]
    description = " ".join(
        word for word in words if not NUMBER_PATTERN.match(word)
    )
    return (
        (description, parse_amount(amount_words[-2]))
        if len(amount_words) >= 2
        else (description, None)
    )


def parse_tables(
    half_lines: list[list[str]],
    table_names: list[str],
) -> dict[str, Table]:
    """
    Read the items in each table on one side of the statement.

    Args:
        half_lines: The words on that side of each line.
        table_names: The side's tables, in order; extras merge into the last.

    Returns:
        Each table's current amounts by description.
    """
    tables: dict[str, Table] = {name: {} for name in table_names}
    table_index = -1
    for words in half_lines:
        if words[:1] == [TABLE_HEADER]:
            table_index += 1
        elif table_index >= 0 and words:
            description, current = parse_item(words)
            if current is not None:
                tables[table_names[min(table_index, len(table_names) - 1)]][
                    description
                ] = current
    return tables


def parse_statement(pdf_path: Path) -> EarningsStatement:
    """
    Read the figures from an earnings statement.

    Args:
        pdf_path: The statement.

    Returns:
        The statement's figures.
    """
    lines = [
        line
        for line in extract_pdf_text(pdf_path).splitlines()
        if line.strip()
    ]
    columns = split_columns(lines, pdf_path)
    tables = parse_tables(
        [left_words for left_words, _ in columns],
        TABLES_LEFT,
    ) | parse_tables([right_words for _, right_words in columns], TABLES_RIGHT)
    text = " ".join(word for line in lines for word in line.split())
    advice_date = search_date(
        ADVICE_DATE_PATTERN,
        text,
        pdf_path,
        "the advice date",
    )
    deposit = DEPOSIT_PATTERN.search(text)
    employer = next(
        (
            account
            for name, account in EMPLOYER_ACCOUNTS.items()
            if name.replace(" ", "") in text.replace(" ", "")
        ),
        None,
    )
    earnings_total = tables["earnings"].pop(ITEM_EARNINGS_TOTAL, None)
    taxes_total = tables["employee_taxes"].pop(ITEM_TAXES_TOTAL, None)
    items = (
        tables["pre_tax_deductions"]
        | tables["post_tax_deductions"]
        | {
            description: amount
            for description, amount in tables["earnings"].items()
            if description in ITEMS_OF_IMPUTED_INCOME
        }
    )
    if not (
        (deposit or items.get(ITEM_STOCK_OFFSET) or earnings_total == 0)
        and employer
        and earnings_total is not None
        and taxes_total is not None
    ):
        raise SystemExit(
            f"{pdf_path}: could not find a deposit line or stock offset, "
            + "the employer, or the totals"
        )
    return {
        "date": advice_date.isoformat(),
        "deposit_suffix": deposit.group(1) if deposit else None,
        "net_pay": parse_amount(deposit.group(2)) if deposit else Decimal(0),
        "stock_release": tables["earnings"].get(
            ITEM_STOCK_RELEASE,
            Decimal(0),
        ),
        "employer": employer,
        "earnings_total": earnings_total,
        "taxes_total": taxes_total,
        "items": items,
    }


def find_release(
    statement: EarningsStatement,
    releases: list[Release],
) -> Release:
    """
    Find the stock release that a statement's `Restc Stk Rls` pays out.

    Args:
        statement: A statement with a stock release.
        releases: The releases on the stock plan statements.

    Returns:
        The one release of that value in the week before the advice date.
    """
    advice_date = date.fromisoformat(statement["date"])
    candidates = [
        release
        for release in releases
        if Decimal(release["gross_value"]) == statement["stock_release"]
        and advice_date - timedelta(days=RELEASE_LAG_DAYS_MAX)
        <= date.fromisoformat(release["date"])
        <= advice_date
    ]
    if len(candidates) != 1:
        raise SystemExit(
            f"{statement['date']}: a stock release needs exactly one "
            + f"release of {statement['stock_release']} in the week before "
            + "from the Morgan Stanley statements passed with "
            + f"--stock-plan-statement; found {len(candidates)}"
        )
    return candidates[0]


def build_rows(
    statement: EarningsStatement,
    releases: list[Release],
) -> list[Row]:
    """
    Build an earnings statement's Income rows.

    Args:
        statement: The statement's figures.
        releases: The releases on the stock plan statements.

    Returns:
        The rows for `format_ledger_rows.py`.
    """
    if statement["earnings_total"] == 0 and statement["net_pay"] == 0:
        print(
            f"{statement['date']}: nothing paid, so no rows",
            file=sys.stderr,
        )
        return []
    nonzero = {
        description: amount
        for description, amount in statement["items"].items()
        if amount != 0
    }
    gap = (
        statement["earnings_total"]
        - statement["taxes_total"]
        - sum(nonzero.values(), Decimal(0))
        - statement["net_pay"]
    )
    if gap != 0:
        raise SystemExit(
            f"earnings do not reconcile: {gap} unexplained (items: {nonzero})"
        )
    row_date = statement["date"]
    if statement["deposit_suffix"] is None:
        primary_account = ITEM_ACCOUNTS[ITEM_STOCK_OFFSET]
        primary_amount = nonzero.pop(ITEM_STOCK_OFFSET)
        release = find_release(statement, releases)
        row_date = release["date"]
        primary_tax = (
            primary_amount
            + statement["taxes_total"]
            - Decimal(release["amount"])
        )
    else:
        primary_account = f"TODO: account ending {statement['deposit_suffix']}"
        primary_amount = statement["net_pay"]
        primary_tax = statement["taxes_total"]
    ordered = [
        description for description in ITEM_ACCOUNTS if description in nonzero
    ] + [
        description
        for description in nonzero
        if description not in ITEM_ACCOUNTS
    ]
    entries = [
        (
            primary_account,
            primary_amount + statement["taxes_total"],
            primary_tax,
        )
    ] + [
        (
            ITEM_ACCOUNTS.get(description, f"TODO: {description}"),
            nonzero[description],
            Decimal(0),
        )
        for description in ordered
    ]
    rows = [
        {
            "date": row_date,
            "debit": account,
            "credit": statement["employer"],
            "subtotal": str(subtotal),
            "tax": str(tax),
        }
        for account, subtotal, tax in entries
    ]
    todo = [row["debit"] for row in rows if row["debit"].startswith("TODO")]
    if todo:
        print(
            f"{statement['date']}: ask the user which account to use for "
            + ", ".join(todo),
            file=sys.stderr,
        )
    return rows


def main() -> None:
    """Print the Income rows for every statement named."""
    parser = make_argument_parser(__doc__, needs_account=False)
    parser.add_argument(
        "--stock-plan-statement",
        action="append",
        default=[],
        type=Path,
        help="Morgan Stanley statement listing the stock releases",
    )
    arguments = parser.parse_args()
    releases = [
        release
        for path in arguments.stock_plan_statement
        for release in parse_releases(path)
    ]
    write_json(
        [
            row
            for statement in arguments.statements
            for row in build_rows(parse_statement(statement), releases)
        ]
    )


if __name__ == "__main__":
    main()
