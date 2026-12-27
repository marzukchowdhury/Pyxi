"""The private page a picture is drawn in: this PC's own Edge or Chrome, hidden, with a throwaway
profile, no network at all, and nothing in it but the drawing kit (kit.js) and three.js.

What a model wrote runs here and nowhere else: the page can't reach the internet, the disk, the
person's browser or Pyxi; the only thing taken out of it is the picture. A part that runs too
long loses the page, never Pyxi."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

HERE = Path(__file__).parent
SIZE = (1600, 900)
PART_S = 12.0  # one part of a picture may take this long
_HTML = (
    "<!doctype html><meta charset=utf-8><meta http-equiv=Content-Security-Policy "
    "content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:\">"
    "<style>body{margin:0;background:#fff}canvas{display:block}</style><body>"
)
_ARGS = ["--ignore-gpu-blocklist", "--enable-gpu-rasterization", "--mute-audio", "--disable-extensions"]


class StudioError(RuntimeError):
    """The page wouldn't start, or a part hung."""


class StudioPage:
    def __init__(self) -> None:
        self._pw: Any = None
        self._browser: Any = None
        self._page: Any = None

    async def open(self) -> StudioPage:
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        why = ""
        # An installed browser first: it draws on the graphics card. Playwright's own is the spare.
        for channel in ("msedge", "chrome", None):
            try:
                self._browser = await self._pw.chromium.launch(
                    headless=True, args=_ARGS, timeout=15000, **({"channel": channel} if channel else {})
                )
                break
            except Exception as exc:
                why = str(exc).splitlines()[0]
        if self._browser is None:
            await self.close()
            raise StudioError(why)
        ctx = await self._browser.new_context(viewport={"width": SIZE[0], "height": SIZE[1]}, offline=True, accept_downloads=False)
        await ctx.route("**/*", lambda route: route.abort())
        self._page = await ctx.new_page()
        await self.fresh()
        return self

    async def fresh(self) -> None:
        """An empty page with the kit in it."""
        await self._page.goto("about:blank")
        await self._page.set_content(_HTML)
        for name in ("three.min.js", "kit.js"):
            await self._page.add_script_tag(content=(HERE / name).read_text(encoding="utf-8"))

    async def _run(self, script: str, arg: Any = None) -> Any:
        try:
            return await asyncio.wait_for(self._page.evaluate(script, arg), PART_S)
        except TimeoutError:
            await self.close()
            raise StudioError("a part of the picture never finished") from None
        except StudioError:
            raise
        except Exception as exc:
            raise StudioError(str(exc).splitlines()[0]) from exc

    async def part(self, code: str) -> str:
        """Run one part. '' when it worked, else what went wrong in it."""
        return str(await self._run("code => window.__part(code)", code) or "")

    async def frame(self) -> bytes:
        """The picture as it is now, as a PNG."""
        return base64.b64decode(await self._run("() => window.__frame()"))

    async def steps(self) -> list[tuple[bool, bytes]]:
        """How the last part came to be, for watching: (the view moved, a JPEG), without the
        finished part itself."""
        return [(bool(moved), base64.b64decode(jpeg)) for moved, jpeg in await self._run("() => window.__steps()")]

    async def turn(self, view: dict[str, float]) -> list[bytes] | None:
        """The same 3D scene from another side: the moments of the walk round it, as JPEGs.
        None when the picture is flat and has no other side."""
        got = await self._run("view => window.__turn(view)", view)
        return None if got is None else [base64.b64decode(j) for j in got]

    async def close(self) -> None:
        browser, pw, self._browser, self._pw, self._page = self._browser, self._pw, None, None, None
        for thing, end in ((browser, "close"), (pw, "stop")):
            if thing is not None:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(getattr(thing, end)(), 5)
