"""Two home page pieces: "say this, see that" (a few things people ask, each with what Pyxi does on
the screen), and the race (the old way against one question).
Imported by build.py as {{asks}} and {{race}}. Everything named here is made up."""
import html

WAVE = '<span class="wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>'

# Say this, see that: a few things Pyxi does today, said the way people say them, each with the
# little screen it answers on, its mode and one line. The screens are plain HTML (.see-* in
# src/say.css); src/alive.js steps through them. The screens stay light in night mode, like the race's.
SEE = [
    (
        "Fix the formula in C7.",
        "sheet-s",
        '<p class="fx"><span>C7</span> <s>=SUM(C2:C5)</s> <span aria-hidden="true">&#8594;</span> <b>=SUM(C2:C6)</b></p>'
        '<div class="sheet">'
        '<span class="h"></span><span class="h">A</span><span class="h">B</span><span class="h">C</span>'
        '<span class="h">2</span><span>Rent</span><span>Apr</span><span>1,200</span>'
        '<span class="h">3</span><span>Power</span><span>Apr</span><span>84</span>'
        '<span class="h">4</span><span>Food</span><span>Apr</span><span>410</span>'
        '<span class="h">5</span><span>Phone</span><span>Apr</span><span>16</span>'
        '<span class="h">6</span><span>Travel</span><span>Apr</span><span>95</span>'
        '<span class="h">7</span><span><b>Total</b></span><span></span><span class="hit">1,805</span></div>',
        "does",
        "The total stopped one row short. It's fixed, and the old formula is one undo away.",
    ),
    (
        "Where's the setting for dark mode?",
        "set-s",
        '<p class="path"><b>Settings</b> <span aria-hidden="true">&#8250;</span> Personalisation '
        '<span aria-hidden="true">&#8250;</span> Colours</p>'
        '<p class="row"><span>Transparency effects</span><i class="tog on"></i></p>'
        '<p class="row"><span>Choose your mode: Light</span><i class="tog mark"></i></p>'
        '<p class="row"><span>Accent colour</span><span class="k">Automatic</span></p>',
        "shows",
        "A ring on the one switch to click. Click it, and it's dark.",
    ),
    (
        "Email Sam I'm ten minutes late.",
        "mail-s",
        '<p><span class="k">To</span> Sam Okafor</p><p><span class="k">Subject</span> Running ten minutes late</p>'
        "<p class=\"body\">Hi Sam, I'm running about ten minutes late. Start without me and I'll catch up. Sorry!</p>"
        '<p class="ask"><span class="send">Send</span><span>Change it</span></p>',
        "does",
        "Drafted in your mail, in your voice. Nothing goes until you say send.",
    ),
    (
        "What does this error mean?",
        "err-s",
        '<p class="err">0x80070005: Access is denied.</p>'
        "<ul class=\"pts\"><li>The installer can't write to that folder.</li><li>Your account isn't the one that owns it.</li>"
        '<li>Right-click the installer and pick "Run as administrator".</li></ul>',
        "tells",
        "What it means in plain words, and the one thing to try.",
    ),
    (
        "Merge these three PDFs into one.",
        "file-s",
        '<p class="files"><i>lease.pdf</i><i>id-scan.pdf</i><i>payslip.pdf</i>'
        '<span class="to" aria-hidden="true">&#8594;</span><i class="one">application.pdf</i></p>',
        "does",
        "One file, in the order you picked, saved next to the others.",
    ),
]
MODE = {"shows": "Shows", "tells": "Tells", "does": "Does"}


def _see():
    tabs, panels = [], []
    for n, (ask, kind, screen, mode, line) in enumerate(SEE, 1):
        on = n == 1
        rest = ' aria-selected="true"' if on else ' aria-selected="false" tabindex="-1"'
        tabs.append(
            f'<button type="button" class="said small" role="tab" id="see-t{n}" aria-controls="see-p{n}"{rest}>'
            f'{WAVE}<span class="q">“{html.escape(ask)}”</span></button>'
        )
        panels.append(
            f'<div class="see-panel" role="tabpanel" id="see-p{n}" aria-labelledby="see-t{n}"{"" if on else " hidden"}>'
            f'<div class="see-screen {kind}">{screen}</div>'
            f'<p class="see-note"><b class="mode {mode}">{MODE[mode]}</b><span>{html.escape(line)}</span></p></div>'
        )
    return (
        '<section class="see" data-see aria-label="Things people ask Pyxi">'
        '<div class="see-list" role="tablist" aria-label="Things you can ask">' + "".join(tabs) + "</div>"
        '<div class="see-stage"><div class="see-bar" aria-hidden="true"><i></i><i></i><i></i></div>'
        '<div class="see-panels">' + "".join(panels) + "</div></div></section>"
    )


ASKS_BAND = _see()

# The race: the same question, two ways. Left is sped up; right runs at real speed.
RACE = f"""<div class="race" data-race>
  <div class="lane old">
    <div class="lane-top"><b class="mode">The usual way <small>sped up</small></b><span class="clock" data-clock>0:00</span></div>
    <div class="rscreen">
      <div class="rtabs" data-tabs></div>
      <div class="rsearch"><span class="rq" data-query>which phone plan is cheaper</span><i class="caret" aria-hidden="true"></i></div>
      <div class="rresults" data-results>
        <p><b></b><s></s><s class="short"></s></p><p><b></b><s></s><s class="short"></s></p><p><b></b><s></s><s class="short"></s></p><p><b></b><s></s><s class="short"></s></p>
      </div>
      <svg class="rcursor" data-cursor viewBox="0 0 24 24" aria-hidden="true"><path d="M4 2l15 11-6.5 1.2L16 21l-3 1.4-3.4-6.6L4 20z" /></svg>
    </div>
    <p class="lane-foot">Tabs open: <b data-count>1</b> <span class="still" data-still>Still not sure.</span></p>
  </div>
  <div class="lane new">
    <div class="lane-top"><b class="mode does">With Pyxi</b><span class="clock" data-clock>0:00</span></div>
    <div class="rscreen">
      <div class="racct">
        <p class="rk">Brightwave Mobile, your account</p>
        <div class="ruse"><span>Data used</span><i style="--h:.62"><b>8.1 GB</b></i><i style="--h:.72"><b>9.4 GB</b></i><i style="--h:.67"><b>8.7 GB</b></i></div>
        <div class="rplans">
          <div class="rplan"><b>Unlimited</b><span>$32 a month</span></div>
          <div class="rplan" data-pick><b>10 GB</b><span>$16 a month</span><i class="ring" aria-hidden="true"></i></div>
          <div class="rplan"><b>25 GB</b><span>$24 a month</span></div>
        </div>
      </div>
      <p class="said small rask" data-ask>{WAVE}<span class="q">“Which of these plans is cheaper for me?”</span></p>
      <div class="rcard" data-card><b class="mode tells">Tells</b><p>The <b>10 GB plan</b>. You've used under 10 GB every month, so it covers you and saves $16 a month.</p></div>
    </div>
    <p class="lane-foot">Tabs open: <b>0</b> <span class="done" data-done>Done.</span></p>
  </div>
</div>
<p class="fine caption">An illustration, not a measurement. The company, plans and prices are made up.</p>"""
