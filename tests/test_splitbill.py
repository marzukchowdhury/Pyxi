"""Tests for the bill splitting arithmetic."""

from __future__ import annotations

import random

import pytest

from pyxi.companion.splitbill import Split, SplitError, money, split

TABLE = ["Sam", "Alex", "Priya"]


def _cents(amount: float) -> int:
    return round(amount * 100)


def _dinner(**extra: object) -> Split:
    """A small bill used by several tests. The subtotal is 43.00."""
    items = [
        {"name": "Pad thai", "price": 16.00, "who": ["Sam"]},
        {"name": "Curry", "price": 14.00, "who": ["Alex"]},
        {"name": "Spring rolls", "price": 9.00, "who": ["Sam", "Alex"]},
        {"name": "Coffee", "price": 4.00, "who": ["Priya"]},
    ]
    return split(items, TABLE, **extra)  # type: ignore[arg-type]


# Even splits and odd cents


def test_one_shared_item_with_an_odd_cent() -> None:
    result = split([{"name": "Pizza", "price": 10.01}], ["Sam", "Alex"])
    assert result.shares == {"Sam": 5.01, "Alex": 5.00}
    assert result.total == 10.01
    assert result.lines["Sam"] == ["Half of Pizza $5.01"]
    assert result.lines["Alex"] == ["Half of Pizza $5.00"]


def test_three_way_split_gives_the_spare_cent_to_the_first_person() -> None:
    result = split([{"name": "Pizza", "price": 10.00, "who": []}], TABLE)
    assert result.shares == {"Sam": 3.34, "Alex": 3.33, "Priya": 3.33}
    assert result.lines["Priya"] == ["A third of Pizza $3.33"]


def test_same_answer_every_run() -> None:
    first = split([{"name": "Pizza", "price": 10.00}], TABLE)
    second = split([{"name": "Pizza", "price": 10.00}], TABLE)
    assert first == second


# Own and shared items


def test_mixed_own_and_shared_items() -> None:
    result = _dinner()
    assert result.shares == {"Sam": 20.50, "Alex": 18.50, "Priya": 4.00}
    assert result.subtotal == 43.00
    assert result.total == 43.00
    assert result.lines["Sam"] == ["Pad thai $16.00", "Half of Spring rolls $4.50"]
    assert result.lines["Priya"] == ["Coffee $4.00"]
    assert result.owes == []
    assert result.note == ""


def test_qty_only_changes_the_label() -> None:
    result = split(
        [{"name": "Beer", "price": 12.00, "qty": 2, "who": ["Sam"]}, {"name": "Tea", "price": 3.00, "who": ["Alex"]}],
        ["Sam", "Alex"],
    )
    assert result.shares == {"Sam": 12.00, "Alex": 3.00}
    assert result.lines["Sam"] == ["Beer x2 $12.00"]


def test_negative_price_is_a_line_discount() -> None:
    result = split(
        [
            {"name": "Burger", "price": 12.00, "who": ["Sam"]},
            {"name": "Burger offer", "price": -2.00, "who": ["Sam"]},
            {"name": "Salad", "price": 8.00, "who": ["Alex"]},
        ],
        ["Sam", "Alex"],
    )
    assert result.shares == {"Sam": 10.00, "Alex": 8.00}
    assert result.lines["Sam"] == ["Burger $12.00", "Burger offer -$2.00"]


# Tax, tip and discount


def test_tax_and_tip_follow_what_each_person_had() -> None:
    items = [{"name": "Steak", "price": 30.00, "who": ["Sam"]}, {"name": "Coffee", "price": 10.00, "who": ["Alex"]}]
    result = split(items, ["Sam", "Alex"], tax=4.00, tip=6.00)
    assert result.shares == {"Sam": 37.50, "Alex": 12.50}
    assert result.total == 50.00
    assert result.lines["Sam"] == ["Steak $30.00", "Tax and tip $7.50"]
    assert result.lines["Alex"] == ["Coffee $10.00", "Tax and tip $2.50"]


def test_tax_leftover_cent_goes_to_the_largest_remainder() -> None:
    items = [{"name": "Tea", "price": 1.00, "who": ["Sam"]}, {"name": "Cake", "price": 2.00, "who": ["Alex"]}]
    result = split(items, ["Sam", "Alex"], tax=0.10)
    assert result.shares == {"Sam": 1.03, "Alex": 2.07}
    assert result.lines["Alex"] == ["Cake $2.00", "Tax $0.07"]


def test_tax_is_shared_evenly_when_the_items_come_to_nothing() -> None:
    items = [{"name": "Free sample", "price": 0.0}]
    result = split(items, ["Sam", "Alex"], tax=1.01)
    assert result.shares == {"Sam": 0.51, "Alex": 0.50}


def test_tip_percent_is_taken_on_the_items_before_tax() -> None:
    items = [{"name": "Steak", "price": 30.00, "who": ["Sam"]}, {"name": "Coffee", "price": 10.00, "who": ["Alex"]}]
    result = split(items, ["Sam", "Alex"], tax=4.00, tip_percent=20)
    assert result.tip == 8.00
    assert result.total == 52.00
    assert result.shares == {"Sam": 39.00, "Alex": 13.00}


def test_a_tip_amount_wins_over_tip_percent() -> None:
    items = [{"name": "Steak", "price": 30.00, "who": ["Sam"]}, {"name": "Coffee", "price": 10.00, "who": ["Alex"]}]
    result = split(items, ["Sam", "Alex"], tip=2.00, tip_percent=20)
    assert result.tip == 2.00
    assert result.lines["Sam"] == ["Steak $30.00", "Tip $1.50"]


def test_discount_is_shared_in_proportion() -> None:
    items = [{"name": "Steak", "price": 30.00, "who": ["Sam"]}, {"name": "Coffee", "price": 10.00, "who": ["Alex"]}]
    result = split(items, ["Sam", "Alex"], discount=4.00)
    assert result.shares == {"Sam": 27.00, "Alex": 9.00}
    assert result.discount == 4.00
    assert result.total == 36.00
    assert result.lines["Sam"] == ["Steak $30.00", "Discount -$3.00"]


# Shares always add up


def test_shares_add_up_to_the_total_for_many_bills() -> None:
    rng = random.Random(20261128)
    names = ["Sam", "Alex", "Priya", "Noor", "Tomas", "Lena"]
    for _ in range(60):
        people = names[: rng.randint(2, len(names))]
        items = []
        for n in range(rng.randint(1, 8)):
            who = rng.sample(people, rng.randint(0, len(people)))
            price = rng.randint(-300, 9999) / 100
            items.append({"name": f"Item {n}", "price": price, "who": who})
        result = split(
            items,
            people,
            tax=rng.randint(0, 1500) / 100,
            tip=rng.choice([0, rng.randint(0, 2000) / 100]),
            tip_percent=rng.choice([0, 12.5, 18, 20]),
            discount=rng.choice([0, rng.randint(0, 500) / 100]),
        )
        assert sum(_cents(s) for s in result.shares.values()) == _cents(result.total)
        assert _cents(result.total) == (
            _cents(result.subtotal) - _cents(result.discount) + _cents(result.tax) + _cents(result.tip)
        )
        assert list(result.shares) == people


def test_float_prices_do_not_drift() -> None:
    items = [{"name": f"Sweet {n}", "price": 0.10} for n in range(3)]
    result = split(items, ["Sam", "Alex"])
    assert result.total == 0.30
    assert result.shares == {"Sam": 0.15, "Alex": 0.15}


# Who owes whom


def test_who_owes_whom_with_a_payer() -> None:
    result = _dinner(paid_by=" alex ")
    assert result.owes == [("Sam", "Alex", 20.50), ("Priya", "Alex", 4.00)]
    assert result.body() == "Sam owes Alex $20.50. Priya owes Alex $4.00."


def test_owes_is_biggest_first_with_ties_in_table_order() -> None:
    items = [
        {"name": "Soup", "price": 5.00, "who": ["Sam"]},
        {"name": "Stew", "price": 9.00, "who": ["Alex"]},
        {"name": "Rice", "price": 5.00, "who": ["Priya"]},
        {"name": "Wine", "price": 20.00, "who": ["Noor"]},
    ]
    result = split(items, ["Sam", "Alex", "Priya", "Noor"], paid_by="Noor")
    assert result.owes == [("Alex", "Noor", 9.00), ("Sam", "Noor", 5.00), ("Priya", "Noor", 5.00)]


def test_body_without_a_payer_lists_each_share() -> None:
    assert _dinner().body() == "Sam $20.50, Alex $18.50, Priya $4.00."


def test_title_and_card_lines() -> None:
    result = _dinner()
    assert result.title() == "$43.00 split between 3"
    assert result.card_lines() == [
        "Sam $20.50",
        "  Pad thai $16.00",
        "  Half of Spring rolls $4.50",
        "Alex $18.50",
        "  Curry $14.00",
        "  Half of Spring rolls $4.50",
        "Priya $4.00",
        "  Coffee $4.00",
    ]


def test_currency_is_used_in_the_text() -> None:
    result = split([{"name": "Pizza", "price": 10.00}], ["Sam", "Alex"], currency="EUR", paid_by="Sam")
    assert result.title() == "10.00 EUR split between 2"
    assert result.body() == "Alex owes Sam 5.00 EUR."
    assert result.lines["Alex"] == ["Half of Pizza 5.00 EUR"]


# The mismatch note


def test_mismatch_note_when_the_receipt_total_differs() -> None:
    result = _dinner(total=45.00)
    assert result.note == (
        "The items come to $43.00 but the receipt says $45.00, so something may have been misread."
    )
    assert result.total == 43.00
    assert result.shares == {"Sam": 20.50, "Alex": 18.50, "Priya": 4.00}


def test_no_note_within_two_cents() -> None:
    assert _dinner(total=43.00).note == ""
    assert _dinner(total=43.02).note == ""
    assert _dinner(total=42.98).note == ""
    assert _dinner(total=43.03).note != ""


# Name matching


def test_names_match_without_case_or_outer_spaces() -> None:
    items = [{"name": "Pad thai", "price": 16.00, "who": ["  sam "]}, {"name": "Curry", "price": 14.00, "who": ["ALEX"]}]
    result = split(items, [" Sam", "Alex "])
    assert result.shares == {"Sam": 16.00, "Alex": 14.00}


@pytest.mark.parametrize("word", ["everyone", "All", " shared "])
def test_words_for_the_whole_table(word: str) -> None:
    result = split([{"name": "Bread", "price": 6.00, "who": [word]}], TABLE)
    assert result.shares == {"Sam": 2.00, "Alex": 2.00, "Priya": 2.00}


def test_missing_who_means_everyone() -> None:
    result = split([{"name": "Bread", "price": 6.00, "who": None}], TABLE)
    assert result.shares == {"Sam": 2.00, "Alex": 2.00, "Priya": 2.00}


def test_a_name_given_twice_counts_once() -> None:
    result = split([{"name": "Bread", "price": 6.00, "who": ["Sam", "sam", "Alex"]}], TABLE)
    assert result.shares == {"Sam": 3.00, "Alex": 3.00, "Priya": 0.00}


# Errors


def test_no_items_is_an_error() -> None:
    with pytest.raises(SplitError, match="no items"):
        split([], TABLE)


@pytest.mark.parametrize("people", [[], ["Sam"], ["Sam", "  "]])
def test_fewer_than_two_people_is_an_error(people: list[str]) -> None:
    with pytest.raises(SplitError, match="at least two people"):
        split([{"name": "Pizza", "price": 10.00}], people)


def test_unknown_name_in_who_is_named_in_the_error() -> None:
    with pytest.raises(SplitError, match="Jordan is down for Pizza"):
        split([{"name": "Pizza", "price": 10.00, "who": ["Sam", "Jordan"]}], TABLE)


def test_unknown_payer_is_an_error() -> None:
    with pytest.raises(SplitError, match="Jordan is down as having paid"):
        _dinner(paid_by="Jordan")


def test_the_same_person_twice_is_an_error() -> None:
    with pytest.raises(SplitError, match="twice"):
        split([{"name": "Pizza", "price": 10.00}], ["Sam", "sam "])


@pytest.mark.parametrize("price", ["abc", None, float("nan"), float("inf")])
def test_a_price_that_is_not_a_number_is_an_error(price: object) -> None:
    with pytest.raises(SplitError, match="The price of Pizza is not a number"):
        split([{"name": "Pizza", "price": price}], TABLE)


def test_an_item_that_is_not_a_dict_is_an_error() -> None:
    with pytest.raises(SplitError, match="could not be read"):
        split(["Pizza 10.00"], TABLE)  # type: ignore[list-item]


def test_split_error_is_a_value_error() -> None:
    assert issubclass(SplitError, ValueError)


# Money


@pytest.mark.parametrize(
    ("cents", "currency", "text"),
    [
        (2340, "$", "$23.40"),
        (2340, "CA$", "CA$23.40"),
        (2340, "€", "€23.40"),
        (2340, "USD", "23.40 USD"),
        (5, "$", "$0.05"),
        (0, "$", "$0.00"),
        (-200, "$", "-$2.00"),
        (-200, "USD", "-2.00 USD"),
        (123456789, "$", "$1,234,567.89"),
        (123456789, "EUR", "1,234,567.89 EUR"),
        (2340, "", "23.40"),
    ],
)
def test_money(cents: int, currency: str, text: str) -> None:
    assert money(cents, currency) == text


def test_money_defaults_to_dollars() -> None:
    assert money(8460) == "$84.60"
