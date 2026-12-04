#!/usr/bin/env python3
"""
Extract activity and changes in value from Citi investment statement PDFs.

Usage:
    parse_citi_investment_statement.py STATEMENT.pdf [STATEMENT.pdf ...]
        --account ACCOUNT

Covers the brokerage, fixed income, and retirement (IRA) statements, which hold
one section per month or per quarter. Prints one object per event with
`account` (from `--account`), `date`, `kind` (`dividend`, `interest`, `fee`,
`transfer`, or `change in value`), `description`, and `amount`. The change in
value is the sum of the sections' `Net Change in Portfolio` over each quarter,
dated at the end of the last section. Refuses to produce output unless the
income found in each section adds up to the section's `Dividends, Interest and
Other Income` (zero when a section has no such line).
"""

from __future__ import annotations

import re
from datetime import date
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

AMOUNT_PATTERN = r"-?[\d,]+\.\d+"

ACCOUNT_NUMBER_PATTERN = re.compile(r"Account Number: ([A-Z0-9]+-\d+)")
AMOUNT_CURRENCY_PATTERN = re.compile(rf"\s({AMOUNT_PATTERN})\s+USD\s*$")
AMOUNT_REINVESTED_PATTERN = re.compile(
    rf"\s({AMOUNT_PATTERN})\s+[\d,]+\.\d{{4}}\s*$"
)
INCOME_TOTAL_PATTERN = re.compile(
    rf"Dividends, Interest and Other Income\s+({AMOUNT_PATTERN})"
)
KINDS_OF_INCOME = {"dividend", "interest"}
KIND_TYPES = {
    "dividend": ("CASH DIVIDEND RECEIVED", "MONEY MARKET FUND"),
    "fee": ("ASSET BASED FEE", "FEE"),
    "interest": ("BOND INTEREST", "INTEREST"),
    "transfer": ("ELECTRONIC TRANSACTION", "BANK SETTLEMENT ACTIVITY"),
}
LINE_DATED_PATTERN = re.compile(
    r"^\s*(\d\d/\d\d/\d\d)\s+(?:\d\d/\d\d/\d\d\s+)?(\S.*)$"
)
NET_CHANGE_PATTERN = re.compile(
    rf"Net Change in Portfolio1?\s+({AMOUNT_PATTERN})"
)
PERIOD_END_PATTERN = re.compile(
    r"[A-Z][a-z]+ \d{1,2}, \d{4} - ([A-Z][a-z]+ \d{1,2}, \d{4})"
)
SECTION_START = "BEGINNING ACCOUNT VALUE"


class Event(TypedDict):
    """
    An event on a Citi investment statement.

    Attributes:
        date: The date of the event.
        kind: A kind in `KIND_TYPES`, or `change in value`.
        description: The activity's description, absent for a change in value.
        amount: The amount.
    """

    date: str
    kind: str
    description: NotRequired[str]
    amount: str


def classify(description: str) -> str | None:
    """
    Classify an activity line by its description.

    Args:
        description: The text after the line's date.

    Returns:
        The line's kind in `KIND_TYPES`, or `None` for other activity.
    """
    for kind, types in KIND_TYPES.items():
        if description.startswith(types):
            return kind
    return None


def find_amount(line: str) -> Decimal | None:
    """
    Find the amount on an activity line.

    Args:
        line: The activity line.

    Returns:
        The cash or reinvested amount, or `None` if the line has neither.
    """
    match = AMOUNT_CURRENCY_PATTERN.search(
        line
    ) or AMOUNT_REINVESTED_PATTERN.search(line)
    return parse_amount(match.group(1)) if match else None


def parse_section(
    lines: list[str],
    pdf_path: Path,
) -> tuple[list[Event], Decimal, date]:
    """
    Read one section of a statement, covering a month or a quarter.

    Args:
        lines: The section's lines.
        pdf_path: The statement, for error messages.

    Returns:
        The section's events, net change in portfolio, and last day.
    """
    text = "\n".join(lines)
    income_total = INCOME_TOTAL_PATTERN.search(text)
    net_change = search_or_exit(
        NET_CHANGE_PATTERN,
        text,
        pdf_path,
        "a section's Net Change in Portfolio",
    )
    period_end = search_date(
        PERIOD_END_PATTERN,
        text,
        pdf_path,
        "a section's period",
    )
    reported_income = (
        parse_amount(income_total.group(1)) if income_total else Decimal(0)
    )
    events: list[Event] = []
    for line in lines:
        match = LINE_DATED_PATTERN.match(line)
        if not match:
            continue
        date_text, description = match.groups()
        kind = classify(description)
        amount = find_amount(line)
        if kind is None or amount is None or amount == 0:
            continue
        events.append(
            {
                "date": parse_date(date_text, pdf_path).isoformat(),
                "kind": kind,
                "description": collapse_whitespace(description),
                "amount": str(amount),
            }
        )
    found_income = sum(
        (
            Decimal(event["amount"])
            for event in events
            if event["kind"] in KINDS_OF_INCOME
        ),
        Decimal(0),
    )
    if found_income != reported_income:
        raise SystemExit(
            f"{pdf_path}: section ending {period_end} lists {found_income} "
            + f"of income, but its summary says {reported_income}"
        )
    return events, parse_amount(net_change.group(1)), period_end


def parse_statement(pdf_path: Path) -> tuple[str, list[Event]]:
    """
    Read the events on a Citi investment statement.

    Args:
        pdf_path: The statement.

    Returns:
        The account number and the events, sorted by date.
    """
    text = extract_pdf_text(pdf_path)
    account_number = search_or_exit(
        ACCOUNT_NUMBER_PATTERN,
        text,
        pdf_path,
        "the account number",
    )
    lines = text.splitlines()
    section_starts = [
        index for index, line in enumerate(lines) if SECTION_START in line
    ]
    if not section_starts:
        raise SystemExit(f"{pdf_path}: could not find any statement sections")
    section_boundaries = [0] + section_starts[1:] + [len(lines)]
    events: list[Event] = []
    net_change_total = Decimal(0)
    period_ends: list[date] = []
    for start, end in zip(section_boundaries, section_boundaries[1:]):
        section_events, net_change, period_end = parse_section(
            lines[start:end],
            pdf_path,
        )
        events.extend(section_events)
        net_change_total += net_change
        period_ends.append(period_end)
    events.append(
        {
            "date": max(period_ends).isoformat(),
            "kind": KIND_CHANGE_IN_VALUE,
            "amount": str(net_change_total),
        }
    )
    return account_number.group(1), sorted(
        events,
        key=lambda event: event["date"],
    )


if __name__ == "__main__":
    run_parser(parse_statement, __doc__, needs_account=True)
