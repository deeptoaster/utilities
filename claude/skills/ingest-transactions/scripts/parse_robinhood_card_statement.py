#!/usr/bin/env python3
"""
Extract transactions from Robinhood Gold Card statement PDFs as JSON.

Usage:
    parse_robinhood_card_statement.py STATEMENT.pdf [STATEMENT.pdf ...]
        --account ACCOUNT

Prints one object per transaction with `account` (from `--account`),
`transaction_date`, `post_date`, `description`, and `amount` (negative for
payments and credits), leaving out zero interest charges. Refuses to produce
output unless the previous balance plus every transaction equals the new
balance.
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

AMOUNT_PATTERN = r"[\d,]+\.\d\d-?"

ACCOUNT_NUMBER_PATTERN = re.compile(r"Account Number: X{4} X{4} X{4} (\d{4})")
BALANCE_NEW_PATTERN = re.compile(rf"= New Balance\s+\$({AMOUNT_PATTERN})")
BALANCE_PREVIOUS_PATTERN = re.compile(
    rf"Previous Balance\s+\$({AMOUNT_PATTERN})"
)
PERIOD_END_PATTERN = re.compile(
    r"Statement Closing Date\s+([A-Z][a-z]+ \d{1,2}, \d{4})"
)
TRANSACTION_PATTERN = re.compile(
    r"^\s*(\d\d/\d\d)\s+(\d\d/\d\d)\s+(?:[0-9A-Z]{17}\s+)?"
    + rf"(\S.*?)\s+({AMOUNT_PATTERN})\s*$"
)


class Transaction(TypedDict):
    """
    A transaction on a Robinhood Gold Card statement.

    Attributes:
        transaction_date: The transaction date.
        post_date: The post date.
        description: The statement descriptor.
        amount: The amount, negative for payments and credits.
    """

    transaction_date: str
    post_date: str
    description: str
    amount: str


def parse_statement(pdf_path: Path) -> tuple[str, list[Transaction]]:
    """
    Read the transactions on a Robinhood Gold Card statement.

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
        "the closing date",
    )
    transactions: list[Transaction] = []
    for line in text.splitlines():
        match = TRANSACTION_PATTERN.match(line)
        if not match:
            continue
        transaction_date_text, post_date_text, description, amount_text = (
            match.groups()
        )
        amount = parse_amount(amount_text)
        if amount == 0:
            continue
        transactions.append(
            {
                "transaction_date": parse_month_day(
                    transaction_date_text,
                    period_end,
                ).isoformat(),
                "post_date": parse_month_day(
                    post_date_text,
                    period_end,
                ).isoformat(),
                "description": collapse_whitespace(description),
                "amount": str(amount),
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
