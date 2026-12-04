"""Google connected without the mailbox: what the app the installer ships asks for, until
Google's security audit for Gmail is done (connectors/google.py, AUDITED)."""

from __future__ import annotations

import pytest

from pyxi import secretstore
from pyxi.companion import tabroute
from pyxi.connectors.google import (
    AUDITED,
    MAIL_SCOPE,
    NAMES_SCOPE,
    NO_MAIL,
    NOT_CONNECTED,
    SCOPES,
    GoogleConnector,
)


@pytest.fixture
def google(tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    store = tmp_path / "connectors"
    store.mkdir()
    return GoogleConnector(store, tmp_path)


def connect(google: GoogleConnector, scopes: list[str]) -> None:
    secretstore.write_json(google.token_path, {"token": "t", "scopes": scopes, "pyxi_email": "sam@example.com"})


def test_the_shipped_app_asks_for_nothing_google_audits(google):
    assert not set(AUDITED) & set(SCOPES)
    assert not any("gmail" in s or "drive.metadata" in s for s in google.wanted_scopes())
    # A developer's own Google client still asks for all of it.
    google.client_path.write_text("{}", encoding="utf-8")
    assert {MAIL_SCOPE, NAMES_SCOPE} <= set(google.wanted_scopes())


def test_recording_for_google_review_asks_for_exactly_the_reviewed_scopes(google, monkeypatch):
    # The review video's consent screen must match the scopes under review, also when it is
    # recorded in the dev app on a developer's own client.
    google.client_path.write_text("{}", encoding="utf-8")
    google.mail_allowed = lambda: True
    monkeypatch.setenv("PYXI_GOOGLE_REVIEW", "1")
    assert google.wanted_scopes() == list(SCOPES)


def test_connected_without_mail_offers_everything_but_gmail(google):
    assert google.mail_gap() == NOT_CONNECTED and google.tools() != []
    connect(google, list(SCOPES))
    names = [t.spec.name for t in google.tools()]
    assert not any(n.startswith("gmail_") for n in names)
    assert {"calendar_list", "calendar_add", "docs_read", "docs_create", "sheets_read"} <= set(names)
    assert (google.has_mail(), google.has_names(), google.mail_gap()) == (False, False, NO_MAIL)
    assert google.missing_scopes() == []  # nothing to nag about: no "Allow" button in Settings


def test_calendar_asks_only_for_events_on_calendars_they_own(google):
    # Google's verification asks for least privilege: Pyxi reads and adds events on their
    # primary calendar, so events on shared calendars are never asked for.
    owned = "https://www.googleapis.com/auth/calendar.events.owned"
    assert owned in SCOPES
    assert not {"https://www.googleapis.com/auth/calendar.events", "https://www.googleapis.com/auth/calendar"} & set(SCOPES)
    # Someone who connected when the wider permission was asked for isn't asked to connect again.
    connect(google, [s if s != owned else "https://www.googleapis.com/auth/calendar.events" for s in SCOPES])
    assert google.missing_scopes() == [] and google.needs_ok() == ""
    connect(google, [s for s in SCOPES if s != owned])
    assert google.missing_scopes() == [owned]


def test_disconnecting_withdraws_the_access_at_google_too(google, _no_real_google_revoke):
    import time

    secretstore.write_json(google.token_path, {"token": "t", "refresh_token": "r", "scopes": list(SCOPES)})
    google.disconnect()
    for _ in range(50):
        if _no_real_google_revoke:
            break
        time.sleep(0.01)
    assert _no_real_google_revoke == ["r"] and not google.connected()


def test_someone_who_granted_mail_before_keeps_it(google):
    connect(google, [*SCOPES, *AUDITED])
    assert google.has_mail() and google.has_names() and google.mail_gap() == ""
    assert "gmail_send" in [t.spec.name for t in google.tools()]
    # A token from before scopes were recorded had them all.
    connect(google, [])
    assert google.has_mail()


def test_mail_goes_to_their_gmail_tab_and_nothing_else_does():
    mail = tabroute.note("Reply to Sam's email that I'm running late", True, mail_only=True)
    assert mail and "use_tab" in mail and "mail.google.com" in mail
    assert "Don't tell them to connect Google" in mail
    no_browser = tabroute.note("email Sam the report", False, mail_only=True)
    assert no_browser and "connect my browser" in no_browser and "use_tab" not in no_browser
    # The calendar and their files go the direct way: those are connected.
    assert tabroute.note("Add a meeting with Sam on Friday at 3", True, mail_only=True) is None
    assert tabroute.note("Make a sheet of my expenses", True, mail_only=True) is None


def test_the_prompt_says_so_only_when_it_is_so(google):
    assert tabroute.prompt_note(google) == ""  # not connected: the usual route
    connect(google, list(SCOPES))
    assert "NOT for Gmail" in tabroute.prompt_note(google)
    connect(google, [*SCOPES, *AUDITED])
    assert tabroute.prompt_note(google) == ""


def test_an_account_the_founder_let_in_is_asked_for_gmail(google):
    # A friend or a tester: the server says this Pyxi account may have Gmail (account.py).
    assert "Gmail" not in google.shown_name()
    google.mail_allowed = lambda: True
    assert {MAIL_SCOPE, NAMES_SCOPE} <= set(google.wanted_scopes())
    assert google.shown_name() == "Google (Gmail, Calendar, Docs, Sheets)"
    # Let in after they had already connected without it: Settings offers the one button.
    connect(google, list(SCOPES))
    assert google.needs_ok() == "Allow Gmail"
    assert "Press Allow Gmail so Pyxi can work in your Gmail too" in google.status().detail
    connect(google, [*SCOPES, *AUDITED])
    assert google.needs_ok() == "" and google.has_mail()
    # A check that fails is "no", never "yes".
    def broken() -> bool:
        raise RuntimeError("no account")

    google.mail_allowed = broken
    connect(google, list(SCOPES))
    assert not any("gmail" in s for s in google.wanted_scopes())


def test_the_servers_word_on_gmail_is_kept_only_when_it_is_plainly_yes():
    from pyxi.account import _clean

    base = {"email": "sam@example.com", "plan": "trial", "status": "trial", "allowance": {}}
    assert _clean({**base, "mail_access": True})["mail_access"] is True
    for other in (False, None, "true", 1, "yes"):
        assert _clean({**base, "mail_access": other})["mail_access"] is False
    assert _clean(base)["mail_access"] is False
