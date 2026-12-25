"""What a cell's formula comes to, worked out here, for the everyday formulas a sheet is made of.

openpyxl keeps a formula as text and never its result, and a workbook Ledger has just saved has
no stored results at all. So a question about a column Ledger added a minute ago ("what's the
total revenue?"), or an edit that needs the values (a sort, a pivot, removing duplicates), had
nothing to go on unless LibreOffice was installed. This works the common cases out in code:

* arithmetic on cells and numbers: ``+ - * / ^``, brackets, a trailing ``%``, a leading minus;
* ``SUM``, ``AVERAGE``, ``MIN``, ``MAX``, ``COUNT``, ``COUNTA`` over cells and ranges;
* ``ROUND``, ``ROUNDUP``, ``ROUNDDOWN``, ``ABS``, ``INT``;
* ``IF`` with a comparison, ``IFERROR``, ``AND``, ``OR``, ``NOT``;
* ``SUMIF``, ``COUNTIF`` and ``AVERAGEIF`` with one plain condition;
* text joined with ``&``, and references to other sheets.

Excel's own rules where they differ from arithmetic: a number typed as text counts in ``A1*2``
and is skipped by ``SUM(A:A)``; an empty cell is 0 in arithmetic; dividing by zero is an error.

Anything else (a lookup, a date function, an array formula, a name) is :class:`Unknown`: the
caller says it could not be worked out. It never guesses, because a wrong total that looks
right is worse than no total.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from datetime import date, datetime, time
from typing import Any

DEPTH = 60  # a chain of formulas this long is a loop, or not worth following


class Unknown(Exception):
    """A formula this module doesn't work out."""


class CellError(Exception):
    """An error a formula really comes to (#DIV/0!, #VALUE!): passed up like Excel does."""


_TOKEN = re.compile(
    r"""\s*(?:
      (?P<num>\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+)
    | (?P<str>"(?:[^"]|"")*")
    | (?P<ref>(?:(?:'(?:[^']|'')+'|[A-Za-z0-9_.]+)!)?\$?[A-Za-z]{1,3}\$?\d{1,7}(?::\$?[A-Za-z]{1,3}\$?\d{1,7})?)
    | (?P<cols>(?:(?:'(?:[^']|'')+'|[A-Za-z0-9_.]+)!)?\$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3})
    | (?P<name>[A-Za-z_][A-Za-z0-9_.]*)
    | (?P<op><=|>=|<>|[-+*/^&=<>(),%])
    )""",
    re.X,
)
_CELL = re.compile(r"\$?([A-Za-z]{1,3})\$?(\d{1,7})")


def _col(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def tokens(formula: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    pos = 0
    text = formula.strip()
    if text.startswith("="):
        text = text[1:]
    while pos < len(text):
        if text[pos:].strip() == "":
            break
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise Unknown(f"can't read {text[pos : pos + 12]!r}")
        kind = m.lastgroup or ""
        out.append((kind, m.group(kind)))
        pos = m.end()
    return out


def number(v: Any) -> float | None:
    """A cell's value as a number, the way arithmetic takes it: a number, a number typed as
    text, True and False, a date as its day count is NOT taken (None)."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, int | float):
        return float(v)
    if v is None or v == "":
        return 0.0
    if isinstance(v, str):
        s = v.strip().replace(",", "")
        pct = s.endswith("%")
        s = s.rstrip("%").lstrip("$€£").strip()
        try:
            n = float(s)
        except ValueError:
            return None
        return n / 100 if pct else n
    return None


class Calc:
    """Works formulas out for one workbook, each cell once.

    ``stored``: the same workbook loaded with its saved results (``data_only=True``), when the
    file has any: a stored result is Excel's own and wins over working it out here."""

    def __init__(self, wb: Any, stored: Any = None) -> None:
        self.wb, self.stored = wb, stored
        self._memo: dict[tuple[str, int, int], Any] = {}

    # ------------------------------------------------------------------ cells
    def value(self, ws: Any, r: int, c: int, depth: int = 0) -> Any:
        """What the cell holds, a formula worked out. Raises Unknown or CellError."""
        key = (ws.title, r, c)
        if key in self._memo:
            got = self._memo[key]
            if isinstance(got, Exception):
                raise got
            return got
        v = ws.cell(r, c).value
        if not (isinstance(v, str) and v.startswith("=") and len(v) > 1):
            self._memo[key] = v
            return v
        if self.stored is not None and ws.title in self.stored.sheetnames:
            kept = self.stored[ws.title].cell(r, c).value
            if kept is not None and not (isinstance(kept, str) and kept.startswith("#")):
                self._memo[key] = kept
                return kept
        if depth > DEPTH:
            raise Unknown("formulas that lead back to themselves")
        try:
            got = _Parser(self, ws, tokens(v), depth + 1).result()
        except (Unknown, CellError) as exc:
            self._memo[key] = exc
            raise
        self._memo[key] = got
        return got

    def known(self, ws: Any, r: int, c: int) -> tuple[Any, str]:
        """(value, "") or (None, why): for callers that go on without the cell."""
        try:
            return self.value(ws, r, c), ""
        except Unknown as exc:
            return None, f"a formula I can't work out ({exc})"
        except CellError as exc:
            return None, f"an error in the sheet ({exc})"

    def sheet(self, name: str | None, here: Any) -> Any:
        if not name:
            return here
        name = name[:-1]
        if name.startswith("'"):
            name = name[1:-1].replace("''", "'")
        if name not in self.wb.sheetnames:
            raise CellError("#REF!")
        return self.wb[name]

    def cells(self, ref: str, here: Any, depth: int) -> Iterator[Any]:
        """Every value in a reference: one cell, or a range, row by row."""
        sheet, _, rest = ref.rpartition("!")
        ws = self.sheet(sheet + "!" if sheet else None, here)
        parts = rest.split(":")
        m1 = _CELL.fullmatch(parts[0])
        if m1 is None:  # whole columns, A:A
            c1, c2 = sorted(_col(p.replace("$", "")) for p in (parts[0], parts[-1]))
            r1, r2 = 1, ws.max_row
        else:
            m2 = _CELL.fullmatch(parts[-1])
            assert m2 is not None
            c1, c2 = sorted((_col(m1.group(1)), _col(m2.group(1))))
            r1, r2 = sorted((int(m1.group(2)), int(m2.group(2))))
            r2 = min(r2, max(ws.max_row, r1))
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                yield self.value(ws, r, c, depth)


class _Range(list):  # type: ignore[type-arg]
    """The values of a range: functions take all of them, arithmetic takes none."""


def _flat(args: list[Any]) -> Iterator[tuple[Any, bool]]:
    """(value, came from a range) for every argument of SUM and friends."""
    for a in args:
        if isinstance(a, _Range):
            for v in a:
                yield v, True
        else:
            yield a, False


def _numbers(args: list[Any]) -> list[float]:
    """What SUM adds up: numbers; from a range, text and blanks and True are skipped, as in Excel."""
    out: list[float] = []
    for v, ranged in _flat(args):
        if ranged:
            if isinstance(v, int | float) and not isinstance(v, bool):
                out.append(float(v))
            continue
        n = number(v)
        if n is None:
            raise CellError("#VALUE!")
        out.append(n)
    return out


def _matches(criterion: Any):
    """SUMIF's condition as a test: ">100", "<>West", "West", 12."""
    if isinstance(criterion, str):
        m = re.fullmatch(r"\s*(<=|>=|<>|=|<|>)?\s*(.*?)\s*", criterion, re.S)
        op, rhs = (m.group(1) or "=", m.group(2)) if m else ("=", criterion)
    else:
        op, rhs = "=", criterion
    rn = number(rhs) if not (isinstance(rhs, str) and rhs == "") else None
    if isinstance(rhs, str) and any(ch in rhs for ch in "*?") and op in ("=", "<>"):
        pat = re.compile("^" + re.escape(rhs).replace(r"\*", ".*").replace(r"\?", ".") + "$", re.I | re.S)

        def wild(v: Any) -> bool:
            hit = isinstance(v, str) and bool(pat.match(v))
            return hit if op == "=" else not hit

        return wild

    def test(v: Any) -> bool:
        if rn is not None and isinstance(v, int | float) and not isinstance(v, bool):
            a, b = float(v), rn
        elif rn is not None and op in ("=", "<>") and isinstance(v, str) and number(v) is not None and v.strip():
            a, b = number(v), rn  # "7" typed as text equals 7 for a condition
        elif rn is None or op in ("=", "<>"):
            a, b = str("" if v is None else v).strip().casefold(), str(rhs).strip().casefold()
        else:
            return False
        return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]  # type: ignore[operator]

    return test


class _Parser:
    def __init__(self, calc: Calc, ws: Any, toks: list[tuple[str, str]], depth: int) -> None:
        self.calc, self.ws, self.toks, self.i, self.depth = calc, ws, toks, 0, depth

    def result(self) -> Any:
        got = self.compare()
        if self.i != len(self.toks):
            raise Unknown("more after the formula than I can read")
        if isinstance(got, _Range):
            if len(got) == 1:
                return got[0]
            raise Unknown("a formula that gives a whole range")
        if isinstance(got, float):
            if math.isnan(got) or math.isinf(got):
                raise CellError("#NUM!")
            if got == int(got) and abs(got) < 1e15:
                return int(got)
            return round(got, 10)
        return got

    # ------------------------------------------------------------------ the grammar
    def peek(self) -> tuple[str, str]:
        return self.toks[self.i] if self.i < len(self.toks) else ("", "")

    def take(self, value: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if value is not None and tok[1] != value:
            raise Unknown(f"expected {value!r}")
        self.i += 1
        return tok

    def compare(self) -> Any:
        left = self.concat()
        while self.peek() in (("op", "="), ("op", "<>"), ("op", "<"), ("op", ">"), ("op", "<="), ("op", ">=")):
            op = self.take()[1]
            right = self.concat()
            left = self._each(left, right, lambda a, b, op=op: self._compare(self._one(a), op, self._one(b)))
        return left

    @staticmethod
    def _each(a: Any, b: Any, does: Any) -> Any:
        """Two values, or a whole range taken cell by cell, as SUMPRODUCT's (D2:D9="West")*F2:F9."""
        ra, rb = (isinstance(x, _Range) and len(x) > 1 for x in (a, b))
        if not (ra or rb):
            return does(a, b)
        if ra and rb and len(a) != len(b):
            raise Unknown("ranges of different sizes")
        n = len(a) if ra else len(b)
        return _Range(does(x, y) for x, y in zip(a if ra else [a] * n, b if rb else [b] * n, strict=True))

    @staticmethod
    def _compare(a: Any, op: str, b: Any) -> bool:
        na = a if isinstance(a, int | float) and not isinstance(a, bool) else None
        nb = b if isinstance(b, int | float) and not isinstance(b, bool) else None
        if na is not None and nb is not None:
            x, y = float(na), float(nb)
        elif isinstance(a, datetime | date) and isinstance(b, datetime | date):
            x, y = a, b  # type: ignore[assignment]
        else:
            x = str("" if a is None else a).casefold()  # type: ignore[assignment]
            y = str("" if b is None else b).casefold()  # type: ignore[assignment]
        return {"=": x == y, "<>": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]

    def concat(self) -> Any:
        left = self.add()
        while self.peek() == ("op", "&"):
            self.take()
            right = self.add()
            left = self._text(self._one(left)) + self._text(self._one(right))
        return left

    @staticmethod
    def _text(v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, bool):
            return "TRUE" if v else "FALSE"
        if isinstance(v, float) and v == int(v):
            return str(int(v))
        return str(v)

    def add(self) -> Any:
        left = self.mul()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            sign = 1 if op == "+" else -1
            left = self._each(left, self.mul(), lambda a, b, sign=sign: self._num(a) + sign * self._num(b))
        return left

    def mul(self) -> Any:
        left = self.power()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            left = self._each(left, self.power(), self._over if op == "/" else lambda a, b: self._num(a) * self._num(b))
        return left

    def _over(self, a: Any, b: Any) -> float:
        x, y = self._num(a), self._num(b)
        if y == 0:
            raise CellError("#DIV/0!")
        return x / y

    def power(self) -> Any:
        left = self.unary()
        while self.peek() == ("op", "^"):
            self.take()
            a, b = self._num(left), self._num(self.unary())
            try:
                left = float(a**b)
            except (OverflowError, ZeroDivisionError, ValueError):
                raise CellError("#NUM!") from None
            if isinstance(left, complex):
                raise CellError("#NUM!")
        return left

    def unary(self) -> Any:
        if self.peek() in (("op", "-"), ("op", "+")):
            op = self.take()[1]
            v = self._num(self.unary())
            return -v if op == "-" else v
        v = self.primary()
        while self.peek() == ("op", "%"):
            self.take()
            v = self._num(v) / 100
        return v

    def primary(self) -> Any:
        kind, text = self.peek()
        if kind == "num":
            self.take()
            return float(text)
        if kind == "str":
            self.take()
            return text[1:-1].replace('""', '"')
        if kind in ("ref", "cols"):
            self.take()
            if ":" not in text.rpartition("!")[2]:
                return next(self.calc.cells(text, self.ws, self.depth))
            return _Range(self.calc.cells(text, self.ws, self.depth))
        if kind == "name":
            self.take()
            name = text.upper()
            if name in ("TRUE", "FALSE") and self.peek() != ("op", "("):
                return name == "TRUE"
            if self.peek() != ("op", "("):
                raise Unknown(f"the name {text}")
            self.take("(")
            args: list[Any] = []
            lazy = name in ("IF", "IFERROR")
            if self.peek() != ("op", ")"):
                while True:
                    args.append(self._lazy() if lazy else self.compare())
                    if self.peek() == ("op", ","):
                        self.take()
                        continue
                    break
            self.take(")")
            return self.call(name, args)
        if (kind, text) == ("op", "("):
            self.take()
            v = self.compare()
            self.take(")")
            return v
        raise Unknown(f"{text!r}" if text else "an unfinished formula")

    def _lazy(self) -> tuple[int, int]:
        """The tokens of one argument, not worked out yet: IF only works out the side it takes."""
        start, depth = self.i, 0
        while self.i < len(self.toks):
            t = self.toks[self.i]
            if t == ("op", "("):
                depth += 1
            elif t == ("op", ")"):
                if depth == 0:
                    break
                depth -= 1
            elif t == ("op", ",") and depth == 0:
                break
            self.i += 1
        return start, self.i

    def _run(self, span: tuple[int, int]) -> Any:
        sub = _Parser(self.calc, self.ws, self.toks[span[0] : span[1]], self.depth)
        got = sub.compare()
        if sub.i != len(sub.toks):
            raise Unknown("an argument I can't read")
        return got

    # ------------------------------------------------------------------ values
    def _one(self, v: Any) -> Any:
        if isinstance(v, _Range):
            if len(v) == 1:
                return v[0]
            raise Unknown("a range where one value is needed")
        return v

    def _num(self, v: Any) -> float:
        v = self._one(v)
        if isinstance(v, datetime | date):
            raise Unknown("arithmetic on dates")
        if isinstance(v, time):
            return (v.hour * 3600 + v.minute * 60 + v.second) / 86400
        n = number(v)
        if n is None and isinstance(v, str):
            # "08:30" typed as text is a time to Excel's arithmetic, and "3 Jan 2026" a date.
            if m := re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([ap]m)?\s*", v, re.I):
                hour = int(m[1]) % 12 + (12 if m[4].lower() == "pm" else 0) if m[4] else int(m[1])
                return (hour * 3600 + int(m[2]) * 60 + int(m[3] or 0)) / 86400
            if re.search(r"\d", v):
                raise Unknown("arithmetic on words that may be a date")
        if n is None:
            raise CellError("#VALUE!")
        return n

    def call(self, name: str, args: list[Any]) -> Any:
        if name == "IF":
            if not 2 <= len(args) <= 3:
                raise Unknown("IF with the wrong number of parts")
            test = self._one(self._run(args[0]))
            yes = bool(test) if not isinstance(test, str) else test.strip().upper() == "TRUE"
            if yes:
                return self._one(self._run(args[1]))
            return self._one(self._run(args[2])) if len(args) == 3 else False
        if name == "IFERROR":
            if len(args) != 2:
                raise Unknown("IFERROR with the wrong number of parts")
            try:
                return self._one(self._run(args[0]))
            except CellError:
                return self._one(self._run(args[1]))
        if name == "SUM":
            return math.fsum(_numbers(args))
        if name in ("AVERAGE", "MIN", "MAX"):
            ns = _numbers(args)
            if not ns:
                if name == "AVERAGE":
                    raise CellError("#DIV/0!")
                return 0.0
            return math.fsum(ns) / len(ns) if name == "AVERAGE" else min(ns) if name == "MIN" else max(ns)
        if name == "COUNT":
            return float(sum(1 for v, _ in _flat(args) if isinstance(v, int | float) and not isinstance(v, bool)))
        if name == "COUNTA":
            return float(sum(1 for v, _ in _flat(args) if v not in (None, "")))
        if name in ("ROUND", "ROUNDUP", "ROUNDDOWN"):
            if len(args) not in (1, 2):
                raise Unknown(f"{name} with the wrong number of parts")
            x = self._num(args[0])
            places = int(self._num(args[1])) if len(args) == 2 else 0
            scale = 10.0**places
            if name == "ROUND":  # Excel rounds halves away from zero
                return math.copysign(math.floor(abs(x) * scale + 0.5), x) / scale
            f = math.ceil if (name == "ROUNDUP") == (x >= 0) else math.floor
            return f(x * scale) / scale
        if name == "ABS" and len(args) == 1:
            return abs(self._num(args[0]))
        if name == "INT" and len(args) == 1:
            return float(math.floor(self._num(args[0])))
        if name in ("AND", "OR"):
            flags = [bool(v) for v, _ in _flat(args) if v not in (None, "")]
            return all(flags) if name == "AND" else any(flags)
        if name == "NOT" and len(args) == 1:
            return not bool(self._one(args[0]))
        if name in ("SUMIF", "COUNTIF", "AVERAGEIF"):
            want = 2 if name == "COUNTIF" else (2, 3)
            if (len(args) != want) if isinstance(want, int) else (len(args) not in want):
                raise Unknown(f"{name} with the wrong number of parts")
            if not isinstance(args[0], _Range):
                args[0] = _Range([args[0]])
            test = _matches(self._one(args[1]))
            over = args[2] if len(args) == 3 else args[0]
            if not isinstance(over, _Range):
                over = _Range([over])
            if len(over) != len(args[0]):
                raise Unknown(f"{name} over two ranges of different sizes")
            picked = [v for k, v in zip(args[0], over, strict=True) if test(k)]
            if name == "COUNTIF":
                return float(len(picked))
            ns = [float(v) for v in picked if isinstance(v, int | float) and not isinstance(v, bool)]
            if name == "SUMIF":
                return math.fsum(ns)
            if not ns:
                raise CellError("#DIV/0!")
            return math.fsum(ns) / len(ns)
        if name in ("SUMIFS", "COUNTIFS", "AVERAGEIFS"):
            over = None if name == "COUNTIFS" else args.pop(0)
            if not args or len(args) % 2:
                raise Unknown(f"{name} with the wrong number of parts")
            areas = [a if isinstance(a, _Range) else _Range([a]) for a in args[::2]]
            values = areas[0] if over is None else over if isinstance(over, _Range) else _Range([over])
            if any(len(a) != len(values) for a in areas):
                raise CellError("#VALUE!")
            if any(isinstance(v, datetime | date | time) for a in areas for v in a):
                raise Unknown("conditions on dates")
            tests = [_matches(self._one(a)) for a in args[1::2]]
            picked = [v for i, v in enumerate(values) if all(test(a[i]) for test, a in zip(tests, areas, strict=True))]
            if name == "COUNTIFS":
                return float(len(picked))
            ns = [float(v) for v in picked if isinstance(v, int | float) and not isinstance(v, bool)]
            if name == "AVERAGEIFS" and not ns:
                raise CellError("#DIV/0!")
            return math.fsum(ns) / (len(ns) if name == "AVERAGEIFS" else 1)
        if name == "SUMPRODUCT" and args:
            lists = [a if isinstance(a, _Range) else _Range([a]) for a in args]
            if len({len(a) for a in lists}) > 1:
                raise CellError("#VALUE!")
            as_number = lambda v: float(v) if isinstance(v, int | float) and not isinstance(v, bool) else 0.0  # noqa: E731
            return math.fsum(math.prod(as_number(v) for v in row) for row in zip(*lists, strict=True))
        raise Unknown(f"the function {name}")
