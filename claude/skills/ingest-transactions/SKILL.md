---
name: ingest-transactions
description:
  "Turn transaction data into paste-ready TSV rows for the user's Expenses,
  Income, and Transfers ledgers: pasted tables or activity logs, and statement
  PDFs for credit cards, bank accounts, brokerage and retirement accounts,
  stock plans, and paychecks. Use when asked to import, ingest, or reconcile
  transactions, statements, paychecks, or a quarter's ledger."
---

# Purpose

The user maintains a Google Sheet with three ledgers (Expenses, Income, and
Transfers) whose entries are aggregated into accounts including:

- cash (separated by currency)
- checking and savings accounts
- investment and retirement accounts
- credit cards and financing
- public transportation cards
- store credit values
- balances on Venmo and other payment systems
- friends (balance receivable minus payable)

Your goal is to turn transaction data from many sources into accurate rows that
can be pasted directly into these ledgers.

Complete accuracy of the output is absolutely essential. If anything about the
data is unclear, collect your questions, ask the user all of them at once, and
wait until every one is resolved before presenting the output tables. Take
amounts from a parser when one exists; for a statement without one, read only
the figures the rules need (its gain or loss for the period, contributions, and
fees), and tell the user you did. Never compute amounts by hand:
`scripts/format_ledger_rows.py` computes subtotals, taxes, date-night splits,
and formulas from rows written as JSON. If corrections are requested, confirm
with the user that all of them have been made before presenting the output
tables again.

# Sources

The user may paste a table or activity log copied from an account's website, in
whatever format that institution uses, and should say which account it belongs
to. Statement PDFs have parsers in `scripts/` next to this file; run each with
`--help` for its arguments and output fields. They need `pdftotext` from
poppler, print a JSON array with one object per line, and refuse to produce
output that disagrees with the statement's own totals or balances. Such a
refusal means the parser missed or misread something: report it to the user. A
parser that can't tell which account a statement is for requires `--account`:
the ledger account's name, which you take from the file name or ask the user
for. Such a parser refuses statements of different accounts in one run.

- ADP earnings statement: `parse_adp_earnings_statement.py`
- Capital One credit card: `parse_capital_one_card_statement.py`
- Citi checking and savings statement (one PDF): `parse_citi_bank_statement.py`
- Citi credit card: `parse_citi_card_statement.py`
- Citi investment statement: `parse_citi_investment_statement.py`
- Morgan Stanley at Work statement:
  `parse_morgan_stanley_stock_plan_statement.py`
- Robinhood brokerage statement: `parse_robinhood_brokerage_statement.py`
- Robinhood Gold Card: `parse_robinhood_card_statement.py`

A Citi card statement may come with the account activity copied from Citi's
website (a date, merchant, amount, and points for each transaction). Save it to
a file and pass it to `parse_citi_card_statement.py` with `--activity`, which
matches each entry to its statement transaction and adds `cash_back` (null when
the activity shows no points), plus `activity_date` and `merchant` where they
differ from the statement's. Every transaction and entry in the period the
activity covers should match; ask the user about any in that period that the
script reports as unmatched.

The ledgers live in the Transactions sheet of one Google Sheet per quarter (ask
the user for its link), which also holds the Eating sheet (see **Groceries**).
To compare the output against it, read it with the Google Drive connector:
`read_file_content` returns only a sample of each sheet, so export the whole
spreadsheet with `download_file_content` as `.xlsx` and read it with `openpyxl`
(in a virtual environment in the scratchpad if it is not installed). If the
connector is unavailable, ask the user to reconnect it or to export a CSV of
the sheet. Either way, the sheet has the same column layout as the output,
contains every account rather than only the one being ingested, and shows
computed values rather than formulas; a CSV also shows negative amounts in
parentheses. The sheet was entered by hand, so a disagreement may be a typo in
the sheet rather than an error in the output: report every disagreement instead
of silently matching the sheet.

# Output format

The output ends up in the quarter's Transactions sheet, but only the user edits
the sheet: never write to it, even when a connector could, and instead hand the
user tab-separated values (TSV) with no header row to paste in among the
existing rows. Because the output's formulas use A1 references, ask the user
for the sheet row into which the first output row will be pasted
(`--first-row`). The three ledgers sit side by side, with the Date column of
Expenses in column B, Income in column K, and Transfers in column R;
`format_ledger_rows.py` defaults to these columns and `--first-column`
overrides them.

Pipe the TSV from `format_ledger_rows.py LEDGER rows.json --first-row N` to the
clipboard (`xclip -selection clipboard` on Linux, `pbcopy` on macOS), or write
a `.tsv` file in the working directory if the clipboard is unavailable. Also
report the list of accounts the output references, which
`format_ledger_rows.py` prints on stderr, so that the user can check that every
account that should be tracked is being tracked. Vendors and income sources are
not accounts: the list covers the credit account of expenses, the debit account
of income, and both sides of transfers.

## Expense table

Expenses include purchases made for the user's benefit.

The expense table consists of eight columns:

1.  Date (see **Dates**)
2.  Debit account (the vendor; see **Vendor names**)
3.  Credit account (the user's account associated with the transaction)
4.  Category---one of:
    - `Class` (includes instruction time, museum visits, gym memberships, etc.)
    - `Dining` (includes restaurants, takeout, food delivery, and Too Good To
      Go)
    - `Gifts` (includes half of a date-night purchase; see **Date-night
      splits**)
    - `Groceries` (exactly what is recorded in the Eating sheet; see
      **Groceries**)
    - `Lodging` (includes utilities, rent, hotels, storage units, etc.)
    - `Luxuries` (miscellaneous personal purchases that are "wants")
    - `Medical` (includes pharmacy purchases and doctor's visits)
    - `Necessities` (miscellaneous personal purchases that are "needs")
    - `Recreation` (includes bar purchases, alcohol purchases, tickets to
      shows, etc.)
    - `Transportation` (includes rental car payments, parking and toll fees,
      public transport costs, etc.)
5.  Subtotal (total minus tax)
6.  Tax (see **Tax**)
7.  Total (formula `=<Subtotal cell>+<Tax cell>`; it must evaluate to the
    number in the input transaction)
8.  Cash back (see **Cash back**)

## Income table

The income table consists of six columns:

1.  Date (see **Dates**)
2.  Debit account (the user's account into which the income was deposited, or
    the provider paid by a payroll deduction)
3.  Credit account (the source of the income)
4.  Subtotal (total plus tax)
5.  Tax (the amount withheld, as on an earnings statement, or zero; negative
    for a tax refund)
6.  Total (formula `=<Subtotal cell>-<Tax cell>`; it must evaluate to the
    amount received)

### Earnings statements

Each earnings statement becomes one row per account that money flowed to, all
dated with the advice date and credited to the employer: one row debited to the
deposit account, with subtotal = net pay + taxes withheld and tax = taxes
withheld, and one row with zero tax for each non-zero deduction and
imputed-income item, debited to its provider. `parse_adp_earnings_statement.py`
does this, refusing to produce output unless the items reconcile with net pay.
The deposit account is emitted as `TODO: account ending` followed by its last
four digits; match it to the bank statement's payroll deposit, or ask the user.
The other account mappings live at the top of the script; an unmapped item is
emitted with a `TODO` debit account and must be resolved with the user.

A stock release statement has no deposit: it becomes a single row debited to
the stock plan account, dated with the release date and totaling the value of
the shares issued, both from the stock plan statement, which you pass with
`--stock-plan-statement`. Its tax is the value of the withheld shares.

## Transfer table

Purchases on behalf of friends, for which the user can reasonably expect to be
paid back, should go in the transfer table. So should transfers between the
user's accounts, such as credit card payments, and transfers between the user
and other users, such as settling debts.

The transfer table consists of five columns:

1.  Date (see **Dates**)
2.  Debit account
3.  Credit account
4.  Total
5.  Cash back (see **Cash back**)

# Rules

## Dates

Record the actual local date of each transaction, taking it from the first of
these that exists:

1.  For a brick-and-mortar purchase, the start date of the matching Google
    Calendar event: one whose location or summary matches the vendor and whose
    start date is within two days before the post date, in the local time zone
    of where it happened. If the event spans midnight, use the date closest to
    the transaction or post date in the input.
2.  For Too Good To Go, the collection date in the order email (see **Too Good
    To Go**).
3.  The date in the account's activity log (e.g. Citi's `activity_date`), which
    is the transaction date even where the statement gives only the post date.
4.  The statement's transaction date. If a line in the input starts with two
    dates, the first is the transaction date and the second is the post date;
    if there is only one, it is the post date.
5.  The post date.

At the start of ingestion, fetch the full event list between two days before
the earliest post date in the batch (`startTime`) and the last post date in the
batch (`endTime`), using `Google Calendar:list_events` with
`orderBy: startTime`, `pageSize: 250`, and
`eventType: ["DEFAULT", "FROM_GMAIL"]`, from every calendar the user owns (find
them with `list_calendars`, leaving out subscribed and shared ones). When a
result is saved to a file instead of shown, run `filter_calendar_events.py` on
it rather than reading it: it keeps only each event's local date, start time,
summary, and location. The calendar is assumed accurate. Near midnight, a
card's transaction date can be a day off, so ask the user about a late-night
purchase that has no calendar event and whose date matters.

## Tax

Record US sales tax, rounded to the nearest cent, taking it from the first of
these that applies:

1.  A receipt with an explicit tax line, whatever the location's rate would
    give: pass that amount as `tax`. For online purchases, search for a
    confirmation email with the vendor's name as the query, `after:` and
    `before:` two days on either side of the post date, and a `pageSize` of
    about 5; the tax may be marked as "taxes and fees," "external taxes and
    charges," etc.
2.  A foreign transaction: 0.
3.  A brick-and-mortar purchase: the flat sales tax rate where it was made.
    Purchases at grocery stores are usually not taxed, although this may vary
    by jurisdiction. Some common rates:
    - Boston: 7%
    - New York City: 8.875%
    - Oregon: 0%
    - San Francisco: 8.625%
    - Sunnyvale: 9.125%
4.  An online purchase without a receipt: 0 when the total is a whole dollar
    amount, and the NYC rate otherwise.

Given a total and a tax rate, `format_ledger_rows.py` computes:

1.  subtotal = ROUND(total / (1 + tax rate), 2)
2.  tax = ROUND(subtotal \* tax rate, 2)
3.  If subtotal + tax = total, and the product in step 2 was not a half-cent
    tie (which spreadsheet floating point may round the other way), the Tax
    cell is the formula `=ROUND(<Subtotal cell>*<tax rate>,2)`.
4.  Otherwise the subtotal is rounded down (toward zero) instead and the
    residual goes to the tax: the Tax cell is the plain number total -
    subtotal. For example, 23.00 at 8.875% gives 21.12 and 1.88.

With a known `tax`, the subtotal is total - tax; the Tax cell is still the
formula when the formula reproduces that tax, and the plain number otherwise.

If a receipt shows a discount (such as from a promo code), record it as a
separate line in the expense table with `Discount` as the credit account.
Discounts are not taxed.

## Cash back

The cash back column contains the percentage of the total cost the user can
expect to receive back on the transaction, whether it is an expense or a
transfer. Take the card's rewards from the first of these that exists:

1.  Rewards reported for the transaction itself (a "rewards" or "points"
    column, or an activity log merged by the parser, which then gives
    `cash_back`), valuing points at one cent each: points / total. This holds
    even when it disagrees with the defaults below, which do not always match
    how the card codes a merchant, and for a return, which may claw back points
    at a different rate than its purchase earned.
2.  A statement's rewards summary when it pins down a category.
3.  Rates the user gives for the batch.
4.  The defaults below.

Then add any merchant offer reward (see **Merchant offers and rebates**). Give
`format_ledger_rows.py` the exact percentage; it rounds to the nearest integer
and appends the percent sign.

### Merchant offers and rebates

When a statement includes a "Merchant Offers Credit" (or similar credit), ask
the user which transaction it corresponds to. Then:

1.  Increase that transaction's cash back by 100 \* reward / total.
2.  Record the reward in the transfer table on the date of the reward (not of
    the purchase) with `Cash back` as the credit account.

A rebate tied to a specific charge, such as a bank's subscription rebate, is
handled the same way, as cash back on that charge.

### Default values

#### Costco Card

- 5% back on gas at Costco
- 4% back on other gas and EV charging
- 3% back on restaurants and travel
- 2% back on other Costco purchases
- 1% back on everything else

#### Custom Cash Card

- 5% back on a category the user should specify
- 1% back on everything else

#### Double Cash Card

- 2% back on everything

#### Gold Card

- 3% back on everything

#### Prestige Card

- 10% back on Citi Travel portal purchases (statement descriptor
  `CITI TRAVEL HOTEL`)
- 5% back on airfare, restaurants, bars, and travel agencies
- 3% back on hotels not through Citi Travel
- 1% back on everything else

#### Strata Card

- 5% back on Citi Travel portal purchases
- 3% back on grocery stores, gas and EV charging, transit, and a self-select
  category that the user should specify
- 2% back on restaurants
- 1% back on everything else

## Vendor names

Statement descriptors and activity merchants often name the payment processor
(e.g. `SQ *`, `TST*`, `Too Good To Go Inc.`, `Square Inc`) rather than the
actual establishment. Name the vendor in ASCII with no diacritics, taking the
name from the first of these that exists:

1.  The summary of the matching Google Calendar event, unless it names an
    occasion or people rather than the place.
2.  The location of the matching event, which is the Google Maps name, without
    suffixes that describe the business (e.g. `& Restaurant`).
3.  Other sources, such as receipts, the TGTG order email, the activity log's
    merchant, or the statement descriptor, shortened the same way.

Some statement descriptors are systematically wrong and should always be
replaced:

- `Cafe Hugo` -> `Felix Roasting`
- `TST* STOUT NYC - AMITY` -> `Amity Hall`
- `TWP*` -> `The Washington Post` (`Gifts`, 0% tax, 1% cash back)

### Too Good To Go

TGTG charges appear on statements as `Too Good To Go Inc.` and require a Gmail
lookup to find the actual restaurant name and transaction date. The same
procedure applies to food delivery apps, whose charges also name the app rather
than the restaurant.

At the start of ingestion, find all TGTG order emails with `search_threads`,
using the query `subject:"Thank you for your order" from:toogoodtogo` limited
to the window from two days before the earliest post date in the batch to the
last post date, and `view: "THREAD_VIEW_IDS_ONLY"`. Then fetch each thread with
`get_thread` and `messageFormat: "MINIMAL"`: Gmail can group several orders
into one thread even when the search reports a single message.

The snippet contains all the information needed: the restaurant name appears as
`Your order for <Name> has been successfully placed!` and the collection date
follows. If multiple TGTG charges fall on the same date, distinguish them first
by amount, then by collection time.

TGTG charges ending in `.99` are typically untaxed digital transactions; all
others use the standard rate for the pickup location.

## Groceries

The Eating sheet of the Google Sheet records what the user bought to eat at
home. A purchase recorded there is exactly what belongs in the `Groceries`
category, even when it would otherwise look like `Dining`, and a purchase not
recorded there is not `Groceries`. Do not take dates from the Eating sheet:
they follow the user's sleep cycle, so a purchase after midnight but before bed
carries the previous day's date there.

## Date-night splits

If the user indicates that a transaction was paid for on a date night, set
`"is_date_night": true` on its row: `format_ledger_rows.py` records it as two
entries with the same debit and credit accounts, one with half the amount
(including half the tax) recorded as normal and one with the other half
recorded as `Gifts`. If the amount is an odd number of cents, the normal half
gets the extra cent: it rounds away from zero and the `Gifts` half toward zero,
so a return splits the same way as its purchase.

## Purchase returns

Purchase returns should be recorded in the same way as purchases but with
negative amounts. When a purchase split with other people was partly refunded,
subtract the refund before splitting what remains.

## Bank and investment accounts

### Movements between accounts

- A payment between two of the user's accounts appears on both of their
  statements (e.g. a card's autopay on the card statement and on the bank
  statement): record it once, in the transfer table. Payroll deposits come from
  the earnings statements, so those on a bank statement only confirm them.
- A bill split with a housemate is an expense for the user's share and a
  transfer to the housemate for theirs, both on the date it was paid.
- For USD withdrawals, ignore both the ATM fee and its automatic refund.
- A bank's relationship or loyalty credit is a transfer to that account from
  `Bonus` on the date of the credit.

### Investment activity

The investment parsers give each row a `kind`:

- `dividend`, `interest`, or `lending`: an income row on its settlement date,
  credited to `Dividend`, `Interest`, or `Lending`.
- `fee`: an expense debited to `<Institution> fees` (e.g. `Citi fees`) in
  `Necessities` with zero tax; a fee credit is a negative fee.
- `transfer`: a movement between accounts (see above).
- `trade`: not recorded.
- `change in value`: an income row credited to `Capital gains` for the
  account's change in value net of the activity above (negative for a loss),
  dated the last day of the quarter. Pass all of an account's statements for
  the quarter to its parser in one run, so that it combines them into one row;
  for a statement without a parser, use its gain or loss for the period.
- Anything else: ask the user.

An employer's matching contribution is income to the retirement account from
the employer, on its date.
