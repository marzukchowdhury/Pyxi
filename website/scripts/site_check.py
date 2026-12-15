"""Check the built site, every page, at a desktop and a phone width.

    npm run build
    npx vite preview --port 5195 --strictPort          (in another terminal)
    ..\\.venv\\Scripts\\python scripts/site_check.py [http://[::1]:5195]

Looks only; changes nothing. For every page: that its clean address answers with that page, console
errors, failed requests, sideways overflow, noindex and canonical, links and buttons with no name,
and that every internal link and every file a page asks for is in dist/. Then the things that
move: the 3D stage, the heart clip and the film with sound, lights off, the Ctrl + Alt bar, the
receipt, the changelog's headings, the plan pressed on the pricing page reaching /signed-in, and the
account page signed out and (with a made-up server) signed in.
Also reads dist/sitemap.xml and looks through dist/ and the sources for addresses that must not ship,
and reads what the built pages promise about plans (the trial, what every plan has, the tastes).
Screenshots go to .shots/site/. Exits 1 if anything failed.

It uses the installed Edge or Chrome when there is one, because the film is H.264, which
Playwright's own Chromium cannot play.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

from playwright.async_api import async_playwright

SITE = Path(__file__).resolve().parents[1]
DIST = SITE / "dist"
OUT = SITE / ".shots" / "site"
BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://[::1]:5195").rstrip("/")
CFG = json.loads((SITE / "site.config.json").read_text(encoding="utf-8"))

PAGES = ["index", "features", "team", "pricing", "faq", "download", "privacy", "terms", "changelog"]
HIDDEN = ["404", "account", "signed-in", "welcome", "billing-cancelled"]
SIZES = {"desktop": (1440, 900), "phone": (390, 844)}
API = CFG["apiUrl"]
GITHUB = "https://api.github.com/**"
bad: list[str] = []


def fail(msg: str) -> None:
    bad.append(msg)
    print("   FAIL", msg)


async def latest(route) -> None:
    """Every page asks GitHub for the newest release, to show its version and size. This check
    answers in GitHub's place with what site.config.json says, so it never leans on GitHub (which
    turns away an address that asks more than 60 times an hour)."""
    size = int(CFG["downloadSize"].split()[0]) * 2**20
    body = {"tag_name": "v" + CFG["version"], "assets": [{"name": CFG["downloadFile"], "size": size}]}
    await route.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"}, body=json.dumps(body))


async def fresh(browser, **kw):
    page = await browser.new_page(**kw)
    await page.route(GITHUB, latest)
    return page


async def newest(browser) -> None:
    """The version and size on a page follow GitHub's newest release, and stay as built when it will not say."""
    read = "({ v: [...document.querySelectorAll('[data-version]')].map(e => e.textContent), s: [...document.querySelectorAll('[data-size]')].map(e => e.textContent) })"
    for label, status, body in (
        ("a newer release", 200, {"tag_name": "v9.8.7", "assets": [{"name": CFG["downloadFile"], "size": 200 * 2**20}]}),
        ("GitHub says no (403)", 403, {"message": "rate limit"}),
    ):
        page = await browser.new_page(viewport={"width": 1440, "height": 900})
        await page.route(GITHUB, lambda route, *_, status=status, body=body: route.fulfill(status=status, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"}, body=json.dumps(body)))
        await page.goto(BASE + "/download", wait_until="load")
        await page.wait_for_timeout(1200)
        got = await page.evaluate(read)
        print(f"   {label}: versions {sorted(set(got['v']))} in {len(got['v'])} places, sizes {sorted(set(got['s']))} in {len(got['s'])} places")
        want_v, want_s = ("9.8.7", "200 MB") if status == 200 else (CFG["version"], CFG["downloadSize"])
        if set(got["v"]) != {want_v} or set(got["s"]) != {want_s}:
            fail(f"version and size with {label}: {got}")
        await page.close()


CHECK = """() => {
  const out = {};
  out.page = document.body.dataset.page;
  out.title = document.title;
  out.h1 = [...document.querySelectorAll('h1')].map(h => h.textContent.trim());
  out.noindex = !!document.querySelector('meta[name=robots][content*=noindex]');
  out.canonical = (document.querySelector('link[rel=canonical]') || {}).href || '';
  out.og = ['og:title','og:description','og:url','og:image'].filter(p => !document.querySelector(`meta[property="${p}"]`));
  out.overflow = document.documentElement.scrollWidth - innerWidth;
  const wide = [];
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.right > innerWidth + 2 && getComputedStyle(el).position !== 'fixed' && !el.closest('[aria-hidden=true]')) {
      let p = el.parentElement, clipped = false;
      while (p && p !== document.body) { const o = getComputedStyle(p).overflowX; if (o !== 'visible') { clipped = true; break; } p = p.parentElement; }
      if (!clipped) wide.push((el.className || el.tagName).toString().slice(0, 40) + ' +' + Math.round(r.right - innerWidth));
    }
  }
  out.wide = [...new Set(wide)].slice(0, 6);
  out.imgs = [...document.images].filter(i => i.complete && i.naturalWidth === 0 && i.loading !== 'lazy').map(i => i.getAttribute('src'));
  out.noAlt = [...document.images].filter(i => !i.hasAttribute('alt')).length;
  // A name is the label, or the words inside (whether or not they are showing now), or a picture's alt.
  const name = b => (b.getAttribute('aria-label') || '').trim() || (b.textContent || '').trim() || b.title || (b.querySelector('img[alt]:not([alt=""])') || {}).alt || '';
  const tell = b => (b.tagName.toLowerCase() + '.' + (b.className || '').toString().split(' ')[0] + ' in ' + ((b.closest('[id]') || {}).id || '?'));
  const all = [...document.querySelectorAll('button, a[href], [role=button], input, select, textarea, summary')];
  out.controls = all.length;
  out.unnamed = all.filter(b => !/^(INPUT|SELECT|TEXTAREA)$/.test(b.tagName) && !name(b)).map(tell);
  out.unlabelled = all.filter(b => /^(INPUT|SELECT|TEXTAREA)$/.test(b.tagName) && !b.getAttribute('aria-label') && !(b.id && document.querySelector(`label[for="${b.id}"]`))).map(tell);
  // The earlier audit's test: no words showing right now. These are named, but hidden until their step.
  out.silentNow = all.filter(b => !/^(INPUT|SELECT|TEXTAREA)$/.test(b.tagName) && name(b) && !(b.innerText || '').trim() && !b.getAttribute('aria-label')).map(b => tell(b) + ' "' + name(b).slice(0, 24) + '"');
  // one of those that could still take the keyboard while it shows nothing would be a real fault
  out.hiddenButFocusable = all.filter(b => { const cs = getComputedStyle(b); const r = b.getBoundingClientRect();
    return (cs.opacity === '0' || r.width === 0) && cs.visibility !== 'hidden' && cs.display !== 'none' && b.tabIndex >= 0 && !b.closest('[inert], details:not([open]) > :not(summary), [hidden]') && b.checkVisibility && b.checkVisibility({ checkOpacity: false, checkVisibilityCSS: true }) && cs.opacity === '0'; }).map(tell);
  const refs = new Set();
  for (const el of document.querySelectorAll('[src], [href], [poster], [data-src], [srcset]')) {
    for (const a of ['src', 'href', 'poster', 'data-src']) { const v = el.getAttribute(a); if (v) refs.add(v); }
    const ss = el.getAttribute('srcset'); if (ss) ss.split(',').forEach(s => refs.add(s.trim().split(' ')[0]));
  }
  out.refs = [...refs];
  out.dash = /[\\u2014\\u2013]/.test(document.body.innerText);
  return out;
}"""


def in_dist(ref: str) -> bool:
    """Is this address something the built site serves? (Vercel: /pricing is pricing.html.)"""
    path = ref.split("#")[0].split("?")[0]
    if path in ("", "/"):
        return True
    f = DIST / path.lstrip("/")
    return f.is_file() or (DIST / (path.lstrip("/") + ".html")).is_file()


async def look(browser, name: str, size: str) -> dict:
    w, h = SIZES[size]
    ctx = await browser.new_context(viewport={"width": w, "height": h}, is_mobile=w < 500, has_touch=w < 500)
    await ctx.route(GITHUB, latest)
    page = await ctx.new_page()
    errs: list[str] = []
    failed: list[str] = []
    page.on("console", lambda m: errs.append(m.text[:160]) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append("pageerror " + str(e)[:160]))
    page.on("response", lambda r: failed.append(f"{r.status} {r.url[-70:]}") if r.status >= 400 else None)
    page.on("requestfailed", lambda r: failed.append(f"failed {r.url[-70:]}") if r.url.startswith(BASE) and not r.url.endswith((".mp4", ".webm")) else None)
    if name == "account":
        # the real server does not answer a page served from this address: stand in for it, switched off
        await page.route(API + "/**", lambda route: route.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"}, body='{"sign_in": false}'))
    path = "/" if name == "index" else f"/{name}"
    resp = await page.goto(BASE + path + "?motion=1", wait_until="load")
    await page.wait_for_timeout(1200)
    # walk down the page so everything that waits to be seen has been seen
    height = await page.evaluate("document.documentElement.scrollHeight")
    for y in range(0, height, h):
        await page.evaluate(f"window.scrollTo(0, {y})")
        await page.wait_for_timeout(250)
    await page.wait_for_timeout(1500)
    r = await page.evaluate(CHECK)
    r["status"] = resp.status
    r["errors"] = errs
    r["failed"] = failed
    OUT.mkdir(parents=True, exist_ok=True)
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(300)
    await page.screenshot(path=str(OUT / f"{name}-{size}.png"), full_page=True)
    await ctx.close()
    return r


async def pages(browser) -> None:
    print("== every page, at 1440 and 390")
    for name in PAGES + HIDDEN:
        for size in SIZES:
            r = await look(browser, name, size)
            tag = f"{name} {SIZES[size][0]}"
            if r["status"] != 200 or r["page"] != name:
                fail(f"{tag}: answered {r['status']} with page {r['page']!r}")
            if r["errors"]:
                fail(f"{tag}: console errors {r['errors'][:3]}")
            if r["failed"]:
                fail(f"{tag}: failed requests {r['failed'][:4]}")
            if r["overflow"] > 0 or r["wide"]:
                fail(f"{tag}: sideways overflow {r['overflow']} {r['wide']}")
            if r["imgs"] or r["noAlt"]:
                fail(f"{tag}: broken images {r['imgs']}, {r['noAlt']} with no alt")
            if r["unnamed"] or r["unlabelled"]:
                fail(f"{tag}: no accessible name: {r['unnamed'] + r['unlabelled']}")
            if r["hiddenButFocusable"]:
                fail(f"{tag}: invisible but takes the keyboard: {r['hiddenButFocusable']}")
            if r["dash"]:
                fail(f"{tag}: a long dash in the copy")
            if len(r["h1"]) != 1:
                fail(f"{tag}: {len(r['h1'])} h1s")
            hidden = name in HIDDEN
            if r["noindex"] != hidden:
                fail(f"{tag}: noindex is {r['noindex']}")
            want = "" if hidden else CFG["siteUrl"] + ("/" if name == "index" else f"/{name}")
            if r["canonical"] != want:
                fail(f"{tag}: canonical is {r['canonical']!r}, not {want!r}")
            if not hidden and r["og"]:
                fail(f"{tag}: missing {r['og']}")
            missing = sorted(x for x in r["refs"] if x.startswith("/") and not x.startswith("//") and not in_dist(x))
            if missing:
                fail(f"{tag}: not in dist: {missing}")
            odd = sorted(x for x in r["refs"] if not x.startswith(("/", "#", "http", "mailto:", "data:")))
            if odd:
                fail(f"{tag}: an address that is not from the root: {odd}")
            if size == "desktop":
                print(f"   {name}: {r['status']} | {r['title']!r} | h1 {r['h1']} | noindex {r['noindex']} | {r['controls']} controls, unnamed {len(r['unnamed'])}, named but not showing now {len(r['silentNow'])}")
                if r["silentNow"]:
                    print("      not showing now:", sorted(set(r["silentNow"]))[:12])
            print(f"      {SIZES[size][0]}: overflow {r['overflow']} | errors {len(r['errors'])} | failed {len(r['failed'])}")


async def stage(browser, name: str) -> None:
    page = await fresh(browser, viewport={"width": 1440, "height": 900})
    errs: list[str] = []
    page.on("console", lambda m: errs.append(m.text[:160]) if m.type in ("error", "warning") and "3D" in m.text else None)
    await page.goto(BASE + ("/" if name == "index" else f"/{name}") + "?motion=1", wait_until="load")
    await page.locator("#b3").scroll_into_view_if_needed()
    # it opens on the RAM guide: a page of its own (film2/ram.html) in a frame, drawn live
    try:
        await page.wait_for_selector("#b3.is-ram.is-live", timeout=20000)
        frame = next(f for f in page.frames if f.url.endswith("/film2/ram.html"))
        await frame.wait_for_selector("canvas#gl", timeout=20000)
    except Exception as e:
        fail(f"{name}: the RAM guide did not load in its frame ({type(e).__name__} {errs})")
        await page.close()
        return
    await page.wait_for_timeout(2500)
    ram = await frame.evaluate("({ w: document.getElementById('gl').width, h: document.getElementById('gl').height })")
    before = await page.evaluate("({ steps: document.querySelectorAll('#b3 .b3-steps li').length, first: (document.querySelector('#b3 .b3-steps li') || {}).textContent, no3d: document.getElementById('b3').className })")
    before["w"] = f"RAM frame canvas {ram['w']}x{ram['h']}"
    await page.locator("#b3 .b3-stage").screenshot(path=str(OUT / f"stage-{name}-ram.png"))
    # another model: three.js and the model are fetched, and the canvas appears in .b3-view
    await page.locator('#b3 .b3-tabs button[data-model="engine"]').click()
    try:
        await page.wait_for_selector("#b3 .b3-view canvas", timeout=20000)
    except Exception:
        fail(f"{name}: no canvas in .b3-view after pressing A car engine ({errs})")
        await page.close()
        return
    await page.wait_for_timeout(5000)
    after = await page.evaluate("({ pressed: document.querySelector('#b3 .b3-tabs button[data-model=engine]').getAttribute('aria-pressed'), ram: document.querySelector('#b3 .b3-tabs button[data-model=ram]').getAttribute('aria-pressed'), steps: document.querySelectorAll('#b3 .b3-steps li').length, first: (document.querySelector('#b3 .b3-steps li') || {}).textContent, cls: document.getElementById('b3').className, ask: document.querySelector('#b3 .b3-ask-text').textContent })")
    await page.locator("#b3 .b3-stage").screenshot(path=str(OUT / f"stage-{name}.png"))
    print(f"   {name}: {before['w']}, class {before['no3d']!r}, {before['steps']} steps; after pressing A car engine: .b3-view canvas there, pressed {after['pressed']}, {after['steps']} steps, first {str(after['first'])[:50]!r}, class {after['cls']!r} (picture: .shots/site/stage-{name}.png)")
    if "is-no3d" in after["cls"] or after["pressed"] != "true" or after["ram"] != "false" or not after["steps"] or after["first"] == before["first"]:
        fail(f"{name}: the model tab did not switch: {before} -> {after}")
    await page.close()


async def playing(page, sel: str) -> dict:
    return await page.evaluate(
        "(s) => { const v = document.querySelector(s); return { paused: v.paused, muted: v.muted, volume: v.volume, controls: v.controls, t: v.currentTime, src: v.currentSrc.split('/').pop(), sound: v.webkitAudioDecodedByteCount || 0, err: v.error && v.error.message }; }",
        sel,
    )


async def clips(browser) -> None:
    page = await fresh(browser, viewport={"width": 1440, "height": 900})
    await page.goto(BASE + "/features?motion=1", wait_until="load")
    for label, box in (("the heart clip", "#diagram-clip"), ("the film", "#film")):
        await page.locator(box).scroll_into_view_if_needed()
        await page.wait_for_timeout(600)
        idle = await playing(page, f"{box} video")
        await page.locator(f"{box} .clip-play").click()
        await page.wait_for_timeout(4000)
        v = await playing(page, f"{box} video")
        hidden = await page.evaluate("(s) => document.querySelector(s).hidden", f"{box} .clip-play")
        print(f"   {label}: before the press paused {idle['paused']} at {idle['t']}; after: {v}, button hidden {hidden}")
        if not idle["paused"] or v["paused"] or v["muted"] or v["volume"] <= 0 or not v["controls"] or v["t"] < 1 or v["sound"] <= 0 or not hidden:
            fail(f"{label} did not play with sound and controls from its button: {v}")
        await page.evaluate("(s) => document.querySelector(s).pause()", f"{box} video")
    track = await page.evaluate("(() => { const t = document.querySelector('#diagram-clip track'); return { state: t.readyState, cues: t.track.cues ? t.track.cues.length : 0 }; })()")
    print(f"   the heart clip's captions: {track}")
    if track["cues"] < 1:
        fail(f"the heart clip's captions did not load: {track}")
    home = await fresh(browser, viewport={"width": 1440, "height": 900})
    await home.goto(BASE + "/", wait_until="load")
    on_home = await home.evaluate("({ film: !!document.getElementById('film'), words: document.body.textContent.includes('Eighty seconds') })")
    print(f"   the film on the home page: {on_home}")
    if on_home["film"] or on_home["words"]:
        fail("the film section is still on the home page")
    await home.close()
    await page.close()


async def lights_and_bar(browser) -> None:
    ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
    await ctx.route(GITHUB, latest)
    page = await ctx.new_page()
    await page.goto(BASE + "/?motion=1", wait_until="load")
    look = "({ lights: document.documentElement.dataset.lights || 'on', bg: getComputedStyle(document.body).backgroundColor, pressed: document.querySelector('.lights').getAttribute('aria-pressed'), kept: localStorage.getItem('pyxi-lights') })"
    a = await page.evaluate(look)
    await page.locator(".lights").click()
    await page.wait_for_timeout(500)
    b = await page.evaluate(look)
    await page.screenshot(path=str(OUT / "lights-off.png"))
    await page.goto(BASE + "/pricing", wait_until="load")  # the choice follows to the next page
    c = await page.evaluate(look)
    await page.locator(".lights").click()
    d = await page.evaluate(look)
    print(f"   lights: start {a}\n           off {b}\n           next page {c}\n           on again {d}")
    if not (a["lights"] == "on" and b["lights"] == "off" and b["bg"] != a["bg"] and b["pressed"] == "true" and b["kept"] == "off" and c["lights"] == "off" and c["pressed"] == "true" and d["lights"] == "on" and d["kept"] is None):
        fail("the lights switch did not behave")

    for name in ("index", "features", "pricing"):
        await page.goto(BASE + ("/" if name == "index" else f"/{name}") + "?motion=1", wait_until="load")
        await page.keyboard.down("Control")
        await page.keyboard.down("Alt")
        await page.wait_for_timeout(700)
        held = await page.evaluate("(() => { const b = document.querySelector('.heard'); return b ? { on: b.classList.contains('on'), top: Math.round(b.getBoundingClientRect().top), text: b.querySelector('.heard-line span').textContent } : null; })()")
        await page.keyboard.up("Alt")
        await page.keyboard.up("Control")
        await page.wait_for_timeout(500)
        let_go = await page.evaluate("(() => { const b = document.querySelector('.heard'); return b ? { answered: b.classList.contains('answered'), mode: b.querySelector('.mode').textContent, text: b.querySelector('.heard-line span').textContent } : null; })()")
        if name == "index":
            await page.screenshot(path=str(OUT / "ctrl-alt.png"))
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(400)
        gone = await page.evaluate("!document.querySelector('.heard').classList.contains('on')")
        print(f"   Ctrl + Alt on {name}: held {held}; let go {let_go}; Esc hides {gone}")
        if not (held and held["on"] and let_go and let_go["answered"] and let_go["mode"] in ("Shows", "Tells", "Does") and len(let_go["text"]) > 20 and gone):
            fail(f"the Ctrl + Alt bar did not behave on {name}")
    await ctx.close()


async def receipt_and_changelog(browser) -> None:
    for w in (1440, 1100, 901, 900, 600, 420, 390, 360, 320):
        page = await fresh(browser, viewport={"width": w, "height": 900})
        await page.goto(BASE + "/", wait_until="load")
        await page.locator(".rc").scroll_into_view_if_needed()
        r = await page.evaluate(
            """() => { const rc = document.querySelector('.rc'); const cs = getComputedStyle(rc);
              const inner = rc.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
              const out = [];
              const gap = el => parseFloat(getComputedStyle(el).columnGap) || 0;
              for (const el of rc.querySelectorAll('.rc-total, dl div')) {
                const need = [...el.children].reduce((n, c) => n + c.offsetWidth, 0) + gap(el);
                const spill = [...el.children].some(c => c.scrollWidth > c.clientWidth + 1 && c.clientWidth > 0);
                if (need > el.clientWidth + 1 || el.scrollWidth > el.clientWidth + 1 || el.offsetWidth > Math.ceil(inner) + 1 || spill) out.push(el.textContent.trim().slice(0, 30) + ' needs ' + Math.round(need) + ' of ' + el.clientWidth);
              }
              for (const el of rc.querySelectorAll('.rc-ask, .rc-foot, header')) if (el.scrollWidth > el.clientWidth + 1) out.push(el.textContent.trim().slice(0, 30) + ' needs ' + el.scrollWidth + ' of ' + el.clientWidth);
              const cost = [...rc.querySelectorAll('.rc-total')].pop();
              const used = [...cost.children].reduce((n, c) => n + c.offsetWidth, 0) + gap(cost);
              return { inner: Math.round(inner), over: out, cost: cost.innerText.replace(/\\n/g, ' / '), costH: cost.offsetHeight, spare: Math.round(cost.clientWidth - used) }; }"""
        )
        print(f"   receipt at {w}: paper {r['inner']}px inside; Cost line {r['cost']!r}, {r['costH']}px tall, {r['spare']}px to spare; too wide: {r['over']}")
        if r["over"]:
            fail(f"receipt at {w}: wider than the paper: {r['over']}")
        if w in (1440, 390):
            await page.locator(".rc").screenshot(path=str(OUT / f"receipt-{w}.png"))
        await page.close()
    page = await fresh(browser, viewport={"width": 1440, "height": 900})
    await page.goto(BASE + "/changelog", wait_until="load")
    c = await page.evaluate("({ h1: [...document.querySelectorAll('h1')].map(h => h.textContent.trim()), h2: [...document.querySelectorAll('main h2')].map(h => h.textContent.trim()), h3: document.querySelectorAll('main h3').length, rows: document.querySelectorAll('.cl-row').length, sizes: [...document.querySelectorAll('.cl-what h2')].slice(0, 2).map(h => getComputedStyle(h).fontSize) })")
    print(f"   changelog: h1 {c['h1']}; {len(c['h2'])} h2s, first three {c['h2'][:3]}; h3s {c['h3']}; {c['rows']} earlier rows; release title sizes {c['sizes']}")
    if c["h1"] != ["What's new"] or c["h2"][0] != "Replies start sooner." or c["h3"]:
        fail(f"changelog headings: {c['h1']} {c['h2'][:2]}")
    await page.close()


async def pick(browser) -> None:
    """Press a plan on the pricing page; /signed-in, opened the way the app opens it, hands it to the
    app's own small server on this PC (a made-up port here: only where it tries to go is read)."""
    ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
    await ctx.route(GITHUB, latest)
    page = await ctx.new_page()
    went: list[str] = []
    await page.route("http://127.0.0.1:*/**", lambda route: (went.append(route.request.url), route.fulfill(status=200, content_type="text/html", body="<title>back in the app</title>"))[1])
    key = "k" * 24
    await page.goto(BASE + "/signed-in#p=49152&k=" + key, wait_until="load")
    await page.wait_for_timeout(1500)
    none = list(went)
    await page.goto(BASE + "/pricing", wait_until="load")
    await page.locator('.switch button[data-period="year"]').click()
    prices = await page.evaluate("[...document.querySelectorAll('.plan .price')].map(p => p.innerText.replace(/\\s+/g, ' '))")
    await page.locator('.plan[data-plan="max"] a.btn').click()
    await page.wait_for_load_state("load")
    kept = await page.evaluate("localStorage.getItem('pyxi.pick')")
    landed = page.url
    went.clear()
    await page.goto(BASE + "/signed-in#p=49152&k=" + key, wait_until="load")
    await page.wait_for_timeout(1500)
    plain = await ctx.new_page()
    await plain.goto(BASE + "/signed-in", wait_until="load")
    await plain.wait_for_timeout(800)
    stays = await plain.evaluate("document.querySelector('h1').textContent")
    print(f"   no plan pressed: /signed-in goes to {none}\n   yearly prices {prices}; pressing Max lands on {landed} and keeps {kept}\n   then /signed-in goes to {went}\n   opened without the app's address it stays: {stays!r}")
    if not (len(none) == 1 and "plan=none&yearly=0" in none[0] and len(went) == 1 and "plan=max&yearly=1" in went[0] and went[0].startswith("http://127.0.0.1:49152/pick?") and landed.endswith("/download") and stays == "You're signed in."):
        fail("the plan pressed on the pricing page did not reach /signed-in")
    if prices != ["$7.50 a month save $1.50 a month", "$15 a month save $4 a month", "$39 a month save $10 a month"]:
        fail(f"yearly prices are {prices}")
    await ctx.close()


async def account(browser) -> None:
    """Signed out against the real server (which will not answer this address), then with a made-up
    server and a made-up Google button, to see the sign-in card and the plans without signing in."""
    page = await fresh(browser, viewport={"width": 1440, "height": 900})
    asked: list[str] = []
    page.on("request", lambda r: asked.append(f"{r.method} {r.url}") if not r.url.startswith(BASE) else None)
    await page.goto(BASE + "/account", wait_until="load")
    await page.wait_for_timeout(6000)
    state = "({ cards: ['acct-wait','acct-off','acct-in','acct-you'].filter(id => !document.getElementById(id).hidden), shown: [...document.querySelectorAll('.acct-card')].filter(c => !c.hidden).map(c => c.innerText.trim()), ids: [...document.querySelectorAll('main [id]')].map(e => e.id), bodyClass: document.body.className, api: document.body.dataset.api })"
    out = await page.evaluate(state)
    out["requests"] = asked
    (OUT / "account-signed-out.json").write_bytes(json.dumps(out, indent=1).encode())
    print(f"   signed out, real server: card {out['cards']}, words {out['shown']}, asked {asked}")
    await page.close()

    for w in (1440, 390):
        page = await fresh(browser, viewport={"width": w, "height": 900})
        cors = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*"}
        acct = {"email": "someone@example.com", "status": "trial", "plan": "pro", "trial_ends_at": "2026-12-07T00:00:00Z"}

        async def api(route):
            url = route.request.url
            if route.request.method == "OPTIONS":
                return await route.fulfill(status=204, headers=cors)
            if url.endswith("/api/config"):
                body = {"sign_in": True, "google_web_client_id": "made-up.apps.example"}
            elif url.endswith("/api/auth/web"):
                body = {"token": "made-up", "account": acct}
            else:
                body = {}
            await route.fulfill(status=200, content_type="application/json", headers=cors, body=json.dumps(body))

        await page.route(API + "/**", api)
        gsi = "window.google = { accounts: { id: { initialize(o) { window.__cb = o.callback; }, renderButton(el, o) { el.innerHTML = '<button type=button style=\"height:44px;padding:0 20px;border-radius:99px;background:#111;color:#fff;border:0\">Continue with Google (stand-in)</button>'; window.__opts = o; }, disableAutoSelect() {} } } };"
        await page.route("https://accounts.google.com/**", lambda route: route.fulfill(status=200, content_type="text/javascript", body=gsi))
        await page.goto(BASE + "/account", wait_until="load")
        await page.wait_for_selector("#acct-in:not([hidden])", timeout=8000)
        await page.screenshot(path=str(OUT / f"account-sign-in-{w}.png"), full_page=True)
        await page.evaluate("window.__cb({ credential: 'made-up' })")
        await page.wait_for_selector("#acct-you:not([hidden])", timeout=8000)
        you = await page.evaluate("({ email: document.getElementById('acct-email').textContent, plan: document.getElementById('acct-plan').textContent, plans: [...document.querySelectorAll('.acct-plan')].map(p => p.innerText.replace(/\\n/g, ' | ')), overflow: document.documentElement.scrollWidth - innerWidth })")
        await page.screenshot(path=str(OUT / f"account-plans-{w}.png"), full_page=True)
        await page.locator('.acct-bill button[data-bill="year"]').click()
        yearly = await page.evaluate("[...document.querySelectorAll('.acct-price')].map(p => p.innerText.replace(/\\n/g, ' | '))")
        await page.locator("#acct-out").click()
        await page.wait_for_selector("#acct-in:not([hidden])", timeout=8000)
        print(f"   made-up server at {w}: sign-in card shown, then {you}; yearly {yearly}; sign out returns to the sign-in card")
        if you["overflow"] > 0 or len(you["plans"]) != 3:
            fail(f"account at {w}: {you}")
        await page.close()


def files() -> None:
    print("== dist and the sources")
    sm = (DIST / "sitemap.xml").read_text(encoding="utf-8")
    locs = re.findall(r"<loc>(.*?)</loc>", sm)
    want = [CFG["siteUrl"] + ("/" if p == "index" else f"/{p}") for p in PAGES]
    print("   sitemap:", locs)
    if sorted(locs) != sorted(want):
        fail(f"sitemap lists {locs}")
    robots = (DIST / "robots.txt").read_text(encoding="utf-8")
    if f"Sitemap: {CFG['siteUrl']}/sitemap.xml" not in robots:
        fail("robots.txt does not name the sitemap")
    built = sorted(f.stem for f in DIST.glob("*.html"))
    if built != sorted(PAGES + HIDDEN):
        fail(f"dist has pages {built}")
    print("   pages in dist:", built)
    # (the app's own data folder is also called .pyxi, %APPDATA%\Pyxi\.pyxi, and the policy says so: that is not this)
    never = re.compile(r"/drafts/|drafts/d|\.pyxi[/\\]|[A-Za-z]:\\+Users|[A-Za-z]:/Users|/Users/[A-Za-z]|localhost:5191")
    hits = []
    text = (".html", ".js", ".css", ".json", ".xml", ".txt", ".vtt", ".webmanifest", ".py", ".md")
    where = [DIST, SITE / "site", SITE / "src", SITE / "content", SITE / "public"] + sorted(SITE.glob("*.html")) + [SITE / "vite.config.js", SITE / "vercel.json", SITE / "site.config.json", SITE / "scripts" / "site_check.py"]
    for root in where:
        for f in [root] if root.is_file() else root.rglob("*"):
            if not f.is_file() or f.suffix not in text or "__pycache__" in f.parts or f.name in ("ask.html", "why.html"):
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
                for m in never.finditer(line):
                    if f.name == "site_check.py":
                        continue
                    hits.append(f"{f.relative_to(SITE)}:{i}: {line[max(0, m.start() - 40) : m.end() + 30].strip()}")
    for h in hits[:20]:
        print("   ", h)
    if hits:
        fail(f"{len(hits)} addresses that must not ship")
    else:
        print("   no /drafts/, drafts/d, .pyxi/ folder, Windows user path or dev-server address in dist/ or the sources")


def offer() -> None:
    """What the pages promise about plans. Every plan has the heart of Pyxi, Google's voices
    included; 3D models, routines and integrations beyond Google come with Pro and Max; the trial
    and Starter get one taste of each. No page may still say the trial is Pro, that every plan
    does everything, or that Google's voices are a taste or need Pro."""
    print("== the offer, as the pages state it")
    words = lambda name: re.sub(r"\s+", " ", html_text((DIST / f"{name}.html").read_text(encoding="utf-8")))  # noqa: E731
    old = re.compile(r"(trial|days) of Pro\b|does everything|only thing that differs|differ only in|differ in one thing|Most popular|15 spoken lines|lines in Google's voices|add Google's voices|add four things|taste of each of the four", re.I)
    for name in PAGES + HIDDEN:
        for m in old.finditer(words(name)):
            fail(f"{name}: still says {m.group(0)!r}")
    js = " ".join(f.read_text(encoding="utf-8", errors="replace") for f in (DIST / "assets").glob("*.js") if f.stat().st_size < 400_000)
    for m in old.finditer(js):
        fail(f"a script still says {m.group(0)!r}")
    pricing = words("pricing")
    must = {
        "pricing": ["Try Pyxi free for 7 days", "In every plan", "Comes with Pro and Max", "add three things", "Google's voices are in every plan", "your first build", "one routine, for its first three runs", "one connection, for 48 hours", "A taste is yours once", "$9", "$19", "$49", "$90", "$180", "$468"],
        "index": ["Try Pyxi free for 7 days", "speaks in Google's voices", "the trial and Starter include a taste of each"],
        "faq": ["What do I get in the trial?", "What is a taste?", "What happens when a taste runs out?"],
        "terms": ["answers spoken in Google's voices", "Some features need Pro or Max", "A taste is one-time."],
    }
    for name, wants in must.items():
        text = words(name)
        for want in wants:
            if want not in text:
                fail(f"{name}: does not say {want!r}")
    raw = (DIST / "pricing.html").read_text(encoding="utf-8")
    plans = re.findall(r'class="tile plan[^"]*" data-plan="(\w+)"', raw)
    rows = len(re.findall(r'<span class="sip">', raw))
    print(f"   pricing: plans {plans}, {rows} tasted features in the table, {len(pricing)} characters of text")
    in_every = raw.split("Comes with Pro and Max", 1)[0]
    if "<th scope=\"row\">Google's voices" not in in_every:
        fail("pricing: Google's voices are not listed under In every plan")
    if plans != ["starter", "pro", "max"] or rows != 3:
        fail(f"pricing: plans {plans}, tasted rows {rows}")


def html_text(page: str) -> str:
    """A page's words: tags out, entities read."""
    import html as _html

    body = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S)
    return _html.unescape(re.sub(r"<[^>]+>", " ", body))


async def main() -> None:
    files()
    offer()
    async with async_playwright() as p:
        browser = None
        for channel in ("msedge", "chrome", None):
            try:
                browser = await p.chromium.launch(channel=channel, args=["--autoplay-policy=no-user-gesture-required"])
                print("browser:", channel or "Playwright's Chromium (no H.264: the film check will fail)")
                break
            except Exception:
                continue
        await pages(browser)
        print("== the version and size shown")
        await newest(browser)
        print("== the 3D stage")
        for name in ("index", "features"):
            await stage(browser, name)
        print("== clips with sound")
        await clips(browser)
        print("== lights off, and hold Ctrl + Alt")
        await lights_and_bar(browser)
        print("== the receipt and the changelog")
        await receipt_and_changelog(browser)
        print("== the plan pressed on the pricing page")
        await pick(browser)
        print("== the account page")
        await account(browser)
        await browser.close()
    print(f"\n{len(bad)} failed" if bad else "\nall passed")
    for b in bad:
        print("  -", b)
    sys.exit(1 if bad else 0)


asyncio.run(main())
