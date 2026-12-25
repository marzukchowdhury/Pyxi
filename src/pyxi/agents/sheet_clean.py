"""Cleaning a messy table: every row by the same rules, worked out here and not by the model.

Live, 24 December: "fix the dates, remove repeats and blank rows, make names consistent" on an
export of 65 orders. The model sees the first and last rows of a long sheet, so it wrote the
dates of the rows it could see by hand, one row out after its own deletions: order A-1023 was
gone, a date stood alone on a blank row, and the middle of the sheet still had three ways of
writing a date. A person would never know. So:

* **Dates** written as text become real dates. Day or month first is settled by the column
  itself (a 24 can only be a day; else the order that keeps the rows in sequence), and when
  nothing settles it the ones that could be either are left alone and counted.
* **Amounts** written as text ("$1,200.00", "120 ") become numbers, and keep their sign.
* **Names** that differ only by capitals, spaces or a full stop become one: the way they are
  mostly written. Names that merely look alike are never merged, only pointed out.
* **Rows** go only when they are blank, or the same in every cell as one before them. Every row
  that goes is accounted for in what is said.

Formulas are never touched.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from itertools import pairwise
from typing import Any

MOST = 0.7  # of a column's filled cells: what it takes to be a column of dates or of amounts
ALIKE = 0.88

_MONTHS = {m: i for i, names in enumerate(("jan january", "feb february", "mar march", "apr april", "may", "jun june", "jul july", "aug august", "sep sept september", "oct october", "nov november", "dec december"), 1) for m in names.split()}
_ISO = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?Z?)?")
_NUMERIC = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})")
_DAY_NAME = r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?"
_WORDY = re.compile(rf"(?i){_DAY_NAME}([a-z]{{3,9}})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}}|\d{{2}})")
_WORDY2 = re.compile(rf"(?i){_DAY_NAME}(\d{{1,2}})(?:st|nd|rd|th)?[\s-]+([a-z]{{3,9}})\.?,?[\s-]+(\d{{4}}|\d{{2}})")
_AMOUNT = re.compile(r"(\()?\s*(-)?\s*([$€£¥]|CA\$|US\$|AU\$)?\s*(-)?\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(%)?\s*(\))?")


def _formula(v: Any) -> bool:
    return isinstance(v, str) and v.startswith("=")


def tidy_text(v: Any) -> Any:
    return " ".join(v.replace("\u00a0", " ").split()) if isinstance(v, str) and not _formula(v) else v


def _year(y: int) -> int:
    return y if y > 99 else 2000 + y if y < 70 else 1900 + y


def _date(y: int, m: int, d: int) -> date | None:
    try:
        return date(_year(y), m, d)
    except ValueError:
        return None


def one_date(text: str) -> date | tuple[int, int, int] | None:
    """A date, or (first, second, year) for "03/04/2026", which could be either way round."""
    t = text.strip()
    if m := _ISO.fullmatch(t):
        return _date(int(m[1]), int(m[2]), int(m[3]))
    if (m := _WORDY.fullmatch(t)) and (mon := _MONTHS.get(m[1].lower())):
        return _date(int(m[3]), mon, int(m[2]))
    if (m := _WORDY2.fullmatch(t)) and (mon := _MONTHS.get(m[2].lower())):
        return _date(int(m[3]), mon, int(m[1]))
    if m := _NUMERIC.fullmatch(t):
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        if a == b:
            return _date(y, a, b)
        return (a, b, y) if (a <= 12 or b <= 12) and max(a, b) <= 31 and min(a, b) >= 1 else None
    return None


def _day_first(found: list[Any]) -> bool | None:
    """Which way round this column writes its dates: by one that can only be read one way, else
    by the order that keeps the rows in sequence. None: nothing says."""
    slashed = [f for f in found if isinstance(f, tuple)]
    day = sum(a > 12 for a, _, _ in slashed)
    month = sum(b > 12 for _, b, _ in slashed)
    if day or month:
        return None if day and month else bool(day)

    def steps_back(first_is_day: bool) -> int:
        seq = [(_date(f[2], f[1], f[0]) if first_is_day else _date(f[2], f[0], f[1])) if isinstance(f, tuple) else f for f in found]
        seq = [s for s in seq if s]
        return min(sum(b < a for a, b in pairwise(seq)), sum(b > a for a, b in pairwise(seq)))

    if len(found) >= 4 and slashed:
        d, m = steps_back(True), steps_back(False)
        if min(d, m) <= len(found) * 0.1 and max(d, m) >= min(d, m) + 2:
            return d < m
    return None


def one_amount(text: str) -> tuple[float | int, str] | None:
    """(the number, its sign: "$", "%", or "")."""
    m = _AMOUNT.fullmatch(text.strip())
    if not m or bool(m[1]) != bool(m[8]):
        return None
    if len(m[5]) > 1 and m[5].startswith("0"):  # 00142: a code, not an amount
        return None
    n = float(m[5].replace(",", "") + (m[6] or ""))
    n = -n if m[1] or m[2] or m[4] else n
    if m[7]:
        return n / 100, "%"
    return (int(n) if not m[6] else n), m[3] or ""


def _best_spelling(forms: Counter[str]) -> str:
    """"HARBOUR CAFE", "harbour cafe", "Harbour Cafe": the one with capitals where a person
    puts them, the most used of those; else the most used one, capitalised."""
    mixed = Counter({f: n for f, n in forms.items() if f != f.upper() and f != f.lower()})
    if mixed:
        return max(mixed, key=lambda f: (mixed[f], sum(c.isupper() for c in f)))
    most = max(forms, key=lambda f: (forms[f], f == f.upper()))
    if most == most.upper() and sum(c.isalpha() for c in most) <= 4:
        return most  # USA, HR, Q1
    return " ".join(w[:1].upper() + w[1:].lower() for w in most.split())


_CODE = re.compile(r"(?=.*\d)[\w./#-]+|\S+@\S+|https?://\S+|www\.\S+")


@dataclass
class Cleaned:
    rows: list[list[Any]]  # as given, with the cleaned values, before any row goes
    gone: list[int] = field(default_factory=list)  # which of them go (0-based)
    blank: int = 0
    repeats: int = 0
    dates: int = 0
    amounts: int = 0
    names: int = 0
    formats: dict[int, str] = field(default_factory=dict)  # column -> number format
    notes: list[str] = field(default_factory=list)

    @property
    def kept(self) -> int:
        return len(self.rows) - len(self.gone)

    def said(self, where: str) -> str:
        parts = []
        if self.blank:
            parts.append(f"{self.blank} blank row{'' if self.blank == 1 else 's'} removed")
        if self.repeats:
            parts.append(f"{self.repeats} repeated row{'' if self.repeats == 1 else 's'} removed")
        if self.dates:
            parts.append(f"{self.dates} date{'' if self.dates == 1 else 's'} made real dates")
        if self.amounts:
            parts.append(f"{self.amounts} amount{'' if self.amounts == 1 else 's'} made numbers")
        if self.names:
            parts.append(f"{self.names} name{'' if self.names == 1 else 's'} spelled one way")
        done = ", ".join(parts) or "it was clean already"
        return f"Cleaned {where}: {done}. {self.kept} rows kept" + "".join(f". {n}" for n in self.notes)


def one_way(header: list[Any]) -> list[Any]:
    """"Name", "email", "CITY", "signed up": headings each written another way, made alike, with
    one capital at the start. Headings already alike (all small, all capitals) and short capitals
    (ID, VAT, SKU) are how their owner writes them. Live, 25 December, on a tidied export."""
    names = [h for h in header if isinstance(h, str) and any(ch.isalpha() for ch in h) and not _formula(h)]
    long = [h for h in names if not h.isupper() or (sum(ch.isalpha() for ch in h) > 3 and h not in ("IBAN", "ISBN", "UUID", "GTIN", "HTTP"))]

    def kind(h: str) -> str:
        return "small" if h == h.lower() else "capitals" if h == h.upper() else "written"

    if len({kind(h) for h in long}) < 2 or any("_" in h for h in names):
        return list(header)

    def made(h: Any) -> Any:
        if h not in long:
            return h
        words = [w if w.isupper() and len(w) <= 3 and kind(h) != "capitals" else w.lower() if kind(h) == "capitals" else w for w in h.split()]
        text = " ".join(words)
        return text[:1].upper() + text[1:]

    return [made(h) if isinstance(h, str) else h for h in header]


def clean(header: list[Any], rows: list[list[Any]], *, dates: str = "", keep_repeats: bool = False) -> Cleaned:
    """``dates``: "day first" or "month first", when they said which."""
    width = max([len(header), *(len(r) for r in rows)], default=0)
    grid = [[tidy_text(r[c]) if c < len(r) else None for c in range(width)] for r in rows]
    out = Cleaned(grid)
    head = [str(tidy_text(h) or "") for h in header] + [""] * (width - len(header))
    for c in range(width):
        filled = [(i, v) for i, row in enumerate(grid) if (v := row[c]) not in (None, "") and not _formula(v)]
        if not filled:
            continue
        words = [(i, v) for i, v in filled if isinstance(v, str)]
        if words and _make_dates(out, grid, c, filled, words, head[c], dates):
            continue
        if words and _make_amounts(out, grid, c, filled, words):
            continue
        _make_names(out, grid, c, words, head[c])
        _one_address(out, grid, c, words)
    seen: dict[tuple[Any, ...], int] = {}
    for i, row in enumerate(grid):
        if all(v in (None, "") for v in row):
            out.gone.append(i)
            out.blank += 1
            continue
        if any(_formula(v) for v in row):
            continue  # what a formula comes to isn't known here: never called a repeat
        key = tuple(v.casefold() if isinstance(v, str) else v for v in row)
        if key in seen and not keep_repeats:
            out.gone.append(i)
            out.repeats += 1
        seen.setdefault(key, i)
    _nearly_the_same(out, grid, head)
    return out


def _one_address(out: Cleaned, grid: list[list[Any]], c: int, words: list[tuple[int, str]]) -> None:
    """MAYA@example.com beside maya@example.com: one address, written small as addresses are. Before
    the repeats are looked for, so that the same person twice is seen."""
    mails = {i: v for i, v in words if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", v)}
    forms: dict[str, set[str]] = {}
    for v in mails.values():
        forms.setdefault(v.casefold(), set()).add(v)
    for i, v in mails.items():
        if len(forms[v.casefold()]) > 1 and v != v.lower():
            grid[i][c] = v.lower()
            out.names += 1


def _nearly_the_same(out: Cleaned, grid: list[list[Any]], head: list[str]) -> None:
    """Two rows alike in all but one cell: a slip or two real rows, theirs to say. Live, 25 December:
    one customer on two rows, with two dates, and not a word about it. More than three such pairs is
    how the table is (one customer, many orders), and nothing is said."""
    rows = [(i, [v.casefold() if isinstance(v, str) else v for v in r]) for i, r in enumerate(grid) if i not in set(out.gone)]
    if not rows or len(head) < 4 or len(rows) > 2000:
        return
    pairs: list[tuple[int, int, int]] = []
    for c in range(len(head)):
        seen: dict[tuple[Any, ...], int] = {}
        for i, r in rows:
            rest = tuple(r[:c] + r[c + 1 :])
            if sum(v not in (None, "") for v in rest) < 3 or any(_formula(v) for v in r) or r[c] in (None, ""):
                continue
            if rest in seen and grid[seen[rest]][c] not in (None, ""):
                pairs.append((seen[rest], i, c))
            seen.setdefault(rest, i)
    if 0 < len(pairs) <= 3:
        for a, b, c in pairs[:2]:
            who = next((str(v) for v in grid[a] if isinstance(v, str) and v), "One")
            say = lambda v: f"{v.day} {v:%B %Y}" if isinstance(v, (date, datetime)) else str(v)  # noqa: E731
            out.notes.append(f"{who} is on two rows that differ only in {head[c] or 'one column'} ({say(grid[a][c])} and {say(grid[b][c])}): I kept both")


def _make_dates(out: Cleaned, grid: list[list[Any]], c: int, filled: list[tuple[int, Any]], words: list[tuple[int, str]], name: str, dates: str) -> bool:
    found = {i: v.date() if isinstance(v, datetime) else v if isinstance(v, date) else one_date(v) if isinstance(v, str) else None for i, v in filled}
    good = {i: f for i, f in found.items() if f is not None}
    if len(good) < MOST * len(filled):
        return False
    # The column's own evidence first, over what was said: the one who says it (the model) has
    # seen a few rows. Live, 24 December: "month first" turned 10 September into 9 October.
    first = _day_first([good[i] for i in sorted(good)])
    told = first is None and dates.startswith(("day", "month"))  # the column doesn't settle it
    if told:
        first = dates.startswith("day")
    either, wrong, read_so = 0, 0, 0
    for i, _ in words:
        f = found[i]
        if isinstance(f, tuple):
            a, b, y = f
            if a > 12 or b > 12:  # only one way to read this one
                f = _date(y, b, a) if a > 12 else _date(y, a, b)
            elif first is None:
                either += 1
                continue
            else:
                f = _date(y, b, a) if first else _date(y, a, b)
                read_so += told
        if f is None:
            wrong += 1
            continue
        grid[i][c] = datetime(f.year, f.month, f.day)
        out.dates += 1
    out.formats[c] = "yyyy-mm-dd"
    what = name or "the dates"
    if read_so:
        # Live, 25 December: 3/4/2026 was 4 March in one try and 3 April in the next, unsaid.
        out.notes.insert(0, f"{read_so} in {what} could be day or month first: I read {'it' if read_so == 1 else 'them'} as {'day' if first else 'month'} first, so tell me if that's the wrong way round")
    if either:
        out.notes.append(f"{either} in {what} could be day or month first, so they are left as they were: say which and I'll finish them")
    if wrong:
        out.notes.append(f"{wrong} in {what} isn't a date I can read, left as it was" if wrong == 1 else f"{wrong} in {what} aren't dates I can read, left as they were")
    return True


def _make_amounts(out: Cleaned, grid: list[list[Any]], c: int, filled: list[tuple[int, Any]], words: list[tuple[int, str]]) -> bool:
    read = {i: one_amount(v) for i, v in words}
    numbers = sum(isinstance(v, (int, float)) and not isinstance(v, bool) for _, v in filled)
    good = {i: r for i, r in read.items() if r is not None}
    if not good or len(good) + numbers < MOST * len(filled):
        return False
    signs = Counter(sign for _, sign in good.values() if sign)
    if len(signs) > 1:  # dollars beside euros: a number alone would lose which is which
        return False
    for i, (n, _) in good.items():
        grid[i][c] = n
        out.amounts += 1
    sign = next(iter(signs), "")
    if sign == "%":
        out.formats[c] = "0.0%" if any(isinstance(grid[i][c], float) and round(grid[i][c] * 100, 6) % 1 for i in good) else "0%"
    elif sign:
        out.formats[c] = f'"{sign}"#,##0.00' if len(sign) > 1 else f"{sign}#,##0.00"
    elif any(isinstance(grid[i][c], float) for i in good):
        out.formats[c] = "#,##0.00"
    return True


def _make_names(out: Cleaned, grid: list[list[Any]], c: int, words: list[tuple[int, str]], name: str) -> None:
    groups: dict[str, Counter[str]] = {}
    for _, v in words:
        if len(v) <= 60 and not _CODE.fullmatch(v):
            groups.setdefault(v.casefold().rstrip("."), Counter())[v] += 1
    best = {k: _best_spelling(forms) for k, forms in groups.items() if len(forms) > 1}
    # "LENA PARK" alone in a column of "Omar Reyes" and "Tom Avery": written as the others are. Two
    # words at least in capitals, so that IBM and USA stay.
    each = [best.get(k) or next(iter(forms)) for k, forms in groups.items()]
    like_names = sum(all(w[:1].isupper() and w[1:] == w[1:].lower() for w in f.split()) for f in each)
    if like_names >= 2 and like_names >= MOST * (len(each) - 1):  # of the others
        for k, forms in groups.items():
            f = next(iter(forms))
            if len(forms) == 1 and re.fullmatch(r"[^\W\d_]+(?:[ '.-]+[^\W\d_]+)*", f) and ((f == f.upper() and len(f.split()) >= 2) or (f == f.lower() and len(f) > 4)):
                best[k] = re.sub(r"[^\W\d_]+", lambda m: m[0][:1].upper() + m[0][1:].lower(), f)
    for i, v in words:
        to = best.get(v.casefold().rstrip("."))
        if to is not None and to != v:
            grid[i][c] = to
            out.names += 1
    # "Harbor Cafe" beside "Harbour Cafe" may be a slip or two customers: theirs to say.
    if 2 <= len(groups) <= 200 and len(words) >= 1.5 * len(groups):
        keys = sorted(groups)
        for n, a in enumerate(keys):
            for b in keys[n + 1 :]:
                if len(a) > 5 and not re.search(r"\d", a + b) and difflib.SequenceMatcher(a=a, b=b, autojunk=False).ratio() >= ALIKE:
                    x, y = (best.get(k) or next(iter(groups[k])) for k in (a, b))
                    out.notes.append(f"'{x}' and '{y}' in {name or 'one column'} look like the same one: I left both")
                    if len(out.notes) >= 4:
                        return


# ------------------------------------------------------------------------------ SUMIFS over sums
_IFS = re.compile(r"(?i)\b(SUMIFS|SUMIF)\s*\(")
_AREA = re.compile(r"(?:(?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?|(?:(?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?\$?[A-Z]{1,3}:\$?[A-Z]{1,3}")


def _arguments(text: str, start: int) -> tuple[list[str], int] | None:
    """The arguments of the call whose bracket opens at ``start``, and where it closes."""
    depth, quote, begin, out = 0, "", start + 1, []
    for i in range(start, len(text)):
        ch = text[i]
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return [*out, text[begin:i].strip()], i
        elif ch == "," and depth == 1:
            out.append(text[begin:i].strip())
            begin = i + 1
    return None


def sound_edit(value: Any) -> Any:
    """An edit with every formula in it made sound."""
    if isinstance(value, dict):
        return {k: sound_edit(v) for k, v in value.items()}
    if isinstance(value, list):
        return [sound_edit(v) for v in value]
    return sound(value) if isinstance(value, str) else value


def sound(formula: str) -> str:
    """SUMIFS takes ranges, never a sum of them: =SUMIFS(F2:F9*G2:G9, D2:D9, "West") is refused
    by Excel and shows #VALUE! elsewhere. The same thing said with SUMPRODUCT works, so it is
    written that way. Live, 24 December: three totals of a summary came to #VALUE!."""
    if not _formula(formula):
        return formula
    pos = 0
    while m := _IFS.search(formula, pos):
        pos = m.end()
        got = _arguments(formula, m.end() - 1)
        if got is None:
            return formula
        args, end = got
        if m[1].upper() == "SUMIF":
            if len(args) != 3:
                continue
            args = [args[2], args[0], args[1]]
        over, pairs = args[0], args[1:]
        if len(args) < 3 or len(args) % 2 == 0 or (_AREA.fullmatch(over) and all(_AREA.fullmatch(a) for a in pairs[::2])):
            continue
        tests = []
        for area, want in zip(pairs[::2], pairs[1::2], strict=True):
            if s := re.fullmatch(r'"(<=|>=|<>|=|<|>)?((?:[^"]|"")*)"', want):
                if any(ch in s[2] for ch in "*?~"):
                    break
                value = s[2] if re.fullmatch(r"-?\d+(?:\.\d+)?", s[2]) else f'"{s[2]}"'
                tests.append(f"({area}{s[1] or '='}{value})")
            elif _AREA.fullmatch(want) and ":" not in want:
                tests.append(f"({area}={want})")
            else:
                break
        else:
            made = f"SUMPRODUCT({'*'.join(tests)}*({over}))"
            formula = formula[: m.start()] + made + formula[end + 1 :]
            pos = m.start() + len(made)
    return formula
