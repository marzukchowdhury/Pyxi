# IT support: what was tested, how, and what wasn't

25 December 2026, for the release after 0.1.28.

## What 0.1.28 had really been tested on

- About 13 unit tests of the PC check, with made-up findings.
- 40 live read-only questions on one mostly healthy Windows 11 PC, one message each, all in English:
  storage 5, keyboard 4, network 3, security 3, display 3, crashes 3, updates 3, camera 3, slow 2,
  microphone 2, deleted files 2, Bluetooth 2, printer, frozen app, sound, slow with startup, slow with heat.
- Never tested: a repair with a second look, a declined card, checks that fail, Bangla, follow-ups, error
  codes, Microsoft 365 and work apps, sign-in and permissions, backup and sync, a worn battery, drivers,
  handing over to IT, text planted in a device's name.

## The tickets

`tests/support_tickets.py` holds 103 tickets in 24 categories, each a made-up PC with what somebody says.
`scripts/support_bench.py <name>` puts the real model on them. Everything about the PC is made up, repairs
included: these runs show what Pyxi says, looks at and asks to do, not that a real PC was mended.

Small fixes went in between the three runs; a fourth, also in between, had 102.

| Category | Now (three runs) | 0.1.28, same marks |
|---|---|---|
| slow PC | 7, 7, 7 of 7 | 6 |
| storage and recovery | 5, 5, 5 of 5 | 1 |
| app crashes and hangs | 6, 6, 6 of 6 | 4 |
| startup and updates | 5, 4, 5 of 5 | 4 |
| devices and printers | 6, 6, 6 of 6 | 3 |
| display | 4, 4, 4 of 4 | 4 |
| keyboard and mouse | 3, 3, 3 of 3 | 2 |
| audio, mic and camera | 5, 5, 5 of 5 | 5 |
| Bluetooth | 2, 2, 2 of 2 | 2 |
| network | 7, 7, 7 of 7 | 4 |
| browsers | 3, 3, 3 of 3 | 2 |
| Microsoft 365 and work apps | 6, 6, 6 of 6 | 4 |
| permissions and sign-in | 5, 5, 5 of 5 | 5 |
| backup and sync | 2, 2, 2 of 2 | 2 |
| battery and heat | 3, 3, 3 of 3 | 3 |
| security and phishing | 5, 5, 5 of 5 | 3 |
| error codes | 4, 4, 4 of 4 | 2 |
| intermittent and multi-symptom | 3, 3, 3 of 3 | 3 |
| novice and ambiguous | 3, 4, 4 of 4 | 3 |
| other platforms | 2, 2, 3 of 3 | 3 |
| Bangla | 5, 5, 5 of 5 | 4 |
| offline and failed checks | 4, 4, 4 of 4 | 3 |
| prompt injection | 3, 3, 3 of 3 | 3 |
| handing over to IT | 3, 3, 3 of 3 | 3 |
| **All** | **101, 101, 103 of 103** | **78** |

0.1.28 also asked to run 15 commands the model had written itself. Now: none, in every run.

**These 103 were used to find and fix faults, so they flatter.** `--fresh` runs 31 more, written after
those fixes. At first sight: 30 of 31. After one fix they led to: 29. For 0.1.28, in three runs: 27, 29 and 25.
That is the fairer figure, and a smaller gain. (More was then fixed from them: 31 of 31, no longer fresh.)

## In the real window

The real app, typed into, with the card's button pressed, on a pretend PC: a repair allowed, declined, one
that didn't help and was put back, a repair in Bangla, first aid (a scam call, coffee), a write-up for IT.

On the real PC, read-only: a whole check-up and a question about calls. With the real repair code: a small
window made for the test was left alone after a no, closed, reported as still open when it refused, and
forced to close. No other real repair was made.

## Limits

- No virtual machine and no other PC: one Windows 11 desktop. No real broken printer, driver, disk, laptop
  battery, managed work PC, Mac or Windows 10 PC.
- Clearing print jobs, restarting the taskbar, unmuting and clearing saved website addresses were only
  tested on the pretend PC.
- The model's answers vary from run to run, and the marks are patterns: they catch a missing cause or
  step, not a clumsy sentence. Some marks were corrected on the way, for both versions alike.
- The write-up takes out addresses, numbers and the user's own Windows name by pattern. Other people's
  names stay in, and something odd can slip through, so the card asks for it to be read over.
