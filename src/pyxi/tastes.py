"""The four things Pro and Max add, and the taste of each that the trial and Starter get.

The server counts the tastes and is the one that decides (``cloud/lib/tastes.ts``; the rule in
words is in ``cloud/README.md``, "What a plan may use"). This is the brain's half: before Pyxi
builds a 3D model for someone, runs or makes a routine, or connects or uses an integration
beyond Google, it asks ``POST /api/taste``. The voice is counted where it is spoken, so the
voice only reports here when the server has refused a line (``voice_refused``).

Who is never asked, because nothing is locked for them: a PC with no account (an invite-code
tester, someone with a key of their own, local mode), an account whose server sent no
``features`` (an older server), and any feature the account has as ``"access": "yes"`` (Pro
and Max).

Every use has an id, and the same id is the same use: the server never counts it twice. A 3D
build keeps its id until a model has really come up, so a build that fell over, or a reply
that was lost on the way back, does not cost someone the one build they had.

When the server cannot be reached the use goes ahead: a fault on the line must not stop
someone in the middle of their taste. Never, though, for a feature the account's last known
``features`` say is locked.

What the windows hear is the ``taste`` event (desktop ``shared/protocol.ts`` TasteEvent).
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from pyxi.account import GATES, Account, _error

log = logging.getLogger(__name__)

MODELS, ROUTINES, INTEGRATIONS, VOICE = "models_3d", "routines", "integrations", "cloud_voice"
SPENDABLE = (MODELS, ROUTINES, INTEGRATIONS)
FILE = "tastes.json"  # the ids of uses that were asked for and have not finished yet
TIMEOUT_S = 6.0
TRIES = 2  # one more try, with the same id, when the line drops
# An integration inside its 48 hours is not asked about again sooner than this.
INTEGRATION_ASK_EVERY_S = 600.0

# For a lock known only from the account's `features`, when the server sent no sentence.
LOCKED = {
    MODELS: "You've built your free 3D model. More come with Pro and Max.",
    ROUTINES: "Your routine has had its three free runs. Routines come with Pro and Max.",
    INTEGRATIONS: "Your 48 hours with this connection are up. Connections beyond Google come with Pro and Max.",
    VOICE: "You've heard your 15 lines in Google's voices. They come with Pro and Max. Pyxi is using the voice on this PC for now.",
}
REFUSALS = ("taste_used", "taste_other")  # the server's two "no"s about a taste
# What a use of Discord or LinkedIn did, in one plain line, by the tool that was called.
INTEGRATION_DID = {
    "discord_channels": "Looked at your Discord channels",
    "discord_read": "Read a Discord channel",
    "discord_send": "Wrote a Discord message for you to approve",
    "linkedin_post": "Wrote a LinkedIn post for you to approve",
}


def refused_note(tool: str, line: str) -> str:
    """What the model is told when a tool was refused for the plan: the one sentence to say."""
    return (
        f"{tool}: not done, because their plan does not include it now. Say exactly this, "
        f'and nothing else about it: "{line}"'
    )


@dataclass
class Use:
    """How asking went. ``ok``: go ahead. Otherwise ``line`` is the sentence to say."""

    ok: bool
    line: str = ""
    code: str = ""
    spent: bool = False  # one came off the taste just now
    asked: bool = False  # the server was asked (and answered)

    def __bool__(self) -> bool:
        return self.ok


GO = Use(True)


def item_id(kind: str, local: str) -> str:
    """The app's own id for a routine or an integration, in the shape the server takes (8 to
    80 letters, digits, ``-``, ``_``, ``.`` or ``:``). Never its name or what it does."""
    safe = "".join(c if c.isalnum() or c in "-_.:" else "-" for c in local)[:60]
    return f"{kind}:{safe}"


def _new_id() -> str:
    return f"use:{int(time.time())}:{secrets.token_hex(8)}"


def run_id(routine_id: str, due: float) -> str:
    """One run of a routine: the routine and the time it was due. Asked twice (the app closed
    before the run was written down), it is still that one run."""
    return f"run:{item_id('rt', routine_id)}:{int(due)}"


class Tastes:
    """Asks the server before a tasted feature is used, and tells the windows how it went."""

    def __init__(self, account: Account, hub: Any, data_dir: Path) -> None:
        self.account = account
        self.hub = hub
        self.path = Path(data_dir) / FILE
        self._pending: dict[str, str] | None = None
        self._integration_ok: dict[str, float] = {}  # item -> monotonic time to ask again

    # ------------------------------------------------------------------ what is known here
    def _features(self) -> dict[str, Any] | None:
        if not self.account.signed_in or not self.account.info:
            return None
        features = self.account.info.get("features")
        return features if isinstance(features, dict) else None

    def entry(self, feature: str) -> dict[str, Any] | None:
        """The account's entry for a feature, when it is a taste or locked. None when nothing
        is counted: no account, no ``features``, ``"yes"``, or anything not understood."""
        raw = (self._features() or {}).get(feature)
        if isinstance(raw, dict) and raw.get("access") in ("taste", "no"):
            return raw
        return None

    def counted(self, feature: str) -> bool:
        """Is this feature a taste (or locked) for the account on this PC?"""
        return self.entry(feature) is not None

    def locked(self, feature: str) -> bool:
        entry = self.entry(feature)
        return entry is not None and entry.get("access") == "no"

    def locked_line(self, feature: str) -> str:
        """The sentence for a feature the last known ``features`` say is locked."""
        entry = self.entry(feature) or {}
        said = entry.get("message")
        return " ".join(said.split())[:300] if isinstance(said, str) and said.strip() else LOCKED[feature]

    def prompt_note(self) -> str:
        """One line for the model, only for an account with something counted, so it never
        promises what may be locked. The code does the refusing."""
        if not any(self.counted(f) for f in (VOICE, *SPENDABLE)):
            return ""
        return (
            "\n- Building a 3D model, routines, connections beyond Google and Google's voices "
            "come with Pro and Max; their plan has one taste of each. Never promise one or "
            "judge it yourself: call the tool as usual, and if it comes back refused, say "
            "the sentence it gives and stop."
        )

    # ------------------------------------------------------------------ ids that outlive a failure
    def _load(self) -> dict[str, str]:
        if self._pending is None:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8")).get("pending")
            except (OSError, ValueError, AttributeError):
                raw = None
            self._pending = {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        return self._pending

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_bytes(json.dumps({"pending": self._pending or {}}, indent=2).encode("utf-8"))
        except OSError:
            log.warning("could not keep the id of a taste being used")

    def use_id(self, feature: str) -> str:
        """The id of the use of ``feature`` that is under way: the same one until ``done``."""
        pending = self._load()
        if feature not in pending:
            pending[feature] = _new_id()
            self._save()
        return pending[feature]

    def done(self, feature: str) -> None:
        """That use happened (the model came up): the next one is a new use."""
        if self._load().pop(feature, None) is not None:
            self._save()

    # ------------------------------------------------------------------ asking
    async def _event(self, feature: str, what: str, **more: Any) -> None:
        features = self._features()
        await self.hub.emit("taste", feature=feature, what=what, features=features, **{k: v for k, v in more.items() if v is not None})

    async def spend(
        self,
        feature: str,
        *,
        use_id: str = "",
        item: str = "",
        shown: dict[str, str] | None = None,
        claim_only: bool = False,
        did: str = "",
        next_run: float | None = None,
        tell: bool = True,
    ) -> Use:
        """Ask before one use of ``feature``. ``use_id``: this use's own id (one is made when
        none is given). ``item``: the routine's or the integration's id for the server (see
        ``item_id``). ``shown``: ``{"id", "name"}`` for the windows (the routine's task, the
        integration's name, the model's title); it never goes to the server. ``claim_only``:
        a routine is being made, not run. ``did``: what this use does, in one plain line.
        ``tell=False``: the caller says the "spent" itself once it knows what the use did
        (``tell_spent``); a refusal is always said here."""
        if feature not in SPENDABLE:
            return GO
        if self.account.has_account() and self.account.info is None and self.account.gate != "signed_out":
            # A brain that has not heard about its account yet (nothing has asked): ask once.
            await self.account.refresh()
        entry = self.entry(feature)
        if entry is None:
            return GO  # no account, an older server, Pro or Max: nothing is counted, nobody is asked
        if feature == INTEGRATIONS and entry.get("access") == "taste" and self._integration_ok.get(item, 0) > time.monotonic():
            if did:
                await self._event(feature, "spent", item=shown, did=did)
            return Use(True)  # the same connection, inside its 48 hours, asked a moment ago
        if not use_id:
            # A build keeps its id until a model is up (`done`): one that fell over is not
            # counted again. Anything else is its own use.
            use_id = self.use_id(feature) if feature == MODELS else _new_id()
        body: dict[str, Any] = {"feature": feature, "id": use_id}
        if item:
            body["item"] = item
        if claim_only:
            body["claim_only"] = True
        reply: httpx.Response | None = None
        for _ in range(TRIES):
            try:
                reply = await self.account._call("POST", "/api/taste", body=body, timeout=TIMEOUT_S)
            except httpx.HTTPError:
                continue  # the same id again: never counted twice
            if reply.status_code < 500:
                break
        try:
            answer = reply.json() if reply is not None else {}
        except ValueError:
            answer = {}
        answer = answer if isinstance(answer, dict) else {}
        code, said = _error(reply) if reply is not None and reply.status_code != 200 else ("", "")

        if reply is not None and reply.status_code == 200 and answer.get("ok") is True:
            await self.account.features_now(answer.get("features"), tell=False)
            spent = answer.get("spent") is True
            if feature == INTEGRATIONS:
                self._remember_integration(item)
            if tell and (spent or feature == INTEGRATIONS):
                await self._event(feature, "spent", item=shown, did=did or None, next_run=next_run)
            elif not spent:
                await self.account._emit()  # a routine chosen, a repeat: the count as it stands
            return Use(True, spent=spent, asked=True)

        if reply is not None and code in REFUSALS:
            await self.account.features_now(answer.get("features"), tell=False)
            line = said or self.locked_line(feature)
            # (A second routine or connection is not the one the taste is for: the windows
            # keep the one they know, so it is not named as what was used.)
            await self._event(feature, "refused", code=code, message=line, item=None if code == "taste_other" else shown)
            return Use(False, line, code, asked=True)

        if reply is not None and code in GATES and code != "billing_off":
            # Pyxi itself is stopped (the trial or plan is over, a payment failed, the
            # allowance is used): its own card, with the button that mends it.
            return Use(False, await self.account.show_gate(code, said), code, asked=True)
        if reply is not None and reply.status_code == 401:
            return Use(False, await self.account.show_gate("signed_out"), "signed_out", asked=True)

        # Not reached, or an answer that says nothing about the taste (a busy server, one from
        # before tastes): the use goes ahead, unless the account is known to be locked.
        if entry.get("access") == "no":
            line = self.locked_line(feature)
            await self._event(feature, "refused", code="taste_used" if entry.get("why") != "no_plan" else None, message=line, item=shown)
            return Use(False, line, "taste_used")
        log.info("the server was not reached about a taste (%s): going ahead", feature)
        return Use(True)

    async def tell_spent(
        self, feature: str, *, shown: dict[str, str] | None = None, did: str = "", next_run: float | None = None
    ) -> None:
        """One came off the taste and the use has happened: the windows hear what it did."""
        await self._event(feature, "spent", item=shown, did=did or None, next_run=next_run)

    def _remember_integration(self, item: str) -> None:
        entry = self.entry(INTEGRATIONS)
        if entry is None or entry.get("access") != "taste":
            self._integration_ok.pop(item, None)
            return
        wait = INTEGRATION_ASK_EVERY_S
        try:
            ends = datetime.fromisoformat(str(entry.get("ends_at")).replace("Z", "+00:00")).timestamp()
            wait = min(wait, ends - time.time())
        except ValueError:
            pass
        self._integration_ok = {item: time.monotonic() + max(0.0, wait)}

    # ------------------------------------------------------------------ the voice
    async def voice_refused(self, message: str, features: Any) -> None:
        """The server would not speak a line in one of Google's voices: the 15 are heard. The
        line was said by the voice on this PC; the windows hear the count and the sentence."""
        await self.account.features_now(features, tell=False)
        await self._event(VOICE, "refused", code="voice_taste_used", message=" ".join(message.split())[:300] or LOCKED[VOICE])

    def voice_access(self) -> str:
        """Where the account stands with Google's voices, for the voice itself
        (voice/studio.py): "yes", "taste" or "no", or "" when nothing is known here (no
        account, or no ``features`` from the server). On "no" the voice on this PC speaks
        and no line is sent to be refused."""
        raw = (self._features() or {}).get(VOICE)
        access = raw.get("access") if isinstance(raw, dict) else None
        return access if access in ("yes", "taste", "no") else ""
