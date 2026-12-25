"""What a table of rows comes to: worked out here, so slides made from a spreadsheet say something.

Live, 24 December: "make slides for my monthly update" from 60 orders gave "unit prices total
$18,570" (a sum of prices, which means nothing), "the counts show where the work sits" and no
chart, because the amounts were text and nothing in the file said what a region came to. The rows
are cleaned first (sheet_clean.py), an amount is a quantity times its price, and each way of
splitting the rows becomes a small table a slide can chart.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

_QTY = re.compile(r"(?i)\b(?:qty|quantity|units?(?! ?(?:price|cost))|hours?|hrs|nights|seats)\b")
_EACH = re.compile(r"(?i)\b(?:(?:unit|item|hourly|day) ?(?:price|cost|rate)|price(?: each)?|rate|each)\b")
_WHOLE = re.compile(r"(?i)\b(?:amount|total|sales|revenue|spend|spent|cost|value|paid|income|expenses?|fees?|balance)\b")
_NOT_ADDED = re.compile(r"(?i)\b(?:id|no|number|code|year|month|phone|zip|age|rating|score|percent|rate|price|ratio|average|margin)\b|%|#")
_SETTLED = re.compile(r"(?i)^(?:paid|won|closed|complete[d]?|done|delivered|settled)$")
MOST = 12


def not_added(name: str) -> bool:
    """A column whose figures are never added up: prices, rates, ids, years."""
    return bool(_NOT_ADDED.search(name)) and not re.search(r"(?i)\btotal\b", name)


def cleaned(header: list[Any], rows: list[list[Any]]) -> tuple[list[list[Any]], str]:
    """The rows with real dates and numbers and one spelling for a name, and what was left out."""
    from pyxi.agents.sheet_clean import clean

    got = clean(header, rows)
    gone = set(got.gone)
    said = []
    if got.repeats:
        said.append(f"{got.repeats} exact repeat{'s' if got.repeats != 1 else ''} left out")
    return [r for i, r in enumerate(got.rows) if i not in gone], ", ".join(said)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def split(header: list[str], rows: list[list[Any]]) -> list[tuple[str, list[str], list[list[Any]]]]:
    """(a name, its headings, its rows) for each way of splitting these rows that says something."""
    if len(rows) < 6:
        return []
    column = lambda c: [r[c] for r in rows if c < len(r) and r[c] not in (None, "")]  # noqa: E731
    figures = [c for c in range(len(header)) if len(column(c)) >= 0.7 * len(rows) and all(_is_number(v) for v in column(c))]
    qty = next((c for c in figures if _QTY.search(header[c]) and not _EACH.search(header[c])), None)
    each = next((c for c in figures if _EACH.search(header[c]) and c != qty), None)
    whole = next((c for c in figures if _WHOLE.search(header[c]) and c not in (qty, each) and not not_added(header[c])), None)
    if whole is not None:
        worth, called = (lambda r: r[whole] if _is_number(r[whole]) else 0), header[whole]
    elif qty is not None and each is not None:
        worth, called = (lambda r: (r[qty] or 0) * (r[each] or 0) if _is_number(r[qty]) and _is_number(r[each]) else 0), "Amount"
    elif qty is not None:
        worth, called = (lambda r: r[qty] if _is_number(r[qty]) else 0), header[qty]
    else:
        worth, called = None, ""
    groups: list[tuple[int, str]] = []
    for c in range(len(header)):
        seen = column(c)
        if len(seen) < 0.7 * len(rows) or c in figures:
            continue
        if all(isinstance(v, (date, datetime)) for v in seen):
            if len({(v.year, v.month) for v in seen}) > 1:
                groups.append((c, "month"))
        elif all(isinstance(v, str) for v in seen) and 2 <= len({v.casefold() for v in seen}) <= min(MOST, len(rows) // 2):
            groups.append((c, ""))
    settled = None  # "Paid" among "Unpaid" and "Refunded": what came in, beside what was ordered
    for c, every in groups:
        if not every and (word := next((v for v in column(c) if _SETTLED.match(v)), None)):
            settled = (c, word)
            break
    out = []
    for c, every in groups[:6]:
        by: dict[Any, list[list[Any]]] = {}
        for r in rows:
            if c < len(r) and (v := r[c]) not in (None, ""):
                by.setdefault((v.year, v.month) if every else v, []).append(r)
        extra = settled if settled and settled[0] != c and worth else None
        head = ["Month" if every else header[c], "Count", *([called] if worth else []), *([f"{extra[1]} only"] if extra else [])]
        table = []
        for name, rs in by.items():
            line = [f"{date(*name, 1):%b %Y}" if every else name, len(rs)]
            if worth:
                line.append(round(float(sum(worth(r) for r in rs)), 2))
            if extra:
                line.append(round(float(sum(worth(r) for r in rs if str(r[extra[0]]).casefold() == extra[1].casefold())), 2))
            table.append((name, line))
        table.sort(key=lambda t: t[0] if every else (-t[1][2 if worth else 1], str(t[0])))
        out.append((f"{called or 'Rows'} by {head[0].lower()}", head, [line for _, line in table]))
    return out
