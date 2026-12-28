"""Getting around any social site for them, and what asks first there.

Asked 27 December: "make sure it is also able to use my social media ... go to settings, go to
privacy settings, go to my profile then go back to the home screen, open a page or help me
create a page", and then "not just Facebook, any social app". So nothing here is about one
site. The same trips in a real browser, on four made-up sites: scripts/social_e2e.py.
"""

from __future__ import annotations

import pytest

from pyxi import screenlink
from pyxi.companion import prompts
from pyxi.companion.fastpath import _NOT_FAST
from pyxi.companion.tabwork import TabOperator, _risky_label


def op(typed: bool = False) -> TabOperator:
    async def yes(*_):
        return True

    it = TabOperator(None, None, yes, yes, yes, settle_s=0)
    if typed:
        it._typed.append(("Page name", "Alex Bakes"))
    return it


@pytest.mark.parametrize("label", ["Follow", "Join", "Connect", "Invite Sam Roy to connect", "Leave group", "Add friend", "Go live", "Subscribe", "Upvote", "Like", "Post", "Repost", "Block"])
def test_what_other_people_see_asks_first(label):
    assert _risky_label("button", label)


@pytest.mark.parametrize("label", ["Home", "Settings", "Settings & privacy", "Privacy", "Your profile", "View profile", "Notifications", "Messages", "Following", "Connections", "Joined communities", "Subscriptions", "Menu", "More", "Account", "Edit profile", "See more", "Next"])
def test_getting_around_asks_nothing(label):
    for kind in ("button", "link", "menu item", "tab", "clickable"):
        assert not _risky_label(kind, label), (kind, label)
        assert not op()._makes_it(kind, label, {})


@pytest.mark.parametrize("label", ["Private account", "Show activity status", "Make my profile public", "Two-factor authentication", "Let search engines link to your profile"])
def test_a_switch_that_changes_who_sees_them_asks(label):
    assert _risky_label("switch", label)


def test_other_switches_do_not():
    assert not _risky_label("switch", "Dark mode")
    assert not _risky_label("switch", "Autoplay videos")


@pytest.mark.parametrize("label", ["Create Page", "Create a new page", "Create community", "Create your channel", "Start a group", "Create", "Finish", "Create event"])
def test_the_button_that_makes_it_asks_once_the_form_is_filled(label):
    assert not op()._makes_it("button", label, {})  # it only opens the empty form
    assert op(typed=True)._makes_it("button", label, {})
    # filled in by the site or by them, not by Pyxi: it still makes the thing
    filled = {"e1": {"kind": "text field", "label": "Name", "value": "Alex Morgan"}}
    assert op()._makes_it("button", label, filled)
    assert not op()._makes_it("button", label, {"e1": {"kind": "search box", "label": "Search", "value": "bread", "search": True}})
    assert not op(typed=True)._makes_it("link", label, {})


def test_other_buttons_on_a_filled_form_are_left_alone():
    for label in ("Next", "Back", "Add a photo", "Create a strong habit today and every day", "Pages"):
        assert not op(typed=True)._makes_it("button", label, {})


def test_one_word_commands_elsewhere_are_as_quick_as_before():
    """"Connect" on a headset's window is not a social site's: only the tab's rule has it."""
    from pyxi.companion.tabwork import RISKY_WEB

    assert not RISKY_WEB.search("Connect") and not RISKY_WEB.search("Join")
    assert not _NOT_FAST.search("Home")


def test_both_ways_into_the_browser_are_told_how_to_get_around():
    for text in (prompts.BROWSER_TAB, screenlink.PROMPT):
        assert prompts.GETTING_AROUND in text
    told = prompts.GETTING_AROUND.lower()
    assert not any(site in told for site in ("facebook", "instagram", "reddit", "youtube", "linkedin"))
