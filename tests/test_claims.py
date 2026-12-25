"""A post in their name says only what they gave (companion/claims.py)."""

from __future__ import annotations

from types import SimpleNamespace

from pyxi.companion import claims

POST = (
    "Our new sourdough is here! Slow-fermented for 24 hours, with a crackly crust. "
    "Come by this weekend and say hi, we'd love to hear what you think of it. #sourdough #bakery"
)


def brain(reply):
    async def complete(**k):
        if isinstance(reply, Exception):
            raise reply
        complete.asked = k
        return SimpleNamespace(text=reply, usage=SimpleNamespace(cost_usd=0.001))

    return SimpleNamespace(
        _user_text="write a post for my bakery's new sourdough", history=[("hi", "hello")], _turn_reads=[("page", "opens at 8")],
        _ctx=None, llm=SimpleNamespace(complete=complete), turns=SimpleNamespace(add_spend=lambda *a: None), complete=complete,
    )  # fmt: skip


async def test_a_detail_nobody_gave_is_taken_out_and_the_rest_stays():
    b = brain('{"fix": [{"find": " Slow-fermented for 24 hours, with a crackly crust.", "put": ""}, {"find": "not there", "put": "x"}]}')
    got = await claims.only_given(b, POST)
    assert got == POST.replace(" Slow-fermented for 24 hours, with a crackly crust.", "")
    asked = str(b.complete.asked["messages"])
    assert "new sourdough" in asked and "opens at 8" in asked


async def test_a_text_is_never_lost_to_the_check():
    assert await claims.only_given(brain("no json"), POST) == POST
    assert await claims.only_given(brain(RuntimeError("offline")), POST) == POST
    assert claims.applied(POST, [{"find": POST[:150], "put": ""}]) == (POST, 0)  # most of it: no
    assert claims.applied(POST, [{"find": "Come by", "put": "Come by our award-winning shop at 12 Elm Street"}]) == (POST, 0)  # a check adds nothing
    assert await claims.only_given(brain(RuntimeError("never asked")), "short") == "short"


def test_a_sentence_left_without_its_start_gets_a_capital():
    text = "New bread is here. Made every morning, best eaten warm. iPhone photos welcome. e.g. this one"
    assert claims.applied(text, [{"find": "Made every morning, ", "put": ""}])[0] == text.replace("Made every morning, best", "Best")
