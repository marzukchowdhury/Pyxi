"""Builds the pages of Pyxi's website: site/pages/*.html (page bodies) -> website/*.html.

    cd website
    ..\\.venv\\Scripts\\python site/build.py           write the pages
    ..\\.venv\\Scripts\\python site/build.py --check   change nothing; exit 1 if a page is out of date

The pages it writes are Vite's entry pages and are committed, because Vercel runs only
"npm run build" (no Python). Never edit website/*.html by hand: change the source here and run this.
Needs markdown-it-py (in the repo's venv).

Each body starts with comment lines:
    <!-- title: .. -->   the page title (needed)
    <!-- desc: .. -->    the description (left out of the page when missing)
    <!-- end: .. -->     the closing call's headline, or "none"
    <!-- robots: noindex -->          a page search engines should skip (also kept out of the sitemap)
    <!-- body: class=".." -->         extra attributes for <body>
    <!-- head --> .. <!-- /head -->   extra lines for <head>, before the site's script

Shorthand in a body: {{said: ..}}, {{said-small: ..}}, {{said-plain: ..}}, {{clip: name | what it shows}},
{{mic: line|line}}, {{scene: name}}, {{spark}}, {{stage}}, {{anatomy}}, {{try}}, {{receipt}}, {{wave}}, {{icon}}.

Values that change between releases are NOT written into the pages. {{dl}}, {{file}}, {{version}},
{{size}} and {{email}} become the {{downloadUrl}}, {{downloadFile}}, {{version}}, {{downloadSize}} and
{{contactEmail}} that vite.config.js fills from site.config.json at every build, the same as
{{siteUrl}} and {{apiUrl}}. So a new version number needs no run of this script (a new changelog
entry does: see more.py).

The privacy policy and the terms are docs/PRIVACY.md and docs/TERMS.md. This script copies them to
website/content/ (Vercel only uploads website/) and writes each page with the fingerprint of the
text it was made from; vite.config.js stops the build if the text has changed since.
"""
import hashlib
import html
import json
import re
import sys
from pathlib import Path

from markdown_it import MarkdownIt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from alive import ASKS_BAND, RACE  # noqa: E402
from more import CHANGES, RECEIPT, TRY, changelog  # noqa: E402
from scenes import ANATOMY, scene  # noqa: E402

WEB = HERE.parent  # website/
SRC = HERE / "pages"
DOCS = WEB.parent / "docs"
CONTENT = WEB / "content"
CFG = json.loads((WEB / "site.config.json").read_text(encoding="utf-8"))

# What vite.config.js fills in at build time, from site.config.json.
DL = "{{downloadUrl}}"
FILE = "{{downloadFile}}"
EMAIL = "{{contactEmail}}"
SITE = "{{siteUrl}}"
# The version and the size are also marked, so the page can show the newest release's (say.js).
VERSION = "<span data-version>{{version}}</span>"
SIZE = "<span data-size>{{downloadSize}}</span>"

WAVE = '<span class="wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>'
ICON = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 3v10M5.5 9 10 13.5 14.5 9M4 17h12"/></svg>'


# The live 3D stage. The classes and ids are the ones website/src/build3d.js looks for; the look is say.css's.
STAGE = """
    <div class="b3" id="b3">
      <div class="b3-tabs" role="group" aria-label="Pick something to ask">
        <button type="button" data-model="ram" aria-pressed="true">WAVE<span><b>Adding RAM</b>“How do I put RAM in my PC?”</span></button>
        <button type="button" data-model="engine" aria-pressed="false">WAVE<span><b>A car engine</b>“How does a car engine work?”</span></button>
        <button type="button" data-model="seat" aria-pressed="false">WAVE<span><b>An ejection seat</b>“How does a pilot eject?”</span></button>
      </div>
      <div class="b3-stage">
        <div class="b3-desk" aria-hidden="true">
          <i class="col"></i>
          <i style="--x: 4%; --y: 22%; --w: 12%"></i><i style="--x: 4%; --y: 31%; --w: 9%"></i><i style="--x: 4%; --y: 40%; --w: 13%"></i><i style="--x: 4%; --y: 49%; --w: 8%"></i>
          <i style="--x: 25%; --y: 22%; --w: 30%"></i><i style="--x: 25%; --y: 34%; --w: 68%"></i><i style="--x: 25%; --y: 42%; --w: 62%"></i><i style="--x: 25%; --y: 50%; --w: 66%"></i><i style="--x: 25%; --y: 58%; --w: 40%"></i><i style="--x: 25%; --y: 72%; --w: 64%"></i><i style="--x: 25%; --y: 80%; --w: 52%"></i>
        </div>
        <p class="b3-ask" aria-hidden="true"><i></i><b class="b3-ask-text">How does a car engine work?</b></p>
        <img class="b3-poster" src="/img/ai-chip-600.webp" srcset="/img/ai-chip-600.webp 600w, /img/ai-chip.webp 1200w" sizes="(min-width: 1040px) 60vw, 92vw" width="1200" height="750" alt="A 3D model of an AI chip that Pyxi built over a settings window, taken apart layer by layer with a label on each part" loading="lazy" />
        <iframe class="b3-ram" data-src="/film2/ram.html" title="A 3D guide to fitting RAM: the clips open, the notch lines up, and the stick presses in" tabindex="-1" scrolling="no"></iframe>
        <div class="b3-view" role="img" aria-label="A 3D model that Pyxi built, playing live. Drag to turn it."></div>
        <p class="b3-count" aria-hidden="true"></p>
        <div class="b3-bar"><div class="b3-dots"></div><span class="b3-step"></span></div>
        <p class="b3-hint" aria-hidden="true">Drag to turn it</p>
      </div>
      <div class="b3-side">
        <div class="b3-walk">
          <p class="b3-walk-head">Pyxi's walkthrough <span>spoken out loud in the app</span></p>
          <ol class="b3-steps" aria-live="polite"></ol>
        </div>
        <div class="b3-tools">
          <div class="b3-seg" role="group" aria-label="How it looks">
            <button type="button" data-look="studio" aria-pressed="true">Studio</button>
            <button type="button" data-look="blueprint" aria-pressed="false">Blueprint</button>
            <button type="button" data-look="xray" aria-pressed="false">X-ray</button>
          </div>
          <button type="button" class="b3-btn" data-act="inside" aria-pressed="false">Show the inside</button>
          <button type="button" class="b3-btn" data-act="replay">Build it again</button>
        </div>
      </div>
    </div>
""".replace("WAVE", WAVE)


# The engine scene the scroll bar drives (website/src/spark.js). Every line is in the page, so without
# the live scene it reads as one still picture with its words.
SPARK = """
  <section class="spark" id="spark" aria-labelledby="h-spark">
    <div class="spark-pin">
      <img class="spark-still" src="/img/spark/still.webp" width="1600" height="900" alt="An engine stands up off the page of an open manual, its four cylinders firing, with a firefly beside it" loading="lazy" />
      <canvas aria-hidden="true"></canvas>
      <div class="spark-shade"></div>
      <div class="spark-flash"></div>
      <div class="spark-words">
        <div class="on" data-at="ask">
          SAID
          <h2 id="h-spark"><span class="spark-live">Scroll, and <span class="say">be the spark.</span></span><span class="spark-flat">How an engine <span class="say">works.</span></span></h2>
        </div>
        <p class="spark-line" data-at="say0">Let me show you.</p>
        <p class="spark-line" data-at="say1">Air and fuel go in.</p>
        <p class="spark-line" data-at="say2">Squeezed tight.</p>
        <p class="spark-line" data-at="say3">Now all it needs is a spark.</p>
        <div class="spark-end" data-at="end">
          <p class="spark-line">And that's what turns your wheels.</p>
          <p class="lede">You ask how something works. Pyxi builds it in 3D and talks you through it.</p>
          <p class="fine">A designed scene, around an engine model Pyxi built. In the app you get the model and a spoken walkthrough, like the ones below.</p>
        </div>
      </div>
      <p class="spark-hint" aria-hidden="true"><i></i><span class="spark-more">Keep scrolling</span><span class="spark-turn">Drag to turn it</span></p>
      <a class="spark-skip" href="#in3d">Skip this</a>
    </div>
  </section>
""".strip("\n")


# Pyxi's firefly: the brand mark, on a dark badge so its pale wings and glowing tail read on a light page.
FLY = (
    '<span class="fly" aria-hidden="true"><svg viewBox="-9.5 -13.2 17 18.6"><g transform="rotate(-30)">'
    '<ellipse class="fly-wing" cx="-2.4" cy="-5" rx="3.8" ry="1.7" transform="rotate(-38 -2.4 -5)" />'
    '<ellipse class="fly-wing" cx="2.4" cy="-5" rx="3.8" ry="1.7" transform="rotate(38 2.4 -5)" />'
    '<ellipse class="fly-body" cx="0" cy="-5" rx="2.3" ry="2.6" /><circle class="fly-body" cx="0" cy="-8.3" r="1.6" />'
    '<ellipse class="fly-core" cx="0" cy="0" rx="3" ry="3.7" /></g></svg></span>'
)

# The header's links, by the address each page is served at (Vercel serves /pricing, not /pricing.html).
NAV = [
    ("/features", "What it does"),
    ("/team", "The team"),
    ("/pricing", "Pricing"),
    ("/faq", "Questions"),
    ("/privacy", "Privacy"),
]


def said(text, cls=""):
    live = "" if "plain" in cls or "small" in cls else " data-say"
    return f'<p class="said{(" " + cls) if cls else ""}"{live}>{WAVE}<span class="q">“{text}”</span></p>'


def clip(arg):
    # "name | alt", or "name | alt | still" to wait on that picture instead of the clip's title card
    name, alt, *still = [s.strip() for s in arg.split("|")]
    poster = still[0] if still else name
    return (
        f'<div class="clip"><video data-loop muted loop playsinline preload="none" poster="/clips/{poster}.webp" aria-label="{alt}">'
        f'<source src="/clips/{name}.webm" type="video/webm" /><source src="/clips/{name}.mp4" type="video/mp4" /></video>'
        f'<button class="clip-toggle" type="button" aria-pressed="true" aria-label="Play this demo"></button></div>'
    )


def mic(arg):
    asks = arg.strip()
    first = asks.split("|")[0]
    two = " two" if max(len(a) for a in asks.split("|")) > 33 else ""
    return (
        f'<div class="mic solo{two}" data-asks="{html.escape(asks, quote=True)}">{WAVE}'
        f'<p class="mic-line"><span class="typed">{first}</span><span class="caret" aria-hidden="true"></span></p></div>'
    )


def expand(body):
    body = re.sub(r"\{\{said-small: (.*?)\}\}", lambda m: said(m[1], "small"), body)
    body = re.sub(r"\{\{said-plain: (.*?)\}\}", lambda m: said(m[1], "plain"), body)
    body = re.sub(r"\{\{said: (.*?)\}\}", lambda m: said(m[1]), body)
    body = re.sub(r"\{\{clip: (.*?)\}\}", lambda m: clip(m[1]), body)
    body = re.sub(r"\{\{scene: (.*?)\}\}", lambda m: scene(m[1]), body)
    body = body.replace("{{anatomy}}", ANATOMY).replace("{{try}}", TRY).replace("{{receipt}}", RECEIPT).replace("{{asks}}", ASKS_BAND).replace("{{race}}", RACE)
    body = re.sub(r"\{\{mic: (.*?)\}\}", lambda m: mic(m[1]), body)
    return (
        body.replace("{{spark}}", SPARK.replace("SAID", said("Show me in 3D how an engine works.")))
        .replace("{{stage}}", STAGE)
        .replace('<i class="dot" aria-hidden="true"></i>', FLY)
        .replace("{{wave}}", WAVE)
        .replace("{{icon}}", ICON)
        .replace("{{dl}}", DL)
        .replace("{{file}}", FILE)
        .replace("{{version}}", VERSION)
        .replace("{{size}}", SIZE)
        .replace("{{email}}", EMAIL)
    )


def end_block(headline):
    return f"""
  <section class="end tile butter" aria-labelledby="end-h">
    <h2 id="end-h">{headline}</h2>
    <p class="lede">Download Pyxi, sign in with Google to start your 7-day trial, and hold <kbd>Ctrl</kbd> <kbd>Alt</kbd>.</p>
    <div class="row">
      <a class="btn big" href="{DL}">{ICON}Download for Windows</a>
      <a class="more" href="/download">How to install</a>
    </div>
    <p class="fine">Version {VERSION}, {SIZE}. Windows 10 and 11. By installing you agree to the <a href="/terms">terms of use</a> and <a href="/privacy">privacy policy</a>.</p>
  </section>"""


def keys(text):
    return re.sub(r"(<kbd>[^<]+</kbd>(?:\s*\+?\s*<kbd>[^<]+</kbd>)+)", r'<span class="keys">\1</span>', text)


def structured(name, p):
    """What the page is, said the way search engines read it (schema.org JSON-LD): the app on
    the home and download pages, the questions and answers on the FAQ. Search results can then
    show Pyxi as a Windows app with its price, and the questions under the link."""
    import json as _json

    data = None
    if name in ("index", "download"):
        plans = [("Starter", "9"), ("Pro", "19"), ("Max", "49")]
        data = {
            "@context": "https://schema.org",
            "@type": "SoftwareApplication",
            "name": "Pyxi",
            "applicationCategory": "ProductivityApplication",
            "operatingSystem": "Windows 10, Windows 11",
            "url": f"{SITE}/",
            "downloadUrl": f"{SITE}/download",
            "image": f"{SITE}/og.png",
            "description": re.sub(r"<[^>]+>", "", p.get("desc", "")),
            "offers": [
                {"@type": "Offer", "name": f"{plan} plan", "price": price, "priceCurrency": "USD",
                 "category": "subscription", "url": f"{SITE}/pricing"}
                for plan, price in plans
            ],
            "publisher": {"@type": "Organization", "name": "Pyxi", "url": f"{SITE}/", "email": EMAIL},
        }
    elif name == "faq":
        body = keys(p["html"])
        pairs = re.findall(r'<details class="qa"><summary>(.*?)</summary><div class="a">(.*?)</div></details>', body, re.S)

        def text(s):
            s = re.sub(r"<[^>]+>", " ", s)
            # The site's own values ({{downloadFile}} and the rest) stay for Vite to fill in, as
            # everywhere else on the page; the page's drawings ({{wave}}) go.
            s = re.sub(r"\{\{(?!downloadFile|downloadUrl|contactEmail|siteUrl|version)[^}]*\}\}", "", s)
            return " ".join(html.unescape(s).split())

        qa = [(text(q), text(a)) for q, a in pairs]
        qa = [(q, a) for q, a in qa if q and a]
        if qa:
            data = {
                "@context": "https://schema.org",
                "@type": "FAQPage",
                "mainEntity": [
                    {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa
                ],
            }
    if not data:
        return ""
    raw = _json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{raw}</script>'


def page(name, p):
    """One whole page. `name` is the file's name without .html; `p` is what `read` or `build` made."""
    path = "/" if name == "index" else f"/{name}"
    cur = ' aria-current="page"'
    links = "".join(f'<a href="{href}"{cur if href == path else ""}>{label}</a>' for href, label in NAV)
    hidden = "noindex" in p.get("robots", "")
    attr = html.escape(re.sub(r"<[^>]+>", "", p["title"]), quote=True)
    head = [
        '<meta charset="utf-8" />',
        '<meta name="viewport" content="width=device-width, initial-scale=1" />',
        '<meta name="theme-color" content="#fbfaf7" />',
        f"<title>{p['title']}</title>",
    ]
    if p.get("desc"):
        head.append(f'<meta name="description" content="{p["desc"]}" />')
    if hidden:
        head.append(f'<meta name="robots" content="{p["robots"]}" />')
    else:
        head.append(f'<link rel="canonical" href="{SITE}{"" if name == "index" else path}" />')
    head += [
        '<link rel="icon" href="/favicon.ico" sizes="48x48" />',
        '<link rel="icon" type="image/png" href="/icon-192.png" sizes="192x192" />',
        '<link rel="apple-touch-icon" href="/apple-touch-icon.png" />',
        '<link rel="manifest" href="/site.webmanifest" />',
        '<meta property="og:site_name" content="Pyxi" />',
        '<meta property="og:type" content="website" />',
    ]
    if not hidden:
        head += [
            f'<meta property="og:url" content="{SITE}{"" if name == "index" else path}" />',
            f'<meta property="og:title" content="{attr}" />',
            f'<meta property="og:description" content="{p["desc"]}" />',
        ]
    head += [
        f'<meta property="og:image" content="{SITE}/og.png" />',
        '<meta property="og:image:width" content="1200" />',
        '<meta property="og:image:height" content="630" />',
        '<meta property="og:image:alt" content="Pyxi: a little firefly on your Windows desktop that points, draws and explains in 3D." />',
        '<meta name="twitter:card" content="summary_large_image" />',
    ]
    if not hidden:
        head += [
            f'<meta name="twitter:title" content="{attr}" />',
            f'<meta name="twitter:description" content="{p["desc"]}" />',
        ]
    head += [
        f'<meta name="twitter:image" content="{SITE}/og.png" />',
        # the choice of lights, before anything is drawn, so a dark page never flashes light
        '<script>try{if(localStorage.getItem("pyxi-lights")==="off")document.documentElement.dataset.lights="off"}catch(e){}</script>',
    ]
    if not hidden and (data := structured(name, p)):
        head.append(data)
    if p.get("head"):
        head.append(p["head"])
    # say.js brings the stylesheet and the font with it, so Vite bundles all three
    head.append('<script type="module" src="/src/say.js"></script>')
    if not hidden:
        # Vercel Web Analytics: counts visits, pages and where visitors came from, with no
        # cookies and nothing that identifies a person (privacy policy, "This website"). Only
        # on the public pages: the account, sign-in and welcome pages send nothing anywhere.
        head.append('<script defer src="/_vercel/insights/script.js"></script>')
    body_attrs = f'data-page="{name}"' + (f" {p['body_attrs']}" if p.get("body_attrs") else "")
    end = keys(end_block(p["end"])) if p["end"] != "none" else ""
    return f"""<!doctype html>
<!-- Generated by website/site/build.py from {p['source']}. Do not edit this file: change the source and run the script again. -->
<html lang="en">
<head>
{chr(10).join(head)}
</head>
<body {body_attrs}>
<a class="skip" href="#main">Skip to content</a>
<header class="nav wrap">
  <a class="logo" href="/" aria-label="Pyxi, home">{FLY}Pyxi</a>
  <button class="nav-toggle" type="button" aria-expanded="false" aria-controls="menu">Menu</button>
  <nav id="menu" aria-label="Main">{links}<button class="lights" type="button" aria-pressed="false"><i aria-hidden="true"></i>Lights off</button><!--if:accountPage--><a href="/account"{cur if name == "account" else ""}>Sign in</a><!--end--><a class="get" href="/download"{cur if name == "download" else ""}>Download</a></nav>
</header>
<main id="main" class="wrap">
{keys(p['html']).strip()}
{end}
</main>
<footer class="foot wrap">
  <div>
    <a class="logo" href="/">{FLY}Pyxi</a>
    <p>A little firefly that lives on your desktop. Made by Marzuk Haider Chowdhury in British Columbia, Canada.</p>
  </div>
  <div>
    <b>Pyxi</b>
    <ul>
      <li><a href="/features">What it does</a></li>
      <li><a href="/team">The team</a></li>
      <li><a href="/pricing">Pricing</a></li>
      <li><a href="/faq">Questions</a></li>
      <li><a href="/changelog">What's new</a></li>
    </ul>
  </div>
  <div>
    <b>Get it</b>
    <ul>
      <li><a href="{DL}">Download for Windows</a></li>
      <li><a href="/download">Install and start your trial</a></li><!--if:accountPage-->
      <li><a href="/account">Your account</a></li><!--end-->
    </ul>
  </div>
  <div>
    <b>Trust</b>
    <ul>
      <li><a href="/privacy">Privacy policy</a></li>
      <li><a href="/terms">Terms of use</a></li>
      <li><a href="mailto:{EMAIL}">{EMAIL}</a></li>
    </ul>
  </div>
  <div class="base"><span>&copy; 2026 Marzuk Haider Chowdhury</span><span>Pyxi {VERSION} for Windows 10 and 11</span></div>
</footer>
</body>
</html>
"""


# ------------------------------------------------------------------ the two legal pages, from their markdown
ASKS = {
    "The short version": "Give me the short version.",
    "What Pyxi looks at": "What do you look at?",
    "What Pyxi listens to": "Are you listening to me?",
    "Your files": "Do you read my files?",
    "Your email and accounts": "Can you see my email?",
    "The Pyxi browser extension": "What does the browser extension read?",
    "What leaves your computer": "What leaves my computer?",
    "What's stored on your computer": "What do you keep on my computer?",
    "Using your mouse and keyboard": "Can you use my mouse and keyboard?",
    "Your choices": "How do I see it, or delete it?",
    "This website": "Does this website track me?",
    "Children": "Is it for children?",
    "Changes": "What if this policy changes?",
    "1. What Pyxi is": "What are you, exactly?",
    "2. The trial, plans and payment": "How does paying work?",
    "3. Pyxi acts only when you allow it": "Will you act without asking?",
    "4. What Pyxi will never do": "What will you never do?",
    "5. Other websites and services": "What about other websites?",
    "6. AI can be wrong": "Are you always right?",
    "7. Acceptable use": "What can't I use you for?",
    "8. Your content": "Who owns my files?",
    "9. The software": "Is the code open?",
    "10. \"As is\", and limits on our responsibility": "What if something goes wrong?",
    "11. Ending": "How do I leave?",
    "12. Law": "Whose law applies?",
    "13. Changes and contact": "What if these terms change?",
}
MAILBOX = "contact-email-goes-here@example.invalid"  # stands in for {{contactEmail}} while the markdown is rendered


def fingerprint(text):
    """The same sum vite.config.js makes: sha256 of the text with Windows line ends made plain."""
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def legal_source(md_name, write):
    """The text of docs/<name>, and its copy in content/ kept in step (Vercel reads the copy)."""
    source, copy = DOCS / md_name, CONTENT / md_name
    if source.exists():
        if not copy.exists() or copy.read_bytes() != source.read_bytes():
            if not write:
                raise SystemExit(f"content/{md_name} is not the same as docs/{md_name}: run site/build.py")
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(source.read_bytes())
    return copy.read_text(encoding="utf-8")


def legal(md_name, write):
    raw = legal_source(md_name, write)
    md = raw.replace("\r\n", "\n").replace("**[contact email]**", f"[{MAILBOX}](mailto:{MAILBOX})")
    if re.search(r"\[?contact email\]?", md, flags=re.I):
        # Written some other way ("[contact email]" without the bold): it would be printed as it is.
        raise SystemExit(f'docs/{md_name} still has a "contact email" placeholder this script can\'t fill. Write it as **[contact email]**.')
    lines = md.split("\n")
    updated = next(l for l in lines if l.startswith("*Last updated")).strip("*")
    lines = [l for l in lines if not l.startswith("# ") and not l.startswith("*Last updated")]
    out = MarkdownIt("commonmark", {"html": True}).enable("table").render("\n".join(lines))
    out = out.replace('<a href="http', '<a rel="noopener" href="http').replace(MAILBOX, EMAIL)

    # tables: a wrapper, and each cell carries its column's name for the phone layout
    def table(m):
        heads = [re.sub(r"<.*?>", "", h) for h in re.findall(r"<th>(.*?)</th>", m[0], flags=re.S)]
        rows = []
        for row in re.findall(r"<tr>(.*?)</tr>", m[0].split("</thead>")[1], flags=re.S):
            cells = re.findall(r"<td>(.*?)</td>", row, flags=re.S)
            rows.append("<tr>" + "".join(f'<td data-label="{heads[i]}">{c}</td>' for i, c in enumerate(cells)) + "</tr>")
        head = "".join(f'<th scope="col">{h}</th>' for h in heads)
        return f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'

    out = re.sub(r"<table>.*?</table>", table, out, flags=re.S)

    # sections: each h2 opens one, with the question someone would ask above it
    parts = re.split(r"<h2>(.*?)</h2>", out)
    intro = parts[0].replace("<p>", '<p class="intro">', 1)
    toc = []
    body = [f"<section>{intro}</section>"]
    for i in range(1, len(parts), 2):
        head, text = parts[i], parts[i + 1]
        plain = html.unescape(re.sub(r"<.*?>", "", head))
        if plain not in ASKS:
            raise SystemExit(f'docs/{md_name} has a section "{plain}" with no question in ASKS (site/build.py). Add one.')
        slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
        toc.append(f'<a href="#{slug}">{head}</a>')
        cls = ' class="short"' if plain == "The short version" else ""
        body.append(f'<section{cls}>{said(ASKS[plain], "plain")}<h2 id="{slug}">{head}</h2>{text}</section>')
    return updated, "".join(toc), "\n".join(body), fingerprint(raw)


def legal_page(md_name, ask, h1, lede, write):
    updated, toc, body, sha = legal(md_name, write)
    return sha, f"""
  <section class="hero page">
    {mic(ask)}
    <h1>{h1}</h1>
    <p class="lede">{lede}</p>
    <p class="fine">{updated}</p>
  </section>
  <div class="legal">
    <nav class="toc" aria-label="On this page"><b>On this page</b>{toc}</nav>
    <article class="text">
{body}
    </article>
  </div>"""


# ------------------------------------------------------------------ every page
def read(f):
    """A page body from site/pages/, with the comment lines at its top taken off."""
    raw = f.read_text(encoding="utf-8").replace("\r\n", "\n")
    meta = dict(re.findall(r"<!-- (title|desc|end|robots|body): (.*?) -->", raw))
    head = re.search(r"<!-- head -->\n(.*?)\n<!-- /head -->\n?", raw, flags=re.S)
    body = re.sub(r"<!-- (title|desc|end|robots|body): .*? -->\n?", "", raw)
    body = re.sub(r"<!-- head -->\n.*?\n<!-- /head -->\n?", "", body, flags=re.S)
    return {
        "title": meta["title"],
        "desc": meta.get("desc", ""),
        "end": meta.get("end", "Say hey to Pyxi."),
        "robots": meta.get("robots", ""),
        "body_attrs": meta.get("body", ""),
        "head": head[1] if head else "",
        "html": expand(body),
        "source": f"website/site/pages/{f.name}",
    }


def check_changes():
    """The changelog is written by hand from the published notes: every entry must be a real release."""
    released = {r["tag"].lstrip("v") for r in json.loads((HERE / "releases.json").read_text(encoding="utf-8"))}
    missing = [c[0] for c in CHANGES if c[0] not in released]
    if missing:
        raise SystemExit(f"site/more.py lists versions that site/releases.json does not have: {missing}")
    if CHANGES[0][0] != CFG["version"]:
        raise SystemExit(f'the newest entry in site/more.py is {CHANGES[0][0]}, but site.config.json says {CFG["version"]}: add the release to CHANGES')


def build(write=True):
    pages = {f.stem: read(f) for f in sorted(SRC.glob("*.html"))}
    sha, body = legal_page(
        "PRIVACY.md",
        "Hey Pyxi, what do you keep about me?",
        'Privacy <span class="say mint">policy.</span>',
        "What Pyxi looks at, what leaves your computer, what is kept, and how to delete it. Said plainly.",
        write,
    )
    pages["privacy"] = {
        "title": "Pyxi privacy policy",
        "desc": "What Pyxi looks at, what leaves your computer, what is kept, and how to delete it.",
        "html": body,
        "end": "none",
        "source": f"docs/PRIVACY.md (sha256 {sha})",
    }
    sha, body = legal_page(
        "TERMS.md",
        "Hey Pyxi, what am I agreeing to?",
        'Terms <span class="say lilac">of use.</span>',
        "The agreement between you and the maker of Pyxi. Thirteen short sections, in plain words.",
        write,
    )
    pages["terms"] = {
        "title": "Pyxi terms of use",
        "desc": "The agreement between you and the maker of Pyxi: the trial, plans, refunds, and what Pyxi will never do.",
        "html": body,
        "end": "none",
        "source": f"docs/TERMS.md (sha256 {sha})",
    }
    check_changes()
    pages["changelog"] = {
        "title": "What's new in Pyxi",
        "desc": "Every Pyxi release, newest first, written from its published notes. The newest is version {{version}}.",
        "html": expand(changelog(mic)),
        "end": "Say hey to Pyxi.",
        "source": f"website/site/more.py (newest release {CHANGES[0][0]})",
    }
    stale = []
    for name, p in pages.items():
        out = page(name, p).encode("utf-8")
        target = WEB / f"{name}.html"
        if target.exists() and target.read_bytes() == out:
            continue
        stale.append(target.name)
        if write:
            target.write_bytes(out)  # bytes, so the line ends stay plain on Windows
            print("wrote", target.name)
    if not write and stale:
        raise SystemExit("out of date, run site/build.py: " + ", ".join(stale))
    print(f"{len(pages)} pages, {len(stale)} {'written' if write else 'out of date'}")


if __name__ == "__main__":
    build(write="--check" not in sys.argv[1:])
