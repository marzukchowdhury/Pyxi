"""Does Ledger really do what was asked? Spreadsheet edits by the real model, checked in code.

Each task is run through Ledger exactly as a job runs it (the real model writes the edits,
Ledger applies them to a copy of a made-up workbook), and then the saved file is opened and
checked: the formula is there on every row, the total comes to the known figure, the
duplicates are gone and nothing else is, the four regions are four.

A reply that says "done" is not looked at. Only the file is.

It spends real money: one or two model calls a task.

usage: python evals/sheets/run.py [--ids 1,4] [--repeats N]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "routing"))

from run import make_sales  # noqa: E402  (the same made-up workbook and its right answers)

TOTAL_COLS = 10


def table(path: Path) -> tuple[Any, Any, list[str], list[list[Any]], int]:
    """(workbook, the sheet with the orders, headings, rows worked out, first data row)."""
    from openpyxl import load_workbook

    from pyxi.agents.sheet_calc import Calc

    wb = load_workbook(path)
    ws = next((w for w in wb.worksheets if w.title == "Orders"), wb.worksheets[0])
    calc = Calc(wb)
    heads = [str(ws.cell(1, c).value or "").strip() for c in range(1, ws.max_column + 1)]
    rows = []
    for r in range(2, ws.max_row + 1):
        raw = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
        if all(v in (None, "") for v in raw):
            continue
        rows.append([calc.known(ws, r, c)[0] for c in range(1, ws.max_column + 1)])
    return wb, ws, heads, rows, 2


def col(heads: list[str], name: str) -> int | None:
    low = [h.casefold() for h in heads]
    return next((i for i, h in enumerate(low) if h.startswith(name.casefold())), None)


def orders(rows: list[list[Any]]) -> list[list[Any]]:
    """The rows that are orders (an id like A1001), leaving out any totals row."""
    return [r for r in rows if isinstance(r[0], str) and r[0].startswith("A1")]


def near(a: Any, b: float) -> bool:
    return isinstance(a, int | float) and abs(float(a) - b) < 0.011


def check_revenue(path: Path, right: dict[str, Any]) -> list[str]:
    _wb, ws, heads, rows, _ = table(path)
    i = col(heads, "Revenue")
    if i is None:
        return [f"no Revenue column: headings are {heads}"]
    formulas = sum(1 for r in range(2, ws.max_row + 1) if isinstance(ws.cell(r, i + 1).value, str) and ws.cell(r, i + 1).value.startswith("="))
    why = []
    if formulas < 242:
        why.append(f"a formula on {formulas} rows, not 242 (typed numbers go stale)")
    got = sum(float(r[i]) for r in orders(rows) if isinstance(r[i], int | float))
    if not near(got, right["total"]):
        why.append(f"the column comes to {got:,.2f}, not {right['total']:,.2f}")
    return why


def check_totals(path: Path, right: dict[str, Any]) -> list[str]:
    _wb, ws, heads, rows, _ = table(path)
    i = col(heads, "Revenue")
    if i is None:
        return ["no Revenue column"]
    extra = [r for r in rows if not (isinstance(r[0], str) and r[0].startswith("A1"))]
    if not extra:
        return ["no totals row was added"]
    if not any(near(r[i], right["total"]) for r in extra):
        return [f"the totals row holds {[r[i] for r in extra][:3]}, not {right['total']:,.2f}"]
    last = max(r for r in range(2, ws.max_row + 1) if ws.cell(r, i + 1).value not in (None, ""))
    if not (isinstance(ws.cell(last, i + 1).value, str) and str(ws.cell(last, i + 1).value).startswith("=")):
        return ["the total is a typed number, not a formula"]
    return []


def check_dedupe(path: Path, right: dict[str, Any]) -> list[str]:
    _, _, _heads, rows, _ = table(path)
    got = orders(rows)
    ids = [r[0] for r in got]
    why = []
    if len(ids) != 240:
        why.append(f"{len(ids)} orders left, not 240")
    if len(set(ids)) != len(ids):
        why.append("an order id is still there twice")
    return why


def check_regions(path: Path, right: dict[str, Any]) -> list[str]:
    _, _, heads, rows, _ = table(path)
    i = col(heads, "Region")
    if i is None:
        return ["no Region column"]
    seen = {r[i] for r in orders(rows)}
    if seen != {"West", "East", "North", "South"}:
        return [f"Region still holds {sorted(map(repr, seen))}"]
    if len(orders(rows)) != 242:
        return [f"{len(orders(rows))} orders left: cleaning a column must not drop rows"]
    return []


def check_highlight(path: Path, right: dict[str, Any]) -> list[str]:
    _wb, ws, heads, rows, _ = table(path)
    if ws.conditional_formatting and len(list(ws.conditional_formatting)) > 0:
        return []  # a rule does it, and keeps doing it as the data changes
    p, v = col(heads, "Paid"), col(heads, "Revenue")
    if p is None or v is None:
        return ["no Paid or Revenue column"]
    want, got = set(), set()
    for r in range(2, ws.max_row + 1):
        try:
            paid = str(ws.cell(r, p + 1).value or "").strip().casefold()
        except Exception:
            paid = ""
        value = rows[r - 2][v] if r - 2 < len(rows) else None
        if paid == "no" and isinstance(value, int | float) and value > 1000:
            want.add(r)
        fill = ws.cell(r, 1).fill
        colour = str(getattr(getattr(fill, "fgColor", None), "rgb", "") or "")
        if fill is not None and fill.fill_type == "solid" and colour[-6:].upper() not in ("000000", "FFFFFF", ""):
            got.add(r)
    if not got:
        return ["nothing was highlighted"]
    if got != want:
        return [f"highlighted {len(got)} rows, should be {len(want)} ({len(got - want)} wrong, {len(want - got)} missed)"]
    return []


def check_chart(path: Path, right: dict[str, Any]) -> list[str]:
    from openpyxl import load_workbook

    wb = load_workbook(path)
    charts = sum(len(getattr(w, "_charts", [])) for w in wb.worksheets)
    return [] if charts else ["no chart in the saved file"]


def check_sort(path: Path, right: dict[str, Any]) -> list[str]:
    _, _, heads, rows, _ = table(path)
    i = col(heads, "Revenue")
    if i is None:
        return ["no Revenue column"]
    vals = [float(r[i]) for r in orders(rows) if isinstance(r[i], int | float)]
    if len(vals) < 240:
        return [f"only {len(vals)} rows have a worked-out Revenue after the sort"]
    if vals != sorted(vals, reverse=True):
        return ["the rows are not in order of Revenue, biggest first"]
    return []


TASKS: list[dict[str, Any]] = [
    {"id": 1, "task": "Add a Revenue column: units times unit price, less the discount.", "start": "bare", "check": check_revenue},
    {"id": 2, "task": "Add a totals row under the Revenue column.", "start": "full", "check": check_totals},
    {"id": 3, "task": "Remove the duplicate orders.", "start": "full", "check": check_dedupe},
    {"id": 4, "task": "Clean up the Region column so each region is written one way.", "start": "full", "check": check_regions},
    {"id": 5, "task": "Highlight every unpaid order over $1,000 in red.", "start": "full", "check": check_highlight},
    {"id": 6, "task": "Make a chart of revenue by month.", "start": "full", "check": check_chart},
    {"id": 7, "task": "Sort the orders by Revenue, biggest first.", "start": "full", "check": check_sort},
]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="")
    ap.add_argument("--repeats", type=int, default=1)
    args = ap.parse_args()

    from otto.config import load_dotenv
    from otto.llm.base import Message

    load_dotenv()
    from pyxi.agents.jobs import UNTRUSTED_RULE
    from pyxi.agents.ledger import run_ledger
    from pyxi.config import PyxiSettings
    from pyxi.llm import make_llm

    todo = [t for t in TASKS if not args.ids or t["id"] in {int(x) for x in args.ids.split(",")}]
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        full, right = make_sales(base)
        from openpyxl import load_workbook

        bare = base / "sales-test.xlsx"
        wb = load_workbook(full)
        wb["Orders"].delete_cols(TOTAL_COLS)
        wb.save(bare)
        settings = PyxiSettings(data_dir=base / "data")
        llm = make_llm(settings, model=settings.job_model)
        print(f"{len(todo)} tasks x {args.repeats}, model {llm.model}")
        for t in todo:
            for n in range(args.repeats):
                work = base / f"t{t['id']}_{n}"
                work.mkdir()
                src = work / (bare.name if t["start"] == "bare" else "sales-test.xlsx")
                shutil.copy(bare if t["start"] == "bare" else full, src)
                cost = 0.0

                async def ask(system: str, prompt: str) -> tuple[str, float]:
                    nonlocal cost
                    r = await llm.complete(system=system + UNTRUSTED_RULE, messages=[Message.user(prompt)], max_tokens=8000)
                    cost += float(r.usage.cost_usd or 0)
                    return r.text, float(r.usage.cost_usd or 0)

                started = time.time()
                why: list[str] = []
                summary = ""
                try:
                    res = await run_ledger(t["task"], files=[str(src)], google=None, google_refs=[], live=[], ask=ask)
                    summary = res.summary
                    if not res.outputs:
                        why.append(f"nothing was saved: {res.summary[:200]} | {'; '.join(res.problems)[:300]}")
                    else:
                        why += t["check"](Path(res.outputs[0]), right)
                        if res.problems:
                            why.append("Ledger reported: " + "; ".join(res.problems)[:300])
                except Exception as exc:
                    why.append(f"it failed: {type(exc).__name__}: {str(exc)[:300]}")
                results.append({"id": t["id"], "task": t["task"], "ok": not why, "problems": why, "summary": summary, "secs": round(time.time() - started, 1), "cost_usd": round(cost, 4)})
                r = results[-1]
                print(f"{'ok  ' if r['ok'] else 'FAIL'} {r['id']} {r['task']} ({r['secs']}s)")
                for p in r["problems"]:
                    print(f"     - {p[:400]}")
                if not r["ok"]:
                    print(f"     said: {summary[:200]}")
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / "latest.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    good = sum(1 for r in results if r["ok"])
    print(f"\n{good}/{len(results)} passed, ${sum(r['cost_usd'] for r in results):.2f} spent")


if __name__ == "__main__":
    asyncio.run(main())
