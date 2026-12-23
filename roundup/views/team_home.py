"""The volunteer team's Home: what it opens on, above its tiles.

home.render calls `top(ctx, day)` right under the toolbar for the roles that keep home.render (the volunteer team,
Lodge & operations, Group reservations); it draws only for the volunteer team. It draws nothing yet:
w12-team-signoff fills in `_draw` (the urgent spots to sign off, with Approve, Not now and Decline).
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
    """Nothing yet: w12-team-signoff draws the volunteer team's urgent spots here."""
    return None
