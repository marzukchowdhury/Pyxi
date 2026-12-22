# Pre-release security checklist

`scripts/release.py` runs the **automated** part and stops if anything fails. It prints the **by hand** part before it publishes. `python scripts/release.py --checklist` prints this list without releasing anything.

## Automated (release.py runs these)

- The Python tests, `pytest`. These include the prompt-injection red team, the card, limit and stop tests, and the launch-key tests.
- The desktop typecheck and unit tests (`npm run typecheck`, `npm test` in `desktop/`).
- The beta server's tests (`npm test` in `cloud/`).
- The key scan of everything that ships: no keys, tokens, invite codes or personal files in `app.asar`, the bundled Python or the packs.
- The dependency audit, `scripts/security_check.py`: nothing high or critical in what ships.
- The installer's Python is installed from the hash-pinned lock, `requirements/installer.txt` (`build_installer.py` stops if a dependency isn't locked).

## Early builds

An early build is a fix for people to try before everyone gets it. Only apps with **Get early builds** switched on in Settings take it.

```bash
python scripts/release.py 0.1.25-beta.1 "What to try." --preview
```

- **The version** is the next public version with `-beta.N` after it: `0.1.25-beta.1`, then `0.1.25-beta.2`, then the public `0.1.25`. The word is always `beta`. The script stops if the number is not after the public one, if a `-beta` version is given without `--preview`, or if `--preview` is given with a public version.
- **What it does:** runs the same automated checks, builds the installer, and publishes a GitHub pre-release `v0.1.25-beta.1` with the installer, its blockmap, the voice pack, and the update file twice (`beta.yml` and `latest.yml`). Then it checks that GitHub's latest link still gives the public version, and that the early build's own files name the new one.
- **What it does not touch:** GitHub's latest release, so the website's download button and every app without the switch stay on the public version. The Firefox add-on, which lives at the latest link, is not part of an early build. Nothing is committed: the version files are set for the build and put back as they were.
- `--build-only` and `--publish-built` work as they do for a public release: build, install and try it by hand, then publish that same build.
- If the check afterwards says the latest link now gives the early build, delete that release on GitHub at once: everyone is being offered it.
- The by-hand list below applies to an early build too, except its last line: install from the pre-release's own page, and check the update reached an install with the switch on and did not reach one with it off.

## By hand

- [ ] Run the real app's security check: `cd desktop && npm run build && node e2e/security.mjs` (all checks pass).
- [ ] If prompts, tools or models changed: `python scripts/injection_scenarios.py` (a few cents), and read any FAIL.
- [ ] Install the new build on a clean Windows account. Check:
  - the brain starts and the notch connects;
  - an Allow card works;
  - Stop everything (Ctrl+Alt+Pause) stops a running job.
- [ ] New ways to send, write, click or buy since the last release each have a card, an hourly limit, an activity-log entry and a test, and appear in `docs/THREAT_MODEL.md`.
- [ ] New places Pyxi reads from are fenced as untrusted (`pyxi/safety.py`) and counted for fresh cards.
- [ ] Any new data Pyxi stores or sends is listed in `docs/PRIVACY.md` and `SECURITY.md`.
- [ ] Beta server changes are deployed, and `ADMIN_TOKEN` is set. The OpenRouter key has its credit limit, and logging and training are off.
- [ ] The release's words for the website's What's new page are in `NEXT`, at the top of `website/site/more.py`. `release.py` stops without them, and puts them on the live page once the release is out.
- [ ] Release notes say plainly if anything changes for testers (for example "connect Google again").
- [ ] After publishing: install from the website's download button, and check the update reached an older install.
