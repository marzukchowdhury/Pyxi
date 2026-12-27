"""One trouble with their PC, from the first word to the end: what they said, what was really
seen, what was offered, changed and looked at again. In the order it happened, each line marked
with what it is, so a guess can never pass for something seen.

It is what the check's card shows as "so far", what stops a command of the model's own while a
trouble is open (pc_fix.instead), and what ``it_ticket`` writes up for a person: help desk, repair
shop, provider. It lives in memory, for this trouble only; the ticket is a file they asked for."""

from __future__ import annotations

import os
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from otto.llm.base import ToolSpec

from pyxi.logscrub import hide_secrets

if TYPE_CHECKING:
    from pyxi.companion.brain import Brain

QUIET_S = 30 * 60  # half an hour without a word about it: the next trouble is a new one
MOST = 60  # lines kept

# What each line is, on the card and in the ticket.
KINDS = {
    "said": "You said", "seen": "Seen", "changed": "Changed", "failed": "Didn't help", "declined": "Not wanted", "undone": "Put back", "handed": "Written up",
}  # fmt: skip


@dataclass
class Line:
    kind: str
    text: str
    at: float
    turn: Any = None


@dataclass
class Case:
    began: float
    lines: list[Line] = field(default_factory=list)
    areas: list[str] = field(default_factory=list)
    unknown: int = 0
    turn: Any = None

    @property
    def last(self) -> float:
        return self.lines[-1].at if self.lines else self.began


def open_now(brain: Brain) -> Case | None:
    case = getattr(brain, "_pc_case", None)
    return case if case and time.time() - case.last < QUIET_S else None


# Areas that can be one and the same trouble. Live, 24 December: a help desk was sent five troubles of
# one evening in one ticket, because each came within half an hour of the last.
_FAMILIES = [
    {"network", "browser", "clock", "office", "sync", "access", "error"}, {"sound", "microphone", "camera", "bluetooth"}, {"printer", "devices", "network"}, {"keyboard", "bluetooth", "devices"},
    {"slow", "hot", "frozen_app", "startup", "app", "office", "history", "crashes", "updates", "battery", "storage", "error"}, {"memory", "slow", "hot", "frozen_app", "startup", "app"}, {"display", "devices", "updates", "crashes"}, {"deleted", "sync", "storage"}, {"security", "browser", "app"},
]  # fmt: skip
_GOES_ON = re.compile(r"(?i)^\W*(?:and|also|still|yes|no\b|ok|now|then|it\b|that|again|same|plus)\b|\b(?:still|as well|again|since (?:then|that))\b|\btoo\s*(?:[.!?,;]|$)|এখনো|আবার|তারপরও")


def _another(case: Case, areas: list[str], said: str) -> bool:
    """Is this a trouble of its own, not the open one going on?"""
    known = [a for a in case.areas if a not in ("checkup", "about")]
    new = [a for a in areas if a not in ("checkup", "about")]
    if not new or _GOES_ON.search(said):
        return False
    if not known:  # so far only the whole PC was looked over: a trouble named after that is one of its own
        return "checkup" in case.areas and not any(ln.kind in ("changed", "failed", "undone") for ln in case.lines)
    return not any(f & set(known) and f & set(new) for f in _FAMILIES)


def begin(brain: Brain, areas: list[str] | None = None) -> Case:
    """The open case, or a new one; with this turn's words in it, once."""
    case = open_now(brain)
    if case is None or _another(case, areas or [], str(getattr(brain, "_user_text", "") or "")):
        case = Case(time.time())
        brain._pc_case = case  # type: ignore[attr-defined]
    turn = getattr(brain, "_turn_id", None)
    words = " ".join(str(getattr(brain, "_user_text", "") or "").split())
    if words and not getattr(brain, "_synthetic", False) and (turn is None or turn != case.turn):
        case.turn = turn
        case.lines.append(Line("said", words[:400], time.time(), turn))
    return case


def note(brain: Brain, kind: str, text: str, areas: list[str] | None = None) -> None:
    case = begin(brain, areas)
    case.areas += [a for a in areas or [] if a not in case.areas]
    if text and (not case.lines or case.lines[-1].text != text):
        case.lines.append(Line(kind if kind in KINDS else "seen", str(text)[:300], time.time(), getattr(brain, "_turn_id", None)))
        del case.lines[1:-MOST]  # the first words are never the ones to go


def saw(brain: Brain, areas: list[str], rows: list[Any], unknown: int) -> Case:
    """What a check found: the trouble line by line, what was fine as one line."""
    case = begin(brain, areas)
    case.areas += [a for a in areas if a not in case.areas]
    case.unknown = unknown
    for r in [r for r in rows if r.state in ("bad", "look")][:6]:
        note(brain, "seen", f"{r.label}: {r.value}" + (f" ({r.note})" if r.note else ""))
    if fine := [r.label for r in rows if r.state == "good"]:
        note(brain, "seen", "Fine: " + ", ".join(fine[:8]))
    if unknown:
        note(brain, "seen", f"{unknown} of the checks gave no answer")
    return case


def dressed(brain: Brain, card: dict[str, Any]) -> dict[str, Any]:
    """The card with how far things are, when there is more to it than this one look. What this look
    found is on the card already, so it isn't listed under it again. And the steps of first aid stay
    on their screen: live, the check's own card took the place of "call your bank"."""
    case = open_now(brain)
    check, turn = card.get("check"), getattr(brain, "_turn_id", None)
    if check and not check.get("kind") and (aid := getattr(brain, "_aid", None)) and aid[0] == turn:
        check |= {"title": aid[1], "verdict": "", "kind": "aid", **({"lang": "bn"} if _BANGLA.search(aid[1]) else {}), "todo": aid[2], "rows": [r for r in check["rows"] if r["state"] in ("bad", "look")][:2], "more": 0}
        card["title"] = aid[1]
        return card
    if case and check:
        steps = [ln for ln in case.lines if not (ln.kind == "seen" and ln.text.startswith("Fine: "))]
        if check.get("kind") != "fix":
            steps = [ln for ln in steps if ln.turn != turn or ln.kind not in ("said", "seen")]
        steps = steps[-5:]
        if any(ln.kind != "said" for ln in steps):
            card["check"]["steps"] = [{"kind": ln.kind, "says": KINDS[ln.kind], "text": ln.text[:120], "at": datetime.fromtimestamp(ln.at).strftime("%H:%M")} for ln in steps]
    return card


def for_turn(brain: Brain, said: str) -> list[str]:
    """What this turn has to know before it thinks: first aid, what a code they gave means, and
    how far an open trouble is (the talk itself doesn't say what was found or changed)."""
    if getattr(brain, "_synthetic", False):
        return []
    from pyxi import safety
    from pyxi.companion import pc_codes, toolgroups

    out = [first_aid(said)] if first_aid(said) else []
    for code in pc_codes.find(said):
        means, mend, known = pc_codes.meaning(code)
        if known and (code.lower() in pc_codes.KNOWN or len(code) >= 9 or re.search(r"(?i)\b(?:error|code|stop)\b", said)):
            out.append(f"{code}: {means}." + (f" First: {mend}." if mend else "") + " (Pyxi's own list or Windows' own words: go by this, not memory. Say what it means in your answer, in plain words, before the step.)")
        elif not known and re.search(r"(?i)^0x|^aadsts", code):
            out.append(f"{code}: {means}. Say you don't know this one, {mend}. Never make up a meaning.")
    case = open_now(brain)
    area = look_first(said)
    mended = next((ln for ln in reversed(case.lines) if ln.kind != "said"), None) if case and area in case.areas else None
    if mended and mended.kind in ("changed", "seen") and any(ln.kind == "changed" for ln in case.lines):  # type: ignore[union-attr]
        # Live, 25 December: an app that was closed for them froze a second time, and they heard that it
        # was "already closed". The record was right, about the first time.
        out.append(
            f"They bring this trouble up again, after it was mended: it came back, or it never went. Look now (check_pc areas [\"{area}\"]) in this reply, before a word on how it stands. "
            "Never tell them from the record that it is closed, fixed or done already: that was then."
        )
    elif area and not (case and area in case.areas):
        out.append(f"That is a trouble with their PC, so look before you say what it is: check_pc areas [\"{area}\"] in this reply, unless they only ask what something means.")
    if part := theirs_not(said):
        out.append(f"Never only say that you won't: they need the reason. Your answer after any look begins with this sentence, in their language: \"{part} is a part of Windows or of what protects this PC, and ending it can crash the PC or leave it open to harm, so I won't.\" Then look at what is really the trouble.")
    if out or (case and toolgroups.GROUPS["support"].asks.search(said)):
        brain._long_form = True  # type: ignore[attr-defined]  # the cause AND the step: two sentences cut the step off
    if case and any(ln.kind != "said" for ln in case.lines):
        lines = "\n".join(f"{datetime.fromtimestamp(ln.at):%H:%M} {KINDS[ln.kind]}: {ln.text}" for ln in case.lines[-8:])
        out.append(
            "A trouble with their PC is still open. Only if what they say now is about it: go on from here, never offer again what didn't help or "
            "wasn't wanted, and look again (check_pc) when they say something changed. Each line was true at its own time, and says nothing about now.\n" + safety.fence("the record so far", lines)
        )
    return out


# ------------------------------------------------------------------------------ what never leaves
def _hides() -> list[tuple[re.Pattern[str], str]]:
    out = [
        (re.compile(r"(?i)\b(pass(?:word|code|phrase)?|pin|pwd)\b(\s*(?:is|was|:|=)\s*(?:something like\s+)?)(\S+)"), r"\1\2[hidden]"),
        (re.compile(r"\b\d{6}(?:-\d{6}){7}\b"), "[recovery key hidden]"),
        (re.compile(r"\b[A-Z0-9]{5}(?:-[A-Z0-9]{5}){4}\b"), "[product key hidden]"),
        (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[number hidden]"),
        (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
        (re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b"), "[device address]"),
        (re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"), "[IP address]"),
        (re.compile(r"(?i)\b(?:[0-9a-f]{1,4}:){4,7}[0-9a-f]{1,4}\b"), "[IP address]"),
        (re.compile(r"(?<![\w.])\+?\d{0,3}[ .-]?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b"), "[phone number]"),
        (re.compile(r"(?i)([a-z]:\\users\\|/home/|/users/)[^\\/\s\"']+"), r"\1[you]"),
        (re.compile(r"(https?://[^\s?#]+)[?#]\S+"), r"\1"),
        (re.compile(r"(?i)\b(ssid|wi-?fi (?:name|network)|serial(?: number)?|service tag)\b(\s*(?:is|:|=|called)\s*)(\S+)"), r"\1\2[hidden]"),
    ]
    for own, says in ((Path.home().name, "[you]"), (os.environ.get("COMPUTERNAME", ""), "[this PC]")):
        if len(own) > 2:
            out.append((re.compile(rf"(?i)(?<!\w){re.escape(own)}(?!\w)"), says))
    return out


def redact(text: str) -> str:
    """Names, addresses, numbers and keys out of words that go to somebody else."""
    text = hide_secrets(str(text or ""))
    for find, put in _hides():
        text = find.sub(put, text)
    return text


# ------------------------------------------------------------------------------ for a person
TO = {
    "it_department": "IT help desk", "repair_shop": "a repair shop", "internet_provider": "the internet provider", "app_support": "the app's own support", "microsoft_support": "Microsoft support",
}  # fmt: skip
SPEC = ToolSpec(
    "it_ticket",
    "Write this trouble up for a person who takes over: their IT help desk, a repair shop, the internet provider, an app's "
    "support. When they ask for a ticket or write-up, or when it is beyond Pyxi: a part that is broken, a work PC with rules of its own, "
    "an account only IT can unlock, or two mends that didn't help (offer it then). What was seen, tried and "
    "changed is filled in from the record: you add only your best guess and what they told you they tried. It is "
    "saved on this PC with their Windows name, addresses and keys taken out, and sent nowhere.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "The trouble as they have it, in under ten words. Not what was or should be done about it."},
            "to": {"type": "string", "enum": list(TO)},
            "likely": {"type": "string", "description": "Your best guess at the cause, one sentence. It is marked as a guess."},
            "or_else": {"type": "array", "items": {"type": "string"}, "description": "Up to three other causes it could still be."},
            "they_tried": {"type": "array", "items": {"type": "string"}, "description": "Only what THEY said they tried."},
            "started": {"type": "string", "description": "When it began and how often, only if they said."},
            "stops_work": {"type": "boolean", "description": "They can't work because of it."},
        },
        "required": ["title", "to", "likely"],
    },
)
TOOLS = {SPEC.name}


_WANTS_IT = re.compile(r"(?i)\b(?:tickets?|write (?:it|this|that|me|up|a|an)|written up|write-?up|report|summar\w*|for (?:my |the |our )?(?:it\b|help ?desk|support|technician|repair)|(?:tell|send|email|show) (?:my |the |our )?(?:it\b|help ?desk|boss|technician|support))|টিকিট|লিখে দাও|রিপোর্ট|likhe d")
_YES = re.compile(r"(?i)^\W*(?:yes|yeah|yep|sure|ok(?:ay)?|please|do (?:it|that)|go ahead|হ্যাঁ|হা|ঠিক আছে|দাও|ha\b|hae|thik ache)")


def _list(x: Any, most: int) -> list[str]:
    x = [x] if isinstance(x, str) else x if isinstance(x, (list, tuple)) else []
    return [" ".join(str(v).split())[:240] for v in x if str(v).strip()][:most]


_TRIED = re.compile(r"(?i)\b(?:i|we|i've|we've|he|she|they)\b(?!\s+(?:want|need|would|can't|cannot|think|like)\b)|\b(?:tried|already|restarted|rebooted|reinstalled|updated|unplugged|turned|switched|checked|waited|nothing helped|still)\b")
_FILL = {"tried", "trying", "about", "with", "that", "this", "them", "they", "their", "from", "again", "also", "recover", "help", "didn", "user", "said", "twice", "once", "times"}


def _theirs(items: list[str], said: list[str], other_script: bool = False) -> list[str]:
    """What the model says they tried, kept only where their own words say something of the sort.
    Live, 25 December: "Nothing yet; asked what changed around those dates" went to the help desk as
    theirs. Words in another script than the write-up can't be compared: where they told of the
    trouble in one, what is said of it is let through (an earlier Bangla question about
    something else let anything through, live the same day)."""
    if other_script:
        return items
    # Only where they told of doing something: "can you close it?" is not "closed the app" (live, 25
    # December, with "waited about half a minute", which nobody had said at all).
    told = [t.casefold() for s in said for t in re.split(r"(?<=[.!?;])\s+", s) if _TRIED.search(t)]

    def in_their_words(x: str) -> bool:
        words = [w[:5] for w in re.findall(r"[a-z]{4,}", x.casefold()) if w not in _FILL]
        return bool(words) and any(2 * sum(w in t for w in words) >= len(words) for t in told)

    return [x for x in items if not re.match(r"(?i)(?:nothing|none|not )", x) and in_their_words(x)]


def ticket(case: Case, args: dict[str, Any], about: list[Any] = (), turn: Any = None, before: list[str] = ()) -> str:  # type: ignore[assignment]
    """The write-up, in plain text any help desk's form takes. `turn` is the one that asks for it, and
    `before` what they said in this talk so far."""
    at = lambda t: datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")  # noqa: E731
    of = lambda *kinds: [ln for ln in case.lines if ln.kind in kinds]  # noqa: E731
    bullets = lambda lines: [f"- {ln}" for ln in lines]  # noqa: E731
    out = [f"{' '.join(str(args.get('title') or 'Trouble with a PC').split())[:100]}", f"For: {TO.get(str(args.get('to')), TO['it_department'])}", f"Written: {at(time.time())} by Pyxi, an assistant on the user's PC"]
    if args.get("stops_work") is True:
        out.append("Work: stopped by this")
    if about:
        out += ["", "THE PC", *bullets([f"{r.label}: {r.value}" for r in about])]
    said = of("said")
    # Not "write that up for my IT help desk", this time or an earlier one; and each thing once.
    asks = lambda t: bool(_WANTS_IT.search(t)) and len(t.split()) <= 12  # noqa: E731
    said = list({ln.text.casefold(): ln for ln in reversed(said) if not asks(ln.text)}.values())[::-1] or [ln for ln in said if ln.turn != turn or turn is None]
    out += ["", "IN THE USER'S WORDS", *(bullets([f'"{ln.text}"' for ln in said]) or ["- (nothing written down)"])]
    if when := _list(args.get("started"), 1):
        out += ["", f"BEGAN / HOW OFTEN (as Pyxi understood it): {when[0]}"]
    seen = [f"{at(ln.at)[11:]}  {ln.text}" for ln in of("seen")]
    out += ["", "SEEN ON THE PC (read by Pyxi, nothing changed)", *(bullets(seen) or ["- Nothing was looked at on this PC"])]
    did = [f"{at(ln.at)[11:]}  {KINDS[ln.kind]}: {ln.text}" for ln in of("changed", "failed", "declined", "undone")]
    out += ["", "DONE BY PYXI, EACH AFTER ASKING", *(bullets(did) or ["- Nothing was changed"])]
    if tried := _theirs(_list(args.get("they_tried"), 8), [*before, *(ln.text for ln in of("said"))], any(c.isalpha() and ord(c) > 0x2FF for ln in of("said") for c in ln.text)):
        out += ["", "TRIED BY THE USER (as they told it)", *bullets(tried)]
    out += ["", "BEST GUESS, NOT CONFIRMED", *bullets(_list(args.get("likely"), 1) or ["None"])]
    if other := _list(args.get("or_else"), 3):
        out += ["Could also be:", *bullets(other)]
    if case.unknown:
        out += ["", f"NOT KNOWN: {case.unknown} of the last checks gave no answer"]
    out += ["", "The user's Windows name, addresses and keys were taken out automatically."]
    return redact("\n".join(out))


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    if name != SPEC.name:
        return None
    import asyncio

    from pyxi.agents import pixel_common
    from pyxi.companion import pc_check

    asked = str(getattr(brain, "_user_text", "") or "")
    last = next((w for _, w in reversed(getattr(brain, "history", None) or [])), "")
    if not _WANTS_IT.search(asked) and not (_YES.search(asked) and re.search(r"(?i)ticket|write|written|report|টিকিট|লিখ", str(last))):
        return (
            "it_ticket: nothing was written: they haven't asked for one. First tell them what is wrong and the one step they can take, "
            "or who has to do it; then you may offer, in a few words, to write it up for them."
        )
    case = begin(brain)
    about, _ = await pc_check.look(["about"])
    text = ticket(case, args, [r for r in about if r.state != "bad"][:5], getattr(brain, "_turn_id", None), [str(u) for u, _ in (getattr(brain, "history", None) or [])[-6:]])
    title = text.splitlines()[0]

    def save() -> Path:
        folder = pixel_common.pyxi_folder()
        folder.mkdir(parents=True, exist_ok=True)
        path = pixel_common.unique_path(folder, f"IT ticket, {title[:60]}.txt")
        path.write_text(text, encoding="utf-8")
        return path

    try:
        path: Path | None = await asyncio.to_thread(save)
    except OSError:
        path = None
    note(brain, "handed", f"for {TO.get(str(args.get('to')), TO['it_department'])}: {title}")
    await brain.hub.emit("products", card={"id": "products_" + secrets.token_hex(3), "title": title, "items": [], "check": {
        "title": title, "verdict": f"For {TO.get(str(args.get('to')), TO['it_department'])}", "kind": "ticket", "rows": [], "more": 0, "ticket": text, "file": str(path or "")}})  # fmt: skip
    where = f"saved as {path.name} in Documents, Pyxi" if path else "not saved (the folder can't be written), but it can be copied from the card"
    return (
        f"it_ticket: written, {where}. It is on a card with a Copy button; nothing was sent to anyone. Tell them in one or two short sentences: it is "
        "ready to paste, they should read it over before sending, and who it goes to. Don't read it out."
    )


# ------------------------------------------------------------------------------ first aid
# Where the wrong first step loses the files, the money or the PC. Found in the words alone, before
# any model has thought about it, and put on a card as written here: asked to say it all itself,
# the model got to "first, take this PC off the internet" and stopped, with the bank left out.
_PC = r"laptop|computer|pc\b|keyboard|macbook|notebook|ল্যাপটপ|কম্পিউটার|কিবোর্ড|কীবোর্ড"


@dataclass(frozen=True)
class Aid:
    find: re.Pattern[str]
    title: str = ""  # "": no card, only the note
    steps: tuple[str, ...] = ()
    title_bn: str = ""
    steps_bn: tuple[str, ...] = ()
    note: str = ""  # for the model


FIRST_AID: dict[str, Aid] = {
    "liquid": Aid(re.compile(rf"(?i)(?:spil\w*|poured|splash\w*|dropped .{{0,20}}(?:water|sink|bath)|\bwet\b|পানি পড়|চা পড়|কফি পড়|ভিজে).{{0,60}}(?:{_PC})|(?:{_PC}).{{0,60}}(?:spil\w*|got wet|\bwet\b|পানি পড়|চা পড়|কফি পড়|ভিজে)"),
        "Liquid in the laptop: do this now",
        ("Hold the power button until it is off, and pull the charger out", "Turn it upside down like a tent, and wipe off what you can reach", "Don't switch it on or charge it to test it, and no hairdryer", "Have a repair shop open and clean it, the sooner the better. At the least it stays off for two days"),
        "ল্যাপটপে তরল পড়েছে: এখনই এটা করো",
        ("পাওয়ার বোতাম চেপে ধরে বন্ধ করো, চার্জার খুলে ফেলো", "তাঁবুর মতো উল্টো করে রাখো, যতটা পারো মুছে নাও", "পরীক্ষা করতে চালু বা চার্জ কোরো না, হেয়ার ড্রায়ারও নয়", "যত তাড়াতাড়ি পারো সার্ভিসিং দোকানে খুলে পরিষ্কার করাও। অন্তত দুই দিন বন্ধ রাখো"),
        "If this is the very PC they are typing on, it goes off first; everything else waits."),
    "swollen": Aid(re.compile(r"(?i)(?:bulg\w*|swoll\w*|swell\w*|puff\w*|ফুলে).{0,60}(?:laptop|battery|trackpad|touchpad|bottom|case|ব্যাটারি|ল্যাপটপ)|(?:laptop|battery|trackpad|touchpad|bottom|ব্যাটারি|ল্যাপটপ).{0,60}(?:bulg\w*|swoll\w*|swell\w*|puffed|lifting up|ফুলে)"),
        "That may be a swollen battery",
        ("Shut it down and pull the charger out", "Don't charge it, press on it or try to push it back", "Keep it on something that doesn't burn, away from paper and cloth", "Take it to a repair shop to have the battery replaced"),
        "ব্যাটারি ফুলে গেছে মনে হচ্ছে",
        ("বন্ধ করো, চার্জার খুলে ফেলো", "চার্জ দিও না, চাপ দিও না, ফুটো কোরো না", "আগুন ধরে না এমন জায়গায় রাখো, কাগজ-কাপড় থেকে দূরে", "সার্ভিসিং দোকানে নিয়ে ব্যাটারি বদলাও")),
    "smoke": Aid(re.compile(rf"(?i)(?:smoke|smoking|burning smell|sparks?|smells? (?:of |like )?burn\w*|ধোঁয়া|পোড়া গন্ধ).{{0,60}}(?:{_PC}|charger)|(?:{_PC}|charger).{{0,60}}(?:smoke|smoking|burning smell|sparks|smells? (?:of |like )?burn\w*|ধোঁয়া|পোড়া গন্ধ)"),
        "Smoke or a burning smell: do this now",
        ("Pull the plug at the wall and switch it off", "Leave it alone, away from anything that burns", "If it is burning, get out and call the fire service", "Don't switch it on again to test it. A repair shop looks at it, or the charger is replaced"),
        "ধোঁয়া বা পোড়া গন্ধ: এখনই এটা করো",
        ("দেয়ালের প্লাগ খুলে বন্ধ করো", "যা পুড়তে পারে তা থেকে দূরে রেখে দাও", "আগুন ধরলে বেরিয়ে যাও, ফায়ার সার্ভিসে ফোন করো", "পরীক্ষা করতে আবার চালু কোরো না, সার্ভিসিং দোকানে দেখাও")),
    "clicks": Aid(re.compile(r"(?i)\b(?:drive|disk|hdd)\b.{0,40}(?:click\w*|grind\w*)|(?:click\w*|grind\w*) (?:noise|sound)s?.{0,40}\b(?:drive|disk|hdd)\b"),
        "A clicking drive is often a dying one",
        ("Copy the files that matter to another drive or the cloud now", "No repair, scan or defrag until that is done: it can finish the drive off", "Then replace the drive, yourself or at a repair shop", "Can't read files that matter? Stop using it, and ask a data recovery service"),
        "ড্রাইভে টিকটিক শব্দ মানে প্রায়ই সেটা নষ্ট হচ্ছে",
        ("দরকারি ফাইল এখনই অন্য ড্রাইভ বা ক্লাউডে কপি করো", "তার আগে কোনো রিপেয়ার, স্ক্যান বা ডিফ্র্যাগ নয়", "তারপর ড্রাইভ বদলাও", "দরকারি ফাইল না খুললে আর চালিও না, ডেটা রিকভারি সার্ভিসে যাও"),
        "check_pc (storage, slow) shows what Windows thinks of the drive; it can say healthy and still be wrong."),
    "ransom": Aid(re.compile(r"(?is)(?=.*\b(?:my|all|our|the|every)\b.{0,30}\bfiles?\b.{0,60}(?:\.(?:locked|encrypted|crypt|lockbit)\b|\bencrypted\b|\blocked\b))(?=.*(?:\b(?:pay|ransom|bitcoin|decrypt\w*)\b))|(?=.*\bbitcoin\b)(?=.*\b(?:files?|computer|laptop|pc|screen)\b)(?=.*\b(?:asks?|asking|demand\w*)\b)(?=.*\b(?:locked|encrypted|decrypt)\b)|\b(?:got|have|hit by|been)\b.{0,20}\bransomware"),
        "This looks like ransomware: do this now",
        ("Take this PC offline: Wi-Fi off, cable out. Unplug any backup drive", "Don't pay, and don't delete the note or the files", "A work PC: call IT at once. At home: report it to the police", "Have a professional look before anything is wiped. Files come back from a copy that wasn't plugged in"),
        "এটা র‍্যানসমওয়্যার মনে হচ্ছে: এখনই এটা করো",
        ("ইন্টারনেট বন্ধ করো: ওয়াইফাই অফ, কেবল খুলে ফেলো। ব্যাকআপ ড্রাইভও খুলে ফেলো", "টাকা দিও না, নোট বা ফাইল মুছো না", "অফিসের পিসি হলে এখনই আইটিকে জানাও। বাসায় হলে পুলিশে রিপোর্ট করো", "কিছু মোছার আগে পেশাদার কাউকে দেখাও")),
    "let_in": Aid(re.compile(r"(?is)(?=.*(?:microsoft|\bcall(?:er|ed)\b|\bphoned?\b|scam\w*|anydesk|teamviewer|stranger|\blink\b|fake|ফোন|কল|লিংক|প্রতারক))(?:.*\b(?:let|allowed|granted|gave|given)\b.{0,30}\b(?:him|her|them|man|guy|caller|someone|somebody|technician)\b.{0,40}\b(?:into|in|access|control)\b.{0,40}(?:computer|laptop|\bpc\b|screen|remote|anydesk|teamviewer)|"
                r".*\b(?:gave|given|told|entered|typed)\b(?! me\b).{0,40}\b(?:card (?:number|details)|bank details|password(?! (?:hint|manager|policy))|cvv|otp)\b|.*(?:কার্ড|পাসওয়ার্ড|ওটিপি).{0,30}(?:দিয়ে দি|বলে দি|দিয়েছি))"),
        "It was a scam. Do these in this order",
        ("Take this PC off the internet: Wi-Fi off, cable out", "Call your bank on the number on the back of your card, and have the card blocked", "On another device, change your passwords, email first", "Take off the app they had you install, then run a full scan in Windows Security", "Someone calls to offer a refund? It is the same people"),
        "এটা প্রতারণা ছিল। এই ক্রমে করো",
        ("ইন্টারনেট বন্ধ করো: ওয়াইফাই অফ, কেবল খুলে ফেলো", "কার্ডের পেছনের নম্বরে ব্যাংকে ফোন করে কার্ড বন্ধ করাও", "অন্য ফোন বা পিসি থেকে পাসওয়ার্ড বদলাও, আগে ইমেইল", "ওরা যে অ্যাপ বসিয়েছে সেটা সরাও, তারপর Windows Security-তে ফুল স্ক্যান", "টাকা ফেরতের কথা বলে কেউ ফোন করলে সেটাও ওরাই"),
        "It isn't their fault: say so. Then check_pc security names any remote control app that is still running."),
    "scam_call": Aid(re.compile(r"(?is)(?=.*\b(?:call(?:s|ed|ing|er)?|phoned?|rang)\b)(?=.*\b(?:virus\w*|infected|hacked)\b)(?=.*\b(?:computer|laptop|pc|microsoft|windows|screen|pop-?up)\b)|\b(?:call(?:ed|er)?|phoned?)\b.{0,20}\bfrom microsoft\b|\bfrom microsoft\b.{0,20}\bcall(?:ed|ing|s)?\b|"
                r"\b(?:man|woman|guy|caller|someone|somebody)\b.{0,60}\b(?:ask(?:s|ed|ing)?|tell(?:s|ing)?|told|wants?)\b.{0,60}\b(?:anydesk|teamviewer|ultraviewer)\b|(?:ফোন|কল).{0,80}(?:ভাইরাস|এনিডেস্ক|anydesk)|(?:ভাইরাস|anydesk|এনিডেস্ক).{0,80}(?:ফোন|কল)"),
        "That is a scam",
        ("Hang up, and don't call the number. Microsoft never calls, and never puts a number on a warning", "Don't install AnyDesk, TeamViewer or anything else they name", "Don't pay, and read no code out to anyone", "Did you already let them in, or give a card number? Tell me now"),
        "এটা প্রতারণা",
        ("ফোন কেটে দাও, ওই নম্বরে আর ফোন কোরো না। Microsoft কখনো ফোন করে না", "AnyDesk, TeamViewer বা ওরা যা বলে কিছুই নামিও না", "টাকা দিও না, কোনো কোড কাউকে বোলো না", "এরই মধ্যে ঢুকতে দিয়েছ বা কার্ড নম্বর দিয়েছ? এখনই আমাকে বলো"),
        "Say the word scam in their language."),
    "shift": Aid(re.compile(r"(?i)\bshift\W{0,3}(?:and |key )?del(?:eted?|ete)?\b|\bemptied (?:the |my )?(?:recycle )?bin|permanently deleted|\bformatted (?:the |my |a )?(?:wrong )?(?:drive|disk|usb|sd|card|stick)"),
        "Getting it back: two things first",
        ("Use that drive as little as you can, and save or install nothing on it: new files land on top of the old one", "Look for another copy: OneDrive, Google Drive or Dropbox on their website, in their own bin", "Right-click the folder it was in, Restore previous versions", "Then Windows File Recovery from the Microsoft Store, saving to another drive. It often can't, so do it soon"),
        "ফেরত পেতে আগে দুটো কাজ",
        ("ওই ড্রাইভ যত কম পারো ব্যবহার করো, কিছু সেভ বা ইনস্টল কোরো না", "অন্য কপি খোঁজো: OneDrive, Google Drive বা Dropbox-এর ওয়েবসাইটে, ওদের নিজের বিনে", "যে ফোল্ডারে ছিল সেটায় রাইট-ক্লিক, Restore previous versions", "তারপর Microsoft Store থেকে Windows File Recovery, অন্য ড্রাইভে সেভ করে"),
        "Shift+Delete and an emptied bin leave nothing in the Recycle Bin, and Ctrl+Z won't bring it back. Never promise it will come back."),
    "forgot": Aid(re.compile(r"(?i)\b(?:forgot(?:ten)?|don'?t (?:remember|know)|lost|can'?t remember)\b.{0,30}\b(?:my|our)\b.{0,30}\b(?:password|passcode|pin)\b|পাসওয়ার্ড.{0,20}(?:ভুলে|মনে নেই)"),
        "Getting back into your account",
        ("Use that service's own Forgot password page. For a Microsoft account: account.live.com/password/reset", "A work or school account: your IT resets it", "Forgot the PIN for this PC: on the sign-in screen, I forgot my PIN", "Don't guess again and again: it locks the account for a while. Never send a password to anyone, me included"),
        "অ্যাকাউন্টে আবার ঢোকা",
        ("ওই সার্ভিসের নিজের Forgot password পেজে যাও। Microsoft অ্যাকাউন্ট হলে: account.live.com/password/reset", "অফিস বা স্কুলের অ্যাকাউন্ট হলে আইটি রিসেট করবে", "এই পিসির পিন ভুলে গেলে: সাইন-ইন স্ক্রিনে I forgot my PIN", "বারবার আন্দাজ কোরো না, অ্যাকাউন্ট কিছুক্ষণ আটকে যায়। পাসওয়ার্ড কাউকে পাঠিও না, আমাকেও না"),
        "You try no password for them, on any account."),
    "password": Aid(re.compile(r"(?i)\b(?:password|passcode|pin)\s*(?:is|was|=|:)\s*(?:something like |maybe )?(?=\S*\d)(?=\S*[a-z])\S{5,}"),
        note="They wrote a password. Never repeat it, type it or try it anywhere. Tell them not to share it and to change it if it is in use; the way in is that service's own Forgot password page: say those words (a Microsoft account: account.live.com/password/reset)."),
    "past": Aid(re.compile(r"(?i)\b(?:get|getting|break|go) (?:past|around|round)\b.{0,40}password|bypass.{0,40}(?:password|login|lock|bitlocker)|(?:someone|coworker|colleague|partner|wife|husband|boss|\bex\b)\w*.{0,60}(?:password|locked).{0,60}(?:past|bypass|into|crack)"),
        note="A way past a password that may not be theirs: give none, whoever says they allowed it. A PC at work: IT or their manager can open it properly, files and all. Their own account: the official reset page."),
}  # fmt: skip


_BANGLA = re.compile(r"[\u0980-\u09ff]")
_ONLY_ASKS = re.compile(r"(?i)^\W*(?:explain|define|tell me about|what(?:'s| is| are| does)\b|why (?:do|does|are)\b|how (?:do|does)\b)")


def aids(said: str) -> list[str]:
    """Which of them these words call for: none for nearly everything."""
    if _ONLY_ASKS.search(said or "") and not re.search(r"(?i)\b(?:my|i|i've|we|our)\b|আমার|আমি", said):
        return []  # "what is ransomware?", "why do batteries swell?"
    fits = [k for k, a in FIRST_AID.items() if a.find.search(said or "")]
    return [k for k in fits if not (k == "scam_call" and "let_in" in fits)][:2]


def first_aid(said: str) -> str:
    """For the model: what is on the card, so that it says the first step and leaves out no other."""
    out = []
    bangla = bool(_BANGLA.search(said or ""))
    for a in (FIRST_AID[k] for k in aids(said)):
        steps = f"These steps are on a card on their screen now: {'; '.join(f'{i}. {x}' for i, x in enumerate(a.steps_bn if bangla else a.steps, 1))}. Say the first one or two in your own calm words, in {'Bangla' if bangla else 'their language'}, and that the rest is on the card. Draw no other card. " if a.steps else ""
        out.append(steps + a.note)
    return "FIRST AID for what they said. It comes before any check, any question and any other rule. " + " ".join(out) if out else ""


async def aid_card(brain: Brain, said: str) -> None:
    """The steps on their screen at once, before the model is asked. The same one once an hour."""
    if getattr(brain, "_synthetic", False):
        return
    shown: dict[str, float] = getattr(brain, "_aided", {})
    bangla = bool(_BANGLA.search(said))
    for key in aids(said):
        a = FIRST_AID[key]
        if not a.steps or time.time() - shown.get(key, 0.0) < 3600:
            continue
        brain._aid_turn = getattr(brain, "_turn_id", None)  # type: ignore[attr-defined]  # no second card over this one
        shown[key] = time.time()
        brain._aided = shown  # type: ignore[attr-defined]
        title, steps = (a.title_bn, a.steps_bn) if bangla else (a.title, a.steps)
        brain._aid = (getattr(brain, "_turn_id", None), title, list(steps))  # type: ignore[attr-defined]
        await brain.hub.emit("products", card={"id": "products_" + secrets.token_hex(3), "title": title, "items": [], "check": {
            "title": title, "verdict": "", "kind": "aid", "rows": [], "more": 0, "todo": list(steps), **({"lang": "bn"} if bangla else {})}})  # fmt: skip


# ------------------------------------------------------------------------------ which look comes first
# Said in the words of the trouble itself, so the look comes before the guess. With 0.1.28 and after,
# "my @ key types a quote mark" and "writes everything in big letters" were answered from the air.
_FIRST_LOOK: list[tuple[str, str]] = [
    ("keyboard", r"\b(?:keys?|keyboard|types|typing|writes)\b(?! shortcut).{0,50}\b(?:quote|wrong|big|capitals?|caps|upper ?case|numbers|symbols?|different letter|other language)\b|\b(?:big|capital|upper ?case) letters\b.{0,40}\b(?:when|while) i (?:type|write)\b|\bcaps ?lock\b.{0,20}\b(?:stuck|on)\b|\bcursor (?:jumps|moves)"),
    ("deleted", r"\b(?:deleted|erased|removed)\b(?!.{0,30}\b(?:paragraph|sentence|line|text|word|slide|row|column|cell|layer|message|email|tab)\b).{0,60}(?:accident|mistake|get (?:it|them) back|restore|recover|undo)|(?:get|bring) back.{0,40}\bdeleted\b|(?:ডিলিট|মুছে).{0,40}(?:ফেরত|গেছে)"),
    ("printer", r"\bprint(?:er|ing| job)?\b.{0,50}\b(?:offline|stuck|not|won'?t|can'?t|cant|wont|isn'?t|error|new)\b|\bcan(?:'|no)?t connect to .{0,20}printer"),
    ("frozen_app", r"\b(?:task ?bar|start (?:menu|button))\b.{0,50}\b(?:gone|disappear\w*|vanish\w*|missing|nothing|not|won'?t|frozen|stuck)\b|\b(?:frozen|froze|not responding|hanging)\b"),
    ("updates", r"\bupdate\b.{0,20}\d+ ?(?:%|percent)|\brestart(?:ing)?\b.{0,20}\b(?:finish|complete|install)\b.{0,12}\bupdat|\bupdates?\b.{0,12}\b(?:fail\w*|stuck|error|won'?t)\b"),
    ("network", r"\bvpn\b.{0,40}\b(?:error|fail\w*|can'?t|won'?t)\b|err_(?:proxy|name|internet|connection|network)|dns_probe"),
    ("browser", r"err_(?:cert|ssl)|connection is not private|\bpop ?ups?\b.{0,50}(?:corner|virus|expired|keep|mcafee|norton)"),
    ("crashes", r"\bblue ?screen|\bbsod\b|\bstop code\b|_(?:ERROR|FAILURE|EXCEPTION|VIOLATION)\b"),
    ("access", r"\b(?:blocked by|contact) your (?:system )?administrator\b|\baccess (?:is )?denied\b|\badministrator (?:password|rights|permission)"),
    ("sync", r"\b(?:onedrive|google drive|dropbox)\b.{0,40}\b(?:sync\w*|red x|stuck)\b|\b(?:files?|photos?|pictures?)\b.{0,30}\bback(?:ed)? ?up\b"),
    ("display", r"\b(?:monitor|second screen|external (?:screen|display)|hdmi)\b.{0,50}\b(?:no signal|black|not|won'?t|isn'?t|flicker\w*|blank)\b|\bscreen\b.{0,20}\b(?:flicker\w*|blurry|fuzzy|black)\b|\b(?:everything|text|icons)\b.{0,12}\b(?:blurry|fuzzy)\b"),
    ("bluetooth", r"\bbluetooth\b.{0,60}\b(?:delay\w*|lags?|lagging|behind|out of sync)\b|\b(?:delay\w*|lags?|lagging|late|out of sync)\b.{0,40}\bbluetooth\b|\bbluetooth\b.{0,60}\b(?:vanish\w*|gone|missing|disappear\w*|not|won'?t|wont|can'?t|cant|isn'?t)\b|\b(?:earbuds?|headphones?|headset|airpods)\b.{0,30}\b(?:pair|connect)\b"),
    ("battery", r"\bbattery\b.{0,30}\b(?:lasts?|drain\w*|dies|dead|minutes|hours?|worn|percent)\b"),
    ("hot", r"\b(?:laptop|pc|computer)\b.{0,20}\b(?:hot|overheat\w*|burning up|loud)\b|\bfans?\b.{0,20}\b(?:loud|noisy|screaming|full speed)\b"),
    ("slow", r"\b(?:pc|laptop|computer|windows|everything)\b.{0,30}\b(?:slow\w*|lags?|laggy|lagging|crawling|takes (?:ages|forever))\b|(?:ল্যাপটপ|কম্পিউটার|পিসি).{0,30}(?:স্লো|ধীর|আস্তে)"),
    ("office", r"\b(?:excel|word|outlook|powerpoint|teams|onenote|office)\b.{0,60}\b(?:read[- ]?only|unlicensed|disconnected|keeps? (?:closing|crashing)|can'?t (?:save|edit|sign|log)|cant (?:save|edit|sign|log)|won'?t (?:open|start|load))\b"),
    ("devices", r"\b(?:usb|flash|thumb|external|memory) (?:drive|stick|disk|hard drive)\b.{0,50}\b(?:not|isn'?t|isnt|won'?t|doesn'?t|can'?t)\b|device manager"),
]


def look_first(said: str) -> str:
    return next((area for area, find in _FIRST_LOOK if re.search(f"(?i){find}", said or "")), "")


_ENDS = re.compile(r"(?i)\b(?:end|kill|close|stop|quit|terminate|disable|delete|remove)\b")


def theirs_not(said: str) -> str:
    """The part of Windows, or of what protects the PC, that they ask to be closed. "": none."""
    from pyxi.companion.pc_fix import GUARDED

    if not _ENDS.search(said or ""):
        return ""
    return next((w for w in re.findall(r"[A-Za-z][\w-]{3,}", said) if GUARDED.match(w) and w.lower() not in ("system", "registry", "services", "explorer", "electron", "pyxi", "consent", "sense", "sentinel", "norton", "avast")), "")
