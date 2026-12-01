# Pyxi website

The marketing and download site ("Say it"): home, what it does, the team, pricing, questions,
download, the privacy policy and terms (from `docs/PRIVACY.md` and `docs/TERMS.md`), what's new,
and the account pages. Plain HTML, one stylesheet and one small script, built with Vite.
It deploys to Vercel as its own project, separate from the beta server in `cloud/`.

```bash
npm install
npm run dev        # http://localhost:5173
npm run build      # dist/
```

## The pages are generated

Every `.html` file in this folder is written by `site/build.py` and committed, because Vercel runs
only `npm run build` (no Python). Never edit them by hand.

```bash
..\.venv\Scripts\python site/build.py           # write the pages
..\.venv\Scripts\python site/build.py --check   # change nothing; exit 1 if a page is out of date
```

- `site/pages/*.html` are the page bodies, with a few comment lines at the top (title, description,
  the closing call's headline, `robots: noindex`) and some shorthand; `site/build.py` explains both.
- `site/build.py` adds the header, the footer and the `<head>` (canonical link, social preview),
  and renders the privacy policy and the terms from `docs/`, copying them to `content/`.
- `site/scenes.py` holds the little scenes on the team page and the "anatomy of a reply";
  `site/more.py` holds "Ask it yourself", the receipt and the changelog (`CHANGES`, written by hand
  from the release notes kept in `site/releases.json`).
- `src/say.css` and `src/say.js` are the stylesheet and the script for every page. `src/build3d.js`
  is the live 3D stage, and `src/pages/account.js` runs `/account`.
- The version, size, download address, contact email and site address are not written into the
  pages: they stay as `{{version}}` and so on, and `vite.config.js` fills them from
  `site.config.json` at every build. A new version number alone needs no run of the script.
- `npm run build` stops, and says what to run, if the policy or the terms in `docs/` have changed
  since their pages were made, or if the changelog does not start at the version in
  `site.config.json`.
- A new page: add `site/pages/<name>.html`, run the script, and add the name to `PAGES` (or
  `HIDDEN`, for a noindex page) in `vite.config.js`. The sitemap is made from `PAGES`.
- `scripts/site_check.py` checks the built site in a browser (see its first lines).

## One place to change things

`site.config.json` holds every value that changes between releases:

| Key | What it is |
|---|---|
| `downloadUrl` | Where every "Download for Windows" button points. The installer (about 304 MB) is too big for a Vercel static file, so host it on GitHub Releases or Vercel Blob and paste the URL here. |
| `downloadFile`, `downloadSize`, `version` | Shown next to the buttons. |
| `siteUrl` | The deployed address, used in canonical links and social previews. |
| `macDownloadUrl` | Optional. The Apple silicon `.dmg` on a GitHub release (its name has the version in it, so update this with each Mac release). When set, "Download for Mac" buttons and the Mac install steps (`/download#mac`) appear, in place of the waitlist. Leave it empty until a Mac build has been tried on a real Mac. |
| `macIntelDownloadUrl`, `macDownloadSize` | Optional. The Intel `.dmg`, and the size shown next to the Mac button. |
| `macWaitlistUrl` | Optional. When set (and there's no Mac download), "Join the Mac waitlist" links appear. With neither, the site says "Mac is next on the roadmap". |
| `contactEmail` | Optional. Fills the contact placeholder in the privacy policy and the "No code yet?" line. |

## Motion

With "reduce motion" on (Windows: Settings, Accessibility, Visual effects, Animation effects off)
the pages stay calm: nothing types, no clip starts by itself, and the 3D models are simply there.
Add `?motion=1` to the URL to show the full motion anyway, for example in a demo on a PC with
animations turned off.

The earlier design's sources (`src/main.js`, `src/firefly.js`, `src/styles.css`, `src/pages/*`
other than `account.*`, `partials/`) are no longer used by any page.

## Images

- `python scripts/images.py` makes the WebP screenshots in `public/img` from `docs/images` and the icons from `desktop/resources/icon.png`.
- `scripts/capture_chip.py` renders the "how is an AI chip built?" model with Pyxi's own 3D renderer (needs the overlay preview: `cd desktop && npx vite --config vite.web.config.ts`).
- `..\.venv\Scripts\python scripts\shots.py og` renders `public/og.png` (the social preview) from `scripts/og.html`.
- `..\.venv\Scripts\python scripts\shots.py pages http://localhost:5173 <dir>` saves desktop and phone screenshots of every page.

## The demo clips and the film

The clips on the home page are designed demos, built the way `docs/FILM-MOCKUP.md` describes: nothing is recorded from a screen. Never call them screen recordings.

- `film3/story.js` holds every clip's words: the problem line, the ask, what Pyxi says, the payoff. Change them there.
- `film3/<scene>.html` (`setting`, `post`, `pivot`, `desktop`) draws one scene as a function of time; `film3/kit.js` and `kit.css` hold the shared stage and Pyxi's interface, copied from the app's overlay.
- `..\.venv\Scripts\python film3\render.py look <scene>` makes a quick contact sheet in `.shots/film3/look`. `... render.py all` renders everything (about ten minutes): masters with Pyxi's voice in `public/clips/master`, the silent loops and posters in `public/clips` (`demo-*.mp4`, `.webm`, `.webp`), the film (`pyxi-film.mp4`) and its preview loop. Full-quality masters and the contact sheets stay in `.shots/film3`. Needs `PYTHONPATH` set to the repo's `src`, Pyxi's voice pack, and ffmpeg on PATH.
- `..\.venv\Scripts\python film3\listen.py` prints a transcript and the loudness of each master.
- `npm run build`, `npx vite preview --port 5195 --strictPort`, then `..\.venv\Scripts\python scripts\site_check.py` checks every built page at a desktop and a phone size: console errors, overflow, links, names, the 3D stage, and that the heart clip and the film play with sound. (`scripts/home_check.py` was written for the earlier home page and no longer matches it.)
- The music in the masters is a stand-in made in `render.py`. Swap in a licensed track before posting them.

## Deploy

```bash
..\.venv\Scripts\python site/build.py   # only if a page source, the policy or the terms changed
npm run build
npx vercel deploy --prod --scope marzuks-projects
```

Run from `website/` (the project is `pyxi-site`, live at https://pyxi-site.vercel.app). Vercel
only uploads this folder and has no Python, so it builds from the committed pages and the
committed copies in `content/`: after editing the policy, the terms or a page source, run
`site/build.py`, commit what it writes, then deploy. `vercel.json` sets clean URLs (`/download`,
`/privacy`), permanent redirects from `/why` and `/ask` to `/features`, long caching for hashed
assets and a few security headers.
