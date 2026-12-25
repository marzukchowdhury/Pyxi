# Pyxi threat model

*Short and practical, for the beta (7 November 2026). For deciding what to protect first and what a security tester should try. Update it when Pyxi gains a new way to act or a new place it reads from.*

## What we protect

| Asset | Where it lives | Why it matters |
|---|---|---|
| What's on the user's screen | Captured per turn; the Memory Palace (opt-in) keeps metadata | Anything the user can see, including private messages and documents |
| Their accounts (Gmail, Calendar, Docs, Sheets, LinkedIn, Discord) | OAuth tokens in `%APPDATA%\Pyxi\.pyxi\connectors`, DPAPI-encrypted | Read and send as them |
| Their files | Read on request inside allowed folders; outputs in `Documents\Pyxi` | Private documents; a write can destroy work |
| Their mouse and keyboard | `pyxi/hands.py`, after a card | Pyxi can do anything they could |
| The approval cards | The overlay and the panel | The one gate between a model's wish and the world |
| Personal details | Booking profile, memories, conversations, activity log | Identity, contacts, habits |
| The beta's money | The OpenRouter key on Vercel; per-tester tokens | Spending, and access for everyone |
| The update channel | GitHub releases, electron-updater | Code that runs on every tester's PC |

## Who might attack

- **A web page, email or document** the user (or a teammate) reads, carrying words aimed at the AI (prompt injection). This is the most likely attacker by far: anyone can send an email.
- **A website in the user's browser**, trying to reach the local brain on 127.0.0.1.
- **Another program on the PC**, or another Windows user, trying the same.
- **Malware running as the user.** It can read what the user can, so we mostly limit what it gains *through Pyxi* (it can't drive cards, and tokens are useless elsewhere).
- **A curious or abusive tester**, against the beta server: free model use, others' data, guessing invite codes.
- **Someone with a leaked secret**: the OpenRouter key, a tester token, the admin token, the Google client secret.
- **A compromised dependency or release**: a changed PyPI or npm package, or a fake update.

## Entry points and what guards them

| Entry point | Mitigations | Tested by |
|---|---|---|
| The brain's WebSocket and HTTP API on 127.0.0.1 | A per-launch key (the brain refuses everything without it), an Origin check against web pages, `/file` serves pictures only | `tests/test_brain_and_server.py`, `desktop/e2e/security.mjs` |
| The approval cards | A card shows exactly what will be sent, byte for byte. Pyxi's hands refuse Pyxi's windows; answers are ignored while Pyxi's own input moves; buttons take only trusted events | `tests/test_exact_cards.py`, `tests/test_own_cards.py`, e2e |
| Content the models read (mail, pages, documents, code, the screen) | The rule plus fencing in every prompt. Cards flag recipients, links and amounts from content. After reading, everything asks fresh (no "always"). Addresses from nowhere are refused | `tests/test_prompt_injection.py`, `tests/test_fresh_cards.py`, `scripts/injection_scenarios.py` |
| Outward actions (send, post, invite, book) | A card for each, and hourly limits that stop and ask. Stop everything. The activity log | `tests/test_limits.py`, `tests/test_stop_everything.py`, `tests/test_audit.py` |
| The mouse and keyboard | A card first; "always" expires after 30 days and is revocable; Esc or moving the mouse stops it; never in password fields or Pyxi's own windows | `tests/test_grants.py`, `tests/test_operator.py` |
| Screen capture | Private apps (password managers, banking, sign-in, UAC, lock screen, the user's own list) are skipped in front and blacked out elsewhere; secrets are blacked out of pixels and text | `tests/test_private_apps.py`, `tests/test_secrets.py` |
| Electron windows | Sandbox, context isolation, no Node, a strict CSP, no popups or navigation, links limited to http and https, no running files | `desktop/e2e/security.mjs` |
| Scout's browser | Its own profile in Pyxi's data folder (never the user's), no CDP attach, Otto's guardrails (confirm sensitive clicks, no password or card fields) | `tests/test_scout_profile.py`, Otto's tests |
| The user's own browser tabs (the extension, and "tab on screen" through UI Automation) | Pairing proven both ways (ECDH and a code shown only in Pyxi's Settings), every message MACed with a counter, the link key under DPAPI. A card before working on a site, and again for every new site or for an address Pyxi wrote; sends and submits ask again. Password, card, ID and file fields refused; private pages skipped; tab text fenced; actions logged | `tests/test_browserlink.py`, `docs/SCREEN-TAB-CHECK.md` |
| Links Pyxi opens (`open_url`) | http and https only. After reading an email, a document, a spreadsheet or a signed-in tab, a site the user didn't name asks on a card that shows the whole address | `tests/test_links_after_reading.py` |
| Programs Pyxi opens, buttons it presses without the mouse | Only a fixed list or the Start menu's and desktop's own apps, never a path. Presses refuse Pyxi's own windows and run under the hands card. The same goes for what the hands do to a control itself (set a field, choose a row by name, set a switch, walk a menu): only in the window in front and its own dialogs and menus, never a private app or another window of the same program, never a password field (not written, not read), and a send, delete or close is asked about first as for a click | `tests/test_instant.py`, `tests/test_direct_press.py`, `tests/test_controls.py` |
| Privacy settings the model can change | Speech goes back to the cloud only on the user's own words; private apps, grants and file access change only from Settings | `tests/test_links_after_reading.py` |
| Stored secrets | DPAPI (CurrentUser) for OAuth and beta tokens; a corrupt file means sign in again | `tests/test_secretstore.py` |
| Memory and logs | No secrets in memory (Pyxi's or the teammates'); "Forget this" and "Wipe everything"; logs scrubbed of emails, phones, names in paths and tokens | `tests/test_memory_hygiene.py`, `tests/test_logscrub.py` |
| The beta server | Hashed tokens; per-tester usage only; revoke a device, a code or everyone; a join rate limit; daily and monthly caps; stores only counts and costs | `cloud/test/beta.test.ts` |
| Statement files, a sheet's rows, the list on a page, a receipt for splitting (0.1.19 on) | Read and added up in code, never by a model (`agents/statements.py`, `agents/sheet_ask.py`, `agents/penny_history.py`, `companion/splitbill.py`). What they hold reaches the model only as a figure and a name, on the same fenced route as any job's result. Arithmetic a model writes for a sheet is plus, minus, times and divide only: no powers, no names, no calls, a length limit | `tests/test_statements.py`, `tests/test_sheet_ask.py`, `tests/test_penny_history.py`, `tests/test_splitbill.py` |
| The file behind a window (`companion/opendoc.py`) | Found only from the window's title, a file a teammate just saved, or Windows' own Recent list; never by guessing. A window the user keeps private is left alone. Ledger works on a copy | `tests/test_opendoc.py`, `tests/test_sheet_followups.py` |
| One-keystroke shortcuts (`companion/shortcuts.py`) | A fixed list; nothing on it closes, deletes or sends. A key that only changes the view is pressed at once. A key that changes work (save, paste, cut, undo) asks on a card like any keyboard use, with no "always" after outside content was read, and never on a turn the user didn't start. No key goes to a private window, or to any window but the one in front | `tests/test_fast_paths.py` |
| Booking's search for a place (`booking_find.py`) | One web search. Results are filtered to https and to what was asked; a result is only ever offered as a choice or used as the page a booking starts on, and the booking's own cards (before it starts, before its last click, never paying) are unchanged | `tests/test_fast_paths.py` |
| Money that comes back, repeat trials, unused devices (0.1.23 on) | A charge refunded in full or disputed ends the plan and cancels the subscription at Stripe; which account it is comes from Stripe's record of the charge, never from the event's own claim, and a refund of an older payment ends nothing. One computer starts a few trials: the app sends a salted hash of the machine's id, never the id (`pyxi/deviceid.py`). A device unused for 90 days is signed out | `cloud/test/safety.test.ts`, `tests/test_server_switches.py`, `tests/test_account.py` |
| The founder's switches and notices | Pausing every reply and refusing an app version need the admin token and work at once from the store. A refused version updates itself: the app asks only Pyxi's own server over https, and an odd answer is never read as "reinstall" (`desktop/src/main/withdrawn.ts`). Notices to the founder name an account only by its Stripe customer id, go only to an https address the founder set, and a failure to send one never fails a request (`cloud/lib/alert.ts`). `/api/health` shows what is wrong in one word and no setting's value | `cloud/test/safety.test.ts`, `desktop/src/main/withdrawn.test.ts` |
| Founder's grants by email (Gmail, a larger allowance) | Only with the admin token; kept as a hash of the address; the app takes only a plain `true` from the server; an allowance is capped | `cloud/test/accounts.test.ts`, `tests/test_google_without_mail.py` |
| Model use on the server | Each account is held to its plan's allowance, a per-minute limit, and a cap for the month; a reply cut off before its cost arrives is counted by estimate; a paying customer's plan is re-read from Stripe before it is refused | `cloud/test/accounts.test.ts`, `cloud/test/billing.test.ts` |
| Commands Pyxi runs (`companion/shell.py`, 0.1.27 on) | One PowerShell, cmd or Python command per step, on a card that shows the exact script, the shell and the folder, with no "always". Never as administrator (refused outright when Pyxi itself is elevated), hidden, stopped after 60 seconds (300 at most), with Pyxi's own keys and anything shaped like a key taken out of its environment. Refused even with an Allow: wiping a drive, Windows, Program Files or a profile folder (paths read through environment variables, `~` and `..`), turning off Defender, the firewall or UAC, download-and-run, encoded or hidden commands, elevation, machine-wide registry writes, new users or passwords, a shutdown not asked for. A routine, a page or an email can only start a command that only looks; a command found in what Pyxi read is flagged on its card. Its output is fenced as data. Every run, refusal and "Don't" is in the activity log. Typing into a terminal gets the same check, and an admin terminal is refused | `tests/test_shell_classify.py`, `tests/test_shell_run.py`, `tests/test_shell_brain.py`, `tests/test_operator_terminal.py` |
| Looking over a PC with a problem (`companion/pc_check.py`, 0.1.27 on) | A fixed list of read-only questions to Windows, with no words of the model's in them; the model only picks which areas. Findings are fenced as untrusted (a device or an app can be named anything). Nothing is changed. The app and the error code a question names only choose what is looked up. File names from the Recycle Bin stay on the screen, but for the one asked about | `tests/test_home_worker.py`, `tests/test_support_tickets.py` |
| Mending a PC (`companion/pc_fix.py`) | A fixed list of seven small repairs in Pyxi's own code. The model picks one by name and, for an app, names one that is running; it never writes a command, and its own repair commands are turned away while a trouble is open. A part of Windows or of what protects the PC is never closed, and an app only when the user's own words ask for it. A card shows how it stands, what the repair does, what it can cost and the way back. The same look is taken before and after; what can be taken back is taken back when it didn't help. A no ends it for that turn. Never from a routine, a page or an email; every one is in the activity log | `tests/test_support_tickets.py` |
| The write-up for a help desk (`companion/pc_case.py`) | Written only when the user asks, saved on the PC and sent nowhere. What was seen and done comes from Pyxi's own record, not the model; guesses are marked as guesses. The user's Windows name, the PC's name, addresses, numbers, passwords and keys are taken out by pattern, which can miss some, so the card asks them to read it over | `tests/test_support_tickets.py` |
| Dependencies and releases | A hash-pinned installer lock; a dependency audit and a key scan in the release script; Dependabot | `tests/test_installer_lock.py`, `tests/test_security_check.py` |

## Risks that remain

In rough order of how much they worry us:

1. **Unsigned installer and updates.** Until code-signing (`docs/LAUNCH-SECURITY.md`), Windows can't vouch for the publisher. And electron-updater on an unsigned app trusts GitHub plus HTTPS alone. A stolen GitHub account would mean a malicious update for everyone.
2. **Scout following a page elsewhere.** Scout's own browser (bookings, research) doesn't ask before simply opening another site, so an injected page could send it on with task details in the address. A booking's task carries the user's name, email and phone. It's told not to, and it asks before sensitive clicks. (Work in the user's own tabs does ask for every new site.)
3. **Links from public pages and searches open without a card.** After Pyxi reads private content (mail, documents, signed-in tabs) a link to an unnamed site asks first. But after a web search or a public page, a talked-into model could still open a phishing page (http and https only; nothing is typed or sent).
4. **Malware running as the user** can read Pyxi's data folder (DPAPI doesn't stop the same user), and could drive the real mouse onto a card. Real input from malware is indistinguishable from the user's.
5. **Model providers see what's sent.** Prompts, screenshots and the parts of mail and files a job needs go to OpenRouter and the model provider. That's limited by their policies, and by turning off logging on the account.
6. **Prompt-injection resistance is statistical.** The models usually refuse (7/7 in the scenarios), but the cards are the real guarantee. A user who clicks Allow without reading can still be fooled; the cards' warnings are the last line.
7. **The Google OAuth client secret ships in the installer** (normal for desktop apps; Google treats it as not secret). Its abuse would show up as quota on the project.

## When to update this

- A new teammate or tool that can send, write, click or buy.
- A new place Pyxi reads from.
- A new server or service.
- Any change to the cards, the brain's API or the update channel.
