"""Google: Gmail, Calendar, Docs and Sheets with one sign-in.

Setup (once): create a free Google Cloud project, enable the Gmail, Calendar, Docs, Sheets and
Drive APIs,
make an OAuth client of type "Desktop app", and save its JSON as ``.pyxi/google_client.json``
(or set ``GOOGLE_CLIENT_ID`` and ``GOOGLE_CLIENT_SECRET``). Then ``pyxi connect google`` (or the
Connect button in Settings) opens Google's sign-in in your browser. Pyxi never sees your
password; Google hands back a token that stays in ``.pyxi/connectors/google.json``.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import html
import json
import logging
import mimetypes
import os
import re
import sys
import threading
import uuid
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from pyxi import privacy, secretstore
from pyxi.connectors import Connector, Outgoing, Result, Status, Tool, tool
from pyxi.timecontext import zone

EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _clock(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


log = logging.getLogger(__name__)

# Google ends a sign-in after a while (a week, for an app still in testing). Said the same
# way everywhere; the card beside it carries the button (brain.google_expired_card).
GOOGLE_EXPIRED = (
    "Your Google sign-in has run out. Press Sign in to Google, pick your account, then ask "
    "me once more. The same button is in Settings under Connected accounts."
)


_SIGN_IN = threading.Lock()  # one sign-in at a time (the closing page is swapped in meanwhile)


class GoogleExpired(RuntimeError):
    """Google turned the saved sign-in down: only signing in again mends it."""


class OfficeInGoogle(RuntimeError):
    """An Excel, Word or PowerPoint file that is open in Google's own editor. Google's Sheets,
    Docs and Slides doors open only its own kind of file, so they refuse this one ("This
    operation is not supported for this document"), whoever owns it."""


# Said when Ledger is asked to change one. Live, 1 December: "Ledger couldn't finish that.
# Google said 400", and nothing about why or what to do.
OFFICE_IN_GOOGLE = (
    "That's an Excel, Word or PowerPoint file open in Google's editor, and Google only lets "
    "Pyxi change its own kind of file. In the editor choose File, then Save as Google Sheets "
    "(or Docs, or Slides), and ask again on the copy it opens."
)
_OFFICE_REFUSAL = re.compile(r"(?i)not supported for this document|must not be an Office file")

# What everyone is asked for. None of these is one of Google's "restricted" permissions, so
# Google's ordinary review is all the app needs to offer them to the public.
SCOPES = [
    # Events on calendars they own, no more: Pyxi reads and adds events on their primary
    # calendar only. The narrowest scope that does both (Google's verification asks for least
    # privilege); calendar.events reached every calendar they can see, shared ones too.
    "https://www.googleapis.com/auth/calendar.events.owned",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/drive.file",
    # Ledger edits Google Sheets.
    "https://www.googleapis.com/auth/spreadsheets",
    # Ledger edits Google Slides decks the user already has (ones Pyxi makes need only drive.file).
    "https://www.googleapis.com/auth/presentations",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]
# Google's "restricted" permissions: reading and sending mail, and finding any Drive file by its
# name ("my sales sheet"). Google opens these to the public only after a yearly security audit of
# the app, so the client the installer ships does not ask for them yet. A developer's own Google
# client still does, and someone who granted them before keeps them (has_mail, has_names).
# Until then mail is worked in their own browser tab (companion/tabroute.py).
MAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
NAMES_SCOPE = "https://www.googleapis.com/auth/drive.metadata.readonly"
AUDITED = [MAIL_SCOPE, NAMES_SCOPE]
# Said when Google is connected but the mailbox is not within reach.
NO_MAIL = (
    "Pyxi can't read a whole mailbox yet: that part of Google access comes later. Open the "
    "email in your browser and I can work with it there."
)
NOT_CONNECTED = "Gmail isn't connected. Connect Google in Settings and ask again."
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL = "https://www.googleapis.com/calendar/v3/calendars/primary"
DOCS = "https://docs.googleapis.com/v1/documents"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE = "https://www.googleapis.com/drive/v3/files"
SLIDES = "https://slides.googleapis.com/v1/presentations"
# A wider permission someone granted before a narrower one replaced it: it still covers what
# the narrow one does, so they aren't asked to connect again for it.
COVERED_BY = {
    "https://www.googleapis.com/auth/calendar.events.owned": {
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/calendar",
    },
}
SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
SLIDES_SCOPE = "https://www.googleapis.com/auth/presentations"
DOCS_SCOPE = "https://www.googleapis.com/auth/documents"


REVOKE = "https://oauth2.googleapis.com/revoke"


def _revoke(token: str) -> None:
    """Withdraw a Google token (a refresh token takes its access tokens with it)."""
    try:
        import httpx

        r = httpx.post(REVOKE, data={"token": token}, timeout=10)
        log.info("google: access withdrawn at Google (%s)", r.status_code)
    except Exception as exc:
        log.info("google: couldn't reach Google to withdraw access: %s", type(exc).__name__)


# A Google API that is switched off in the Google Cloud project behind the Google client the
# installer ships. Someone using Pyxi cannot turn it on: it is ours to mend.
GOOGLE_OUR_SIDE = "That's a problem on our side with Google, not something you did. Try again later."
GOOGLE_NOT_OURS = "Google only lets Pyxi rename files it made itself."


def google_error(status: int, body: str, *, own_client: bool = False) -> str:
    """Google's refusal in words someone can act on. An API switched off in the Google Cloud
    project (Sheets was added after the first setup guide): with their own Google client
    (``own_client``, a developer) it says which one and where to turn it on, instead of
    'Google said 403: {'. On the client Pyxi ships nobody but us can do that, so they are
    told it is on our side, and which API and where goes to the log only."""
    try:
        err = json.loads(body).get("error") or {}
    except (ValueError, AttributeError):
        err = {}
    message = str(err.get("message") or body).strip()
    reasons = {str(d.get("reason")) for d in err.get("details") or [] if isinstance(d, dict)}
    if "SERVICE_DISABLED" in reasons or "has not been used in project" in message:
        api = re.search(r"^(.+? API) has not been used", message)
        service = re.search(r"\b([a-z]+\.googleapis\.com)\b", message)
        project = re.search(r"project (\d+)", message)
        name = api.group(1) if api else "A Google API Pyxi needs"
        link = (
            f"https://console.cloud.google.com/apis/library/{service.group(1)}"
            + (f"?project={project.group(1)}" if project else "")
            if service
            else "https://console.cloud.google.com/apis/library"
        )
        if not own_client:
            log.error("the %s is switched off in Pyxi's Google Cloud project: %s", name, link)
            return GOOGLE_OUR_SIDE
        return (
            f"The {name} is switched off in Pyxi's Google Cloud project. Turn it on at {link} "
            "(press Enable), wait a minute, then ask again."
        )
    return f"Google said {status}: {message[:200]}"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


MONTHS = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
]  # fmt: skip
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
NUMBERS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "few": 3}


def date_range(phrase: str, now: datetime) -> tuple[datetime, datetime] | None:
    """Everyday time words ("last week", "this month", "yesterday", "in October", "the past 3
    days") as a start and end in the user's own time zone, so Gmail gets exact bounds instead of
    the model guessing dates. None when the phrase isn't one of these."""
    p = re.sub(r"[^a-z0-9 ]", " ", phrase.lower()).strip()
    if p.startswith("since "):  # "since October": from then until now
        span = date_range(p[6:], now)
        return (
            (span[0], now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
            if span
            else None
        )
    p = re.sub(r"\b(the|in|on|during|from|of|over)\b", " ", p)
    p = re.sub(r"\s+", " ", p).strip()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())  # this Monday
    month = day.replace(day=1)
    end = day + timedelta(days=1)  # through the end of today

    def month_start(year: int, m: int) -> datetime:
        return day.replace(year=year + (m - 1) // 12, month=(m - 1) % 12 + 1, day=1)

    if p == "today":
        return day, end
    if p == "yesterday":
        return day - timedelta(days=1), day
    if p in ("this week", "week"):
        return week, end
    if p == "last week":
        return week - timedelta(days=7), week
    if p in ("this month", "month"):
        return month, end
    if p == "last month":
        return month_start(day.year, day.month - 1), month
    if p in ("this year", "year"):
        return day.replace(month=1, day=1), end
    if p == "last year":
        start = day.replace(year=day.year - 1, month=1, day=1)
        return start, start.replace(year=day.year)
    if p in ("recent", "recently", "lately"):
        return day - timedelta(days=30), end
    m = re.fullmatch(r"(?:last|past|previous) (\d+|[a-z]+)? ?(day|week|month)s?", p)
    if m:
        n = int(m.group(1)) if (m.group(1) or "").isdigit() else NUMBERS.get(m.group(1) or "a")
        if n:
            days = {"day": 1, "week": 7, "month": 30}[m.group(2)] * n
            return day - timedelta(days=days - 1 if m.group(2) == "day" else days), end
    m = re.fullmatch(r"(?:last )?(" + "|".join(WEEKDAYS) + ")", p)
    if m:  # the most recent such day ("Monday" on a Monday means today)
        back = (day.weekday() - WEEKDAYS.index(m.group(1))) % 7
        if p.startswith("last ") and back == 0:
            back = 7
        start = day - timedelta(days=back)
        return start, start + timedelta(days=1)
    m = re.fullmatch(r"(?:last )?(" + "|".join(MONTHS) + r")(?: (\d{4}))?", p)
    if m:  # the most recent such month, or that month of the year they said
        n = MONTHS.index(m.group(1)) + 1
        year = int(m.group(2)) if m.group(2) else (day.year if n <= day.month else day.year - 1)
        start = month_start(year, n)
        return start, min(month_start(year, n + 1), end)
    return None


def _term(field: str, value: str) -> str:
    value = value.strip().strip('"')
    return f'{field}:"{value}"' if " " in value else f"{field}:{value}"


def build_query(args: dict[str, Any], now: datetime) -> tuple[str, str]:
    """A Gmail query from plain fields, plus a note on anything it couldn't use. A raw ``query``
    still works and is kept as is; the fields are added to it."""
    parts = [str(args.get("query") or "").strip()]
    note = ""
    for field in ("from", "to"):
        for who in re.split(r"\s*(?:,|\bor\b)\s*", str(args.get(field) or "")):
            if who.strip():
                parts.append(_term(field, who))
    if args.get("sent"):
        parts.append("in:sent")
    if args.get("unread"):
        parts.append("is:unread")
    if args.get("has_attachment") or args.get("filename"):
        parts.append("has:attachment")
    if args.get("filename"):
        name = str(args["filename"]).strip().lstrip("*.")
        parts.append(_term("filename", name))
    if args.get("words"):
        parts.append(str(args["words"]).strip())
    when = str(args.get("when") or "").strip()
    after, before = str(args.get("after") or "").strip(), str(args.get("before") or "").strip()
    span = date_range(when, now) if when else None
    if when and span is None:
        note = f" (I couldn't read the time {when!r}, so I searched all dates)"
    if span:
        parts += [f"after:{int(span[0].timestamp())}", f"before:{int(span[1].timestamp())}"]
    for field, value in (("after", after), ("before", before)):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            parts.append(f"{field}:{value.replace('-', '/')}")
    return " ".join(p for p in parts if p), note


NOREPLY = re.compile(r"no[-_.]?reply|do[-_.]?not[-_.]?reply|notifications?@|mailer-daemon", re.I)
FILLER = {
    "my",
    "the",
    "a",
    "an",
    "to",
    "from",
    "email",
    "mail",
    "reply",
    "back",
    "at",
    "our",
    "me",
    "friend",
    "buddy",
    "pal",
    "mate",
    "colleague",
    "coworker",
    "mr",
    "mrs",
    "ms",
    "dr",
    "miss",
    "his",
    "her",
    "their",
    "that",
    "guy",
}


ROLES = {
    w: q
    for words, q in (
        (
            ("professor", "prof", "lecturer", "instructor"),
            "{professor prof dr lecturer instructor}",
        ),
        (("teacher", "tutor"), "{teacher tutor class}"),
        (("boss", "manager", "supervisor"), "{manager boss supervisor}"),
        (("advisor", "adviser"), "{advisor adviser}"),
        (("landlord", "landlady", "property"), "{landlord rent lease tenancy}"),
        (("doctor", "gp", "dentist", "clinic"), "{doctor dr clinic appointment dental}"),
        (("coach",), "{coach practice}"),
        (("mom", "mum", "mother"), "{mom mum mother}"),
        (("dad", "father"), "{dad father}"),
        (("recruiter", "hr"), "{recruiter interview application}"),
    )
    for w in words
}


def _matches(word: str, name: str, address: str) -> bool:
    """ "sam" matches Sam Rahman and sam.r@uni.edu, not Samantha's colleague "Osama"."""
    if "@" in word:
        return word == address.lower()
    parts = re.findall(r"[a-z0-9]+", f"{name} {address.split('@')[0]}".lower())
    return any(p.startswith(word) for p in parts)


def _when(meta: dict[str, Any], headers: dict[str, str]) -> datetime | None:
    if meta.get("internalDate"):
        return datetime.fromtimestamp(int(meta["internalDate"]) / 1000).astimezone()
    try:
        when = parsedate_to_datetime(headers.get("date", ""))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _person(address: str, p: dict[str, Any]) -> str:
    bits = []
    if p["wrote"]:
        bits.append(f"you wrote to them {p['wrote']}x")
    if p["heard"]:
        bits.append(f"they wrote {p['heard']}x")
    if p["last"]:
        bits.append(f"last {p['last']:%d %b %Y}")
    if NOREPLY.search(address):
        bits.append("a no-reply address")
    return f"- {_who(p['name'], address)}: {', '.join(bits)}"


def _first_line(body: str) -> str:
    """A one-line gist when the model didn't give one: the first real sentence of the email."""
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    lines = [
        ln
        for ln in lines
        if not re.fullmatch(r"(hi|hey|hello|dear)([ ,][^.?]{0,40})?[,!]?", ln, re.I)
    ]
    text = " ".join(lines) or body
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return (m.group(1) if m else text)[:160]


def _who(name: str, address: str) -> str:
    """How the approval card and summaries show someone: "Sam Rahman (sam@example.com)"."""
    name = name.strip().strip('"')
    return f"{name} ({address})" if name and name.lower() != address.lower() else address


def _safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name[:120] or "attachment"


def event_time(when: datetime, tz_name: str | None) -> dict[str, str]:
    """A start or end time Google Calendar accepts. With the calendar's own IANA zone
    ("America/Vancouver") it's local time plus that zone. Without it, the exact offset goes in the
    time itself: Windows' zone names ("Pacific Standard Time") aren't valid Google time zones, and
    sending one fails with "Invalid time zone definition"."""
    if tz_name and _is_iana(tz_name):
        return {
            "dateTime": when.replace(tzinfo=None).isoformat(timespec="seconds"),
            "timeZone": tz_name,
        }
    return {"dateTime": when.isoformat(timespec="seconds")}


def _is_iana(name: str) -> bool:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return "/" in name or name == "UTC"


# The installed app's private Python lives in resources/python; the build puts Pyxi's own Google
# OAuth client (a "Desktop app" client, which Google doesn't treat as secret) beside it.
BUNDLED_CLIENT = "google_client.json"


def bundled_client() -> Path | None:
    path = Path(sys.prefix) / BUNDLED_CLIENT
    return path if path.is_file() else None


def shipped_client_paths() -> list[Path]:
    """Where the client the installer ships can be: inside the installed Python, or, run from
    the repository (the dev app), where the build takes it from. Signing in to Pyxi uses it
    when the server names it, even when a developer's own client connects the Google apps."""
    found = [p for p in (bundled_client(),) if p is not None]
    repo = Path(__file__).resolve().parents[3] / "desktop" / "build-secrets" / BUNDLED_CLIENT
    if repo.is_file() and repo not in found:
        found.append(repo)
    return found


# Links in an email. Both run in time proportional to the email: the old text pattern
# ("([^\n]{0,60}?)\s*(https?://...)") backtracked on long runs of spaces, and one newsletter
# froze Penny's receipt check for minutes.
_HTML_LINK = re.compile(r"""<a\b[^>]{0,2000}?href=["']([^"']{1,2000})["'][^>]{0,2000}>(.{0,500}?)</a>""", re.S | re.I)
_URL = re.compile(r"""https?://[^\s<>"')]+""")


def _tidy_text(text: str, limit: int = 60_000) -> str:
    """An email's text for Pyxi's own checks: runs of spaces squeezed to one, at most three
    blank lines in a row, and a sane length. Every pattern that reads mail then runs fast."""
    text = re.sub(r"[ \t ​‌͏]{2,}", " ", text[: limit * 4])
    text = re.sub(r"\n[ \t]*(?:\n[ \t]*){3,}", "\n\n\n", text)
    return text[:limit]


def _text_links(text: str) -> list[tuple[str, str]]:
    """(the words just before it on its line, the link) for each link in plain text."""
    out = []
    for m in _URL.finditer(text[:400_000]):
        before = text[max(0, m.start() - 60) : m.start()].rsplit("\n", 1)[-1]
        out.append((before.strip(" :-\t"), m.group(0)))
    return out


FROM_MAIL: set[str] = set()  # attachments saved since Pyxi started: a fixed one can go back to its sender


class GoogleConnector(Connector):
    id = "google"
    name = "Google (Gmail, Calendar, Docs, Sheets)"

    def shown_name(self) -> str:
        """What Settings calls it: Gmail is named only where the mailbox is within reach, or
        will be once they sign in (a developer's own Google client)."""
        if self.name != GoogleConnector.name:
            return self.name
        mail = self.has_mail() or (not self.connected() and (self.own_client() or self._let_in()))
        return self.name if mail else "Google (Calendar, Docs, Sheets, Slides)"

    def __init__(self, store: Path, downloads: Path) -> None:
        self.token_path = store / "google.json"
        self.client_path = store.parent / "google_client.json"
        self.downloads = downloads
        self._creds = None
        self.email: str | None = None
        self.expired = False  # Google refused the saved sign-in this session
        self._tz: str | None = None
        self._names: dict[str, str] = {}  # address -> display name, from mail seen this session
        # Has the founder let this Pyxi account have Gmail? Set by the brain (account.py);
        # a connector on its own (a test, the command line) has no account to ask.
        self.mail_allowed: Any = lambda: False

    # ------------------------------------------------------------------ auth
    def client_config(self) -> dict[str, Any] | None:
        """Their own client (.pyxi/google_client.json or GOOGLE_CLIENT_ID/SECRET) wins; otherwise
        the one the installer ships for beta testers (desktop/build-secrets at build time), so a
        tester only presses Connect."""
        if self.client_path.exists():
            return json.loads(self.client_path.read_text(encoding="utf-8"))
        cid, secret = os.environ.get("GOOGLE_CLIENT_ID"), os.environ.get("GOOGLE_CLIENT_SECRET")
        if cid and secret:
            return {
                "installed": {
                    "client_id": cid,
                    "client_secret": secret,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": ["http://localhost"],
                }
            }
        shipped = bundled_client()
        if shipped is not None:
            return json.loads(shipped.read_text(encoding="utf-8"))
        return None

    def own_client(self) -> bool:
        """Is the Google client their own (a file in the data folder, or the two values in the
        environment)? That is a developer, who can open the Google Cloud console. Otherwise
        it is the one the installer ships, which only we can change."""
        path = getattr(self, "client_path", None)
        return bool(path and path.exists()) or bool(
            os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET")
        )

    def _saved(self) -> dict[str, Any] | None:
        """The saved token (encrypted with DPAPI; an old plain file migrates on first read).
        None when there's none, or it was unreadable: then they simply connect again."""
        return secretstore.read_json(self.token_path)

    def connected(self) -> bool:
        return self.token_path.exists() and self._saved() is not None

    def status(self) -> Status:
        if self.connected():
            detail = self._saved_email() or "Connected"
            if self.expired:
                return Status(
                    self.id, self.shown_name(), True, detail + ". The sign-in has run out", needs="Sign in again"
                )
            if label := self.needs_ok():
                apps = label.removeprefix("Allow ")
                where = apps if apps.startswith("Gmail") else f"Google {apps}"
                detail += f". Press {label} so Pyxi can work in your {where} too"
                return Status(self.id, self.shown_name(), True, detail, needs=label)
            return Status(self.id, self.shown_name(), True, detail)
        setup = [
            "Open console.cloud.google.com and create a project (free).",
            "Enable the Gmail, Google Calendar, Google Docs, Google Sheets and Google Drive APIs.",
            "OAuth consent screen: External, add yourself as a test user.",
            "Credentials > Create OAuth client > Desktop app > Download JSON.",
            "Save it as pyxi/.pyxi/google_client.json, then press Connect.",
        ]
        detail = (
            "Ready to sign in"
            if self.client_config()
            else "Needs a Google OAuth client (5 minutes, free)"
        )
        return Status(self.id, self.shown_name(), False, detail, setup)

    def _saved_email(self) -> str | None:
        return (self._saved() or {}).get("pyxi_email")

    def granted_scopes(self) -> set[str]:
        scopes = (self._saved() or {}).get("scopes") or []
        return set(scopes.split() if isinstance(scopes, str) else scopes)

    def needs_ok(self, kind: str = "") -> str:
        """The button that gets the missing Google permissions ("Allow Docs and Slides"), or
        "" when nothing is missing. With ``kind`` (doc, sheet or deck): only if that app's
        permission is the one missing."""
        missing = self.missing_scopes()
        apps = [
            name
            for scope, name, what in (
                (MAIL_SCOPE, "Gmail", "mail"),  # let in after they had already connected
                (DOCS_SCOPE, "Docs", "doc"),
                (SHEETS_SCOPE, "Sheets", "sheet"),
                (SLIDES_SCOPE, "Slides", "deck"),
            )
            if scope in missing and kind in ("", what)
        ]
        if kind and not apps:
            return ""
        if not missing:
            return ""
        if not apps:
            return "Allow Sheets"  # some other permission: the same button asks for all of them
        return "Allow " + (apps[0] if len(apps) == 1 else ", ".join(apps[:-1]) + " and " + apps[-1])

    def missing_scopes(self) -> list[str]:
        """Scopes added since they connected (Sheets came later). Connect again to grant them."""
        granted = self.granted_scopes()
        if not granted:
            return []  # an old token that didn't record its scopes: let Google decide
        return [
            s
            for s in self.wanted_scopes()
            if s not in granted and s != "openid" and not (COVERED_BY.get(s, set()) & granted)
        ]

    def wanted_scopes(self) -> list[str]:
        """What a sign-in asks Google for: the audited permissions too, on a developer's own
        Google client, or for a Pyxi account the founder has let have them (see AUDITED).
        PYXI_GOOGLE_REVIEW=1 asks for exactly the scopes under Google's review, so the consent
        screen recorded for the review shows what the shipped app asks for."""
        if os.environ.get("PYXI_GOOGLE_REVIEW") == "1":
            return list(SCOPES)
        return [*AUDITED, *SCOPES] if self.own_client() or self._let_in() else list(SCOPES)

    def _let_in(self) -> bool:
        try:
            return bool(getattr(self, "mail_allowed", lambda: False)())
        except Exception:
            return False

    def _has(self, scope: str) -> bool:
        if not self.connected():
            return False
        granted = self.granted_scopes()
        return not granted or scope in granted  # an old token that recorded none had them all

    def has_mail(self) -> bool:
        """Can Pyxi read and send their Gmail itself (not through a browser tab)?"""
        return self._has(MAIL_SCOPE)

    def has_names(self) -> bool:
        """Can Pyxi find any of their Drive files by name, not only the ones it made?"""
        return self._has(NAMES_SCOPE)

    def mail_gap(self) -> str:
        """Why the mailbox can't be read, in words for them ("" when it can)."""
        if self.has_mail():
            return ""
        return NO_MAIL if self.connected() else NOT_CONNECTED

    def sign_in(self) -> str:
        """Run Google's sign-in in the browser (blocking; call in a thread)."""
        from google_auth_oauthlib.flow import InstalledAppFlow

        config = self.client_config()
        if config is None:
            raise RuntimeError("No Google OAuth client yet: save it as .pyxi/google_client.json.")
        flow = InstalledAppFlow.from_client_config(config, self.wanted_scopes())
        # The library ends the sign-in on a line of plain text; Pyxi's own page goes there
        # instead (connectors/signin_page.py). If a later version of the library has no such
        # part to swap, its plain line is what shows: the sign-in itself is untouched.
        import google_auth_oauthlib.flow as oauth_flow

        from pyxi.connectors.signin_page import ClosingPage

        theirs = getattr(oauth_flow, "_RedirectWSGIApp", None)
        with _SIGN_IN:
            if theirs is not None:
                oauth_flow._RedirectWSGIApp = ClosingPage
            try:
                creds = flow.run_local_server(
                    port=0,
                    open_browser=True,
                    prompt="consent",
                    success_message="Pyxi is connected to Google. You can close this tab.",
                )
            finally:
                if theirs is not None:
                    oauth_flow._RedirectWSGIApp = theirs
        email = None
        try:
            r = httpx.get(
                "https://openidconnect.googleapis.com/v1/userinfo",
                headers={"Authorization": f"Bearer {creds.token}"},
                timeout=15,
            )
            email = r.json().get("email")
        except Exception:
            pass
        data = json.loads(creds.to_json())
        data["pyxi_email"] = email
        # What Google really granted: on its consent page each permission can be unticked, and
        # the requested list would pretend Sheets is allowed until the first Sheets job fails.
        granted = getattr(creds, "granted_scopes", None)
        if granted:
            data["scopes"] = sorted(granted.split() if isinstance(granted, str) else granted)
        secretstore.write_json(self.token_path, data)
        self._creds = None
        self.expired = False
        if SHEETS_SCOPE in self.missing_scopes():
            raise RuntimeError(
                "Google didn't give the Sheets permission. Press Allow Sheets and tick the "
                "Google Sheets box when Google asks"
            )
        return email or "your Google account"

    def disconnect(self) -> None:
        """Forget the sign-in here, and ask Google to withdraw Pyxi's access too, so the
        permission leaves their Google account's list of connected apps. That call is best
        effort and off this thread: offline, the token on this PC is gone all the same."""
        saved = self._saved() or {}
        token = str(saved.get("refresh_token") or saved.get("token") or "")
        self.token_path.unlink(missing_ok=True)
        self._creds = None
        self.expired = False
        if token:
            import threading

            threading.Thread(target=_revoke, args=(token,), daemon=True).start()

    async def _token(self) -> str:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        if self._creds is None:
            # The scopes they actually granted: asking a refresh for new ones (Sheets, added
            # later) would fail and take Gmail down with it until they reconnect.
            saved = self._saved()
            if saved is None:
                raise RuntimeError("Google isn't connected (or its sign-in expired): press Connect.")
            self._creds = Credentials.from_authorized_user_info(
                saved, sorted(self.granted_scopes()) or SCOPES
            )
        if not self._creds.valid:
            try:
                await asyncio.to_thread(self._creds.refresh, Request())
            except Exception as exc:
                if "invalid_grant" in str(exc):
                    self.expired = True
                    raise GoogleExpired(GOOGLE_EXPIRED) from exc
                raise
            self.expired = False
            data = json.loads(self._creds.to_json())
            data["pyxi_email"] = self._saved_email()
            secretstore.write_json(self.token_path, data)
        return self._creds.token

    def _client(self) -> httpx.AsyncClient:
        """One HTTP client for every Google call, kept open. A new client per call reloaded the
        certificate store each time (about 0.25 s of CPU on the event loop), so 25 'parallel'
        Gmail reads took 6.6 s, one after another."""
        loop = asyncio.get_running_loop()
        client = getattr(self, "_http", None)
        if client is None or client.is_closed or getattr(self, "_http_loop", None) is not loop:
            client = httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_connections=30))
            self._http, self._http_loop = client, loop
        return client

    async def _api(self, method: str, url: str, **kw: Any) -> Any:
        headers = {"Authorization": f"Bearer {await self._token()}"}
        r = await self._client().request(method, url, headers=headers, **kw)
        if r.status_code == 400 and _OFFICE_REFUSAL.search(r.text or ""):
            raise OfficeInGoogle(OFFICE_IN_GOOGLE)
        if r.status_code >= 400:
            raise RuntimeError(google_error(r.status_code, r.text, own_client=self.own_client()))
        privacy.google_data_read()
        return r.json() if r.content else {}

    async def drive_download(self, file_id: str) -> bytes:
        """A Drive file's own bytes (an .xlsx kept in Drive). Pyxi's Drive permission is
        drive.file: Google gives it the files Pyxi made or was handed, and answers 403 or 404
        for every other, which raises here like any refusal."""
        headers = {"Authorization": f"Bearer {await self._token()}"}
        r = await self._client().request(
            "GET", f"{DRIVE}/{file_id}", headers=headers, params={"alt": "media"}, follow_redirects=True
        )
        if r.status_code >= 400:
            raise RuntimeError(google_error(r.status_code, r.text, own_client=self.own_client()))
        privacy.google_data_read()
        return r.content

    async def docx_to_doc(self, path: Path | str, title: str) -> str:
        """A Word file uploaded to Drive as a new Google Doc (Google converts it, keeping its
        headings, lists and bold). Returns the Doc's link. drive.file covers it: the Doc is
        one Pyxi made."""
        import json as _json

        data = Path(path).read_bytes()
        boundary = "pyxi" + uuid.uuid4().hex
        meta = _json.dumps({"name": title, "mimeType": "application/vnd.google-apps.document"})
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n"
        ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
        headers = {
            "Authorization": f"Bearer {await self._token()}",
            "Content-Type": f"multipart/related; boundary={boundary}",
        }
        r = await self._client().request(
            "POST",
            "https://www.googleapis.com/upload/drive/v3/files",
            params={"uploadType": "multipart", "fields": "id"},
            headers=headers,
            content=body,
        )
        if r.status_code >= 400:
            raise RuntimeError(google_error(r.status_code, r.text, own_client=self.own_client()))
        return f"https://docs.google.com/document/d/{r.json()['id']}/edit"

    async def picture_for_docs(self, png: bytes, name: str) -> tuple[str, str, str]:
        """A picture Google Docs can place: uploaded to their Drive as Pyxi's own file and
        opened to anyone with the link, because Docs only places pictures it can fetch openly.
        Returns (file id, permission id, address). Call ``picture_done`` the moment it is
        placed: the document keeps its own copy, and the link stops working. drive.file covers
        all of it: the file is one Pyxi made."""
        import json as _json

        boundary = "pyxi" + uuid.uuid4().hex
        meta = _json.dumps({"name": name, "mimeType": "image/png"})
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: image/png\r\n\r\n"
        ).encode() + png + f"\r\n--{boundary}--\r\n".encode()
        headers = {
            "Authorization": f"Bearer {await self._token()}",
            "Content-Type": f"multipart/related; boundary={boundary}",
        }
        r = await self._client().request(
            "POST",
            "https://www.googleapis.com/upload/drive/v3/files",
            params={"uploadType": "multipart", "fields": "id"},
            headers=headers,
            content=body,
        )
        if r.status_code >= 400:
            raise RuntimeError(google_error(r.status_code, r.text, own_client=self.own_client()))
        file_id = r.json()["id"]
        try:
            perm = await self._api(
                "POST", f"{DRIVE}/{file_id}/permissions", json={"role": "reader", "type": "anyone"}
            )
        except Exception:
            await self.picture_done(file_id, "")
            raise
        return file_id, str(perm.get("id") or ""), f"https://drive.google.com/uc?export=view&id={file_id}"

    async def picture_done(self, file_id: str, permission_id: str) -> None:
        """The picture is in the document: its link is closed and the file goes to the Drive
        bin (never deleted outright; the bin empties itself after 30 days)."""
        if permission_id:
            with contextlib.suppress(Exception):
                await self._api("DELETE", f"{DRIVE}/{file_id}/permissions/{permission_id}")
        with contextlib.suppress(Exception):
            await self._api("PATCH", f"{DRIVE}/{file_id}", json={"trashed": True})

    # ------------------------------------------------------------------ gmail
    async def _now(self) -> datetime:
        return datetime.now(zone(await self.time_zone()))

    async def _list(self, q: str, n: int) -> list[str]:
        """The newest ``n`` messages that match, page after page (Gmail gives at most 500 at
        a time). The list's ``cut`` says Gmail had more than ``n``: a scan that stopped there
        says how far back it read instead of passing for the whole mailbox."""
        from pyxi.mailwatch import Fetched

        ids = Fetched()
        token = None
        while len(ids) < n:
            params: dict[str, Any] = {"q": q, "maxResults": min(n - len(ids), 500)}
            if token:
                params["pageToken"] = token
            try:
                listing = await self._api("GET", f"{GMAIL}/messages", params=params)
            except Exception:
                if not ids:
                    raise  # nothing was listed at all: the scan fails, as it always did
                break  # a later page failed: go on with the pages read, as a list cut short
            page = [m["id"] for m in listing.get("messages", [])]
            ids += page
            token = listing.get("nextPageToken")
            if not token or not page:
                break
        del ids[n:]
        ids.cut = bool(token)
        return ids

    async def gmail_search(self, args: dict[str, Any]) -> Result:
        """Search with plain fields (from, when, has_attachment...) or raw Gmail syntax. When
        nothing matches, it loosens the search step by step (the extra words, then the dates)
        and says so, rather than coming back empty for "the letter Nabiha sent last week"."""
        n = min(int(args.get("max", 6) or 6), 10)
        now = await self._now()
        q, note = build_query(args, now)
        if not q:
            return "gmail_search: say what to look for (from, words, when...)."
        ids = await self._list(q, n)
        looser = dict(args)
        for drop, why in (("words", "without the extra words"), ("when", "from any date")):
            if ids or not looser.get(drop) or not (set(looser) - {drop, "max"}):
                continue
            looser.pop(drop)
            if drop == "when":
                looser.pop("after", None), looser.pop("before", None)
            wider, _ = build_query(looser, now)
            if wider and wider != q:
                ids = await self._list(wider, n)
                if ids:
                    note += f" (nothing matched {q!r} exactly; these are {why}: {wider!r})"
        if not ids:
            # An address said aloud after a name is often one address heard in pieces (live:
            # "tareknoorxyz@example.com" written down as "Tarek Noor xyz@example.com", searched as
            # xyz@example.com, and nothing found).
            spoken = (
                " If they said that address aloud, the words just before it may be part of it "
                "(\"Tarek Noor xyz@example.com\" may be tareknoorxyz@example.com): try it joined "
                "up, or find the person by name with gmail_people."
                if EMAIL.search(q)
                else ""
            )
            return f"gmail_search: nothing matched {q!r}{note}.{spoken}"
        metas = await asyncio.gather(
            *(self._api("GET", f"{GMAIL}/messages/{i}", params={"format": "full"}) for i in ids)
        )
        return f"Emails (newest first){note}:\n" + "\n".join(self._summary(m) for m in metas)

    def _remember(self, *headers: str) -> None:
        for name, addr in getaddresses([h for h in headers if h]):
            if name and addr and "@" in addr:
                self._names.setdefault(addr.lower(), name.strip().strip('"'))

    async def gmail_people(self, args: dict[str, Any]) -> Result:
        """Who "Sam" or "my professor" is, from the people they really write to and hear from.
        Sent mail counts most (someone you write to is who you mean), recent mail breaks ties."""
        asked = str(args.get("name", "")).strip()
        words = [w for w in re.findall(r"[\w.'@+-]+", asked.lower()) if w not in FILLER]
        if not words:
            return "gmail_people: who are you looking for?"
        role = next((ROLES[w] for w in words if w in ROLES), None)
        named = role is None
        me = {(self.email or self._saved_email() or "").lower()} - {""}
        if named:  # a name or an address: match the headers
            probe = " ".join(words)
            queries = [(f"in:sent {_term('to', probe)}", True), (_term("from", probe), False)]
        else:  # a role ("my professor", "the landlord"): those words in the mail itself
            queries = [(f"in:sent {role}", True), (role, False)]
        found = await asyncio.gather(*(self._list(q, 15) for q, _ in queries))
        seen: dict[str, bool] = {}
        for (_, sent), ids in zip(queries, found, strict=True):
            for i in ids:
                seen[i] = seen.get(i, False) or sent
        metas = await asyncio.gather(
            *(
                self._api(
                    "GET",
                    f"{GMAIL}/messages/{i}",
                    params={"format": "metadata", "metadataHeaders": ["From", "To", "Cc", "Date"]},
                )
                for i in seen
            )
        )
        people: dict[str, dict[str, Any]] = {}
        for meta in metas:
            h = self._headers(meta)
            self._remember(h.get("from", ""), h.get("to", ""), h.get("cc", ""))
            when = _when(meta, h)
            outgoing = seen.get(meta.get("id", ""), False) or (
                parseaddr(h.get("from", ""))[1].lower() in me
            )
            field = ("to", "cc") if outgoing else ("from",)
            for name, addr in getaddresses([h.get(f, "") for f in field]):
                addr = addr.lower()
                if "@" not in addr or addr in me:
                    continue
                if named and not all(_matches(w, name, addr) for w in words):
                    continue
                p = people.setdefault(addr, {"name": "", "wrote": 0, "heard": 0, "last": None})
                p["name"] = p["name"] or name.strip().strip('"')
                p["wrote" if outgoing else "heard"] += 1
                if when and (p["last"] is None or when > p["last"]):
                    p["last"] = when
        if not people:
            # Nobody by that name. It may have been misheard ("AreknoorXYZ" for tareknoorxyz):
            # the people they write to whose name or address is nearly it are offered back,
            # to be confirmed, never used as they are.
            near = await self._near_people(words, me) if named else []
            if near:
                return (
                    f"gmail_people: no one called exactly {asked!r} in their mail, and the name "
                    "may have been misheard. The nearest people they write to:\n"
                    + "\n".join(f"- {_who(name, addr)}" for addr, name in near)
                    + "\nAsk the user in one short question whether they mean the first one "
                    "(say the name and the address). Don't use any of these until they say yes."
                )
            return (
                f"gmail_people: no one like {asked!r} in their recent mail. Ask the user for "
                "the address (one short question)."
            )

        def score(item: tuple[str, dict[str, Any]]) -> float:
            addr, p = item
            return (3 * p["wrote"] + p["heard"]) * (0.2 if NOREPLY.search(addr) else 1)

        ranked = sorted(people.items(), key=score, reverse=True)
        lines = [_person(a, p) for a, p in ranked[:5]]
        top = score(ranked[0])
        rest = score(ranked[1]) if len(ranked) > 1 else 0.0
        # A clear match: the only one, or someone they write to far more than anyone else.
        clear = len(ranked) == 1 or (ranked[0][1]["wrote"] > 0 and top >= 3 * max(rest, 1))
        if clear:
            addr, p = ranked[0]
            return (
                f"Clear match for {asked!r}: {_who(p['name'], addr)}. Use this address.\n"
                + "\n".join(lines)
            )
        return (
            f"Several people could be {asked!r}. Ask the user which one, in one short question "
            "naming the top two or three:\n" + "\n".join(lines)
        )

    async def _near_people(self, words: list[str], me: set[str]) -> list[tuple[str, str]]:
        """People they have written to lately whose name or address is nearly what was said:
        (address, name), nearest first, three at most."""
        import difflib

        said = re.sub(r"[^a-z0-9]", "", " ".join(w.split("@")[0] for w in words))
        if len(said) < 4:
            return []
        try:
            ids = await self._list("in:sent", 40)
            metas = await asyncio.gather(
                *(
                    self._api(
                        "GET",
                        f"{GMAIL}/messages/{i}",
                        params={"format": "metadata", "metadataHeaders": ["To", "Cc"]},
                    )
                    for i in ids
                )
            )
        except Exception:  # a look that fails: the plain "ask for the address" stands
            return []
        scored: dict[str, tuple[float, str]] = {}
        for meta in metas:
            h = self._headers(meta)
            for name, addr in getaddresses([h.get("to", ""), h.get("cc", "")]):
                addr = addr.lower()
                if "@" not in addr or addr in me or NOREPLY.search(addr):
                    continue
                forms = [re.sub(r"[^a-z0-9]", "", addr.split("@")[0]), re.sub(r"[^a-z0-9]", "", name.lower())]
                best = max(difflib.SequenceMatcher(None, said, f).ratio() for f in forms if f)
                if best >= 0.72 and best > scored.get(addr, (0.0, ""))[0]:
                    scored[addr] = (best, name.strip().strip('"'))
        ranked = sorted(scored.items(), key=lambda item: item[1][0], reverse=True)
        return [(addr, name) for addr, (_, name) in ranked[:3]]

    def _headers(self, msg: dict[str, Any]) -> dict[str, str]:
        return {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}

    def _attachments(self, part: dict[str, Any], out: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if part.get("filename") and part.get("body", {}).get("attachmentId"):
            out.append(
                {
                    "filename": part["filename"],
                    "id": part["body"]["attachmentId"],
                    "size": part["body"].get("size", 0),
                    "mime": part.get("mimeType"),
                }
            )
        for p in part.get("parts", []) or []:
            self._attachments(p, out)
        return out

    def _sent(self, msg: dict[str, Any], h: dict[str, str]) -> str:
        """When a mail was sent, in their own time zone and in words, so the model never has
        to convert an offset itself. Live: a mail's header said "+0000" and Pyxi told them
        5:35, then 6:35, for a mail that came at neither."""
        when = _when(msg, h)
        if when is None:
            return h.get("date", "")
        when = when.astimezone(zone(self._tz or None))
        return f"{when:%a %d %b %Y}, {_clock(when)} (their own time)"

    def _summary(self, msg: dict[str, Any]) -> str:
        h = self._headers(msg)
        self._remember(h.get("from", ""), h.get("to", ""))
        atts = self._attachments(msg.get("payload", {}), [])
        files = f" | attachments: {', '.join(a['filename'] for a in atts)}" if atts else ""
        return f"- id={msg['id']} from {h.get('from', '?')} | {h.get('subject', '(no subject)')} | {self._sent(msg, h)}{files}\n  {msg.get('snippet', '')[:160]}"

    def _body(self, part: dict[str, Any]) -> str:
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            return _unb64url(data).decode("utf-8", "replace")
        texts = [self._body(p) for p in part.get("parts", []) or []]
        plain = next((t for t in texts if t.strip()), "")
        if plain:
            return plain
        if data and mime == "text/html":
            return _strip_html(_unb64url(data).decode("utf-8", "replace"))
        return ""

    def _html(self, part: dict[str, Any]) -> str:
        data = part.get("body", {}).get("data")
        if data and part.get("mimeType") == "text/html":
            return _unb64url(data).decode("utf-8", "replace")
        return "".join(self._html(p) for p in part.get("parts", []) or [])

    async def gmail_fetch(self, query: str, n: int = 40) -> list[dict[str, Any]]:
        """Whole emails for Pyxi's own background checks (receipts, orders): sender, subject,
        date, plain text and every link with its words. Fetched 25 at a time, so a big scan
        stays under Gmail's rate limit. The list's ``cut`` is True when Gmail had more
        matching mail than ``n`` (see ``pyxi.mailwatch.read_back_to``).

        A mail that can't be fetched (one "busy" answer among 300) is left out and counted
        in the list's ``failed`` (``pyxi.mailwatch.not_read`` says it in the result); the
        scan fails only when not one mail could be read. One failure used to lose them all."""
        from pyxi.mailwatch import Fetched

        ids = await self._list(query, min(n, 500))
        got: list[Any] = []
        for i in range(0, len(ids), 25):  # 25 at a time: well inside Gmail's per-second quota
            got += await asyncio.gather(
                *(
                    self._api("GET", f"{GMAIL}/messages/{m}", params={"format": "full"})
                    for m in ids[i : i + 25]
                ),
                return_exceptions=True,
            )
        errors = [m for m in got if isinstance(m, BaseException)]
        msgs: list[dict[str, Any]] = [m for m in got if not isinstance(m, BaseException)]
        if errors and not msgs:
            raise errors[0]
        out = Fetched()
        out.cut = bool(getattr(ids, "cut", False))
        out.failed = len(errors)
        for msg in msgs:
            h = self._headers(msg)
            payload = msg.get("payload", {})
            raw = self._html(payload)
            links = [
                (_strip_html(text).strip(), html.unescape(url))
                for url, text in _HTML_LINK.findall(raw[:400_000])
            ]
            text = self._body(payload)
            links += _text_links(text)
            out.append(
                {
                    "id": msg.get("id", ""),
                    "from": h.get("from", ""),
                    "subject": h.get("subject", ""),
                    "date": _when(msg, h),
                    "text": _tidy_text(text or _strip_html(raw)),
                    "links": links,
                    "unread": "UNREAD" in (msg.get("labelIds") or []),
                }
            )
        return out

    async def gmail_read(self, args: dict[str, Any]) -> Result:
        msg = await self._api("GET", f"{GMAIL}/messages/{args['id']}", params={"format": "full"})
        h = self._headers(msg)
        self._remember(h.get("from", ""), h.get("to", ""), h.get("cc", ""))
        atts = self._attachments(msg.get("payload", {}), [])
        body = re.sub(r"\n{3,}", "\n\n", self._body(msg.get("payload", {}))).strip()[:5000]
        files = "\n".join(f"- {a['filename']} ({a['size'] // 1024} KB)" for a in atts) or "none"
        return (
            f"Email id={msg['id']} thread={msg.get('threadId')}\nFrom: {h.get('from')}\nTo: {h.get('to')}\n"
            f"Subject: {h.get('subject')}\nDate: {self._sent(msg, h)}\nAttachments:\n{files}\n\n{body}"
        )

    async def gmail_download(self, args: dict[str, Any]) -> Result:
        msg = await self._api("GET", f"{GMAIL}/messages/{args['id']}", params={"format": "full"})
        atts = self._attachments(msg.get("payload", {}), [])
        want = str(args.get("filename") or "").lower()
        chosen = [a for a in atts if not want or want in a["filename"].lower()] or atts
        if not chosen:
            return "gmail_download: that email has no attachments."
        self.downloads.mkdir(parents=True, exist_ok=True)
        saved = []
        for a in chosen[:5]:
            data = await self._api("GET", f"{GMAIL}/messages/{args['id']}/attachments/{a['id']}")
            path = self.downloads / _safe_name(a["filename"])
            path.write_bytes(_unb64url(data["data"]))
            FROM_MAIL.add(str(path.resolve()).lower())
            saved.append(str(path))
        return "Saved to this PC:\n" + "\n".join(f"- {p}" for p in saved)

    async def gmail_send(self, args: dict[str, Any]) -> Result:
        """Prepare an email (new or a reply, optionally with files) and ask before sending. The
        approval card reads back exactly what Pyxi understood: who (name and address), the
        subject, and the gist in one line, then the email itself."""
        to = str(args.get("to", "")).strip()
        subject = str(args.get("subject", "")).strip()
        body = str(args.get("body", "")).strip()
        files = [Path(p) for p in args.get("attachments", []) or []]
        missing = [str(p) for p in files if not p.is_file()]
        if missing:
            return f"gmail_send: can't find {missing}."
        if not body:
            return "gmail_send: what should the email say?"
        thread_id = None
        replying = ""
        msg = EmailMessage()
        if args.get("reply_to_id"):
            orig = await self._api(
                "GET", f"{GMAIL}/messages/{args['reply_to_id']}", params={"format": "metadata"}
            )
            h = self._headers(orig)
            thread_id = orig.get("threadId")
            sender = h.get("reply-to") or h.get("from", "")
            self._remember(h.get("from", ""), sender)
            to = to or sender
            subject = subject or (
                "Re: " + re.sub(r"^(re:\s*)+", "", h.get("subject", ""), flags=re.I)
            )
            replying = f"\nReplying to: {h.get('subject') or '(no subject)'}" + (
                f" ({h['date'][:16].strip()})" if h.get("date") else ""
            )
            if h.get("message-id"):
                msg["In-Reply-To"] = h["message-id"]
                msg["References"] = (h.get("references", "") + " " + h["message-id"]).strip()
        people = [(n, a.strip()) for n, a in getaddresses([to]) if a.strip()]
        bad = [a for _, a in people if not EMAIL.fullmatch(a)]
        if not people:
            return "gmail_send: who should it go to? Find them with gmail_people first."
        if bad:
            return f"gmail_send: {bad} aren't email addresses. Find them with gmail_people first."
        if not subject:
            return "gmail_send: give it a short subject."
        names = [(n.strip().strip('"') or self._names.get(a.lower(), ""), a) for n, a in people]
        shown = ", ".join(_who(n, a) for n, a in names)
        msg["To"] = ", ".join(f'"{n}" <{a}>' if n else a for n, a in names)
        msg["Subject"] = subject
        msg.set_content(body)
        for p in files:
            ctype, _ = mimetypes.guess_type(p.name)
            maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
            msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
        raw = {"raw": _b64url(msg.as_bytes()), **({"threadId": thread_id} if thread_id else {})}

        async def send() -> str:
            # Sent only on approval; a declined email leaves nothing behind (no stray draft).
            await self._api("POST", f"{GMAIL}/messages/send", json=raw)
            return f'Sent to {shown}: "{subject}".'

        # Pyxi's own one-line summary; none means no Gist line (the body's first line is right
        # there below it, and said twice it reads like a mistake).
        gist = re.sub(r"\s+", " ", str(args.get("gist") or "")).strip()
        attached = f"\nAttached: {', '.join(f'{p.name} (from {p.parent})' for p in files)}" if files else ""
        # The card shows the whole email exactly as it's sent: every address, the subject, and
        # the full body (the card scrolls). The Gist line is Pyxi's own summary, not sent.
        return Outgoing(
            action=f"Send an email to {shown}",
            preview=f"To: {shown}\nSubject: {subject}"
            + (f"\nGist: {gist[:160]}" if gist else "")
            + f"{replying}{attached}\n\n{body}",
            run=send,
            recipients=[a for _, a in names],
            payload=body,
            channel="email",
        )

    # ------------------------------------------------------------------ calendar
    async def calendar_list(self, args: dict[str, Any]) -> Result:
        days = float(args.get("days", 7) or 7)
        now = datetime.now(zone(await self.time_zone()))
        params = {
            "timeMin": now.isoformat(),
            "timeMax": (now + timedelta(days=days)).isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": 15,
        }
        if args.get("query"):
            params["q"] = str(args["query"])
        events = (await self._api("GET", f"{CAL}/events", params=params)).get("items", [])
        if not events:
            return f"Calendar: nothing in the next {days:g} days."
        lines = []
        for e in events:
            start = e.get("start", {}).get("dateTime") or e.get("start", {}).get("date")
            who = ", ".join(a.get("email", "") for a in e.get("attendees", [])[:4])
            lines.append(
                f"- {start} {e.get('summary', '(untitled)')}"
                + (f" with {who}" if who else "")
                + (f" @ {e['location']}" if e.get("location") else "")
            )
        return "Upcoming:\n" + "\n".join(lines)

    async def today(self) -> list[dict[str, str]]:
        """What is left on their calendar today: [{"title", "time"}], the time as this PC
        writes it ("" for something that lasts all day)."""
        tz = zone(await self.time_zone())
        now = datetime.now(tz)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        params = {
            "timeMin": now.isoformat(),
            "timeMax": midnight.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": 20,
        }
        out: list[dict[str, str]] = []
        for e in (await self._api("GET", f"{CAL}/events", params=params)).get("items", []):
            when = ""
            if at := e.get("start", {}).get("dateTime"):
                local = datetime.fromisoformat(str(at).replace("Z", "+00:00")).astimezone(tz)
                when = f"{local.hour % 12 or 12}:{local.minute:02d} {'am' if local.hour < 12 else 'pm'}"
            out.append({"title": " ".join(str(e.get("summary") or "Something untitled").split())[:80], "time": when})
        return out

    async def time_zone(self) -> str | None:
        """The calendar's own time zone (what "3pm" means to the user)."""
        if self._tz is None:
            try:
                data = await self._api(
                    "GET", "https://www.googleapis.com/calendar/v3/users/me/settings/timezone"
                )
                self._tz = str(data.get("value") or "")
            except Exception as exc:
                from pyxi.localzone import local_zone

                if isinstance(exc, GoogleExpired):
                    # Said to the user when they ask for something of Google's; not a
                    # warning on every turn until they sign in again.
                    log.info("calendar time zone: the Google sign-in has run out")
                    return local_zone() or None
                if re.search(r"\b403\b|insufficient", str(exc)):
                    # The calendar settings scope isn't granted: that won't change this session,
                    # so use this PC's own zone from now on (and stop asking every turn).
                    self._tz = local_zone()
                    log.info("calendar time zone not allowed (%s); using this PC's: %s", exc, self._tz)
                else:
                    log.warning("couldn't read the calendar's time zone: %s", exc)
                    return local_zone() or None  # try Google again next time
        return self._tz or None

    async def calendar_add(self, args: dict[str, Any]) -> Result:
        """Add an event, checked before and read back after, so mistakes are caught."""
        tz_name = await self.time_zone()
        tz = zone(tz_name)
        now = datetime.now(tz)
        try:
            start = datetime.fromisoformat(str(args["start"]))
        except (KeyError, ValueError):
            return "calendar_add: start must be a local date and time like 2026-11-06T15:00."
        start = start.replace(tzinfo=tz) if start.tzinfo is None else start.astimezone(tz)
        if args.get("end"):
            try:
                end = datetime.fromisoformat(str(args["end"]))
            except ValueError:
                return "calendar_add: end must look like 2026-11-06T15:30."
            end = end.replace(tzinfo=tz) if end.tzinfo is None else end.astimezone(tz)
        else:
            end = start + timedelta(minutes=int(args.get("minutes", 30) or 30))
        if start < now - timedelta(minutes=5):
            return (
                f"calendar_add: {start:%a %d %b %Y %H:%M} is in the past (it's now {now:%a %d %b %Y %H:%M}). "
                "Check the date before trying again."
            )
        if end <= start:
            return "calendar_add: the end must be after the start."
        raw_guests = [str(g).strip() for g in args.get("attendees", []) or []]
        bad = [g for g in raw_guests if not EMAIL.fullmatch(g)]
        if bad:
            return f"calendar_add: {bad} aren't valid email addresses. Use the exact address the user gave."
        guests = sorted(set(raw_guests), key=raw_guests.index)
        meet = bool(args.get("meet", bool(guests)))
        event: dict[str, Any] = {
            "summary": str(args.get("title") or "Meeting"),
            "start": event_time(start, tz_name),
            "end": event_time(end, tz_name),
        }
        if args.get("location"):
            event["location"] = str(args["location"])
        if args.get("description"):
            event["description"] = str(args["description"])
        if guests:
            event["attendees"] = [{"email": g} for g in guests]
        if meet:
            event["conferenceData"] = {
                "createRequest": {
                    "requestId": uuid.uuid4().hex,
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            }
        when = f"{start:%A} {start.day} {start:%B %Y}, {_clock(start)} to {_clock(end)}"

        async def create() -> str:
            made = await self._api(
                "POST",
                f"{CAL}/events",
                params={
                    "sendUpdates": "all" if guests else "none",
                    "conferenceDataVersion": 1 if meet else 0,
                },
                json=event,
            )
            # Read it back from Google, so the summary reports what's really on the calendar.
            got = await self._api("GET", f"{CAL}/events/{made['id']}") if made.get("id") else made
            s0 = datetime.fromisoformat(got["start"]["dateTime"]).astimezone(tz)
            e0 = datetime.fromisoformat(got["end"]["dateTime"]).astimezone(tz)
            invited = [a.get("email") for a in got.get("attendees", []) if not a.get("self")]
            meet_link = got.get("hangoutLink") or next(
                (
                    ep.get("uri")
                    for ep in (got.get("conferenceData") or {}).get("entryPoints", [])
                    if ep.get("entryPointType") == "video"
                ),
                "",
            )
            return (
                f"CREATED '{got.get('summary')}' | when: {s0:%A} {s0.day} {s0:%B %Y}, {_clock(s0)} to {_clock(e0)} ({tz_name or 'local time'})"
                + (f" | invited: {', '.join(invited)}" if invited else "")
                + (f" | meet: {meet_link}" if meet_link else "")
                + f" | link: {got.get('htmlLink', '')}"
            )

        if not guests:  # only your own calendar: nothing leaves, no approval needed
            return await create()
        # Everything Google sends the guests: who, what, when, where, and the description.
        details = [f"Guests: {', '.join(guests)}", f"Title: {event['summary']}", f"When: {when}"]
        if event.get("location"):
            details.append(f"Where: {event['location']}")
        if meet:
            details.append("With a Google Meet link")
        if event.get("description"):
            details.append(f"\n{event['description']}")
        return Outgoing(
            action=f"Invite {', '.join(guests)} to '{event['summary']}'",
            preview="\n".join(details),
            run=create,
            kind="invite",
            recipients=guests,
            payload=str(event.get("description") or ""),
            channel="invite",
        )

    # ------------------------------------------------------------------ docs
    async def docs_read(self, args: dict[str, Any]) -> Result:
        doc_id = self._doc_id(str(args["doc"]))
        doc = await self._api("GET", f"{DOCS}/{doc_id}")
        text = []
        for block in doc.get("body", {}).get("content", []):
            for el in block.get("paragraph", {}).get("elements", []):
                text.append(el.get("textRun", {}).get("content", ""))
        return f"Google Doc '{doc.get('title')}':\n" + "".join(text)[:8000]

    async def docs_create(self, args: dict[str, Any]) -> Result:
        doc = await self._api("POST", DOCS, json={"title": str(args.get("title", "Untitled"))})
        text = str(args.get("text", ""))
        if text:
            await self._api(
                "POST",
                f"{DOCS}/{doc['documentId']}:batchUpdate",
                json={"requests": [{"insertText": {"location": {"index": 1}, "text": text}}]},
            )
        # "link: <address>" is what an errand reads as the link for its card (errands.LINK):
        # said any other way, the new Doc had no Open button and never came up on screen.
        return (
            "Created the Google Doc, link: "
            f"https://docs.google.com/document/d/{doc['documentId']}/edit"
        )

    # ------------------------------------------------------------------ sheets (Ledger)
    def _need_sheets(self) -> None:
        if SHEETS_SCOPE in self.missing_scopes():
            raise RuntimeError(
                "Pyxi needs one more OK from Google to work in Sheets: in Settings, press "
                "Allow Sheets next to Google."
            )

    async def sheets_meta(self, sheet_id: str) -> dict[str, Any]:
        self._need_sheets()
        return await self._api(
            "GET",
            f"{SHEETS}/{sheet_id}",
            params={
                "fields": "properties.title,sheets.properties,"
                "sheets.charts(chartId,spec.title,position)"
            },
        )

    async def sheet_table(
        self, sheet_id: str, gid: int | None = None, tab: str = ""
    ) -> tuple[str, str, list[list[Any]]]:
        """Every cell of one tab of a Google Sheet, for adding up (agents/sheet_ask.py): the
        tab named, else the one open in their browser (``gid``), else the first. Numbers come
        as numbers and dates as they show. Returns (the file's title, the tab's, its rows)."""
        from urllib.parse import quote

        meta = await self.sheets_meta(sheet_id)
        props = [s.get("properties") or {} for s in meta.get("sheets", [])]
        want = " ".join(tab.split()).casefold()
        pick = next((p for p in props if want and str(p.get("title", "")).casefold() == want), None)
        if pick is None and want:
            have = ", ".join(str(p.get("title", "")) for p in props)
            raise ValueError(f"There's no tab called {tab!r} in that sheet. It has: {have}.")
        if pick is None:
            pick = next((p for p in props if gid is not None and p.get("sheetId") == gid), None)
        if pick is None:
            pick = props[0] if props else {}
        title = str(pick.get("title") or "Sheet1")
        a1 = "'" + title.replace("'", "''") + "'"
        data = await self._api(
            "GET",
            f"{SHEETS}/{sheet_id}/values/{quote(a1, safe='')}",
            params={"valueRenderOption": "UNFORMATTED_VALUE", "dateTimeRenderOption": "FORMATTED_STRING"},
        )
        return str((meta.get("properties") or {}).get("title") or ""), title, data.get("values", [])

    async def sheets_charts(self, sheet_id: str) -> list[dict[str, Any]]:
        """Every chart with its whole spec (changing a chart means sending the spec back)."""
        self._need_sheets()
        data = await self._api("GET", f"{SHEETS}/{sheet_id}", params={"fields": "sheets.charts"})
        return [c for s in data.get("sheets", []) for c in s.get("charts") or []]

    @staticmethod
    def _render(formulas: bool) -> dict[str, str]:
        """How cells come back. With formulas, a date still comes as it shows ("10/3/2026"),
        not as its serial number: 46298 under "Order date" read as a number, and was totalled."""
        if not formulas:
            return {"valueRenderOption": "FORMATTED_VALUE"}
        return {"valueRenderOption": "FORMULA", "dateTimeRenderOption": "FORMATTED_STRING"}

    async def sheets_values(
        self, sheet_id: str, a1: str, *, formulas: bool = False
    ) -> list[list[Any]]:
        from urllib.parse import quote

        self._need_sheets()
        # The range is part of the address, so every character of it is encoded: a tab called
        # "Sheet #2" or "Income/Expenses" used to cut the address short at the # or the /.
        data = await self._api(
            "GET",
            f"{SHEETS}/{sheet_id}/values/{quote(a1, safe='')}",
            params=self._render(formulas),
        )
        return data.get("values", [])

    async def sheets_values_batch(
        self, sheet_id: str, ranges: list[str], *, formulas: bool = False
    ) -> list[list[list[Any]]]:
        """Several ranges in one round trip, in the order asked (every tab of a spreadsheet,
        where reading them one at a time took a round trip each)."""
        self._need_sheets()
        if not ranges:
            return []
        data = await self._api(
            "GET",
            f"{SHEETS}/{sheet_id}/values:batchGet",
            params={"ranges": list(ranges), **self._render(formulas)},
        )
        got = data.get("valueRanges", [])
        return [got[i].get("values", []) if i < len(got) else [] for i in range(len(ranges))]

    async def sheets_write(self, sheet_id: str, data: list[dict[str, Any]]) -> Any:
        self._need_sheets()
        return await self._api(
            "POST",
            f"{SHEETS}/{sheet_id}/values:batchUpdate",
            json={"valueInputOption": "USER_ENTERED", "data": data},
        )

    async def sheets_append(self, sheet_id: str, a1: str, rows: list[list[Any]]) -> Any:
        from urllib.parse import quote

        self._need_sheets()
        return await self._api(
            "POST",
            f"{SHEETS}/{sheet_id}/values/{quote(a1, safe='')}:append",
            params={"valueInputOption": "USER_ENTERED", "insertDataOption": "INSERT_ROWS"},
            json={"values": rows},
        )

    async def sheets_batch(self, sheet_id: str, requests: list[dict[str, Any]]) -> Any:
        self._need_sheets()
        return await self._api(
            "POST", f"{SHEETS}/{sheet_id}:batchUpdate", json={"requests": requests}
        )

    async def docs_get(self, doc_id: str) -> dict[str, Any]:
        return await self._api("GET", f"{DOCS}/{doc_id}")

    async def docs_batch(self, doc_id: str, requests: list[dict[str, Any]]) -> Any:
        return await self._api("POST", f"{DOCS}/{doc_id}:batchUpdate", json={"requests": requests})

    async def slides_get(self, deck_id: str) -> dict[str, Any]:
        try:
            return await self._api("GET", f"{SLIDES}/{deck_id}")
        except Exception as exc:
            raise self._slides_error(exc) from None

    async def slides_batch(self, deck_id: str, requests: list[dict[str, Any]]) -> Any:
        try:
            return await self._api(
                "POST", f"{SLIDES}/{deck_id}:batchUpdate", json={"requests": requests}
            )
        except Exception as exc:
            raise self._slides_error(exc) from None

    def _slides_error(self, exc: Exception) -> Exception:
        """Google's two "not allowed" answers for Slides, in words the user can act on."""
        text = str(exc)
        if "has not been used in project" in text or "is disabled" in text:
            return RuntimeError(
                "Google Slides isn't switched on for Pyxi's Google project yet (the Google "
                "Slides API has to be enabled in the Google Cloud console)."
            )
        if "insufficient" in text.lower() and SLIDES_SCOPE in self.missing_scopes():
            return RuntimeError(
                "Pyxi needs one more OK from Google to work in your Slides: in Settings, press "
                "Allow Slides next to Google."
            )
        return exc

    async def drive_rename(self, file_id: str, name: str) -> None:
        """Rename a Sheet, Doc or deck. Google only lets Pyxi rename files it made itself."""
        try:
            await self._api("PATCH", f"{DRIVE}/{file_id}", json={"name": name})
        except Exception as exc:
            if re.search(r"\b(403|404)\b", str(exc)):
                raise RuntimeError(
                    f"{GOOGLE_NOT_OURS} Rename this one by clicking its title at the top."
                ) from None
            raise

    async def drive_find(self, name: str, kind: str) -> list[dict[str, Any]]:
        """Sheets, Docs or Slides whose name contains these words, newest first."""
        mime = {
            "sheet": "application/vnd.google-apps.spreadsheet",
            "doc": "application/vnd.google-apps.document",
            "slides": "application/vnd.google-apps.presentation",
        }[kind]
        words = [w.replace("'", "\\'") for w in re.findall(r"[\w-]+", name)[:4]]
        q = " and ".join(
            [f"mimeType='{mime}'", "trashed=false", *(f"name contains '{w}'" for w in words)]
        )
        data = await self._api(
            "GET",
            DRIVE,
            params={
                "q": q,
                "orderBy": "modifiedTime desc",
                "pageSize": 5,
                "fields": "files(id,name)",
            },
        )
        return data.get("files", [])

    async def open_for_edit(self, ref: str) -> Any:
        """A Google Sheet, Doc or Slides deck for Ledger, from a link, an id, or words from
        its name."""
        from pyxi.agents.ledger import GoogleDoc, GoogleSheet, GoogleSlides, LedgerError

        ref = ref.strip()
        made_of = {"sheet": GoogleSheet, "doc": GoogleDoc, "slides": GoogleSlides}
        if m := re.search(r"/spreadsheets/d/([\w-]+)", ref):
            # The link also says which tab they are looking at (gid): an edit that names no
            # tab goes there, not to the first tab of the file.
            tabs = re.findall(r"[#?&]gid=(\d+)", ref)
            return GoogleSheet(self, m.group(1), gid=int(tabs[-1]) if tabs else None)
        if m := re.search(r"/document/d/([\w-]+)", ref):
            return GoogleDoc(self, m.group(1))
        if m := re.search(r"/presentation/d/([\w-]+)", ref):
            return GoogleSlides(self, m.group(1))
        if m := re.match(  # make one for them
            r"(?i)new (sheet|doc|slides|deck|presentation)\s*:\s*(.+)", ref
        ):
            title = m.group(2).strip()[:120]
            what = m.group(1).lower()
            if what == "sheet":
                self._need_sheets()
                made = await self._api("POST", SHEETS, json={"properties": {"title": title}})
                return GoogleSheet(self, made["spreadsheetId"])
            if what == "doc":
                made = await self._api("POST", DOCS, json={"title": title})
                return GoogleDoc(self, made["documentId"])
            try:
                made = await self._api("POST", SLIDES, json={"title": title})
            except Exception as exc:
                raise self._slides_error(exc) from None
            return GoogleSlides(self, made["presentationId"])
        if re.fullmatch(r"[\w-]{25,}", ref):  # a bare id: ask Drive which kind it is
            meta = await self._api("GET", f"{DRIVE}/{ref}", params={"fields": "mimeType"})
            mime = meta.get("mimeType", "")
            if "presentation" in mime:
                return GoogleSlides(self, ref)
            if "document" in mime:
                return GoogleDoc(self, ref)
            return GoogleSheet(self, ref)
        kind = (
            "slides"
            if re.search(r"\b(slides?|deck|presentation)\b", ref, re.I)
            else "doc"
            if re.search(r"\bdoc(ument)?s?\b", ref, re.I)
            else "sheet"
        )
        words = re.sub(
            r"(?i)\b(my|the|a|google|sheets?|spreadsheet|docs?|document|slides?|deck|"
            r"presentation|in|on|called|named)\b",
            " ",
            ref,
        ).strip()
        found = await self.drive_find(words or ref, kind)
        if not found:
            for other in ("sheet", "doc", "slides"):
                if other == kind:
                    continue
                found = await self.drive_find(words or ref, other)
                if found:
                    kind = other
                    break
        if not found:
            what = {"doc": "Doc", "sheet": "Sheet", "slides": "Slides deck"}[kind]
            if not self.has_names():
                # Without the Drive names permission, Google shows Pyxi only the files it made.
                raise LedgerError(
                    f"I couldn't find a Google {what} called {ref!r} among the files I made. "
                    "For one of your own, open it in your browser or give me its link, and "
                    "ask again."
                )
            raise LedgerError(f"I couldn't find a Google {what} called {ref!r}.")
        return made_of[kind](self, found[0]["id"])

    async def sheets_read(self, args: dict[str, Any]) -> Result:
        target = await self.open_for_edit(str(args["sheet"]))
        await target.load()
        return target.describe()[:8000]

    @staticmethod
    def _doc_id(ref: str) -> str:
        m = re.search(r"/document/d/([\w-]+)", ref)
        return m.group(1) if m else ref.strip()

    # ------------------------------------------------------------------ tools
    def tools(self) -> list[Tool]:
        """The tools on offer. Connected without the mailbox: all but the Gmail ones."""
        mail = self.has_mail() or not self.connected()
        return [t for t in self._all_tools() if mail or not t.spec.name.startswith("gmail_")]

    def _all_tools(self) -> list[Tool]:
        return [
            Tool(
                tool(
                    "gmail_search",
                    "Search the user's Gmail. Prefer the plain fields; they are combined. 'The letter Nabiha "
                    "sent last week' is from='Nabiha', when='last week', has_attachment=true. 'Anything from "
                    "Amazon this month' is from='Amazon', when='this month'. If nothing matches it loosens "
                    "the search itself and says so.",
                    {
                        "from": {"type": "string", "description": "A name, company or address."},
                        "to": {"type": "string", "description": "A name or address they wrote to."},
                        "words": {
                            "type": "string",
                            "description": "Words in the email (subject or text). Only words likely to be in it.",
                        },
                        "when": {
                            "type": "string",
                            "description": "Their time words as said: today, yesterday, this week, last week, this month, last month, past 3 days, in October, since September, Monday.",
                        },
                        "after": {
                            "type": "string",
                            "description": "YYYY-MM-DD, when they gave an exact date.",
                        },
                        "before": {"type": "string", "description": "YYYY-MM-DD."},
                        "has_attachment": {
                            "type": "boolean",
                            "description": "A letter, file, document, PDF, photo or invoice they sent.",
                        },
                        "filename": {
                            "type": "string",
                            "description": "Part of a file name or a type: pdf, docx, jpg.",
                        },
                        "sent": {"type": "boolean", "description": "Only mail the user sent."},
                        "unread": {"type": "boolean"},
                        "query": {
                            "type": "string",
                            "description": "Raw Gmail search syntax, for anything the fields can't say.",
                        },
                        "max": {"type": "integer"},
                    },
                ),
                self.gmail_search,
                info=True,
            ),
            Tool(
                tool(
                    "gmail_people",
                    "Find who the user means by a name or role ('Sam', 'Nabiha Rahman', 'my professor', 'my "
                    "landlord') from the people they really email: sent mail and recent threads. Says if "
                    "there's one clear match (use it) or several (ask which).",
                    {
                        "name": {
                            "type": "string",
                            "description": "The name or role exactly as they said it.",
                        }
                    },
                    ["name"],
                ),
                self.gmail_people,
                info=True,
            ),
            Tool(
                tool(
                    "gmail_read",
                    "Read one email in full, with its attachment names.",
                    {"id": {"type": "string"}},
                    ["id"],
                ),
                self.gmail_read,
                info=True,
            ),
            Tool(
                tool(
                    "gmail_download",
                    "Save an email's attachment(s) to this PC (Documents/Pyxi). Returns the file paths.",
                    {
                        "id": {"type": "string"},
                        "filename": {
                            "type": "string",
                            "description": "Part of the file name; omit for all.",
                        },
                    },
                    ["id"],
                ),
                self.gmail_download,
                info=True,
            ),
            Tool(
                tool(
                    "gmail_send",
                    "Write an email or a reply (reply_to_id threads it and addresses it to the sender), optionally "
                    "attaching files from this PC. The user sees an approval card with who, the subject and "
                    "the gist, and approves it before it is sent.",
                    {
                        "to": {
                            "type": "string",
                            "description": "'Name <address>', comma separated for several. Omit for a reply to the sender.",
                        },
                        "subject": {"type": "string", "description": "Short. Omit for a reply."},
                        "gist": {
                            "type": "string",
                            "description": "One line on what the email says, e.g. 'Running 10 minutes late to the 3pm meeting.'",
                        },
                        "body": {"type": "string"},
                        "reply_to_id": {"type": "string"},
                        "attachments": {"type": "array", "items": {"type": "string"}},
                    },
                    ["body"],
                ),
                self.gmail_send,
            ),
            Tool(
                tool(
                    "calendar_list",
                    "What's on the user's Google Calendar soon.",
                    {"days": {"type": "number"}, "query": {"type": "string"}},
                ),
                self.calendar_list,
                info=True,
            ),
            Tool(
                tool(
                    "calendar_add",
                    "Add an event to the user's Google Calendar. start/end are local times like 2026-11-06T15:00 in the "
                    "user's time zone (see Now). Attendees get an invite; a Google Meet link is added when there are "
                    "attendees (meet=false to skip). The result reads the event back from Google: check it.",
                    {
                        "title": {"type": "string"},
                        "start": {"type": "string"},
                        "end": {"type": "string"},
                        "minutes": {"type": "integer"},
                        "attendees": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Exact email addresses the user gave.",
                        },
                        "location": {"type": "string"},
                        "description": {"type": "string"},
                        "meet": {
                            "type": "boolean",
                            "description": "Add a Google Meet link (default: yes when there are attendees).",
                        },
                    },
                    ["title", "start"],
                ),
                self.calendar_add,
            ),
            Tool(
                tool(
                    "docs_read",
                    "Read a Google Doc (URL or id).",
                    {"doc": {"type": "string"}},
                    ["doc"],
                ),
                self.docs_read,
                info=True,
            ),
            Tool(
                tool(
                    "docs_create",
                    "Create a Google Doc with text; returns its link.",
                    {"title": {"type": "string"}, "text": {"type": "string"}},
                    ["title"],
                ),
                self.docs_create,
            ),
            Tool(
                tool(
                    "sheets_read",
                    "Read a Google Sheet or Doc (a link, or words from its name) to answer a question "
                    "about it. To change one, use edit_document instead.",
                    {"sheet": {"type": "string"}},
                    ["sheet"],
                ),
                self.sheets_read,
                info=True,
            ),
        ]
