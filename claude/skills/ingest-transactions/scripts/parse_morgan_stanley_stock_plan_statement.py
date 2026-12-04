#!/usr/bin/env python3
"""
Extract changes in value from Morgan Stanley at Work statement PDFs as JSON.

Usage:
    parse_morgan_stanley_stock_plan_statement.py STATEMENT.pdf
        [STATEMENT.pdf ...]

Prints one object per plan per quarter with `account` (from `PLAN_ACCOUNTS`),
`date`, `kind` (`change in value`), and `amount`: the plan's closing value less
its opening value and its releases, summed over the quarter's statements and
dated at the end of the last. Refuses to produce output when a plan's activity
holds anything other than releases. Releases are recorded through the earnings
statements, whose parser reads them with `parse_releases`.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import TypedDict

from common import (
    KIND_CHANGE_IN_VALUE,
    extract_pdf_text,
    parse_amount,
    parse_date,
    run_parser,
    search_or_exit,
)

AMOUNT_PATTERN = r"\$[\d,]+\.\d\d"
DATE_PATTERN = r"\d\d-[A-Z][a-z]{2}-\d{4}"

ACTIVITY_CLOSING_DESCRIPTION = "Closing Value"
ACTIVITY_OPENING_DESCRIPTION = "Opening Value"
ACTIVITY_PATTERN = re.compile(
    rf"^\s*({DATE_PATTERN})\s+(\S.*?)\s+({AMOUNT_PATTERN})\s*$"
)
ACTIVITY_RELEASE_DESCRIPTION = "Release ("
PLAN_ACCOUNTS = {
    "Summary of CoStar Group ESPP": "Morgan Stanley ESPP",
    "Summary of Share Holdings": "Morgan Stanley Grant",
}
RELEASE_DATE_PATTERN = re.compile(rf"Release Date:\s+({DATE_PATTERN})")
RELEASE_GROSS_VALUE_PATTERN = re.compile(
    rf"Gross Release Value:\s+({AMOUNT_PATTERN})"
)
RELEASE_PRICE_PATTERN = re.compile(rf"Release Price:\s+({AMOUNT_PATTERN})")
RELEASE_SHARES_ISSUED_PATTERN = re.compile(
    r"Number of Restricted Awards Issued:\s+([\d,]+)"
)
RELEASE_SHARES_RELEASED_PATTERN = re.compile(r"Quantity Released:\s+([\d,]+)")
RELEASE_START = "Share Units - Release ("


class Event(TypedDict):
    """
    A plan's change in value over a statement's period.

    Attributes:
        account: The plan's ledger account, from `PLAN_ACCOUNTS`.
        date: The last day of the period.
        kind: Always `change in value`.
        amount: The change in value, net of releases.
    """

    account: str
    date: str
    kind: str
    amount: str


class Release(TypedDict):
    """
    A release of restricted stock units.

    Attributes:
        date: The release date, not the settlement date.
        amount: The value of the shares issued after withholding for taxes.
        gross_value: The value of every share released.
    """

    date: str
    amount: str
    gross_value: str


def parse_release(release_text: str, pdf_path: Path) -> Release:
    """
    Read a release from its part of the statement.

    Args:
        release_text: The statement's text after the release's heading.
        pdf_path: The statement, for error messages.

    Returns:
        The release.
    """

    def find(pattern: re.Pattern[str], description: str) -> str:
        """
        Find a value in the release's text.

        Args:
            pattern: A pattern capturing the value.
            description: What the pattern finds, for error messages.

        Returns:
            The value as printed.
        """
        return search_or_exit(
            pattern,
            release_text,
            pdf_path,
            description,
        ).group(1)

    price = parse_amount(find(RELEASE_PRICE_PATTERN, "a release price"))
    shares_released = parse_amount(
        find(RELEASE_SHARES_RELEASED_PATTERN, "a release quantity")
    )
    shares_issued = parse_amount(
        find(RELEASE_SHARES_ISSUED_PATTERN, "a release's issued shares")
    )
    gross_value = parse_amount(
        find(RELEASE_GROSS_VALUE_PATTERN, "a gross release value")
    )
    if shares_released * price != gross_value:
        raise SystemExit(
            f"{pdf_path}: {shares_released} shares at {price} do not give "
            + f"the gross release value {gross_value}"
        )
    return {
        "date": parse_date(
            find(RELEASE_DATE_PATTERN, "a release date"),
            pdf_path,
        ).isoformat(),
        "amount": str(shares_issued * price),
        "gross_value": str(gross_value),
    }


def parse_changes_in_value(lines: list[str], pdf_path: Path) -> list[Event]:
    """
    Find each plan's change in value over the statement's period.

    Args:
        lines: The statement's lines.
        pdf_path: The statement, for error messages.

    Returns:
        One event per plan.
    """
    events: list[Event] = []
    account: str | None = None
    opening: Decimal | None = None
    released_value = Decimal(0)
    for line in lines:
        if heading := next(
            (name for name in PLAN_ACCOUNTS if name in line),
            None,
        ):
            account, opening, released_value = (
                PLAN_ACCOUNTS[heading],
                None,
                Decimal(0),
            )
            continue
        match = ACTIVITY_PATTERN.match(line)
        if not match or account is None:
            continue
        date_text, description, amount_text = match.groups()
        if description.startswith(ACTIVITY_OPENING_DESCRIPTION):
            opening = parse_amount(amount_text)
        elif (
            description.startswith(ACTIVITY_RELEASE_DESCRIPTION)
            and opening is not None
        ):
            released_value += parse_amount(amount_text)
        elif (
            description.startswith(ACTIVITY_CLOSING_DESCRIPTION)
            and opening is not None
        ):
            events.append(
                {
                    "account": account,
                    "date": parse_date(date_text, pdf_path).isoformat(),
                    "kind": KIND_CHANGE_IN_VALUE,
                    "amount": str(
                        parse_amount(amount_text) - opening - released_value
                    ),
                }
            )
            account = None
        elif opening is not None:
            raise SystemExit(
                f"{pdf_path}: unexpected {account} activity: {line.strip()}"
            )
    return events


def parse_releases(pdf_path: Path) -> list[Release]:
    """
    Read the releases, checking shares times price against gross value.

    Args:
        pdf_path: The statement.

    Returns:
        The releases.
    """
    _, *release_texts = read_statement_text(pdf_path).split(RELEASE_START)
    return [
        parse_release(release_text, pdf_path) for release_text in release_texts
    ]


def parse_statement(pdf_path: Path) -> tuple[None, list[Event]]:
    """
    Read the plans' changes in value on a Morgan Stanley statement.

    Args:
        pdf_path: The statement.

    Returns:
        `None` in place of an account number, and the events.
    """
    return None, parse_changes_in_value(
        read_statement_text(pdf_path).splitlines(),
        pdf_path,
    )


def read_statement_text(pdf_path: Path) -> str:
    """
    Read a statement's text without its zero-width spaces.

    Args:
        pdf_path: The statement.

    Returns:
        The text.
    """
    return extract_pdf_text(pdf_path).replace("\u200b", "")


if __name__ == "__main__":
    run_parser(parse_statement, __doc__)
