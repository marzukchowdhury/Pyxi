"""Pixel, Scribe and the map, 29 December: what was left out without a word."""

from __future__ import annotations

import csv
import json
from types import SimpleNamespace

import pytest
from openpyxl import Workbook, load_workbook
from PIL import Image

from pyxi.agents import pixel, scribe
from pyxi.agents.jobs import Job
from pyxi.agents.pixel_common import PixelError
from pyxi.companion import dining


def scan(path, n=3):
    pages = [Image.new("RGB", (40, 60), (i * 60, 0, 0)) for i in range(n)]
    pages[0].save(path, save_all=True, append_images=pages[1:])
    return path


def animation(path, n=4):
    pages = [Image.new("RGB", (40, 60), (i * 60, 0, 0)) for i in range(n)]
    pages[0].save(path, save_all=True, append_images=pages[1:], duration=[50, 60, 70, 80], loop=0)
    return path


def test_every_page_of_a_scan_comes_out(tmp_path):
    got = pixel.run("convert_image", [scan(tmp_path / "fax.tiff")], {"format": "jpg"})
    assert [p.name for p in got.outputs] == ["fax page 1.jpg", "fax page 2.jpg", "fax page 3.jpg"]
    [small] = pixel.run("resize_image", [tmp_path / "fax.tiff"], {"percent": "50%"}).outputs
    with Image.open(small) as img:
        assert img.n_frames == 3 and img.size == (20, 30)
    [one] = pixel.run("convert_image", [scan(tmp_path / "one.tiff", 1)], {"format": "png"}).outputs
    assert one.name == "one.png"


def test_a_moving_picture_still_moves(tmp_path):
    src = animation(tmp_path / "wave.gif")
    [small] = pixel.run("resize_image", [src], {"width": "20px"}).outputs
    with Image.open(small) as img:
        assert img.n_frames == 4 and img.size == (20, 30) and img.info["duration"] == 50
    [webp] = pixel.run("convert_image", [src], {"format": "webp"}).outputs
    with Image.open(webp) as img:
        assert img.n_frames == 4
    still = pixel.run("convert_image", [src], {"format": "png"})
    assert len(still.outputs) == 1 and "its first picture" in still.summary


def test_sizes_the_way_people_write_them(tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (100, 50)).save(src)
    for options, size in (({"percent": "50%"}, (50, 25)), ({"percent": "50 percent"}, (50, 25)), ({"width": "1,000 px"}, (1000, 500)), ({"width": 40}, (40, 20))):
        [out] = pixel.run("resize_image", [src], options).outputs
        with Image.open(out) as img:
            assert img.size == size
    for bad in ({"width": "wide"}, {"width": "50%"}):
        with pytest.raises(PixelError, match="should be a number"):
            pixel.run("resize_image", [src], bad)


def book(path, formula="=SUM(B2:B3)"):
    wb = Workbook()
    for row in (["Item", "Cost"], ["Tea", 3.5], ["Milk", 2], ["Total", formula]):
        wb.active.append(row)
    wb.active["B4"].number_format = "0.00"
    wb.save(path)
    return path


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def test_a_total_excel_never_worked_out_is_in_the_csv(tmp_path):
    got = pixel.run("excel_to_csv", [book(tmp_path / "shop.xlsx")])
    assert rows(got.outputs[0]) == [["Item", "Cost"], ["Tea", "3.5"], ["Milk", "2"], ["Total", "5.5"]]
    assert "blank" not in got.summary
    odd = pixel.run("excel_to_csv", [book(tmp_path / "odd.xlsx", '=WEBSERVICE("x")')])
    assert rows(odd.outputs[0])[-1] == ["Total", ""] and "1 formula is blank" in odd.summary


def test_a_stray_control_character_does_not_stop_a_spreadsheet(tmp_path):
    src = tmp_path / "old.csv"
    src.write_bytes(b"Name,Note\nMina,ok\x0bfine\n")
    [out] = pixel.run("csv_to_excel", [src]).outputs
    assert load_workbook(out).active["B2"].value == "okfine"


# ------------------------------------------------------------------ Scribe
def test_a_long_days_notes_are_grouped_not_cut():
    notes = [scribe.Notes(f"Part {i}", summary=["word " * 400]) for i in range(9)]
    got = scribe.groups(notes, 5000)
    assert [n for g in got for n in g] == notes and all(len(g) >= 2 for g in got[:-1])
    huge = [scribe.Notes("x", summary=["y" * 9000]) for _ in range(5)]
    assert [len(g) for g in scribe.groups(huge, 5000)] == [2, 2, 1]  # always fewer than before


async def test_every_part_of_a_long_recording_reaches_the_notes(tmp_path, monkeypatch):
    class LLM:
        async def complete(self, *, system, messages, **k):
            text = str(messages[0])
            if scribe.MERGE in system:
                reply = "sorry"  # putting them together never comes out
            elif "Part 2 of" in text:
                reply = "not json"
            else:
                n = text.split("Part ")[1].split(" of")[0]
                reply = json.dumps({"title": f"Day {n}", "summary": [f"Heard {n}."], "decisions": [f"Decided {n}"], "actions": []})
            return SimpleNamespace(text=reply, usage=SimpleNamespace(cost_usd=0.001))

    async def heard(*a, **k):
        return [scribe.Segment(i, i + 1, f"word {i}") for i in range(4)]

    async def status(*a): ...

    monkeypatch.setattr(scribe, "transcribe", heard)
    monkeypatch.setattr(scribe, "parts", lambda lines: ["a", "b", "c", "d"])
    monkeypatch.setattr(scribe, "out_dir", lambda: tmp_path / "out")
    src = tmp_path / "day.mp3"
    src.write_bytes(b"x")
    job = Job(agent_id="scribe", agent_name="Scribe", role="meetings", task="notes", files=[str(src)])
    await scribe.run(SimpleNamespace(stt=object(), _status=status, llm_factory=lambda a: LLM()), job, SimpleNamespace())
    assert job.status == "done" and "part 2 of 4 didn't come out" in job.summary and "part 2 of 4" in job.data["body"]
    notes = next(p for p in (tmp_path / "out").iterdir() if p.name.endswith("notes.md")).read_text(encoding="utf-8")
    assert [f"- Decided {n}" in notes for n in (1, 3, 4)] == [True] * 3


# ------------------------------------------------------------------ the map
@pytest.fixture
def the_map(monkeypatch):
    asked = []
    known = {("V6B 1A1", "ca"): "Vancouver", ("Vancouver", "ca"): "Vancouver", ("90210", "us"): "Los Angeles", ("SW1A", "gb"): "London", ("V6B", None): "Constanta", ("90210", None): "Berehove"}

    class Client:
        def __init__(self, **k): ...

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a): ...

        async def get(self, url, params):
            asked.append((params["q"], params.get("countrycodes")))
            town = known.get(asked[-1])
            rows = [{"lat": "1", "lon": "2", "addresstype": "postcode", "address": {"city": town, "country_code": "xx"}}] if town else []
            return SimpleNamespace(status_code=200, json=lambda: rows)

    async def no_wait(s): ...

    monkeypatch.setattr(dining.httpx, "AsyncClient", Client)
    monkeypatch.setattr(dining.asyncio, "sleep", no_wait)
    monkeypatch.setattr(dining, "_spots", {})
    return asked


@pytest.mark.parametrize(
    ("area", "here", "city"),
    [("V6B, Vancouver", "ca", "Vancouver"), ("V6B", "ca", None), ("V6B 1A1", "us", "Vancouver"), ("90210", "ca", "Los Angeles"), ("SW1A", "uk", "London")],
)
async def test_a_code_is_never_looked_up_in_another_country(the_map, area, here, city):
    got = await dining.spot(area, here)
    assert (got or {}).get("city") == city
    assert all(country for _, country in the_map if _ in ("V6B", "90210"))


def test_whose_code_it_is():
    c = dining.code_country
    assert c("V6B 1A1", "us") == c("v6b", "ca") == "ca" and c("W1A", "gb") == c("SW1A 1AA", "ca") == "gb"
    assert c("90210", "us") == "us" and c("Kitsilano", "ca") is None and c("Vancouver, BC", "ca") is None


async def test_their_own_code_is_sent_as_its_district_and_falls_back_to_their_town(the_map, monkeypatch):
    from pyxi import booking

    monkeypatch.setattr(booking, "load", lambda d: {"postal_code": "V6B 9Z9", "city": "Vancouver"})
    brain = SimpleNamespace(_user_text="somewhere to eat near me", settings=SimpleNamespace(data_dir=None))
    assert await dining._where(brain, "v6b9z9") == ("V6B, Vancouver", True)

    async def stop(*a, **k):
        raise LookupError

    async def status(line):
        said.append(line)

    said: list[str] = []
    monkeypatch.setattr(dining, "nearby", stop)
    monkeypatch.setattr(dining, "guides", stop)
    monkeypatch.setattr(dining.answers, "country", lambda: "ca")
    brain._user_text = "somewhere to eat near V6B 9Z9"  # a code the map doesn't have
    with pytest.raises(LookupError):
        await dining.research(brain, {"what": "ramen", "budget": 0, "at": None, "near": "V6B 9Z9"}, status, [])
    assert said == ["Looking around Vancouver"]
