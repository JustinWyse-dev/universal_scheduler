"""The volunteer team's Home: what it opens on, above its tiles.

home.render calls `top(ctx, day)` right under the toolbar for the roles that keep home.render (the volunteer team,
Lodge & operations, Group reservations); it draws only for the volunteer team: the urgent spots waiting for its
sign-off before they go out to volunteers (views/signoff.py: Approve, Decline and Not now), before To do.
"""
from __future__ import annotations

from datetime import date

from .. import ui

ROLE = "Volunteer team"


def top(ctx: ui.Context, day: date) -> None:
    """The volunteer team's own part of Home, under the toolbar; nothing for any other role."""
    if ctx.view.role == ROLE:
        _draw(ctx, day)


def _draw(ctx: ui.Context, day: date) -> None:
    """The volunteer team opens on "Urgent spots to offer" (owner answer 1, Dec 22, 2026). The spots are today's
    and the next few days', whichever day Home shows."""
    from . import signoff
    signoff.panel(ctx, key="home")
