#!/usr/bin/env python3
"""
Extract transactions from Citi credit card statement PDFs as JSON.

Usage:
    parse_citi_card_statement.py STATEMENT.pdf [STATEMENT.pdf ...]
        --account ACCOUNT
        [--activity ACTIVITY.txt ...]

Prints one object per transaction with `account` (from `--account`), `section`,
`transaction_date` (only when the statement gives one), `post_date`,
`description`, `details` (continuation lines, when present), and `amount`
(negative for payments and credits). Refuses to produce output if the
statements are for different cards or if the previous balance plus every
transaction is not the new balance.

`ACTIVITY.txt` is the account activity copied from Citi's website (date,
merchant, amount, and points per transaction). Each statement transaction
matched to an activity entry gains `cash_back` (points / amount, as a percent,
or `null` when the activity shows `N/A`), `activity_date` (only when it differs
from `transaction_date`), and `merchant` (only when it differs from
`description`). Unmatched transactions and entries are reported on stderr.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import NotRequired, TypedDict

from common import (
    check_balances,
    collapse_whitespace,
    extract_pdf_text,
    label_with_account,
    make_argument_parser,
    parse_amount,
    parse_date,
    parse_month_day,
    search_date,
    search_or_exit,
    write_json,
)

AMOUNT_PATTERN = r"-?\$[\d,]+\.\d\d"

ACCOUNT_NUMBER_PATTERN = re.compile(r"Account number ending in: (\d{4})")
ACTIVITY_AMOUNT_PATTERN = re.compile(rf"^{AMOUNT_PATTERN}$")
ACTIVITY_DATE_PATTERN = re.compile(r"^[A-Z][a-z]{2} \d{2}, \d{4}$")
ACTIVITY_DIGITAL_ACCOUNT_PATTERN = re.compile(
    r"\s*Digital Account Number X+\d{4}$"
)
ACTIVITY_MATCH_DAYS_MAX = 7
ACTIVITY_PLACEHOLDER = "undefined"
ACTIVITY_POINTS_PATTERN = re.compile(r"^(?:(-?[\d\s]+) points|N/A)$")
BALANCE_NEW_PATTERN = re.compile(rf"New balance\s+({AMOUNT_PATTERN})")
BALANCE_PREVIOUS_PATTERN = re.compile(
    rf"Previous balance\s+({AMOUNT_PATTERN})"
)
LINE_DATED_PATTERN = re.compile(
    r"^\s*(?:(\d\d/\d\d)\s+)?(\d\d/\d\d)\s+(\S.*)$"
)
LINE_ENDING_AMOUNT_PATTERN = re.compile(rf"^(.*?)\s+({AMOUNT_PATTERN})\s*$")
PERIOD_END_PATTERN = re.compile(
    r"Billing Period: \d\d/\d\d/\d\d-(\d\d/\d\d/\d\d)"
)
SECTIONS = {
    "Balance Transfers",
    "Cash Advances",
    "Fees Charged",
    "Interest Charged",
    "Payments, Credits and Adjustments",
    "Standard Purchases",
}
TABLE_END_PATTERN = re.compile(r"totals year-to-date")
TABLE_START_PATTERN = re.compile(r"^\s*(?:Trans\.|Sale)\s+Post\s*$")


class Transaction(TypedDict):
    """
    A transaction on a Citi card statement.

    Attributes:
        section: The section it is listed in, such as `Standard Purchases`.
        transaction_date: The transaction date, when the statement gives one.
        post_date: The post date.
        description: The first line of the description.
        details: The continuation lines, when present.
        amount: The amount, negative for payments and credits.
        activity_date: The activity's date, when it differs.
        merchant: The activity's merchant, when it differs.
        cash_back: The activity's points per dollar, or `None` for `N/A`.
    """

    section: str
    transaction_date: NotRequired[str]
    post_date: str
    description: str
    details: NotRequired[list[str]]
    amount: str
    activity_date: NotRequired[str]
    merchant: NotRequired[str]
    cash_back: NotRequired[str | None]


class ActivityEntry(TypedDict):
    """
    An entry in account activity copied from Citi's website.

    Attributes:
        date: The transaction date.
        merchant: The merchant.
        amount: The amount, negative for payments and credits.
        points: The points earned, or `None` for `N/A`.
    """

    date: str
    merchant: str
    amount: str
    points: int | None


def find_table_lines(text: str, pdf_path: Path) -> list[str]:
    """
    Find the lines of the transaction table.

    Args:
        text: The statement's text.
        pdf_path: The statement, for error messages.

    Returns:
        The lines between the table's header and its year-to-date totals.
    """
    lines = text.splitlines()
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if TABLE_START_PATTERN.match(line)
        ),
        None,
    )
    if start is None:
        raise SystemExit(f"{pdf_path}: could not find the transaction table")
    end = next(
        (
            index
            for index, line in enumerate(lines[start:], start)
            if TABLE_END_PATTERN.search(line)
        ),
        len(lines),
    )
    return lines[start + 1 : end]


def group_transaction_lines(
    table_lines: list[str],
    pdf_path: Path,
) -> list[tuple[str, list[str]]]:
    """
    Group the table's lines by transaction.

    Args:
        table_lines: The lines of the transaction table.
        pdf_path: The statement, for error messages.

    Returns:
        Each transaction's section and lines, from dated line to amount.
    """
    transaction_line_groups: list[tuple[str, list[str]]] = []
    section: str | None = None
    for line in table_lines:
        stripped = line.strip()
        if not stripped:
            continue
        previous_lines = (
            transaction_line_groups[-1][1] if transaction_line_groups else []
        )
        is_open = bool(
            previous_lines
        ) and not LINE_ENDING_AMOUNT_PATTERN.match(previous_lines[-1])
        if LINE_DATED_PATTERN.match(line):
            if section is None:
                raise SystemExit(
                    f"{pdf_path}: transaction outside a section: {stripped}"
                )
            transaction_line_groups.append((section, [line]))
        elif is_open:
            transaction_line_groups[-1][1].append(line)
        elif stripped in SECTIONS:
            section = stripped
    return transaction_line_groups


def parse_transaction(
    section: str,
    lines: list[str],
    period_end: date,
    pdf_path: Path,
) -> Transaction:
    """
    Read a transaction from its lines.

    Args:
        section: The section it is listed in.
        lines: Its lines, starting with the dated one.
        period_end: The last day of the billing period.
        pdf_path: The statement, for error messages.

    Returns:
        The transaction.
    """
    dated_line = LINE_DATED_PATTERN.match(lines[0])
    assert dated_line
    transaction_date_text, post_date_text, first_description_line = (
        dated_line.groups()
    )
    description_lines = [first_description_line] + [
        line.strip() for line in lines[1:]
    ]
    amount_match = LINE_ENDING_AMOUNT_PATTERN.match(description_lines[-1])
    if not amount_match:
        raise SystemExit(
            f"{pdf_path}: no amount for "
            + repr(collapse_whitespace(first_description_line))
        )
    description_lines[-1] = amount_match.group(1)
    description, *details = (
        collapse_whitespace(line) for line in description_lines
    )
    transaction: Transaction = {
        "section": section,
        "post_date": parse_month_day(post_date_text, period_end).isoformat(),
        "description": description,
        "amount": str(parse_amount(amount_match.group(2))),
    }
    if transaction_date_text:
        transaction["transaction_date"] = parse_month_day(
            transaction_date_text,
            period_end,
        ).isoformat()
    if details:
        transaction["details"] = details
    return transaction


def parse_statement(pdf_path: Path) -> tuple[str, list[Transaction]]:
    """
    Read the transactions on a Citi card statement.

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
    transactions = [
        parse_transaction(section, lines, period_end, pdf_path)
        for section, lines in group_transaction_lines(
            find_table_lines(text, pdf_path),
            pdf_path,
        )
    ]
    check_balances(
        text,
        pdf_path,
        BALANCE_PREVIOUS_PATTERN,
        BALANCE_NEW_PATTERN,
        transactions,
    )
    return account_number.group(1), transactions


def split_activity_records(text: str) -> list[list[str]]:
    """
    Split copied activity into one record per entry.

    Args:
        text: The activity copied from Citi's website.

    Returns:
        Each entry's nonblank lines, starting with its date.
    """
    records: list[list[str]] = []
    for line in text.splitlines():
        field = "".join(
            character
            for character in line
            if unicodedata.category(character) != "Cc"
        ).strip()
        if ACTIVITY_DATE_PATTERN.match(field):
            records.append([field])
        elif field and field != ACTIVITY_PLACEHOLDER and records:
            records[-1].append(field)
    return records


def parse_activity(activity_path: Path) -> list[ActivityEntry]:
    """
    Read the entries in copied activity.

    Args:
        activity_path: A file of activity copied from Citi's website.

    Returns:
        The entries.
    """
    entries: list[ActivityEntry] = []
    for record in split_activity_records(activity_path.read_text()):
        date_field, *merchant_fields, amount_field, points_field = record
        points_match = ACTIVITY_POINTS_PATTERN.match(points_field)
        if not (
            merchant_fields
            and ACTIVITY_AMOUNT_PATTERN.match(amount_field)
            and points_match
        ):
            raise SystemExit(
                f"{activity_path}: could not parse entry {record}"
            )
        points_text = points_match.group(1)
        entries.append(
            {
                "date": parse_date(date_field, activity_path).isoformat(),
                "merchant": ACTIVITY_DIGITAL_ACCOUNT_PATTERN.sub(
                    "",
                    " ".join(merchant_fields),
                ),
                "amount": str(parse_amount(amount_field)),
                "points": (
                    int("".join(points_text.split())) if points_text else None
                ),
            }
        )
    return entries


def count_days_between(first: str, second: str) -> int:
    """
    Count the days between two ISO dates.

    Args:
        first: One date.
        second: The other date.

    Returns:
        The number of days, regardless of order.
    """
    return abs((date.fromisoformat(first) - date.fromisoformat(second)).days)


def merge_activity(
    transactions: list[Transaction],
    entries: list[ActivityEntry],
) -> None:
    """
    Pair entries with transactions of equal amount, closest dates first.

    Args:
        transactions: The transactions, updated in place with their entries.
        entries: The activity entries.
    """
    pairs = sorted(
        (
            count_days_between(
                entry["date"],
                transaction.get("transaction_date", transaction["post_date"]),
            ),
            transaction_index,
            entry_index,
        )
        for transaction_index, transaction in enumerate(transactions)
        for entry_index, entry in enumerate(entries)
        if Decimal(entry["amount"]) == Decimal(transaction["amount"])
        and count_days_between(entry["date"], transaction["post_date"])
        <= ACTIVITY_MATCH_DAYS_MAX
    )
    matched_transactions: set[int] = set()
    matched_entries: set[int] = set()
    for _, transaction_index, entry_index in pairs:
        if (
            transaction_index in matched_transactions
            or entry_index in matched_entries
        ):
            continue
        matched_transactions.add(transaction_index)
        matched_entries.add(entry_index)
        transaction, entry = (
            transactions[transaction_index],
            entries[entry_index],
        )
        if entry["date"] != transaction.get("transaction_date"):
            transaction["activity_date"] = entry["date"]
        if entry["merchant"] != transaction["description"]:
            transaction["merchant"] = entry["merchant"]
        transaction["cash_back"] = (
            None
            if entry["points"] is None
            else str(
                (
                    Decimal(entry["points"]) / Decimal(transaction["amount"])
                ).quantize(Decimal("0.01"))
            )
        )
    for transaction_index, transaction in enumerate(transactions):
        if transaction_index not in matched_transactions:
            print(
                "no activity entry for "
                + f"{transaction['post_date']} {transaction['description']} "
                + transaction["amount"],
                file=sys.stderr,
            )
    for entry_index, entry in enumerate(entries):
        if entry_index not in matched_entries:
            print(
                "activity entry not on any statement: "
                + f"{entry['date']} {entry['merchant']} {entry['amount']}",
                file=sys.stderr,
            )


def main() -> None:
    """Print the transactions on every statement, merged with any activity."""
    parser = make_argument_parser(__doc__, needs_account=True)
    parser.add_argument(
        "--activity",
        action="append",
        default=[],
        type=Path,
        help="account activity copied from Citi's website",
    )
    arguments = parser.parse_args()
    statements = [
        parse_statement(statement) for statement in arguments.statements
    ]
    if arguments.activity:
        merge_activity(
            [transaction for _, rows in statements for transaction in rows],
            [
                entry
                for path in arguments.activity
                for entry in parse_activity(path)
            ],
        )
    write_json(label_with_account(statements, arguments.account))


if __name__ == "__main__":
    main()
