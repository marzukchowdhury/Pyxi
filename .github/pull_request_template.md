## What this changes

<!-- One or two sentences, in plain words. -->

Fixes #

## Why

<!-- What was wrong or missing. For a bug: what happened, and how to make it happen. -->

## How it was checked

- [ ] `pytest` passes locally
- [ ] A test was added or changed that would have caught this
- [ ] For a change in what Pyxi says or does: the relevant `scripts/scenarios.py` replays pass
- [ ] For the desktop app: `npm run typecheck` and `npm test` in `desktop/`, and tried in `npm run dev`

## Before merging

- [ ] No API keys, `.env` contents, tokens or personal data in the diff
- [ ] Only made-up names and example.com addresses in tests and docs
- [ ] Words users see: plain, no em dashes, no emoji
- [ ] No version numbers changed by hand (only `scripts/release.py` sets them)
