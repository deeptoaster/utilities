#!/usr/bin/env python3
"""
Extract transactions from Capital One credit card statement PDFs as JSON.

Usage:
    parse_capital_one_card_statement.py STATEMENT.pdf [STATEMENT.pdf ...]
        --account ACCOUNT

Prints one object per transaction with `account` (from `--account`), `section`
(such as `PURCHASES` or `PAYMENTS AND CREDITS`), `transaction_date`,
`description`, and `amount` (negative for payments and credits). Refuses to
produce output unless the previous balance plus every transaction equals the
new balance.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TypedDict

from common import (
    check_balances,
    collapse_whitespace,
    extract_pdf_text,
    parse_amount,
    parse_month_day,
    run_parser,
    search_date,
    search_or_exit,
)

AMOUNT_PATTERN = r"-?\s?\$[\d,]+\.\d\d"

ACCOUNT_NUMBER_PATTERN = re.compile(r"Card ending in (\d{4})")
BALANCE_NEW_PATTERN = re.compile(rf"New Balance:\s+({AMOUNT_PATTERN})")
BALANCE_PREVIOUS_PATTERN = re.compile(
    rf"Previous Balance\s+({AMOUNT_PATTERN})"
)
PERIOD_END_PATTERN = re.compile(
    r"OPEN TO CLOSE DATE: \d\d/\d\d/\d{4} - (\d\d/\d\d/\d{4})"
)
SECTION_PATTERN = re.compile(r"#\d{4}: (\S+(?: \S+)*)")
TRANSACTION_PATTERN = re.compile(
    rf"^(\d\d/\d\d)\s+(\S.*?)\s+({AMOUNT_PATTERN})"
)


class Transaction(TypedDict):
    """
    A transaction on a Capital One statement.

    Attributes:
        section: The section it is listed in, such as `PURCHASES`.
        transaction_date: The transaction date.
        description: The statement descriptor.
        amount: The amount, negative for payments and credits.
    """

    section: str
    transaction_date: str
    description: str
    amount: str


def parse_statement(pdf_path: Path) -> tuple[str, list[Transaction]]:
    """
    Read the transactions on a Capital One statement.

    Args:
        pdf_path: The statement.

    Returns:
        The card's last four digits and the transactions.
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
        "the billing period",
    )
    transactions: list[Transaction] = []
    section: str | None = None
    for line in text.splitlines():
        if section_match := SECTION_PATTERN.search(line):
            section = section_match.group(1)
            continue
        match = TRANSACTION_PATTERN.match(line)
        if not match:
            continue
        if section is None:
            raise SystemExit(
                f"{pdf_path}: transaction outside a section: {line.strip()}"
            )
        transaction_date_text, description, amount_text = match.groups()
        transactions.append(
            {
                "section": section,
                "transaction_date": parse_month_day(
                    transaction_date_text,
                    period_end,
                ).isoformat(),
                "description": collapse_whitespace(description),
                "amount": str(parse_amount(amount_text)),
            }
        )
    check_balances(
        text,
        pdf_path,
        BALANCE_PREVIOUS_PATTERN,
        BALANCE_NEW_PATTERN,
        transactions,
    )
    return account_number.group(1), transactions


if __name__ == "__main__":
    run_parser(parse_statement, __doc__, needs_account=True)
