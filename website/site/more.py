"""The home page's "Ask it yourself", the privacy receipt, and the changelog. Imported by build.py.

The changelog is written by hand from Pyxi's published release notes, which are kept beside this
file in releases.json (tag, name, date and notes of each GitHub release). For a new release: write
its words in NEXT below, before it goes out. scripts/release.py does the rest (see
scripts/whats_new.py): it stops without them, and puts them on the live page once the release is out. Releases 0.1.3 and 0.1.4 were published with no notes and are left out;
"library-v1" is not a version of the app."""
from scenes import FLY

WAVE = '<span class="wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>'

# ------------------------------------------------------------------ home: ask it yourself
TRY = f"""
    <div class="ty" id="try" data-screen="settings">
      <div class="ty-screens" role="group" aria-label="Pick a screen to ask about">
        <button type="button" data-screen="settings" aria-pressed="true">A settings page</button>
        <button type="button" data-screen="sheet" aria-pressed="false">A spreadsheet</button>
        <button type="button" data-screen="article" aria-pressed="false">A post</button>
      </div>
      <div class="ua-stage ty-stage">
        <div class="ua-desk" aria-hidden="true">
          <div class="ua-win ty-win" data-for="settings">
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
          <div class="ua-win ty-win ty-sheet" data-for="sheet">
            <p class="ua-bar"><i></i><i></i><i></i><span>Q3 orders, Sheet</span></p>
            <table>
              <tr><th></th><th>A</th><th>B</th><th>C</th></tr>
              <tr><th>1</th><td><b>Region</b></td><td><b>Sales</b></td><td><b>Orders</b></td></tr>
              <tr><th>2</th><td>North</td><td>1,840</td><td>12</td></tr>
              <tr><th>3</th><td>East</td><td>2,310</td><td>15</td></tr>
              <tr><th>4</th><td>South</td><td>960</td><td>7</td></tr>
              <tr class="top"><th>5</th><td>West<em>1</em></td><td>3,120</td><td>19</td></tr>
              <tr class="sum"><th>6</th><td><span>Total</span></td><td><span>8,230</span><i></i></td><td><span>53</span></td></tr>
              <tr><th>7</th><td></td><td></td><td></td></tr>
            </table>
          </div>
          <div class="ua-win ty-win ty-post" data-for="article">
            <p class="ua-bar"><i></i><i></i><i></i><span>Harbour Notes, a post</span></p>
            <div class="ty-read">
              <b>The lantern walk is back</b>
              <p><span class="u1">This Saturday the old pier opens to everyone, free, from 7 pm.<em>1</em></span> Bring a lantern if you have one. There will be a few to borrow at the gate.</p>
              <p>The walk runs the length of the harbour and takes about forty minutes. <span class="u2">Parking by the pier is for those who need it, so please use the lot on Mill Road.<em>2</em></span></p>
              <p><span class="u3">If it rains we move to Sunday, and we will say so here by 4 pm.<em>3</em></span> Children welcome. Dogs on leads.</p>
            </div>
          </div>
          <div class="ua-notch"><i class="ua-light"></i><span class="ua-wave"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></span><span class="ua-notch-text">Ready</span></div>
          <div class="ua-fly idle">{FLY}</div>
          <div class="ua-card ty-card"><p class="ua-card-title"></p><i class="ua-rule"></i><p><b>1</b><span></span></p><p><b>2</b><span></span></p><p><b>3</b><span></span></p></div>
        </div>
        <div class="ua-req ty-req">
          <p class="ua-req-title">Ledger needs your OK</p>
          <p class="ua-req-action">Add a totals row to Q3 orders</p>
          <p class="ua-req-reason">Writes =SUM(B2:B5) and =SUM(C2:C5) in row 6. Nothing else changes.</p>
          <p class="ua-req-buttons"><button type="button" class="yes" data-answer="allow">Allow</button><button type="button" data-answer="no">Don't</button></p>
        </div>
      </div>
      <div class="ty-side">
        <form class="ask-bar ty-bar" action="#" autocomplete="off">
          {WAVE}
          <label class="sr" for="ty-ask">Ask Pyxi about this screen</label>
          <input id="ty-ask" type="text" placeholder="Ask about this screen" maxlength="120" />
          <button class="btn" type="submit">Ask</button>
        </form>
        <p class="ty-chips" aria-label="Asks this demo knows"></p>
        <p class="ty-reply" role="status" aria-live="polite"><b class="mode shows" hidden></b><span>Pick a screen, then ask. Or press one of the lines above.</span></p>
      </div>
    </div>
"""

# ------------------------------------------------------------------ the receipt (every line is from PRIVACY.md)
RECEIPT = """
      <article class="rc" aria-label="A receipt for one question: what Pyxi saw, sent and kept">
        <header><b>PYXI</b><span>what I saw, for one question</span></header>
        <p class="rc-ask">&ldquo;What does this setting do?&rdquo;<span>asked out loud, with Ctrl + Alt held</span></p>
        <h4>Looked at</h4>
        <dl>
          <div><dt>The screen you were on</dt><dd>1 look</dd></div>
          <div><dt>Looks in the background</dt><dd>0</dd></div>
        </dl>
        <h4>Blacked out first</h4>
        <dl>
          <div><dt>Password fields</dt><dd>masked</dd></div>
          <div><dt>Anything that looks like a key or token</dt><dd>masked</dd></div>
          <div><dt>Password managers, banking apps</dt><dd>never captured</dd></div>
        </dl>
        <h4>Sent to the AI model</h4>
        <dl>
          <div><dt>Your request</dt><dd>yes</dd></div>
          <div><dt>The masked screenshot and on-screen text</dt><dd>yes</dd></div>
          <div><dt>Recent conversation</dt><dd>yes</dd></div>
          <div><dt>What Pyxi remembers about you that fits</dt><dd>yes</dd></div>
          <div><dt>The sound of the question, to turn it into text</dt><dd>not kept</dd></div>
        </dl>
        <h4>Kept on Pyxi's server</h4>
        <dl>
          <div><dt>What you asked</dt><dd>nothing</dd></div>
          <div><dt>What was on your screen</dt><dd>nothing</dd></div>
          <div><dt>Your voice</dt><dd>nothing</dd></div>
          <div><dt>What it spent, to enforce the allowance</dt><dd>a total</dd></div>
        </dl>
        <h4>Kept on your computer</h4>
        <dl>
          <div><dt>The conversation, with its masked screenshot</dt><dd>30 days</dd></div>
        </dl>
        <p class="rc-total"><span>Sold</span><b>never</b></p>
        <p class="rc-total"><span>Used to train models by us</span><b>never</b></p>
        <p class="rc-total"><span>Cost</span><b>a small slice of your monthly allowance</b></p>
        <p class="rc-foot">It goes through Pyxi's server and OpenRouter to the model providers, who process it under their own terms. <a href="/privacy#what-leaves-your-computer">The full table is in the privacy policy.</a></p>
        <i class="rc-stamp" aria-hidden="true">Server kept:<br />nothing you asked</i>
      </article>
"""

# ------------------------------------------------------------------ the changelog
# (version, date, headline, [(group or "", [lines])])
# The next public release's words, written before it goes out (scripts/release.py stops without them):
# (version, headline, groups), or None. scripts/whats_new.py moves them into CHANGES when it is out.
NEXT = None

CHANGES = [
    ("0.1.35", "30 December 2026", "Stop stops everyone on the team.", [
        ("Better", ["Ditto does every sheet of your spreadsheet, not just the first. When there’s more than it does in one go, its card tells you how much is left.", "If you stop a two-part job halfway, you still get the part that was done.", "Looking for food near a postal code stays in the right country, and sends only the first half of your own code."]),
        ("Fixed", ["Ditto kept recording your steps after Stop everything, and while Pyxi was paused. Now it stops at once and throws away what it recorded.", "Stop did nothing on some jobs, like timers, drawings, 3D models, price checks and work with your mouse. Now it works on every job, even one still waiting its turn.", "Stopping a job yourself no longer brings up a card saying it couldn’t finish.", "Pixel kept only the first page of a multi-page scan, and stopped a GIF from moving when it changed its size.", "Some totals came out blank when Pixel turned an Excel file into a CSV.", "Scribe could lose the end of a very long meeting."]),
    ]),
    ("0.1.34", "27 December 2026", "Say “go to my profile”, and Pyxi goes.", [
        ("New", ["Ask Pyxi to get around the sites you’re signed in to: “go to settings, then privacy”, “open my profile, then go back home”. It takes the stops in order, in your own browser tab.", "Ask for help making a page, a group or an event, and Pyxi fills in the form with you. It asks before pressing the button that creates it."]),
        ("Better", ["Pyxi asks before it follows, joins, connects or changes who can see you on a site. Just looking around asks nothing extra."]),
        ("Fixed", ["Asked to go to or open something on your screen, Pyxi could point at it, say it was clicking, and not click. Now it clicks, and says so if it couldn’t.", "Asked for settings, Pyxi could stop at the menu they’re in. It now goes on until the page is open.", "If a window opens over the page while Pyxi is about to click, it looks again instead of clicking what’s there now.", "Pyxi could switch between two voices in the middle of a talk when the one you picked reached its daily limit. One voice now carries on, close to the one you picked.", "In some sites’ forms, Pyxi couldn’t tell which text box was which."]),
    ]),
    ("0.1.33", "27 December 2026", "Ask it to go through your inbox, or a list of thousands.", [
        ("New", ["Ask Pyxi to go through your unread email. In your own browser tab it opens them one after another, remembers what each one said, and puts a line for each on a card. It still asks before anything is sent or deleted.", "Ask it to go through all of a long list on a web page, even thousands of entries. It reads the whole list in the background and comes back with the ones that fit, with links.", "Say “open” and the name of something from your bookmarks, and Pyxi presses it on your bookmarks bar."]),
        ("Better", ["Ask about your email before your browser is connected, and Pyxi offers to connect it there and then, and starts on what you asked once it is.", "Long jobs in a browser tab no longer stop after 25 steps while they are getting somewhere."]),
        ("Fixed", ["“Go through my email” could be taken for writing one, and answered with “I can't read your mail from here”.", "Marks on a list could land on the row next to the right one.", "A card could drop a pick, run a bar through long names, or light up the smallest number as the best."]),
    ]),
    ("0.1.32", "27 December 2026", "Turn a drawing round, and 3D that shows what you asked to see.", [
        ("New", ["Ask to see a 3D drawing from the back, the side or above, and Pyxi redraws the same thing from there.", "Ask about your PC's memory and the card shows it, cached memory included, and says what is safe to leave alone."]),
        ("Better", ["Cars in 3D look like a studio photo: deep paint, tinted glass and light along every curve. Ask for one in any colour.", "3D models Pyxi builds have far more detail: rows of compressor blades in a jet engine, not a plain tube.", "Ask for a 3D model you’ve seen before and it’s there at once. Say “a new one” and Pyxi builds it afresh.", "Ask to see inside something and it opens straight away.", "Scout searches and reads pages first for a “find me” request, and opens a browser only if that isn’t enough. Anything it can’t find, like a price, is marked as not published.", "3D animals and people move the way you asked: falling, turning and landing, with the camera on their side."]),
        ("Fixed", ["A 3D model could open without its subject, such as a falling cat scene with no cat.", "Asked for the same 3D model a second time, Pyxi could say it was coming and show nothing. When it says it will show you something, it now does.", "A chart of worked-out numbers could open as a flat line at zero in some office apps. Every chart now carries its own numbers.", "Asked for “the minutes in my Docs folder”, Pyxi could look only for Word files and miss a text file. It now looks at every kind.", "When it finds nothing, it says so. It could stop at “looking for it”.", "A question asked in two breaths is answered once, not twice.", "Tables keep their rows and columns when Pyxi copies figures into a sheet, and an empty cell stays empty.", "Cards no longer sit on top of a 3D model."]),
    ]),
    ("0.1.31", "25 December 2026", "It looks again when a trouble comes back.", [
        ("Fixed", ["An app that froze again was called “already closed”, from the time before. Pyxi now looks again before it answers, and says when it is done.", "When the key you brought yourself reaches its limit, Pyxi says so. It used to say “try again”."]),
    ]),
    ("0.1.30", "25 December 2026", "Timers that mean it, and sheets that add up.", [
        ("Better", ["Name a timer, or set one for an hour and a half, and it counts down at once.", "Ask for the summary of a page and Pyxi reads that page, also in a window with no address bar.", "The browser your teammates use runs inside Chrome's own sandbox.", "Compare two documents and a clause that was rewritten counts as one change.", "Read this out loud, and Pyxi reads all of it, until you say stop.", "A tidied customer list writes every name and email the same way, and points out two rows that are nearly the same.", "A tidied list gets its column headings written one way too.", "A new row in a sheet gets the formulas the rows beside it have.", "Totals for each day or part of a table stand out from the rows they add up.", "“A haircut on Saturday”: the cards show Saturday's hours, and Pyxi says so when it couldn't find them.", "“In one line” gets one short answer.", "“Write a one page report for my manager from my sales spreadsheet”: Pyxi writes it in Word, and checks every figure against your sheet.", "Photos on slides are real photos. A labelled diagram is no longer cut in half to fill a cover."]),
        ("Fixed", ["A named timer could be saved as an alarm for nine in the morning. Pyxi no longer picks a time you didn't give.", "A new line in a budget could land on top of the total. Totals and charts now grow with the rows, and what is left over stays right.", "After a list was tidied, later edits could land on the wrong row.", "An amount is said once it is worked out, never before.", "An amount on the page you are reading is given as it is written there.", "Recolour a heading and its words stay readable.", "With a letter and a spreadsheet open side by side, Pyxi changes the one you named.", "Ask for a change to a document Pyxi just wrote, and it is made in the copy you have open.", "Changing a sheet no longer leaves notes you did not ask for.", "Put a repair back and the card says how your PC stands now.", "Stop it while it reads aloud, and Pyxi no longer says nothing was running.", "A form filled in and not sent stays open for you to check. It used to close.", "“Make me a presentation from this spreadsheet” always makes one.", "Dates that could be read two ways are read one way, and Pyxi says which.", "Pyxi set a spending limit and then said it couldn't. It now says what it did, and rent and the phone bill each keep their own amount.", "A write-up for IT never says you tried something you didn't.", "Asked what something in an article cost, Pyxi answers from the article and no longer looks in a shop.", "Slides no longer set a count against a sum, and a title names what the chart has on top.", "Advice on a slide follows the numbers in your sheet: what to build on is what sold most, and what needs work is what sold least.", "The summary of a page no longer adds a comparison the page doesn't make.", "“Put it back how it was” takes back the repair Pyxi just made.", "A question asked in Bangla is answered in Bangla from the first word, on the card too.", "Ask Pyxi to press a button along with something else, and it presses it. It used to only point.", "Labels on a drawing no longer lie on each other, and a cycle is drawn as one.", "Say no to a repair and Pyxi says it left things as they are, and nothing else.", "Type “pause the music” in Chat and it pauses."]),
    ]),
    ("0.1.29", "25 December 2026", "IT support that looks first, asks, and checks its work.", [
        ("New", ["Pyxi can mend a few PC troubles itself: a stuck app or print job, a muted speaker or microphone, a vanished taskbar, websites that won't open. A card says what it does, what it can cost and the way back. You press Allow, and Pyxi looks again to see if it helped.", "Ask for a write-up for your IT help desk: what was wrong, what was seen and what was tried, with your Windows name, addresses and passwords taken out. It is saved on your PC and sent nowhere.", "Coffee on the laptop, a swollen battery, a caller who got into your computer: the first steps are on your screen at once, in English or Bangla.", "Pyxi now also looks at browsers, Outlook and other Microsoft 365 apps, OneDrive, sign-in, the clock, and what changed on your PC lately."]),
        ("Better", ["Paste an error code and Pyxi says what it means, or that it doesn't know. It never makes one up.", "Pyxi remembers what you already tried on a trouble, and doesn't suggest it again.", "It looks at your PC before it guesses."]),
        ("Fixed", ["The step to take after the cause was sometimes shown but not said.", "Say no to a repair and Pyxi leaves it, and says so."]),
    ]),
    ("0.1.28", "24 December 2026", "Spreadsheets you'd want to keep open.", [
        ("New", ["Ask for a weekly schedule, a monthly budget, a meal plan, a packing or shopping list or a habit tracker, and it comes designed for what it is: a planner in coloured blocks, what is left at the top of a budget, boxes to tick.", "“My keyboard is typing the wrong letters” and “my laptop is hot and loud”: Pyxi checks for both, and tells you what it found.", "A timer shows its name and counts down at the top of your screen."]),
        ("Better", ["Slides that compare two figures show the figures, large. A short update stays a short deck, and no part of it is left out.", "Two quotes or two contracts side by side end with the one Pyxi would pick, and why.", "Meeting notes turned into an email come back as the email, ready to paste.", "The card for a new spreadsheet says what is in it.", "Asked about your PC, Pyxi no longer agrees that something happened when Windows has no record of it, and sends you to a setting only when that setting is the trouble."]),
        ("Fixed", ["Files are looked for in the folder you named first, and Pyxi says so when they aren't there.", "A new file is never mixed up with the one you have open.", "“How do I take a screenshot?” gets an answer, not a key press."]),
    ]),
    ("0.1.27", "24 December 2026", "Ask it to book, and it books.", [
        ("New", ["Asked to book something, Pyxi books it on the page you have open. It asks before holding a seat, a table or a time.", "“Find me the best headset under $40”, from any page: Pyxi goes through a hundred or so products and the reviews in the background, then shows its two or three picks on small picture cards at the side. Press one to open it.", "“Dinner tonight, Japanese, near me, within $30”: Pyxi goes through the places around you, reads their real menus, even the ones that are only a photo or a PDF, and shows two or three on cards with what to order. Then it asks if you'd like a table.", "Ask for a haircut, a dentist or a massage and the places near you come up as tickets, each with its own buttons: Book here, Website and Map. Pyxi asks before it confirms anything.", "Missed a card or a file? It waits in Chat, and under Recent. Open it from there, or say “show me those again”.", "A new first tour: Pyxi gets to know you, shows what's left of your day, and helps you add it to your browser in two presses and a paste.", "Ask for a drawing and watch Pyxi make it in Paint, sketched in pencil and painted in piece by piece: a 3D chess board, a sports car, a dragon at sunset. Then say “add a moon” and it does.", "Sketches of real people: drop in a photo, or name someone famous, and Pyxi draws them in pencil in Paint, stroke by stroke, and it looks like them.", "“Quiz me on my essay”: a quiz card comes up to play. Press an answer or say it, see at once if it's right and why, then go again on the ones you missed.", "Quizzes and flashcards become a slide game you click through, or a designed Word sheet to print, with the answers on their own page.", "“Find me this book for the cheapest”: Pyxi checks it is the exact book, then shows every way to get it from the lowest price up.", "“My laptop is so slow”, “no sound in my calls”, “the Wi-Fi keeps dropping”: Pyxi looks your PC over in a few seconds, shows what it found on a card, worst first, and takes you to the right setting. It only looks. Nothing changes unless you say so.", "Messy export? “Clean this up”: real dates, one spelling for each name, repeats and blank rows gone, and every order still there.", "“Paid sales by region and by product”, “my hours by week at $65”: a summary sheet with the key figures, live totals and charts.", "Compare two versions of a contract and see what changed, what it means and what to raise first. Two different quotes come side by side.", "Deleted a file by accident? Pyxi looks in your Recycle Bin, shows what is there and when it went, and takes you to it.", "Meeting notes in, an action list out, with who does what by when.", "“An invoice for 6 hours at $65 and a $210 setup”: one designed page with totals that add up, ready to send.", "A spreadsheet in, a monthly update out: slides with the real totals and a chart for each.", "Hand it an assignment: Pyxi fixes the mistakes, lays it out in APA, MLA or Chicago, or makes it tidy, and writes your answers into the spaces.", "A study timetable up to your exams, as a sheet, and reminders for the days your work is due.", "Get to know me: Pyxi looks at which apps you use and what you're busy with, shows you what it found, and remembers only what you tick.", "“Open the water cycle diagram”: Pyxi finds your file and opens it.", "A hands-free session: keep talking without holding the keys. You can steer a job by voice while it runs.", "Say “show numbers”, then “click 3”.", "Guide mode: Pyxi shows you each step and never clicks.", "Save a job by name and run it again with new words.", "Charts and pictures in Google Docs, Word and slides.", "The free trial and Starter now include two 3D models to try.", "Any folder you name can be tidied, not only the Desktop and Downloads."]),
        ("Better", ["New cards: the answer in one big line at the top, weeks and months as columns, winners as bars, two things side by side, and the panel to match.", "The first tour finds the browser you really use, and doesn't ask twice about something you skipped.", "3D explainers have a new look: real objects with the lights down, and Pyxi's firefly carrying each message between them.", "Pyxi no longer runs out of time looking things up and leaves the job itself undone. If it truly can't finish, it says so.", "Forms wait for your answers and use exactly what you typed.", "A spreadsheet has every column you asked for, or Pyxi tells you which one it couldn't fill.", "Give Pyxi your lab readings and it draws the graph, with an Excel file of the numbers and the chart to put in your report.", "Slides, documents and sheets come out designed: colours that suit the subject, photos and small pictures on slides, a proper title, tables and tips in documents, and key figures and clear charts in sheets.", "Say \"make this PowerPoint more beautiful\" about a deck, Word document or spreadsheet you already have, and Pyxi redesigns the whole file in a copy: new layouts, photos and colours, with every word, chart, note and formula kept.", "Focus timers: “start a 25 minute focus timer”, and Pyxi tells you when it is up.", "A short email or message is written on a card and copied, ready to paste. Pyxi sends nothing.", "Ask for a quiz or flashcards on any topic, with no notes needed.", "Diagrams have pictures for each step and a tidier layout, and pictures drawn in Paint have clear labels that point at the right part.", "Ask for one page and you get one page, with real lines to sign on.", "A Word file made into a PDF keeps its layout.", "PDFs that are all text get smaller again when you ask for a smaller one.", "A post or caption Pyxi writes shows on a card, and is already copied for you to paste. It says what you said, with no details added.", "Files Pyxi made for you open without asking to search your folders.", "Ask for something else while Pyxi waits for your OK, and it gets on with that. Say no to a booking, and it stays no.", "Pyxi starts sooner once it has clearly heard you.", "Figures that go into a document or a sheet are read from a page, not guessed.", "Quill's letters and invitations are saved with the name you give, in the folder you name.", "When an app or option isn't in a list, or a file has nothing to study in it, Pyxi says exactly that.", "Narrower access to Google Calendar. If Google asks you to connect again, that is why."]),
    ]),
    ("0.1.26", "3 December 2026", "Add Pyxi to your browser in one click.", [
        ("New", ["Chrome, Edge, Brave and Vivaldi add Pyxi from the Chrome Web Store, with no Developer mode. Then paste the code Pyxi copies for you."]),
    ]),
    ("0.1.25", "2 December 2026", "Smarter about what you mean.", [
        ("Better", ["“It” and “this” are what is on your screen.", "Picks show their own price and link.", "Discord and LinkedIn work in your own browser tab.", "When a job can't finish, Pyxi tells you why and what to do."]),
        ("Fixed", ["Many fixes from live testing."]),
    ]),
    ("0.1.23", "30 November 2026", "Replies start sooner.", [
        ("Better", ["Replies start sooner.", "Ask for a haircut, a dentist or a massage near you and Pyxi offers real places nearby, the ones that book online first."]),
        ("New", ["Help, Terms and privacy links in Settings.", "One free trial per computer.", "A refund or a disputed payment now ends the plan."]),
    ]),
    ("0.1.22", "30 November 2026", "Keys that change your work ask first.", [
        ("Better", ["Keys that change your work ask first.", "Teammates cost less to run."]),
        ("Fixed", ["A paid plan is no longer stopped by a missed payment notice or by the month's cap on free use."]),
        ("New", ["Terms and privacy policy for paid plans."]),
    ]),
    ("0.1.21", "29 November 2026", "Booking is quicker.", [
        ("Better", ["Pyxi finds the place first and asks which one, then books there.", "Zoom, scroll, save, undo, back and full screen happen at once, by the keyboard.", "Jobs no longer wait on the browser offer."]),
    ]),
    ("0.1.20", "29 November 2026", "A new, unsaved document is worked on through its own menus.", [
        ("", ["A new, unsaved document in any office app is worked on through its own menus.", "People invited by email can connect Gmail again."]),
    ]),
    ("0.1.19", "29 November 2026", "Spreadsheet questions are added up in code.", [
        ("Better", ["Spreadsheet questions are added up in code, in whatever office app the sheet is open, and Ledger edits it there too.", "Penny answers longer money questions (one company year by year, where your money goes, bank statements, bill splitting) and shows how each total was reached.", "Google now asks only for Calendar, Docs, Sheets and Slides. If you reconnect Google, mail is done in your own Gmail tab.", "A warmer, sharper Pyxi."]),
    ]),
    ("0.1.18", "27 November 2026", "Say “you can stop now” and Pyxi stops.", [
        ("Better", ["Saying “you can stop now” stops Pyxi.", "When a site turns Scout away, the card offers the same job in your own browser, and anything you ask for in your own browser is done there.", "Scout's result card has an Open button for the page it ended on.", "Reminders say what they are for, and remembering something is confirmed aloud."]),
        ("Fixed", ["Penny no longer counts a lender's payments as a subscription."]),
    ]),
    ("0.1.17", "27 November 2026", "Fixes from a first-run walkthrough.", [
        ("Fixed", ["Pyxi no longer asks before every tab it closes.", "It sees menus that open on busy pages.", "Charts made from totals have the right numbers.", "It says how far it got when a job in a browser tab runs long."]),
        ("Better", ["Scout answers from web search when a site blocks it.", "If Google is not connected, email and calendar requests are done in your own browser tab.", "A trial that is getting good use is shown the plans once."]),
    ]),
    ("0.1.16", "27 November 2026", "Plans, and a free trial.", [
        ("New", ["Sign in with Google to start a free trial, then choose Starter, Pro or Max inside Pyxi. You pay on Stripe's own page.", "The plan you press on the website's pricing page is kept ready for you.", "Meeting notes without a bot.", "Live captions with translation.", "Dictation anywhere.", "A photo made into a 3D model.", "Slide decks from Ledger."]),
        ("Better", ["Every failure now says what happened and what to do next."]),
    ]),
    ("0.1.15", "25 November 2026", "Maps picks fit the day you asked for.", [
        ("Better", ["Maps picks come from the whole list and fit the day you asked for.", "Pyxi stops instead of scrolling a page up and down."]),
    ]),
    ("0.1.14", "14 November 2026", "Screen reading works on every PC.", [
        ("", ["Screen reading works on every PC.", "A plan Quill writes can be made a PDF.", "The tour steps aside while you sign in to Google."]),
    ]),
    ("0.1.13", "14 November 2026", "A first-run tour.", [
        ("New", ["A first-run tour.", "An address check before mail goes out."]),
        ("Fixed", ["Many fixes from live testing."]),
    ]),
    ("0.1.12", "13 November 2026", "Pyxi changes the document you have open, directly.", [
        ("New", ["Pyxi changes the workbook, document or deck you have open in Excel, Word or PowerPoint directly, in a few seconds, without using your mouse.", "PDF forms: Pyxi reads the form, asks for your answers on one card with your saved details already typed in, and fills in exactly what you type."]),
        ("Better", ["Buttons, switches and tabs are pressed without the mouse.", "Names and addresses are heard better.", "Diagrams are drawn from a named type.", "3D models are checked before they are shown."]),
    ]),
    ("0.1.11", "10 November 2026", "Ledger does far more in documents, sheets and slides.", [
        ("New", ["Ledger fills and changes tables, moves charts, sorts, filters, formats and works with slides, in Google Docs, Sheets and Slides and in Excel, Word and PowerPoint files.", "Pyxi can paste a table straight into whatever is open in front of you.", "Shopping questions are answered with a card you can act on.", "Pyxi tells you out loud when background work finishes.", "Experimental: connect your browser in Settings so Pyxi can work in your own tabs."]),
        ("Fixed", ["Pyxi no longer loses what you said if you keep talking.", "Pyxi could stop reading the screen after its first click.", "The tray icon was missing."]),
    ]),
    ("0.1.10", "9 November 2026", "Alarms, timers and reminders set instantly.", [
        ("New", ["Alarms, timers and reminders set instantly.", "Pyxi sees all your screens and can work on any of them.", "Hold Ctrl and Win to dictate anywhere."]),
        ("Better", ["It stops as soon as a job is done, talks less and repeats itself less.", "Google is much faster."]),
    ]),
    ("0.1.9", "8 November 2026", "Lighter: about 300 MB instead of several GB.", [
        ("Better", ["Pyxi now uses about 300 MB instead of several GB, and rests when you're not using it.", "Faster 3D: models appear in seconds.", "Updates install themselves when your PC is idle, in a small Updating Pyxi window."]),
        ("New", ["New files from your teammates land in the notch, ready to open or drag out."]),
        ("Fixed", ["Settings fits its panel again.", "Opening Pyxi twice no longer starts a second copy."]),
    ]),
    ("0.1.8", "7 November 2026", "Cue cards point again.", [
        ("Fixed", ["Underlines, frames and lines are back on what each point of a cue card is about.", "Installing over a Pyxi that crashed no longer leaves it half installed."]),
        ("Better", ["Pyxi is quieter while it works: one short line, no running commentary."]),
    ]),
    ("0.1.7", "7 November 2026", "Pyxi speaks and hears Bengali.", [
        ("New", ["Pyxi speaks and hears Bengali.", "An Activity tab with undo.", "Stop everything, with Ctrl + Alt + End."]),
        ("Better", ["Pyxi can't approve its own cards.", "Cards show exactly what will be sent.", "Private apps are never captured.", "Hourly limits on emails and posts."]),
        ("Fixed", ["Pyxi not opening after the 0.1.6 update."]),
    ]),
    ("0.1.6", "7 November 2026", "Seven new teammates.", [
        ("New", ["Atlas plans trips from your booking emails.", "Penny tracks spending and budgets.", "Scribe turns meeting recordings into notes and action items.", "Sage makes flashcards and quizzes.", "Patch explains errors and fixes small scripts.", "Ditto repeats a task after watching you once.", "Trace finds where you saw something.", "Pixel handles any PDF or document job.", "Bills explained on the bill, forms filled from your CV, flight check-in when it opens, and cheaper elsewhere price tags.", "A background task tray."]),
        ("Better", ["A smaller installer that installs in under a minute.", "Less talking."]),
    ]),
    ("0.1.5", "6 November 2026", "Pyxi now updates itself.", [
        ("New", ["New versions download in the background, and the notch offers Restart to update."]),
        ("Fixed", ["Calendar events work again in every time zone."]),
    ]),
    ("0.1.2", "6 November 2026", "Connect Gmail, Calendar and Docs in Settings.", [
        ("", ["Connect Gmail, Calendar and Docs in Settings.", "Join the beta even if you already have an AI key on your PC."]),
    ]),
    ("0.1.1", "6 November 2026", "Bookings that stop at the till.", [
        ("New", ["Ask Pyxi to book a dentist, chiropractor or check-up, movie tickets or a table. Scout fills the booking in a browser you can watch, using details you save once in Settings, kept on your PC.", "It asks before the final booking click and never pays: at the payment page it hands you the window, then reads back the confirmation."]),
        ("Better", ["Keys and tokens that happen to be on screen are blacked out before anything is sent.", "Conversations are deleted after 30 days.", "Lookups don't repeat themselves.", "Window layouts, songs and volume take seconds instead of driving the mouse."]),
    ]),
    ("0.1.0", "6 November 2026", "The first Pyxi beta for Windows 10 and 11.", []),
]


def _groups(groups):
    out = []
    for name, lines in groups:
        tag = f'<b class="cl-tag {name.lower()}">{name}</b>' if name else ""
        items = "".join(f"<li>{line}</li>" for line in lines)
        out.append(f'<div class="cl-group">{tag}<ul>{items}</ul></div>')
    return "".join(out)


def changelog(mic):
    v, date, head, groups = CHANGES[0]
    rows = []
    for ver, d, h, g in CHANGES[1:]:
        rows.append(
            f'<li class="cl-row" id="v{ver.replace(".", "-")}"><div class="cl-when"><b>{ver}</b><span>{d}</span></div>'
            f'<div class="cl-what"><h2>{h}</h2>{_groups(g)}</div></li>'
        )
    return f"""
  <section class="hero page">
    {mic("Hey Pyxi, what's new?")}
    <h1>What's <span class="say">new</span></h1>
    <p class="lede">The newest is version {v}, from {date}. Pyxi updates itself, so if you have it, you have this.</p>
  </section>
  <section class="cl-latest tile butter" aria-label="Version {v}">
    <div class="cl-when"><b>{v}</b><span>{date}</span><em>The newest</em></div>
    <div class="cl-what"><h2>{head}</h2>{_groups(groups)}</div>
  </section>
  <section class="turn" aria-labelledby="h-before">
    <div class="turn-head">
      {{{{said: And before that?}}}}
      <h2 id="h-before">{len(CHANGES) - 1} earlier versions, newest first.</h2>
      <p class="lede">Written from the notes published with each release. Two early versions, 0.1.3 and 0.1.4, came out with no notes and are not listed.</p>
    </div>
    <ol class="turn-body cl-list" reversed>
      {''.join(rows)}
    </ol>
  </section>"""
