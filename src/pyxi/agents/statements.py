"""Bank and credit card statements, read into the same rows Penny builds from receipt emails.

The user drops in the file their bank lets them download. A CSV is the main case: every bank
lays its columns out differently, so the columns are found from the header row, or from what
the cells hold when there is no header. A PDF is best effort: the lines that start with a date
and end with an amount. Either way the result is a list of :class:`pyxi.agents.penny.Receipt`,
spending positive and money back negative, so the questions asked of receipts ("how much did I
pay Uber this year") can be asked of a statement.

All in code: no model, no network.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pyxi.agents.penny import Receipt, categorise


class StatementError(ValueError):
    """The file can't be read as a statement. The message is for the user, in plain words."""


@dataclass
class Statement:
    rows: list[Receipt]  # spending positive, money back (refunds, credits) negative, oldest first
    skipped: int  # lines that looked like transactions but could not be read
    currency: str  # "$", or a code Penny's money() knows (CAD, USD, EUR, GBP); "" if unknown
    first: str  # ISO date of the earliest row ("" if none)
    last: str  # ISO date of the latest row
    source: str  # the file name


@dataclass
class _Raw:
    """One transaction line as written, before working out which way the money went."""

    day: date
    desc: str
    value: float  # signed the way the statement signs it
    kind: str = ""  # "out" or "in" when the statement says so (a debit column, "CR")
    move: int = 0  # -1 the running balance fell by this amount, 1 it rose, 0 not known


@dataclass
class _Cols:
    date: int = -1
    desc: int = -1
    amount: int = -1
    debit: int = -1
    credit: int = -1
    kind: int = -1
    currency: int = -1


# ------------------------------------------------------------------------------ what a line is
# Paying the card off is not spending: the spending is the purchases already listed.
# "AUTOPAY PAYMENT" is the card being paid; "HYDRO AUTOPAY" on a bank account is a bill being
# paid, which is spending, so autopay only counts at the start of the line. A bank's "VISA
# PAYMENT" is the card paid from the other side: its purchases are on the card's own statement.
_PAYMENT = re.compile(
    r"\bpayment\s*[-:]?\s*thank\s*you\b|\bpayment\s+received\b|"
    r"^\W*(?:online\s+|scheduled\s+)?auto\s?pay(?:ment)?\b|"
    r"\b(?:credit\s+card|visa|mastercard|amex|american\s+express)\s+payment\b",
    re.I,
)
_BALANCE = re.compile(
    r"\b(?:opening|closing|previous|new|beginning|ending|starting|statement|current|available)"
    r"\s+balance\b|\bbalance\s+(?:brought\s+|carried\s+)?forward\b",
    re.I,
)
# Money moved between the user's own accounts. An e-transfer or a wire pays somebody.
_TRANSFER = re.compile(r"\b(?:transfers?|tfr|trf|xfer)\b", re.I)
_PAYS_SOMEBODY = re.compile(r"\be-?\s?transfer\b|\bwire\b", re.I)
_REFUND = re.compile(
    r"\b(?:refund(?:ed|s)?|returns?|returned|reversal|reversed|credit\s+adj(?:ustment)?)\b", re.I
)
# A tax refund is income, not money back from a shop.
_TAX = re.compile(r"\btax(?:es)?\b", re.I)
_INCOME = re.compile(
    r"\b(?:deposit|payroll|salary|pay\s?cheque|paycheck|direct\s+dep|rebate)\b", re.I
)
# These cost money, whatever the category words say.
_COSTS = re.compile(r"\b(?:interest|fees?|service\s+charge|overdraft|nsf)\b", re.I)


def _not_spending(desc: str) -> bool:
    if _BALANCE.search(desc) or _PAYMENT.search(desc):
        return True
    return bool(_TRANSFER.search(desc)) and not _PAYS_SOMEBODY.search(desc)


def _is_refund(desc: str) -> bool:
    return bool(_REFUND.search(desc)) and not _TAX.search(desc)


# ------------------------------------------------------------------------------ amounts
_CURRENCY = re.compile(
    r"(?:CA|US|AU|NZ|C|A)\s?\$|\$|€|£|\b(?:CAD|USD|AUD|NZD|EUR|GBP)\b", re.I
)
_CODE = {"CA$": "CAD", "C$": "CAD", "US$": "USD", "AU$": "AUD", "A$": "AUD", "NZ$": "NZD"}
_CODE |= {"€": "EUR", "£": "GBP", "$": "$"}
_MARK = re.compile(r"\s*\b(CR|DR|DB)\.?$", re.I)
_EU_NUMBER = re.compile(r"\d{1,3}(?:[.\s']\d{3})*,\d{1,2}|\d+,\d{1,2}")
_NUMBER = re.compile(r"\d+\.?\d*|\.\d+")
# What a money cell looks like when nothing says which column is which: cents at the end.
_MONEYISH = re.compile(r"\d[.,]\d{2}\)?-?\s*(?:CR|DR|DB)?\.?$", re.I)
_HARD_SPACE, _MINUS, _BOM = chr(0xA0), chr(0x2212), chr(0xFEFF)


def _currency_in(text: str) -> str:
    """'$12.00' -> '$', 'CA$12.00' or 'Amount (CAD)' -> 'CAD', nothing said -> ''."""
    m = _CURRENCY.search(text)
    if not m:
        return ""
    found = m.group(0).upper().replace(" ", "")
    return _CODE.get(found, found)


def _amount(text: str) -> tuple[float, str] | None:
    """'$1,234.56' -> (1234.56, ''), '(12.00)' and '12.00-' -> (-12.0, ''), '12.00 CR' ->
    (12.0, 'CR'). None when the cell is not a number."""
    s = text.replace(_HARD_SPACE, " ").replace(_MINUS, "-").strip()
    mark = ""
    if m := _MARK.search(s):
        mark = "CR" if m.group(1).upper() == "CR" else "DR"
        s = s[: m.start()].strip()
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1]
    s = _CURRENCY.sub("", s).strip()
    if s.endswith("-"):
        negative, s = True, s[:-1]
    if s.startswith("-"):
        negative, s = True, s[1:]
    s = s.lstrip("+").strip()
    if _EU_NUMBER.fullmatch(s):  # 1.234,56
        s = re.sub(r"[.\s']", "", s).replace(",", ".")
    else:
        s = s.replace(",", "").replace("'", "")
    if not _NUMBER.fullmatch(s):
        return None
    value = float(s)
    return (-value if negative else value), mark


# ------------------------------------------------------------------------------ dates
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_YEAR = r"((?:19|20)\d{2})(?![.,]?\d)"
_ISO = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
_COMPACT = re.compile(r"((?:19|20)\d{2})(\d{2})(\d{2})(?![.,]?\d)")
_NUMERIC = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?!\d)")
_MONTH_DAY = re.compile(_MON + r"\s*(\d{1,2})(?!\d)(?:(?:,\s*|\s+)" + _YEAR + ")?", re.I)
_DAY_MONTH = re.compile(
    r"(\d{1,2})[-\s]" + _MON + r"(?:[-,\s]+" + _YEAR + r"|-(\d{2})(?!\d))?", re.I
)
_NO_YEAR = re.compile(r"(\d{1,2})/(\d{1,2})(?![\d/.,])")
# With a year after it, or with a slash: "18.40" alone is an amount, not the 18th.
_NUMERIC_START = re.compile(r"\s*(\d{1,2})(?:[-/.]\d{1,2}[-/.]\d{2,4}|/\d{1,2})(?!\d)")
_TIME = re.compile(r"T?\s*\d{1,2}:\d{2}")
# A year in running text, not the "2026.00" of an amount.
_YEAR_SAID = re.compile(r"(?<![\d.,$#*])(20\d{2})(?!\d|[.,]\d)")


def _take_date(text: str, day_first: bool) -> tuple[tuple[int, int, int], int] | None:
    """The date the text starts with, as (year, month, day) and where it ends. The year is 0
    when the statement leaves it off ("Nov 03"), which only a PDF does."""
    if m := _ISO.match(text):
        return (int(m.group(1)), int(m.group(2)), int(m.group(3))), m.end()
    if m := _COMPACT.match(text):
        return (int(m.group(1)), int(m.group(2)), int(m.group(3))), m.end()
    if m := _NUMERIC.match(text):
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        year = y if y > 99 else 2000 + y
        return ((year, b, a) if day_first else (year, a, b)), m.end()
    if m := _MONTH_DAY.match(text):
        month = _MONTHS.index(m.group(1).lower()) + 1
        return (int(m.group(3) or 0), month, int(m.group(2))), m.end()
    if m := _DAY_MONTH.match(text):
        month = _MONTHS.index(m.group(2).lower()) + 1
        year = int(m.group(3)) if m.group(3) else 2000 + int(m.group(4)) if m.group(4) else 0
        return (year, month, int(m.group(1))), m.end()
    if m := _NO_YEAR.match(text):
        a, b = int(m.group(1)), int(m.group(2))
        return ((0, b, a) if day_first else (0, a, b)), m.end()
    return None


def _day(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:  # the 31st of November, month 13
        return None


def _cell_date(cell: str, day_first: bool) -> date | None:
    """A whole CSV cell as a date; a time after it is fine, anything else is not a date."""
    cell = cell.strip()
    got = _take_date(cell, day_first)
    if not got or not got[0][0]:
        return None
    rest = cell[got[1] :].strip()
    if rest and not _TIME.match(rest):
        return None
    return _day(*got[0])


def _day_first(texts: Iterable[str]) -> bool:
    """03/11/2026 is the 3rd of November when any date in the file starts with a number over
    12; otherwise it is read month first."""
    for text in texts:
        m = _NUMERIC_START.match(text)
        if m and int(m.group(1)) > 12:
            return True
    return False


# ------------------------------------------------------------------------------ merchant names
# Checked first, anywhere in the line: these show up under many spellings.
_KNOWN: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bUBER\s*\*?\s*EATS\b", re.I), "Uber Eats"),
    (re.compile(r"\bUBER\b", re.I), "Uber"),
    (re.compile(r"\b(?:AMZN|AMAZON)\b", re.I), "Amazon"),
    (re.compile(r"\bAPPLE\.COM/BILL\b", re.I), "Apple"),
    (re.compile(r"\bGOOGLE\s*\*", re.I), "Google"),
    (re.compile(r"\bLYFT\b", re.I), "Lyft"),
    (re.compile(r"\bDOORDASH\b", re.I), "DoorDash"),
    (re.compile(r"\bMCDONALD'?S\b", re.I), "McDonald's"),
    (re.compile(r"\bWAL-?MART\b", re.I), "Walmart"),
]
# What the card processor or the bank puts in front of the shop's name.
_PREFIX = re.compile(
    r"^(?:(?:SQ|TST|PAYPAL|PP|SP|IN|PY|FS|DD|CKE|TOAST)\s*\*\s*|"
    r"(?:POS|PURCHASE|DEBIT|VISA|INTERAC|MASTERCARD|MC|CHECKCARD|CONTACTLESS|RETAIL|"
    r"RECURRING|PRE-?AUTHORI[SZ]ED|REFUND|RETURN|REVERSAL|CARD|PAYMENT|WITHDRAWAL)\b"
    r"[\s\-:*]*)"
)
_SUFFIX = re.compile(r"[\s\-]*\b(?:REFUND|RETURN|REVERSAL|CREDIT)\s*$")
_PHONE = re.compile(r"(?:\+?1[-. ]?)?\(?\b\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}\b")
_WEB = re.compile(r"\bHTTPS?://|\bWWW\.")
_DOMAIN = re.compile(r"\.(?:COM|CA|NET|ORG|CO|IO|APP)\b(?:/\S*)?")
_STORE_NO = re.compile(r"#\s*\w+")
_COUNTRIES = {"USA", "US", "CAN", "CANADA", "GB", "UK"}
# Provinces and states. Left out: the ones that are also words a shop's name ends with
# (CO, IN, OR, ME, OK, HI, LA, DE, ID, AL).
_STATES = {
    "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT",
    "AK", "AZ", "AR", "CA", "CT", "FL", "GA", "IL", "IA", "KS", "KY", "MD", "MA", "MI", "MN",
    "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
}  # fmt: skip
# The first word of a two-word city: NEW WESTMINSTER, SAN JOSE.
_CITY_HEADS = {
    "NEW", "SAN", "SANTA", "LOS", "LAS", "SAINT", "ST", "ST.", "FORT", "NORTH", "SOUTH", "EAST",
    "WEST", "PORT", "MOUNT", "LAKE", "SALT",
}  # fmt: skip


def _title(name: str) -> str:
    """BLUE DOOR CAFE -> Blue Door Cafe. Short names with no vowel (CVS, H&M) stay as they are."""
    words: list[str] = []
    for w in name.split():
        if "&" in w or (len(w) <= 4 and w.isalpha() and not re.search(r"[AEIOUYaeiouy]", w)):
            words.append(w.upper())
        else:
            words.append("-".join(part.capitalize() for part in w.split("-")))
    return " ".join(words)


def clean_merchant(description: str) -> str:
    """A statement's description line as a short name: "SQ *BLUE DOOR CAFE VANCOUVER BC" ->
    "Blue Door Cafe". Totals group on this name, so every spelling of one merchant (another
    store number, another reference code) has to come out the same."""
    text = " ".join(description.split())
    for pattern, name in _KNOWN:
        if pattern.search(text):
            return name
    s = text.upper()
    while True:
        shorter = _PREFIX.sub("", s, count=1).lstrip(" -:*")
        if not shorter or shorter == s:
            break
        s = shorter
    s = _SUFFIX.sub("", s) or s
    s = _DOMAIN.sub(" ", _WEB.sub(" ", _PHONE.sub(" ", s)))
    head, star, tail = s.partition("*")
    if star:  # NAME*2K4LX0QZ3 is a name and a reference code; NAME*MORE NAME is all name
        code = not tail.strip() or re.fullmatch(r"\S*\d\S*", tail.strip())
        s = head if head.strip() and code else f"{head} {tail}"
    words = _STORE_NO.sub(" ", s).replace(",", " ").replace("*", " ").split()

    def drop_codes() -> None:
        while len(words) > 1 and re.search(r"\d", words[-1]):
            words.pop()

    drop_codes()
    if len(words) > 1 and words[-1] in _COUNTRIES:
        words.pop()
    if len(words) > 2 and words[-1] in _STATES:  # NAME CITY BC: the city goes with it
        del words[-2:]
        if len(words) > 1 and words[-1] in _CITY_HEADS:
            words.pop()
        drop_codes()
    name = " ".join(words).strip(" -.:/'")
    return _title(name) or _title(text)


# ------------------------------------------------------------------------------ rows
def _majority(votes: Iterable[tuple[int, str]], tie: int) -> int:
    """Which sign (or which way the balance moves) means spending. On a statement most lines
    are spending, so it is the one most lines have; a line that says refund or payroll votes
    the other way."""
    tally = 0
    for sign, desc in votes:
        tally += -sign if _is_refund(desc) or _INCOME.search(desc) else sign
    return 1 if tally > 0 else -1 if tally < 0 else tie


def _outgoing(raws: list[_Raw]) -> list[tuple[date, str, float]]:
    """Each line as (day, description, amount), positive when the money left the account."""
    voters = [r for r in raws if r.value and not r.kind and not _not_spending(r.desc)]
    spend_move = _majority(((r.move, r.desc) for r in voters if r.move), tie=-1)
    signed = [r for r in voters if not r.move]
    spend_sign = _majority(((1 if r.value > 0 else -1, r.desc) for r in signed), tie=1)
    out: list[tuple[date, str, float]] = []
    for r in raws:
        if r.kind:
            leaves = r.kind == "out"
        elif r.move:
            leaves = r.move == spend_move
        else:
            leaves = (r.value > 0) == (spend_sign > 0)
        out.append((r.day, r.desc, abs(r.value) if leaves else -abs(r.value)))
    return out


def _statement(raws: list[_Raw], skipped: int, currency: str, source: str) -> Statement:
    lines = sorted(_outgoing(raws), key=lambda line: line[0])  # stable: same-day order kept
    rows: list[Receipt] = []
    charged: dict[str, float] = {}  # the largest charge so far from each merchant
    for day, desc, amount in lines:
        if not amount or _not_spending(desc):
            continue
        merchant = clean_merchant(desc) or "Unknown"
        if amount > 0:
            charged[merchant] = max(charged.get(merchant, 0.0), amount)
            cost = _COSTS.search(desc)
            category = "Bills and utilities" if cost else categorise(merchant, desc)
        else:
            # Money in is a refund when it says so, or when it comes from a merchant already
            # paid and is no more than was paid. Payroll and other income is neither.
            back = _is_refund(desc) or -amount <= charged.get(merchant, 0.0) + 0.005
            if not back:
                continue
            category = categorise(merchant, desc)
        rows.append(Receipt(day.isoformat(), merchant, round(amount, 2), currency, category, desc))
    return Statement(
        rows=rows,
        skipped=skipped,
        currency=currency,
        first=rows[0].day if rows else "",
        last=rows[-1].day if rows else "",
        source=source,
    )


# ------------------------------------------------------------------------------ CSV
_DATE_NAMES = [
    "transaction date", "trans date", "date", "posted date", "posting date", "post date",
    "date posted", "effective date", "value date",
]  # fmt: skip
_DESC_NAMES = [
    "description", "transaction description", "details", "transaction details", "merchant",
    "merchant name", "payee", "name", "memo", "transaction", "narrative", "particulars",
]  # fmt: skip
_AMOUNT_NAME = re.compile(r"(?:transaction )?amount(?: [a-z]{3})?")
_DEBIT_NAMES = {
    "debit", "debits", "withdrawal", "withdrawals", "money out", "paid out", "debit amount",
    "withdrawal amount",
}  # fmt: skip
_CREDIT_NAMES = {
    "credit", "credits", "deposit", "deposits", "money in", "paid in", "credit amount",
    "deposit amount",
}  # fmt: skip
_KIND_NAMES = {"type", "transaction type", "credit debit indicator", "debit credit", "dr cr"}
_KIND_SAID = {"debit": "out", "dr": "out", "credit": "in", "cr": "in"}


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:  # an older export, in the Windows code page
        return raw.decode("cp1252", errors="replace")


def _delimiter(text: str) -> str:
    """Comma, unless the file plainly uses something else (semicolons where commas are the
    decimal point, tabs)."""
    head = "\n".join(text.splitlines()[:50])
    return max(",;\t|", key=head.count)


def _cell(row: list[str], i: int) -> str:
    return row[i] if 0 <= i < len(row) else ""


def _header(rows: list[list[str]]) -> tuple[int, _Cols] | None:
    """The header row and what its columns are. Account names and date ranges can come first,
    so it is looked for in the first lines, not assumed to be line one."""
    for at, row in enumerate(rows[:40]):
        names = [re.sub(r"[^a-z0-9]+", " ", c.lower()).strip() for c in row]
        plain = [re.sub(r" \d$", "", n) for n in names]  # "Description 1"
        cols = _Cols()
        cols.date = next((names.index(n) for n in _DATE_NAMES if n in names), -1)
        cols.desc = next((plain.index(n) for n in _DESC_NAMES if n in plain), -1)
        for i, name in enumerate(names):
            if _AMOUNT_NAME.fullmatch(name) and cols.amount < 0:
                cols.amount = i
            elif name in _DEBIT_NAMES and cols.debit < 0:
                cols.debit = i
            elif name in _CREDIT_NAMES and cols.credit < 0:
                cols.credit = i
            elif name in _KIND_NAMES and cols.kind < 0:
                cols.kind = i
            elif name in ("currency", "currency code") and cols.currency < 0:
                cols.currency = i
        money = max(cols.amount, cols.debit, cols.credit) >= 0
        if cols.date >= 0 and (money or cols.desc >= 0):
            return at, cols
    return None


def _sniff(rows: list[list[str]], day_first: bool, known: _Cols | None) -> _Cols | None:
    """The columns from what the cells hold: the one with dates, the ones with money, and the
    wordiest of the rest. For a file with no header, or a header with a name not known here."""
    width = max((len(r) for r in rows), default=0)
    cols = known or _Cols()
    if cols.date < 0:
        hits = [sum(1 for r in rows if _cell_date(_cell(r, i), day_first)) for i in range(width)]
        if not any(hits):
            return None
        cols.date = hits.index(max(hits))
    data = [r for r in rows if _cell_date(_cell(r, cols.date), day_first)]
    money: list[int] = []
    letters: dict[int, int] = {}
    for i in range(width):
        if i in (cols.date, cols.desc):
            continue
        cells = [c for c in (_cell(r, i) for r in data) if c]
        looks = sum(1 for c in cells if _MONEYISH.search(c) and _amount(c))
        if cells and looks >= 0.8 * len(cells):
            money.append(i)
        else:
            letters[i] = sum(ch.isalpha() for c in cells for ch in c)
    if not money:
        return None
    if cols.desc < 0 and letters and max(letters.values()):
        cols.desc = max(letters, key=lambda i: letters[i])

    def filled(row: list[str], i: int) -> bool:
        got = _amount(_cell(row, i))
        return bool(got and got[0])

    # Two money columns with one filled on each line are money out and money in, in that
    # order. Two that are both filled are the amount and the running balance.
    if len(money) > 1:
        a, b = money[0], money[1]
        one_each = sum(1 for r in data if filled(r, a) != filled(r, b))
        if one_each >= 0.9 * len(data):
            cols.debit, cols.credit = a, b
            return cols
    cols.amount = money[0]
    return cols


def _csv_row(row: list[str], cols: _Cols) -> tuple[float, str] | None:
    """The amount on one line and which way it went ("out", "in", or "" for "by its sign")."""
    if cols.debit >= 0 or cols.credit >= 0:
        out, back = _amount(_cell(row, cols.debit)), _amount(_cell(row, cols.credit))
        if out and out[0]:
            return abs(out[0]), "out"
        if back and back[0]:
            return abs(back[0]), "in"
        if out or back:
            return 0.0, ""
    got = _amount(_cell(row, cols.amount))
    if not got:
        return None
    value, mark = got
    kind = _KIND_SAID.get(_cell(row, cols.kind).strip().lower(), "")
    if mark:
        kind = "in" if mark == "CR" else "out"
    return (abs(value), kind) if kind else (value, "")


def _read_csv(path: Path, raw: bytes) -> Statement:
    text = _decode(raw).lstrip(_BOM)
    try:
        parsed = list(csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text)))
    except csv.Error:
        parsed = []
    rows = [[c.strip() for c in r] for r in parsed if any(c.strip() for c in r)]
    day_first = _day_first(c for r in rows for c in r)
    found = _header(rows)
    body = rows[found[0] + 1 :] if found else rows
    cols = found[1] if found else None
    if cols is None or max(cols.amount, cols.debit, cols.credit) < 0:
        cols = _sniff(body, day_first, cols)
    if cols is None:
        raise StatementError(_NOTHING.format(name=path.name))

    currency = _currency_in(" ".join(rows[found[0]])) if found else ""
    raws: list[_Raw] = []
    skipped = 0
    for row in body:
        when = _cell(row, cols.date)
        day = _cell_date(when, day_first)
        got = _csv_row(row, cols)
        if day and got:
            raws.append(_Raw(day, _cell(row, cols.desc), got[0], got[1]))
            money = (_cell(row, i) for i in (cols.amount, cols.debit, cols.credit))
            currency = currency or _currency_in(" ".join(money)) or _cell(row, cols.currency)
        elif day or (got and re.search(r"\d", when)):
            skipped += 1  # a date with no amount, or an amount with a date that isn't one
    if not raws:
        raise StatementError(_NOTHING.format(name=path.name))
    return _statement(raws, skipped, _currency_in(currency), path.name)


# ------------------------------------------------------------------------------ PDF
_PDF_AMOUNT = (
    r"(?<![\w.,])[-+(]?\s?(?:(?:CA|US|C)?\$|[€£])?\s?\d{1,3}(?:,?\d{3})*\.\d{2}\)?-?"
    r"(?:\s?(?:CR|DR)\b)?"
)
# The amount a line ends with, and the running balance after it when the statement prints one.
_PDF_TAIL = re.compile(rf"(?P<a>{_PDF_AMOUNT})(?:\s+(?P<b>{_PDF_AMOUNT}))?\s*$", re.I)
_PDF_MONEY = re.compile(r"((?:CA|US|C)?\$|[€£])\s?\d", re.I)


def _years(text: str, months: set[int]) -> tuple[int, int] | None:
    """The year for a date printed without one ("Nov 03"), as (for October to December, for
    the rest): the year the statement mentions most. They differ only when the statement
    runs over New Year."""
    said = Counter(int(y) for y in _YEAR_SAID.findall(text))
    if not said:
        return None
    year = max(said, key=lambda y: (said[y], y))
    if not (any(m >= 10 for m in months) and any(m <= 3 for m in months)):
        return year, year
    return (year, year + 1) if year + 1 in said and year - 1 not in said else (year - 1, year)


def read_statement_text(text: str, source: str = "") -> Statement:
    """A statement from the text of its PDF: the lines that start with a date and end with an
    amount. Best effort: a PDF keeps no columns, so on a bank statement which way the money
    went is worked out from the running balance when there is one."""
    lines = [" ".join(line.split()) for line in text.splitlines()]
    day_first = _day_first(lines)
    found: list[tuple[tuple[int, int, int], _Raw]] = []
    skipped = 0
    balance: float | None = None
    for line in lines:
        got = _take_date(line, day_first)
        if not got:
            continue
        ymd, end = got
        rest = line[end:].strip()
        if posted := _take_date(rest, day_first):  # a second date: the day it was posted
            rest = rest[posted[1] :].strip()
        tail = _PDF_TAIL.search(rest)
        amount = _amount(tail.group("a")) if tail else None
        desc = rest[: tail.start()].strip(" -") if tail else ""
        if not tail or not amount or not desc:
            skipped += 1
            continue
        value, mark = amount
        raw = _Raw(date.min, desc, value, {"CR": "in", "DR": "out"}.get(mark, ""))
        after = _amount(tail.group("b")) if tail.group("b") else None
        if _BALANCE.search(desc):  # "Opening balance 1,200.00": where the balance starts
            balance = (after or amount)[0]
        elif after:
            if balance is not None and abs(balance - abs(value) - after[0]) < 0.005:
                raw.move = -1
            elif balance is not None and abs(balance + abs(value) - after[0]) < 0.005:
                raw.move = 1
            balance = after[0]
        found.append((ymd, raw))

    years = _years(text, {ymd[1] for ymd, _ in found if not ymd[0]})
    raws: list[_Raw] = []
    for (year, month, day_no), raw in found:
        if not year and years:
            year = years[0] if month >= 10 else years[1]
        when = _day(year, month, day_no) if year else None
        if when is None:
            skipped += 1
            continue
        raw.day = when
        raws.append(raw)
    if not raws:
        raise StatementError(_NOTHING.format(name=source or "that statement"))
    money = _PDF_MONEY.search(text)
    return _statement(raws, skipped, _currency_in(money.group(1)) if money else "", source)


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    locked = False
    try:
        reader = PdfReader(str(path))
        locked = reader.is_encrypted and reader.decrypt("") == 0
        text = "" if locked else "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:
        raise StatementError(
            f"{path.name} doesn't open as a PDF. Download the statement again from your bank."
        ) from None
    if locked:
        raise StatementError(
            f"{path.name} is locked with a password. Download the CSV from your bank instead."
        )
    if len("".join(text.split())) < 20:
        raise StatementError(
            f"{path.name} is a scanned statement, a picture of the page, so there is no text "
            "in it to read. Download the CSV from your bank instead."
        )
    return text


# ------------------------------------------------------------------------------ the reader
_NOTHING = (
    "I couldn't find any transactions in {name}. Download the statement from your bank as a "
    "CSV and give me that."
)


def read_statement(path: Path) -> Statement:
    """The spending and refunds in a statement file (.csv or .pdf) the user downloaded from
    their bank. Raises StatementError, with words for the user, when it can't be read."""
    path = Path(path)
    kind = path.suffix.lower()
    if kind not in (".csv", ".pdf"):
        what = f"a {kind} file" if kind else "a file with no extension"
        raise StatementError(
            f"I can't read {what} as a statement. Download it from your bank as a CSV or a PDF."
        )
    try:
        raw = path.read_bytes()
    except OSError:
        raise StatementError(f"I can't open {path.name}. Check the file is still there.") from None
    if not raw.strip():
        raise StatementError(
            f"{path.name} is empty. Download the statement again from your bank."
        )
    if kind == ".pdf":
        return read_statement_text(_pdf_text(path), path.name)
    return _read_csv(path, raw)
