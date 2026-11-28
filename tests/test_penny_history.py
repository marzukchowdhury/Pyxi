"""Penny's longer questions: one merchant over the years, the merchants ranked, and the
working that goes with every total (agents/penny_history.py)."""

from __future__ import annotations

from datetime import datetime

import pytest
from openpyxl import load_workbook

from pyxi.agents import penny_history as hist
from pyxi.agents.penny import Receipt
from pyxi.mailwatch import Fetched

NOW = datetime(2026, 11, 28, 12, 0)


def r(day: str, merchant: str, amount: float, currency: str = "CAD", category: str = "Transport") -> Receipt:
    return Receipt(day, merchant, amount, currency, category, f"Your {merchant} receipt")


# ---------------------------------------------------------------------------- the period
def test_the_period_is_read_from_their_words():
    assert hist.span("", NOW) == (None, datetime(2026, 12, 1), "so far")
    assert hist.span("all time", NOW)[0] is None
    assert hist.span("since 2021", NOW) == (datetime(2021, 1, 1), datetime(2026, 12, 1), "since 2021")
    assert hist.span("2024", NOW) == (datetime(2024, 1, 1), datetime(2025, 1, 1), "in 2024")
    assert hist.span("last 2 years", NOW)[:2] == (datetime(2024, 1, 1), datetime(2026, 12, 1))
    assert hist.span("2022 to 2023", NOW) == (datetime(2022, 1, 1), datetime(2024, 1, 1), "from 2022 to 2023")
    assert hist.span("this year", NOW) == (datetime(2026, 1, 1), datetime(2026, 12, 1), "in 2026")
    assert hist.span("October", NOW) == (datetime(2026, 10, 1), datetime(2026, 11, 1), "in October")


def test_a_long_stretch_is_searched_a_year_or_a_month_at_a_time():
    years = hist.pieces(datetime(2024, 1, 1), datetime(2026, 12, 1), NOW, by="year")
    assert years == [
        (datetime(2026, 1, 1), datetime(2026, 12, 1)),
        (datetime(2025, 1, 1), datetime(2026, 1, 1)),
        (datetime(2024, 1, 1), datetime(2025, 1, 1)),
    ]
    months = hist.pieces(datetime(2026, 9, 1), datetime(2026, 12, 1), NOW, by="month")
    assert [a.month for a, _ in months] == [11, 10, 9]
    # No start: ten years back, and never further.
    assert hist.pieces(None, datetime(2026, 12, 1), NOW, by="year")[-1][0] == datetime(2016, 1, 1)


# ---------------------------------------------------------------------------- one merchant
def test_whose_receipt_it_is():
    assert hist.is_from(r("2026-01-02", "Uber", 10), "uber")
    assert hist.is_from(r("2026-01-02", "Uber Eats", 10), "Uber")  # they said Uber: both
    assert not hist.is_from(r("2026-01-02", "Uber", 10), "Uber Eats")  # they said Eats: only that
    assert hist.is_from(r("2026-01-02", "Best Buy", 10), "bestbuy")
    assert not hist.is_from(r("2026-01-02", "Lyft", 10), "Uber")
    assert not hist.is_from(r("2026-01-02", "Uber", 10), "")


def test_years_are_set_against_the_year_before_fairly():
    rs = [
        r("2023-06-10", "Uber", 100),  # the first year began in June
        r("2023-09-10", "Uber", 100),
        r("2024-03-01", "Uber", 300),
        r("2025-02-01", "Uber", 200),
        r("2025-12-20", "Uber", 400),  # after 28 November: not in "the same months"
        r("2026-05-01", "Uber", 150),
    ]
    rows = hist.by_year(rs, NOW)
    assert [(y.year, y.total, y.count) for y in rows] == [(2023, 200, 2), (2024, 300, 1), (2025, 600, 2), (2026, 150, 1)]
    assert rows[0].partial == "from June" and rows[0].change is None
    assert rows[1].change == pytest.approx(50.0) and "began in June" in rows[1].against
    assert rows[2].change == pytest.approx(100.0) and rows[2].against == ""
    # 2026 so far against 2025 up to 28 November (200), not against all of 2025 (600).
    assert rows[3].partial == "so far" and rows[3].change == pytest.approx(-25.0)
    assert rows[3].against == "against the same months of 2025"
    assert rows[3].line("CAD") == "2026 (so far): CA$150.00, -25.0% against the same months of 2025, 1 receipt"


def test_a_year_with_nothing_is_still_a_row():
    rows = hist.by_year([r("2023-01-05", "Uber", 50), r("2025-01-05", "Uber", 80)], NOW)
    assert [(y.year, y.total) for y in rows] == [(2023, 50), (2024, 0), (2025, 80)]
    assert rows[2].change is None  # nothing the year before to measure against


def test_the_card_for_one_merchant_adds_up_and_shows_its_working():
    rs = [
        r("2025-03-01", "Uber", 20.50),
        r("2025-07-01", "Uber Eats", 30.25, category="Eating out"),
        r("2026-02-01", "Uber", 40.00),
        r("2026-02-03", "Uber", -5.00, category="Refunds"),
        r("2026-04-01", "Uber", 12.00, currency="USD"),
    ]
    w = hist.working("mail", 9, rs)
    rep = hist.history_report("uber", rs, "since 2025", w, NOW)
    assert rep["title"] == "Uber: CA$85.75 since 2025"  # 20.50 + 30.25 + 40 - 5; the US$12 kept apart
    assert "Uber CA$55.50, Uber Eats CA$30.25" in rep["body"]
    assert "CA$5.00 of refunds are taken off" in rep["body"]
    assert "US$12.00 in other currencies" in rep["body"] or "12.00" in rep["body"]
    by_year, how = rep["card"]["sections"]
    assert by_year["heading"] == "By year" and by_year["lines"][0] == "2025 (from March): CA$50.75, 2 receipts"
    assert how["heading"] == "How I got this"
    assert how["lines"][0] == "Read 9 emails. 5 were charges or refunds I could add up."
    assert any("4 were not counted" in ln for ln in how["lines"])
    assert how["lines"][-1] == "I only see what sent a receipt to this mailbox."


def test_nothing_found_says_so_and_claims_no_total():
    rep = hist.history_report("Acme Cabs", [], "since 2021", hist.working("mail", 0, []), NOW)
    assert rep["title"] == "No Acme Cabs charges found" and rep["card"] is None
    assert "since 2021" in rep["body"]


# ---------------------------------------------------------------------------- top merchants
def test_merchants_are_ranked_and_the_rest_summed():
    rs = [r("2026-01-01", f"Shop {i:02d}", float(100 - i)) for i in range(12)]
    rs += [r("2026-02-01", "Shop 00", 50.0), r("2026-03-01", "Shop 05", -20.0, category="Refunds")]
    rep = hist.top_report(rs, "in 2026", hist.working("file", 14, rs, name="statement.csv"), NOW)
    total = sum(x.amount for x in rs)
    assert rep["title"] == f"CA${total:,.2f} spent in 2026"
    lines = rep["card"]["sections"][0]["lines"]
    assert lines[0].startswith("1. Shop 00: CA$150.00, ") and lines[0].endswith("2 charges")
    assert len(lines) == 11 and lines[-1].startswith("2 others: CA$")
    # Every merchant is in a line or in "others": the lines come to the total.
    assert rep["card"]["sections"][1]["lines"][0] == "Read 14 lines in statement.csv. 14 were charges or refunds I could add up."


# ---------------------------------------------------------------------------- the working
def test_the_working_says_what_was_missed():
    w = hist.working(
        "mail",
        40,
        [r("2024-01-05", "Uber", 10), r("2026-03-05", "Uber", 10)],
        gaps=((datetime(2024, 1, 1), datetime(2024, 6, 3)),),
        failed=2,
    )
    said = " ".join(w.lines(NOW))
    assert "The first is from 5 Jan 2024, the last from 5 Mar." in said
    assert "more mail than I could read for 1 Jan 2024 to 3 Jun 2024" in said
    assert "2 mails couldn't be fetched" in said
    assert "some are missing" in w.short(NOW) and "2 couldn't be read" in w.short(NOW)


def test_every_line_goes_into_a_workbook_that_adds_itself_up(tmp_path):
    rs = [r("2025-03-01", "Uber", 20.5), r("2026-02-01", "Uber", 40.0), r("2026-02-03", "Uber", 12.0, "USD")]
    path = hist.write_lines(rs, tmp_path, 'Uber since 2025: "all"')
    assert path.name == "Uber since 2025 all.xlsx"
    wb = load_workbook(path)
    rows = list(wb["Charges"].iter_rows(values_only=True))
    assert rows[0][:6] == ("Date", "Year", "Merchant", "Category", "Amount", "Currency")
    assert [row[4] for row in rows[1:]] == [20.5, 40.0, 12.0]
    years = list(wb["By year"].iter_rows(values_only=True))
    assert [(y[0], y[1]) for y in years[1:]] == [(2025, "CAD"), (2026, "CAD"), (2026, "USD")]
    assert str(years[1][2]).startswith("=SUMIFS(Charges!E2:E4")


# ---------------------------------------------------------------------------- the mail
class FakeGoogle:
    def __init__(self, by_year: dict[int, list[dict]], cut: set[int] = frozenset()) -> None:
        self.by_year, self.cut, self.asked = by_year, cut, []

    async def gmail_fetch(self, query: str, n: int) -> Fetched:
        year = int(query.split("after:")[1][:4])
        self.asked.append(year)
        out = Fetched(self.by_year.get(year, []))
        out.cut = year in self.cut
        return out


async def test_each_year_is_fetched_and_a_cut_year_is_named():
    def mail(i: str, day: datetime) -> dict:
        return {"id": i, "date": day}

    google = FakeGoogle(
        {2026: [mail("a", datetime(2026, 5, 1))], 2025: [mail("b", datetime(2025, 8, 9)), mail("a", datetime(2026, 5, 1))]},
        cut={2025},
    )
    parts = hist.pieces(datetime(2024, 1, 1), datetime(2026, 12, 1), NOW, by="year")
    got = await hist.fetch(google, lambda lo, hi: hist.merchant_query("Uber", lo, hi), parts)
    assert google.asked == [2026, 2025, 2024]
    assert [m["id"] for m in got] == ["a", "b"]  # the same mail from two searches counts once
    assert got.cut and got.gaps == [(datetime(2025, 1, 1), datetime(2025, 8, 9))]


async def test_all_time_stops_after_a_few_empty_years():
    google = FakeGoogle({2026: [{"id": "a", "date": datetime(2026, 5, 1)}]})
    parts = hist.pieces(None, datetime(2026, 12, 1), NOW, by="year")
    await hist.fetch(google, lambda lo, hi: hist.merchant_query("Uber", lo, hi), parts, stop_when_empty=True)
    assert google.asked == [2026, 2025, 2024, 2023]


def test_the_search_names_the_merchant_and_the_days():
    q = hist.merchant_query("Uber Eats", datetime(2025, 1, 1), datetime(2026, 1, 1))
    assert q == 'after:2025/01/01 before:2026/01/01 -category:promotions {from:"Uber Eats" subject:"Uber Eats"}'


# ---------------------------------------------------------------------------- the page
PAGE = """
Your trips
Nov 21, 2026
Maplewood Ave to Harbour St
CA$18.40
Nov 14
Airport to Maplewood Ave
You saved CA$3.00
CA$42.10
Nov 2, 2026
Harbour St to Pine Rd
Cancelled
CA$0.00
Oct 30, 2026
Pine Rd to Maplewood Ave
Receipt unavailable
2025-12-31
New Year's Eve ride
$27.00
"""


def test_charges_are_read_off_a_page_one_per_dated_entry():
    rows, lines, unread = hist.rows_on_page(PAGE, "Uber", NOW)
    assert [(x.day, x.amount, x.currency) for x in rows] == [
        ("2025-12-31", 27.0, "$"),
        ("2026-11-14", 42.10, "CAD"),  # the saving on the line before is not the fare
        ("2026-11-21", 18.40, "CAD"),
    ]
    assert unread == 1  # 30 October has a date and no amount; the cancelled one is left out
    assert rows[1].subject == "Airport to Maplewood Ave" and lines == 18


# ---------------------------------------------------------------------------- end to end
async def test_pyxi_hands_one_merchant_to_penny(settings, monkeypatch, tmp_path):
    from pyxi.agents import penny
    from pyxi.companion import specialists
    from test_mailwatch import connected, until
    from test_penny import NOW as EARLY_NOVEMBER
    from test_penny import mails

    monkeypatch.setattr(penny, "clock", lambda: EARLY_NOVEMBER)
    monkeypatch.setattr(penny, "out_dir", lambda: tmp_path / "Documents" / "Pyxi")
    brain, rec, _ = connected(settings, mails())
    out = await specialists.handle(brain, "money", {"action": "merchant", "merchant": "uber", "month": "this year"})
    assert out.startswith("Started job_") and "Penny" in out
    [ready] = await until(rec, "job_ready")
    # Three rides (22.10, 18.75, 12.40) and the Uber Eats order (34.20): "Uber" takes both.
    assert ready["ok"] and ready["title"] == "Uber: CA$87.45 in 2026"
    assert "Uber CA$53.25, Uber Eats CA$34.20" in ready["body"]
    assert ready["files"][0].endswith("Uber in 2026.xlsx") and "open" in ready["actions"]
    wb = load_workbook(ready["files"][0])
    assert sorted(row[4] for row in wb["Charges"].iter_rows(min_row=2, values_only=True)) == [12.4, 18.75, 22.1, 34.2]


async def test_pyxi_hands_the_ranking_to_penny(settings, monkeypatch, tmp_path):
    from pyxi.agents import penny
    from pyxi.companion import specialists
    from test_mailwatch import connected, until
    from test_penny import NOW as EARLY_NOVEMBER
    from test_penny import mails

    monkeypatch.setattr(penny, "clock", lambda: EARLY_NOVEMBER)
    monkeypatch.setattr(penny, "out_dir", lambda: tmp_path / "Documents" / "Pyxi")
    brain, rec, _ = connected(settings, mails())
    await specialists.handle(brain, "money", {"action": "top", "month": "October"})
    [ready] = await until(rec, "job_ready")
    # The same receipts the monthly summary totals (test_penny): the same total.
    assert ready["ok"] and ready["title"] == "CA$403.59 spent in October"
    assert ready["changes"][0].startswith("1. ")


async def test_a_company_is_asked_for_and_a_missing_file_is_said(settings):
    from pyxi.companion import specialists
    from test_mailwatch import connected

    brain, _, _ = connected(settings, [])
    assert "which company" in await specialists.handle(brain, "money", {"action": "merchant"})
    out = await specialists.handle(brain, "money", {"action": "top", "file": "C:/nowhere/statement.csv"})
    assert "there's no file" in out
    out = await specialists.handle(brain, "money", {"action": "top", "file": __file__})
    assert "isn't a statement Penny can read" in out


async def test_the_list_on_their_page_is_added_up(settings, monkeypatch, tmp_path):
    from pyxi.agents import penny
    from pyxi.companion import specialists, tabwork
    from test_mailwatch import connected, until

    monkeypatch.setattr(penny, "clock", lambda: NOW)
    monkeypatch.setattr(penny, "out_dir", lambda: tmp_path / "Documents" / "Pyxi")

    async def read_tab(brain, name, args):
        return "Address: https://rides.example.com/trips\n" + PAGE

    monkeypatch.setattr(tabwork, "handle", read_tab)
    brain, rec, _ = connected(settings, [])
    await specialists.handle(brain, "money", {"action": "merchant", "merchant": "Uber", "page": True})
    [ready] = await until(rec, "job_ready")
    assert ready["ok"] and ready["title"] == "Uber: CA$60.50 on this page"  # 18.40 + 42.10
    assert "US$27.00" in ready["body"] or "$27.00" in ready["body"]  # the plain-dollar ride, kept apart or merged


async def test_a_bill_is_split_in_code_and_shown_on_a_card(settings):
    from pyxi.companion import specialists
    from test_mailwatch import connected, until

    brain, rec, _ = connected(settings, [])
    out = await specialists.handle(
        brain,
        "split_bill",
        {
            "people": ["Sam", "Alex", "Priya"],
            "items": [
                {"name": "Pad thai", "price": 16.0, "who": ["Sam"]},
                {"name": "Green curry", "price": 18.0, "who": ["Alex"]},
                {"name": "Spring rolls", "price": 9.0},
            ],
            "tax": 4.3,
            "tip": 8.6,
            "paid_by": "Alex",
            "currency": "CA$",
        },
    )
    assert out.startswith("split_bill: done") and "CA$55.90 split between 3" in out
    [card] = await until(rec, "job_ready")
    assert card["title"] == "CA$55.90 split between 3" and "owes Alex" in card["body"]
    bad = await specialists.handle(brain, "split_bill", {"people": ["Sam"], "items": [{"name": "Tea", "price": 3}]})
    assert bad.startswith("split_bill: not done")


STATEMENT = """Account,Everyday card
Date,Description,Amount
2026-09-03,UBER *TRIP HELP.UBER.COM,-18.40
2026-09-14,NETFLIX.COM 866-579-7172,-18.99
2026-10-02,UBER *TRIP HELP.UBER.COM,-22.10
2026-10-09,HYDRO AUTOPAY,-96.20
2026-10-15,PAYMENT - THANK YOU,500.00
2026-10-20,UBER *TRIP HELP.UBER.COM REFUND,5.00
"""


async def test_a_statement_file_answers_the_same_questions_with_no_mailbox(settings, monkeypatch, tmp_path):
    from pyxi.agents import penny
    from pyxi.companion import specialists
    from test_mailwatch import connected, until

    monkeypatch.setattr(penny, "clock", lambda: NOW)
    monkeypatch.setattr(penny, "out_dir", lambda: tmp_path / "Documents" / "Pyxi")
    file = tmp_path / "card-october.csv"
    file.write_text(STATEMENT, encoding="utf-8")
    brain, rec, _ = connected(settings, [])
    brain.connectors.google.has_mail = lambda: False  # the shipped app: no mailbox to read
    await specialists.handle(brain, "money", {"action": "merchant", "merchant": "Uber", "file": str(file)})
    [ready] = await until(rec, "job_ready")
    assert ready["ok"] and ready["title"] == "Uber: $35.50 on this statement"  # 18.40 + 22.10 - 5.00
    await specialists.handle(brain, "money", {"action": "top", "file": str(file)})
    ranked = (await until(rec, "job_ready", 2))[-1]
    # The bill paid by autopay is spending; paying the card off is not.
    assert ranked["title"] == "$150.69 spent on this statement"
    assert ranked["changes"][0].startswith("1. Hydro")
    # With no mailbox and no file, they are told what would work instead of "connect Google".
    out = await specialists.handle(brain, "money", {"action": "top", "month": "this year"})
    assert "statement" in out and "not started" in out


async def test_a_statement_that_cant_be_read_says_why(settings, monkeypatch, tmp_path):
    from pyxi.agents import penny
    from pyxi.companion import specialists
    from test_mailwatch import connected, until

    monkeypatch.setattr(penny, "clock", lambda: NOW)
    file = tmp_path / "empty.csv"
    file.write_text("", encoding="utf-8")
    brain, rec, _ = connected(settings, [])
    await specialists.handle(brain, "money", {"action": "top", "file": str(file)})
    [ready] = await until(rec, "job_ready")
    assert not ready["ok"] and ready["title"] == "I couldn't read empty.csv" and ready["body"]
