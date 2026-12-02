"""Two home page pieces: the band of things people ask, and the race (the old way against one question).
Imported by build.py as {{asks}} and {{race}}. Everything named here is made up."""
import html

WAVE = '<span class="wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>'

# Things Pyxi does today, said the way people say them. Two rows, drifting opposite ways.
ASKS = [
    [
        "What's this post actually saying?",
        "Find ramen near me that's open now.",
        "Email Sam I'm ten minutes late.",
        "Turn these notes into slides.",
        "How does a Mars rover work? Show me in 3D.",
        "Where's the setting for dark mode?",
        "Merge these three PDFs into one.",
        "What does this error mean?",
    ],
    [
        "Make a pivot table of sales by region.",
        "Which of these plans is cheaper for me?",
        "Reply yes to this and ask about parking.",
        "Explain this chart like I'm new here.",
        "How do I put RAM in my PC?",
        "Fix the formula in C7.",
        "Translate this paragraph to Spanish.",
        "Put these photos into one PDF.",
    ],
]


def _row(asks, cls):
    items = "".join(f'<li class="said small">{WAVE}<span class="q">“{html.escape(a)}”</span></li>' for a in asks)
    # the row is written twice so it can drift forever; the copy is hidden from screen readers
    return f'<div class="asks-row {cls}"><ul class="asks-track">{items}</ul><ul class="asks-track" aria-hidden="true">{items}</ul></div>'


ASKS_BAND = (
    '<section class="asks" aria-label="Things people ask Pyxi">'
    + _row(ASKS[0], "left")
    + _row(ASKS[1], "right")
    + "</section>"
)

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
