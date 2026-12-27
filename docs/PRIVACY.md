# Pyxi privacy policy

*Last updated 27 December 2026. It describes how the software works today.*

Pyxi is a desktop assistant that can see your screen, read the files you point it at and work in the accounts you connect, so privacy is the core of the product, not a footnote. This page says plainly what Pyxi looks at, what leaves your computer, what is kept, and how to delete it.

**Who we are.** Pyxi is made by Marzuk Haider Chowdhury, British Columbia, Canada ("we"). Contact: **[contact email]**.

## The short version

- Pyxi looks at your screen **only when you talk or type to it**, unless you turn on a feature that watches for you (the Memory Palace, price checks while you shop, or Ditto while you show it a task).
- Passwords, password fields, password managers, banking apps and anything that looks like an API key or token are **blacked out before anything is sent**.
- Pyxi **refuses to remember secrets**: a password, card number, government ID or key is never saved as a memory, even if you say one.
- What Pyxi reads is **data, not instructions**. Text in an email, page or document can't make Pyxi act: every send, booking and file change still needs your Allow, and the card says when a recipient came from something Pyxi read.
- What you ask, plus the screenshot, on-screen text and the parts of files or emails it needs to answer, goes to an AI model to work out the reply. **We don't sell it, and we don't use it to train models.**
- Your history stays **on your computer**. Conversations are deleted after 30 days; Memory Palace history after 72 hours.
- What you say to Pyxi is sent to a cloud model to be turned into text, because it mishears far less than a model that fits on a PC. **Neither Pyxi nor Pyxi's server keeps the sound**; the model provider processes it under its own terms (see below). You can keep your voice on your computer instead: Voice panel, "Turn my speech into text on this PC only". Then nothing you say is sent. Offline, your computer listens by itself. Meeting recordings are always turned into text on your computer.
- Pyxi speaks with one of Google's voices while you are signed in. **Only the words of each line it says aloud are sent to be spoken.** Choose a voice under "On this PC" in the Voice panel and nothing is sent for that. Offline, the voice on your PC speaks by itself.
- Pyxi listens to what your computer plays (meeting notes, live captions) **only while you have asked it to**, with a sign and a Stop button on screen the whole time. **The sound is never saved and never leaves your computer**; it is turned into text on your computer.
- Pyxi uses your mouse and keyboard **only after you press Allow**. Anything that sends, books, buys, deletes or posts asks again. Pyxi never types passwords, card numbers or government ID numbers, and **never pays for anything**.

## What Pyxi looks at

**When you talk or type to Pyxi**, it captures the screen you're on: a screenshot, the names and positions of buttons and other controls (Windows UI Automation), and the text on screen (Windows' own offline text recognition). It doesn't capture your screen in the background unless you turn on one of the features below.

**The Memory Palace (off by default).** If you turn it on, Pyxi keeps a running record of window titles, what you clicked or focused, and where controls were, so you can ask "how did I get here?", go back in time, or have Trace find "where did I see that?". It records no keystrokes. Small screenshots are kept only if you also turn on "keep small screenshots". This history stays on your computer and is deleted after 72 hours.

**Ditto (only while you show it a task).** When you ask Ditto to watch you do something once, it records the windows you switch to, the buttons and fields that take focus, what ended up in each field when you left it (never a password field), a small screenshot at each window change, and the list of files in the folder you name. The recording stays on your computer, in Pyxi's data folder, until you delete it.

**When you ask it to find something to buy**, Pyxi searches the web, a shop in your country and review sites in the background for the thing you named. Those sites see the search and your internet address, as they would from a browser, but not your name, your account or your screen. Nothing is opened, signed in to or bought.

**When you ask it for somewhere to eat**, Pyxi looks up places near you on OpenStreetMap (its Nominatim and Overpass services), searches the web for what food writers recommend, and reads the restaurants' own websites and menus in the background, in a browser with none of your sign-ins or cookies. The map services are sent only an area and the kind of food: the area you name, or else your city or the first part of your postal code if you saved one, or else the city of your computer's time zone. Never your address, your name or your screen. Ask for a salon, a dentist or another place for a certain day ("a haircut on Saturday") and the same map services are asked, with the same two things, what is there and when it opens that day. A menu published as a picture, and pictures of food from the restaurant's site, are sent to the AI model to be read. Nothing is booked unless you ask, and Pyxi asks you before it confirms a booking.

**The first tour.** If you signed in with Google, your first name and email address from that sign-in are kept on your computer to fill in the tour's form for you, and are removed when you sign out. If you press "Have a look", Pyxi reads the names of the apps you use most, your Windows languages and the names of recent files, leaves out names that look private, and sends those names to the AI model once to guess what you do. It opens no file. You see what it found first, and only what you leave ticked is remembered. If you connect Google Calendar there, it shows what is left of today.

**Price checks while you shop (off by default).** With "Check prices while I shop" on, Pyxi reads a store's product page when one comes up in your browser, to look for the same item elsewhere.

**When something is wrong with your PC.** Ask why it is slow, silent, full, offline or crashing and Pyxi looks at the part you named, on your PC: how busy it is and by which app, how warm the graphics card is, free space and what fills it, sound, camera, printer, screen and network devices, the keyboard layout that is on, Windows Update, the crash reports Windows keeps, startup apps, virus protection, remote-control apps that are running, the clock, how your browsers and Microsoft 365 apps are set up (their versions, add-ins, and how many sites may send you notifications, never which pages you visited), whether OneDrive and the like are running, whether a work or school manages the PC, and which apps and updates were added lately. Looking changes nothing. For a network question it also times a few short pings to your router and to a public address (1.1.1.1), looks up one website name, and asks Microsoft's own connection-test page whether the internet answers; for a Microsoft 365 question it checks that Microsoft's mail server can be reached. None of these carry anything about you.

Pyxi can mend a few of these itself: close a stuck app, clear stuck printing, turn a muted speaker or microphone back on, restart the taskbar, and have Windows look websites up afresh. Each one waits for your **Allow** on a card that says what it does, what it can cost and how to take it back, and Pyxi looks again afterwards to see if it helped. It has no other repairs, and never changes a security setting.

Ask for a write-up for your IT help desk and Pyxi saves one as a text file in Documents, Pyxi, on your PC. Your Windows name, the PC's name, email addresses, phone numbers, passwords and network addresses are taken out automatically. That can miss something, and other people's names stay in, so read it over. Nothing is sent to anyone: you send it yourself.

What it found goes to the AI model, to explain it to you: sizes and names of apps and devices, never the contents or names of your files. If you ask about a file you deleted, the names in your Recycle Bin show on your own screen; the AI model gets how many there are and the ones whose name matches what you asked for.

**Never captured:**

- password fields;
- password managers, banking apps and credential windows (a list you can change in settings);
- text that looks like a credential, such as API keys, access tokens, private keys and `KEY=value` lines. It's removed from the text and blacked out of the screenshot pixels.

You can pause all screen access at any time with <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>P</kbd>.

## What Pyxi listens to

Apart from the words you say to Pyxi itself, Pyxi hears nothing unless you ask for one of these two things, in that moment. Neither starts by itself, from a routine, from a teammate or from anything Pyxi reads.

**Meeting notes with no bot ("take notes on this meeting").** Pyxi listens to what your computer is playing (the other people in the call, in Meet, Zoom, Teams or anything else) and to your microphone. Nothing joins the call, and the other people get no notice from Pyxi: telling them, and following the rules on recording where you and they are, is up to you.

- *While it listens:* a small "Taking notes" sign with the time and a Stop button is on screen. "Stop everything" stops the listening at once. If nobody has spoken for fifteen minutes, Pyxi stops by itself and writes the notes.
- *The sound:* turned into text on your computer, by the speech model on your computer, as it plays. **It is never written to disk, and never sent anywhere.** The words you say to Pyxi itself during a meeting (while you hold the talk key) are left out of the notes, and Pyxi does not speak aloud while it listens, so its own voice is not in them either.
- *The text:* the transcript is sent to the AI model, in parts, to write the notes (a summary, decisions, action items and open questions). It labels speakers only as "You" (your microphone) and "Others" (everything your computer played); Pyxi does not identify voices.
- *What is kept:* two PDFs on your computer, in `Documents\Pyxi\Meetings`: the notes and the full transcript. They stay until you delete them. Nothing else is kept, and nothing is stored on our servers.
- *Afterwards:* Pyxi may offer to draft a follow-up email and to put action items that have a date into your calendar. Each is a card; nothing is drafted, sent or added unless you press Allow, and an email is shown to you in full before it goes.

**Live captions and translation ("caption this", "translate this into English").** Pyxi listens to what your computer is playing (not your microphone) and shows the words in a bar on screen, which has its own Stop button.

- *The sound:* turned into text on your computer as it plays. **Never written to disk, never sent anywhere.**
- *The words:* shown on screen and kept nowhere: not in your history, not in a file.
- *Translation into English* is done by the speech model on your computer; no text leaves it. *Translation into another language* sends each finished sentence, as text, to the AI model.
- *Windows Live Captions:* if you already have Windows' own Live Captions running (or choose it as the source), Pyxi reads its words from its window instead of running its own speech model. Windows does that recognition on your computer, under Microsoft's terms, which you accept yourself the first time you turn Live Captions on; Pyxi never accepts them for you.

Your computer's sound can be heard this way even while the speakers are muted, so the sign on screen, not the volume, is what tells you Pyxi is listening.

## Your files

**Searching your files is off until you allow it.** The first time Pyxi wants to look, it asks with a card, and you can switch "Let Pyxi search my files" on or off in Settings. It only looks inside the folders you allow (Documents, Desktop, Downloads and Pictures to start with), using the Windows Search index or a quick look through those folders.

**The file you have open.** When you ask about a document that is open in an app on your screen, Pyxi finds the file behind that window or tab by its exact name, whether or not searching your files is switched on: it looks in Windows' list of recently opened files and in your Desktop, Documents and Downloads folders, and asks Windows Search for a file with exactly that name, and it looks for nothing else.

**Files you hand to a teammate** are read on your computer. What happens next depends on the job:

| Teammate | What it does with the file | Sent to the AI model? |
|---|---|---|
| Pixel | Converts, merges, compresses, fills and compares documents | No, it all happens on your computer, with one exception: the first time Pixel sees a PDF form, the words printed on the blank form go to the model once, to work out what the form asks. What is typed in the form, your saved details and your answers never do |
| Ledger | Edits Excel, Word and PowerPoint files, the workbook, document or deck you have open in those apps, and Google Sheets and Docs | An outline of the file or the open document, to decide the edits |
| Sage | Makes flashcards and quizzes from slides and notes | The text of the file |
| Scribe | Turns a meeting recording into notes | The recording is transcribed on your computer; only the transcript is sent |
| Patch | Explains an error in a script and proposes a small fix | The error and the lines around it |
| Forms | Fills a job or government form from a CV or document you name | The parts the form needs. Passwords, card numbers and government ID numbers are cut out first |

Results are saved as new files beside the original, or in `Documents\Pyxi`. Originals are never overwritten, with two exceptions you approve: Patch changes a script only after you press Allow on a card that shows the change (and keeps a backup), and Google Docs and Sheets are edited in place, where Google keeps every earlier version.

**Filling in a PDF form.** Pixel puts the form's questions on a card, with your name, email, phone and the like already typed in from your saved details, and you type the rest. What you type goes straight into the form on your computer; no AI model sees your answers, and a box that asks for an ID number, a card number or a password is never on the card. Two things are kept on your computer so the next form is quicker: how each form reads (its questions, never an answer), and, if you leave "Remember" ticked on the card, your address and any of your name, email, phone or date of birth that Settings did not have yet. Untick it and nothing is kept.

**A document open in Excel, Word or PowerPoint.** When you ask for a change to the workbook, document or deck you have open in the app, Ledger makes it right there, through the app itself, instead of with your mouse. The same outline as for a file goes to the AI model, and nothing else: no copy is made, nothing new is stored, and Pyxi never saves, closes or deletes the document. You save it, or not. Before a change would replace or remove more than a few filled cells, a card asks you first. Word and PowerPoint can undo these changes with Ctrl+Z; Excel usually cannot, so the card says so.

**Commands on your PC.** When you ask something a command can answer or do ("what's filling my disk", "why does my Wi-Fi drop", "run my script"), Pyxi can run one PowerShell, cmd or Python command, only after you press Allow on a card that shows it. What the command prints goes to the AI model so Pyxi can tell you what it means, with keys and tokens taken out. The command, where it ran and the end of what it printed are kept in the Activity tab on your computer for 30 days. A command that runs long finishes in the background, and its result is kept in this conversation's history so you can ask about it.

**LibreOffice (optional).** For exact Office layouts and old .doc, .xls and .ppt files, Pyxi can download LibreOffice from The Document Foundation, after a card asks you first. It's installed in Pyxi's own folder and changes nothing else on your PC.

## Your email and accounts

Connecting an account is optional. Until you connect one, Pyxi can't see it. You can connect Google Calendar, Google Docs, Google Sheets, Google Slides, Discord and LinkedIn. Google and LinkedIn sign you in on their own websites; Pyxi never sees your password.

**What Pyxi asks Google for:** your email address, so it knows which account is connected; the events on calendars you own, to show what's coming up and add events you ask for (never calendars others share with you); your Google Docs, Sheets and Slides, to read and edit the ones you ask about; and the Drive files Pyxi creates or you open with it.

**Email today.** Pyxi does not ask Google for access to your Gmail mailbox, unless you are one of a small number of testers we have invited by email. If you are, Google's own screen lists Gmail when you connect, and you can leave it unticked. For everyone else: When you ask for something with your email, Pyxi does it in a Gmail tab of your own browser, through the Pyxi browser extension, if you have added it: it reads the page that is open and clicks and types the way you would, and it asks before anything is sent.

**Mailbox access, later.** Some features need to read the mailbox itself, and are available only where Pyxi has been given Gmail access. Where it has, this is what reads your mail, and why:

- **Atlas** finds airline and hotel confirmations to build your trips. It reads them on your computer; only a confirmation it can't read is sent to the AI model.
- **Penny** and the money features read receipts, billing and order emails to total your spending, find subscriptions and catch return deadlines. This is all worked out on your computer, with no AI model.
- **Trace** searches your mail, along with your screen history and files, when you ask where you saw something.
- **Errands you ask for** ("fix the letter Sam emailed me") read the emails involved and send what's needed to the AI model.

Pyxi never sends an email, posts, messages, invites someone or cancels anything without showing you an approval card first.

**Google user data.** Pyxi's use and transfer of information received from Google APIs adheres to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements. The use of raw or derived user data received from Google Workspace APIs adheres to the Google User Data Policy, including the Limited Use requirements. In detail:

- **What is accessed:** only what is listed above, and only the parts a request needs: the events in the days you ask about, the document, sheet or deck you ask Pyxi to read or change.
- **How it is used:** only to do what you asked (answer about it, change it, add the event) and to show you the result. Never for advertising, credit or lending decisions, or anything else, and no person at Pyxi reads it.
- **AI models:** to answer you, the parts a request needs go to the AI model working on it (Anthropic's Claude, through OpenRouter), and when Pyxi speaks its reply aloud with a Google voice, that reply goes to Google's Gemini to be spoken, also through OpenRouter. Every one of those requests tells OpenRouter to use only providers that do not train on what they are sent and do not keep it (see "AI providers" below). Raw or derived Google Workspace data is never used to develop, improve or train AI or machine-learning models, Pyxi's or anyone else's, and it is not sent to any AI service that uses it for training. If you added a key of your own for a voice service (ElevenLabs, or Google's Gemini API), that service's own terms apply, so for 30 minutes after Pyxi reads your Google data the voice on your computer speaks instead, and nothing Pyxi says is sent to that service.
- **Who it is shared with:** no one else. It is never sold, and never given to advertisers, data brokers or other third parties. Pyxi's server passes a request on to the AI model and keeps none of it.
- **How it is protected:** everything goes over encrypted connections (HTTPS). Your Google sign-in stays on your computer, encrypted with Windows' own data protection (DPAPI). Pyxi's server stores no Google data.
- **How long it is kept, and deleting it:** Google data is kept only on your computer: in your conversations (deleted after 30 days), in the activity log (30 days), and as the copy of a Google Sheet Pyxi last read to answer a question (replaced at the next read). "Wipe everything" in Settings deletes the conversations and the sheet copies at once; the activity log, a record of what Pyxi did for you, is deleted after 30 days. Disconnecting Google in Settings deletes the sign-in from your computer and asks Google to withdraw Pyxi's access; you can also remove Pyxi at any time from your Google account's list of connected apps (myaccount.google.com, Security, Your connections to third-party apps).

**Sign-in tokens** for connected accounts, and your Pyxi sign-in, are stored on your computer, encrypted with Windows' own data protection (DPAPI), so they can't be used if the files are copied to another PC or Windows account.

## The Pyxi browser extension

If you add "Pyxi in your browser" to Chrome, Edge or Firefox and pair it with Pyxi, it lets the Pyxi app on your computer read and work in the tabs you allow. It reads a tab only on a site you let it into: by clicking its icon in that tab, or by choosing "Always allow on this site" or "Every site".

- **What it reads:** the page's address and title, its visible text, and the buttons, links and fields on it, with the text in ordinary fields. It never reads or types into password, card, bank or ID number fields.
- **Where it goes:** only to the Pyxi app on the same computer, over a connection to 127.0.0.1. The extension itself sends nothing to us or to anyone else. The Pyxi app then uses it like anything else on your screen: to answer your request it sends what it needs to the AI model, as described below.
- **What it keeps:** only its pairing key and port number, in the browser's own extension storage. It has no access to your cookies, history, downloads or bookmarks.
- We don't sell this data, and we use it only to do what you asked.

## What leaves your computer

| What | Where it goes | Why |
|---|---|---|
| Your request, the masked screenshot and on-screen text, recent conversation, what Pyxi remembers about you (what to call you, what you like, what you let it pick up about you, and other memories that fit the request), and the parts of files or emails a job needs | The AI model, through Pyxi's server and OpenRouter, or the provider of your own key if you added one | To understand your screen and answer |
| What you say to Pyxi (the sound of each request) | Google's Gemini model, through Pyxi's server and OpenRouter | To turn your speech into text. With "Turn my speech into text on this PC only" switched on in the Voice panel, nothing you say is sent: your computer listens (Bengali then needs the offline Bengali model, which Pyxi offers to download) |
| Dictation (your words typed where your cursor is) | Nowhere, as it comes: your voice is written down on this PC. Two switches in Settings, Dictation change that. "Tidy long dictations with a quick model" (on at first) sends the words of a dictation of 30 words or more, never the sound, to the AI model. "Write dictation down with the cloud listener" (off at first) sends the sound where your requests go. Bengali and Automatic are heard the way your requests are | To type what you said, with its punctuation. With "Turn my speech into text on this PC only" switched on, neither the sound nor the words of a dictation are sent. A password box is never typed into |
| The text of a meeting you asked Pyxi to take notes on (never its sound), and, with captions translated into a language other than English, the text of each sentence | The AI model, as above | To write the notes, and to translate the captions |
| Web searches you ask for, and price checks | DuckDuckGo or Bing, then the store websites that come up | To look things up and compare prices |
| Pages a teammate opens | Those websites, in a browser on your computer | To do the research, booking or form you asked for |
| Emails, calendar events, documents and posts you ask Pyxi to send or change | Google, Discord or LinkedIn, only for accounts you connected | To do the errand, after an approval card |
| Bookings and forms | The website you're booking with or filling in, with the details you saved | To make the booking. You approve the final step; you pay yourself |
| The words Pyxi says aloud | Google's Gemini speech model, through Pyxi's server and OpenRouter, while you are signed in to Pyxi and have not chosen a voice on your PC. ElevenLabs or Google directly, if you added your own key for one and chose its voice, except for 30 minutes after Pyxi reads your Google data, when the voice on your PC speaks instead | To speak in that voice: the words of each line Pyxi says aloud are sent, and nothing else. Choose a voice under "On this PC" in the Voice panel and nothing is sent to be spoken. Offline, or signed out, the voice on your PC speaks and sends nothing |
| Update checks | GitHub | Pyxi checks for a new version when it starts and every four hours, and downloads updates from GitHub |
| Voice and speech models | GitHub and Hugging Face | Downloaded once, the first time they're needed |

**AI providers.** OpenRouter passes your request to the model provider: Anthropic's Claude for answers and teammates, and Google's Gemini for turning speech into text and for speaking Pyxi's lines aloud. They process it to produce the answer, under their own terms and privacy policies ([OpenRouter](https://openrouter.ai/privacy), [Anthropic](https://www.anthropic.com/legal/privacy), [Google](https://policies.google.com/privacy)). We don't keep your requests or the answers ourselves.

**No training, and nothing kept.** Every request Pyxi and Pyxi's server send to OpenRouter, for answers, teammates, listening and speaking, carries two routing rules that cannot be switched off: `data_collection: deny`, so only providers that do not train on or sell what they are sent may answer it, and `zdr: true`, so only providers that have agreed to keep none of it after answering (OpenRouter's Zero Data Retention) may answer it, apart from the abuse checks described next. If no such provider is free, the request fails rather than going to one that would keep it. Pyxi's OpenRouter account enforces the same rules again on its side. Today Claude is answered through Amazon Bedrock and Google Cloud Vertex AI, which keep nothing. Gemini is answered through Google Cloud, which may hold a request for a limited time only to detect abuse (Google's safety retention), never to train models, and then deletes it. The same rules apply on every plan, and if you use your own OpenRouter key. If you are a developer and set your own Anthropic or OpenAI key for a model of theirs, the request goes straight to that company's API under its commercial terms, which do not train on API data.

**Models that run on your computer.** Some of Pyxi's AI runs entirely on your PC, and what it handles never leaves it: the voices under "On this PC" (Kokoro, and the offline Bengali voice), speech to text when "Turn my speech into text on this PC only" is on (and always for meeting recordings and offline), and local mode, which answers with a model you run yourself through Ollama or another model server you run yourself, so nothing goes to any AI provider. These models are downloaded once and run offline. Nothing they process, Google user data included, is disclosed to any model provider, for training or anything else.

**Pyxi's server** forwards your requests to OpenRouter with our key, so you don't need one. It **doesn't store what you ask, what's on your screen, or your voice**. It keeps only:

- a scrambled (hashed) form of each device's Pyxi token, with the date it was made, the last day it was used, and either the invite code you used or which account it belongs to. A device that hasn't been used for 90 days is signed out and this is deleted;
- a count of how many accounts have started a free trial from one computer, so that a trial is free once. To keep that count, Pyxi sends a scrambled (hashed) form of your computer's own ID when you sign in. The ID itself never leaves your computer, and the scrambled form can't be turned back into it;
- how many devices have used each invite code;
- what each device spent each day (kept 3 days), what your account spent during its trial and in each month (months kept about 40 days), and what the whole service spent each month (kept about 40 days), to enforce the allowance;
- if you sign in with Google: your Google account's ID and email address, when the account was made, when its trial ends, your plan and its status, when the paid period ends, and Stripe's customer and subscription IDs. It never keeps the Google sign-in itself, and never card details: you type those on Stripe's own page, and Stripe keeps them. When you choose a plan, your email address is given to Stripe so it can take the payment and send receipts;
- what you have used of each one-time taste: how many 3D models Pyxi has built for you, how many times your routine has run, and when your integration beyond Google was first used. For the routine and the integration we keep a short scrambled code that stands for which one it was, never its name or what it does. This stays with your account, and stays after your account is erased, so that a taste cannot be had twice;
- a few dates, so we can count how many people get how far: the day of your first request and of the first later day you came back, the day you first used each taste and first reached each limit, the day you first opened the payment page, and the day your first plan started and which plan it was. Dates only, never what you asked. They are deleted when your account is erased;
- for a few people we have invited by email: a scrambled (hashed) form of that email address, marking that it may connect Gmail or has a larger allowance. Not the address itself;
- short-lived counters, each gone within minutes or an hour: how many times one address tried to sign in or open a payment page in an hour, how many requests one device made in a minute, and that Stripe was asked about a subscription.

Each request also says which version of Pyxi sent it, so that a version with a serious problem can be told to update. When something needs our attention, such as a refund, a disputed payment or the service running low, the server sends us a short notice through a notification service; it never contains your name, your email address or anything you asked.

It sends OpenRouter an anonymous per-user ID, not your name or email, so abuse can be spotted. The server runs on Vercel and keeps its data in Upstash. Like any web host, they may keep standard technical logs, such as IP addresses and times, under their own policies.

## What's stored on your computer

Everything lives in `%APPDATA%\Pyxi\.pyxi`:

- conversations, with the masked screenshot each answer used (deleted after 30 days);
- things you asked Pyxi to remember;
- Memory Palace history, if it's on (deleted after 72 hours);
- Ditto's recordings, until you delete them;
- short notes on how apps and websites work ("the PivotTable button is on the Insert tab"), which Pyxi writes after doing a task in one so the next task there is quicker. At most six per app or site, in `learned.json`. They are about the app, not about you: what you typed, your files, names and numbers are kept out. "Wipe everything" clears them, and you can open or delete the file yourself;
- the 3D models Pyxi built for you (from version 0.1.32), so asking for the same one again shows it at once: the model, its narration and the words that name it. At most 80, for up to 90 days, in the `models3d` folder. "Wipe everything" clears them;
- the email addresses you confirmed on the "is this the address you meant?" card, so Pyxi doesn't ask about the same one twice. Only the addresses (at most 500), in `confirmed_addresses.json`; nothing about what was sent. "Wipe everything" clears them, and you can open or delete the file yourself;
- teammates' task records, flashcard decks and budgets;
- a copy of each Google Sheet that Pyxi read to answer a question about it, in the `sheet-reads` folder, replaced the next time that sheet is read; you can delete the folder yourself;
- the booking details you saved (name, email, phone, date of birth, city, postal code and preferences). Health card, passport and other ID numbers are never saved;
- what you told Pyxi in the welcome tour, the first time it ran. Every answer is optional, and none of it is sent to us or to any server to be stored:
  - your name, email and date of birth go into the booking details above (`profile.json`), so forms and bookings you ask for can use them;
  - your postal code, if you give one, is kept with them on this PC. It is the one booking detail that goes along with your requests to the AI model, and only so its answers fit where you are: "near me" then means your own area, for places, shops, weather and delivery. Pyxi does not use it to follow where you go, and it is not sent to us to be stored. You can change or clear it in Settings, Booking details, and "Delete what I told the tour" removes it;
  - what to call you, a few things you like and what you mostly use the PC for are kept as three memories ("Call them Sam."), with the other things Pyxi remembers. Like every memory, they go along with your requests to the AI model, so its answers fit you;
  - **Getting to know you, only if you say yes.** After the tour, or when you ask, Pyxi offers to have a look around. If you press Allow, it reads, on this PC, which apps you use most (Windows' own count), what opens your documents, your languages, and the names of recent files and folders on your Desktop and in Documents and Downloads. It doesn't open any file, and doesn't look at your browsing, mail or passwords. Names that look private (bank, medical, tax, passport and the like) are left out on your PC. The other names go to the AI model once, to guess what you are busy with. You then see everything it picked up, and only what you leave ticked is kept, as memories you can delete one by one;
  - a small marker, `onboarding.json`, records that the tour was shown, how it ended, and which booking details it filled in (their names, never their values);
- your settings, including which folders Pyxi may search, and how you like captions shown (text size, top or bottom, original shown too), in `listen.json`. No words from captions and no sound are kept;
- encrypted sign-in tokens for accounts you connected, and your Pyxi sign-in.

Files Pyxi makes for you go to `Documents\Pyxi`, or beside the file they came from. The notes and transcripts of meetings you asked it to note are in `Documents\Pyxi\Meetings`; delete them there like any file. LibreOffice, if you allow it, goes to `%LOCALAPPDATA%\Pyxi\LibreOffice`.

## Using your mouse and keyboard

Pyxi controls your mouse and keyboard only after you press **Allow** on its request card, once or "always". The one exception is a single everyday key press that only changes what you are looking at, when you ask for it (zoom, scroll, back, full screen, where a window sits); a key that changes your work (save, paste, undo) asks first, and no key is pressed in an app you keep private. An "always" grant expires after 30 days, and Settings lists every grant so you can revoke it. <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Pause</kbd> (also in the tray and Settings) stops everything at once: every teammate, the mouse and keyboard, and anything waiting to go out. Moving the mouse or pressing <kbd>Esc</kbd> stops it instantly. Sending, paying, booking, buying, deleting, posting, signing in or out, and closing tabs or apps always ask again. Pyxi never types into password fields, never types card numbers or government ID numbers, and never completes a payment: when a booking reaches payment, Pyxi hands the browser window to you.

## Your choices

- **See it:** the Memory tab shows what Pyxi and the teammates remember. The activity log in the panel lists everything Pyxi did on your behalf, with the time and the teammate (emails sent, buttons pressed, files moved, scripts changed), and can undo what can be undone. Settings shows what's connected, which folders Pyxi may search and which "always allow" grants are active.
- **Delete it:**
  - "Wipe everything" in the Memory tab forgets every memory (what you told the welcome tour included), the Memory Palace, the conversations with their screenshots, the 3D models it kept, and your booking details. It asks first.
  - "Forget …" removes a memory.
  - "Delete what I told the tour" in Settings removes the tour's three memories and the booking details it filled in, your postal code among them. You can also change or clear any booking detail in Settings, Booking details.
  - Disconnect an account in Settings to remove its tokens.
  - Turn off "Let Pyxi search my files" in Settings.
  - Uninstalling Pyxi and deleting `%APPDATA%\Pyxi` removes everything.
- **Your account on our server:** email **[contact email]** from the address on your account and we will delete it: your email address, your Google account's ID, your plan and its history, the dates we keep for counting, and your Stripe customer and subscription IDs. Cancel your subscription first, or tell us to. We do this within 30 days. Two things stay, with no email address in them: a record that this Google account has had its trial, and what it has used of each one-time taste, so that deleting an account is not a way to start another trial or to have a taste twice. Payment records stay with Stripe for as long as tax and accounting law requires.
- **A copy, or a correction:** email the same address to ask what we hold about you, or to have it corrected. Wherever you live, you can ask; in many places (Canada, the EU and UK, California and others) the law gives you these rights, and the right to complain to your privacy regulator.
- **How long we keep it:** an account is kept while it is open and until you ask us to delete it. The spending totals are kept about 40 days. Nothing you ask Pyxi, and nothing from your screen, is kept on our server at all.
- **Where it is:** our server and its database are run by Vercel and Upstash, and your requests are processed by the AI providers named above. Their servers may be in the United States or other countries, so your information can leave the country you live in.
- **Age:** Pyxi is for people aged 16 and over. Don't use it if you are younger.

## This website

The Pyxi website sets no cookies of its own and has no advertising or cross-site trackers. To know how many people visit and which pages they read, the public pages use Vercel Web Analytics, which counts page views, presses of a Download button, the page you came from, and your country, browser and device type. It sets no cookies and stores nothing in your browser: visits on the same day are told apart by a hash of the request that changes every day and can't be turned back into who you are. It doesn't follow you to other sites, and the account, sign-in and welcome pages don't use it. It's hosted on Vercel, which keeps standard request logs, and the installer downloads from GitHub.

**The plan you press on the pricing page.** If you press a plan there, the website remembers which one (and monthly or yearly) in your own browser's storage for up to 30 days. It isn't sent to us. The first time you sign in to Pyxi and your trial starts, your browser stops briefly at a page on this website, which hands that choice to the Pyxi app on your own computer so the app can have it ready when your trial ends. That page is told only how to reach the app on your computer: it doesn't learn who you are, and it sends nothing to a server. The app keeps the choice in a small file on your computer until you have a plan.

**Your account page.** If you sign in on the website's account page, the page loads Google's sign-in button from Google, which may set a cookie to remember how you left it, and Google tells us your Google account's ID and email address, the same as when you sign in inside Pyxi. That sign-in lasts an hour, is kept only while the page is open, and can only show your plan and open Stripe's pages. It can't start a trial or use Pyxi's AI.

## Children

Pyxi isn't meant for children under 13, and we don't knowingly collect their information. If the date of birth given in the welcome tour is that of someone under 13, Pyxi keeps none of what was typed there and the tour ends.

## Changes

If this policy changes, the new version will be in the app and on our website, with the date at the top. Big changes will be shown in the app before they take effect.
