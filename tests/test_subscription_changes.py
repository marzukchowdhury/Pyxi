"""What changed about a subscription since its earlier receipts: a price that went up, and
receipts nobody opened. Made-up services and example.com addresses only."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

from pyxi.mailwatch import Subscription, find_subscriptions, subscriptions_report

NOW = datetime(2026, 11, 8, 9, 0)


def monthly(
    name: str, amounts: list[str], unread: list[bool] | None = None, newest: datetime = datetime(2026, 11, 6)
) -> list[dict[str, Any]]:
    """One receipt a month, newest first, on the 6th. ``amounts`` are as the receipt prints
    them ("CA$18.99"); ``unread`` gives each mail Gmail's flag, or leaves the key out."""
    mails = []
    year, month = newest.year, newest.month
    for i, amount in enumerate(amounts):
        mail: dict[str, Any] = {
            "id": f"{name}-{i}",
            "from": f"{name} <billing@{name.lower().replace(' ', '')}.example.com>",
            "subject": f"Your {name} receipt",
            "date": datetime(year, month, newest.day),
            "text": f"Thanks for your payment. {name} Monthly subscription. Total: {amount}",
            "links": [],
        }
        if unread is not None:
            mail["unread"] = unread[i]
        mails.append(mail)
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return mails


def only(mails: list[dict[str, Any]]) -> Subscription:
    subs = find_subscriptions(mails, NOW)
    assert len(subs) == 1, [s.line() for s in subs]
    return subs[0]


# ------------------------------------------------------------------ a price that went up


def test_a_price_that_rose_is_said_with_the_old_price_and_the_month():
    # New price since 6 March, three charges at the old one before that.
    s = only(monthly("Streamly", ["CA$18.99"] * 9 + ["CA$15.49"] * 3))
    assert (s.amount, s.was, s.rose_on, s.charges) == (18.99, 15.49, "2026-03-06", 12)
    assert s.rose
    assert s.line() == "Streamly: CA$18.99 a month, last charged 6 Nov, up from CA$15.49 in March"


def test_the_year_is_said_when_the_rise_was_in_another_year():
    s = only(monthly("Streamly", ["CA$18.99"] * 12 + ["CA$15.49"] * 2))
    assert s.rose_on == "2025-12-06"
    assert s.line().endswith(", up from CA$15.49 in December 2025")


def test_the_report_says_which_ones_went_up():
    one = monthly("Streamly", ["CA$18.99"] * 3 + ["CA$15.49"] * 3)
    two = monthly("Tunebox", ["CA$12.69"] * 2 + ["CA$10.99"] * 2)
    _, body, lines = subscriptions_report(find_subscriptions(one, NOW))
    assert "1 went up in price: Streamly (CA$15.49 to CA$18.99). I only see what sends a receipt" in body
    _, body, lines = subscriptions_report(find_subscriptions(one + two, NOW))
    assert (
        "2 went up in price: Streamly (CA$15.49 to CA$18.99) and Tunebox (CA$10.99 to CA$12.69). "
        "I only see what sends a receipt"
    ) in body
    assert any(line.endswith("up from CA$10.99 in October") for line in lines)
    three = monthly("Acme Cloud", ["CA$9.00"] * 2 + ["CA$8.00"] * 2)
    _, body, _ = subscriptions_report(find_subscriptions(one + two + three, NOW))
    assert (
        "3 went up in price: Streamly (CA$15.49 to CA$18.99), Tunebox (CA$10.99 to CA$12.69) "
        "and Acme Cloud (CA$8.00 to CA$9.00). "
    ) in body


def test_a_steady_price_says_nothing():
    s = only(monthly("Streamly", ["CA$15.49"] * 6))
    assert (s.was, s.rose_on, s.rose) == (0.0, "", False)
    assert s.line() == "Streamly: CA$15.49 a month, last charged 6 Nov"
    assert "went up" not in subscriptions_report(find_subscriptions(monthly("Streamly", ["CA$15.49"] * 6), NOW))[1]


def test_an_old_price_charged_only_once_is_not_a_rise():
    s = only(monthly("Streamly", ["CA$18.99", "CA$18.99", "CA$15.49"]))
    assert (s.was, s.rose_on) == (0.0, "")
    assert "up from" not in s.line()
    # One odd month among the old price does not count as that price twice either.
    s = only(monthly("Streamly", ["CA$18.99", "CA$15.49", "CA$7.00", "CA$15.49"]))
    assert s.was == 0.0


def test_amounts_that_change_every_time_are_not_a_rise():
    # A bill by use: the amount before the newest came twice, but most months differ.
    s = only(monthly("Acme Cloud", ["CA$41.10", "CA$30.00", "CA$30.00", "CA$25.00", "CA$36.50"]))
    assert s.amount == 41.10
    assert (s.was, s.rose_on) == (0.0, "")
    assert "up from" not in s.line()


def test_another_currency_is_not_a_rise():
    s = only(monthly("Streamly", ["CA$18.99", "CA$18.99", "US$15.49", "US$15.49", "US$15.49"]))
    assert (s.currency, s.was, s.rose_on) == ("CAD", 0.0, "")


def test_a_cheaper_price_or_a_few_cents_more_is_not_a_rise():
    assert only(monthly("Streamly", ["CA$12.99"] * 2 + ["CA$15.49"] * 3)).was == 0.0
    assert only(monthly("Streamly", ["CA$15.60"] * 2 + ["CA$15.49"] * 3)).was == 0.0  # under 2 percent


def test_a_rise_is_only_said_of_a_subscription_with_a_rhythm():
    base = dict(service="Streamly", amount=18.99, currency="CAD", last_charged="2026-11-06", charges=4,
                email_id="", email_subject="", was=15.49, rose_on="2026-03-06")
    assert "up from" not in Subscription(cadence="once", **base).line()
    assert "up from" not in Subscription(cadence="monthly", kind="bill", **base).line()
    assert "up from CA$15.49 in March" in Subscription(cadence="monthly", **base).line()


# ------------------------------------------------------------------ receipts nobody opened


def test_unopened_counts_back_from_the_newest_to_the_first_one_read():
    s = only(monthly("Acme Cloud", ["CA$9.00"] * 6, unread=[True, True, True, True, False, True]))
    assert s.unopened == 4
    assert s.line() == "Acme Cloud: CA$9.00 a month, last charged 6 Nov, you haven't opened its last 4 receipts"
    # The newest was read: nothing in a row, however many older ones were not.
    s = only(monthly("Acme Cloud", ["CA$9.00"] * 6, unread=[False, True, True, True, True, True]))
    assert s.unopened == 0
    assert "opened" not in s.line()


def test_the_report_says_which_ones_may_be_forgotten():
    mails = monthly("Acme Cloud", ["CA$9.00"] * 6, unread=[True, True, True, True, False, False])
    mails += monthly("Streamly", ["CA$15.49"] * 4, unread=[False] * 4)
    _, body, _ = subscriptions_report(find_subscriptions(mails, NOW))
    assert (
        "You may have forgotten 1: Acme Cloud (its last 4 receipts are unopened). "
        "I only see what sends a receipt"
    ) in body
    assert "unused" not in body.lower()


def test_three_unopened_is_said_and_two_is_not():
    three = find_subscriptions(monthly("Acme Cloud", ["CA$9.00"] * 5, unread=[True, True, True, False, False]), NOW)
    assert three[0].unopened == 3 and three[0].maybe_forgotten
    assert "its last 3 receipts are unopened" in subscriptions_report(three)[1]
    two = find_subscriptions(monthly("Acme Cloud", ["CA$9.00"] * 5, unread=[True, True, False, False, False]), NOW)
    assert two[0].unopened == 2 and not two[0].maybe_forgotten
    assert "opened" not in two[0].line()
    assert "forgotten" not in subscriptions_report(two)[1]


def test_two_charges_are_too_few_to_say_it():
    s = only(monthly("Acme Cloud", ["CA$9.00"] * 2, unread=[True, True]))
    assert (s.unopened, s.charges, s.maybe_forgotten) == (2, 2, False)
    base = dict(service="Acme Cloud", amount=9.0, currency="CAD", cadence="monthly",
                last_charged="2026-11-06", email_id="", email_subject="", unopened=3)
    assert not Subscription(charges=2, **base).maybe_forgotten
    assert Subscription(charges=3, **base).maybe_forgotten
    assert not Subscription(charges=3, kind="bill", **base).maybe_forgotten


def test_mail_that_does_not_say_counts_as_read():
    s = only(monthly("Acme Cloud", ["CA$9.00"] * 5))
    assert s.unopened == 0
    assert "opened" not in s.line()
    assert "forgotten" not in subscriptions_report(find_subscriptions(monthly("Acme Cloud", ["CA$9.00"] * 5), NOW))[1]
    # Two unread, then one without the key: the count stops there.
    mails = monthly("Acme Cloud", ["CA$9.00"] * 5, unread=[True] * 5)
    del mails[2]["unread"]
    assert only(mails).unopened == 2


def test_a_second_mail_about_the_same_charge_that_was_opened_counts():
    mails = monthly("Acme Cloud", ["CA$9.00"] * 4, unread=[True] * 4)
    twin = dict(mails[0], id="twin", date=mails[0]["date"] - timedelta(days=1), unread=False)
    s = only([*mails, twin])
    assert (s.charges, s.unopened) == (4, 0)


def test_both_can_be_said_of_one_subscription():
    s = only(monthly("Streamly", ["CA$18.99"] * 3 + ["CA$15.49"] * 3, unread=[True] * 3 + [False] * 3))
    assert s.line() == (
        "Streamly: CA$18.99 a month, last charged 6 Nov, up from CA$15.49 in September, "
        "you haven't opened its last 3 receipts"
    )


def test_saved_subscriptions_from_before_still_load():
    old = asdict(only(monthly("Streamly", ["CA$15.49"] * 3)))
    for key in ("was", "rose_on", "unopened"):
        del old[key]
    s = Subscription(**old)
    assert (s.was, s.rose_on, s.unopened) == (0.0, "", 0)
    assert s.line() == "Streamly: CA$15.49 a month, last charged 6 Nov"
