"""Fields the redrawn cards read, each additive (an overlay that does not know one is
unaffected): where a place's words are on screen and where its card goes; a ranking point's
focus, value and unit; a worked answer's cautions as a list and its headline number."""

from __future__ import annotations

from openpyxl import Workbook

from conftest import fake_context
from pyxi.companion import notes, pages, places, sheetsource, specialists
from pyxi.screen.ocr import TextLine
from test_answer_card import make_brain


async def test_a_place_carries_where_its_words_are_and_the_card_where_it_goes(settings, monkeypatch):
    brain, rec = make_brain(settings)
    ctx = fake_context(app="firefox.exe", title="breakfast - Maps")
    ctx.text = [TextLine("Maple Diner", (120, 300, 180, 24)), TextLine("Harbour Cafe", (120, 420, 190, 24))]
    brain._ctx = ctx

    async def still_there(ctx, args, rect):
        return (args["quote"] != "Harbour Cafe", None)  # the second has scrolled away since the look

    monkeypatch.setattr(brain, "_as_it_is_now", still_there)
    pages.record(brain, "https://maps.example.com/search/breakfast", "Maple Diner\nHarbour Cafe\nCorner Bakery", "tab")
    args = {"title": "Breakfast near you", "places": [{"name": "Maple Diner", "quote": "Maple Diner"}, {"name": "Harbour Cafe", "quote": "Harbour Cafe"}, {"name": "Corner Bakery"}]}
    assert await places.handle(brain, "show_places", args) is None
    card = rec.of("places")[0]["card"]
    first, second, third = card["places"]
    assert first["rect"] == [120, 300, 180, 24] and first["quote"] == "Maple Diner"
    assert "rect" not in second and second["quote"] == "Harbour Cafe"  # gone from the screen: no stale rect
    assert "rect" not in third
    assert isinstance(card["place"], list) and len(card["place"]) == 2 and all(isinstance(v, int) for v in card["place"])
    # Nothing found on screen: neither field is sent.
    brain._ctx = None
    assert await places.handle(brain, "show_places", {"title": "x", "places": [{"name": "Maple Diner", "quote": "Maple Diner"}]}) is None
    bare = rec.of("places")[-1]["card"]
    assert "place" not in bare and "rect" not in bare["places"][0]


def test_a_ranking_point_carries_its_focus_value_and_unit():
    ctx = fake_context()
    args = {
        "title": "Revenue by region",
        "items": [
            {"text": "West: CA$2,130", "focus": True, "value": 2130, "unit": "CA$"},
            {"text": "North: CA$1,260", "value": 1260.0, "unit": "CA$"},
            {"text": "A plain point", "value": "lots", "focus": "yes"},
        ],
    }
    card = notes.build_card(ctx, args)
    a, b, c = (it.model_dump() for it in card.items)
    assert (a["focus"], a["value"], a["unit"]) == (True, 2130.0, "CA$")
    assert (b["focus"], b["value"], b["unit"]) == (False, 1260.0, "CA$")
    assert (c["focus"], c["value"], c["unit"]) == (False, None, None)  # only what is really a number


async def test_a_worked_answer_sends_its_cautions_as_a_list_and_its_number_on_its_own(settings, tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Region", "Revenue"])
    for row in (("West", 540), ("East", 756), ("West", 1590), ("West", 1590)):
        ws.append(list(row))
    path = tmp_path / "orders.xlsx"
    wb.save(path)
    brain, rec = make_brain(settings)
    await sheetsource.answer(brain, path, path.name, {"op": "sum", "value": "Revenue", "by": "Region", "top": 1})
    [notice] = [e for e in rec.of("job_ready") if e["job_id"] == "sheet-answer"]
    assert notice["figure"] == "3,720" and notice["title"].endswith("with 3,720.")
    assert notice["notes"] and "exact repeat" in notice["notes"][0]
    assert notice["notes"][0] in notice["body"]  # the body is as it was, for an older card
    # The bill: the same two fields.
    out = await specialists.handle(brain, "split_bill", {"people": ["Sam", "Alex"], "items": [{"name": "Pizza", "price": 30}], "currency": "$"})
    assert out.startswith("split_bill: done")
    [bill] = [e for e in rec.of("job_ready") if e["job_id"] == "split-bill"]
    assert isinstance(bill["notes"], list) and bill["body"]
    assert bill.get("figure", "").startswith("$") or "figure" not in bill
    # Any other notice has no figure at all.
    await brain._notify("job_x", ok=True, title="Done", body="Renamed 3 files.")
    assert "figure" not in rec.of("job_ready")[-1]
