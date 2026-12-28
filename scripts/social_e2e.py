"""Getting around a social site in a real browser: settings, privacy, profile, home, a page.

Four made-up sites, each built the way a kind of real one is: a feed whose settings sit behind
a picture's menu, a forum made of nested components (shadow roots) with real page loads, a photo
app whose buttons are only icons and whose pages come in late, and a work network with a
dropdown. The same trips are done on each by the real extension with a scripted model, so it
costs nothing. Nothing touches a real site or account.

    python scripts/social_e2e.py
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path
from typing import Any

import browser_e2e as e2e
from browser_e2e import Cards, Pages, Script, act, check, chromium_copy, free_port, ref, until

from pyxi.companion import tabwork
from pyxi.config import PyxiSettings

SKINS = ("feed", "forum", "photo", "work")

PAGE = r"""<!doctype html><title>Example Social</title>
<style>body{margin:0;font:15px sans-serif} nav{display:flex;gap:18px;padding:12px;border-bottom:1px solid #ccc}
 main{padding:20px} [role=menu]{position:absolute;right:20px;top:50px;background:#fff;border:1px solid #999;padding:10px;z-index:9}
 [role=menuitem],nav [role=button]{cursor:pointer;padding:6px} label{display:block;margin:10px 0}
 [contenteditable]{border:1px solid #999;min-height:50px;width:320px;padding:6px} svg{width:26px;height:26px}</style>
<div id="top"></div><main></main>
<script>
const q = new URLSearchParams(location.search), skin = q.get("skin") || "feed";
window.__did = JSON.parse(sessionStorage.did || "[]"); window.__been = JSON.parse(sessionStorage.been || "[]");
const did = (x) => { window.__did.push(x); sessionStorage.did = JSON.stringify(window.__did); };
const url = (at) => "/list?skin=" + skin + "&at=" + encodeURIComponent(at);
const now = () => new URLSearchParams(location.search).get("at") || "home";
function go(at) {
  if (skin === "forum") { location.href = url(at); return; }
  history.pushState({}, "", url(at)); document.querySelector("[role=menu]")?.remove();
  if (skin === "photo") { document.querySelector("main").textContent = ""; setTimeout(draw, 450); } else draw();
}
addEventListener("popstate", () => draw());
const make = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstChild; };
const icon = (name) => `<svg viewBox="0 0 24 24" aria-label="${name}"><path d="M3 11 12 3l9 8v10H3z"/></svg>`;
function wire(root) { for (const el of root.querySelectorAll("[data-go]")) el.addEventListener("click", (e) => { e.preventDefault(); go(el.dataset.go); }); }
function menu(items) {
  const old = document.querySelector("[role=menu]"); if (old) { old.remove(); return; }
  const m = make(`<div role="menu"></div>`);
  for (const [name, then] of items) { const i = make(`<div role="menuitem" tabindex="0"><span>${name}</span></div>`);
    i.onclick = (e) => { e.stopPropagation(); typeof then === "string" ? go(then) : then(); }; m.append(i); }
  document.body.append(m);
}
function bar() {
  const top = document.getElementById("top");
  if (skin === "feed") {
    top.innerHTML = `<nav><div role="button" tabindex="0" aria-label="Home" data-go="home">${icon("")}</div>
      <input type="search" placeholder="Search"><div role="button" tabindex="0" aria-label="Your profile" id="me"><img alt="" width=26 height=26></div></nav>`;
    top.querySelector("#me").onclick = () => menu([["Alex Morgan", "profile"], ["Settings & privacy", () => { document.querySelector("[role=menu]").remove(); menu([["Settings", "settings"], ["Privacy shortcuts", "settings"]]); }], ["Create page", "new"], ["Log out", () => did("logout")]]);
  } else if (skin === "forum") {
    customElements.define("x-link", class extends HTMLElement { connectedCallback() {
      this.attachShadow({mode: "open"}).innerHTML = `<a href="${url(this.dataset.to)}"><span>${this.dataset.name}</span></a>`; } });
    customElements.define("x-bar", class extends HTMLElement { connectedCallback() {
      this.attachShadow({mode: "open"}).innerHTML = `<div style="display:flex;gap:18px;padding:12px"><x-link data-to="home" data-name="Home"></x-link>
        <input type="search" placeholder="Search"><x-link data-to="profile" data-name="Alex Morgan"></x-link><x-link data-to="settings" data-name="Settings"></x-link><x-link data-to="new" data-name="Create page"></x-link></div>`; } });
    top.innerHTML = "<x-bar></x-bar>";
  } else if (skin === "photo") {
    top.innerHTML = `<nav>${[["Home", "home"], ["Profile", "profile"], ["New page", "new"]].map(([n, g]) => `<a href="${url(g)}" role="link" data-go="${g}">${icon(n)}</a>`).join("")}
      <input type="search" placeholder="Search"><div role="button" tabindex="0" data-go="settings"><svg viewBox="0 0 24 24"><title>Settings</title><circle cx=12 cy=12 r=9 /></svg></div></nav>`;
  } else {
    top.innerHTML = `<nav><a href="${url("home")}" data-go="home">Home</a><input type="search" placeholder="Search"><button id="me" aria-expanded="false"><span>Me</span></button></nav>`;
    top.querySelector("#me").onclick = () => menu([["View profile", "profile"], ["Settings & Privacy", "settings"], ["Create a page", "new"], ["Sign out", () => did("logout")]]);
  }
  wire(top);
  const find = skin === "forum" ? top.querySelector("x-bar").shadowRoot.querySelector("input") : top.querySelector("input");
  find.addEventListener("keydown", (e) => { if (e.key === "Enter") go("find:" + find.value); });
}
function draw() {
  const at = now(), main = document.querySelector("main"); window.__been.push(at); sessionStorage.been = JSON.stringify(window.__been);
  const a = (n, g) => `<p><a href="${url(g)}" data-go="${g}">${n}</a></p>`;
  if (at === "home") main.innerHTML = "<h1>Home feed</h1><p>Sam Roy: what a sunset!</p><button aria-label='Like Sam Roy post'>Like</button>";
  else if (at === "profile") main.innerHTML = "<h1>Alex Morgan</h1><p>Your profile. 12 posts.</p><button>Edit profile</button>";
  else if (at === "settings") main.innerHTML = "<h1>Settings</h1>" + a("Account", "account") + a("Privacy", "privacy") + a("Notifications", "alerts");
  else if (at === "privacy") main.innerHTML = "<h1>Privacy settings</h1><label><span id=pl>Private account</span> <button role=switch aria-checked=false aria-labelledby=pl>off</button></label>";
  else if (at.startsWith("find:")) main.innerHTML = "<h1>Results</h1>" + a("Harbour Kayak Club", "kayak");
  else if (at === "kayak") main.innerHTML = "<h1>Harbour Kayak Club</h1><p>Page. 240 followers.</p><button>Follow</button> <button>Join</button> <button>Connect</button>";
  else if (at === "new") main.innerHTML = `<h1>Create a page</h1><label>Page name <input id=n></label><label>Category <select id=c><option>Pick one<option>Bakery<option>Sports club</select></label>
    <p id=bl>Bio</p><div contenteditable=true role=textbox aria-labelledby=bl id=b></div><p><button id=make>Create page</button></p>`;
  else main.innerHTML = "<h1>" + at.replace(/[<&]/g, "") + "</h1>";
  wire(main);
  for (const b of main.querySelectorAll("button")) b.addEventListener("click", () => {
    if (b.id === "make") did("made " + [n.value, c.value, document.getElementById("b").innerText.trim()].join(" / "));
    else { did(b.innerText.trim() || "switch"); if (b.getAttribute("role") === "switch") b.setAttribute("aria-checked", "true"); }
  });
}
bar(); draw();
</script>"""


MISSED: list[str] = []  # stops a trip was sent to and did not reach


def click(words: str) -> Any:
    return act(lambda p: {"do": "click", "ref": ref(p, words)})


def look(words: str, then: Any) -> Any:
    """The next step, once the page it was shown has these words: a stop that wasn't reached
    fails here and not three steps later."""

    def step(page: str) -> Any:
        if words not in page.split("Page text:")[-1]:
            MISSED.append(words)
            return ("done", {"ok": False, "summary": f"Expected {words!r}: {page[-700:]}"})
        return then(page) if callable(then) else then

    return step


# How each site gets to each place: the clicks, from any of its pages.
WAYS: dict[str, dict[str, list[str]]] = {
    "feed": {"home": ['"Home"'], "profile": ['"Your profile"', '"Alex Morgan"'], "settings": ['"Your profile"', '"Settings & privacy"', '"Settings"'], "new": ['"Your profile"', '"Create page"']},
    "forum": {"home": ['"Home"'], "profile": ['"Alex Morgan"'], "settings": ['"Settings"'], "new": ['"Create page"']},
    "photo": {"home": ['"Home"'], "profile": ['"Profile"'], "settings": ['"Settings"'], "new": ['"New page"']},
    "work": {"home": ['"Home"'], "profile": ['"Me"', '"View profile"'], "settings": ['"Me"', '"Settings & Privacy"'], "new": ['"Me"', '"Create a page"']},
}


async def main(opts: argparse.Namespace) -> int:
    import uvicorn
    from build import build
    from playwright.async_api import async_playwright

    from conftest import FakeScreen
    from pyxi.companion.brain import Brain
    from pyxi.demo import DemoLLM
    from pyxi.hub import Hub
    from pyxi.server import create_app

    e2e.LIST = PAGE
    tmp = Path(tempfile.mkdtemp(prefix="pyxi-social-e2e-"))
    pages, port = Pages(), free_port()
    settings = PyxiSettings(_env_file=None, data_dir=tmp / ".pyxi", port=port, voice={"tts": "client"}, screen={"ambient_memory": False})
    brain = Brain(settings, Hub(), llm=DemoLLM(), screen=FakeScreen())
    brain._speak = lambda text, **kw: None  # type: ignore[method-assign]
    model = Script()
    brain._tab_llm = model
    cards, link = Cards(brain.hub), brain.browser
    may = {"yes": False}
    cards.answer = lambda c: c["action"].startswith("Let Pyxi click and type") or may["yes"]
    server = uvicorn.Server(uvicorn.Config(create_app(settings, demo=True, brain=brain, key="e2e-key"), host="127.0.0.1", port=port, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    await until(lambda: server.started, 20)
    ext = build("chrome", tmp / "extension", test_host="127.0.0.1")
    async with async_playwright() as pw:
        launch: dict[str, Any] = {
            "headless": not opts.headed, "viewport": {"width": 1100, "height": 760},
            "args": [f"--disable-extensions-except={ext}", f"--load-extension={ext}"],
        }
        try:
            ctx = await pw.chromium.launch_persistent_context(str(tmp / "profile"), channel="chromium", **launch)
        except Exception as exc:
            if "spawn" not in str(exc):
                raise
            exe = chromium_copy(Path(pw.chromium.executable_path))
            ctx = await pw.chromium.launch_persistent_context(str(tmp / "profile2"), executable_path=str(exe), **launch)
        try:
            worker = ctx.service_workers[0] if ctx.service_workers else await ctx.wait_for_event("serviceworker", timeout=20000)
            popup = await ctx.new_page()
            await popup.goto(f"chrome-extension://{worker.url.split('/')[2]}/popup.html")
            await popup.wait_for_selector("#pair:not([hidden])", timeout=10000)
            await popup.click("summary")
            await popup.fill("#port", str(port))
            await popup.fill("#code", link.new_code()["code"])
            await popup.click("#pair-form button")
            check("the browser is connected", await until(lambda: link.connected, 10))
            await popup.close()
            tab = await ctx.new_page()

            async def trip(skin: str, task: str, steps: list[Any], yes: bool = False) -> tuple[Any, list[str]]:
                """One task from the site's home page; its job and the cards it put up past the site's own."""
                await tab.goto(pages.url("/list") + f"?skin={skin}")
                await tab.evaluate("sessionStorage.clear()")
                await tab.reload()
                await tab.bring_to_front()
                cards.clear()
                MISSED.clear()
                may["yes"] = yes
                model.load(*steps)
                before = set(brain.jobs.jobs)
                note = await tabwork.handle(brain, "use_tab", {"task": task})
                assert note is None, note
                await until(lambda: set(brain.jobs.jobs) - before, 5)
                job = brain.jobs.jobs[(set(brain.jobs.jobs) - before).pop()]
                await until(lambda: job.status != "running" and brain._tab_operator is None, 60, 0.1)
                check(f"{skin}: every stop was reached ({task[:40]})", not MISSED, f"{MISSED} {job.summary}")
                return job, [c["action"] for c in cards.cards() if not c["action"].startswith("Let Pyxi click and type")]

            for skin in [opts.only] if opts.only else SKINS:
                way = {place: [click(w) for w in words] for place, words in WAYS[skin].items()}
                done = ("done", {"ok": True, "summary": "There."})

                job, asked = await trip(skin, "Go to settings, then the privacy page", [
                    *way["settings"], look("Privacy", click('"Privacy"')), look("Privacy settings", done)])
                been = await tab.evaluate("window.__been")
                check(f"{skin}: settings, then privacy", job.status == "done" and been[-2:] == ["settings", "privacy"], f"{job.status} {job.summary} {been}")
                check(f"{skin}: getting there asks nothing", not asked and not await tab.evaluate("window.__did"), str(asked))

                job, asked = await trip(skin, "Go to my profile, then back to the home page", [
                    *way["profile"], look("12 posts", way["home"][0]), look("Home feed", done)])
                been = await tab.evaluate("window.__been")
                check(f"{skin}: profile, then home", job.status == "done" and been[-2:] == ["profile", "home"] and not asked, f"{job.status} {job.summary} {been} {asked}")

                find = [act(lambda p: {"do": "type", "ref": ref(p, "Search"), "text": "Harbour Kayak Club", "enter": True}),
                        look("Results", click('link "Harbour Kayak Club"'))]
                job, asked = await trip(skin, "Open the Harbour Kayak Club page", [*find, look("240 followers", done)])
                check(f"{skin}: a page they name", job.status == "done" and not asked, f"{job.status} {job.summary} {asked}")

                for button in ("Follow", "Join", "Connect"):
                    job, asked = await trip(skin, f"Press {button} on the Harbour Kayak Club page", [*find, look("240 followers", click(f'"{button}"'))])
                    check(f"{skin}: {button} asks first, and a no is a no", len(asked) == 1 and not await tab.evaluate("window.__did"), str(asked))

                fill = [*way["new"], look("Create a page", act(
                    lambda p: {"do": "type", "ref": ref(p, '"Page name"'), "text": "Alex Bakes"},
                    lambda p: {"do": "select", "ref": ref(p, '"Category"'), "text": "Bakery"},
                    lambda p: {"do": "type", "ref": ref(p, '"Bio"'), "text": "Bread on Sundays."}))]
                # The nav's own "Create page" is on the page too: the form's button is the last one.
                last = act(lambda p: {"do": "click", "ref": ref("\n".join(reversed(p.splitlines())), 'button "Create page"')})
                job, asked = await trip(skin, "Help me make a page called Alex Bakes", [*fill, last])
                check(f"{skin}: the form opens and fills, and making it asks", len(asked) == 1 and "Create page" in asked[0] and not await tab.evaluate("window.__did"), f"{job.summary} {asked}")
                job, asked = await trip(skin, "Help me make a page called Alex Bakes", [*fill, last, done], yes=True)
                made = await tab.evaluate("window.__did")
                check(f"{skin}: a yes makes it, as filled in", made == ["made Alex Bakes / Bakery / Bread on Sundays."], str(made))

                job, asked = await trip(skin, "Make my account private", [*way["settings"], look("Privacy", click('"Privacy"')), look("Privacy settings", click('"Private account"'))])
                check(f"{skin}: a privacy switch asks before it flips", len(asked) == 1 and not await tab.evaluate("window.__did"), str(asked))
        finally:
            await ctx.close()
    server.should_exit = True
    await asyncio.wait([serving], timeout=10)
    pages.server.shutdown()
    failed = [name for name, ok, _ in e2e.RESULTS if not ok]
    print(f"{len(e2e.RESULTS) - len(failed)} of {len(e2e.RESULTS)} checks passed" + (f"; FAILED: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Made-up social sites, got around in a real browser.")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--only", choices=SKINS, help="one of the sites, to run the four side by side")
    sys.exit(asyncio.run(main(parser.parse_args())))
