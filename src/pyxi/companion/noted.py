"""What a tool hands back to the model, marked for what it was. A plain "tool: ..." note says no."""

from __future__ import annotations


class Worked(str):
    """A tool's note about something it did. Plain "tool: ..." notes are refusals; live, 24
    December, an undo that had put nine files back was kept as "refused" for the next turn."""


class Looked(Worked):
    """A tool's note that only gives the model something to go on: nothing done, nothing refused."""
