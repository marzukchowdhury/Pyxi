"""Money Pyxi finds in your email: forgotten subscriptions, and return windows about to close.

Both read receipts, billing and order emails in Gmail and work everything out in code (no model
calls, so a scan costs nothing and gives the same answer every time):

* **Subscriptions.** Every recurring charge: the service, the amount, how often, when it was last
  charged and the email it came from, plus where to cancel it (a link in the email, the
  service's own cancel page, or Scout finds it). Pyxi never cancels anything: it opens the page
  after an approval card, and the user presses the final button.
* **Returns.** Orders and deliveries, with the return deadline the email states, or the store's
  usual policy when the store is clear about one. Reminders land a few days before a window
  closes.
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Iterable, Set
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from email.utils import parseaddr
from pathlib import Path
from typing import Any


class Fetched(list):  # type: ignore[type-arg]
    """What a Gmail scan read. ``cut``: Gmail had more matching mail than was asked for, so
    the oldest of it wasn't read (the result then says how far back it got)."""

    cut: bool = False
    failed: int = 0  # mails Gmail listed that could not be fetched (one 429 among 300)


def read_back_to(mails: Any) -> datetime | None:
    """The date of the oldest mail a scan read, when it was cut short; None when it read
    everything there was."""
    if not getattr(mails, "cut", False):
        return None
    dates = [m["date"] for m in mails if isinstance(m.get("date"), datetime)]
    return min(dates) if dates else None


def not_read(mails: Any) -> str:
    """What a result says when some of the mail could not be fetched ("" when all of it was):
    the scan goes on without those mails, and says so."""
    n = int(getattr(mails, "failed", 0) or 0)
    if not n:
        return ""
    return (
        f"{n} mail{'s' if n != 1 else ''} couldn't be read just now, so something may be "
        "missing."
    )


# ------------------------------------------------------------------ reading money

# European receipts write "19,99 €" and "1.234,56 €": a comma and exactly two digits, last.
EU_NUMBER = r"\d{1,3}(?:\.\d{3})*,\d{2}(?![\d.,])"
# "$485 million", "$1.2 billion", "$3.5M", "$20k": a size, not a price. (Live: a newsletter's
# "$1.2 billion" deal was listed as a subscription of $1.00.)
NOT_A_PRICE = r"(?![\d]|[.,]\d|\s?(?i:k|m|mm|b|bn|million|billion|trillion|thousand)\b)"
# "CDN$ 11.19" and "CAD $11.00" are Canadian dollars, and so is "$15.81 CAD".
MONEY = re.compile(
    r"(?P<cur>US\$|CA\$|C\$|A\$|AU\$|NZ\$|(?:CDN|CAD|USD|AUD|NZD)\s?\$|\$|€|£|USD|CAD|AUD|EUR|GBP)\s?"
    rf"(?P<n>{EU_NUMBER}|\d{{1,5}}(?:,\d{{3}})*(?:\.\d{{2}})?){NOT_A_PRICE}"
    r"(?:\s?(?P<code>USD|CAD|AUD|NZD)\b)?"
    rf"|(?P<n2>{EU_NUMBER}|\d{{1,5}}(?:,\d{{3}})*\.\d{{2}})\s?(?P<cur2>USD|CAD|AUD|EUR|GBP|€|£)(?![A-Za-z])"
)


def parse_amount(text: str) -> float:
    """'1,234.56' or '1.234,56' -> 1234.56."""
    if re.fullmatch(EU_NUMBER, text):
        return float(text.replace(".", "").replace(",", "."))
    return float(text.replace(",", ""))
# A plain "$" and "US$" are added up together: receipts mix them for the same dollars.
CURRENCY = {"US$": "$", "USD": "$", "$": "$", "CA$": "CAD", "C$": "CAD", "A$": "AUD", "AU$": "AUD",
            "NZ$": "NZD", "€": "EUR", "£": "GBP", "CDN$": "CAD", "CAD$": "CAD", "USD$": "$",
            "AUD$": "AUD", "NZD$": "NZD"}  # fmt: skip


def money_of(m: re.Match[str]) -> tuple[float, str]:
    """The amount and currency of one MONEY match."""
    cur = (m.group("cur") or m.group("cur2")).replace(" ", "")
    cur = CURRENCY.get(cur, cur)
    code = m.group("code")
    if cur == "$" and code and code != "USD":  # "$15.81 CAD"
        cur = code
    return parse_amount(m.group("n") or m.group("n2")), cur
# "USD" only shows next to another dollar (a Canadian's CA$ receipts), so it reads "US$".
SYMBOL = {"USD": "US$", "CAD": "CA$", "AUD": "A$", "NZD": "NZ$", "EUR": "€", "GBP": "£", "$": "$"}
# "US$0.99", "Total: 0.99 USD": a receipt that says it's in US dollars
US_DOLLARS = re.compile(r"\bUS\s?\$|\$\s?\d[\d,.]*\s?USD\b|\bUSD\s?\$?\s?\d")


def own_dollar(currencies: Iterable[str]) -> str | None:
    """The user's own dollar, when exactly one of CA$, A$ or NZ$ shows up in their receipts: a
    plain "$" beside it is the same money (Amazon.ca and Uber in Canada print just "$")."""
    local = set(currencies) & {"CAD", "AUD", "NZD"}
    return next(iter(local)) if len(local) == 1 else None


# The patterns that read a mail's words match whole words. Live: "supercharged" in a
# newsletter counted as "charged", and a plan that was "extended" would count as "ended".

# A charge really happened (not an offer to subscribe).
CHARGED = re.compile(
    r"\b(?:e-?receipts?|receipts?|invoices?|invoiced|"
    r"payment (?:was |has been |is )?(?:received|confirmation|confirmed|successful|processed)|"
    r"received your payment|"
    r"you(?:'ve| have)? (?:been )?(?:charged|paid|billed)|we (?:charged|billed)|charged|billed|"
    r"debited|amount paid|total paid|thanks? (?:you )?for your (?:payment|purchase|order)|"
    r"renewed|renewal (?:confirmation|receipt)|automatic payment|order total)\b",
    re.I,
)
RECURRING = re.compile(
    r"\b(?:subscriptions?|subscrib(?:e|ed|ing)|renew(?:s|ed|al|als|ing)?|recurring|memberships?|"
    r"your plan|dues|billing (?:period|cycle)|next (?:billing|payment|charge)|"
    r"auto-?pay(?:ment)?|automatic payment|per month|a month|another month|monthly|"
    r"annual(?:ly)?|yearly|per year|a year|another year|weekly)\b|"
    r"/\s?(?:mo|month|yr|year)\b",
    re.I,
)
# The mail is about a subscription: said in its subject or in the receipt itself.
SUB_WORD = re.compile(
    r"\b(?:subscriptions?|subscrib(?:e|ed|ing)|memberships?|renew(?:s|ed|al|als|ing)?)\b", re.I
)
# A sentence about this very purchase coming again ("Your plan renews yearly", "Next billing
# date", "until you cancel"), wherever it stands. An ad under a ride's total ("try a Lyft Pink
# membership, billed monthly") is none of these.
RENEWS = re.compile(
    r"\byour (?:plan|subscription|membership|domain)\b[^.\n]{0,60}\b(?:renews?|will renew|"
    r"auto-?renews?|continues)\b|\bnext (?:billing|payment|renewal|charge) date\b|"
    r"\b(?:you(?:'ll| will) be|will be) (?:billed|charged)\b[^.\n]{0,40}\b(?:monthly|yearly|"
    r"annually|weekly|every|each|again|until)\b|\buntil you cancel\b|"
    r"\brenews? automatically\b|\bauto-?renew(?:s|al|ing)?\b|\bautomatic(?:ally)? renew",
    re.I,
)
# Bought each time, however regular: an order or a ride is a subscription only if it says so.
ONE_OFF = re.compile(
    r"\b(?:orders?|trips?|rides?|deliver(?:y|ed|ies)|tickets?|bookings?|reservations?|parking)\b",
    re.I,
)
RECEIPT_SUBJECT = re.compile(r"\b(?:invoices?|e-?receipts?|receipts?)\b", re.I)
ENDED = re.compile(
    r"\b(?:subscription|membership|plan)\b[^.\n]{0,40}?\b(?:has been |was |is )?(?:cancell?ed|ended)\b|"
    r"\b(?:cancell?ation|cancell?ed) (?:confirmed|confirmation)\b|\bwe(?:'re| are) sorry to see you go\b",
    re.I,
)
# A mail about money that changed hands says so where a receipt does: in who sent it
# ("Uber Receipts", billing@), in its subject, in its opening line ("Thanks for riding"), or
# on a line of its own that says what was paid ("Total: $141.60", "Amount charged: $20.00").
# A newsletter that mentions an invoice somewhere in its text does none of these.
MONEY_MAIL = re.compile(
    r"\b(?:e-?receipts?|receipts?|invoices?|payments?|paid|charged|charges?|billed|bills?|"
    r"e-?bills?|billing|statements?|renew(?:s|ed|al)?|subscriptions?|memberships?|dues|"
    r"orders?|purchases?|transactions?|donations?|pledges?|refund(?:s|ed)?)\b",
    re.I,
)
THANKED = re.compile(
    r"\bthanks?(?: you)? for (?:riding|ordering|shopping|dining|subscribing|renewing|"
    r"your (?:\w+ )?(?:payment|purchase|order|business|gift|donation|pledge))\b",
    re.I,
)
# A bill or a statement is money owed again and again, whatever else it says.
BILL = re.compile(r"\b(?:e-?bills?|bills?|statements?)\b", re.I)
# A lender, by its name or by what its mail is about: what it takes is a loan's payment, never a
# subscription. Live, 27 November: a lender's weekly payment notices were read out as
# "CA$4,150.00 a week", and the month's subscriptions came to CA$17,983.33.
LOAN = re.compile(
    r"\b(?:loans?|lend(?:er|ers|ing)|financial|financing|finance|mortgages?|credit union|"
    r"line of credit|credit builder|instal?lments?|repayments?|amount owing|balance owing|"
    r"principal|payoff|pay-off)\b",
    re.I,
)
# More than this a month is not what a subscription costs. One above it is still listed, but it
# is kept out of the total and the card says so: a wrong line must never make the whole total wrong.
TOO_MUCH_A_MONTH = 1000.0


# The money did not move. Live, 12 November: eight "$29.00 payment to ... was unsuccessful
# again" mails were a subscription charged eight times, and three "Third billing failure"
# notices were one charged every week.
FAILED = re.compile(
    r"\b(?:unsuccessful|billing failure|"
    r"(?:payments?|billing|charges?|transactions?|renewals?) (?:has |have |was |were |is )?"
    r"(?:failed|declined|not successful|did(?: not|n'?t) go through)|"
    r"(?:failed|declined) (?:payments?|charges?|transactions?|renewals?|billing)|"
    r"(?:could ?not|couldn'?t|unable to|(?:was|were) ?n[o']t able to) (?:process|charge|bill|collect|renew)|"
    r"card (?:was |has been )?declined)\b",
    re.I,
)
# An advert by its subject, whatever prices are in it. Live: "What $99 gets you this Black
# Friday" was a $899.00 a year subscription nobody had bought.
PROMO_SUBJECT = re.compile(
    r"\b(?:black friday|cyber monday|boxing (?:day|week)|prime day|flash sale|"
    r"sale (?:ends|starts|is on)|last chance|special offer|limited[- ]time|\d+% off|"
    r"save (?:up to )?\$?\d|what \$?\d[\d,.]* gets you|free trial|we miss you|come back)\b",
    re.I,
)
# A bill that says it was paid, not only that it is ready or due.
PAID_NOTICE = re.compile(
    r"\b(?:payment (?:was |has been |is )?(?:received|confirmed|successful|processed|complete)|"
    r"received your payment|thanks?(?: you)? for your payment|you paid|amount paid|total paid|"
    r"paid in full|auto-?pay(?:ment)? (?:was |has been )?(?:processed|made|completed)|"
    # ... or that it pays itself: "It will be taken from your account on the 20th".
    r"will be (?:taken|withdrawn|debited|charged|deducted|paid) (?:from|to|on|automatically)|"
    r"pre-?authori[sz]ed (?:payment|debit)|auto-?pay(?:ment)?s? (?:is|are) (?:on|set up|enabled|scheduled)|"
    r"automatic (?:payment|withdrawal|debit)|automatically (?:charged|paid|withdrawn|debited))\b",
    re.I,
)


def said_in_head(sender: str, subject: str, body: str) -> bool:
    """Does the mail say it is about money paid in its sender, subject or opening line?"""
    return bool(
        MONEY_MAIL.search(f"{sender}\n{subject}")
        or THANKED.search(subject)
        or THANKED.search(body[:300])
    )


def is_receipt(sender: str, subject: str, body: str) -> bool:
    """Is this mail a receipt, an invoice or a bill (and not a newsletter that talks about
    money)? Its sender, subject or first lines say so, or a line in it says what was paid.
    (The first gate read the sender and subject only, and a month of real spending vanished:
    "You Got Tickets To...", "Autoload Confirmation", "Your booking is confirmed".)"""
    if said_in_head(sender, subject, body):
        return True
    row = _paid_row(body)
    return bool(row and row.strong)
PROMO = re.compile(
    r"\b(?:\d+% off|limited time|special offer|subscribe now|try .{0,20}free)\b", re.I
)

# Senders that bill on someone else's behalf: the real service is named in the email.
PROCESSORS = (
    "paypal",
    "stripe",
    "googleplay",
    "google play",
    "apple",
    "itunes",
    "paddle",
    "gumroad",
)
SERVICE_IN_TEXT = re.compile(
    r"(?:automatic payment to|payment to|subscription to|subscribed to|your subscription for|"
    r"receipt from|charge from)\s+(?P<s>[A-Z][\w&+.' ]{1,40}?)(?=[.,:;!\n]| for | has | is | was | \(|$)",
)
SENDER_FILLER = re.compile(
    r"\b(?:billing|receipts?|payments?|invoices?|accounts?|team|support|no-?reply|notifications?|"
    r"orders?|shipping|info|hello|help|customer service|via)\b",
    re.I,
)

# Where well-known services keep their cancel page. Anything else: a link in the email, or Scout.
CANCEL_PAGES = {
    "netflix": "https://www.netflix.com/cancelplan",
    "spotify": "https://www.spotify.com/account/subscription/",
    "youtube": "https://www.youtube.com/paid_memberships",
    "disney": "https://www.disneyplus.com/account/subscription",
    "hulu": "https://secure.hulu.com/account",
    "amazon prime": "https://www.amazon.com/mc",
    "audible": "https://www.audible.com/account/overview",
    "apple": "https://apps.apple.com/account/subscriptions",
    "google play": "https://play.google.com/store/account/subscriptions",
    "google one": "https://one.google.com/settings",
    "microsoft": "https://account.microsoft.com/services",
    "xbox": "https://account.microsoft.com/services",
    "adobe": "https://account.adobe.com/plans",
    "dropbox": "https://www.dropbox.com/account/plan",
    "openai": "https://chatgpt.com/#settings/Subscription",
    "chatgpt": "https://chatgpt.com/#settings/Subscription",
    "linkedin": "https://www.linkedin.com/premium/manage/",
    "canva": "https://www.canva.com/settings/billing-and-teams",
}
CANCEL_LINK = [
    re.compile(r"cancel", re.I),
    re.compile(r"manage (?:your )?(?:subscription|membership|plan)|subscription settings", re.I),
    re.compile(
        r"billing|payment settings|account settings|manage (?:your )?account|my account", re.I
    ),
]
NOT_CANCEL = re.compile(
    r"unsubscribe|email preferences|mailing list|privacy|terms|help center", re.I
)


# Mail that mentions money without anyone paying it: job alerts and recruiters (a salary of
# $85,000.00 a year was counted as a charge), so it's never spending or a subscription.
JOB_SENDERS = ("indeed", "linkedin", "glassdoor", "ziprecruiter", "workopolis", "monster", "jobbank",
               "simplyhired", "wellfound", "hired.com", "talent.com", "eluta")
JOB_TEXT = re.compile(
    # Only words a job ad uses: "$100/year" for a membership is a real charge.
    r"\b(salary|job alerts?|jobs? for you|apply now|easy apply|is hiring|new jobs?\b|recruit(?:er|ing)|"
    r"job posting|jobs? (?:near|matching)|per annum)",
    re.I,
)
PAID_CLEARLY = re.compile(
    r"\b(?:(?:total|amount)\s+(?:paid|charged)|you (?:paid|were charged|have been charged)|"
    r"payment of|charged (?:to|on) your)\b",
    re.I,
)


def not_spending(sender: str, text: str, amount: float) -> bool:
    """A job alert or recruiter's mail, or a big number with nothing saying it was paid."""
    who = sender.lower()
    if any(j in who for j in JOB_SENDERS) or JOB_TEXT.search(text):
        return True
    return amount > 5000 and not PAID_CLEARLY.search(text)


# A line that says its amount was paid (or is owed): "Total: $34.20", "You paid $8.52",
# "Amount due: $271.07". A price that is only mentioned ("Go Pro: $485/year") is not one.
PAID_LINE = re.compile(
    r"\b(?:total|totale|amount|due|charged|billed|paid|payments?|debited|refund(?:ed)?|"
    r"renew(?:s|ed|al)?)\b",
    re.I,
)
TOTAL = re.compile(r"\btotale?\b", re.I)
# Money that is not what was charged: what a card statement shows, what was saved.
NOT_PAID = re.compile(
    r"\b(?:sub-?total|balance(?! due)|minimum (?:payment|due|amount)|credit limit|"
    r"available credit|you saved?|savings?|discounts?|points|rewards?|refundable)\b",
    re.I,
)
# A part of the total: never the amount itself when a line is read as "label: amount".
PART_OF = re.compile(
    r"\b(?:tax(?:es)?|gst|hst|pst|qst|vat|tva|shipping|handling|delivery|tips?|gratuity|"
    r"deposit|credit|(?:service|booking|processing|convenience|late|transaction) fees?)\b|"
    r"^\W*fees\b",
    re.I,
)
# A line that by itself proves a payment, whatever the subject says.
STRONG = re.compile(
    r"^\W*(?:\w+\W+){0,2}totale?\b|\b(?:amount|total) (?:paid|charged|due)\b|\bcharged to\b|"
    r"\bpaid with\b|\byou paid\b",
    re.I,
)
# What may follow the amount on a line that is a label and its amount: "/month (plus taxes)".
_AFTER_AMOUNT = re.compile(
    r"(?:\s*(?:/\s?\w+|per \w+|a (?:month|year|week)|each \w+|every \w+|\([^)]*\)|"
    r"plus [\w ]+|incl\w*(?: [\w ]+)?|for (?:\d+|one|a|an|another) \w+|\+ ?tax(?:es)?|[.,;*]))*\s*",
    re.I,
)
# Words that make "... $45" part of a sentence, not a row of a receipt: "Tickets start at $45".
_PROSE_BEFORE = re.compile(
    r"\b(?:at|from|for|of|to|by|just|only|is|was|are|were|than|over|under|about|around|save|"
    r"saved|worth|costs?|raised|earn(?:ed)?|win|won|get|off|and|or|with|pay|spend|spent|"
    r"another|extra|low as|starting)\W*$",
    re.I,
)


@dataclass
class _Row:
    amount: float
    currency: str
    end: int  # where the row ends in the text
    tier: int  # 1 a total, 2 says paid, 3 label and amount, 4 item and price, 5 amount alone, 6 a sentence
    strong: bool = False  # some line of the text proves a payment by itself


def _is_label(line: str) -> bool:
    """A short line that names what the next line's amount is: "Total", "Plan price"."""
    s = line.strip()
    return bool(
        s
        and len(s) <= 40
        and len(s.split()) <= 5
        and re.search(r"[A-Za-z]", s)
        and s[-1] not in ".!?"
        and not MONEY.search(s)
    )


def _paid_row(text: str) -> _Row | None:
    """The line of a receipt that carries the amount charged. In order: the last "Total" line;
    the first line that says paid, charged, billed or due; a label and its amount ("Price:
    $9.99/month", "Monthly dues: $49.99", or "Price" with the amount on the next line); an
    item and its price; an amount alone on a line; and last, a sentence that says so across a
    line break ("...has been charged the monthly fee:" / "CDN$ 11.19.").

    A price that is only mentioned ("Go Pro: $485/year gets you every event", "tickets from
    $45") is none of these. The second version of this read total and paid lines only, and a
    Netflix receipt that says "Price: $16.49/month" was not a charge."""
    rows: list[tuple[int, re.Match[str], int, bool]] = []
    pos = 0
    label = ""  # a label alone on its line, the amount on the next (mail laid out as a table)
    for ln in text.splitlines(keepends=True):
        pos += len(ln)
        s = ln.strip()
        if not s:
            continue
        m = MONEY.search(s)
        if m is None:
            label = s if _is_label(s) else ""
            continue
        totals = list(TOTAL.finditer(s))
        if totals:  # a whole receipt on one line: "Price $16.49 Tax $0.82 Total $17.31"
            m = MONEY.search(s, totals[-1].end()) or m
        before, after = s[: m.start()], s[m.end() :]
        alone = not (before + after).strip(" \t.,;:*()-")
        # what the amount is called: its label, or the words since the last "total"
        named = label if alone else before[totals[-1].start() :] if totals else before
        whole = f"{label} {s}" if alone and label else s
        label = ""
        if NOT_PAID.search(named):
            continue
        strong = bool(STRONG.search(whole))
        if PAID_LINE.search(whole):
            rows.append((1 if TOTAL.search(whole) else 2, m, pos, strong))
        elif PART_OF.search(named):
            continue
        elif whole is not s or (
            re.fullmatch(r"[^\d$€£][^:\n]{0,48}?(?::\s*|\t\s*|\s{2,}|\s[-–]\s)", before)
            and _AFTER_AMOUNT.fullmatch(after)
        ):
            rows.append((3, m, pos, False))
        elif (
            re.search(r"[A-Za-z]", before)
            and len(s.split()) <= 8
            and not after.strip(" .")
            and not _PROSE_BEFORE.search(before)
        ):
            rows.append((4, m, pos, False))
        elif alone:
            rows.append((5, m, pos, False))
    if not rows:
        # Mail wrapped at 72 columns: the word and the amount are on different lines. Each
        # paragraph is read as one line, a sentence at a time (the text keeps its length).
        joined = re.sub(r"(?<![\n])\n(?![\n])", " ", text)
        for sentence in re.finditer(r"[^\n]+?(?:[.!?](?=\s|$)|(?=\n)|$)", joined):
            words = sentence.group(0)
            m = MONEY.search(words)
            if m and PAID_LINE.search(words) and not NOT_PAID.search(words):
                rows.append((6, m, sentence.end(), False))
                break
    if not rows:
        return None
    best = min(r[0] for r in rows)
    picks = [r for r in rows if r[0] == best]
    tier, m, end, _ = picks[-1] if best == 1 else picks[0]
    amount, currency = money_of(m)
    return _Row(amount, currency, end, tier, any(r[3] for r in rows))


def paid_amount(text: str) -> tuple[float, str, int] | None:
    """The amount actually charged, its currency, and where its line ends in ``text`` (see
    :func:`_paid_row`). There is no "first price in the mail": live, that made a newsletter's
    "$485" a yearly subscription."""
    row = _paid_row(text)
    return (row.amount, row.currency, row.end) if row else None


def amount_in(text: str) -> tuple[float, str] | None:
    """The amount actually charged (see :func:`paid_amount`), or None when the text names no
    amount as paid."""
    got = paid_amount(text)
    return got[:2] if got else None


@dataclass
class Charge:
    """One mail read as a receipt: what was paid, and the receipt itself (the subject and the
    text down to the amount's line; what comes under the total is not the receipt)."""

    amount: float
    currency: str
    part: str
    in_head: bool  # the sender, subject or opening line says it is about money


def charge_in(sender: str, subject: str, body: str) -> Charge | None:
    """This mail as a charge, or None when it isn't a receipt, an invoice or a bill with an
    amount paid on it. The one gate for the subscription finder and for Penny's spending."""
    head = said_in_head(sender, subject, body)
    row = _paid_row(body)
    if not head and not (row and row.strong):
        return None
    text = f"{subject}\n{body}"
    if PROMO.search(text) and not re.search(r"\b(?:receipt|invoice)", text, re.I):
        return None
    if PROMO_SUBJECT.search(subject) and not RECEIPT_SUBJECT.search(subject):
        return None  # an advert, whatever it costs
    if FAILED.search(f"{subject}\n{body[:300]}"):
        return None  # nothing was paid
    part = f"{subject}\n{body[: row.end]}" if row else subject
    if row is None:  # "Your payment of $15.49 was received", and nothing in the text
        row = _paid_row(subject)
        if row is None or row.tier > 2:
            return None
    if row.amount <= 0:
        return None
    return Charge(row.amount, row.currency, part, head)


def via_processor(sender: str) -> bool:
    """Is this mail from someone who takes the money for someone else (PayPal, Stripe, Apple)?"""
    name, addr = parseaddr(sender)
    where = f"{name} {addr.split('@')[-1]}".lower().replace(" ", "")
    return any(p.replace(" ", "") in where for p in PROCESSORS)


def merchant(sender: str, subject: str = "", text: str = "") -> str:
    """Who the money went to: the sender's name without "Billing" or "no-reply", or the service
    named in a PayPal / Apple / Google Play receipt."""
    name, addr = parseaddr(sender)
    domain = addr.split("@")[-1].lower()
    if via_processor(sender):
        m = SERVICE_IN_TEXT.search(f"{subject}\n{text}")
        if m:  # "Spotify USA Inc" -> "Spotify"
            found = re.sub(
                r"(?:,?\s+(?:inc|llc|ltd|usa|us|corp|ab)\.?)+$", "", m.group("s"), flags=re.I
            )
            return found.strip(" .")
    clean = SENDER_FILLER.sub(" ", name).strip(" -|,.:")
    clean = re.sub(r"\.(?:com|co\.uk|ca|net|io)(?![a-z])", "", clean)  # "Amazon.com" -> "Amazon"
    clean = re.sub(r"\s{2,}", " ", clean)
    if clean:
        return clean
    parts = [
        p
        for p in domain.split(".")
        if p
        not in ("com", "co", "uk", "ca", "net", "org", "io", "app", "email", "mail", "e", "info")
    ]
    return (parts[-1] if parts else domain).capitalize()


def _key(name: str) -> str:
    """'Netflix', 'NETFLIX.COM' and 'Netflix, Inc.' are the same service."""
    name = re.sub(r"\.(com|net|io|co|app)\b|,? inc\.?|,? llc|\bltd\b", "", name.lower())
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


def _cadence(text: str) -> str | None:
    """How often, as the receipt itself says it ("billed yearly", "$7.99/month", "for 1 year")."""
    if re.search(
        r"\b(?:annual(?:ly)?|yearly|per year|a year|every year|another year|12 months|"
        r"12-month|1 year|one year)\b|/\s?(?:yr|year)\b",
        text,
        re.I,
    ):
        return "yearly"
    if re.search(r"\b(?:weekly|per week|a week|every week)\b|/\s?(?:wk|week)\b", text, re.I):
        return "weekly"
    if re.search(
        r"\b(?:monthly|per month|a month|every month|another month|1 month|one month|"
        r"billing period)\b|/\s?(?:mo|month)\b",
        text,
        re.I,
    ):
        return "monthly"
    return None


def _stated_cadence(text: str) -> str | None:
    """How often, read from the whole mail of a receipt that is about a subscription: first
    from the sentences about this purchase coming again ("Your plan renews yearly"), so "save
    with an annual plan" further down a monthly receipt doesn't make it yearly."""
    for m in RENEWS.finditer(text):
        a = text.rfind("\n", 0, m.start()) + 1
        b = text.find("\n", m.end())
        said = _cadence(text[a : len(text) if b < 0 else b])
        if said:
            return said
    return _cadence(text)


# How far apart two charges of a rhythm may be: a month is 28 to 31 days, and mail is late.
_BANDS = {"monthly": (25, 36), "yearly": (350, 381), "weekly": (6, 8)}
# The same amount from the same service this soon again is the same charge, mailed twice
# (PayPal's receipt and the service's own).
SAME_CHARGE = timedelta(days=3)
# A bill that is ready and its reminder ("due soon", "overdue") are one bill, weeks apart. Live,
# 12 November: a gas bill and its reminder seven days later were "CA$519.63 each time", every
# seven days, which made the month's total CA$2,576.
SAME_BILL = timedelta(days=21)


def _from_gaps(dates: list[datetime]) -> str | None:
    gaps = [(a - b).days for a, b in itertools.pairwise(dates)]
    if not gaps:
        return None
    avg = sum(gaps) / len(gaps)
    if 25 <= avg <= 35:
        return "monthly"
    if 330 <= avg <= 400:
        return "yearly"
    if 6 <= avg <= 8:
        return "weekly"
    return None


def _regular(dates: list[datetime], rhythm: str) -> bool:
    """Is every gap that rhythm, not just the average of them?"""
    low, high = _BANDS[rhythm]
    return all(low <= (a - b).days <= high for a, b in itertools.pairwise(dates))


# ------------------------------------------------------------------ subscriptions


@dataclass
class Subscription:
    service: str
    amount: float
    currency: str
    # monthly, yearly, weekly; "repeating" when it comes back at no rhythm with a name; "once"
    # for a subscription's first receipt that doesn't say how often it will come
    cadence: str
    last_charged: str  # ISO date
    charges: int
    email_id: str
    email_subject: str
    cancel_url: str | None = None
    cancel_from: str | None = None  # "email" (a link in their receipt) or "known" (our list)
    every_days: float = 0.0  # for "repeating": the usual gap between its charges
    # "bill": a utility or a phone company's bill that comes round (gas, power, internet).
    # It is not a subscription and nobody "charged" it: it is listed apart, never in the
    # subscriptions' total. Live: a gas bill that had not been paid was read out as
    # "CA$519.63 a month, last charged 6 Nov".
    kind: str = "subscription"
    unpaid: bool = False  # the latest bill has no word that it was paid
    # A price rise: what it charged before (0 when the price has not gone up) and the ISO
    # date of the first charge at the new price.
    was: float = 0.0
    rose_on: str = ""
    # How many of its newest receipts in a row were never opened. That is all it says: the
    # mail was not opened, not that the service goes unused.
    unopened: int = 0

    @property
    def rose(self) -> bool:
        return self.was > 0 and self.kind == "subscription" and self.cadence != "once"

    @property
    def maybe_forgotten(self) -> bool:
        """Three receipts in a row left unopened: worth asking about, no more than that."""
        return self.unopened >= UNOPENED_MIN and self.charges >= UNOPENED_MIN and self.kind == "subscription"

    @property
    def monthly(self) -> float:
        if self.cadence == "yearly":
            return self.amount / 12
        if self.cadence == "weekly":
            return self.amount * 52 / 12
        if self.cadence == "once":
            return 0.0  # nobody knows how often yet: listed, never counted in the total
        if self.cadence != "monthly" and self.every_days > 0:
            return self.amount * 30.44 / self.every_days  # every three months is a third a month
        return self.amount

    def price(self) -> str:
        per = {
            "monthly": "a month",
            "yearly": "a year",
            "weekly": "a week",
            "once": "once so far",
        }.get(self.cadence, "each time")
        return f"{money(self.amount, self.currency)} {per}"

    def line(self) -> str:
        last = datetime.fromisoformat(self.last_charged)
        if self.kind == "bill":
            paid = ", not marked as paid" if self.unpaid else ""
            return f"{self.service}: a bill of {money(self.amount, self.currency)}, sent {last.day} {last:%b}{paid}"
        more = ""
        if self.rose:
            at = datetime.fromisoformat(self.rose_on) if self.rose_on else last
            year = "" if at.year == last.year else f" {at.year}"
            more += f", up from {money(self.was, self.currency)} in {at:%B}{year}"
        if self.maybe_forgotten:
            more += f", you haven't opened its last {self.unopened} receipts"
        return f"{self.service}: {self.price()}, last charged {last.day} {last:%b}{more}"


# This many receipts in a row left unopened before anything is said about it. One or two
# is anyone's mailbox.
UNOPENED_MIN = 3
# A rise smaller than this share of the old price is tax or rounding, not a new price.
RISE_MIN = 0.02


def _rise(charges: list[_Seen]) -> tuple[float, str]:
    """The price before the latest one and the ISO date the new one was first charged, or
    (0.0, "") when the price did not go up. ``charges`` is newest first.

    The old price has to have been charged at least twice in a row: one odd amount (a part
    month, a refund taken off) is not a price. Amounts that change nearly every time are a
    bill by use, and its newest amount being higher is not a rise either."""
    if len(charges) < 3:
        return 0.0, ""

    def same(a: _Seen, b: _Seen) -> bool:
        return abs(a.amount - b.amount) < 0.005 and a.currency == b.currency

    pairs = list(itertools.pairwise(charges))
    changes = sum(1 for a, b in pairs if not same(a, b))
    if changes * 2 > len(pairs):
        return 0.0, ""
    new = charges[0]
    at = next((i for i, c in enumerate(charges) if not same(c, new)), None)
    if at is None:
        return 0.0, ""
    old = charges[at]
    times = 0
    for c in charges[at:]:
        if not same(c, old):
            break
        times += 1
    if times < 2 or old.currency != new.currency or new.amount < old.amount * (1 + RISE_MIN):
        return 0.0, ""
    return old.amount, charges[at - 1].mail["date"].date().isoformat()


def money(amount: float, currency: str) -> str:
    sym = SYMBOL.get(currency, currency + " ")
    return f"{sym}{amount:,.2f}"


def _cancel_link(service: str, emails: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    for rule in CANCEL_LINK:
        for e in emails:
            for text, url in e.get("links", []):
                if not url.startswith("https://") or NOT_CANCEL.search(f"{text} {url}"):
                    continue
                if rule.search(text) or rule.search(url):
                    return url, "email"
    k = _key(service)
    for name, url in CANCEL_PAGES.items():
        if name in k or (k and k in name):
            return url, "known"
    return None, None


# A service that is not being paid for right now, by its own mail: the account is on hold, the
# membership is paused. (FAILED and ENDED cover a payment that did not go through and a plan
# that was cancelled or has ended.)
ON_HOLD = re.compile(r"\b(?:account|membership|subscription|plan|service)\b[^.\n]{0,30}?\bon hold\b", re.I)
PAUSED = re.compile(r"\b(?:membership|subscription|plan)\b[^.\n]{0,30}?\b(?:has been |was |is )?paused\b", re.I)
# How long such a notice is news: after this it is history, not something to tell them.
LAPSE_DAYS = 75


@dataclass
class Lapsed:
    """A subscription that, by its own mail, is not being charged now."""

    service: str
    state: str  # "ended", "paused", "on hold", "payment not going through"
    when: str  # ISO date of the mail that said so
    last_paid: str | None = None  # ISO date of the last charge that did go through

    def line(self) -> str:
        at = datetime.fromisoformat(self.when)
        said = {
            "ended": f"ended {said_day(at)}",
            "paused": f"paused since {said_day(at)}",
            "on hold": f"on hold since {said_day(at)}, the payment did not go through",
            "payment not going through": f"the payment did not go through ({said_day(at)})",
        }[self.state]
        paid = f", last paid {said_day(datetime.fromisoformat(self.last_paid))}" if self.last_paid else ""
        return f"{self.service}: {said}{paid}"


class Found(list):  # type: ignore[type-arg]
    """The subscriptions a scan found. ``read_back_to``: set when Gmail had more receipts than
    the scan read, to the date of the oldest one it did read."""

    read_back_to: datetime | None = None
    not_read: str = ""  # "3 mails couldn't be read just now, ..." when some fetches failed
    # Not being paid for now, by their own mail (see Lapsed). Never in the total.
    lapsed: list[Lapsed] = []


@dataclass
class _Seen:
    """One charge of a service, as find_subscriptions weighs it."""

    mail: dict[str, Any]
    amount: float
    currency: str
    says: bool  # the receipt says it comes again (subscription, renews, monthly, a bill)
    cadence: str | None  # how often, as the mail says it
    in_head: bool  # sender, subject or opening line say it is about money
    about_sub: bool  # the subject itself says subscription, membership or renewal
    one_off: bool  # an order, a ride, a ticket: bought each time
    receipt: bool  # the subject says invoice or receipt
    unpaid_bill: bool = False  # a bill that is ready or due, with no word that it was paid
    bill: bool = False  # the subject calls it a bill or a statement, and nothing calls it a plan


def said_day(d: datetime, now: datetime | None = None) -> str:
    """ "28 Oct", with the year when it isn't this one."""
    return f"{d.day} {d:%b}" + ("" if d.year == (now or datetime.now()).year else f" {d.year}")


def find_subscriptions(
    emails: list[dict[str, Any]], now: datetime, ignore: Set[str] = frozenset()
) -> list[Subscription]:
    """Recurring charges, biggest monthly cost first.

    Only the receipt itself is read: who sent it, its subject, and its text down to the line
    the amount is on. What comes under the total (an ad for a membership, "manage your
    subscription") is not the receipt. Live, reading whole mails listed a free newsletter as
    "$485.00 a year" and a single ride as a subscription.

    * It's a charge when the mail is a receipt, invoice or bill and an amount on it was paid
      (:func:`charge_in`).
    * It recurs when the receipt says so (subscription, renews, monthly, a bill), or when about
      the same amount comes back at a steady rhythm (any amount, for three invoices or
      receipts a month apart). An order or a ride is never one by its rhythm alone.
    * How often is what the charges show, else what the receipt says; when the mail is about a
      subscription, that is read from all of it ("Your plan renews yearly" under the total).
    * One charge that says subscription or membership in its subject and never says how
      often is listed as "once so far" and left out of the monthly total. One charge that
      says nothing of the kind is not listed at all.

    Ones that were cancelled afterwards, or stopped coming, are left out, and so is every
    service in ``ignore`` (the ones the user said aren't subscriptions)."""
    skip = {_key(name) for name in ignore}
    groups: dict[str, dict[str, Any]] = {}
    for e in emails:
        if not e.get("date"):
            continue
        sender, subject = str(e.get("from") or ""), str(e.get("subject") or "")
        body = str(e.get("text") or "")
        text = f"{subject}\n{body}"
        service = merchant(sender, subject, body)
        if _key(service) in skip:
            continue
        g = groups.setdefault(
            _key(service), {"name": service, "charges": [], "ended": None, "mails": [], "trouble": None, "paid": None}
        )
        g["mails"].append(e)
        # What the service itself says of the account, newest wins. Only when the mail is
        # plainly about a plan or its payment: a declined card on a one-off order is not this.
        head = f"{subject}\n{body[:400]}"
        state = (
            "ended" if ENDED.search(text)
            else "on hold" if ON_HOLD.search(head)
            else "paused" if PAUSED.search(head)
            else "payment not going through" if FAILED.search(head) and not ONE_OFF.search(subject)
            else None
        )
        if state:
            g["troubles"] = g.get("troubles", 0) + 1
        if state and (g["trouble"] is None or e["date"] >= g["trouble"][1]):
            g["trouble"] = (state, e["date"])
        if ENDED.search(text):
            g["ended"] = max(g["ended"] or e["date"], e["date"])
            continue
        got = charge_in(sender, subject, body)
        if got is None or not_spending(sender, text, got.amount):
            continue
        g["paid"] = max(g["paid"] or e["date"], e["date"])  # a charge that went through
        part = got.part  # the receipt itself
        about = bool(SUB_WORD.search(part) or RENEWS.search(text))
        bill = bool(BILL.search(subject))
        if ONE_OFF.search(subject) and not SUB_WORD.search(part):
            continue  # an order or a ride, however often: bought each time, not subscribed to
        g["charges"].append(
            _Seen(
                mail=e,
                amount=got.amount,
                currency="USD" if got.currency == "$" and US_DOLLARS.search(part) else got.currency,
                says=about or bill or bool(RECURRING.search(part)),
                unpaid_bill=bill and not about and not (PAID_NOTICE.search(text) or PAID_CLEARLY.search(text)),
                bill=bill and not about,
                cadence=_cadence(part) or (_stated_cadence(text) if about else None),
                in_head=got.in_head,
                about_sub=bool(SUB_WORD.search(subject)),
                one_off=bool(ONE_OFF.search(subject)),
                receipt=bool(RECEIPT_SUBJECT.search(subject)),
            )
        )
    subs = []
    for g in groups.values():
        charges: list[_Seen] = []
        opened: list[bool] = []  # per charge: was any mail about it opened?
        for c in sorted(g["charges"], key=lambda c: c.mail["date"], reverse=True):
            # PayPal's receipt and the service's own, a day apart, are one charge: nothing
            # charges the same amount twice within three days.
            again = next(
                (
                    i
                    for i, k in enumerate(charges)
                    if abs(k.amount - c.amount) < 0.005
                    and k.mail["date"] - c.mail["date"]
                    <= (SAME_BILL if c.unpaid_bill and k.unpaid_bill else SAME_CHARGE)
                ),
                None,
            )
            # Only Gmail's own "unread" counts: a mail that doesn't say is taken as read.
            read = c.mail.get("unread") is not True
            if again is None:
                charges.append(c)
                opened.append(read)
            elif read:
                opened[again] = True  # one of the two mails about this charge was opened
        if not charges:
            continue
        unopened = next((i for i, was_read in enumerate(opened) if was_read), len(opened))
        dates = [c.mail["date"] for c in charges]
        amounts = [c.amount for c in charges]
        says_so = any(c.says for c in charges)
        rhythm = _from_gaps(dates)
        if rhythm and not says_so:
            # Nothing but the dates says it recurs, so the dates have to be convincing: every
            # gap that rhythm, about the same amount each time (or three invoices or receipts,
            # whose amounts may differ: a cloud bill), a receipt by its sender or subject,
            # and not an order or a ride.
            steady = max(amounts) <= 1.25 * min(amounts)
            billed = len(charges) >= 3 and all(c.receipt for c in charges)
            if (
                not _regular(dates, rhythm)
                or not (steady or billed)
                or any(c.one_off for c in charges)
                or not any(c.in_head for c in charges)
            ):
                rhythm = None
        said = next((c.cadence for c in charges if c.cadence), None)
        every = 0.0
        if rhythm:
            cadence = rhythm  # what really happened beats "annual plan, billed monthly"
        elif says_so and said:
            cadence = said
        elif says_so and len(charges) >= 2:
            cadence = "repeating"  # at no rhythm with a name: every 3 months, say
            every = (dates[0] - dates[-1]).days / (len(dates) - 1)
            if every < 20:
                # Closer together than any plan charges and not weekly either: notices about
                # one charge, not a charge every few days. Counted once, and not in the total.
                if not charges[0].about_sub:
                    continue
                cadence, every = "once", 0.0
        elif charges[0].about_sub:
            cadence = "once"  # a subscription's receipt that doesn't say how often it comes
        else:
            continue  # a one-off purchase
        latest = charges[0].mail
        if g["ended"] and g["ended"] >= latest["date"]:
            continue  # cancelled since the last charge
        stale = {"weekly": 21, "monthly": 50, "yearly": 400}.get(cadence, 100)
        if (now - latest["date"]).days > stale:
            continue  # stopped coming: probably over already
        url, source = _cancel_link(g["name"], g["mails"])
        kind = (
            "bill"
            if LOAN.search(f"{g['name']} {latest.get('subject') or ''}")
            or (any(c.bill for c in charges) and not any(c.about_sub for c in charges))
            else "subscription"
        )
        # A bill's amount is whatever was used, and one charge has no price before it.
        was, rose_on = _rise(charges) if kind == "subscription" and cadence != "once" else (0.0, "")
        subs.append(
            Subscription(
                service=g["name"],
                amount=charges[0].amount,
                currency=charges[0].currency,
                cadence=cadence,
                last_charged=latest["date"].date().isoformat(),
                charges=len(charges),
                email_id=str(latest.get("id") or ""),
                email_subject=str(latest.get("subject") or ""),
                cancel_url=url,
                cancel_from=source,
                every_days=round(every, 1),
                # A bill by any of its mails (the others are its reminders and "payment
                # received" notes), unless one of them calls it a subscription or membership.
                kind=kind,
                unpaid=charges[0].unpaid_bill,
                was=was,
                rose_on=rose_on,
                unopened=unopened,
            )
        )
    # A Canadian's receipts print "$" and "CA$" for the same dollars: one currency, one total.
    # Only a receipt that says US$ or USD stays apart from those.
    own = own_dollar(s.currency for s in subs)
    for s in subs:
        if s.currency == "$" and own:
            s.currency = own
        elif s.currency == "USD" and not own:
            s.currency = "$"
    found = Found(sorted(subs, key=lambda s: (s.kind == "bill", -s.monthly)))  # subscriptions first
    listed = {_key(sub.service) for sub in subs}
    lapsed = []
    for key, g in groups.items():
        if key in listed or g["trouble"] is None:
            continue
        state, when = g["trouble"]
        if (now - when).days > LAPSE_DAYS:
            continue  # old news
        if g["paid"] and g["paid"] > when:
            continue  # it was paid since: whatever was wrong is over
        # A service is only "theirs" when something says they had a plan with it: a charge
        # that went through, or the notice itself speaks of a membership, plan or account.
        about = any(SUB_WORD.search(f"{m.get('subject') or ''}\n{m.get('text') or ''}"[:1500]) or ON_HOLD.search(str(m.get("subject") or "")) for m in g["mails"])
        # ... or it has told them more than once: a payment tried again and again is a
        # plan's renewal, whatever words the notice uses.
        if not (g["paid"] or about or g.get("troubles", 0) >= 2):
            continue
        lapsed.append(
            Lapsed(
                service=g["name"],
                state=state,
                when=when.date().isoformat(),
                last_paid=g["paid"].date().isoformat() if g["paid"] else None,
            )
        )
    found.lapsed = sorted(lapsed, key=lambda item: item.when, reverse=True)
    found.read_back_to = read_back_to(emails)
    found.not_read = not_read(emails)
    return found


def _and(names: Iterable[str]) -> str:
    """ "A", "A and B", "A, B and C"."""
    items = list(names)
    return " and ".join([", ".join(items[:-1]), items[-1]]) if len(items) > 1 else "".join(items)


def subscriptions_report(subs: list[Subscription]) -> tuple[str, str, list[str]]:
    """Title, body and lines for the notification card. The body says what the title's total
    leaves out (another currency, a first receipt that doesn't say how often), how far back
    the scan read when it couldn't read it all, and how many mails it couldn't fetch."""
    since = getattr(subs, "read_back_to", None)
    failed = getattr(subs, "not_read", "")
    lapsed: list[Lapsed] = list(getattr(subs, "lapsed", []) or [])
    # Said, never left out: "only Adobe" was the whole answer to someone whose Netflix was
    # on hold, whose Claude payment had failed three times that month and whose Prime had
    # just ended. They asked what they pay for; what they stopped paying for is the news.
    not_now = (
        f"{len(lapsed)} more {'is' if len(lapsed) == 1 else 'are'} not being charged right now "
        f"(listed below): {', '.join(item.service for item in lapsed)}. "
        if lapsed
        else ""
    )
    bills = [s for s in subs if s.kind == "bill"]
    subs_only = [s for s in subs if s.kind != "bill"]
    billed = (
        f"{len(bills)} regular bill{'s' if len(bills) != 1 else ''} (listed below) "
        f"{'is' if len(bills) == 1 else 'are'} not in that total. "
        if bills
        else ""
    )
    if not subs_only and (lapsed or bills):
        return (
            "Nothing is being charged right now",
            not_now
            + (billed.replace(" not in that total", " bills, not subscriptions") if bills else "")
            + "I only see what sends mail to this mailbox."
            + (f" {failed}" if failed else ""),
            [s.line() for s in bills] + [item.line() for item in lapsed],
        )
    if not subs:
        return (
            "No subscriptions found",
            (
                f"I didn't find any recurring charges in your receipts since {said_day(since)}. "
                "There was more mail than I could read, so older charges may be missing."
                if since
                else "I looked through a year of receipts and didn't find any recurring charges."
            )
            + " I only see what sends a receipt to this mailbox, so a service that mails none "
            "(or mails another address) isn't here."
            + (f" {failed}" if failed else ""),
            [],
        )
    by_currency: dict[str, float] = {}
    doubtful = [s for s in subs_only if s.cadence != "once" and s.monthly > TOO_MUCH_A_MONTH]
    for s in subs_only:
        if s.cadence != "once" and s not in doubtful:
            by_currency[s.currency] = by_currency.get(s.currency, 0.0) + s.monthly
    once = len([s for s in subs_only if s.cadence == "once"])
    n = len(subs_only)
    rose = [s for s in subs_only if s.rose]
    forgotten = [s for s in subs_only if s.maybe_forgotten]
    others: list[str] = []
    if by_currency:
        main = max(by_currency, key=by_currency.get)  # type: ignore[arg-type]
        others = [money(v, c) for c, v in by_currency.items() if c != main]
        title = f"{money(by_currency[main], main)} a month in subscriptions"
    else:  # nothing whose rhythm is known: no total to give
        title = f"{n} subscription{'s' if n != 1 else ''} charged once so far"
    body = (
        f"{n} recurring charge{'s' if n != 1 else ''}, biggest first. "
        + (f"Not in that total: {' and '.join(others)} a month in other currencies. " if others else "")
        + (
            f"{once} of them {'has' if once == 1 else 'have'} been charged once and "
            f"{'does' if once == 1 else 'do'}n't say how often, so "
            f"{'it is' if once == 1 else 'they are'} not in the total. "
            if once and by_currency
            else ""
        )
        + (
            f"{', '.join(s.service for s in doubtful)} "
            f"{'is' if len(doubtful) == 1 else 'are'} listed but not in that total: "
            f"{'that is' if len(doubtful) == 1 else 'those are'} too much to be a subscription, "
            "so I may have misread the mail. Check it. "
            if doubtful
            else ""
        )
        + billed
        + not_now
        + (
            f"{len(rose)} went up in price: "
            + _and(f"{s.service} ({money(s.was, s.currency)} to {money(s.amount, s.currency)})" for s in rose)
            + ". "
            if rose
            else ""
        )
        # Unopened mail is all that is known. Whether they still use it is theirs to say.
        + (
            f"You may have forgotten {len(forgotten)}: "
            + _and(f"{s.service} (its last {s.unopened} receipts are unopened)" for s in forgotten)
            + ". "
            if forgotten
            else ""
        )
        + "I only see what sends a receipt to this mailbox, so a service that mails none "
        "(or mails another address) isn't here. "
        + 'Say "cancel" and the name, and I\'ll open its cancel page.'
        + (
            f" I could only read back to {said_day(since)}, so older charges may be missing."
            if since
            else ""
        )
        + (f" {failed}" if failed else "")
    )
    return title, body, [s.line() for s in subs] + [item.line() for item in lapsed]


# Mail whose SUBJECT is about money, a plan or its payment. In a busy mailbox the wide
# search below is used up by a month of mail that merely mentions a payment somewhere
# (live, 13 November: 300 mails reached back to 12 October, so a receipt from September
# was never read and a monthly charge could not be told from a single one). The same
# number of mails chosen by their subject reached back seven months.
_BY_SUBJECT = (
    "-category:promotions subject:(receipt OR invoice OR payment OR subscription OR membership "
    'OR renewal OR renewed OR billing OR bill OR unsuccessful OR declined OR "on hold" OR paused '
    "OR cancelled OR canceled OR ended)"
)


def subscriptions_scans() -> list[tuple[str, int]]:
    """The searches a subscription scan makes, with how many mails each may read: the wide
    one (anything that says receipt, bill, renewal... anywhere), then the year by subject in
    two halves, so the older half is not crowded out by the newer."""
    return [
        (subscriptions_query(), 300),
        (f"newer_than:200d {_BY_SUBJECT}", 500),
        (f"older_than:200d newer_than:400d {_BY_SUBJECT}", 400),
    ]


def merged(scans: list[Any]) -> Fetched:
    """Several scans as one: each mail once. It counts as cut short only when the by-subject
    scans were (the wide one always is, in a busy mailbox, and the others cover for it)."""
    out = Fetched()
    seen: set[str] = set()
    for mails in scans:
        for m in mails:
            key = str(m.get("id") or id(m))
            if key not in seen:
                seen.add(key)
                out.append(m)
        out.failed += int(getattr(mails, "failed", 0) or 0)
    focused = scans[1:] or scans
    out.cut = any(getattr(mails, "cut", False) for mails in focused)
    return out


def subscriptions_query() -> str:
    """What the scan asks Gmail for: every word the gate accepts a receipt or a bill by. (It
    used to leave out "bill" and "amount due", so a bill that said nothing else was never
    fetched.)"""
    return (
        "newer_than:400d -category:promotions {receipt invoice bill subscription renewal renewed "
        'membership payment billed charged "amount due" "your plan" dues cancelled canceled '
        'unsuccessful declined paused "on hold"}'
    )


def match_subscription(subs: list[Subscription], said: str) -> Subscription | None:
    k = _key(said)
    words = [w for w in k.split() if w not in ("my", "the", "subscription", "membership", "plan")]
    if not words:
        return None
    for s in subs:
        if all(w in _key(s.service) for w in words):
            return s
    return next((s for s in subs if any(w in _key(s.service) for w in words)), None)


# ------------------------------------------------------------------ returns

MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
DATE = (
    rf"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?"
    rf"(?:(?:{MONTHS})[a-z]*\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{MONTHS})[a-z]*\.?(?:,?\s+\d{{4}})?"
    rf"|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}/\d{{1,2}}/\d{{2,4}}"
    # "19.11.2026", as much of Europe writes it (four-digit year only: "1.2.34" is a version)
    rf"|(?<![\d.])\d{{1,2}}\.\d{{1,2}}\.\d{{4}}(?![\d.]))"
)
RETURN_BY = [
    re.compile(
        rf"return(?:ed|s)?\b[^.\n]{{0,40}}?\b(?:by|until|through|thru|before|no later than):?\s+(?P<d>{DATE})",
        re.I,
    ),
    re.compile(rf"return window (?:closes|ends|is open until)\s+(?:on\s+)?(?P<d>{DATE})", re.I),
    re.compile(
        rf"eligible for (?:a )?(?:return|refund)[^.\n]{{0,20}}?(?:until|through|by)\s+(?P<d>{DATE})",
        re.I,
    ),
    re.compile(rf"returnable (?:until|through|by)\s+(?P<d>{DATE})", re.I),
]
# The usual return windows of big stores, from purchase or from delivery. Only used when the
# order email doesn't say, and always shown as "usual policy" so the user checks the order.
POLICIES = {
    "amazon": (30, "delivery"),
    "walmart": (90, "purchase"),
    "target": (90, "purchase"),
    "best buy": (15, "purchase"),
    "apple": (14, "delivery"),
    "nike": (60, "purchase"),
}
ORDER_NO = re.compile(
    # One run of separators, not three neighbouring \s* (they backtracked for minutes on a
    # newsletter full of spaces).
    r"order[ \t]{0,3}(?:#|no\.?|number)?[\s:#]{0,6}(?P<n>(?=[A-Z0-9-]{0,40}[0-9])[A-Z0-9][A-Z0-9-]{4,40})", re.I
)
ORDER_MAIL = re.compile(
    r"order|shipped|has shipped|on (?:its|the) way|out for delivery|delivered|your package|purchase",
    re.I,
)
RETURNED = re.compile(
    r"return (?:received|complete|processed|started)|refund (?:issued|processed|complete)|your refund",
    re.I,
)


def _numbers_date(text: str, ref: datetime, day_first: bool) -> datetime | None:
    """'11/30/2026', '25/11/2026', '19.11.2026'. Dots are always day first. Slashes are month
    first (as the stores here write them) unless that isn't a date, ``day_first`` says the
    mail writes them the other way, or it would be long before the mail was sent while day
    first is not: "05/12/2026" in an October mail is 5 December, not last May."""
    m = re.fullmatch(r"(\d{1,2})([/.])(\d{1,2})\2(\d{2}|\d{4})", text)
    if not m or (m.group(2) == "." and len(m.group(4)) == 2):  # "1.2.34" is a version
        return None
    a, b, year = int(m.group(1)), int(m.group(3)), int(m.group(4))
    year += 2000 if year < 100 else 0

    def on(day: int, month: int) -> datetime | None:
        try:
            return datetime(year, month, day, tzinfo=ref.tzinfo)
        except ValueError:
            return None

    month_first, day_1st = on(b, a), on(a, b)
    if m.group(2) == "." or month_first is None:
        return day_1st
    if day_1st is None:
        return month_first
    if day_first:
        return day_1st
    early = ref - timedelta(days=31)
    return day_1st if month_first < early <= day_1st else month_first


def parse_date(text: str, ref: datetime, day_first: bool = False) -> datetime | None:
    """'Nov 30, 2026', '30 November', 'Monday, December 7', '2026-11-30', '11/30/2026',
    '19.11.2026', at midnight in ref's zone. A date without a year is the one closest after ref
    minus a month. ``day_first``: this mail writes 25/11/2026, so 05/12 is 5 December."""
    numbers = _numbers_date(text.strip().rstrip(".,"), ref, day_first)
    if numbers is not None:
        return numbers
    t = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", text.strip().rstrip(".,"), flags=re.I)
    t = re.sub(r"^(mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+", "", t, flags=re.I)
    t = re.sub(r"\bsept\b", "sep", t, flags=re.I).replace(".", "").replace(",", "")
    for fmt in ("%b %d %Y", "%B %d %Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=ref.tzinfo)
        except ValueError:
            pass
    for fmt in ("%b %d", "%B %d", "%d %b", "%d %B"):
        try:
            d = datetime.strptime(t, fmt)
        except ValueError:
            continue
        best = None
        for year in (ref.year - 1, ref.year, ref.year + 1):
            try:
                cand = d.replace(year=year, tzinfo=ref.tzinfo)
            except ValueError:
                continue
            if cand >= ref - timedelta(days=31) and (best is None or cand < best):
                best = cand
        return best
    return None


@dataclass
class Order:
    store: str
    item: str
    order_no: str | None
    ordered: str  # ISO date of the first email
    delivered: str | None = None
    return_by: str | None = None
    basis: str = ""  # "the email says so" / "Amazon's usual 30 days from delivery" / ""
    email_id: str = ""
    returned: bool = False
    emails: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{_key(self.store)}:{self.order_no or _key(self.item)[:40]}"

    def days_left(self, now: datetime) -> int | None:
        if not self.return_by:
            return None
        end = datetime.fromisoformat(self.return_by).date()
        return (end - now.date()).days

    def line(self, now: datetime) -> str:
        what = f"{self.store}, {self.item}" if self.item else self.store
        left = self.days_left(now)
        if left is None:
            return f"{what}: no return date yet" + (
                " (the window starts when it arrives)" if self.basis == "on delivery" else ""
            )
        end = datetime.fromisoformat(self.return_by)  # type: ignore[arg-type]
        when = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
        usual = " (usual policy)" if self.basis.startswith("usual") else ""
        return f"{what}: return by {end:%a} {end.day} {end:%b}, {when}{usual}"


def _item(subject: str, text: str) -> str:
    m = re.search(r"[\"“'‘](.{3,80}?)[\"”'’]", subject)
    if m:
        return m.group(1).strip()
    m = re.search(r"^\s*(?:item|product|items? ordered)\s*:\s*(.{3,80})$", text, re.I | re.M)
    if m:
        return m.group(1).strip()
    m = re.search(r"your order of (.{3,60}?)(?: has| is| was|$)", subject, re.I)
    return m.group(1).strip() if m else ""


def find_orders(emails: list[dict[str, Any]], now: datetime) -> list[Order]:
    """Orders with their return deadlines, soonest first. Shipping, delivery and return emails
    for the same order (same store and order number) are read together."""
    orders: dict[str, Order] = {}
    for e in sorted((e for e in emails if e.get("date")), key=lambda e: e["date"]):
        text = f"{e['subject']}\n{e['text']}"
        if not ORDER_MAIL.search(text) and not RETURNED.search(text):
            continue
        store = merchant(e["from"], e["subject"], e["text"])
        number = next(
            (
                m.group("n").upper()
                for m in ORDER_NO.finditer(text)
                if re.search(r"\d", m.group("n"))
            ),
            None,
        )
        item = _item(e["subject"], e["text"])
        key = f"{_key(store)}:{number or _key(item)[:40] or e['id']}"
        o = orders.get(key)
        if o is None:
            if RETURNED.search(text):
                continue  # a refund for an order we never saw
            o = orders[key] = Order(
                store=store,
                item=item,
                order_no=number,
                ordered=e["date"].date().isoformat(),
                email_id=e["id"],
            )
        o.emails.append(e["id"])
        o.item = o.item or item
        if RETURNED.search(text):
            o.returned = True
            continue
        if re.search(r"\bdelivered\b", e["subject"], re.I):
            o.delivered = e["date"].date().isoformat()
        for rule in RETURN_BY:
            hit = rule.search(text)
            if hit and (d := parse_date(hit.group("d"), e["date"])):
                o.return_by, o.basis = d.date().isoformat(), "the email says so"
                break
    out = []
    for o in orders.values():
        if o.returned:
            continue
        if o.basis != "the email says so":
            policy = next((p for name, p in POLICIES.items() if name in _key(o.store)), None)
            if policy:
                days, start = policy
                base = o.delivered if start == "delivery" else o.ordered
                if base:
                    end = datetime.fromisoformat(base) + timedelta(days=days)
                    o.return_by = end.date().isoformat()
                    o.basis = f"usual: {o.store}'s {days} days from {start}"
                else:
                    o.basis = "on delivery"
        out.append(o)
    open_ = [o for o in out if o.days_left(now) is None or o.days_left(now) >= 0]  # type: ignore[operator]
    return sorted(open_, key=lambda o: (o.return_by is None, o.return_by or ""))


def orders_query() -> str:
    return (
        'newer_than:120d {"order confirmation" "your order" "has shipped" shipped delivered '
        '"out for delivery" "order #" "return by" refund}'
    )


def reminder_day(o: Order, now: datetime, ahead: int = 3) -> datetime | None:
    """When to remind them: a few days before the window closes, at 10 am. None if there's no
    deadline, or it's so close the card they're seeing now is the reminder."""
    if not o.return_by:
        return None
    end = datetime.fromisoformat(o.return_by).replace(hour=10, tzinfo=now.tzinfo)
    for back in (ahead, 1):
        when = end - timedelta(days=back)
        if when > now:
            return when
    return None


def returns_report(orders: list[Order], now: datetime) -> tuple[str, str, list[str]]:
    dated = [o for o in orders if o.return_by]
    if not orders:
        return "Nothing to return", "No recent orders with a return window open.", []
    first = dated[0] if dated else None
    if first:
        left = first.days_left(now)
        title = f"{len(dated)} order{'s' if len(dated) != 1 else ''} you can still return"
        body = (
            f"Soonest: {first.store}"
            + (f", {first.item}" if first.item else "")
            + (f", {left} days left." if left and left > 1 else ", closing very soon.")
            + " I'll remind you a few days before each one closes."
        )
    else:
        title, body = "Orders on the way", "Their return windows start when they arrive."
    return title, body, [o.line(now) for o in orders]


# ------------------------------------------------------------------ saved state


class MailWatchStore:
    """The last scan's results (so "cancel Netflix" knows where its page is) and the orders
    already reminded about (so a daily scan only speaks up about new ones)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            self.data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")

    def subscriptions(self) -> list[Subscription]:
        return [Subscription(**s) for s in self.data.get("subscriptions", [])]

    def set_subscriptions(self, subs: list[Subscription]) -> None:
        self.data["subscriptions"] = [asdict(s) for s in subs]
        self.save()

    def ignored(self) -> set[str]:
        """The services the user said aren't subscriptions; scans leave them out."""
        return set(self.data.get("ignored", []))

    def not_a_subscription(self, name: str) -> str | None:
        """ "Lyft isn't a subscription": remember that, and take it off the last list. Returns
        the service's name as saved, or None when nothing in the last list matches."""
        sub = match_subscription(self.subscriptions(), name)
        if sub is None:
            return None
        self.data["ignored"] = sorted(self.ignored() | {sub.service})
        self.data["subscriptions"] = [
            s for s in self.data.get("subscriptions", []) if s.get("service") != sub.service
        ]
        self.save()
        return sub.service

    def seen_orders(self) -> set[str]:
        return set(self.data.get("orders_seen", []))

    def reminded(self) -> set[str]:
        return set(self.data.get("reminded", []))

    def mark_reminded(self, key: str) -> None:
        self.data["reminded"] = sorted(self.reminded() | {key})[-500:]
        self.save()

    def mark_orders(self, keys: set[str]) -> None:
        self.data["orders_seen"] = sorted(self.seen_orders() | keys)[-500:]
        self.save()
