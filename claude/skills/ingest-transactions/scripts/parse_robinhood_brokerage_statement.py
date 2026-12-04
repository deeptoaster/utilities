#!/usr/bin/env python3
"""
Extract activity and changes in value from Robinhood brokerage PDFs.

Usage:
    parse_robinhood_brokerage_statement.py STATEMENT.pdf [STATEMENT.pdf ...]
        --account ACCOUNT

Prints one object per activity line with `account` (from `--account`), `date`,
`kind` (from `CODE_KINDS`), `code` (Robinhood's transaction code, such as
`SLIP` for stock lending, `INT` for interest, `CDIV` for a dividend, `GOLD` for
the Gold fee, or `Buy` or `Sell` for a trade), `description`, and `amount`
(positive for a credit). Each quarter also gets an entry of kind `change in
value`, dated at the end of its last statement: the change in portfolio value
less every activity other than trades. Refuses to produce output unless the
activity adds up to the statement's `Total Funds Paid and Received`.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import NotRequired, TypedDict

from common import (
    KIND_CHANGE_IN_VALUE,
    collapse_whitespace,
    extract_pdf_text,
    parse_amount,
    parse_date,
    run_parser,
    search_date,
    search_or_exit,
)

AMOUNT_PATTERN = r"\$[\d,]+\.\d\d"

ACCOUNT_NUMBER_PATTERN = re.compile(r"Account #:\s*[*\d]*?(\d{4})\b")
ACTIVITY_AMOUNT_PATTERN = re.compile(rf"{AMOUNT_PATTERN}(?!\d)")
ACTIVITY_PATTERN = re.compile(
    r"^\s*(?P<description>.*?)\s*(?:\s[A-Z][A-Z0-9.]*\s+)?"
    + r"\s(?:Margin|Cash|Sweep)\s+(?P<code>[A-Za-z]+)\s+"
    + r"(?P<date>\d\d/\d\d/\d{4}).*$"
)
ACTIVITY_SECTION_START = "Account Activity"
ACTIVITY_TOTALS_PATTERN = re.compile(
    rf"Total Funds Paid and Received\s+({AMOUNT_PATTERN})\s+({AMOUNT_PATTERN})"
)
CODE_KINDS = {
    "Buy": "trade",
    "CDIV": "dividend",
    "GDBP": "interest",
    "GMPC": "fee",
    "GOLD": "fee",
    "INT": "interest",
    "SLIP": "lending",
    "Sell": "trade",
}
KIND_TRADE = "trade"
KIND_UNKNOWN = "other"
LABEL_IGNORED_PREFIXES = ("CUSIP:", "Weighted Average", "Description", "Page ")
PERIOD_END_PATTERN = re.compile(r"\d\d/\d\d/\d{4} to (\d\d/\d\d/\d{4})")
PORTFOLIO_VALUE_PATTERN = re.compile(
    rf"Portfolio Value\s+({AMOUNT_PATTERN})\s+({AMOUNT_PATTERN})"
)


class Event(TypedDict):
    """
    An event on a Robinhood brokerage statement.

    Attributes:
        date: The date of the event.
        kind: The kind in `CODE_KINDS`, or `change in value`.
        code: Robinhood's transaction code, absent for a change in value.
        description: The activity's description, absent for a change in value.
        amount: The amount, positive for a credit.
    """

    date: str
    kind: str
    code: NotRequired[str]
    description: NotRequired[str]
    amount: str


def find_credit_column(line: str) -> int | None:
    """
    Find where the Credit column starts, if a line is the table's header.

    Args:
        line: A line of the statement.

    Returns:
        The column's position, or `None` if the line is not the header.
    """
    if "Description" in line and "Debit" in line and "Credit" in line:
        return line.index("Credit")
    return None


def parse_statement(pdf_path: Path) -> tuple[str, list[Event]]:
    """
    Read the activity and change in value on a Robinhood statement.

    Args:
        pdf_path: The statement.

    Returns:
        The account's last four digits and the events.
    """
    text = extract_pdf_text(pdf_path)
    account_number = search_or_exit(
        ACCOUNT_NUMBER_PATTERN,
        text,
        pdf_path,
        "the account number",
    )
    period_end = search_date(
        PERIOD_END_PATTERN,
        text,
        pdf_path,
        "the statement period",
    )
    portfolio_value = search_or_exit(
        PORTFOLIO_VALUE_PATTERN,
        text,
        pdf_path,
        "the portfolio value",
    )
    totals = search_or_exit(
        ACTIVITY_TOTALS_PATTERN,
        text,
        pdf_path,
        "the activity totals",
    )
    events: list[Event] = []
    credit_column: int | None = None
    label: str | None = None
    debits, credits = Decimal(0), Decimal(0)
    is_in_activity = False
    for line in text.splitlines():
        if line.strip() == ACTIVITY_SECTION_START:
            is_in_activity = True
            continue
        if ACTIVITY_TOTALS_PATTERN.search(line):
            is_in_activity = False
            continue
        if not is_in_activity:
            continue
        if (column := find_credit_column(line)) is not None:
            credit_column = column
            continue
        match = ACTIVITY_PATTERN.match(line)
        if not match or credit_column is None:
            stripped = collapse_whitespace(line)
            if stripped and not stripped.startswith(LABEL_IGNORED_PREFIXES):
                label = stripped
            elif not stripped:
                label = None
            continue
        amounts = list(ACTIVITY_AMOUNT_PATTERN.finditer(line))
        if not amounts:
            raise SystemExit(
                f"{pdf_path}: no amount on activity line: {line.strip()}"
            )
        amount_match = amounts[-1]
        amount = parse_amount(amount_match.group())
        if amount_match.end() > credit_column:
            credits += amount
        else:
            debits += amount
            amount = -amount
        description = " ".join(filter(None, (label, match["description"])))
        activity: Event = {
            "date": parse_date(match["date"], pdf_path).isoformat(),
            "kind": CODE_KINDS.get(match["code"], KIND_UNKNOWN),
            "code": match["code"],
            "description": collapse_whitespace(description),
            "amount": str(amount),
        }
        events.append(activity)
        label = None
    if (debits, credits) != (
        parse_amount(totals.group(1)),
        parse_amount(totals.group(2)),
    ):
        raise SystemExit(
            f"{pdf_path}: activity totals {debits} debited and {credits} "
            + f"credited disagree with the statement's {totals.group(1)} and "
            + f"{totals.group(2)}"
        )
    opening, closing = (
        parse_amount(value) for value in portfolio_value.groups()
    )
    cash_flows = sum(
        (
            Decimal(event["amount"])
            for event in events
            if event["kind"] != KIND_TRADE
        ),
        Decimal(0),
    )
    events.append(
        {
            "date": period_end.isoformat(),
            "kind": KIND_CHANGE_IN_VALUE,
            "amount": str(closing - opening - cash_flows),
        }
    )
    return account_number.group(1), events


if __name__ == "__main__":
    run_parser(parse_statement, __doc__, needs_account=True)
