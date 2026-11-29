"""Penny's longer questions: one merchant over the years, and where the money goes.
* **One merchant, any period.** "How much have I paid Uber since 2021?" Every receipt from that
  merchant, totalled by year, each year against the one before. A year that isn't over is set
  against the same months of the year before, not against a whole year.
* **Top merchants.** "Where does my money go this year?" The same receipts, ranked by merchant.
* **The working.** Every answer says how many mails were read, over which dates, how many of
  them were receipts, and what could not be read, and comes with a spreadsheet of the lines it
  added up. A total nobody can check is not worth much.
The receipts come from wherever Penny read them: the mailbox, a statement file
(:mod:`pyxi.agents.statements`) or the page in their browser (:func:`rows_on_page`). Everything
here is plain arithmetic on :class:`pyxi.agents.penny.Receipt`: no model, nothing to pay for.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pyxi.agents.penny import (
    COUNTS,
    HOW_MANY,
    Receipt,
    money,
    month_range,
    shift,
    signed,
    unique,
)
from pyxi.mailwatch import Fetched, said_day

# How far back "all time" goes, and how many years with no mail at all end the search early.
YEARS_BACK = 10
EMPTY_YEARS = 3
PER_FETCH = 500  # Gmail gives at most this many in one search (connectors/google.py)
TOP = 10

# ------------------------------------------------------------------------------ the period
def span(said: str, now: datetime) -> tuple[datetime | None, datetime, str]:
    """(start, end, how it is said) for "since 2021", "in 2024", "last 2 years", "all time",
    or any month words Penny already knows. A start of None is "as far back as there is"."""
    s = (said or "").strip().lower()
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    upto = shift(first, 1)  # the end of this month: everything so far
    if not s or (re.search(r"\b(all[- ]?time|ever|so far|in total|altogether|overall|lifetime)\b", s) and not re.search(r"\byear\b", s)):
        return None, upto, "so far"
    if m := re.search(r"\b(?:since|from|after|starting(?: in)?)\s+(?:the (?:start|beginning) of\s+)?(20\d\d)\b", s):
        return first.replace(year=int(m.group(1)), month=1), upto, f"since {m.group(1)}"
    if m := re.search(rf"\b(?:last|past|previous) {HOW_MANY} years\b", s):
        n = max(1, int(m.group(1)) if m.group(1).isdigit() else COUNTS[m.group(1)])
        return first.replace(year=first.year - n, month=1), upto, f"since {first.year - n}"
    if m := re.fullmatch(r"(?:in |for |during )?(20\d\d)", s):
        start = first.replace(year=int(m.group(1)), month=1)
        return start, min(shift(start, 12), upto), f"in {m.group(1)}"
    if m := re.search(r"\b(20\d\d)\s*(?:to|-|through|until)\s*(20\d\d)\b", s):
        a, b = sorted((int(m.group(1)), int(m.group(2))))
        start = first.replace(year=a, month=1)
        return start, min(shift(first.replace(year=b, month=1), 12), upto), f"from {a} to {b}"
    start, end = month_range(s, now)
    last = end - timedelta(days=1)
    if (end.year - start.year) * 12 + end.month - start.month == 1:
        label = f"in {start:%B}" + ("" if start.year == now.year else f" {start.year}")
    elif start.month == 1 and (last.month == 12 or end >= upto) and start.year == last.year:
        label = f"in {start.year}"
    else:
        label = f"from {start:%B %Y} to {last:%B %Y}"
    return start, end, label

# ------------------------------------------------------------------------------ the mail
def merchant_query(name: str, start: datetime, end: datetime) -> str:
    """Gmail's search for one merchant's mail between two days: from them or naming them in
    the subject. What is not a receipt is told apart afterwards, from the mail itself."""
    terms = []
    for one in several(name) or [name]:
        words = " ".join(re.findall(r"[\w&'.-]+", one)) or one
        terms += [f'from:"{words}"', f'subject:"{words}"']
    return f"after:{start:%Y/%m/%d} before:{end:%Y/%m/%d} -category:promotions {{{' '.join(terms)}}}"


def several(name: str) -> list[str]:
    """ "Uber and Lyft", "Uber, Lyft or Bolt": each company they named. (Live: "for Uber
    means Uber as well as Lyft".) An "&" is left alone: it is part of a name."""
    parts = [p.strip() for p in re.split(r"\s*,\s*|\s+(?:and|or|plus|as well as)\s+|\s*\+\s*", name or "", flags=re.I)]
    return [p for p in parts if p]

def pieces(start: datetime | None, end: datetime, now: datetime, *, by: str) -> list[tuple[datetime, datetime]]:
    """The stretch cut into years or months, newest first: one search each, so a long stretch
    is not cut off at Gmail's limit for a single search."""
    floor = start or now.replace(year=now.year - YEARS_BACK, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    out: list[tuple[datetime, datetime]] = []
    hi = end
    while hi > floor:
        if by == "year":
            lo = max(floor, hi.replace(month=1, day=1) if (hi.month, hi.day) != (1, 1) else hi.replace(year=hi.year - 1))
        else:
            lo = max(floor, shift(hi.replace(day=1), -1) if hi.day == 1 else hi.replace(day=1))
        out.append((lo, hi))
        hi = lo
    return out

async def fetch(
    google: Any,
    query_for: Any,
    parts: list[tuple[datetime, datetime]],
    *,
    stop_when_empty: bool = False,
    status: Any = None,
) -> Fetched:
    """Every piece's mail as one list. ``cut`` when any piece had more mail than one search
    gives; ``failed`` adds up. With ``stop_when_empty`` (a search with no start), a few empty
    years in a row after some mail was found means there is no more to find."""
    out = Fetched()
    out.gaps = []  # type: ignore[attr-defined]  # the stretches a search was too small for
    seen: set[str] = set()
    empty = 0
    for i, (lo, hi) in enumerate(parts):
        if status is not None:
            await status(lo, hi, i, len(parts))
        got = await google.gmail_fetch(query_for(lo, hi), PER_FETCH)
        if getattr(got, "cut", False):
            out.cut = True
            dates = [m["date"] for m in got if isinstance(m.get("date"), datetime)]
            upto = min(dates).replace(tzinfo=None) if dates else hi
            out.gaps.append((lo, upto))  # type: ignore[attr-defined]
        out.failed += int(getattr(got, "failed", 0) or 0)
        fresh = [m for m in got if str(m.get("id") or id(m)) not in seen]
        seen.update(str(m.get("id") or id(m)) for m in fresh)
        out.extend(fresh)
        empty = 0 if got else empty + 1
        if stop_when_empty and out and empty >= EMPTY_YEARS:
            break
    return out

# ------------------------------------------------------------------------------ the working
@dataclass
class Working:
    """How a total was got, said with it."""

    source: str  # "mail", "file" or "page"
    read: int  # mails (or statement lines, or lines of the page) looked at
    counted: int  # of them, receipts that went into the total
    first: str = ""  # ISO day of the oldest receipt counted
    last: str = ""
    # Stretches with more mail than a search gives: (from, to) is what was NOT read.
    gaps: tuple[tuple[datetime, datetime], ...] = ()
    failed: int = 0  # mails that could not be fetched
    skipped: int = 0  # lines of a statement or a page that looked like charges and weren't read
    name: str = ""  # the file's name, for a statement
    def lines(self, now: datetime) -> list[str]:
        what = {"mail": "emails", "file": "lines", "page": "lines on the page"}[self.source]
        where = f" in {self.name}" if self.name else ""
        out = [f"Read {self.read:,} {what}{where}. {self.counted:,} were charges or refunds I could add up."]
        if self.first and self.last:
            a, b = datetime.fromisoformat(self.first), datetime.fromisoformat(self.last)
            out.append(f"The first is from {said_day(a, now)}, the last from {said_day(b, now)}.")
        left = self.read - self.counted
        if self.source == "mail" and left > 0:
            out.append(
                f"{left:,} were not counted: not a receipt, the same charge mailed twice, or an "
                "amount I couldn't read."
            )
        if self.skipped:
            out.append(f"{self.skipped:,} looked like charges but I couldn't read them, so they are not in the total.")
        if self.gaps:
            where = ", ".join(f"{said_day(a, now)} to {said_day(b, now)}" for a, b in self.gaps[:3])
            more = f" and {len(self.gaps) - 3} more stretches" if len(self.gaps) > 3 else ""
            out.append(f"There was more mail than I could read for {where}{more}, so charges from then are missing.")
        if self.failed:
            out.append(f"{self.failed:,} mail{'s' if self.failed != 1 else ''} couldn't be fetched just now, so something may be missing.")
        if self.source == "mail":
            out.append("I only see what sent a receipt to this mailbox.")
        elif self.source == "page":
            out.append("I only see what is loaded on the page: scroll to the end of the list first if it is long.")
        return out

    def short(self, now: datetime) -> str:
        """One sentence for the notification, which has no room for all of it."""
        bits = [f"From {self.counted:,} {'receipts' if self.source == 'mail' else 'charges'}"]
        if self.first and self.last and self.first != self.last:
            a, b = datetime.fromisoformat(self.first), datetime.fromisoformat(self.last)
            bits.append(f"({said_day(a, now)} to {said_day(b, now)})")
        s = " ".join(bits) + "."
        if self.gaps:
            s += " There was more mail than I could read, so some are missing (the card says which dates)."
        if self.failed or self.skipped:
            s += f" {self.failed + self.skipped:,} couldn't be read, so the total may be short."
        return s

def working(source: str, read: int, rs: list[Receipt], **kw: Any) -> Working:
    days = sorted(r.day for r in rs)
    return Working(source, read, len(rs), days[0] if days else "", days[-1] if days else "", **kw)

# ------------------------------------------------------------------------------ one merchant
def _tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower().replace("&", " and "))

def is_from(r: Receipt, name: str) -> bool:
    """Is this receipt from the merchant they named? Every word they said is in its name:
    "Uber" takes Uber and Uber Eats, "Uber Eats" takes only that."""
    got = _tokens(r.merchant)
    for one in several(name):
        want = _tokens(one)
        if want and (all(w in got for w in want) or "".join(want) in "".join(got)):  # "bestbuy" and "Best Buy"
            return True
    return False

def main_currency(rs: list[Receipt]) -> str:
    by: dict[str, float] = {}
    for r in rs:
        by[r.currency] = by.get(r.currency, 0.0) + r.amount
    return max(by, key=lambda c: abs(by[c])) if by else ""

@dataclass
class Year:
    year: int
    total: float
    count: int
    change: float | None = None  # percent against the year before (or its same months)
    partial: str = ""  # "from March" for the first year, "so far" for the one still running
    against: str = ""  # what the change is measured against, when it isn't the whole year before
    def line(self, currency: str) -> str:
        mark = f" ({self.partial})" if self.partial else ""
        n = f"{self.count:,} receipt{'s' if self.count != 1 else ''}"
        if self.change is None:
            return f"{self.year}{mark}: {signed(self.total, currency)}, {n}"
        vs = f" {self.against}" if self.against else ""
        return f"{self.year}{mark}: {signed(self.total, currency)}, {self.change:+.1f}%{vs}, {n}"

def by_year(rs: list[Receipt], now: datetime) -> list[Year]:
    """One currency's receipts, a row for each year from the first to the last (a year with
    none is a row of zero: a gap is news too). The year still running is measured against the
    same days of the year before; a first year that began late is marked, and the year after
    it is not called a rise over twelve months when it is being set against a few."""
    if not rs:
        return []
    days = [datetime.fromisoformat(r.day) for r in rs]
    first, last_year = min(days), max(d.year for d in days)
    rows: list[Year] = []
    for y in range(first.year, last_year + 1):
        mine = [r for r, d in zip(rs, days, strict=True) if d.year == y]
        rows.append(Year(y, sum(r.amount for r in mine), len(mine)))
    if first.month > 1:
        rows[0].partial = f"from {first:%B}"
    for prev, row in itertools.pairwise(rows):
        base, against = prev.total, ""
        if row.year == now.year:
            row.partial = "so far"
            cutoff = (now.month, now.day)
            base = sum(
                r.amount
                for r, d in zip(rs, days, strict=True)
                if d.year == prev.year and (d.month, d.day) <= cutoff
            )
            against = f"against the same months of {prev.year}"
        elif prev.partial:
            against = f"against {prev.year}, which began in {first:%B}"
        if base > 0:
            row.change, row.against = (row.total - base) / base * 100, against
    if rows[-1].year == now.year and "so far" not in rows[-1].partial:
        rows[-1].partial = f"{rows[-1].partial}, so far".lstrip(", ")
    return rows

def history_report(name: str, rs: list[Receipt], said: str, w: Working, now: datetime) -> dict[str, Any]:
    """The card for one merchant: the total, a line for each year, and the working."""
    shown = rs[0].merchant if rs and len({r.merchant for r in rs}) == 1 else name.strip().title() if name.islower() else name.strip()
    if not rs:
        body = f"I didn't find any charges from {shown} {said}. " + " ".join(w.lines(now)[2:] if w.read else w.lines(now)[-1:])
        return {"title": f"No {shown} charges found", "body": body.strip(), "changes": [], "card": None, "summary": f"No charges from {shown} found {said}. {body}"}
    cur = main_currency(rs)
    main = [r for r in rs if r.currency == cur]
    total = sum(r.amount for r in main)
    years = by_year(main, now)
    title = f"{shown}: {signed(total, cur)} {said}"
    bits = [w.short(now)]
    if len(years) > 1:
        top = max(years, key=lambda y: y.total)
        bits.append(f"The most was in {top.year} ({money(top.total, cur)}).")
    names = sorted({r.merchant for r in main})
    if len(names) > 1:  # "Uber" took Uber Eats along: say so, with what each came to
        each = ", ".join(f"{n} {money(sum(r.amount for r in main if r.merchant == n), cur)}" for n in names)
        bits.append(f"That counts {each}.")
    back = -sum(r.amount for r in main if r.amount < 0)
    if back > 0:
        bits.append(f"{money(back, cur)} of refunds are taken off.")
    others: dict[str, float] = {}
    for r in rs:
        if r.currency != cur:
            others[r.currency] = others.get(r.currency, 0.0) + r.amount
    if others:
        bits.append("Not in that total: " + " and ".join(money(v, c) for c, v in others.items()) + " in other currencies.")
    lines = [y.line(cur) for y in years]
    card = {
        "title": title,
        "sections": [
            {"heading": "By year", "lines": lines},
            {"heading": "How I got this", "lines": w.lines(now)},
        ],
    }
    return {"title": title, "body": " ".join(bits), "changes": lines, "card": card, "summary": f"{title}. " + " ".join(bits) + " " + "; ".join(lines) + "."}

# ------------------------------------------------------------------------------ top merchants
def top_report(rs: list[Receipt], said: str, w: Working, now: datetime) -> dict[str, Any]:
    """Where the money went: the merchants it went to, the most first."""
    spent = [r for r in rs if r.category != "Refunds" or r.amount < 0]
    if not spent:
        body = f"I didn't find any charges {said}. " + " ".join(w.lines(now)[-2:])
        return {"title": "No spending found", "body": body, "changes": [], "card": None, "summary": body}
    cur = main_currency(spent)
    main = [r for r in spent if r.currency == cur]
    total = sum(r.amount for r in main)
    by: dict[str, list[Receipt]] = {}
    for r in main:
        by.setdefault(r.merchant, []).append(r)
    order = sorted(by, key=lambda m: -sum(r.amount for r in by[m]))
    order = [m for m in order if sum(r.amount for r in by[m]) > 0]

    def line(i: int, m: str) -> str:
        amount, n = sum(r.amount for r in by[m]), len(by[m])
        share = f", {amount / total * 100:.0f}% of the total" if total > 0 else ""
        return f"{i}. {m}: {money(amount, cur)}{share}, {n:,} charge{'s' if n != 1 else ''}"
    lines = [line(i, m) for i, m in enumerate(order[:TOP], start=1)]
    rest = order[TOP:]
    if rest:
        lines.append(f"{len(rest):,} others: {money(sum(sum(r.amount for r in by[m]) for m in rest), cur)}")
    title = f"{money(total, cur)} spent {said}"
    lead = order[:3]
    bits = ["Most to " + ", ".join(f"{m} ({money(sum(r.amount for r in by[m]), cur)})" for m in lead) + ".", w.short(now)]
    others: dict[str, float] = {}
    for r in spent:
        if r.currency != cur:
            others[r.currency] = others.get(r.currency, 0.0) + r.amount
    if others:
        bits.append("Not in that total: " + " and ".join(money(v, c) for c, v in others.items()) + " in other currencies.")
    card = {
        "title": title,
        "sections": [
            {"heading": "Where it went", "lines": lines},
            {"heading": "How I got this", "lines": w.lines(now)},
        ],
    }
    return {"title": title, "body": " ".join(bits), "changes": lines, "card": card, "summary": f"{title}. " + " ".join(bits) + " " + "; ".join(lines) + "."}

# ------------------------------------------------------------------------------ the spreadsheet
def write_lines(rs: list[Receipt], folder: Path, name: str) -> Path:
    """Every line that was added up, in a workbook: the receipts, and a total for each year
    worked out by the spreadsheet itself, so the card's numbers can be checked against it."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Charges"
    ws.append(["Date", "Year", "Merchant", "Category", "Amount", "Currency", "From"])
    for r in rs:
        d = datetime.fromisoformat(r.day)
        ws.append([d, d.year, r.merchant, r.category, r.amount, r.currency, r.subject])
    n = len(rs) + 1
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in ws.iter_rows(min_row=2, max_row=n):
        row[0].number_format = "yyyy-mm-dd"
        row[4].number_format = "#,##0.00"
    for i, width in enumerate([12, 8, 26, 20, 12, 10, 50], start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "A2"
    ys = wb.create_sheet("By year")
    ys.append(["Year", "Currency", "Total", "Charges"])
    pairs = sorted({(datetime.fromisoformat(r.day).year, r.currency) for r in rs})
    for i, (y, c) in enumerate(pairs, start=2):
        ys.append([y, c, f"=SUMIFS(Charges!E2:E{n},Charges!B2:B{n},A{i},Charges!F2:F{n},B{i})", f"=COUNTIFS(Charges!B2:B{n},A{i},Charges!F2:F{n},B{i})"])
        ys[f"C{i}"].number_format = "#,##0.00"
    for cell in ys[1]:
        cell.font = Font(bold=True)
    ys.column_dimensions["C"].width = 14
    folder.mkdir(parents=True, exist_ok=True)
    safe = " ".join(re.sub(r'[\\/:*?"<>|]+', " ", name).split())[:80] or "Charges"
    path = unique(folder, f"{safe}.xlsx")
    wb.save(path)
    return path

# ------------------------------------------------------------------------------ the page
_PAGE_DATE = re.compile(
    r"\b(?:(?P<iso>20\d\d-\d{1,2}-\d{1,2})|"
    r"(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(?P<d1>\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(?P<y1>20\d\d))?|"
    r"(?P<d2>\d{1,2})(?:st|nd|rd|th)?\s+(?P<mon2>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?(?:,?\s+(?P<y2>20\d\d))?)\b",
    re.I,
)
_MONTH_NO = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_CANCELLED = re.compile(r"\b(cancel+ed|cancel+ation|declined|failed|unfulfilled|not charged)\b", re.I)
_NOT_A_TOTAL = re.compile(r"\b(save|saved|off|discount|credit|balance|points|was|limit|free over|minimum)\b", re.I)

def _page_date(line: str, now: datetime) -> datetime | None:
    m = _PAGE_DATE.search(line)
    if not m:
        return None
    try:
        if m.group("iso"):
            return datetime.fromisoformat("-".join(f"{int(x):02d}" for x in m.group("iso").split("-")))
        mon = _MONTH_NO[(m.group("mon") or m.group("mon2")).lower()[:3]]
        day = int(m.group("d1") or m.group("d2"))
        year = m.group("y1") or m.group("y2")
        if year:
            return datetime(int(year), mon, day)
        guess = datetime(now.year, mon, day)  # no year on the page: the latest such day so far
        return guess if guess <= now + timedelta(days=1) else datetime(now.year - 1, mon, day)
    except (ValueError, KeyError):
        return None

def rows_on_page(text: str, merchant: str, now: datetime) -> tuple[list[Receipt], int, int]:
    """Charges listed on a web page they have open (their trips, their orders): each entry is
    a date and, within a few lines of it, an amount. Returns (rows, lines read, entries with a
    date and no amount to read).
    A page is not a receipt, so this is kept narrow: an entry needs its own date, the amount
    taken is the first one after the date that isn't a saving or a balance, and an entry that
    says it was cancelled is left out."""
    from pyxi.mailwatch import MONEY, money_of

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    marks = [(i, d) for i, ln in enumerate(lines) if (d := _page_date(ln, now)) is not None]
    rows: list[Receipt] = []
    unread = 0
    for k, (i, day) in enumerate(marks):
        stop = marks[k + 1][0] if k + 1 < len(marks) else min(len(lines), i + 8)
        block = lines[i:stop][:8]
        if any(_CANCELLED.search(ln) for ln in block):
            continue
        got = None
        for ln in block:
            m = MONEY.search(ln)
            if m and not _NOT_A_TOTAL.search(ln):
                got = money_of(m)
                break
        if not got or got[0] <= 0:
            unread += 1
            continue
        what = next((ln for ln in block if not _PAGE_DATE.search(ln) and not MONEY.search(ln)), "")
        rows.append(Receipt(day.date().isoformat(), merchant, got[0], got[1], "Other", what[:120]))
    rows.sort(key=lambda r: r.day)
    return rows, len(lines), unread
