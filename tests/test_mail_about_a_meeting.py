"""An email about a meeting is still an email (live, 1 December: it was taken for a calendar
task, never reached their Gmail, and the errand in its place had no way to send mail)."""

from __future__ import annotations

from pyxi.companion import tabroute

MAIL = 'Send an email to sam@example.com with the subject "Meeting tomorrow" and the body: "Hi Sam, we have a meeting tomorrow at 7:30 a.m."'
EVENT = 'Create a Google Calendar event titled "Meeting with Sam" tomorrow at 7:30 AM and invite sam@example.com as a guest. Send the invite to the guest.'


def test_a_task_that_sends_mail_is_gmails_whatever_the_mail_is_about():
    assert tabroute.sends_mail(MAIL) and tabroute.place_for(MAIL)[0] == "Gmail"
    assert tabroute.sends_mail("email sam@example.com that I'm running late")
    assert tabroute.sends_mail("Draft a reply to the landlord's message")
    # A calendar task that invites someone is the calendar's, and stays a direct errand.
    assert not tabroute.sends_mail(EVENT) and tabroute.place_for(EVENT)[0] == "Google Calendar"
    assert not tabroute.sends_mail("What's on my calendar tomorrow?")
    assert tabroute.note(EVENT, True, mail_only=True, account="dana@example.com") is None


def test_with_no_mailbox_and_their_browser_linked_it_goes_to_their_gmail_tab():
    note = tabroute.note(MAIL, True, mail_only=True, account="dana@example.com")
    assert note and "use_tab" in note and "authuser=dana@example.com" in note


def test_with_no_mailbox_and_no_browser_link_the_written_message_is_opened_for_them():
    note = tabroute.note(MAIL, False, mail_only=True, account="dana@example.com")
    assert note and note.startswith("errand: not started")
    assert 'quick_action open_url "https://mail.google.com/mail/?authuser=dana@example.com&view=cm&fs=1&to=' in note
    assert "they press Send" in note and "Never say it was sent" in note and "calendar event is its own errand" in note
    # With no account known the address still opens a written message.
    assert '"https://mail.google.com/mail/?view=cm&fs=1&to=' in tabroute.note(MAIL, False, mail_only=True, account="")
    # Mail that has to be found and read first still needs their browser: said plainly.
    find = tabroute.note("Find the email from Sam about the invoice and tell me what it says", False, mail_only=True, account="dana@example.com")
    assert find and "isn't in their browser" in find
