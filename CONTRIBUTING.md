# Working on Pyxi

How changes get from an idea to the people using Pyxi. Short on purpose: the team is small,
and this keeps `main` working and users safe without slowing anyone down.

## Getting set up

Follow **Quickstart (from source)** in [README.md](README.md): Windows 10 or 11, Python 3.11+,
Node 20+. Without an API key Pyxi runs in demo mode. For the real brain, put your **own** key in
your own `.env` (it is never committed) and set a credit limit on it.

Otto, the browser-agent engine, is its own repository
([marzukchowdhury/otto](https://github.com/marzukchowdhury/otto)) and is installed with Pyxi.

## The cycle for every change

1. **An issue first.** Every bug or feature starts as a GitHub issue: what's wrong or missing,
   how to make it happen, and what "done" means. Use the templates. Small fixes can skip this.
2. **A branch from `main`**, named for what it does: `fix/svg-link-crash`, `feat/task-tray`,
   `docs/setup-steps`. One change per branch.
3. **Code and a test.** A bug fix comes with a test that fails without the fix. Fix the cause,
   for every case like it, not just the one example that was seen.
4. **Check it locally** (see below), then commit and push the branch.
5. **A pull request** into `main`, linked to its issue (`Fixes #12`). Fill in the template.
6. **CI runs** on the pull request: the Python tests, lint on the files you changed, and the
   desktop typecheck and tests. Red means it can't merge.
7. **Review.** The founder approves every pull request before it merges. Answer comments with a
   new commit on the same branch.
8. **Merge, then delete the branch.** The issue closes by itself.

Nobody pushes to `main` directly, and nobody merges their own pull request.

## Checking a change locally

```bash
.venv\Scripts\activate
ruff check <the files you changed>   # check only, never ruff format
pytest -q
```

For the desktop app:

```bash
cd desktop
npm run typecheck
npm test
npm run dev                        # and try the change by hand
```

When a change affects what Pyxi says or does, also run the real-model replays for that area,
for example `python scripts/scenarios.py 1 simple`. They cost a few cents on your key, so they
are not part of CI.

## Rules that always apply

- **No secrets in the repository.** API keys, tokens and `.env` contents never go into code,
  tests, docs, issues or commits. If one slips in, tell the founder at once: the key must be
  replaced, not just deleted.
- **This repository is public.** Tests and docs use made-up names and `example.com` addresses.
  Nothing from anyone's real Pyxi data (its database, logs, recordings) is copied in.
- **Words users see** are plain and short, with no em dashes and no emoji.
- **Versions are not edited by hand.** Only `scripts/release.py` sets them.
- **Don't change** `.github/` (CI, CODEOWNERS, templates) or release scripts without asking first.
- **Security problems** are reported privately (see [SECURITY.md](SECURITY.md)), never in a
  public issue.

## Releases

The founder releases, about every one or two weeks:

1. **Freeze**: for a day or two only fixes merge.
2. **Check**: the full tests, the scenario replays, and the by-hand list in
   [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) on a clean PC.
3. **Early build first** for testers (`python scripts/release.py <version>-beta.1 "..." --preview`),
   then the public release with plain release notes.
4. **A hotfix** is a small branch, a quick pull request, and a patch release.

## Changes to Otto

Otto follows the same cycle in its own repository. When Pyxi needs an Otto fix, it is merged
in Otto first; Pyxi then uses that Otto version, so a Pyxi build never depends on Otto code
that hasn't been merged.
