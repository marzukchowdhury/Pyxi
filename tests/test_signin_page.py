"""The page a Google sign-in ends on is Pyxi's own, through the real sign-in library's server."""

import threading
import urllib.request
import wsgiref.simple_server

import google_auth_oauthlib.flow as oauth_flow

from pyxi.connectors.signin_page import ClosingPage, page


def _get(query: str) -> tuple[str, dict[str, str], ClosingPage]:
    app = ClosingPage("ignored")
    server = wsgiref.simple_server.make_server(
        "127.0.0.1", 0, app, handler_class=oauth_flow._WSGIRequestHandler
    )
    thread = threading.Thread(target=server.handle_request)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/?{query}") as r:
            body, headers = r.read().decode("utf-8"), dict(r.headers)
    finally:
        thread.join(5)
        server.server_close()
    return body, headers, app


def test_connected_page_is_html_and_keeps_the_request_for_the_library():
    body, headers, app = _get("state=abc&code=4/xyz")
    assert headers["Content-type"].startswith("text/html")
    assert headers["Cache-Control"] == "no-store"
    assert "Pyxi is connected to Google" in body and "close this tab" in body
    assert "history.replaceState" in body  # the one-time code leaves the address bar
    assert app.last_request_uri and "code=4/xyz" in app.last_request_uri
    assert "4/xyz" not in body


def test_refused_sign_in_says_so_and_what_to_do():
    body, _, app = _get("error=access_denied&state=abc")
    assert "That didn't connect" in body and "try again" in body
    assert "access denied" in body
    assert "error=access_denied" in app.last_request_uri


def test_the_reason_is_escaped_and_the_copy_is_plain():
    out = page(False, "<script>alert(1)</script>").decode("utf-8")
    assert "<script>alert" not in out
    for text in (page(True).decode("utf-8"), out):
        assert "—" not in text and "http://" not in text and "https://" not in text


def test_the_library_still_has_the_part_that_is_swapped():
    assert hasattr(oauth_flow, "_RedirectWSGIApp")


# Live, 1 December: both pages were left in front of a new user, one of them for the fifteen
# seconds after the tour, with nothing on them that led anywhere.
def test_a_page_that_worked_tries_to_close_itself_and_still_says_how():
    for account in (False, True):
        done = page(True, account=account).decode("utf-8")
        assert "window.close()" in done and "}, 2000);" in done  # after about two seconds
        # A browser only closes a tab a script opened: the words stay the way out.
        assert "You can close this tab" in done


def test_a_page_that_did_not_work_stays_to_be_read():
    for account in (False, True):
        refused = page(False, "access denied", account=account).decode("utf-8")
        assert "window.close" not in refused and "__CLOSE__" not in refused
        assert "Close this tab and go back to Pyxi." in refused


def test_during_the_tour_both_pages_point_back_to_it(monkeypatch):
    from pyxi.connectors import signin_page

    monkeypatch.setattr(signin_page, "on_tour", lambda: False)  # no tour (whatever a server left set)
    for account in (False, True):
        plain = page(True, account=account).decode("utf-8")
        assert "the tour is waiting" not in plain  # connecting from Settings, weeks later
        touring = page(True, account=account, tour=True).decode("utf-8")
        assert "Go back to Pyxi: the tour is waiting." in touring and "You can close this tab." in touring
        assert "—" not in touring and "__" not in touring
    # The server tells the pages when the tour is playing; a page never fails for asking.
    monkeypatch.setattr(signin_page, "on_tour", lambda: True)
    assert "the tour is waiting" in page(True).decode("utf-8")
    assert "the tour is waiting" in page(True, account=True).decode("utf-8")
    assert "the tour is waiting" not in page(False).decode("utf-8")  # a refusal says what to do instead

    def broken() -> bool:
        raise RuntimeError("no tour to ask")

    monkeypatch.setattr(signin_page, "on_tour", broken)
    assert "You can close this tab and go back to Pyxi." in page(True).decode("utf-8")


def test_the_page_google_sends_the_browser_back_to_knows_the_tour_is_on(monkeypatch):
    from pyxi.connectors import signin_page

    monkeypatch.setattr(signin_page, "on_tour", lambda: True)
    body, _, _ = _get("state=abc&code=4/xyz")
    assert "Pyxi is connected to Google" in body and "Go back to Pyxi: the tour is waiting." in body
    assert "window.close()" in body
