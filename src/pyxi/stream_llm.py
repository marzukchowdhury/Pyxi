"""A streaming, prompt-cached chat model for Pyxi's conversation (OpenRouter).

Two things make a voice buddy feel quick, and the plain request/response client does neither:

* **Talk before the reply is finished.** The reply carries the spoken line and the drawing
  instructions (a cue card, underlines). Streamed, Pyxi can start speaking the moment the
  `say` call is complete, while the card is still arriving, instead of waiting for all of it.
* **Don't re-read the manual every turn.** Pyxi's instructions and tools are the same on every
  turn; marked for prompt caching they're read once and reused, which also roughly halves the
  cost of a turn.

Same interface as Otto's providers (``complete`` returns an ``LLMResponse``), plus an optional
``on_call`` callback that fires as soon as each tool call is complete.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Awaitable, Callable
from typing import Any

import openai
from otto.config import OPENROUTER_BASE_URL
from otto.llm.base import Message, ToolSpec
from otto.llm.openai_provider import _to_openai
from otto.types import LLMResponse, ToolCall, Usage

from pyxi import cloud
from pyxi.llm import NO_TRAINING

log = logging.getLogger(__name__)

OnCall = Callable[[ToolCall], Awaitable[None]]
OnPartial = Callable[[int, str, str], Awaitable[None]]  # (index, tool name, arguments so far)


def cache_for(model: str) -> str:
    """How long the conversation model keeps the tools and system prompt: an hour for Claude.

    Measured on the founder's own turns, 1 December: a question within five minutes of the
    last took 5.2 s and $0.002 a round; one after a longer pause took 7.7 s and $0.010, because
    the five-minute cache had lapsed and some 60,000 tokens were read afresh. People pause.
    An hour's cache costs 2x to write (1.25x for five minutes) and every read renews it."""
    name = (model or "").lower()
    return "1h" if "claude" in name or name.startswith("anthropic/") else ""


class StreamingChat:
    """OpenRouter chat completions, streamed, with the system prompt cached."""

    def __init__(self, model: str, reasoning: dict[str, Any] | None = None, cache_ttl: str = "") -> None:
        """``reasoning``: OpenRouter's reasoning setting, e.g. {"effort": "low"} (models that
        always think, like the 3D builder's, otherwise think at length before answering).
        ``cache_ttl``: "1h" keeps the cached tools and system prompt for an hour, not the
        usual five minutes (Claude models only; see ``cache_for``)."""
        self.model = model
        self.reasoning = reasoning
        self.cache_ttl = cache_ttl
        self.client = openai.AsyncOpenAI(
            api_key=os.getenv("OPENROUTER_API_KEY") or "missing-openrouter-key",
            # The beta routes through its own server (pyxi.cloud); otherwise straight to OpenRouter.
            base_url=os.environ.get("PYXI_OPENROUTER_URL", OPENROUTER_BASE_URL),
            max_retries=1,
            default_headers={"X-Title": "Pyxi", **(cloud.headers() if cloud.in_beta() else {})},
        )

    async def complete(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
        max_tokens: int | None = None,
        on_call: OnCall | None = None,
        on_partial: OnPartial | None = None,
        on_text: Callable[[str], Awaitable[None]] | None = None,  # the words so far
    ) -> LLMResponse:
        req: dict[str, Any] = {
            "model": self.model,
            "stream": True,
            "max_tokens": min(max_tokens or 8000, 16_000),
            "messages": [
                # Tools and the system prompt are the stable prefix: cache it.
                {
                    "role": "system",
                    "content": [
                        {
                            "type": "text",
                            "text": system,
                            "cache_control": {
                                "type": "ephemeral",
                                **({"ttl": ttl} if (ttl := getattr(self, "cache_ttl", "")) else {}),
                            },
                        }
                    ],
                },
                *[_to_openai(m) for m in messages],
            ],
            "extra_body": {
                "usage": {"include": True},
                "provider": NO_TRAINING,
                **({"reasoning": self.reasoning} if getattr(self, "reasoning", None) else {}),
            },
        }
        if tools:
            req["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
            req["tool_choice"] = "auto"

        text = ""
        slots: dict[int, dict[str, Any]] = {}
        remap: dict[int, int] = {}  # a provider index that was reused for a later call -> its slot
        fired: set[int] = set()
        usage = Usage()
        stop: str | None = None

        async def fire(i: int) -> None:
            if i in fired or on_call is None:
                return
            call = _parsed(slots[i], i)
            if call is not None:
                fired.add(i)
                await on_call(call)

        stream = await self.client.chat.completions.create(**req)
        async for chunk in stream:
            if chunk.usage:
                usage = _usage(chunk.usage)
            for choice in chunk.choices or []:
                stop = choice.finish_reason or stop
                delta = choice.delta
                if delta is None:
                    continue
                text += delta.content or ""
                if on_text is not None and delta.content:
                    await on_text(text)
                for tc in delta.tool_calls or []:
                    key = tc.index if tc.index is not None else -1
                    i = remap.get(key, tc.index if tc.index is not None else max(slots, default=0))
                    if tc.id and slots.get(i, {}).get("id") not in (None, "", tc.id):
                        # A new id is a new call, even when the provider sends it under the same
                        # index as the last one (or none): glued together, two calls' arguments
                        # read as one broken JSON, and the whole round has to be asked again.
                        i = max(slots) + 1
                        remap[key] = i
                    # A new call starting means the ones before it are complete.
                    for j in list(slots):
                        if j < i:
                            await fire(j)
                    slot = slots.setdefault(i, {"id": "", "name": "", "args": ""})
                    if tc.id:
                        slot["id"] = tc.id
                    if tc.function is not None:
                        slot["name"] = tc.function.name or slot["name"]
                        slot["args"] += tc.function.arguments or ""
                    if on_partial is not None and slot["name"] and i not in fired:
                        await on_partial(i, slot["name"], slot["args"])
                    # The spoken line is worth starting the moment its arguments parse.
                    if slot["name"] == "say" and i not in fired and _complete_json(slot["args"]):
                        await fire(i)
        for i in sorted(slots):
            await fire(i)
        if stop == "length":
            log.warning("reply hit max_tokens (%s)", req["max_tokens"])
        calls = [c for i in sorted(slots) if (c := _parsed(slots[i], i)) is not None]
        return LLMResponse(
            text=text,
            tool_calls=calls,
            usage=usage,
            stop_reason="tool_use" if calls else stop,
            model=self.model,
        )


def _complete_json(s: str) -> bool:
    try:
        json.loads(s)
        return True
    except ValueError:
        return False


def _parsed(slot: dict[str, Any], i: int) -> ToolCall | None:
    """Parse a finished call once (it's asked for when it fires and again at the end)."""
    if "call" not in slot or slot.get("parsed_len") != len(slot["args"]):
        slot["call"], slot["parsed_len"] = _parse(slot, i), len(slot["args"])
    return slot["call"]


def _parse(slot: dict[str, Any], i: int) -> ToolCall | None:
    if not slot["name"]:
        return None
    try:
        args = json.loads(slot["args"] or "{}")
    except ValueError as exc:
        raw = slot["args"]
        try:
            # A complete call with something after it (a second call's arguments, a stray
            # brace): keep the call rather than ask for the whole round again.
            first, _ = json.JSONDecoder().raw_decode(raw.lstrip())
        except ValueError:
            first = None
        if isinstance(first, dict) and first:
            log.warning("tool %s: kept the complete call, dropped what followed it", slot["name"])
            return ToolCall(id=slot["id"] or f"call_{i}", name=slot["name"], arguments=first)
        log.warning(
            "tool %s sent unparseable arguments (%d chars, %s, ends %r)",
            slot["name"],
            len(raw),
            exc,
            raw[-60:],
        )
        # Flag it rather than drop it, so the brain asks for the call again.
        return ToolCall(
            id=slot["id"] or f"call_{i}", name=slot["name"], arguments={"__unparseable__": True}
        )
    return ToolCall(
        id=slot["id"] or f"call_{i}",
        name=slot["name"],
        arguments=args if isinstance(args, dict) else {},
    )


def _usage(u: Any) -> Usage:
    extra = getattr(u, "model_extra", None) or {}
    details = getattr(u, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) or 0
    cost = extra.get("cost", getattr(u, "cost", 0.0)) or 0.0
    return Usage(
        input_tokens=max(0, (u.prompt_tokens or 0) - cached),
        output_tokens=u.completion_tokens or 0,
        cache_read_tokens=cached,
        cost_usd=float(cost),
    )
