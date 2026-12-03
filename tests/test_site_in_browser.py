"""A website in the browser they name is opened as a website, not as the bare browser.

Live, 3 December: "Can you open Facebook on Mozilla Firefox for me?" opened Firefox on its new
tab page, and Pyxi said "Opening Facebook in Firefox". Asked "are you done?", it pointed at a
bookmark and told them to click it.
"""

from __future__ import annotations

from pyxi.companion.brain import site_in_browser


def test_the_site_they_named_is_found():
    assert site_in_browser("Can you open Facebook on Mozilla Firefox for me?", "Firefox") == "Facebook"
    assert site_in_browser("open youtube in chrome", "Google Chrome") == "youtube"
    assert site_in_browser("Open up gmail.com using Edge", "Microsoft Edge") == "gmail.com"


def test_the_browser_itself_is_left_to_open_app():
    assert site_in_browser("Open Firefox for me", "Firefox") == ""
    assert site_in_browser("open a new window in Chrome", "Chrome") == ""
    assert site_in_browser("open a new tab on firefox", "Firefox") == ""


def test_the_browser_first_then_the_site():
    """Live, 3 December: the same request said the other way round."""
    assert site_in_browser("open Firefox and go to Facebook", "Firefox") == "Facebook"
    assert site_in_browser("can you launch Chrome and then open youtube.com", "chrome") == "youtube.com"
    assert site_in_browser("pull up Edge and visit Reddit for me", "Edge") == "Reddit"
    assert site_in_browser("bring up Mozilla Firefox browser and go to gmail and check my mail", "Firefox") == "gmail"
    assert site_in_browser("go to Facebook in Firefox browser", "Firefox") == "Facebook"
    assert site_in_browser("open Chrome and open a new tab", "Chrome") == ""


def test_only_when_the_app_is_that_browser():
    assert site_in_browser("open my notes in Firefox", "Notepad") == ""
