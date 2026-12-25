"""``invoice``: an invoice (or a quote, an estimate, a receipt) ready to send, on one designed page.

Live, 24 December: "make me an invoice for Maple & Finch, 6 hours of design at $65 an hour and a
$210 newsletter setup, due in 14 days" came back as four plain rows, its prices off the printed
page. The model says who it is for and what is on it; the page and every sum are made here, as
live formulas, so a changed quantity changes the total.
"""

from __future__ import annotations

import re
from typing import Any

MOST_ITEMS = 60


class NoInvoice(ValueError):
    """What is missing, in words the model can act on."""


def _lines(v: Any) -> list[str]:
    if isinstance(v, dict):
        v = [v.get("name"), *(x for k, x in v.items() if k != "name")]
    parts = v if isinstance(v, list) else str(v or "").split("\n")
    return [" ".join(str(p).split())[:90] for p in parts if p not in (None, "") and str(p).strip()][:7]


def _figure(v: Any) -> float | None:
    if isinstance(v, bool) or v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"(?i)(?:ca|us|au|nz)?[$€£¥]|[,\s]|cad|usd|eur|gbp", "", str(v))
    try:
        return float(s)
    except ValueError:
        return None


def items_of(op: dict[str, Any]) -> list[tuple[str, float, float, str]]:
    out = []
    given = op.get("items") or op.get("lines") or []
    for i, it in enumerate(given if isinstance(given, list) else [], 1):
        if isinstance(it, list):
            it = dict(zip(("what", "qty", "rate", "unit"), it, strict=False))
        if not isinstance(it, dict):
            continue
        what = " ".join(str(it.get("what") or it.get("description") or it.get("item") or "").split())
        qty = _figure(it.get("qty", it.get("quantity", 1)))
        rate = _figure(it.get("rate", it.get("price", it.get("amount"))))
        if not what or rate is None:
            raise NoInvoice(f"invoice: line {i} needs what it is for and its rate as a number.")
        out.append((what[:160], 1.0 if qty is None else qty, rate, str(it.get("unit") or "")[:14]))
    if not out:
        raise NoInvoice('invoice needs items: [{"what": "Design", "qty": 6, "unit": "hours", "rate": 65}].')
    return out[:MOST_ITEMS]


def write(ws: Any, op: dict[str, Any], look: Any) -> str:
    """The page. Columns: what, quantity, rate, amount. Returns what to say it came to."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.properties import PageSetupProperties

    items = items_of(op)
    kind = (" ".join(str(op.get("kind") or "Invoice").split()) or "Invoice")[:20]
    sign = next((s for s in re.findall(r"(?:[A-Z]{2})?[$€£¥]", str(op.get("money") or ""))), "$")
    shape = f'"{sign}"#,##0.00' if len(sign) > 1 else f"{sign}#,##0.00"
    soft, dark = PatternFill("solid", fgColor=look.soft), PatternFill("solid", fgColor=look.ink)
    thin, thick = Side(style="thin", color=look.rule), Side(style="medium", color=look.accent)
    ws.sheet_view.showGridLines = False
    for letter, width in zip("ABCD", (46, 15, 17, 19), strict=True):
        ws.column_dimensions[letter].width = width

    def put(at: str, v: Any, *, size: float = 11, bold: bool = False, color: str = "", right: bool = False, wrap: bool = False) -> Any:
        cell = ws[at]
        cell.value = v
        cell.font = Font(size=size, bold=bold, color=color or look.ink)
        cell.alignment = Alignment(horizontal="right" if right else "left", vertical="center", indent=1, wrap_text=wrap)
        return cell

    for c in "ABCD":
        ws[f"{c}1"].fill = ws[f"{c}2"].fill = dark
        ws[f"{c}2"].border = Border(bottom=thick)
    sender = _lines(op.get("from"))
    ws.merge_cells("A1:B2")
    put("A1", kind.upper(), size=26, bold=True, color="FFFFFF")
    ws.merge_cells("C1:D2")
    put("C1", sender[0] if sender else "", size=14, bold=True, color="FFFFFF", right=True)
    ws.row_dimensions[1].height, ws.row_dimensions[2].height = 27, 27
    ws.row_dimensions[3].height = 14

    r = 4
    facts = [(label, " ".join(str(op.get(key) or "").split())) for label, key in ((f"{kind} no.", "number"), ("Date", "date"), ("Due" if kind.lower() != "quote" else "Valid until", "due"))]
    facts = [(a, b) for a, b in facts if b]
    to = _lines(op.get("to"))
    put(f"A{r}", "BILL TO" if kind.lower() not in ("quote", "estimate") else "FOR", size=9, bold=True, color=look.muted)
    for i in range(max(len(to), len(facts) - 1, 1)):
        if i < len(to):
            put(f"A{r + 1 + i}", to[i], size=13 if i == 0 else 11, bold=i == 0)
        ws.row_dimensions[r + 1 + i].height = 20
    for i, (label, said) in enumerate(facts):
        put(f"C{r + i}", label, color=look.muted, right=True)
        put(f"D{r + i}", said, bold=True, right=True)
    r += max(len(to), len(facts) - 1, 1) + 1
    if len(sender) > 1:
        put(f"A{r + 1}", "FROM", size=9, bold=True, color=look.muted)
        for i, line in enumerate(sender[1:], r + 2):
            put(f"A{i}", line)
        r += len(sender) + 1
    r += 1

    head = r
    for c, v in zip("ABCD", ("What it is for", "Quantity", "Rate", "Amount"), strict=True):
        put(f"{c}{r}", v, bold=True, color="FFFFFF", right=c != "A").fill = dark
    ws.row_dimensions[r].height = 27
    for n, (what, qty, rate, unit) in enumerate(items):
        r += 1
        put(f"A{r}", what, wrap=True)
        put(f"B{r}", int(qty) if qty.is_integer() else qty, right=True).number_format = ("#,##0" if qty.is_integer() else "#,##0.00") + (f' "{unit.replace(chr(34), "")}"' if unit else "")
        put(f"C{r}", int(rate) if rate.is_integer() else rate, right=True).number_format = shape
        put(f"D{r}", f"=B{r}*C{r}", right=True).number_format = shape
        ws.row_dimensions[r].height = 9 + 15.5 * -(-len(what) // 44)
        for c in "ABCD":
            ws[f"{c}{r}"].border = Border(bottom=thin)
            if n % 2:
                ws[f"{c}{r}"].fill = soft
    first, last = head + 1, r
    total = sum(q * p for _, q, p, _ in items)
    r += 1
    ws.row_dimensions[r].height = 10
    due = f"=SUM(D{first}:D{last})"
    tax = op.get("tax")
    rate = _figure(tax.get("rate")) if isinstance(tax, dict) else None
    paid = _figure(op.get("paid"))
    if rate or paid:
        r += 1
        put(f"C{r}", "Subtotal", right=True, color=look.muted)
        put(f"D{r}", due, right=True).number_format = shape
        due, sub = f"=D{r}", r
        if rate:
            share = rate / 100 if rate >= 1 else rate
            r += 1
            put(f"C{r}", f"{str(tax.get('name') or 'Tax')[:14]} {share * 100:g}%", right=True, color=look.muted)
            put(f"D{r}", f"=ROUND(D{sub}*{share:g},2)", right=True).number_format = shape
            due, total = f"=D{sub}+D{r}", total + round(total * share, 2)
        if paid:
            r += 1
            put(f"C{r}", "Already paid", right=True, color=look.muted)
            put(f"D{r}", -paid, right=True).number_format = shape
            due, total = f"{due}+D{r}", total - paid
    r += 1
    named = {"quote": "Total", "estimate": "Total", "receipt": "Paid"}.get(kind.lower(), "Total due")
    put(f"C{r}", named, size=13, bold=True, right=True)
    put(f"D{r}", due, size=16, bold=True, right=True).number_format = shape
    ws.row_dimensions[r].height = 34
    for c in "CD":
        ws[f"{c}{r}"].fill, ws[f"{c}{r}"].border = soft, Border(top=thick)
    notes = _lines(op.get("notes") or op.get("pay"))
    if notes:
        r += 2
        put(f"A{r}", "NOTES" if op.get("notes") else "HOW TO PAY", size=9, bold=True, color=look.muted)
        for line in notes:
            r += 1
            ws.merge_cells(f"A{r}:D{r}")
            put(f"A{r}", line, wrap=True)
            ws.row_dimensions[r].height = 7 + 15.5 * -(-len(line) // 90)
    ws.print_area = f"A1:D{r}"
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.print_options.horizontalCentered = True
    return f"{sign}{total:,.2f}"
