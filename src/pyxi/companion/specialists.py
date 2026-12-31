"""The companion's side of the specialist teammates: their tools, and what happens around a job
(saving reminders, scheduling check-ins). Kept out of brain.py; the brain calls :func:`handle`.

Every tool here starts a background job and returns at once, so Pyxi says one short line and
the result arrives as a notification and a chip in the task tray.

* ``travel``: Atlas builds the itinerary of a trip from the confirmations in Gmail.
* ``money``: Penny's monthly spending summary from receipts, budgets, and receipts into a
  spreadsheet (a new one, or theirs through Ledger).
* ``meeting_notes``: Scribe transcribes a recording (local faster-whisper) into notes,
  decisions and action items, and drafts a follow-up email that goes only through a card.
* ``make_flashcards`` and ``quiz``: Sage makes flashcards and a quiz from slides, PDFs or notes, and quizzes them out
  loud (the quiz lives on the brain as ``brain.study_quiz``, one question per voice turn).
* ``watch_me``: Ditto watches them do one item, then does the rest the quietest way it can
  (files, Pixel, Ledger, Scout; the mouse only as a last resort), after a card.
* ``find_again``: Trace finds where they saw something (screen history, files, mail) and
  points at the exact place.
* ``fix_code``: Patch finds the failing line from an error and proposes a small fix; the
  file is written only after the approval card, with a backup beside it. Then it offers to
  run the script again (companion/shell.py, its own card) and says whether the error is gone.

:func:`after_job` runs when any specialist's job ends (the brain calls it from ``_job_done``),
so a job started by a routine or a hand-off gets the same follow-up as one started here.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from otto.llm.base import ToolSpec

from pyxi import plainwords
from pyxi.agents.specialists import RUNNERS
from pyxi.companion.noted import Worked

if TYPE_CHECKING:
    from pyxi.agents.jobs import Job
    from pyxi.companion.brain import Brain

log = logging.getLogger(__name__)

TRAVEL = ToolSpec(
    "travel",
    "Atlas, the travel teammate: builds a day-by-day itinerary of their trip from the "
    "confirmations already in their Gmail (flights, hotels and rentals, times, addresses, "
    "booking references) and sets reminders before each flight. Runs in the background; the "
    "itinerary arrives as a notification. Use it for 'plan my trip', 'what's my itinerary?', "
    "'when's my flight to Toronto?', 'where am I staying in Lisbon?', 'remind me before my "
    "flight'. Set check_in=true only when they also ask to be checked in. Say one short line "
    "that names the job and nothing more.",
    {
        "type": "object",
        "properties": {
            "trip": {
                "type": "string",
                "description": "Which trip, in their words: a city, a hotel or dates. Empty for the next one.",
            },
            "check_in": {
                "type": "boolean",
                "description": "Also check them in online for each flight when check-in opens.",
            },
        },
    },
)

MONEY = ToolSpec(
    "money",
    "Penny, the money teammate. action 'summary': what they spent in a month, from the "
    "receipts in their Gmail, by category and against their budget ('how much did I spend last "
    "month?', 'am I over budget?'); monthly=true also sends that "
    "summary on the 1st of every month. action 'merchant': everything paid to ONE company, "
    "year by year, with `merchant` as they said it and `month` as the period in their words "
    "('how much have I paid Uber since 2021?', 'what has Netflix cost me?', 'my Amazon "
    "spending this year'; leave `month` out for all time). action 'top': the companies their "
    "money went to, ranked ('where does my money go this year?', 'who do I spend the most "
    "with?'), `month` as the period. For 'merchant' and 'top', `file` is a bank or card "
    "statement on this PC (.csv or .pdf, full path; search_files first if they only named it) "
    "to read instead of their mail ('how much Uber on this statement?', 'where did my money "
    "go' with a statement attached or named), and page=true reads the list in the browser tab "
    "they are on instead (their trips, their orders: 'total my Uber trips' with that page "
    "open). Penny adds it up in code and shows how: never add amounts up yourself. action "
    "'sheet': that month's receipts into a "
    "spreadsheet (a new Excel file, or `target`: their own .xlsx path or a Google Sheet link "
    "or name, which Ledger adds the rows to). action 'budget': set a monthly budget (`amount`, "
    "optional `category` like 'groceries' or 'eating out'; amount 0 removes it). Summary and "
    "sheet run in the background: say one short line that names the job. Subscriptions, bills and "
    "price checks have their own tools.",
    {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["summary", "merchant", "top", "sheet", "budget", "monthly_off"],
            },
            "month": {
                "type": "string",
                "description": "In their words: 'this month', 'last month', 'October', '2026-09'. "
                "For merchant and top also 'since 2021', 'this year', '2024', 'last 2 years'.",
            },
            "merchant": {"type": "string", "description": "The company, as they said it: 'Uber'."},
            "file": {"type": "string", "description": "A statement's full path (.csv or .pdf)."},
            "page": {"type": "boolean", "description": "Read the tab they are on instead."},
            "monthly": {"type": "boolean"},
            "amount": {"type": "number"},
            "category": {"type": "string"},
            "target": {"type": "string"},
        },
        "required": ["action"],
    },
)

MEETING = ToolSpec(
    "meeting_notes",
    "Scribe, the meetings teammate: transcribes a recording of a meeting, lecture or call on "
    "this PC (audio or video: .m4a, .mp3, .wav, .mp4, .webm...) right here, then writes notes, "
    "decisions and action items, and drafts a follow-up email. Runs in the background; the "
    "notes arrive as a notification. `file` is the recording's full path (search_files first "
    "if they only named it). `to`: the other people's email addresses, only if they want the "
    "follow-up sent (look them up with gmail_people first); they approve it on a card before "
    "anything is sent. Say one short line that names the job.",
    {
        "type": "object",
        "properties": {
            "file": {"type": "string"},
            "to": {"type": "array", "items": {"type": "string"}},
            "about": {"type": "string", "description": "What the meeting was about, if they said."},
            "language": {"type": "string", "description": "'en', or 'auto' for another language."},
        },
        "required": ["file"],
    },
)

FLASHCARDS = ToolSpec(
    "make_flashcards",
    "Sage, the study teammate: turns lecture slides, a PDF or notes on this PC into flashcards "
    "(a pack of slides, and a CSV that Anki and Quizlet import) and a multiple-choice quiz (a game "
    "in slides, or a sheet to print in Word), in the background. A quiz comes up on their screen "
    "to play as well. To be quizzed on something with no file named, use `quiz`. "
    "`files` are full paths (search_files first if they only named them). For notes they typed or "
    "pasted here, a page or anything on their screen, put the words themselves in `text` instead: "
    "no file is needed, and don't ask to save one. With no notes at all (\"a quiz on World War 2\", "
    "\"flashcards on photosynthesis\") put what it is about in `topic` and nothing in `text`: never "
    "write the notes yourself. Say one short line "
    "that names the job; afterwards they can say 'quiz me'.",
    {
        "type": "object",
        "properties": {
            "files": {"type": "array", "items": {"type": "string"}},
            "text": {"type": "string", "description": "The notes themselves, word for word, when they are not a file."},
            "title": {"type": "string", "description": "With `text`: what the notes are about, in a few words."},
            "topic": {"type": "string", "description": "What it is about, when there are no notes: made from general knowledge."},
            "count": {"type": "integer", "description": "How many flashcards (default 20). Leave out when they only asked for a quiz."},
            "questions": {"type": "integer", "description": "How many quiz questions, when they asked for a quiz. Without `count`, only the quiz is made."},
            "form": {"type": "string", "enum": ["slides", "word"], "description": "'word' when they want Word, a worksheet or something to print; else 'slides'."},
            "focus": {"type": "string", "description": "A part to focus on, if they said."},
        },
        "required": [],
    },
)

QUIZ = ToolSpec(
    "quiz",
    "Quiz them, on a card on screen and out loud, one question per turn. action 'start' (from the latest deck, or "
    "`deck`: a topic or file name; a topic with no flashcards gets a short deck from general "
    "knowledge, so 'quiz me on the heart' just works), 'again' (only the ones they missed), "
    "'answer' (after they reply: `right` true if it means the same as the card's answer, "
    "generous with wording, strict on facts; `said` is what they said), 'stop'. The quiz "
    "says its questions, the marking and the score itself: say nothing beside this call.",
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["start", "again", "answer", "stop"]},
            "deck": {"type": "string"},
            "questions": {"type": "integer", "description": "How many questions (default 10)."},
            "right": {"type": "boolean"},
            "said": {"type": "string"},
            "choice": {"type": "string", "description": "With 'answer', on a question with choices: the letter of the one they mean."},
        },
        "required": ["action"],
    },
)

FIX_CODE = ToolSpec(
    "fix_code",
    "Patch, the coding teammate: works out why a script on this PC fails and proposes the "
    "smallest fix, shown as a diff on a card; the file changes only if they press Allow (a "
    "backup is kept). `error`: the full error text as it is on screen (stack trace, compiler "
    "message, the squiggle's tooltip), copied exactly. `file`: the script's full path when the "
    "error doesn't include it (from the editor's title bar or search_files), with `line` if "
    "you know it. `command`: the command that produced the error, when you can see it (the "
    "line typed in the terminal above the trace, 'python report.py'), so the fix can be "
    "checked by running it again (on its own card). Runs in the background: say one short line.",
    {
        "type": "object",
        "properties": {
            "error": {"type": "string"},
            "file": {"type": "string"},
            "line": {"type": "integer"},
            "command": {"type": "string", "description": "The command that showed the error, exactly."},
            "cwd": {"type": "string", "description": "The folder that command ran in, if shown."},
            "ask": {"type": "string", "description": "What they asked, in their words."},
        },
    },
)

WATCH = ToolSpec(
    "watch_me",
    "Ditto, 'watch me once, then do the rest': for a repetitive job (renaming a folder of "
    "invoices, filing downloads, filling a form per spreadsheet row). action 'start' when they "
    "offer to show you: Ditto watches the screen (which window, button and field, what they "
    "typed; never passwords) while they do ONE item; `folder` is where the items are, if "
    "they said. action 'stop' when they say they're done: Ditto works out the pattern and "
    "shows the plan for the rest on a card, choosing files, Pixel, Ledger or Scout in the "
    "background before ever using the mouse. `items` only if they listed what's left. "
    "'cancel' stops watching; 'undo' puts back the last batch of renamed files.",
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["start", "stop", "cancel", "undo"]},
            "task": {"type": "string", "description": "The job, in their words."},
            "folder": {
                "type": "string",
                "description": "Where the items are (a path, or Desktop/Downloads/Documents).",
            },
            "items": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["action"],
    },
)

FIND = ToolSpec(
    "find_again",
    "Trace, the memory teammate: 'where did I see that pricing page last week?', 'which email "
    "had the Acme quote?', 'that PDF about the lease I opened on Tuesday'. Looks through their "
    "screen history (the Memory Palace), their files (if file search is on) and their mail at "
    "once, and answers with the exact place: the window and the moment, the file's path, or "
    "the email with its link. Runs in the background: say one short line ('Looking.').",
    {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What they're looking for, in their words."},
            "when": {
                "type": "string",
                "description": "Time words if they said: 'last week', 'on Tuesday'.",
            },
        },
        "required": ["query"],
    },
)

SPLIT = ToolSpec(
    "split_bill",
    "Split a bill between people ('split this three ways', 'who owes what?', 'Sam had the "
    "pasta, we shared the wine') from a receipt you can see: on screen, in a photo or in a PDF "
    "you were given. You read the receipt and pass what is on it; the sums are done in code, to "
    "the cent, and shown on a card. Never work the shares out yourself. Give every line of the "
    "receipt as an item with its printed line total, and `who` had it (leave `who` out for "
    "something everyone shared). Tax and tip are amounts as printed, shared in proportion to "
    "what each person had. If they didn't say who had what, split everything evenly: give the "
    "items with no `who`. Ask first only when you can't tell who was there.",
    {
        "type": "object",
        "properties": {
            "people": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Everyone splitting it, by name ('Me' for the user if unnamed).",
            },
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "price": {"type": "number", "description": "The line's total."},
                        "qty": {"type": "integer"},
                        "who": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["name", "price"],
                },
            },
            "tax": {"type": "number"},
            "tip": {"type": "number"},
            "tip_percent": {"type": "number", "description": "When they give a percent, not an amount."},
            "discount": {"type": "number"},
            "total": {"type": "number", "description": "The total printed on the receipt, to check against."},
            "paid_by": {"type": "string", "description": "Who paid, if they said."},
            "currency": {"type": "string", "description": "As printed: '$', 'CA$', '€'."},
        },
        "required": ["people", "items"],
    },
)

ASK_SHEET = ToolSpec(
    "ask_sheet",
    "A question about the numbers in a spreadsheet (.xlsx or .csv): 'what's the total revenue?', "
    "'which rep sold the most?', 'how many orders are unpaid and what are they worth?', 'which "
    "month was best?', 'are there duplicates?', 'is anything wrong with this data?'. The answer "
    "is added up in code from every row and comes back to you: say its figures exactly. ALWAYS "
    "use this for a total, a count, an average, a ranking or a comparison over a sheet's rows. "
    "Never add rows up yourself, never answer from the rows that happen to be on screen, and "
    "never say you can only see part of the sheet. Leave `file` out for the sheet they are "
    "looking at (in any app, or a Google Sheet in their browser) or the one a teammate just "
    "saved: Pyxi finds it. If you don't know the "
    "headings, call it once with op 'columns'. It changes nothing: to add a totals row, remove "
    "duplicates or clean a column, use edit_document.",
    {
        "type": "object",
        "properties": {
            "file": {"type": "string", "description": "Full path. Leave out for the sheet on screen."},
            "op": {
                "type": "string",
                "enum": ["sum", "average", "min", "max", "count", "rows", "duplicates", "problems", "columns"],
                "description": "sum/average/min/max of `value`; count of rows; rows = list the "
                "rows that match `where`; duplicates; problems = what is wrong with the data.",
            },
            "value": {
                "type": "string",
                "description": "The column to add up, by its heading ('Revenue') or letter. Or "
                "arithmetic on headings in square brackets when there is no such column: "
                "'[Units]*[Unit price]*(1-[Discount %]/100)'. Times of day count in hours, so the hours "
                "in a timesheet are '[End]-[Start]-[Break (min)]/60'.",
            },
            "called": {"type": "string", "description": "With arithmetic in `value`: what it comes to, in a word or two ('Sales', 'Hours')."},
            "rate": {"type": "string", "description": "What each one is paid at, with their sign: '$65' for 'what am I owed at $65 an hour'. The answer gives the total and what it comes to."},
            "by": {"type": "string", "description": "Group by this column: 'Region', 'Rep', 'Date'."},
            "period": {
                "type": "string",
                "enum": ["week", "month", "quarter", "year", "weekday"],
                "description": "When `by` is a date column.",
            },
            "where": {
                "type": "array",
                "description": "Conditions, all of which must hold. Each is a column and ONE test: "
                '{"column": "Paid", "is": "No"}, {"column": "Revenue", "over": 1000}. Tests: is, '
                "is_not, over, under, at_least, at_most, between ([low, high]), contains, blank "
                "(true/false), before, after, on (dates as YYYY-MM-DD).",
                "items": {"type": "object"},
            },
            "columns": {
                "type": "array",
                "items": {"type": "string"},
                "description": "For duplicates: the columns that make two rows the same (default: all).",
            },
            "top": {"type": "integer", "description": "Only the biggest N groups ('which rep sold the most' is 1)."},
            "lowest": {"type": "boolean", "description": "Rank from the smallest: 'which month had the lowest revenue' is sum by month with lowest true."},
            "without_duplicates": {"type": "boolean", "description": "Leave repeated rows out."},
            "sheet": {"type": "string", "description": "The tab's name, when the file has several."},
        },
        "required": ["op"],
    },
)

ROLES = set(RUNNERS)  # their jobs' notifications come from job.data (title, body)
SPECS: list[ToolSpec] = [TRAVEL, MONEY, MEETING, FLASHCARDS, QUIZ, FIX_CODE, WATCH, FIND, SPLIT, ASK_SHEET]
TOOLS = {s.name for s in SPECS}
INFO: set[str] = {"quiz", "ask_sheet"}  # tools whose result goes back to the model for another round


_A_BUDGET_MADE = re.compile(
    r"(?i)\b(?:make|create|build|design|draw up|put together|write|prepare|give)\b(?:\s+(?:me|us))?\s+"
    r"(?:a|an|my|our|the)\s+(?:[\w-]+\s+){0,3}budget\b(?!\s+(?:of|limit|cap)\b)"
)


def asks_for_a_budget_file(said: str) -> bool:
    """ "Make me a monthly budget with rent 1,400 and groceries 450" is a file to keep; "set my
    budget to 1,200" and "make my grocery budget $400" are a limit to watch."""
    if not (m := _A_BUDGET_MADE.search(said or "")):
        return False
    return not re.match(r"\s*(?:to|be|at|is)?\s*[$€£৳]?\d[\d,.]*\s*(?:a|per|each)?\s*(?:month|week)?\W*$", said[m.end():])


async def handle(brain: Brain, name: str, args: dict[str, Any]) -> str | None:
    if name == "travel":
        return await _travel(brain, args)
    if name == "money":
        return await _money(brain, args)
    if name == "meeting_notes":
        return await _meeting(brain, args)
    if name == "find_again":
        return await _find(brain, args)
    if name == "split_bill":
        return await _split(brain, args)
    if name == "ask_sheet":
        return await _ask_sheet(brain, args)
    if name == "watch_me":
        return await _watch(brain, args)
    if name == "fix_code":
        return await _fix_code(brain, args)
    if name == "make_flashcards":
        return await _study(brain, {**args, "action": "make"})
    if name == "quiz":
        action = str(args.get("action") or "start")
        return await _study(brain, {**args, "action": "quiz" if action == "start" else action})
    return None


async def after_job(brain: Brain, job: Job) -> None:
    """Follow-ups when a specialist's job ends. A problem here never breaks the card."""
    try:
        if job.role == "travel":
            await after_trip(brain, job)
        elif job.role == "money":
            await after_money(brain, job)
        elif job.role == "meetings":  # the card can wait half an hour: not inside the job
            brain._spawn(after_meeting(brain, job))
        elif job.role == "coder":  # the same: the card waits for them
            brain._spawn(after_fix(brain, job))
        elif job.role == "automation":
            brain._spawn(after_repeat(brain, job))
        elif job.role == "study":
            await after_study(brain, job)
    except Exception:
        log.exception("after %s's job", job.agent_name)


def _no_mailbox(tool: str, what: str) -> str:
    """Google is connected, but not for reading mail (connectors/google.py, AUDITED): what the
    model says in place of starting a job that would fail a second later."""
    return (
        f"{tool}: not started. Pyxi can't read a whole mailbox yet, so {what}. Say so in one "
        "short sentence, and that this is coming later. Don't tell them to connect Google: it "
        "is connected. If they have the email or the page open in their browser, offer to "
        "work from that."
    )


def _share_google(brain: Brain) -> bool:
    """The teammates' jobs read mail through the brain's own Google connection."""
    if not brain.connectors.google.connected():
        return False
    brain.jobs.google = brain.connectors.google
    return True


# ---------------------------------------------------------------------------------- Atlas
async def _travel(brain: Brain, args: dict[str, Any]) -> str:
    if not _share_google(brain):
        return (
            "travel: Gmail isn't connected, so Atlas can't read their bookings. Tell them to "
            "connect Google in Settings, in one sentence."
        )
    if not brain.connectors.google.has_mail():
        return _no_mailbox("travel", "Atlas can't read their bookings from their mail")
    if note := await brain.google_run_out("travel"):
        return note
    trip = str(args.get("trip") or "").strip()
    job = await brain.jobs.start(
        "atlas",
        f"Itinerary: {trip or 'your next trip'}",
        params={"trip": trip, "check_in": bool(args.get("check_in"))},
    )
    return (
        f"Started {job.id}: {job.agent_name} is reading their travel mail in the background. "
        "Say one short line that names the job; the itinerary comes as a notification."
    )


async def after_trip(brain: Brain, job: Job) -> list[str]:
    """Save the trip's reminders (once each), and schedule check-ins if they asked."""
    data = job.data if isinstance(job.data, dict) else {}
    # A flight that moved or was cancelled: the reminders an earlier run set for it go.
    stale = set(data.get("stale_reminders") or [])
    gone = [brain.routines.remove(r.id) for r in list(brain.routines.items) if r.key in stale]
    if gone:
        await brain.hub.emit("routines", routines=brain.routines.public())
    if job.status != "done":
        return []
    added = []
    for r in data.get("reminders") or []:
        if brain.routines.has_key(r["key"]):
            continue
        brain.routines.add(
            r["title"],
            on=r["on"],
            time=r["time"],
            kind="remind",
            message=r["message"],
            key=r["key"],
        )
        added.append(r["key"])
    if added:
        await brain.hub.emit("routines", routines=brain.routines.public())
    if job.params.get("check_in"):
        from pyxi.companion import paperwork  # the flight check-in: Scout, when it opens

        for f in data.get("flights") or []:
            if not f.get("ref"):
                continue
            note = await paperwork.handle(
                brain,
                "check_in_flight",
                {
                    "confirmation": f["ref"],
                    "departure": f["depart"],
                    "airline": f.get("airline") or "",
                    "flight": f["flight"],
                    "from": f.get("origin_city") or f.get("origin") or "",
                    "url": f.get("checkin_url") or "",
                },
            )
            log.info("atlas check-in %s: %s", f["flight"], (note or "")[:120])
            if (note or "").startswith("check_in_flight:") and "already" not in note:
                need = "the last name on the booking" if "last name" in note else "a few details"
                await brain._notify(
                    job.id,
                    ok=False,
                    title=f"Check-in for {f['flight']} isn't set up",
                    body=f"I need {need}. Tell me and I'll check you in when it opens.",
                )
                break
    return added


# ---------------------------------------------------------------------------------- Penny
def schedule_monthly(brain: Brain, now: datetime | None = None) -> str | None:
    """Next month's summary of the month before, on the 1st at 09:00 (once)."""
    now = now or datetime.now()
    when = (now.replace(day=1) + timedelta(days=32)).replace(day=1, hour=9, minute=0)
    key = f"penny:monthly:{when:%Y-%m}"
    if brain.routines.has_key(key):
        return None
    brain.routines.add(
        "Penny: last month's spending",
        on=when.date().isoformat(),
        time="09:00",
        kind="job",
        key=key,
        job={
            "agent": "penny",
            "task": "Spending: last month",
            "params": {"action": "summary", "month": "last month", "monthly": True},
        },
        now=now,
    )
    return f"{when:%a} {when.day} {when:%b}"


async def _money(brain: Brain, args: dict[str, Any]) -> str:
    from pyxi.agents import penny

    action = str(args.get("action") or "summary")
    if action == "budget" and asks_for_a_budget_file(brain._user_text or ""):
        # Live, 25 December: "make me a monthly budget with rent fourteen hundred, ..." made a
        # workbook once, and once only set three spending limits, with nothing to open.
        return (
            "money: not set. They asked you to MAKE a budget, which is a spreadsheet to open and "
            "use: call edit_document now with their amounts and what they bring home, in this reply."
        )
    if action == "budget":
        try:
            amount = float(args.get("amount") or 0)
        except (TypeError, ValueError):
            return "money: the budget needs an amount, as a number."
        if re.search(r"(?i)\b(?:savings?|save|invest\w*)\b", str(args.get("category") or "")):
            return "money: savings are not spending, so there's no limit to set or watch for them. Say so in a few words."
        said = penny.set_budget(brain.settings.data_dir, amount, str(args.get("category") or ""))
        return Worked(f"money: {said} Say that in a few words.")
    if action == "monthly_off":
        for r in [r for r in brain.routines.items if (r.key or "").startswith("penny:monthly")]:
            brain.routines.remove(r.id)
        await brain.hub.emit("routines", routines=brain.routines.public())
        return Worked("money: the monthly summary is off. Say so in a few words.")
    if action in ("merchant", "top"):
        return await _money_long(brain, action, args)
    if not _share_google(brain):
        return (
            "money: Gmail isn't connected, so Penny can't read their receipts. Tell them to "
            "connect Google in Settings, in one sentence."
        )
    if not brain.connectors.google.has_mail():
        return _no_mailbox("money", "Penny can't read their receipts")
    if note := await brain.google_run_out("money"):
        return note
    month = str(args.get("month") or "this month").strip()
    target = str(args.get("target") or "").strip().strip('"')
    own_file = action == "sheet" and target.lower().endswith((".xlsx", ".xlsm"))
    if own_file and not Path(target).expanduser().is_file():
        return f"money: there's no spreadsheet at {target}. Find it with search_files first."
    params: dict[str, Any] = {"action": "sheet" if action == "sheet" else "summary", "month": month}
    if action == "sheet" and target:
        params["target"] = target
    if args.get("monthly"):
        params["monthly"] = True
    what = "Receipts to a spreadsheet" if action == "sheet" else "Spending"
    job = await brain.jobs.start("penny", f"{what}: {month}", params=params)
    return (
        f"Started {job.id}: {job.agent_name} is reading their receipts in the background. "
        "Say one short line that names the job; the result comes as a notification."
    )


async def _ask_sheet(brain: Brain, args: dict[str, Any]) -> str:
    """A question about a sheet's numbers, answered in code (agents/sheet_ask.py). The figures
    go back to the model to say, and on a card when there is a breakdown.

    When the sheet can't be read, Pyxi says why itself, once, with the one next step
    (companion/sheetsource.py), and the turn ends there. Live, 1 December: the refusal went
    back to the model, which asked twice more, got it twice more, and then told them
    "Google won't let my tool read it" about a file on their own PC."""
    from pyxi.agents import sheet_ask
    from pyxi.companion import sheetsource

    said = str(args.get("file") or "").strip().strip('"')
    query = {k: v for k, v in args.items() if k != "file" and v not in (None, "", [])}
    src = await sheetsource.source(brain, said, query)
    if src.path is None:
        if src.say:
            brain._sheet_offer = src.offer or None
            brain._speak(src.say, result=True)  # the answer itself, not a line before a lookup
            brain._end_turn = True  # they have heard the true reason: no second try, no other words
            return src.note or f"ask_sheet: not answered, and they have been told why in these words: \"{src.say}\" Say nothing more and call no tool."
        return src.note
    path = src.path
    try:
        text, card = await sheetsource.answer(brain, path, src.label, query)
    except sheet_ask.AskError as exc:
        return f"ask_sheet: {exc} (File: {path.name}.) Try again with the right heading, or ask them."
    except Exception as exc:
        log.exception("ask_sheet failed on %s", path.name)
        line = sheetsource.unreadable(path, exc)
        brain._speak(line, result=True)
        brain._end_turn = True
        return f"ask_sheet: not answered, and they have been told why in these words: \"{line}\" Say nothing more and call no tool."
    return (
        f"ask_sheet, from {src.label or path.name} (added up in code; these figures are exact):\n{text}\n"
        "Say the answer in one or two short sentences with these exact figures"
        + (", and that the breakdown is on the card" if card else "")
        + ". If a Note changes what the figure means (repeated rows, numbers typed as text), "
        "say it in a few words. Don't offer to do the sum another way."
        + (
            # Live, 1 December: with the breakdown already up, a second card was put over it
            # (show_answer, then a cue card), and a shop's search was opened for its title.
            " The card is already on their screen: answer with `say` alone. No show_answer, no "
            "explain_on_screen, no search and no page for this."
            if card
            else ""
        )
    )


async def _split(brain: Brain, args: dict[str, Any]) -> str:
    """Who owes what (companion/splitbill.py). The card carries every person's lines; what the
    model gets back is the one thing to say."""
    from pyxi.companion import splitbill

    def number(key: str) -> float:
        try:
            return float(args.get(key) or 0)
        except (TypeError, ValueError):
            return 0.0

    people = [str(p) for p in args.get("people") or []]
    items = [i for i in args.get("items") or [] if isinstance(i, dict)]
    printed = args.get("total")
    try:
        got = splitbill.split(
            items,
            people,
            tax=number("tax"),
            tip=number("tip"),
            tip_percent=number("tip_percent"),
            discount=number("discount"),
            total=float(printed) if printed not in (None, "") else None,
            paid_by=str(args.get("paid_by") or ""),
            currency=str(args.get("currency") or "$"),
        )
    except (splitbill.SplitError, TypeError, ValueError) as exc:
        return f"split_bill: not done. {exc} Ask them for what's missing, in one short line."
    body = got.body() + (f" {got.note}" if got.note else "")
    amounts = re.findall(r"(?:[A-Z]{1,3})?[$£€]\s?\d[\d,]*(?:\.\d+)?", got.title())
    await brain._notify(
        "split-bill", ok=True, title=got.title(), body=body, changes=got.card_lines(),
        notes=[got.note] if got.note else [], figure=amounts[-1] if amounts else "",
    )  # fmt: skip
    return Worked(
        f"split_bill: done, and the card shows each person's lines. {got.title()}. {body} Say "
        "that in one or two short sentences, with these exact amounts."
    )


STATEMENTS = (".csv", ".pdf")


async def _money_long(brain: Brain, action: str, args: dict[str, Any]) -> str:
    """One company over the years, or the companies ranked (agents/penny_history.py): from
    their mail, or with no mailbox at all from a statement file or the page they are on."""
    name = str(args.get("merchant") or "").strip().strip('"')
    if action == "merchant" and not name:
        return "money: which company? Ask them in a few words."
    params: dict[str, Any] = {"action": action, "month": str(args.get("month") or "").strip()}
    if name:
        params["merchant"] = name
    file = str(args.get("file") or "").strip().strip('"')
    if file:
        path = Path(file).expanduser()
        if not path.is_file():
            return f"money: there's no file at {file}. Find it with search_files first."
        if path.suffix.lower() not in STATEMENTS:
            return (
                f"money: {path.name} isn't a statement Penny can read. It needs the .csv (best) "
                "or .pdf from their bank's site. Tell them in one sentence."
            )
        params["file"] = str(path)
    elif args.get("page"):
        from pyxi.companion import tabwork

        page = str(await tabwork.handle(brain, "read_tab", {}) or "")
        if page.startswith(("read_tab:", "use_tab:")) or len(page) < 80:
            return page or "money: the page couldn't be read. Tell them in one sentence."
        params["page"] = page
    else:
        if not _share_google(brain):
            return (
                "money: not started. Gmail isn't connected, so Penny can't read their receipts. "
                "Tell them in two short sentences that she can do this from a bank or card "
                "statement instead (the .csv from their bank's site), or from the page if they "
                "open the company's own list of orders or trips."
            )
        if not brain.connectors.google.has_mail():
            return (
                "money: not started. Pyxi can't read a whole mailbox yet. Tell them in two short "
                "sentences that Penny can do this from a bank or card statement instead (the "
                ".csv from their bank's site), or from the page if they open the company's own "
                "list of orders or trips. Don't tell them to connect Google: it is connected."
            )
        if note := await brain.google_run_out("money"):
            return note
    what = f"{name} spending" if name else "Where the money goes"
    job = await brain.jobs.start("penny", f"{what}: {params['month'] or 'all time'}", params=params)
    return (
        f"Started {job.id}: {job.agent_name} is adding it up in the background. Say one short "
        "line that names the job; the result comes as a notification, with a spreadsheet of "
        "every line."
    )


async def after_money(brain: Brain, job: Job) -> None:
    """A monthly summary books the next one (it also starts the series the first time)."""
    if job.params.get("monthly") and schedule_monthly(brain):
        await brain.hub.emit("routines", routines=brain.routines.public())


# ---------------------------------------------------------------------------------- Scribe
async def _meeting(brain: Brain, args: dict[str, Any]) -> str:
    from pyxi.agents import scribe

    raw = str(args.get("file") or "").strip().strip('"')
    path = Path(raw).expanduser() if raw else None
    if path is None or not path.is_file():
        return (
            f"meeting_notes: there's no recording at {raw or '(no path)'}. Find it with "
            "search_files (kind audio or video) first, or ask them where it is."
        )
    if path.suffix.lower() not in scribe.AUDIO:
        return f"meeting_notes: {path.name} isn't an audio or video file."
    to = args.get("to") or []
    to = [str(t).strip() for t in (to if isinstance(to, list) else [to]) if str(t).strip()]
    brain.jobs.stt = brain.stt  # the warm model push-to-talk already uses
    job = await brain.jobs.start(
        "scribe",
        f"Meeting notes: {path.name}",
        files=[str(path)],
        params={
            "to": to,
            "about": str(args.get("about") or ""),
            "language": str(args.get("language") or "en"),
        },
    )
    return (
        f"Started {job.id}: {job.agent_name} is listening to {path.name} in the background. "
        "Say one short line that names the job; the notes come as a notification."
    )


async def after_meeting(brain: Brain, job: Job) -> bool:
    """The follow-up email, on an approval card. Sent only on Allow; True if it was sent."""
    data = job.data if isinstance(job.data, dict) else {}
    draft = data.get("follow_up") or {}
    to = [str(t) for t in job.params.get("to") or []]
    if job.status != "done" or not draft.get("body") or not to:
        return False
    if not brain.connectors.google.has_mail():
        # They asked for it to be sent: silence here read as "the card is coming" (audit).
        linked = brain.connectors.google.connected()
        await brain._notify(
            job.id,
            ok=False,
            title="I can't send the follow-up from here" if linked else "The follow-up needs Gmail connected",
            body="I can't send mail for you yet. The draft is in the notes: copy it into an "
            "email, or ask me to write it in your Gmail tab."
            if linked
            else "I can't put the follow-up on a card to send until Gmail is connected in "
            "Settings. The draft is in the notes.",
            say=True,
        )
        return False
    out = await brain.connectors.google.gmail_send(
        {"to": ", ".join(to), "subject": draft.get("subject") or "Follow-up", "body": draft["body"]}
    )
    if isinstance(out, str):  # a problem with the addresses: say so on the card's place
        await brain._notify(
            job.id, ok=False, title="The follow-up wasn't sent", body=out[:200], say=True
        )
        return False
    if not await brain._within_limits(out.channel, out.action):  # the hourly email limit
        return False
    ok = await brain.hub.request(
        "confirm",
        timeout=1800,
        job_id=job.id,
        agent=job.agent_name,
        action=out.action,
        reason=out.preview,
    )
    if not ok:
        return False
    try:
        line = await out.run()
        await brain._count_sent(out)
    except Exception as exc:
        log.exception("follow-up email failed")
        await brain._notify(
            job.id, ok=False, title="The follow-up didn't send", body=plainwords.plain_failure(exc, limit=200), say=True
        )
        return False
    # Said as well as shown (say=True): what came of a card they allowed was a ten second
    # notice and nothing else.
    await brain._notify(job.id, ok=True, title="Follow-up sent", body=line[:200], say=True)
    return True


# ---------------------------------------------------------------------------------- Sage
async def _topic_deck(brain: Brain, topic: str, n: int) -> Any:
    """A few cards on a well-known topic from the model's own knowledge (one quick call)."""
    from otto.llm.base import Message

    from pyxi.agents import sage

    n = max(3, min(n, 15))
    try:
        resp = await brain.llm.complete(
            system=sage.SYSTEM_TOPIC,
            messages=[
                Message.user(
                    f"No notes: use well-established facts only. 3 cards and exactly {n} quiz "
                    f"questions on: {topic}. Short, exam-style questions; answers of one sentence."
                )
            ],
            max_tokens=2500,
        )
    except Exception:
        log.exception("couldn't make a deck on %s", topic)
        return None
    title, cards, quiz = sage.parse(resp.text)
    if not cards and not quiz:
        return None
    cards = cards[:n] or [sage.Card(q.q, q.choices[q.answer]) for q in quiz]
    deck = sage.Deck(title or topic, f"{topic}.topic", cards, sage.spread(quiz[:n], seed=len(topic)))
    try:
        sage.save_deck(brain.settings.data_dir, deck)  # "quiz me again" finds it later
    except Exception:
        log.warning("couldn't save the %s deck", topic, exc_info=True)
    return deck


async def _play(brain: Brain, deck: Any, asked: int, note: str = "", opener: str = "", files: dict[str, str] | None = None) -> Any:
    """Put a quiz on this deck on screen and ask its first question. The ones to pick from
    alone when there are enough of them, the plain cards after them when there aren't."""
    from pyxi.agents import sage
    from pyxi.companion import quizcard

    playing = sage.playable(deck)
    pick = sum(1 for c in playing.cards if c.choices)
    quiz = sage.Quiz.start(playing, asked or (min(10, pick) if pick >= 3 else 10))
    await quizcard.show(brain, quiz, note, files)
    if opener:
        brain._speak(f"{opener} {quizcard.question(quiz)}", result=True)
        brain._end_turn = True  # asked, and now it is theirs to answer
    return quiz


async def after_study(brain: Brain, job: Job) -> None:
    """A quiz was made: it comes up as a card to play, as well as the file."""
    from pyxi.agents import sage

    if job.status != "done" or not job.params.get("play"):
        return
    decks = job.data.get("decks") if isinstance(job.data, dict) else None
    deck = next((d for d in sage.load_decks(brain.settings.data_dir) if decks and d.slug == decks[0]), None)
    if deck is not None:
        made = {("word" if f.endswith(".docx") else "slides"): f for f in job.outputs if Path(f).stem.rstrip(")0123456789 (").endswith("quiz") and f.endswith((".docx", ".pptx"))}
        await _play(brain, deck, sage.as_count(job.params.get("questions"), 0), sage.named(deck.source), files=made)


async def _study(brain: Brain, args: dict[str, Any]) -> str:
    from pyxi.agents import sage
    from pyxi.companion import quizcard

    action = str(args.get("action") or "make")
    quiz: sage.Quiz | None = getattr(brain, "study_quiz", None)
    if action == "make":
        raw = args.get("files") or []
        paths = [
            Path(str(f).strip().strip('"')).expanduser()
            for f in (raw if isinstance(raw, list) else [raw])
            if str(f).strip()
        ]
        typed = str(args.get("text") or "").strip()
        said = str(getattr(brain, "_user_text", "") or "")
        topic = " ".join(str(args.get("topic") or "").split())[:120]
        if typed and not paths and sage.is_request(typed):  # the request itself, sent as notes
            said = said or typed
            topic, typed = topic or str(args.get("title") or "").strip() or sage.topic_of(typed), ""
        if typed and not paths:
            paths = [await asyncio.to_thread(sage.keep_typed, typed, str(args.get("title") or ""), brain.settings.data_dir)]
        missing = [p for p in paths if not p.is_file()]
        if missing or not (paths or topic):
            names = ", ".join(p.name for p in missing) or "the notes"
            return f"make_flashcards: I can't find {names}. Find the exact path with search_files first."
        if re.search(r"(?i)\b(?:quiz|test) me\b", said) and not re.search(r"(?i)\b(?:make|create|write|generate|build)\b", said):
            # "Quiz me on my essay" is played at once when its cards are there already, never
            # made again (live, 24 December). With no notes, a topic has its own quick way.
            about = " ".join(p.stem for p in paths) or topic
            deck = sage.find_deck(brain.settings.data_dir, about, strict=True)
            if (deck is not None and deck.cards) or not paths:
                return await _study(brain, {"action": "quiz", "deck": deck.title if deck is not None and deck.cards else topic, "questions": args.get("questions")})
        odd = [p for p in paths if p.suffix.lower() not in sage.READABLE]
        if odd:
            return f"make_flashcards: Sage can't read {odd[0].name} (slides, PDFs, Word and text files work)."
        questions = sage.as_count(args.get("questions"), 0)
        quiz_only = questions > 0 and not args.get("count")
        form = str(args.get("form") or "").lower() or ("word" if re.search(r"(?i)\b(?:word|docx|document|print\w*|worksheet|on paper|hand ?outs?)\b", said) else "slides")
        job = await brain.jobs.start(
            "sage",
            f"{'Quiz' if quiz_only else 'Flashcards'}: {', '.join(p.name for p in paths[:3]) or topic}",
            files=[str(p) for p in paths],
            params={
                "count": sage.as_count(args.get("count"), 20),
                "focus": str(args.get("focus") or ""),
                "questions": min(questions, 30),
                "quiz_only": quiz_only,
                "form": form,
                "play": quiz_only or bool(re.search(r"(?i)\b(?:quiz|test) me\b", said)),
                "topic": "" if paths else topic,
            },
        )
        return (
            f"Started {job.id}: {job.agent_name} is making the {'quiz' if quiz_only else 'cards'} in the background. Say one "
            "short line that names the job; "
            + ("the quiz comes up on their screen to play, with the file." if quiz_only else "they get a notification, then can say 'quiz me'.")
        )
    if action in ("quiz", "again"):
        if action == "again" and quiz and quiz.missed:
            quiz = sage.Quiz.start(quiz.deck, len(quiz.missed), only=list(quiz.missed))
            await quizcard.show(brain, quiz)
            brain._speak(f"Here we go. {quizcard.question(quiz)}", result=True)
            brain._end_turn = True
        else:
            # (Live, 24 December: the topic came in `topic`, was not looked at, and "test me on
            # the heart" was a quiz on photosynthesis.)
            topic = next((w for k in ("deck", "topic", "title", "file") if (w := str(args.get(k) or "").strip())), "")
            topic = Path(topic).stem if re.search(r"[\\/]", topic) else topic
            if not topic and re.search(r"(?i)\b(?:quiz|test) me\b", str(getattr(brain, "_user_text", "") or "")):
                topic = sage.topic_of(brain._user_text)
            # A named topic gets its own deck or none: "quiz me on the heart" with only a
            # French Revolution deck saved was a quiz on the French Revolution (audit).
            deck = sage.find_deck(brain.settings.data_dir, topic, strict=True)
            if (deck is None or not deck.cards) and topic:
                # "Quiz me on the heart" with no notes: a short deck from what's well known,
                # made now, so they're quizzed instead of told to find their slides first.
                deck = await _topic_deck(brain, topic, sage.as_count(args.get("questions"), 5))
            other = ""
            if deck is None or not deck.cards:  # the topic deck didn't come: their latest one
                deck = sage.find_deck(brain.settings.data_dir)
                if topic and deck is not None and deck.cards:
                    other = (
                        f" (There are no cards on {topic!r} and none could be made just now: "
                        "this is their latest deck. Say so in the line that starts it.)"
                    )
            if deck is None or not deck.cards:
                return (
                    "quiz: there are no flashcards yet and no topic was named. Ask what to be "
                    "quizzed on, or offer to make cards from their slides or notes."
                )
            if not other and sage.made_up(brain.settings.data_dir, deck):
                # None of their decks is about it: they should know these aren't their notes.
                other = (
                    " (None of their own decks is about this, so these cards are from "
                    "general knowledge, not their notes. Say so in the line that starts it.)"
                )
            theirs = "" if not other else (
                f"I have no cards on {topic}, so this is your latest set, {deck.title}." if "no cards on" in other
                else "These are from general knowledge, not your notes."
            )
            quiz = await _play(brain, deck, sage.as_count(args.get("questions"), 0), theirs or sage.named(deck.source),
                               theirs or f"Here's your quiz on {deck.title}.")
            return (
                f"quiz: on {quiz.deck.title}, {len(quiz.order)} questions.{other} It is on their "
                f"screen and the first question was asked out loud. Say nothing more.\n{quiz.ask()}"
            )
        return (
            f"quiz: on {quiz.deck.title}, {len(quiz.order)} questions, the ones they missed. It is on "
            f"their screen and the first was asked out loud. Say nothing more.\n{quiz.ask()}"
        )
    if action == "stop":
        await quizcard.close(brain, quizcard.board(brain))
        if quiz is None:
            return "quiz: there's no quiz going."
        return Worked(f"quiz: quiz stopped at {quiz.score()}. Say so in a few words.")
    if action == "answer":
        if quiz is None or quiz.done:
            return "quiz: there's no question waiting. Offer a quiz."
        # One reply answers one question. A question asked earlier in this same turn (by
        # start, or by the answer just marked) hasn't been heard yet: marking it now would
        # score a reply they never gave and skip ahead.
        calls = getattr(brain, "_calls", None) or []
        if any(c.get("tool") == "quiz" for c in calls[:-1]):
            return (
                f"quiz: they haven't answered question {quiz.at + 1} yet ({quiz.current().q}); "
                "it was only just asked. Don't give its answer and don't call quiz again this "
                "turn: say what the earlier result told you, ask that question, and stop."
            )
        card = quiz.current()
        right, pick = bool(args.get("right")), None
        if card.choices:  # which one they meant is the model's to hear; whether it's right is not
            pick = quizcard.choice_said(str(args.get("choice") or "") or str(args.get("said") or ""), card.choices)
            right = pick == quizcard.right_choice(card) if pick is not None else right
        shown = quizcard.board(brain) or await quizcard.show(brain, quiz)
        await quizcard.catch_up(brain, shown)
        await quizcard.mark(brain, shown, right, pick)
        line = await quizcard.say_marked(brain, shown, card, right)
        brain._end_turn = True  # marked and asked from the deck: nothing for the model to add
        return f'quiz: marked {"right" if right else "wrong"}, {quiz.right} of {quiz.at} so far. They heard: "{line}" Say nothing more.'
    return f"quiz: unknown action {action!r}."


# ---------------------------------------------------------------------------------- Patch
async def _fix_code(brain: Brain, args: dict[str, Any]) -> str:
    from pyxi.agents import patch

    error = str(args.get("error") or "").strip()
    raw = str(args.get("file") or "").strip().strip('"')
    if raw:
        path = Path(raw).expanduser()
        if not path.is_file():
            return f"fix_code: there's no file at {raw}. Find it with search_files, or ask them."
        # The line they gave, else the one the error itself names for this file: with `file`
        # and a traceback but no `line`, Patch was shown the top of the file, not line 300.
        line = patch.as_line(args.get("line")) or patch.line_in(error, path)
        loc = patch.Location(str(path), line)
    else:
        found = patch.locations(error)
        if not found:
            return (
                "fix_code: the error doesn't name a file on this PC. Ask them which script it "
                "is (or read the editor's title bar), then call fix_code with `file`."
            )
        loc = found[0]
    path = Path(loc.path)
    if path.suffix.lower() not in patch.CODE:
        return f"fix_code: {path.name} isn't a script Patch edits."
    job = await brain.jobs.start(
        "patch",
        f"Fix: {path.name}" + (f" line {loc.line}" if loc.line else ""),
        files=[str(path)],
        params={
            "error": error[-6000:],
            "line": loc.line,
            "ask": str(args.get("ask") or ""),
            "command": str(args.get("command") or "").strip()[:1000],
            "cwd": str(args.get("cwd") or "").strip().strip('"'),
            # Asked for in their own words: only then is running it again offered (a routine
            # or a page never starts a command that can change anything).
            "own": not getattr(brain, "_synthetic", False),
        },
    )
    return (
        f"Started {job.id}: {job.agent_name} is looking at {path.name} in the background. "
        "Say one short line; the fix comes on a card they approve before anything changes."
    )


async def after_fix(brain: Brain, job: Job) -> bool:
    """The diff on an approval card; the file changes only on Allow. True if it was applied."""
    from pyxi.agents import patch

    data = job.data if isinstance(job.data, dict) else {}
    if job.status != "done" or not data.get("fix"):
        return False
    fix = patch.Fix(**data["fix"])
    name = Path(fix.path).name
    ok = await brain.hub.request(
        "confirm",
        timeout=1800,
        job_id=job.id,
        agent=job.agent_name,
        action=f"Apply this fix to {name}?",
        # Which file, in full: two projects can each have a utils.py, and the path may have
        # come from an error read off the screen rather than from them.
        reason=(f"{fix.why}\n\n" if fix.why else "")
        + f"File: {fix.path}\n\n"
        + fix.diff  # the whole change, exactly as it will be written (the card scrolls)
        + "\n\nA backup of the file is kept beside it.",
    )
    if not ok:
        return False
    try:
        backup = await asyncio.to_thread(patch.apply, fix)
        entry = brain.audit.add(
            "wrote",
            f"Changed line {fix.line} of {name}",
            agent=job.agent_name,
            detail=fix.diff,
            undo={"type": "patch", "path": fix.path, "backup": str(backup)},
        )
    except (OSError, RuntimeError, UnicodeDecodeError) as exc:
        await brain._notify(
            job.id, ok=False, title=f"{name} wasn't changed", body=plainwords.plain_failure(exc, limit=200), say=True
        )
        return False
    await brain._notify(  # said too: the fix they allowed was a silent notice (audit)
        job.id,
        ok=True,
        title=f"Fixed {name}",
        body=f"Line {fix.line} changed. The old version is saved as {backup.name}.",
        files=[fix.path],
        say=True,
    )
    brain.history = [
        *brain.history[-11:],
        (
            f"(applied {job.agent_name}'s fix to {fix.path})",
            f"(notified: fixed {name}, backup {backup.name})",
        ),
    ]
    plan = rerun_plan(job, fix)
    if plan is not None and job.params.get("own"):
        # Patch used to stop at "Fixed": whether the error had really gone was left to them.
        # Now it offers to run it again, on its own card, and says what came of it.
        await recheck(brain, job, fix, plan, entry, backup)
    return True


def rerun_plan(job: Job, fix: Any) -> tuple[str, str, str] | None:
    """How to run it again: the command that showed the error, else the script itself for
    Python and Node. (shell, script, folder), or None when there is no way to tell."""
    path = Path(fix.path)
    command = str(job.params.get("command") or "").strip()
    cwd = str(job.params.get("cwd") or "").strip()
    folder = cwd if cwd and Path(cwd).expanduser().is_dir() else str(path.parent)
    if command:
        return "powershell", command, folder
    runner = {".py": "python", ".pyw": "python", ".js": "node", ".mjs": "node", ".cjs": "node"}.get(path.suffix.lower())
    if runner is None:
        return None
    return "powershell", f'{runner} "{path}"', str(path.parent)


async def recheck(brain: Brain, job: Job, fix: Any, plan: tuple[str, str, str], entry: dict[str, Any], backup: Path) -> str:
    """Run it again after the fix (only on Allow) and say whether the error is gone; if not,
    offer to put the old version back. Returns what happened: "gone", "failing", "restored",
    or how the run ended ("declined", "denied", "admin"...)."""
    from pyxi.companion import shell

    name = Path(fix.path).name
    which, script, folder = plan
    out = await shell.ask_and_run(
        brain,
        which,
        script,
        why=f"Runs {name} again, to check the fix worked.",
        cwd=folder,
        own_words=True,
        asked="",
        agent=job.agent_name,
        job_id=job.id,
        background=False,  # Patch is a job already, and needs the answer to judge its fix
    )
    if out.status != "ran" or out.ran is None:
        return out.status
    ran = out.ran
    if ran.code == 0 or (ran.timed_out and not shell.first_error(ran.output)):
        body = (
            f"{name} ran again and finished without an error."
            if ran.code == 0
            else f"{name} ran for {int(ran.seconds)} seconds without the error, then I stopped it."
        )
        await brain._notify(job.id, ok=True, title="The error is gone", body=body, say=True)
        brain.history = [*brain.history[-11:], (f"(ran {name} again after the fix)", f"(notified: the error is gone. {body})")]
        return "gone"
    line = shell.first_error(ran.output) or f"exit code {ran.code}"
    await brain._notify(job.id, ok=False, title="Still failing", body=f"{name} still fails: {line}", say=True)
    brain.history = [*brain.history[-11:], (f"(ran {name} again after the fix)", f"(notified: still failing: {line})")]
    back = await brain.hub.request(
        "confirm",
        timeout=1800,
        job_id=job.id,
        agent=job.agent_name,
        action=f"Put the old version of {name} back?",
        reason=f"Still failing: {line}\n\nThe fix is in the file now. The version from before it is "
        f"saved as {backup.name}; this puts that back (the fixed one is kept beside it).",
    )
    if not back:
        return "failing"
    said = await asyncio.to_thread(brain.audit.undo, entry["id"])
    await brain._notify(job.id, ok=True, title=f"{name} is back as it was", body=said[:200], say=True)
    return "restored"


# ---------------------------------------------------------------------------------- Ditto
async def _watch(brain: Brain, args: dict[str, Any]) -> str:
    from pyxi.agents import ditto

    action = str(args.get("action") or "start")
    rec: ditto.Recorder | None = getattr(brain, "ditto_recorder", None)
    out_dir = brain.settings.data_dir / "watch"
    if action == "start":
        if rec is not None:
            return "watch_me: already watching. Tell them to say 'done' when they've finished one."
        folder = str(args.get("folder") or "").strip().strip('"')
        if folder and not Path(folder).expanduser().is_dir():
            from pyxi import tidy

            known = tidy.known_folder(folder)
            if known is None:
                return f"watch_me: there's no folder {folder!r}. Ask them which folder the items are in."
            folder = str(known)

        async def snap() -> Any:
            ctx = await brain.screen.capture(pixels=True)
            if ctx.excluded or ctx.screenshot is None:
                return None
            img = ctx.screenshot.copy()
            img.thumbnail((960, 540))
            return img

        def log_step(step: ditto.Step) -> None:
            brain.activity.log(
                "watch",
                app=step.app,
                title=step.title,
                name=step.name,
                role=step.role,
                detail=step.line(),
            )

        rec = ditto.Recorder(
            str(args.get("task") or ""),
            str(Path(folder).expanduser()) if folder else "",
            out_dir=out_dir,
            snap=snap,
            log=log_step,
            # Paused ("stop looking at my screen") is paused for Ditto too.
            excluded=lambda app, title: brain.screen.paused or bool(brain.screen.is_excluded(_window(app, title))),
        )
        rec.start()
        brain.ditto_recorder = rec
        brain.ditto_job = await brain.jobs.track(
            "Ditto", watching_task(rec.rec.task), role="watching"
        )

        def look_away() -> None:
            """Stop on the pill, and Stop everything. Live, 29 December: both said it had
            stopped, and it went on writing down every step."""
            rec.drop()
            if getattr(brain, "ditto_recorder", None) is rec:
                brain.ditto_recorder = None

        brain.jobs.stops_with(brain.ditto_job, look_away)
        await brain.jobs._status(brain.ditto_job, "watching you do one")
        # Not a "watch_me:" note: those go back to the model for another round, and the reply
        # that started this already told them to go ahead.
        return "Watching now. They do one item the normal way and say 'done'."
    if action == "cancel":
        if rec is None:
            return "watch_me: nothing is being watched."
        rec.drop()
        brain.ditto_recorder = None
        if chip := getattr(brain, "ditto_job", None):
            brain.jobs.control(chip.id, "stop")
        return Worked("watch_me: stopped watching, nothing will be repeated. Say so in a few words.")
    if action == "undo":
        logs = sorted((out_dir / "undo").glob("ditto-*.json"))
        if not logs:
            return "watch_me: there's nothing of mine to undo."
        n = await asyncio.to_thread(ditto.undo_files, logs[-1])
        logs[-1].unlink(missing_ok=True)
        return Worked(f"watch_me: put {n} files back the way they were. Say so in a few words.")
    if action == "stop":
        if rec is None:
            return "watch_me: I wasn't watching. Offer to watch them do it once (action start)."
        recording = await rec.stop()
        brain.ditto_recorder = None
        if chip := getattr(brain, "ditto_job", None):
            await brain.jobs.settle(chip, ok=True, summary=f"Saw {len(recording.steps)} steps.")
        raw = args.get("items")
        items = [str(i) for i in raw] if isinstance(raw, list) else None
        job = await brain.jobs.start(
            "ditto",
            f"Repeat: {recording.task or 'what you showed me'}",
            params={"recording": str(out_dir / f"{recording.id}.json"), "items": items},
        )
        return (
            f"Started {job.id}: saw {len(recording.steps)} steps; {job.agent_name} is working out "
            "the rest in the background. Say one short line; the plan comes on a card first."
        )
    return f"watch_me: unknown action {action!r}."


def watching_task(task: str) -> str:
    """The tray chip's text, and what the model sees under "Teammates' jobs" next turn."""
    return f"Watching: {(task or 'your task')[:40]}\non 'done': watch_me stop"


def _window(app: str, title: str) -> Any:
    from pyxi.screen import WindowInfo

    return WindowInfo(title, app)


ROUTE_NOTE = {
    "files": "Renames and moves the files right here (you can undo it).",
    "convert": "Pixel converts each file in the background; the originals stay.",
    "sheet": "Ledger edits the spreadsheet (a copy is saved beside it).",
    "web": "Scout does each one in a background browser; anything that submits or pays asks you.",
    "mouse": "This one needs your mouse and keyboard: don't touch them while it runs. Move the "
    "mouse or press Esc to stop.",
}


async def after_repeat(brain: Brain, job: Job) -> str:
    """Ditto's plan on a card, then done the quietest way. Returns what happened."""
    from pyxi.agents import ditto

    data = job.data if isinstance(job.data, dict) else {}
    if job.status != "done" or not data.get("plan"):
        return "no plan"
    plan = ditto.Plan(**data["plan"])
    where = str(data.get("folder") or "").strip()
    # A plan that can't be carried out gets no card (ditto.run refuses these too; a plan can
    # also come from a hand-off). With no folder, the files were looked for, and renamed, in
    # Pyxi's own working folder.
    problem = ""
    if plan.route in ("files", "convert", "sheet") and not where:
        problem = "I don't know which folder those files are in. Tell me and show me once more."
    elif plan.route in ("web", "mouse") and not plan.steps:
        problem = "I couldn't work out the steps to repeat. Show me once more, a little slower?"
    elif plan.route == "convert":
        from pyxi.agents.pixel import OPERATIONS

        if plan.operation not in OPERATIONS:
            problem = "That's a conversion Pixel can't do yet."
    if problem:
        await brain._notify(
            job.id, ok=False, title="I couldn't repeat that", body=problem, say=True
        )
        return "bad plan"
    folder = Path(where)
    preview = "\n".join(
        f"{it['item']}  ->  {it['to']}" if it.get("to") else it["item"] for it in plan.items[:6]
    )
    more = f"\n... and {len(plan.items) - 6} more" if len(plan.items) > 6 else ""
    # What one go can't take is said before they agree, not left for them to find.
    now, left = len(plan.items), int(data.get("left") or 0)
    if plan.route == "mouse" and now > ditto.MAX_MOUSE_ITEMS:
        left, now = left + now - ditto.MAX_MOUSE_ITEMS, ditto.MAX_MOUSE_ITEMS
    if left:
        more += f"\n\nThis does {now} now. The other {left} are left: ask me again for those."
    ok = await brain.hub.request(
        "confirm",
        timeout=1800,
        job_id=job.id,
        agent=job.agent_name,
        action=f"Do the next {now} the same way?" if left else f"Do the other {now} the same way?",
        reason=f"{plan.summary}\n{ROUTE_NOTE[plan.route]}\n\n{preview}{more}",
    )
    if not ok:
        return "declined"
    items = [it["item"] for it in plan.items]
    if plan.route == "files":
        moves = ditto.check_files(plan, folder)
        undo_dir = brain.settings.data_dir / "watch" / "undo"
        done, undo_log = await asyncio.to_thread(ditto.do_files, moves, undo_dir)
        if done:
            brain.audit.add(
                "moved",
                f"Renamed or moved {done} files in {folder.name}",
                agent=job.agent_name,
                detail=str(folder),
                undo={"type": "ditto", "log": str(undo_log)},
            )
        skipped = len(plan.items) - done
        # What happened, not the plan again ("Rename the four remaining invoices..." reads as
        # if it were still to do).
        renamed = sum(1 for s, d in moves if s.parent == d.parent)
        moved = len(moves) - renamed
        verb = (
            "Renamed and moved" if renamed and moved else "Moved" if moved else "Renamed"
        )
        body = f"{verb} {done} file{'s' if done != 1 else ''} in {folder.name}. " if done else ""
        if skipped:
            body += f"{skipped} skipped (a name clash or a missing file). "
        if done:
            body += "Say 'undo that' to put them back."
        # Said as well as shown: this is the result they were waiting for, and it used to be
        # a ten second notice while "Ditto's done." had been said before the card (audit).
        await brain._notify(
            job.id,
            ok=done > 0,
            title=f"Done {done} more" if done else "Nothing was changed",
            body=body.strip(),
            changes=[f"{s.name} -> {d.relative_to(folder)}" for s, d in moves[:6]],
            say=True,
        )
        return f"files:{done}"
    if plan.route == "convert":
        files = [str(folder / i) for i in items if (folder / i).is_file()]
        await brain.jobs.start(
            "pixel",
            f"{plan.operation.replace('_', ' ')}: {len(files)} files",
            files=files,
            params={"operation": plan.operation, "options": {}},
        )
        return "convert"
    if plan.route == "sheet":
        target = [
            str(folder / i) for i in items if (folder / i).suffix.lower() in (".xlsx", ".xlsm")
        ]
        # Every sheet they were shown on the card, one after another (only the first was done).
        each = [{"files": [t]} for t in target] or [{"files": []}]
        brain._spawn(in_turn(brain, "ledger", [(plan.sheet_task or plan.summary, kw) for kw in each], 1))
        return "sheet"
    steps = "\n".join(f"{n + 1}. {s}" for n, s in enumerate(plan.steps))
    if plan.route == "web":
        tasks = [
            f"Repeat what the user did once, for this item: {item}\n"
            f"Steps:\n{steps.replace('{item}', item)}"
            for item in items
        ]
        brain._spawn(scouts_in_turn(brain, tasks, plan.url or None))
        return f"web:{len(items)}"
    # mouse: the last resort, one run of the hands for a few items at a time
    batch = items[: ditto.MAX_MOUSE_ITEMS]
    task = (
        f"Do this for each of these {len(batch)} items, one after another: {', '.join(batch)}. "
        f"For each one: {steps}"
    )
    brain._spawn(brain._drive(task, None))
    return f"mouse:{len(batch)}"


async def scouts_in_turn(brain: Brain, tasks: list[str], url: str | None) -> int:
    """Ditto's web route: Scout does the items a few at a time, not all at once (sixty items
    were sixty browsers started together)."""
    from pyxi.agents import ditto

    return await in_turn(brain, "scout", [(t, {"start_url": url}) for t in tasks], ditto.SCOUTS_AT_ONCE)


async def in_turn(brain: Brain, agent: str, tasks: list[tuple[str, dict[str, Any]]], at_once: int) -> int:
    """One teammate's jobs, so many at a time. "Stop everything" ends the ones still waiting
    too, and so does stopping one of them. Returns how many were started."""
    gate = asyncio.Semaphore(at_once)
    state = {"started": 0, "stopped": False}

    async def one(task: str, kw: dict[str, Any]) -> None:
        async with gate:
            if state["stopped"]:
                return
            job = await brain.jobs.start(agent, task, **kw)
            state["started"] += 1
            done = await brain.jobs.wait(job.id)
            if done.status == "stopped":  # they stopped it: the rest don't start
                state["stopped"] = True

    await asyncio.gather(*(one(t, kw) for t, kw in tasks))
    return state["started"]


# ---------------------------------------------------------------------------------- Trace
async def _find(brain: Brain, args: dict[str, Any]) -> str:
    from pyxi import files_access

    query = str(args.get("query") or "").strip()
    if not query:
        return "find_again: what are they looking for? Ask for a word or two from it."
    _share_google(brain)
    brain.jobs.spatial = brain.spatial  # the Memory Palace's screen history
    access = files_access.load(brain.settings.data_dir)
    job = await brain.jobs.start(
        "trace",
        f"Finding: {query[:60]}",
        params={"query": query, "when": str(args.get("when") or "")},
    )
    files = (
        "" if access.enabled else " (Their files aren't searched: file search is off in Settings.)"
    )
    return (
        f"Started {job.id}: {job.agent_name} is looking through their screen history, files and "
        f"mail. Say one short line ('Looking.'); the answer comes as a notification.{files}"
    )
