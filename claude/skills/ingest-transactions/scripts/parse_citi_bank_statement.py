#!/usr/bin/env python3
"""
Extract transactions from Citi checking and savings statement PDFs as JSON.

Usage:
    parse_citi_bank_statement.py STATEMENT.pdf [STATEMENT.pdf ...]

Prints one object per transaction with `account`, `date`, `description`,
`details` (continuation lines such as a spending category, when present), and
`amount` (positive when money is added). Each amount is the change in the
running balance, and the script refuses to produce output unless every amount
agrees with the statement's own amount column and each account's totals.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import NotRequired, TypedDict

from common import (
    collapse_whitespace,
    extract_pdf_text,
    parse_amount,
    parse_date,
    run_parser,
)

AMOUNT_PATTERN = r"[\d,]+\.\d\d-?"

ACCOUNT_PATTERNS = {
    "Citi Checking": re.compile(r"Regular Checking \d+"),
    "Citi Savings": re.compile(r"Accelerate Savings \d+"),
}
BALANCE_CLOSING_DESCRIPTION = "Closing Balance"
BALANCE_OPENING_DESCRIPTION = "Opening Balance"
TOTALS_PATTERN = re.compile(
    rf"Total Subtracted/Added\s+({AMOUNT_PATTERN})\s+({AMOUNT_PATTERN})"
)
TRANSACTION_PATTERN = re.compile(
    rf"^\s*(\d\d/\d\d/\d\d)\s+(\S.*?)\s+({AMOUNT_PATTERN})"
    + rf"(?:\s+({AMOUNT_PATTERN}))?\s*$"
)


class Transaction(TypedDict):
    """
    A transaction on a Citi bank statement.

    Attributes:
        account: The account, such as `Citi Checking`.
        date: The transaction date.
        description: The first line of the description.
        details: The continuation lines, when present.
        amount: The change in the balance, positive when money is added.
    """

    account: str
    date: str
    description: str
    details: NotRequired[list[str]]
    amount: str


def find_account(line: str) -> str | None:
    """
    Find the account whose section begins on a line.

    Args:
        line: A line of the statement.

    Returns:
        The account, or `None` if no section begins on the line.
    """
    return next(
        (
            account
            for account, pattern in ACCOUNT_PATTERNS.items()
            if pattern.search(line)
        ),
        None,
    )


def check_totals(
    transactions: list[Transaction],
    account: str,
    line: str,
    pdf_path: Path,
) -> None:
    """
    Exit unless an account's transactions add up to its totals line.

    Args:
        transactions: The transactions read so far.
        account: The account the totals are for.
        line: The line with the totals.
        pdf_path: The statement, for error messages.
    """
    totals = TOTALS_PATTERN.search(line)
    assert totals
    amounts = [
        Decimal(transaction["amount"])
        for transaction in transactions
        if transaction["account"] == account
    ]
    subtracted = -sum((amount for amount in amounts if amount < 0), Decimal(0))
    added = sum((amount for amount in amounts if amount > 0), Decimal(0))
    if (subtracted, added) != (
        parse_amount(totals.group(1)),
        parse_amount(totals.group(2)),
    ):
        raise SystemExit(
            f"{pdf_path}: {account} totals {subtracted} subtracted and "
            + f"{added} added disagree with the statement's "
            + f"{totals.group(1)} and {totals.group(2)}"
        )


def parse_statement(pdf_path: Path) -> tuple[None, list[Transaction]]:
    """
    Read the transactions on a Citi bank statement.

    Args:
        pdf_path: The statement.

    Returns:
        `None` in place of an account number, and the transactions.
    """
    transactions: list[Transaction] = []
    account: str | None = None
    balance: Decimal | None = None
    is_continuing = False
    for line in extract_pdf_text(pdf_path).splitlines():
        if found_account := find_account(line):
            if found_account != account:
                account, balance = found_account, None
            continue
        if account is None:
            continue
        if TOTALS_PATTERN.search(line):
            check_totals(transactions, account, line, pdf_path)
            continue
        match = TRANSACTION_PATTERN.match(line)
        if not match:
            is_continuing = is_continuing and bool(line.strip())
            if is_continuing:
                transactions[-1].setdefault("details", []).append(
                    collapse_whitespace(line)
                )
            continue
        is_continuing = False
        date_text, description, first_number, second_number = match.groups()
        new_balance = parse_amount(second_number or first_number)
        if description.startswith(BALANCE_OPENING_DESCRIPTION):
            balance = new_balance
            continue
        if description.startswith(BALANCE_CLOSING_DESCRIPTION):
            if new_balance != balance:
                raise SystemExit(
                    f"{pdf_path}: {account} closing balance {new_balance} "
                    + f"disagrees with {balance}"
                )
            continue
        if balance is None or second_number is None:
            raise SystemExit(
                f"{pdf_path}: unexpected line in {account}: {line.strip()}"
            )
        amount = new_balance - balance
        if abs(amount) != parse_amount(first_number):
            raise SystemExit(
                f"{pdf_path}: balance change {amount} disagrees with "
                + f"{first_number}: {line.strip()}"
            )
        transaction: Transaction = {
            "account": account,
            "date": parse_date(date_text, pdf_path).isoformat(),
            "description": collapse_whitespace(description),
            "amount": str(amount),
        }
        transactions.append(transaction)
        balance = new_balance
        is_continuing = True
    return None, transactions


if __name__ == "__main__":
    run_parser(parse_statement, __doc__)
