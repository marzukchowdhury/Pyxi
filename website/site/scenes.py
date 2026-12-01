"""The thirteen little scenes on the team page, and the "anatomy of a reply" on the features page.
Imported by build.py. Everything shown in them is made up."""

RING = '<svg class="sc-ring" viewBox="0 0 100 40" preserveAspectRatio="none"><path class="a-draw" style="--d:{d}s" pathLength="1" d="M22 4 C60 -3 100 6 98 20 C96 36 58 40 30 37 C6 34 -2 22 4 12 C10 3 34 1 52 5" /></svg>'
TICK = '<svg class="sc-tick" viewBox="0 0 16 16"><path class="a-draw" style="--d:{d}s" pathLength="1" d="M2.5 8.5 6.5 12.5 13.5 4" /></svg>'
WAVE = '<span class="wave"><i></i><i></i><i></i><i></i><i></i></span>'


def ring(d):
    return RING.format(d=d)


def tick(d):
    return TICK.format(d=d)


SCENES = {
    # Pyxi hears a line and hands it to the right teammate
    "pyxi": f"""
<div class="sc sc-pyxi">
  <p class="sc-bar a-in" style="--d:0s">{WAVE}Add a totals row to this sheet</p>
  <svg class="sc-thread" viewBox="0 0 300 60" preserveAspectRatio="none"><path class="a-draw" style="--d:1s" pathLength="1" d="M150 0 C150 34 187 20 187 60" /></svg>
  <p class="sc-names"><span class="a-in" style="--d:.3s">Scout</span><span class="a-in" style="--d:.4s">Pixel</span><span class="a-in pick" style="--d:.5s">Ledger<i class="a-pop" style="--d:1.7s">Ledger</i></span><span class="a-in" style="--d:.6s">Quill</span></p>
  <p class="sc-foot a-in" style="--d:2.3s">Ledger takes it. You carry on.</p>
</div>""",
    # Scout compares prices in a browser and rings the best one
    "scout": f"""
<div class="sc sc-scout">
  <div class="sc-tabs"><i class="on"></i><i></i><i></i><b>shop.example.com</b></div>
  <ul class="sc-shops">
    <li class="a-in" style="--d:.2s"><span>Fernhill Audio</span><b>$48</b></li>
    <li class="a-in" style="--d:.7s"><span>Marlow &amp; Reed</span><b class="best">$41{ring(1.9)}</b></li>
    <li class="a-in" style="--d:1.2s"><span>Tin Kettle Goods</span><b>$52</b></li>
  </ul>
  <p class="sc-foot a-in" style="--d:2.6s">Same headphones, three shops. Saved with links.</p>
</div>""",
    # Quill turns a rough line into a clean one, on a card
    "quill": """
<div class="sc sc-quill">
  <p class="sc-kicker">Reply to Sam</p>
  <p class="sc-rough">hey so the dates r fine i think, will send the signed thing fri<i class="a-strike" style="--d:.9s"></i></p>
  <p class="sc-clean a-wipe" style="--d:1.5s">Thanks, Sam. The dates are right. I'll send the signed copy on Friday.</p>
  <p class="sc-foot a-in" style="--d:3.1s"><b>Send</b> waits for you.</p>
</div>""",
    # Sketch takes a thing apart in layers, with a five-step tour
    "sketch": """
<div class="sc sc-sketch">
  <svg viewBox="0 0 300 170" class="sc-layers">
    <g class="a-slide" style="--d:.5s; --fy:34px"><path class="l1" d="M150 14 232 46 150 78 68 46Z" /></g>
    <g class="a-slide" style="--d:.5s; --fy:0px"><path class="l2" d="M150 52 240 86 150 120 60 86Z" /></g>
    <g class="a-slide" style="--d:.5s; --fy:-34px"><path class="l3" d="M150 92 248 128 150 164 52 128Z" /></g>
    <path class="lead a-draw" style="--d:1.5s" pathLength="1" d="M214 40 262 26" /><path class="lead a-draw" style="--d:1.8s" pathLength="1" d="M226 86 268 86" /><path class="lead a-draw" style="--d:2.1s" pathLength="1" d="M70 134 34 146" />
  </svg>
  <span class="sc-tag t1 a-pop" style="--d:1.7s">Compute die</span><span class="sc-tag t2 a-pop" style="--d:2s">Interposer</span><span class="sc-tag t3 a-pop" style="--d:2.3s">Substrate</span>
  <p class="sc-dots"><i class="on"></i><i class="on a-in" style="--d:1.7s"></i><i class="on a-in" style="--d:2.3s"></i><i></i><i></i></p>
</div>""",
    # Pixel merges three files into one PDF, and leaves the originals alone
    "pixel": """
<div class="sc sc-pixel">
  <div class="sc-pages">
    <i class="a-slide" style="--d:.6s; --fx:-84px; --fr:-7deg"><b>A</b></i>
    <i class="a-slide" style="--d:.75s; --fx:0px; --fy:-16px; --fr:0deg"><b>B</b></i>
    <i class="a-slide" style="--d:.9s; --fx:84px; --fr:7deg"><b>C</b></i>
  </div>
  <p class="sc-file a-pop" style="--d:1.9s"><b>PDF</b>Lease, all pages.pdf <span>3 pages</span></p>
  <p class="sc-foot a-in" style="--d:2.6s">Saved beside the originals. They are untouched.</p>
</div>""",
    # Ledger writes a real formula, not a pasted number
    "ledger": """
<div class="sc sc-ledger">
  <table>
    <tr><th></th><th>A</th><th>B</th></tr>
    <tr><th>1</th><td>Region</td><td>Sales</td></tr>
    <tr><th>2</th><td>North</td><td>1,840</td></tr>
    <tr><th>3</th><td>East</td><td>2,310</td></tr>
    <tr><th>4</th><td>South</td><td>960</td></tr>
    <tr><th>5</th><td>West</td><td>3,120</td></tr>
    <tr class="total"><th>6</th><td><span class="a-in" style="--d:.9s">Total</span></td><td><span class="a-in" style="--d:1.5s">8,230</span><i class="a-pop" style="--d:.7s"></i></td></tr>
  </table>
  <p class="sc-fx a-pop" style="--d:2.1s"><b>fx</b>=SUM(B2:B5)</p>
</div>""",
    # Atlas lays a trip out day by day from the confirmations
    "atlas": """
<div class="sc sc-atlas">
  <div class="sc-mails">
    <p class="a-out" style="--d:1.2s"><b>Skyward Air</b>Your booking SK 482 is confirmed</p>
    <p class="a-out" style="--d:1.5s"><b>Harbour Inn</b>Reservation for 2 nights</p>
  </div>
  <ol class="sc-days">
    <li class="a-in" style="--d:1.7s"><b>Tue</b><span>Fly out 09:10, SK 482</span></li>
    <li class="a-in" style="--d:2s"><b>Tue</b><span>Check in, Harbour Inn</span></li>
    <li class="a-in" style="--d:2.3s"><b>Thu</b><span>Fly home 17:40</span></li>
  </ol>
  <p class="sc-remind a-pop" style="--d:3s">Reminder set: leave by 06:45</p>
</div>""",
    # Penny adds up a statement and ranks where it went
    "penny": """
<div class="sc sc-penny">
  <ul>
    <li class="a-in" style="--d:.2s"><span>Maplewave</span><i><u class="a-grow" style="--d:.5s; --w:100%"></u></i><b>39.00</b></li>
    <li class="a-in" style="--d:.5s"><span>Northgate Cinema</span><i><u class="a-grow" style="--d:.8s; --w:69%"></u></i><b>27.00</b></li>
    <li class="a-in" style="--d:.8s"><span>Tin Kettle Bakery</span><i><u class="a-grow" style="--d:1.1s; --w:37%"></u></i><b>14.50</b></li>
    <li class="a-in" style="--d:1.1s"><span>Fern &amp; Finch</span><i><u class="a-grow" style="--d:1.4s; --w:24%"></u></i><b>9.20</b></li>
  </ul>
  <p class="sc-sum a-pop" style="--d:2.2s"><span>This month</span><b>$89.70</b></p>
  <p class="sc-foot a-in" style="--d:2.9s">Totalled on your computer. No AI model involved.</p>
</div>""",
    # Scribe turns a recording into what was decided, and who does what
    "scribe": f"""
<div class="sc sc-scribe">
  <p class="sc-rec"><i></i>Planning call, 42 min<span class="sc-strip">{''.join('<u></u>' for _ in range(22))}</span></p>
  <ul>
    <li class="a-in" style="--d:1s">{tick(1.3)}<span><b>Decided</b> Launch moves to the 14th</span></li>
    <li class="a-in" style="--d:1.7s">{tick(2)}<span><b>Imani</b> sends the draft by Wednesday</span></li>
    <li class="a-in" style="--d:2.4s">{tick(2.7)}<span><b>Owen</b> books the room</span></li>
  </ul>
  <p class="sc-foot a-in" style="--d:3.3s">Follow-up drafted, for you to check.</p>
</div>""",
    # Sage makes a card and asks you
    "sage": """
<div class="sc sc-sage">
  <div class="sc-card">
    <div class="face front a-flip-out" style="--d:1.8s"><span>Question 3 of 12</span><b>What does the left ventricle do?</b></div>
    <div class="face back a-flip-in" style="--d:1.8s"><span>Answer</span><b>It pumps blood out to the body.</b></div>
  </div>
  <p class="sc-marks"><span class="a-pop" style="--d:3s">Got it</span><span>Again</span></p>
</div>""",
    # Patch finds the line, proposes the smallest fix, and waits for Allow
    "patch": """
<div class="sc sc-patch">
  <pre><span>12  for item in order:</span><span class="bad">13    total += item.pirce<i class="a-in" style="--d:.7s"></i></span><span>14  return total</span></pre>
  <p class="sc-err a-in" style="--d:.9s">Line 13: no attribute "pirce"</p>
  <div class="sc-fix a-in" style="--d:1.7s"><code><s>item.pirce</s> <b>item.price</b></code><span class="sc-allow">Allow<i class="a-press" style="--d:2.8s"></i></span></div>
  <p class="sc-foot a-in" style="--d:3.3s">Changed. A backup is kept.</p>
</div>""",
    # Ditto watches one, then does the rest
    "ditto": """
<div class="sc sc-ditto">
  <ul>
    <li><span class="old a-out" style="--d:.7s">scan_0041.pdf</span><span class="new a-in" style="--d:.9s">Invoice 01, Fernhill.pdf</span><em>you</em></li>
    <li><span class="old a-out" style="--d:2s">scan_0042.pdf</span><span class="new a-in" style="--d:2.1s">Invoice 02, Marlow.pdf</span><em class="d a-pop" style="--d:2.1s">Ditto</em></li>
    <li><span class="old a-out" style="--d:2.3s">scan_0043.pdf</span><span class="new a-in" style="--d:2.4s">Invoice 03, Tin Kettle.pdf</span><em class="d a-pop" style="--d:2.4s">Ditto</em></li>
    <li><span class="old a-out" style="--d:2.6s">scan_0044.pdf</span><span class="new a-in" style="--d:2.7s">Invoice 04, Harbour.pdf</span><em class="d a-pop" style="--d:2.7s">Ditto</em></li>
  </ul>
  <p class="sc-foot a-in" style="--d:3.3s">Watched once. Did the other three.</p>
</div>""",
    # Trace goes back through the screen history to the page you meant
    "trace": f"""
<div class="sc sc-trace">
  <div class="sc-line"><span>Last week</span><span>Today</span><i class="a-slide" style="--d:.5s; --fx:170px; --dur:1.5s"></i>{''.join('<u></u>' for _ in range(9))}</div>
  <div class="sc-found a-pop" style="--d:2.1s"><b>Plans and pricing</b><span>plans.example.com, last Tuesday at 16:20</span>{ring(2.6)}</div>
  <p class="sc-foot a-in" style="--d:3.2s">There it is. Third tab, in your browser.</p>
</div>""",
}


def scene(name):
    return f'<div class="scene" aria-hidden="true">{SCENES[name].strip()}</div>'


# ------------------------------------------------------------------ home: the anatomy of a reply
FLY = (
    '<svg viewBox="-24 -24 48 48"><circle class="ua-halo" r="13" /><g transform="rotate(-30)">'
    '<path class="ua-feeler" d="M-0.7 -9.2 Q-1.6 -11.6 -3.4 -12.6 M0.7 -9.2 Q1.6 -11.6 3.4 -12.6" />'
    '<ellipse class="ua-wing" cx="-2.4" cy="-5" rx="3.8" ry="1.7" transform="rotate(-38 -2.4 -5)" /><ellipse class="ua-wing" cx="2.4" cy="-5" rx="3.8" ry="1.7" transform="rotate(38 2.4 -5)" />'
    '<ellipse class="ua-body" cx="0" cy="-5" rx="2.3" ry="2.6" /><circle class="ua-body" cx="0" cy="-8.3" r="1.6" /><ellipse class="ua-core" cx="0" cy="0" rx="3" ry="3.7" /></g></svg>'
)

ANATOMY = f"""
    <div class="ua" id="ua" data-step="1">
      <div class="ua-stage">
        <div class="ua-desk" aria-hidden="true">
          <div class="ua-win">
            <p class="ua-bar"><i></i><i></i><i></i><span>Lumen, Settings</span></p>
            <div class="ua-body-row">
              <ul class="ua-menu"><li>Account</li><li class="on">Privacy</li><li>Notifications</li><li>Help</li></ul>
              <div class="ua-page">
                <b>Privacy</b>
                <p class="ua-set s1"><span>Private profile<small>Only people you approve can see your posts.</small></span><i class="ua-switch"><span class="ua-mark"><i class="w1"></i><i class="w2"></i><i class="core"></i></span><span class="ua-fly at">{FLY}</span></i><em>1</em><span class="ua-label"><b>1</b>Turn this on</span></p>
                <p class="ua-set s2"><span>Show when I am online<small>A green dot beside your name.</small></span><i class="ua-switch on"></i><em>2</em></p>
                <p class="ua-set s3"><span>Let search engines find me<small>Your profile can appear in web searches.</small></span><i class="ua-switch on"></i><em>3</em></p>
              </div>
            </div>
          </div>
          <i class="ua-corners"></i>
          <div class="ua-notch"><i class="ua-light"></i><span class="ua-wave"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></span><span class="ua-notch-text">Listening</span></div>
          <div class="ua-fly idle">{FLY}</div>
          <div class="ua-card">
            <p class="ua-card-title">Privacy, in short</p>
            <i class="ua-rule"></i>
            <p><b>1</b>Private: only people you approve see your posts</p>
            <p><b>2</b>The green dot tells others you are online</p>
            <p><b>3</b>Search engines can list your profile</p>
          </div>
          <div class="ua-tray">
            <p class="ua-tray-head"><span>Working in the background · 1</span><i>&minus;</i></p>
            <p class="ua-chip"><i></i><span><b>Scout</b> Finding coffee near you<small>step 3</small></span></p>
          </div>
        </div>
        <div class="ua-req">
          <p class="ua-req-title">Pyxi needs your OK</p>
          <p class="ua-req-action">Turn on Private profile</p>
          <p class="ua-req-reason">Use your mouse and keyboard to change this setting in Lumen</p>
          <p class="ua-req-buttons"><button type="button" class="yes" data-answer="allow">Allow</button><button type="button" data-answer="always">Always allow</button><button type="button" data-answer="no">Don't</button></p>
        </div>
      </div>
      <ol class="ua-steps">
        <li><button type="button" data-step="1" aria-pressed="true"><i>1</i><span><b>The notch</b>Hold Ctrl + Alt and it opens at the top of your screen, with your voice as a waveform.</span></button></li>
        <li><button type="button" data-step="2" aria-pressed="false"><i>2</i><span><b>One look</b>Let go, and Pyxi looks at the window you are on. The notch says so.</span></button></li>
        <li><button type="button" data-step="3" aria-pressed="false"><i>3</i><span><b>The ring</b>The firefly flies to the thing to click and a ring lands on it, with the step beside it.</span></button></li>
        <li><button type="button" data-step="4" aria-pressed="false"><i>4</i><span><b>The card</b>Notes pin beside the page, each point numbered to the part it means.</span></button></li>
        <li><button type="button" data-step="5" aria-pressed="false"><i>5</i><span><b>The Allow card</b>Before Pyxi changes anything it asks. Press one: this one works.</span></button></li>
        <li><button type="button" data-step="6" aria-pressed="false"><i>6</i><span><b>The chip</b>A teammate on a longer job shows as a small chip in the corner while you carry on.</span></button></li>
      </ol>
    </div>
"""
