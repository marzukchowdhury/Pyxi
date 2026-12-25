"""``find_book``: one certain book, in the edition they need, for the least it can be had.

"Find me Campbell Biology 12th edition, the cheapest you can" is not a search for something like
it: until 24 December it went through find_products, which came back with a study guide and
another book of the same authors. Here the edition is settled first (its ISBN, found on pages
that name the edition), and only listings with that number count. Prices are what it costs to
have it: the shop's price with its postage to their country, in their own money.

The card (event ``products`` with ``book``) is a ladder: the cheapest copy on top, then the next
kinds of copy (new, another shop), and a free one to borrow when there is one. Every price, state
and link comes from a page read here. A shop that turns a plain read away is left alone.
"""

from __future__ import annotations

import asyncio
import html as htmlmod
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote_plus, urlencode

import httpx
from otto.llm.base import ToolSpec

from pyxi import shopping, web
from pyxi.companion import answers, shopper

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

SPEC = ToolSpec(
    name="find_book",
    description=(
        "Find one certain book for the least money: 'find me Campbell Biology 12th edition, the cheapest you can', "
        "'where can I get Atomic Habits cheap', 'I need this textbook, used is fine'. Settles the exact edition, compares "
        "used and new copies with postage, looks for a free one to borrow, and puts it on a card; Pyxi says the price when "
        "it is ready, in about 20 seconds. In the reply where you call it, `say` one short line that you're looking, with "
        "no price. Always this for a named book, never find_products or web_search. Not for 'recommend me a good book'."
    ),
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "The title alone, no edition or author."},
            "author": {"type": "string", "description": "When they said it or you are sure of it."},
            "edition": {"type": "string", "description": "Only if they said one: '12th'."},
            "isbn": {"type": "string", "description": "Only if they gave it or it is on their screen."},
            "condition": {"type": "string", "enum": ["any", "new", "used"]},
            "language": {"type": "string", "description": "Only if not English."},
        },
        "required": ["title"],
    },
)
TOOLS = {SPEC.name}

READ_S = 16.0
PAGE_BYTES = 4_000_000
EDITIONS = 3  # ISBNs of the edition that are priced (hardcover, paperback, loose-leaf)
RUNGS = 4
_ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth".split()  # noqa: SIM905
_NOT_IT = re.compile(
    r"(?i)\b(summary|study guide|workbook|work book|analysis|companion|notes|journal|flash ?cards?|test bank|solutions?|"
    r"key takeaways|student guide|lab manual|quiz\w*|review of|planner|audio ?cd|box(?:ed)? set|bundle)\b"
)


# ------------------------------------------------------------------------------ numbers of books
def isbn13(raw: str) -> str:
    """A real ISBN as its 13 digits ("" when the check digit says it isn't one)."""
    d = re.sub(r"[^0-9Xx]", "", raw or "").upper()
    if len(d) == 10 and re.fullmatch(r"\d{9}[\dX]", d):
        if sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(d)) % 11:
            return ""
        core = "978" + d[:9]
        return core + str(-sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(core)) % 10)
    if len(d) == 13 and d.isdigit() and d[:3] in ("978", "979"):
        return d if sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(d)) % 10 == 0 else ""
    return ""


def isbn10(thirteen: str) -> str:
    """The old number, which is also what Amazon calls a printed book."""
    if not thirteen.startswith("978"):
        return ""
    core = thirteen[3:12]
    last = -sum((10 - i) * int(c) for i, c in enumerate(core)) % 11
    return core + ("X" if last == 10 else str(last))


def edition_number(words: str) -> int:
    low = (words or "").lower()
    if m := re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", low):
        return int(m.group(1))
    return next((i for i, w in enumerate(_ORDINALS, 1) if w in low), 0)


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


_FOUND = re.compile(r"(?<![\d-])(97[89][-\s]?(?:\d[-\s]?){9}\d|(?:\d[-\s]?){9}[\dXx])(?![\d-])")


def isbns_in(text: str) -> list[str]:
    return list(dict.fromkeys(n for m in _FOUND.finditer(text) if (n := isbn13(m.group(1)))))


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.casefold()) if len(w) > 2 and w not in ("the", "and", "for", "with")}


def same_book(title: str, name: str) -> bool:
    """Is a listing's name this book, not a summary of it or a workbook that goes with it?"""
    extra = _NOT_IT.search(name)
    if extra and not re.search(rf"(?i)\b{re.escape(extra.group(1))}\b", title):
        return False
    want = _words(title)
    return bool(want) and want <= _words(name)


# ------------------------------------------------------------------------------ what a shop has
@dataclass
class Copy:
    price: float  # what the copy itself costs
    currency: str
    store: str
    url: str
    new: bool
    state: str = ""  # "good", "like new"
    seller: str = ""
    ship: float | None = None  # None: the page doesn't say
    name: str = ""
    author: str = ""
    isbn: str = ""
    image: str = ""
    cover: str = ""  # "Hardcover"
    note: str = ""

    @property
    def total(self) -> float:
        return self.price + (self.ship or 0.0)


def abebooks_copies(page: str) -> list[Copy]:
    """The copies on an AbeBooks results page: the figures from the page's own data, the state
    and the postage from each listing."""
    said: dict[str, str] = {}
    parts = re.split(r'data-test-id="listing-item-(\d+)"', page)
    for sku, block in zip(parts[1::2], parts[2::2], strict=False):
        block = re.sub(r"<(script|style)\b.*?</\1>", " ", block[:60_000], flags=re.S)
        said[sku] = " ".join(htmlmod.unescape(re.sub(r"<[^>]+>", " ", block)).split())
    out = []
    for raw in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", page, re.S):
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        for el in data.get("itemListElement") or [] if isinstance(data, dict) else []:
            item = el.get("item") if isinstance(el, dict) else None
            offer = item.get("offers") if isinstance(item, dict) else None
            if not isinstance(offer, dict) or "InStock" not in str(offer.get("availability")):
                continue
            try:
                price = float(offer["price"])
                url = str(offer["url"])
            except (KeyError, TypeError, ValueError):
                continue
            words = said.get(str(offer.get("sku")), "")
            state = m.group(1) if (m := re.search(r"Condition: (?:Used - )?([A-Z][a-z]+(?: [a-z]+)?)", words)) else ""
            ship = None
            if m := re.search(r"([\d,]+\.\d\d) shipping", words):
                ship = float(m.group(1).replace(",", ""))
            elif re.search(r"(?i)free shipping", words):
                ship = 0.0
            language = m.group(1) if (m := re.search(r"Language: (\w+)", words)) else ""
            notes = [
                label for label, pattern in (
                    ("international edition", r"(?i)international edition|global edition"),
                    ("loose-leaf", r"(?i)loose[- ]?leaf|unbound"),
                    ("ex-library", r"(?i)ex[- ]library"),
                    ("no access code", r"(?i)\bno (?:cd ?/ ?)?(?:online )?access code|without access code|access code (?:is )?not included"),
                ) if re.search(pattern, words)
            ]  # fmt: skip
            author = item.get("author")
            out.append(
                Copy(
                    price=price, currency=str(offer.get("priceCurrency") or "USD"), store="AbeBooks",
                    url=url if url.startswith("https://www.abebooks.") else "",
                    new="NewCondition" in str(offer.get("itemCondition")), state=state.lower(), ship=ship,
                    seller=str((offer.get("seller") or {}).get("name") or "")[:40],
                    name=str(item.get("name") or ""), isbn=isbn13(str(item.get("isbn") or "")),
                    author=str(author.get("name") if isinstance(author, dict) else author or "")[:60],
                    image=str(item.get("image") or ""),
                    cover=str(item.get("bookFormat") or "").rsplit("/", 1)[-1],
                    note=", ".join(notes[:2]) + (f"|{language}" if language else ""),
                )
            )  # fmt: skip
    for c in out:
        c.note, _, lang = c.note.partition("|")
        c.cover = f"{c.cover}|{lang}"
    return [c for c in out if c.url and c.price > 0]


async def _page(url: str, gate: asyncio.Semaphore) -> str:
    try:
        async with gate:
            raw, _ = await asyncio.wait_for(answers._get(url, PAGE_BYTES), READ_S)
        return raw.decode("utf-8", "replace")
    except (TimeoutError, httpx.HTTPError, ValueError) as exc:
        log.info("bookshop: %s: %s", answers._host(url), type(exc).__name__)
        return ""


def _abe(**query: str) -> str:
    return "https://www.abebooks.com/servlet/SearchResults?" + urlencode({**query, "sortby": "17"})


async def _amazon(number: str, title: str, cc: str, gate: asyncio.Semaphore) -> Copy | None:
    """The copy Amazon sells itself under this very number."""
    ten = isbn10(number)
    if not ten:
        return None
    url = f"https://www.amazon.{answers._TLDS.get(cc, 'com')}/dp/{ten}"
    page = await _page(url, gate)
    if number not in page.replace("-", "") or shopping.looks_blocked(page):
        return None
    got = await asyncio.to_thread(shopper.product_details, page)
    paid = shopping.parse_price(got.get("price") or "", shopping.site_currency(url))
    name = m.group(1) if (m := re.search(r'id="productTitle"[^>]*>\s*([^<]+)<', page)) else ""
    if not paid or paid[0] <= 0 or got.get("in_stock") is False or not same_book(title, htmlmod.unescape(name) or title):
        return None
    rented = re.search(r'id="(?:rentBuySection|rental[^"]*)"', page) and not re.search(r'id="newAccordionRow', page)
    used = bool(re.search(r'id="usedAccordionRow', page)) and not re.search(r'id="newAccordionRow|id="newBuyBox', page)
    if rented:
        return None
    return Copy(price=paid[0], currency=paid[1], store="Amazon", url=url, new=not used, isbn=number, name=name.strip())


async def _rate(source: str, target: str) -> float:
    """The European Central Bank's rate of the day, for showing a price in their money."""
    if source == target:
        return 1.0
    try:
        raw, _ = await asyncio.wait_for(
            answers._get(f"https://api.frankfurter.dev/v1/latest?base={source}&symbols={target}", 20_000), 6.0
        )
        return float(json.loads(raw)["rates"][target])
    except Exception:
        log.info("bookshop: no exchange rate today")
        return 0.0


# ------------------------------------------------------------------------------ which one it is
_WHICH = (
    "Search results about a book are below. Give the ISBNs of exactly this book in exactly this edition, in print "
    "(hardcover, paperback, loose-leaf), best evidence first. Not an ebook, not a study guide, workbook, lab manual or "
    "test bank, not another book by the same authors, not another edition. An ISBN counts only when the text names the "
    'edition with it. JSON only: {"isbns": ["..."], "author": "<the first author, or empty>"}. None is certain: {"isbns": []}.'
)


async def which_edition(brain: Brain, title: str, author: str, n: int, spent: list[float]) -> tuple[list[str], str]:
    """The ISBNs of the edition they asked for, and its author."""
    name = f"{title} {ordinal(n)} edition {author}".strip()
    asks = [f"{name} ISBN", f"{title} {ordinal(n)} edition isbn 9780 hardcover paperback"]

    async def look(q: str) -> list[Any]:
        try:
            return await asyncio.wait_for(web.search(q, 8), 12.0)
        except Exception:
            return []

    async def library() -> str:
        try:
            query = urlencode({"q": f"{title} {author}".strip(), "limit": 3, "fields": "key,title,author_name"})
            raw, _ = await asyncio.wait_for(answers._get(f"https://openlibrary.org/search.json?{query}", 400_000), 8.0)
            keys = [d["key"] for d in json.loads(raw).get("docs") or [] if same_book(title, d.get("title") or "")]
            pages = await asyncio.gather(*(answers._get(f"https://openlibrary.org{k}/editions.json?limit=80", 1_500_000) for k in keys[:2]))
            rows = [e for p, _ in pages for e in json.loads(p).get("entries") or []]
        except Exception:
            return ""
        return "\n".join(
            f"{e.get('title')}, {e.get('edition_name')}, {e.get('publish_date')}, ISBN {' '.join(e.get('isbn_13') or e.get('isbn_10') or [])}"
            for e in rows if e.get("edition_name")
        )[:6000]

    first, second, shelf = await asyncio.gather(look(asks[0]), look(asks[1]), library())
    text = "\n\n".join(f"{h.title}\n{h.snippet}\n{h.url}" for h in {h.url: h for h in [*first, *second]}.values())
    text = f"{text}\n\n{shelf}"
    there = isbns_in(text)
    if not there:
        return [], ""
    reply = await shopper._ask(brain.llm, _WHICH, f"The book: {name}\n\n{text[:24000]}", spent)
    if not isinstance(reply, dict):
        return [], ""
    said = [i for raw in reply.get("isbns") or [] if (i := isbn13(str(raw))) in there]  # only one that was read
    return list(dict.fromkeys(said))[:EDITIONS], str(reply.get("author") or "")[:60]


async def _borrow(title: str, author: str) -> dict[str, str] | None:
    """A copy the Internet Archive lends or gives away, through Open Library."""
    try:
        query = urlencode({"title": title, **({"author": author} if author else {}), "limit": 5, "fields": "key,title,ebook_access"})
        raw, _ = await asyncio.wait_for(answers._get(f"https://openlibrary.org/search.json?{query}", 400_000), 8.0)
        for d in json.loads(raw).get("docs") or []:
            if d.get("ebook_access") in ("borrowable", "public") and same_book(title, d.get("title") or ""):
                return {"url": f"https://openlibrary.org{d['key']}", "how": d["ebook_access"]}
    except Exception:
        log.info("bookshop: the library didn't answer")
    return None


# ------------------------------------------------------------------------------ the ladder
def ladder(copies: list[Copy], wish: str) -> list[Copy]:
    """The cheapest copy, then the cheapest of each other kind, up to four."""
    copies = sorted((c for c in copies if wish == "any" or c.new == (wish == "new")), key=lambda c: (round(c.total + (8 if c.ship is None else 0), 2), _worn(c)))
    rungs: list[Copy] = []
    kinds: set[tuple[Any, ...]] = set()
    for c in copies:
        kind = (c.new, c.store, "international" in c.note)
        if kind not in kinds:
            kinds.add(kind)
            rungs.append(c)
    if len(rungs) < 3:  # one kind only: the next copies of it are the choice there is
        rungs += [c for c in copies if all(c is not r for r in rungs)][: 3 - len(rungs)]
    return sorted(rungs[:RUNGS], key=lambda c: (round(c.total, 2), _worn(c)))


def _worn(c: Copy) -> int:
    """At the same price, the better copy goes first."""
    order = ("", "as new", "like new", "fine", "near fine", "very good", "good", "fair", "acceptable", "poor")
    return 0 if c.new else order.index(c.state) if c.state in order else 6


def label(c: Copy) -> str:
    return "New" if c.new else f"Used, {c.state}" if c.state and c.state != "used" else "Used"


async def research(brain: Brain, wish: dict[str, str], status: Any, spent: list[float]) -> dict[str, Any] | str:
    """The card, or a plain line saying why there is none."""
    title, author, cc = wish["title"], wish["author"], answers.country()
    n = edition_number(wish["edition"])
    gate = asyncio.Semaphore(3)
    numbers = [i] if (i := isbn13(wish["isbn"])) else []
    if n and not numbers:
        await status(f"Finding the {ordinal(n)} edition")
        numbers, found = await which_edition(brain, title, author, n, spent)
        author = author or found
        if not numbers:
            return (
                f"I couldn't pin down which one is the {ordinal(n)} edition of {title}, and I won't guess. If you have the "
                "ISBN, from the syllabus or the back cover, give me that."
            )
    await status("Comparing shops")
    money, sign = {"ca": "CAD", "uk": "GBP", "au": "AUD"}.get(cc, "USD"), answers.MONEY[cc][1]
    borrow = asyncio.ensure_future(_borrow(title, author))
    rate = asyncio.ensure_future(_rate("USD", money))
    language = (wish["language"] or "English").casefold()
    if numbers:
        pages = await asyncio.gather(*(_page(_abe(isbn=i), gate) for i in numbers))
        copies = [c for p in pages for c in await asyncio.to_thread(abebooks_copies, p) if c.isbn in numbers]
        copies += [c for c in await asyncio.gather(*(_amazon(i, title, cc, gate) for i in numbers)) if c]
    else:
        page = _page(_abe(tn=title, **({"an": author} if author else {})), gate)
        shop = f"https://www.amazon.{answers._TLDS.get(cc, 'com')}/s?k={quote_plus(f'{title} {author}'.strip())}&i=stripbooks"
        page_, rows = await asyncio.gather(page, shopper.read_results(shop, gate))
        copies = [c for c in await asyncio.to_thread(abebooks_copies, page_) if same_book(title, c.name)]
        copies = [c for c in copies if (lang := c.cover.partition("|")[2].casefold()) == language or (not lang and language == "english")]
        # A printed book's number at Amazon is its ISBN; an ebook's or an audiobook's isn't one.
        printed = [i for r in rows if same_book(title, r.name) and (i := isbn13(r.url.rsplit("/", 1)[-1]))]
        if author:
            printed = printed[:2]
        copies += [c for c in await asyncio.gather(*(_amazon(i, title, cc, gate) for i in printed[:2])) if c]
    per_dollar = await rate
    if not per_dollar:  # no rate: their own shop's prices only, or the foreign ones as they stand
        sign = sign if any(c.currency == money for c in copies) else "US$"
        copies = [c for c in copies if c.currency == (money if sign != "US$" else "USD")]
    for c in copies:
        if c.currency != money and per_dollar:
            c.price, c.ship, c.currency = c.price * per_dollar, None if c.ship is None else c.ship * per_dollar, money
    free = await borrow
    rungs = ladder(copies, wish["condition"])
    what = f"{title}, {ordinal(n)} edition" if n else title
    if not rungs:
        return f"I found {what}, but none of the shops I can read has a copy{' in that state' if wish['condition'] != 'any' else ''} right now."
    top = rungs[0]
    lead = next((c for c in [top, *copies] if c.image.startswith("https://")), None)
    photo = None
    if lead is not None:
        try:
            photo = await asyncio.wait_for(shopper.picture(shopper.Item("", "", "", 0, "", image=lead.image)), 8.0)
        except TimeoutError:
            pass
    about = lead or top
    shown = {
        "title": title, "author": author or about.author, "edition": f"{ordinal(n)} edition" if n else "",
        "exact": bool(numbers), "isbn": top.isbn,
    }  # fmt: skip
    steps = [
        {
            "label": label(c), "price": shopper._money(c.total, sign), "store": c.store, "url": c.url,
            "ship": "with postage" if c.ship else "free postage" if c.ship == 0 else "" if c.store == "Amazon" else "postage extra",
            **({"seller": c.seller} if c.seller else {}), **({"note": c.note} if c.note else {}),
        }
        for c in rungs
    ]  # fmt: skip
    dearest = next((c for c in reversed(rungs) if c.new), None)
    saves = round(dearest.total - top.total, 2) if dearest is not None and not top.new and dearest.total > top.total else 0
    card: dict[str, Any] = {
        "id": "products_" + secrets.token_hex(3),
        "title": title,
        "looked": len(copies),
        "items": [
            {
                "id": "book", "name": what, "label": "Cheapest", "price": steps[0]["price"], "store": top.store, "url": top.url,
                **({"photo": photo} if photo else {}),
            }
        ],
        "book": {**shown, "rungs": steps, **({"photo": photo} if photo else {}), **({"saves": shopper._money(saves, sign)} if saves >= 1 else {})},
        "sources": [],
    }  # fmt: skip
    if free:
        card["book"]["free"] = {
            "text": ("An edition free to read" if free["how"] == "public" else "An edition to borrow free") + " at Open Library", "url": free["url"],
        }  # fmt: skip
    elif top.isbn:
        card["book"]["free"] = {"text": "See if a library near you has it", "url": f"https://search.worldcat.org/search?q=bn%3A{top.isbn}"}
    return card


def spoken(card: dict[str, Any]) -> str:
    book, steps = card["book"], card["book"]["rungs"]

    def money(p: str) -> str:
        return re.sub(r"^(?:CA|US|A)(?=\$)", "", p)

    top = steps[0]
    line = f"Found it. The cheapest {book['title']}{', ' + book['edition'] + ',' if book['edition'] else ''} is {money(top['price'])}"
    line += f" {top['ship']}" if top["ship"] in ("with postage", "free postage") else " before postage" if top["ship"] else ""
    line += f", {top['label'].lower().replace(', ', ' and in ', 1) + ' condition' if ',' in top['label'] else top['label'].lower()}, at {top['store']}."
    if top.get("note"):
        line += f" It's marked {top['note']}."
    if not top["label"].startswith("New") and (new := next((s for s in steps if s["label"] == "New"), None)):
        line += f" New is {money(new['price'])}."
    if "Open Library" in (book.get("free") or {}).get("text", ""):
        line += " There's one to read free online too."
    return line


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    wish = {k: " ".join(str(args.get(k) or "").split())[:120] for k in ("title", "author", "edition", "isbn", "condition", "language")}
    if len(wish["title"]) < 2 and not isbn13(wish["isbn"]):
        return "find_book: which book? Ask them for its title."
    if wish["condition"] not in ("new", "used"):
        wish["condition"] = "any"
    if not wish["edition"] and (m := re.search(r"(?i)\b(\d{1,2}(?:st|nd|rd|th)?|" + "|".join(_ORDINALS) + r")\s+ed(?:ition|n)?\b", getattr(brain, "_user_text", "") or "")):
        wish["edition"] = m.group(1)
    wish["title"] = re.sub(r"(?i)[,(]?\s*\b\w+\s+ed(?:ition|n)?\b\.?\)?", "", wish["title"]).strip(" ,") or wish["title"]
    running = getattr(brain, "_shopping_task", None)
    key = json.dumps(wish).lower()
    if running is not None and not running.done():
        if getattr(brain, "_shopping_for", "") == key:
            return "find_book: you're already looking for exactly that. Say it's nearly done."
        running.cancel()
    had = getattr(brain, "_products", None)
    if had and had[0] == key and time.monotonic() - had[2] < shopper.SAME_FOR_S:
        await brain.hub.emit("products", card={**had[1], "id": "products_" + secrets.token_hex(3)})
        return None
    task = asyncio.ensure_future(_find(brain, wish, key))
    brain._shopping_task, brain._shopping_for = task, key  # type: ignore[attr-defined]
    brain._bg.add(task)
    task.add_done_callback(brain._bg.discard)
    task.add_done_callback(shopper._ended)
    return None


async def _find(brain: Brain, wish: dict[str, str], key: str) -> None:
    t0 = time.monotonic()
    job = await brain.jobs.track("Pyxi", f"Find the book {wish['title']}")
    if (me := asyncio.current_task()) is not None:
        brain.jobs._tasks[job.id] = me
    spent: list[float] = []
    ok, summary = False, "Stopped."
    card: dict[str, Any] | None = None

    async def status(message: str) -> None:
        await brain.hub.emit("job_event", job_id=job.id, agent="Pyxi", event="status", data={"message": message})

    try:
        got = await research(brain, wish, status, spent)
        if isinstance(got, str):
            summary = got
        else:
            card, ok, summary = got, True, spoken(got)
            brain._products = (key, card, time.monotonic())  # type: ignore[attr-defined]
            await brain.hub.emit("products", card=card)
    except Exception as exc:
        from pyxi.companion.brain import friendly_error

        log.exception("find_book failed")
        summary = f"I couldn't finish looking. {friendly_error(exc)}"
    finally:
        brain.jobs._tasks.pop(job.id, None)
        brain.turns.add_spend("shopping", sum(spent))
        await asyncio.shield(brain.jobs.settle(job, ok=ok, summary=summary, cost=sum(spent)))
        log.info("find_book: %s in %.1f s", "ok" if ok else "nothing", time.monotonic() - t0)
    told = summary
    if card:
        told = " ".join(f"{s['label']}: {s['price']} {s['ship']} at {s['store']}, {s['url']}" for s in card["book"]["rungs"]) + (
            " (On a card at the side. To open one: quick_action open_url with its address.)"
        )
    brain.history = [
        *brain.history[-11:],
        (f"(you looked for the book {wish['title']} for them)", f"({told} For another edition, state or book call find_book again.)"),
    ]
    brain._spawn(brain._say_when_free(summary, about="Pyxi", ended=time.monotonic(), fresh=60.0))
