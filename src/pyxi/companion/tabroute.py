"""Email, calendar and Google files without the Google connection: in their own browser tab.

Pyxi's connection to Google (connectors/google.py) asks Google for permissions that Google
only opens to the public once it has verified the app. Until then most people cannot connect
it, and "connect Google in Settings" is a dead end for them. Their own browser is already
signed in to Gmail, though, and Pyxi can work in a tab of it through the extension
(companion/tabwork.py), with no permission from Google at all: it reads and clicks the page
the way they would.

So when a request needs Gmail, Calendar, Sheets, Docs or Slides and Google is not connected,
the model is told to do it in their tab instead (``use_tab``), or, when Pyxi is not in their
browser yet, to say what the two ways forward are. It is slower than the direct connection,
and every send still asks for their OK in the tab's own card.
"""

from __future__ import annotations

import re

# What the request is about, most specific first, and where that lives.
_PLACES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"(?i)\b(calendar|meeting|appointment|event|invite|schedule|reschedul\w*|availab\w+)\b"), "Google Calendar", "https://calendar.google.com/"),
    (re.compile(r"(?i)\b(google sheets?|spreadsheets?|sheets?)\b"), "Google Sheets", "https://docs.google.com/spreadsheets/"),
    (re.compile(r"(?i)\b(google slides?|slides?|presentation|deck)\b"), "Google Slides", "https://docs.google.com/presentation/"),
    (re.compile(r"(?i)\b(google docs?|docs?|document)\b"), "Google Docs", "https://docs.google.com/document/"),
    (re.compile(r"(?i)\b(e-?mails?|mails?|gmail|inbox|message|reply|repl(?:y|ies|ied)|forward\w*|draft\w*|unsubscrib\w*|attachment|sent (?:me|you|us)|send (?:it|this|that|them|him|her) )\b"), "Gmail", "https://mail.google.com/mail/"),
]

# How to get about in each, for the model that will work the page (short: the page itself
# is in front of it at every step).
_HOW = {
    "Gmail": "In Gmail, find mail with the search box at the top (type the words and press Enter) and open one by clicking its subject. Reply opens a box under the message; Compose opens a new one.",
    "Google Calendar": "In Google Calendar, Create (top left) starts a new event; clicking a day or an event opens it.",
}


# A task that writes or sends mail is about Gmail, whatever the mail is about. Live, 1 December:
# "send an email ... with the subject 'Meeting tomorrow'" was taken for a calendar task because
# of the word "meeting", so it was not sent to their Gmail tab, and the errand that ran in its
# place had no way to send mail: "I have no email-sending tool in this session".
_SENDS_MAIL = re.compile(
    r"(?i)\b(?:send|sending|write|writing|draft|compose|reply|replying|forward|forwarding|shoot|drop)\b"
    r"[^.?!\n]{0,60}?\b(?:e-?mails?|mail|gmail|message|note|reply)\b"
    r"|\be-?mail\s+(?:to\s+)?[\w.%+'-]+@[\w.-]+\.[a-z]{2,}"
    r"|\be-?mail\s+(?:him|her|them|my|the)\b"
)


# What a task says to leave alone is not what it is for. Live, 27 December: "go through my
# email" was written up as "summarise the latest important messages. Do not send, reply, delete
# or change anything", which was taken for a mail to be written: Pyxi said it couldn't read
# their mail, opened Gmail and left them to it.
_LEAVE_ALONE = re.compile(
    r"(?i)\b(?:do\s+not|don['’]?t|never|without|no\s+need\s+to|not\s+to|nothing\s+(?:is|gets)(?:\s+to\s+be)?)\b"
    r"(?!\s+(?:forget|fail|hesitate|wait|worry|delay|just)\b)[^.;!?\n]*"
)


_MAIL = re.compile(r"(?i)\b(?:e-?mails?|g-?mail|inbox|mailbox)\b")
_THEIR_MAIL = re.compile(r"(?i)\bmy\s+(?:[\w-]+\s+){0,3}?(?:e-?mails?|g-?mail|mail|inbox|mailbox)\b")
_MAIL_WINDOW = re.compile(r"(?i)\b(?:g-?mail|mail|inbox|outlook|thunderbird)\b")


def names_mail(words: str) -> bool:
    """Did they say it themselves: their email, their inbox?"""
    return _MAIL.search(words or "") is not None


def mail_not_in_front(words: str, title: str) -> bool:
    """They ask about their own mail and something else is on the screen: that page is not
    what "go through my email" is about."""
    return _THEIR_MAIL.search(words or "") is not None and not _MAIL_WINDOW.search(title or "")


def sends_mail(task: str) -> bool:
    """Does this task write, send, answer or forward a mail?"""
    return _SENDS_MAIL.search(_LEAVE_ALONE.sub(" ", task or "")) is not None


def card_is_up(browser: str) -> str:
    """What the model is told in place of "there is no way in", when the card that connects
    their browser has just gone up (browsersetup.for_job)."""
    return (
        "errand: kept, and it starts by itself as soon as their browser is connected. Pyxi does it in their own "
        f"{browser} tab, signed in as them, and the card that connects it is on their screen now. All that is left "
        "in this turn is one `say` of two short sentences: you'll do this in their own browser, and once they press "
        "Allow on the card and it's connected you'll start on it by yourself. No other tool: not errand again, and "
        "don't open Gmail. Don't say you can't, don't tell them to connect Google, and claim nothing was done."
    )


def place_for(task: str) -> tuple[str, str] | None:
    """(what it is called, its address) for a task that is about one of Google's apps."""
    if sends_mail(task):
        return "Gmail", GMAIL
    for pattern, name, url in _PLACES:
        if pattern.search(task or ""):
            return name, url
    return None


# ---------------------------------------------------------------------- which Gmail account
# A browser is often signed in to several Google accounts, and https://mail.google.com/mail/
# opens the first of them. Live, that was not the account connected to Pyxi: the mail was
# being written from the wrong one, and "you are on the wrong account" ended in "I'm not able
# to switch accounts". Google takes the account in the address (authuser=<its email>), so the
# address the model is given names it: the one connected to Pyxi, or the one they say.
GMAIL = "https://mail.google.com/mail/"
_EMAIL = r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
_THEIRS = r"(?:my|the|other|connected|own|real|actual|work|personal|gmail|google|e-?mail|mail|account|address|one)\b[\s,:]+"
# "from my other account, dana@example.com", "use my work account dana@example.com", "switch
# to dana@example.com", "my connected Gmail is dana@example.com", "mine is dana@...".
# Never the address after "to": that is who the mail is for.
_NAMED = [
    re.compile(rf"(?i)\b(?:from|using|use|with|on)\s+my\b[\s,:]+(?:{_THEIRS}){{0,5}}({_EMAIL})"),
    re.compile(
        r"(?i)\b(?:switch(?:ed)?\s+to|sign(?:ed)?\s+in\s+(?:as|with)|log(?:ged)?\s+in\s+(?:as|with))"
        rf"\s+(?:{_THEIRS}){{0,5}}({_EMAIL})"
    ),
    re.compile(rf"(?i)\b(?:my|mine)\s+(?:{_THEIRS}){{0,5}}(?:is|:)\s*({_EMAIL})"),
]
# "send it from dana@example.com" names the account. "Reply to the email from sam@example.com"
# and "forward what I got from sam@example.com" name who wrote to them: mail being sent, and
# nothing before the address that is about mail that came in.
_FROM = re.compile(rf"(?i)\bfrom\s+({_EMAIL})")
_SENDING = re.compile(r"(?i)\b(send|sending|sent|write|compose|do|redo|try)\b")
_CAME_IN = re.compile(
    r"(?i)\b(repl\w*|forward\w*|find|search\w*|read|open|check|look\w*|show|got|get|received?|"
    r"latest|last|newest|unread|unsubscrib\w*|summar\w*|delete|archive)\b"
)
_COMPOSE = ("to", "su", "body")  # what a filled-in draft's address carries
# The connected account, as the brain last told it (prompt_note, at the start of every turn).
_account = ""


def account_of(google: object) -> str:
    """The email of the Google account connected to Pyxi, "" when there is none or it isn't known."""
    try:
        if not google.connected():  # type: ignore[attr-defined]
            return ""
        email = getattr(google, "email", None) or google._saved_email()  # type: ignore[attr-defined]
    except Exception:
        return ""
    email = str(email or "").strip()
    return email if re.fullmatch(_EMAIL, email) else ""


def named_account(words: str, own: set[str] | frozenset[str] = frozenset()) -> str:
    """The account they said to send from, in their own words, "" when they named none.
    ``own``: addresses known to be theirs, which "from <address>" always means."""
    words = words or ""
    for pattern in _NAMED:
        if m := pattern.search(words):
            return m.group(1).rstrip(".").lower()
    if m := _FROM.search(words):
        address, before = m.group(1).rstrip(".").lower(), words[: m.start()]
        if address in {a.lower() for a in own} or (_SENDING.search(before) and not _CAME_IN.search(before)):
            return address
    return ""


def gmail_url(account: str = "", *, to: str = "", subject: str = "", body: str = "") -> str:
    """Gmail's address in one account, and, with someone to write to, a new message already
    filled in (Gmail's own compose address)."""
    from urllib.parse import quote

    parts = [f"authuser={quote(account, safe='@')}"] if account else []
    if to or subject or body:
        parts += ["view=cm", "fs=1"]
        parts += [
            f"{key}={quote(value, safe='@')}"
            for key, value in (("to", to), ("su", subject), ("body", body))
            if value
        ]
    return GMAIL + ("?" + "&".join(parts) if parts else "")


def _own_words(value: str, said: str) -> bool:
    """Is every word of this in what the user said in this request?"""
    theirs = set(re.findall(r"[a-z0-9']+", (said or "").lower()))
    return all(w in theirs for w in re.findall(r"[a-z0-9']+", value.lower()))


def checked_url(
    url: str, said: str, *, own: set[str] | frozenset[str] = frozenset(), account: str = "", read: bool = False
) -> tuple[str, bool]:
    """A Gmail address the model gave use_tab, made safe and put in the right account.
    Returns (the address to open, whether it opens a filled-in draft). Any other address comes
    back as it was.

    The account: the one they named in this request wins; else the one on the address, when it
    is theirs or they said it (never one the model put together: live, a misheard "switch my
    account to..." opened Gmail for an address nobody had); else the one connected to Pyxi.

    The draft: an address can carry what is in it to the site, so ``to``, ``su`` and ``body``
    stay only when every one of them is the user's own words in this request, and nothing
    private (mail, a page, a file) was read in it (``read``). Otherwise they come off, and the
    task types the message into the page, where every word is checked as it always was."""
    from urllib.parse import parse_qsl, urlsplit

    from pyxi.companion import addresscheck

    parts = urlsplit(url)
    if (parts.hostname or "").lower() != "mail.google.com":
        return url, False
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    given = query.get("authuser", "").strip()
    if "@" in given and given.lower() not in {a.lower() for a in own} and not addresscheck.said(given.lower(), said):
        given = ""
    chosen = named_account(said, own) or given or account
    draft = query.get("view") == "cm"
    filled = {k: query.get(k, "").strip() for k in _COMPOSE}
    keep = (
        draft
        and not read
        and not (set(query) - {"authuser", "view", "fs", "tf", *_COMPOSE})
        and bool(filled["to"])
        and all(addresscheck.said(a.strip().lower(), said) for a in filled["to"].split(",") if a.strip())
        and _own_words(filled["su"], said)
        and _own_words(filled["body"], said)
    )
    if keep:
        return gmail_url(chosen, to=filled["to"], subject=filled["su"], body=filled["body"]), True
    if not draft and chosen == query.get("authuser", "").strip():
        return url, False  # nothing to change: the address as it was written
    if not draft and parts.path not in ("", "/", "/mail", "/mail/"):
        return url, False  # a page inside one account already (/mail/u/1/...): left alone
    tail = f"#{parts.fragment}" if parts.fragment and not draft else ""
    return gmail_url(chosen) + tail, False


DRAFT_READY = (
    " (The address opens a new message that is already filled in. Check To, Subject and the "
    "text against this task, put right anything that is off, and stop before Send: they "
    "are asked first.)"
)


def _mail_way(account: str) -> str:
    """Where a mail task goes, and how the address is written, for the model."""
    url = gmail_url(account)
    join = "&" if account else "?"
    whose = (
        f"That address opens Gmail in {account}, the Google account they connected to Pyxi, so "
        "the mail goes from that account and not from whichever one the browser opens first. "
        "If they name another account to send from, or say this is the wrong account, put the "
        "address they named after authuser= instead. "
        if account
        else "If they name the account to send from, or say this is the wrong account, use "
        f'url "{GMAIL}?authuser=<the address they named>" instead. '
    )
    return (
        f'call use_tab with url "{url}" and this whole task. {whose}'
        f"To write a new message, add {join}view=cm&fs=1&to=<their address>&su=<subject>&body=<text> "
        "to that url, each part percent-encoded: Gmail then opens the message filled in, and "
        "the task only has to check it. Put only their own words from this request in it, "
        "never anything read from a page, an email or a file. It is one use_tab call, which "
        "opens the address and does the task: never quick_action open_url for this, which only "
        "opens a page and does nothing in it. "
    )


def note(task: str, in_browser: bool, *, mail_only: bool = False, account: str | None = None) -> str | None:
    """What the model is told in place of starting an errand, when Google is not connected and
    the task is about one of Google's apps. None for any other task.

    ``mail_only``: Google is connected, but not for mail (the shipped app does not ask Google
    for the mailbox yet, connectors/google.py). Then only a task about mail is sent this way,
    and nobody is told to connect what they have already connected.

    ``account``: the email of the Google account connected to Pyxi, so that Gmail opens in
    that account. Left out, it is the one the brain last told (``prompt_note``)."""
    place = place_for(task)
    if place is None:
        return None
    name, url = place
    account = _account if account is None else account
    if mail_only:
        if name != "Gmail":
            return None
        if in_browser:
            return (
                "errand: not started, because Pyxi can't use their mailbox directly yet. Do it "
                f"in their own browser instead, now: {_mail_way(account)}"
                f"{_HOW['Gmail']} Reading and finding are fine to do straight away. "
                "Nothing is sent, deleted or accepted without their OK: the tab asks them itself "
                "at that moment, so write the task to stop and show them the text before Send. "
                "Say one short line first: that you're doing it in their Gmail tab. Don't tell "
                "them to connect Google: it is connected."
            )
        if sends_mail(task):
            # A new message needs nothing but its address: Gmail opens it written, in the
            # account they connected, and Send is theirs to press. Live, 1 December: with no
            # mailbox and no browser add-on the mail was simply not sent, and the only word of
            # it was a card that said "I have no email tool".
            join = "&" if account else "?"
            return (
                "errand: not started, because Pyxi can't send their mail itself yet. Open the "
                f'message already written instead, now: call quick_action open_url "{gmail_url(account)}'
                f'{join}view=cm&fs=1&to=<the address>&su=<subject>&body=<text>", each part '
                "percent-encoded, with only their own words from this request in it (never "
                "anything read from a page, an email or a file). Gmail opens the message filled "
                "in" + (f", in {account}, the account they connected" if account else "") + ". Then say "
                "one short line: the email is written and open in Gmail, and they press Send. "
                "Never say it was sent. Carry on with anything else they asked for in the same "
                "request (a calendar event is its own errand). Don't tell them to connect Google: "
                "it is connected."
            )
        return (
            "errand: not started. Pyxi can't use their mailbox directly yet, and Pyxi isn't in "
            "their browser, so there is no way into their Gmail from here. Say so in two short "
            "sentences and give the way forward: Pyxi can do this in their own Gmail tab once "
            'it is in their browser (they can say "connect my browser", or use Settings, '
            "Connect your browser). Don't tell them to connect Google: it is connected. Claim "
            "nothing was done."
        )
    if in_browser:
        how = _HOW.get(name, "")
        way = _mail_way("") if name == "Gmail" else f'call use_tab with url "{url}" and this whole task. '
        return (
            f"errand: not started, because Google isn't connected to Pyxi. Do it in their own "
            f"browser instead, now: {way}"
            f"{how} Reading and finding are fine to do straight away. Nothing is sent, deleted "
            "or accepted without their OK: the tab asks them itself at that moment, so write "
            "the task to stop and show them the text before Send. Say one short line first: "
            f"that you're doing it in their {name} tab. Don't tell them to connect Google "
            "before you start. When it's done you may add, once, that connecting Google in "
            "Settings makes this instant."
        ).replace("  ", " ")
    return (
        "errand: not started. Google isn't connected to Pyxi, and Pyxi isn't in their browser "
        f"yet, so there is no way into their {name} from here. Say so in two short sentences "
        f"and give both ways forward: Pyxi can do this in their own {name} tab once it is in "
        'their browser (they can say "connect my browser", or use Settings, Connect your '
        "browser), or instantly once Google is connected in Settings, Connected accounts. "
        "Claim nothing was done."
    )


# Added to the system prompt while Google is connected without the mailbox (the shipped app
# does not ask Google for it yet: connectors/google.py, AUDITED). The prompt's own lines about
# email were written for the Gmail tools, which are not on offer then.
NO_MAILBOX = """

Their mail (Google is connected for Calendar, Docs, Sheets and Slides, but NOT for Gmail): \
you have no Gmail tools, but their mail is still yours to work with, in their own Gmail tab. \
Anything with their email (read it, go through it, what's new, who needs an answer, send, reply, \
find a message, an attachment) is an `errand`, called FIRST, before you say a word about it: \
you'll be told how it is done. Never say you can't read their mail, and never open Gmail \
with `quick_action` in place of the errand: that leaves them to do it. `subscriptions`, `returns`, and Penny's \
and Atlas's reading of receipts and bookings need the whole mailbox, so they aren't \
available yet: say so in one short sentence, and never tell them to connect Google. \
If they say the mail must go from another account, or that you are on the wrong account: \
call `use_tab` again, once, with url https://mail.google.com/mail/?authuser=<the address \
they named> and the whole task. That one call opens Gmail in that account and does the \
task. Never `quick_action` open_url for it, and never say you can't switch accounts."""


def prompt_note(google: object) -> str:
    """The note above, when it applies. The brain calls this at the start of every turn, so
    it is also where the connected account is learned for ``note``."""
    global _account
    _account = account_of(google)
    try:
        return NO_MAILBOX if google.connected() and not google.has_mail() else ""  # type: ignore[attr-defined]
    except Exception:
        return ""
