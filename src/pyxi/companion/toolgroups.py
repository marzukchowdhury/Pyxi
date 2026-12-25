"""Tools for less everyday work ride along only when the request is about that work.

Every round used to carry all of Pyxi's tools: some 94,000 characters of descriptions, about
40,000 tokens, on "what's this?" as much as on "split the dinner bill". The model reads all of
it each round, so it was the largest part of every request (Skydive's launch, 14 December:
"if any one part is slow, the whole thing is slow").

A group comes along when the words asked, the window in front, or the last couple of requests
are about it. When a group is needed that didn't come, ``more_tools`` brings it into the next
round: a missing group costs one round, never a "Pyxi can't do that". Everyday turns all get
the same core set, so its cache stays warm.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from otto.llm.base import ToolSpec


@dataclass(frozen=True)
class Group:
    tools: frozenset[str]
    asks: re.Pattern[str]
    what: str  # one line, for more_tools


_W = re.IGNORECASE

GROUPS: dict[str, Group] = {
    "money": Group(
        frozenset({"money", "split_bill", "subscriptions", "returns"}),
        re.compile(
            r"\b(money|spen[dt]|spending|budget|bills?|split|owe[sd]?|subscri\w*|refunds?|returns?|"
            r"receipts?|bank|transactions?|expenses?|penny|paid|pay(ing)?|cost me|afford|savings?)\b",
            _W,
        ),
        "money: spending, bills, splitting a bill, subscriptions, returns and refunds",
    ),
    "travel": Group(
        frozenset({"find_fares", "check_in_flight", "travel"}),
        re.compile(
            r"\b(flights?|fares?|airlines?|airport|check.?in|boarding|trips?|travel\w*|itinerar\w*|"
            r"hotels?|holiday|vacation|getaway)\b",
            _W,
        ),
        "travel: flight fares, flight check-in, planning a trip",
    ),
    "listening": Group(
        frozenset({"captions", "live_notes", "meeting_notes"}),
        re.compile(
            r"\b(captions?|subtitles?|transcri\w*|meetings?|lectures?|minutes|take notes|"
            r"notes (of|from|on) (the|this)|listen(ing)? to (the|this|my) (call|meeting|class|lecture|video))\b",
            _W,
        ),
        "listening: live captions, live notes, meeting notes",
    ),
    "code": Group(
        frozenset({"run_command", "fix_code"}),
        re.compile(
            r"\b(commands?|terminal|powershell|cmd|scripts?|code|coding|errors?|bugs?|compile\w*|"
            r"install\w*|npm|pip|python|git|stack ?trace|exceptions?|programs?|debug\w*)\b",
            _W,
        ),
        "code: run a command, fix code",
    ),
    # check_pc looks and is always there; these words bring what mends the PC along with it, and so
    # does a trouble that is still open (pc_case.open_now), whatever words or language it goes on in.
    "support": Group(
        frozenset({"fix_pc", "undo_pc_fix", "it_ticket"}),
        re.compile(
            r"\b(slow\w*|lag\w*|laptop|computer|my pc|this pc|frozen|freez\w*|not responding|hang(s|ing)|stuck|crash\w*|blue ?screens?|restart\w*|"
            r"reboot\w*|disk|storage|(no|out of|low on|more|free( up)?) space|no sound|sound|audio|speakers?|headset|microphone|mic|camera|webcam|"
            r"wi-?fi|internet|network|router|vpn|bluetooth|print(er|ers|ing)|driver\w*|windows updates?|virus\w*|malware|scam\w*|hacked|recycle bin|deleted|undelete|"
            r"battery|startup|start up|troubleshoot\w*|not working|isn'?t working|won'?t (open|start|connect|turn on|print|work|respond)|force (close|quit)|task ?bar|start (menu|button)|mute\w*|outlook|teams|onedrive|websites?|it (help ?desk|support|department)|help ?desk|tickets?|0x[0-9a-f]+|cholche na|hocche na|kaj korche na|ashche na|khulche na)\b|ল্যাপটপ|কম্পিউটার|পিসি|স্লো|ধীর|হ্যাং|ওয়াইফাই|ওয়াই-ফাই|ইন্টারনেট|নেট|প্রিন্টার|প্রিন্ট|সাউন্ড|শব্দ|মাইক|ক্যামেরা|ব্লুটুথ|কিবোর্ড|মাউস|আপডেট|ভাইরাস|চলছে না|খুলছে না|কাজ করছে না|বন্ধ হয়ে",
            _W,
        ),
        "support: mend the PC itself (close a stuck app, printing, sound, finding websites) and write a trouble up for IT",
    ),
    "study": Group(
        frozenset({"quiz", "make_flashcards", "format_assignment"}),
        re.compile(r"\b(quiz\w*|flash ?cards?|study\w*|revis\w*|exams?|midterms?|finals|test me|memori[sz]e|"
                   r"assignments?|essays?|homework|coursework|thesis|dissertation|(lab|term|research) (report|paper)s?|"
                   r"papers?|reports?|format(ting|ted)?|apa|mla|chicago style|turabian|organi[sz]e)\b", _W),
        "study: quizzes, flashcards, laying out an essay or assignment (APA, MLA, tidy)",
    ),
    "books": Group(
        frozenset({"find_book"}),
        re.compile(r"\b(books?|textbooks?|novels?|paperback|hardcover|isbn|edition)\b", _W),
        "books: the cheapest copy of a certain book, in the right edition",
    ),
    "routines": Group(
        frozenset({"schedule_routine", "cancel_routine", "list_routines"}),
        re.compile(
            r"\b(routines?|every (day|morning|evening|night|week|weekday|monday|tuesday|wednesday|"
            r"thursday|friday|saturday|sunday)|each (day|morning|week)|daily|weekly|schedul\w*|recurring|"
            r"remind\w*|alarms?|timers?|countdown|deadlines?|due|wake me)\b",
            _W,
        ),
        "routines: reminders and alarms, and anything done on a schedule (every morning, each week)",
    ),
    "teach": Group(
        frozenset({"watch_me", "causal_replay", "time_travel", "create_agent", "start_walkthrough"}),
        re.compile(
            r"\b(watch me|show you how|learn (this|how)|record\w*|replay|time.?travel|what was i (doing|on)|"
            r"earlier on (my|the) screen|go back to|walk ?through|new (agent|teammate)|create an? (agent|teammate))\b",
            _W,
        ),
        "teach and look back: learn a task by watching, replay or go back to earlier screens, "
        "new teammates, recorded walkthroughs",
    ),
    "windows": Group(
        frozenset({"arrange_windows"}),
        re.compile(
            r"\b(arrange|side by side|split (the )?screen|snap|tile|windows?|monitors?|screens? (left|right)|"
            r"(move|put) (this|that|it|the) (window|app))\b",
            _W,
        ),
        "windows: arrange windows side by side, across screens",
    ),
}

# Windows whose work is a group's own: a terminal in front means code, whatever the words.
_WINDOW_GROUPS: dict[str, re.Pattern[str]] = {
    "code": re.compile(
        r"(visual studio|vs ?code|pycharm|intellij|terminal|powershell|cmd\.exe|windowsterminal|"
        r"\bcode\.exe|github|stack overflow|jupyter)",
        _W,
    ),
    "money": re.compile(r"(bank|paypal|statement|invoice|receipt|budget|expenses?)", _W),
    "study": re.compile(r"(assignment|essay|homework|coursework|thesis|term paper|lab report)", _W),
    "travel": re.compile(r"(flight|airline|airways|expedia|booking\.com|kayak|skyscanner|hotel)", _W),
    "listening": re.compile(r"(zoom|teams|meet|webex|lecture)", _W),
}

GATED = frozenset().union(*(g.tools for g in GROUPS.values()))

MORE_TOOLS = ToolSpec(
    name="more_tools",
    description=(
        "Bring in a group of tools that isn't loaded this round, then do the task with them in "
        "the next round. Only when the request needs that group; never to tell them you can't. "
        "Groups: " + "; ".join(g.what for g in GROUPS.values()) + "."
    ),
    parameters={
        "type": "object",
        "properties": {"group": {"type": "string", "enum": sorted(GROUPS)}},
        "required": ["group"],
    },
)


def wanted(words: str, window: str = "", earlier: str = "", extra: set[str] | frozenset[str] = frozenset()) -> set[str]:
    """The groups this turn calls for: by its words, the last requests' words, or the window."""
    text = f"{words}\n{earlier}"
    groups = {name for name, g in GROUPS.items() if g.asks.search(text)}
    groups |= {name for name, pattern in _WINDOW_GROUPS.items() if window and pattern.search(window)}
    return groups | {g for g in extra if g in GROUPS}


def keep(tools: list, groups: set[str]) -> list:
    """The tools without the groups not called for, and more_tools when any group is left out."""
    allowed = set().union(*(GROUPS[g].tools for g in groups)) if groups else set()
    kept = [t for t in tools if t.name not in GATED or t.name in allowed]
    left_out = any(t.name in GATED and t.name not in allowed for t in tools)
    return [*kept, MORE_TOOLS] if left_out else kept


def on_a_guess(name: str, args: dict, tools: list, offered: set[str] | frozenset[str]) -> str:
    """The group of a tool the model called without having been sent it, when its arguments don't
    fit ("" otherwise). It guesses the names: "cancel my reminder" came as {"label": ...}, and a
    reminder's day as {"when": ...}, which nothing read. Better one more round than a guess."""
    if name not in GATED or name in offered:
        return ""
    spec = next((t for t in tools if t.name == name), None)
    if spec is None:
        return ""
    known = set(spec.parameters.get("properties") or {})
    if set(args) <= known and set(spec.parameters.get("required") or []) <= set(args):
        return ""
    return next(g for g, group in GROUPS.items() if name in group.tools)
