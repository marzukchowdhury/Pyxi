"""The page's own words decide whether an approved send went in (agents/sent_check.py)."""

import asyncio
from pathlib import Path

from pyxi.agents import sent_check
from pyxi.agents.sent_check import sentence, went_in


def test_thank_you_page_counts_as_sent():
    page = "Schedule an Appointment\nThanks for contacting us! We will get in touch with you shortly.\nFooter"
    assert sentence(page) == "Thanks for contacting us! We will get in touch with you shortly."


def test_form_intro_is_not_a_confirmation():
    # The form's own promise, shown before anything is sent.
    page = "To request appointment availability, please fill out the form below.\nOur coordinator will contact you to confirm your appointment."
    assert sentence(page) == ""


def test_form_still_complaining_is_not_sent():
    page = "Thanks for contacting us\nThere was a problem with your submission. This field is required."
    assert sentence(page) == ""


def test_other_confirmations():
    assert sentence("Your request has been received.")
    assert sentence("Booking confirmed. Confirmation number: AB12CD")
    assert sentence("Message sent successfully")
    assert sentence("Please send us a message") == ""
    assert sentence("Your message was sent.")


def test_later_screen_wins_over_stale_first(monkeypatch):
    # Live: the first screen after the click still showed the old error; the next had the thank-you.
    pages = {
        "a.jpg": "First Name\nThis field is required.\nSUBMIT",
        "b.jpg": "Thanks for contacting us! We will get in touch with you shortly.",
    }
    monkeypatch.setattr(sent_check, "_read", lambda p: pages[p.name])
    said = asyncio.run(went_in([Path("a.jpg"), Path("b.jpg")], []))
    assert said.startswith("Thanks for contacting us")


def test_falls_back_to_quoted_tool_report(monkeypatch):
    monkeypatch.setattr(sent_check, "_read", lambda p: "")
    said = asyncio.run(went_in([], ['Page shows "Your appointment request was received, thank you"']))
    assert "received" in said
    assert asyncio.run(went_in([], ["clicked Submit"])) == ""
