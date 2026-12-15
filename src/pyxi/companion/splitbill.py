"""Split a restaurant or shop bill between people, exact to the cent.

A model reads the receipt and passes what it read. All the arithmetic is done
here in whole cents, so the shares always add up to the total.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# Words in "who" that mean the whole table.
_EVERYONE = {"everyone", "everybody", "all", "shared"}

# Allowed gap, in cents, between our total and the one printed on the receipt.
_TOLERANCE_CENTS = 2

_FRACTIONS = {
    2: "Half of",
    3: "A third of",
    4: "A quarter of",
    5: "A fifth of",
    6: "A sixth of",
    7: "A seventh of",
    8: "An eighth of",
    9: "A ninth of",
    10: "A tenth of",
}


class SplitError(ValueError):
    """The bill cannot be split as given. The message is a plain sentence."""


def money(cents: int, currency: str = "$") -> str:
    """Write an amount in cents as text, such as "$23.40" or "23.40 USD"."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    number = f"{whole:,}.{part:02d}"
    mark = currency.strip()
    if not mark:
        return f"{sign}{number}"
    # A mark made only of letters is a code like USD, which reads better after.
    if mark.isalpha():
        return f"{sign}{number} {mark}"
    return f"{sign}{mark}{number}"


def _to_cents(value: object, what: str) -> int:
    """Turn an amount into whole cents. Goes through text so 0.1 + 0.2 stays exact."""
    if isinstance(value, bool) or value is None:
        raise SplitError(f"{what} is not a number.")
    try:
        amount = Decimal(str(value).strip())
        # NaN and infinity parse as numbers but cannot be counted in cents.
        if not amount.is_finite():
            raise SplitError(f"{what} is not a number.")
        return int((amount * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError) as exc:
        raise SplitError(f"{what} is not a number.") from exc


def _key(name: str) -> str:
    """The form of a name used for matching: no outer spaces, no case."""
    return name.strip().casefold()


def _share_out(amount: int, weights: list[int]) -> list[int]:
    """Share cents in proportion to the weights, leftover cents by largest remainder.

    Ties go to whoever comes first, so the answer is the same every run.
    """
    if amount < 0:
        return [-part for part in _share_out(-amount, weights)]
    # A negative weight would hand someone a negative part of the tax.
    weights = [max(w, 0) for w in weights]
    whole = sum(weights)
    if whole <= 0:
        weights = [1] * len(weights)
        whole = len(weights)
    parts = [amount * w // whole for w in weights]
    remainders = [amount * w % whole for w in weights]
    leftover = amount - sum(parts)
    order = sorted(range(len(weights)), key=lambda i: (-remainders[i], i))
    for i in order[:leftover]:
        parts[i] += 1
    return parts


def _sharers(item: dict, name: str, people: list[str], by_key: dict[str, int]) -> list[int]:
    """The places in `people` of everyone who shares this item, in table order."""
    who = item.get("who")
    if who is None:
        return list(range(len(people)))
    if isinstance(who, str):
        who = [who]
    if not isinstance(who, (list, tuple, set)):
        raise SplitError(f"The list of who had {name} could not be read.")
    found: set[int] = set()
    for person in who:
        key = _key(str(person))
        if not key:
            continue
        if key in _EVERYONE:
            return list(range(len(people)))
        if key not in by_key:
            raise SplitError(
                f"{str(person).strip()} is down for {name} but is not one of the people splitting the bill."
            )
        found.add(by_key[key])
    if not found:
        return list(range(len(people)))
    return sorted(found)


def _label(name: str, qty: object) -> str:
    """The item name as shown, with the count when there is more than one."""
    try:
        count = int(qty)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        count = 1
    return f"{name} x{count}" if count > 1 else name


def _fraction(count: int) -> str:
    """The words for one part of an item shared by this many people."""
    return _FRACTIONS.get(count, f"1/{count} of")


@dataclass
class Split:
    """The result of splitting one bill."""

    shares: dict[str, float]
    lines: dict[str, list[str]]
    subtotal: float
    tax: float
    tip: float
    discount: float
    total: float
    owes: list[tuple[str, str, float]] = field(default_factory=list)
    note: str = ""
    currency: str = "$"

    def _money(self, amount: float) -> str:
        return money(round(amount * 100), self.currency)

    def title(self) -> str:
        """One short line, such as "$84.60 split between 3"."""
        return f"{self._money(self.total)} split between {len(self.shares)}"

    def body(self) -> str:
        """Who owes whom when the payer is known, otherwise each person's share."""
        if self.owes:
            return " ".join(
                f"{who} owes {to} {self._money(amount)}." for who, to, amount in self.owes
            )
        parts = ", ".join(f"{name} {self._money(share)}" for name, share in self.shares.items())
        return f"{parts}."

    def card_lines(self) -> list[str]:
        """Each person and their share, with what makes it up indented below."""
        out: list[str] = []
        for name, share in self.shares.items():
            out.append(f"{name} {self._money(share)}")
            out.extend(f"  {line}" for line in self.lines.get(name, []))
        return out


def split(
    items: list[dict],
    people: list[str],
    tax: float = 0.0,
    tip: float = 0.0,
    tip_percent: float = 0.0,
    discount: float = 0.0,
    total: float | None = None,
    paid_by: str = "",
    currency: str = "$",
) -> Split:
    """Work out what each person's part of a bill comes to.

    Raises SplitError with a plain sentence when the bill cannot be split.
    """
    names = [str(p).strip() for p in (people or []) if str(p).strip()]
    if len(names) < 2:
        raise SplitError("A bill needs at least two people to split it between.")
    by_key: dict[str, int] = {}
    for i, name in enumerate(names):
        if _key(name) in by_key:
            # Two people with one name could not be told apart in "who".
            raise SplitError(f"{name} is in the list of people twice.")
        by_key[_key(name)] = i
    if not items:
        raise SplitError("There are no items on the bill to split.")

    count = len(names)
    own = [0] * count
    lines: list[list[str]] = [[] for _ in range(count)]
    for item in items:
        if not isinstance(item, dict):
            raise SplitError("One of the items on the bill could not be read.")
        name = str(item.get("name") or "").strip() or "Item"
        price = _to_cents(item.get("price"), f"The price of {name}")
        sharers = _sharers(item, name, names, by_key)
        label = _label(name, item.get("qty", 1))
        parts = _share_out(price, [1] * len(sharers))
        for i, part in zip(sharers, parts, strict=True):
            own[i] += part
            if len(sharers) == 1:
                lines[i].append(f"{label} {money(part, currency)}")
            else:
                lines[i].append(f"{_fraction(len(sharers))} {label} {money(part, currency)}")

    subtotal_c = sum(own)
    tax_c = _to_cents(tax, "The tax")
    tip_c = _to_cents(tip, "The tip")
    discount_c = _to_cents(discount, "The discount")
    if tip_c == 0 and tip_percent:
        try:
            percent = Decimal(str(tip_percent))
            tip_c = int((Decimal(subtotal_c) * percent / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        except (InvalidOperation, ValueError) as exc:
            raise SplitError("The tip percent is not a number.") from exc
    total_c = subtotal_c - discount_c + tax_c + tip_c

    # Each extra is shared out on its own, so each one adds up exactly.
    tax_parts = _share_out(tax_c, own)
    tip_parts = _share_out(tip_c, own)
    discount_parts = _share_out(discount_c, own)

    if tax_c and tip_c:
        extra_label = "Tax and tip"
    elif tip_c:
        extra_label = "Tip"
    else:
        extra_label = "Tax"

    share_c = [0] * count
    for i in range(count):
        extra = tax_parts[i] + tip_parts[i]
        if extra:
            lines[i].append(f"{extra_label} {money(extra, currency)}")
        if discount_parts[i]:
            lines[i].append(f"Discount {money(-discount_parts[i], currency)}")
        share_c[i] = own[i] + extra - discount_parts[i]

    owes: list[tuple[str, str, float]] = []
    if paid_by and paid_by.strip():
        payer = by_key.get(_key(paid_by))
        if payer is None:
            raise SplitError(
                f"{paid_by.strip()} is down as having paid but is not one of the people splitting the bill."
            )
        debts: list[tuple[int, int, str, str]] = []
        for i in range(count):
            if i == payer or share_c[i] == 0:
                continue
            if share_c[i] > 0:
                debts.append((share_c[i], i, names[i], names[payer]))
            else:
                # A share below zero means the payer owes that person instead.
                debts.append((-share_c[i], i, names[payer], names[i]))
        debts.sort(key=lambda d: (-d[0], d[1]))
        owes = [(who, to, amount / 100) for amount, _, who, to in debts]

    note = ""
    if total is not None:
        printed_c = _to_cents(total, "The total on the receipt")
        if abs(printed_c - total_c) > _TOLERANCE_CENTS:
            note = (
                f"The items come to {money(total_c, currency)} but the receipt says "
                f"{money(printed_c, currency)}, so something may have been misread."
            )

    return Split(
        shares={names[i]: share_c[i] / 100 for i in range(count)},
        lines={names[i]: lines[i] for i in range(count)},
        subtotal=subtotal_c / 100,
        tax=tax_c / 100,
        tip=tip_c / 100,
        discount=discount_c / 100,
        total=total_c / 100,
        owes=owes,
        note=note,
        currency=currency,
    )
