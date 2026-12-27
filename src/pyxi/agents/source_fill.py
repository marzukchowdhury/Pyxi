"""The figures a table was asked for, filled in code from what Pyxi read, not retyped.

Live, 19 December: a footballer's goals and assists by year, for their Google Doc. A stats page
with his assists year by year was read, but its table came sideways (a block a year:
"Club and country stats, 2008 | KADE | ORLO", then "Assists | 18 | 12"), was cut off
after 2010, and the model told the writer to "leave the assists blank". Three runs, three
tables with an Assists column of "n/a". Telling the model again didn't hold, so the writer's
table is checked against the read tables here, cell by cell:

- ``pivoted``: a table read in blocks becomes one row a period (year or season), so it
  fits whole and its figures line up with a table's rows.
- ``filled``: a column they asked for (assists, goals, apps...) left blank or "n/a" is
  filled from the read table with the same figure for the same row label, when exactly one
  read column fits (its scope, club or international or both, and whose figures they are).
  A figure is never overwritten, and a season is never put under a calendar year.

The read text reaches Ledger in its task (companion/filework.py ``_read_this_turn``);
``SOURCES`` holds that task while a Ledger job runs."""

from __future__ import annotations

import contextvars
import re
from typing import Any

SOURCES: contextvars.ContextVar[str] = contextvars.ContextVar("ledger_sources", default="")
# The heads of the columns taken out of the running job's tables for having no figures: said
# in the job's summary, so they are told what isn't there and why.
LEFT_OUT: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("ledger_left_out", default=None)

READ_MARK = "What Pyxi read for this"
OWN_WORDS = re.compile(r"(?m)^Their own words: \u00ab(.*)\u00bb\s*$")

_YEAR = r"(?:19|20)\d\d"
_PERIOD = re.compile(rf"^({_YEAR})(?:\s*[-\u2013/]\s*((?:19|20)?\d\d))?$")
_PERIOD_IN = re.compile(rf"\b({_YEAR})(?:\s*[-\u2013/]\s*((?:19|20)?\d\d))?\b")
_NUMBER = re.compile(r"^\d[\d,]*(?:\.\d+)?$")
_HAS_DIGIT = re.compile(r"\d")
# A cell standing for a figure that isn't there: blank, a dash, "n/a", or words saying so
# ("not available in source", "unknown (not published)"), never with a number in it.
_BLANKISH = re.compile(
    r"(?i)^\s*(?:|-|\u2013|\u2014|_|\?|n/?a|tbd|tbc|blank|none|"
    r"(?:not|no|unknown|missing|unavailable|unconfirmed|unsourced)\b[^0-9]*)\s*$"
)
_TOTAL_ROW = re.compile(r"(?i)^\s*(?:career )?(?:grand )?totals?\b|^\s*(?:all|overall|sum)\b")
_NOTES = re.compile(r"(?i)^\s*(?:notes?|sources?|comments?|remarks?)\s*$")

# The figures people ask for by name, as one word each.
_STATS = {
    "goal": "goals", "goals": "goals",
    "assist": "assists", "assists": "assists",
    "app": "apps", "apps": "apps", "appearance": "apps", "appearances": "apps", "caps": "apps",
    "cap": "apps", "matches": "apps", "games": "apps", "played": "apps",
    "rebound": "rebounds", "rebounds": "rebounds", "steal": "steals", "steals": "steals",
    "block": "blocks", "blocks": "blocks", "save": "saves", "saves": "saves",
    "tackle": "tackles", "tackles": "tackles", "interception": "interceptions",
    "interceptions": "interceptions", "touchdown": "touchdowns", "touchdowns": "touchdowns",
    "yards": "yards", "wicket": "wickets", "wickets": "wickets", "runs": "runs",
    "strikeout": "strikeouts", "strikeouts": "strikeouts", "points": "points", "aces": "aces",
    "minutes": "minutes", "titles": "titles", "trophies": "trophies", "wins": "wins",
    "shots": "shots", "hat-tricks": "hat-tricks", "hattricks": "hat-tricks",
}
_SCOPE = {
    "club": "club", "clubs": "club", "league": "club",
    "international": "intl", "internationals": "intl", "country": "intl", "national": "intl",
    "nation": "intl",
    "total": "all", "overall": "all", "combined": "all", "career": "all", "all": "all",
}
_WORD = re.compile(r"[a-z][a-z-]*")
_PLAIN = {"and", "the", "of", "per", "by", "in", "for", "stats", "statistics", "year", "years",
          "season", "seasons", "calendar", "team", "senior", "a", "s", "from", "with", "to"}


def period(cell: str) -> str:
    """'2008' -> '2008'; '2008-09', '2008/2009', '2008\u201309' -> '2008-09'; else ''."""
    cell = re.sub(r"\s*\([^)]*\)\s*$", "", (cell or "").strip())
    m = _PERIOD.match(cell)
    if not m:
        return ""
    return m.group(1) if not m.group(2) else f"{m.group(1)}-{m.group(2)[-2:]}"


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.split(" | ")]


def _blocks(text: str) -> list[list[list[str]]]:
    """The tables in a read text: runs of lines whose cells are split by ' | '."""
    out: list[list[list[str]]] = []
    run: list[list[str]] = []
    for line in text.splitlines():
        if line.count(" | ") >= 1:
            run.append(_cells(line))
        else:
            if len(run) >= 3:
                out.append(run)
            run = []
    if len(run) >= 3:
        out.append(run)
    return out


def _section_head(row: list[str]) -> str:
    """The period of a block's head row ('Club and country stats, 2008 | KADE | ORLO')."""
    if len(row) < 2 or any(_HAS_DIGIT.search(c) for c in row[1:]) or not all(row[1:]):
        return ""
    m = list(_PERIOD_IN.finditer(row[0]))
    if not m:
        return ""
    g = m[-1]
    return g.group(1) if not g.group(2) else f"{g.group(1)}-{g.group(2)[-2:]}"


def pivoted(rows: list[list[str]]) -> list[list[str]]:
    """A table read in blocks, one block a period, as one row a period. Other tables, and
    a table with fewer than three blocks, come back as they are."""
    heads = [i for i, r in enumerate(rows) if _section_head(r)]
    if len(heads) < 3:
        return rows
    first = heads[0]
    names = rows[first][1:]
    blocks: list[tuple[str, dict[str, list[str]]]] = []
    for n, i in enumerate(heads):
        if rows[i][1:] != names:
            return rows
        end = heads[n + 1] if n + 1 < len(heads) else len(rows)
        stats = {r[0]: r[1:] for r in rows[i + 1 : end] if len(r) == len(names) + 1 and r[0]}
        blocks.append((_section_head(rows[i]), stats))
    order: list[str] = []
    for _, stats in blocks:
        order += [s for s in stats if s not in order]
    # Only the figures (counts, minutes): a list of trophies is no column of figures.
    numeric = [
        s for s in order
        if sum(1 for _, st in blocks if s in st and all(_NUMBER.match(v) or _BLANKISH.match(v) for v in st[s]))
        >= max(2, len(blocks) // 2)
    ]
    if not numeric:
        return rows
    title = _PERIOD_IN.sub("", rows[first][0]).strip(" ,:-\u2013")
    head = [f"{title} ({'season' if '-' in blocks[0][0] else 'year'})" if title else "Period"]
    head += [f"{name} {s}" for name in names for s in numeric]
    out = [head]
    for p, stats in blocks:
        out.append([p] + [
            (stats.get(s) or [""] * len(names))[k] if not _BLANKISH.match((stats.get(s) or [""] * len(names))[k]) else ""
            for k in range(len(names)) for s in numeric
        ])
    return rows[:first] + out


def pivot_lines(lines: list[str]) -> list[str]:
    """``pivoted`` for a read page's table lines (cells joined by ' | ')."""
    rows = pivoted([_cells(ln) for ln in lines])
    return [" | ".join(r) for r in rows]


def _words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


def _stat(header: str) -> str:
    for w in _words(header):
        if w in _STATS:
            return _STATS[w]
    return ""


def _scope(text: str) -> str:
    got = {_SCOPE[w] for w in _words(text) if w in _SCOPE}
    if "all" in got or {"club", "intl"} <= got:
        return "all"
    return next(iter(got), "")


def _whose(header: str) -> set[str]:
    """The words of a column's head that are neither the figure nor its scope: whose it is."""
    return {w for w in _words(header) if w not in _STATS and w not in _SCOPE and w not in _PLAIN and len(w) > 2}


class _Column:
    def __init__(self, head: str, title: str, values: dict[str, str]) -> None:
        self.head, self.title, self.values = head, title, values
        self.stat = _stat(head)
        self.scope = _scope(f"{title} {head}")
        self.whose = _whose(head) - _whose(title)
        self.joined = " and " in title.casefold() and self.scope == "all"


def _read_columns(sources: str) -> list[_Column]:
    text = sources.split(READ_MARK, 1)[1] if READ_MARK in sources else sources
    cols: list[_Column] = []
    for block in _blocks(text):
        rows = pivoted(block)
        # The periods are the first column, or the one after a name that stands in every row
        # ("Barcelona | 2004-05 | La Liga | 7 | 1").
        by = 0 if any(period(r[0]) for r in rows) else max(_label_col(rows), 0)
        # The head row: the last row before the first row labelled with a period.
        at = next((i for i, r in enumerate(rows) if by < len(r) and period(r[by])), -1)
        if at < 1:
            continue
        head = rows[at - 1]
        title = head[0]
        for k in range(by + 1, len(head)):
            if not _stat(head[k]):
                continue
            values: dict[str, str] = {}
            for r in rows[at:]:
                p = period(r[by]) if by < len(r) else ""
                if not p or k >= len(r) or not _NUMBER.match(r[k]):
                    continue
                if p in values and values[p] != r[k]:
                    values[p] = ""  # two rows of one period (two clubs): no single figure
                else:
                    values.setdefault(p, r[k])
            values = {p: v for p, v in values.items() if v}
            if len(values) >= 3:
                cols.append(_Column(head[k], title, values))
    return cols


def _label_col(rows: list[list[str]]) -> int:
    body = [r for r in rows[1:] if r and not _TOTAL_ROW.match(r[0] or "")]
    width = max((len(r) for r in rows), default=0)
    for j in range(min(width, 3)):
        hits = sum(1 for r in body if j < len(r) and period(r[j]))
        if body and hits >= max(2, 0.6 * len(body)):
            return j
    return -1


def _scope_label(col: _Column) -> str:
    """'(club and country)' for a figure read as both together."""
    t = re.sub(r"(?i)\b(?:stats|statistics)\b|\((?:year|season|period)\)", "", col.title)
    t = re.sub(r"\s+", " ", t).strip(" ,:-")
    return t.casefold() if t else "club and international"


def _pick(cands: list[_Column], about: str) -> _Column | None:
    if len(cands) > 1:
        words = set(_words(about))
        mine = [c for c in cands if c.whose and c.whose <= words]
        cands = mine or [c for c in cands if not c.whose]
    distinct = {tuple(sorted(c.values.items())) for c in cands}
    return cands[0] if len(distinct) == 1 else None


_CITED = re.compile(
    rf"\s*\((?:[^()]*?\b)?({_YEAR})\s*[-\u2013/]\s*((?:19|20)?\d\d)\b[^()]*\)"
    rf"|\s*[,;]?\s*\b({_YEAR})\s*[-\u2013/]\s*((?:19|20)?\d\d)\s+season\b[^|]*$",
    re.I,
)


_RELABELLED = re.compile(rf"^\s*({_YEAR})\s*\((.*\b{_YEAR}\b.*)\)\s*$")


def source_labels(rows: list[list[str]]) -> list[list[str]]:
    """Rows labelled "2024 (2023 MLS)" or "2008 (2007-08)": a year put on a period the source
    names otherwise. The row takes the source's own label. Live, 19 December: every club
    season was put under the year it ended in, and the 2023 MLS season under 2024."""
    out = [list(r) for r in rows]
    hits = [r for r in out[1:] if r and _RELABELLED.match(r[0] or "")]
    if len(hits) < 2:
        return out
    for r in hits:
        m = _RELABELLED.match(r[0])
        if m and m.group(1) not in re.findall(_YEAR, m.group(2))[:1]:
            r[0] = m.group(2).strip()
    return out


def seasons_named(rows: list[list[str]]) -> list[list[str]]:
    """A year-by-year table whose cells say they are a season's ('38 (2008-09 season)'):
    the column is labelled as the season starting that year, and the note leaves the cell.
    When the season cited isn't the row's year's, the cell keeps its note: never hidden."""
    j0 = _label_col(rows)
    if j0 < 0 or not rows or any("-" in period(r[j0]) for r in rows[1:] if j0 < len(r) and period(r[j0])):
        return rows
    out = [list(r) for r in rows]
    for j in range(len(out[0])):
        if j == j0 or not _stat(out[0][j]):
            continue  # a column of figures only (a sources column may name seasons)
        cited = []
        for r in out[1:]:
            if j < len(r) and (m := _CITED.search(r[j])):
                start = m.group(1) or m.group(3)
                cited.append((r, start == period(r[j0])))
        if not cited:
            continue
        if all(ok for _, ok in cited):
            for r, _ in cited:
                r[j] = _CITED.sub("", r[j]).strip()
            if "season" not in out[0][j].casefold():
                out[0][j] = f"{out[0][j]} (season starting that year)".strip()
    return out


def filled(rows: list[list[str]], sources: str = "", about: str = "", *, reshape: bool = True) -> list[list[str]]:
    """``rows`` (head first) with the asked figures that were left blank filled from the
    read tables in ``sources``; ``about`` is their own words (whose figures, which ones).
    ``reshape``: a column may be added for an asked figure, and its empty ones taken out (a
    doc's table); off for a sheet, whose formulas point at its columns."""
    rows = seasons_named(source_labels(rows)) if reshape else source_labels(rows)
    if not sources or len(rows) < 3:
        return rows
    j0 = _label_col(rows)
    if j0 < 0:
        return rows
    cols = _read_columns(sources)
    if not cols:
        return rows
    about = f"{about} {' '.join(rows[0])}"
    width = len(rows[0])
    for r in rows:
        r += [""] * (width - len(r))
    body = [r for r in rows[1:] if period(r[j0])]
    in_body = {id(r) for r in body}
    seasons = any("-" in period(r[j0]) for r in body)

    def fits(col: _Column, head: str) -> bool:
        if col.stat != _stat(head):
            return False
        if seasons != any("-" in p for p in col.values):
            return False  # a season's figure is never a calendar year's, nor the other way
        want = _scope(head)
        return want == col.scope or (not want and col.scope in ("", "all"))

    def fill_col(j: int, col: _Column) -> int:
        n = 0
        for r in body:
            if _BLANKISH.match(r[j]) and (v := col.values.get(period(r[j0]))):
                r[j], n = v, n + 1
        if n:
            for r in rows[1:]:
                if id(r) not in in_body and _TOTAL_ROW.match(r[j0] or r[0] or ""):
                    r[j] = ""  # added up again by the total row's own check, with the figures filled
        return n

    # A column of figures copied from a read column, under another scope's name: "Club goals"
    # holding the page's club-and-country goals. Live, 19 December: so labelled, the
    # international goals were then added on top of them. It is named as the page names it.
    for j in range(width):
        if j == j0 or not (stat := _stat(rows[0][j])) or _scope(rows[0][j]) not in ("club", "intl"):
            continue  # only a part (club, international) named for figures of the whole
        best, hits = None, 0
        for col in cols:
            if col.stat != stat or col.scope != "all" or seasons != any("-" in p for p in col.values):
                continue
            pairs = [(r[j], col.values[period(r[j0])]) for r in body if period(r[j0]) in col.values and _NUMBER.match(r[j].replace(",", ""))]
            same = sum(1 for a, b in pairs if a.replace(",", "") == b.replace(",", ""))
            if same >= max(3, 0.8 * len(pairs)) and same > hits:
                best, hits = col, same
        if best is not None:
            rows[0][j] = f"{stat.capitalize()} ({_scope_label(best)})"

    done_stats: set[str] = set()
    for j in range(width):
        if j == j0 or not (stat := _stat(rows[0][j])):
            continue
        col = _pick([c for c in cols if fits(c, rows[0][j])], about)
        if col is not None and fill_col(j, col) and col.joined and not _scope(rows[0][j]):
            rows[0][j] = f"{rows[0][j]} ({_scope_label(col)})"
        if all(not _BLANKISH.match(r[j]) for r in body):
            done_stats.add(stat)
    # A figure they asked for whose columns are still empty (club assists and international
    # assists, read only as one figure for both): one column of the figure as it was read.
    asked = [s for s in dict.fromkeys(_STATS[w] for w in _words(about) if w in _STATS)] if reshape else []
    for stat in asked:
        if stat in done_stats:
            continue
        empty = [j for j in range(width) if j != j0 and _stat(rows[0][j]) == stat and all(_BLANKISH.match(r[j]) for r in body)]
        some = [j for j in range(width) if j != j0 and _stat(rows[0][j]) == stat]
        if some and len(empty) < len(some):
            continue  # part of it is filled already: left as it is
        whole = [c for c in cols if c.stat == stat and c.scope in ("", "all") and seasons == any("-" in p for p in c.values)]
        col = _pick(whole, about)
        if col is None or sum(1 for r in body if period(r[j0]) in col.values) < max(2, len(body) // 2):
            continue
        head = f"{stat.capitalize()} ({_scope_label(col)})" if col.joined else stat.capitalize()
        at = empty[0] if empty else next((j for j in range(width) if _NOTES.match(rows[0][j])), width)
        keep = [j for j in range(width) if j not in empty]
        for r in rows:
            vals = [r[j] for j in keep]
            pos = sum(1 for j in keep if j < at)
            if r is rows[0]:
                cell = head
            elif id(r) in in_body:
                cell = col.values.get(period(r[j0]), "")
            else:
                cell = ""
            r[:] = [*vals[:pos], cell, *vals[pos:]]
        width = len(rows[0])
        j0 = _label_col(rows)
    return rows


def empty_columns(rows: list[list[Any]]) -> list[int]:
    """The columns of figures (goals, assists, a total of them...) with not one figure in
    them, in a table that has figures elsewhere. Live, 19 December: "Club goals" and "Total
    goals" went into their doc as two empty columns, the club's being by season only."""
    if len(rows) < 3 or not rows[0]:
        return []
    text = [["" if c is None else str(c) for c in r] for r in rows]
    width = len(text[0])
    body = [r + [""] * (width - len(r)) for r in text[1:] if r and not _TOTAL_ROW.match(r[0] or "")]
    def figure(cell: str) -> bool:  # "17", "1,066", "17 (MLS regular season)"
        return bool(_NUMBER.match(re.sub(r"\s*\(.*\)$", "", cell).replace(",", "")))

    if not any(c.strip() for r in body for c in r[1:]):
        return []  # an empty table they asked for, to fill in themselves

    # No figure at all, or figures in under a quarter of the rows and "not in source" in the
    # rest (one season's assists): a column of mostly nothing, which they said never to make.
    # A column of words (trophies won) is never one of these.
    return [
        j for j in range(1, width)
        if _stat(text[0][j])
        and all(figure(r[j]) or _BLANKISH.match(r[j]) for r in body)
        and sum(1 for r in body if figure(r[j])) * 4 < len(body)
    ]


def without_empty(rows: list[list[str]]) -> list[list[str]]:
    """``rows`` without its ``empty_columns``: a doc's table never has a column of nothing."""
    gone = set(empty_columns(rows))
    if not gone:
        return rows
    if (said := LEFT_OUT.get()) is not None:
        said += [str(rows[0][j]) for j in sorted(gone) if str(rows[0][j]) not in said]
    return [[c for j, c in enumerate(r) if j not in gone] for r in rows]


def from_sources(rows: list[list[str]], *, reshape: bool = True) -> list[list[str]]:
    """``filled`` with the running Ledger job's task as the sources. Never raises."""
    task = SOURCES.get()
    try:
        if not task:
            return (seasons_named(source_labels(rows)) if reshape else source_labels(rows)) if rows else rows
        m = OWN_WORDS.search(task)
        return filled(rows, task, m.group(1) if m else "", reshape=reshape)
    except Exception:
        return rows


_REF = re.compile(r"^([A-Z]{1,3})(\d{1,5})$")


def _col_no(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def _letters(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def sheet_cells(cells: dict[str, Any]) -> dict[str, Any]:
    """A set_cells edit's cells ({"A1": "Year", "B2": 22...}) that hold a table from row 1:
    the asked figures left blank filled from what was read, and a head that names a column
    as another scope than the figures it holds renamed. Nothing moves. Never raises."""
    if not SOURCES.get() or not isinstance(cells, dict) or len(cells) < 6:
        return cells
    try:
        at: dict[tuple[int, int], str] = {}
        for ref in cells:
            m = _REF.match(str(ref).upper().replace("$", ""))
            if not m:
                return cells
            at[(int(m.group(2)), _col_no(m.group(1)))] = str(ref)
        if not any(r == 1 for r, _ in at):
            return cells
        last_r = max(r for r, _ in at)
        last_c = max(c for _, c in at)
        if last_r < 3 or last_c > 60 or last_r > 2000:
            return cells
        grid = [[cells[at[(r, c)]] if (r, c) in at else None for c in range(1, last_c + 1)] for r in range(1, last_r + 1)]
        got = sheet_rows(grid)
        out = dict(cells)
        for r, row in enumerate(got, 1):
            for c, v in enumerate(row, 1):
                old = grid[r - 1][c - 1]
                if v != old and v is not None:
                    out[at.get((r, c), f"{_letters(c)}{r}")] = v
        return out
    except Exception:
        return cells


def sheet_rows(rows: list[Any]) -> list[Any]:
    """A block of a sheet's rows written from A1 (its head first), with the asked figures
    left blank filled from what was read: only blank cells, never a column moved. None (a
    cell left alone) stays None unless it is filled."""
    task = SOURCES.get()
    if not task or len(rows) < 3 or not all(isinstance(r, list) for r in rows):
        return rows
    try:
        text = [["" if v is None else str(v) for v in r] for r in rows]
        m = OWN_WORDS.search(task)
        got = filled(text, task, m.group(1) if m else "", reshape=False)
        out = []
        for old, new in zip(rows, got, strict=False):
            row = list(old)
            for c, v in enumerate(new[: len(row)]):
                was = "" if row[c] is None else str(row[c])
                if v != was and _NUMBER.match(v):
                    row[c] = float(v.replace(",", "")) if "." in v else int(v.replace(",", ""))
                elif v != was and old is rows[0]:
                    row[c] = v  # a head renamed to what its figures are
            out.append(row)
        return out
    except Exception:
        return rows
