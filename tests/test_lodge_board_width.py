"""Rooms by night and the Vehicles board keep each day 6.5rem wide as a table (Wave 22a lead).

On a Monday there is no day before today to fold (programs.board_fold), so at 768 px the seven day columns of a
fixed table squeezed to about 84 px and a stay's words ("Sample Hometown Heroes Getaway · 2 guests", whose "Getaway
·" never breaks) ran past its cell: 152 high spills in the full layout check on Mon Dec 28, 2026, none on the Sunday
before, when six days folded. Now the board scrolls sideways in its frame below its least width, as the Lodge grid
does, and the days folded before today leave that width (--rb-days), so a folded week still fits. Drawn as cards (a
phone, or a frame too narrow for the week: ui's card switch) it keeps no width, or the cards would widen the page.

Invented data only (no data at all: CSS words)."""
from __future__ import annotations

from datetime import date, timedelta

from roundup import ui
from roundup.access import Settings
from roundup.views import programs

MON = date(2026, 12, 7)  # the sample's first Monday
WEEK = [MON + timedelta(days=i) for i in range(7)]


def _fold_css(monkeypatch, today: date, shown: bool = False) -> str:
    out: list[str] = []
    monkeypatch.setattr(programs.st, "html", out.append)
    monkeypatch.setattr(programs.st, "button", lambda *a, **k: None)
    monkeypatch.setattr(programs.st, "session_state", {programs.EARLY_KEY: shown})
    programs._board_fold_parts(WEEK, today, "rooms_lodge", "rb_foldbox_rooms_lodge")
    return out[-1]


def _page_css(monkeypatch) -> str:
    """What ui.inject_css sends to the page (read as tests/test_polish_shared_look.py reads it)."""
    sent: list[str] = []
    monkeypatch.setattr(ui.st, "html", lambda body, **kw: sent.append(body))
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append(body))
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    ui.inject_css()
    return "\n".join(sent)


def test_the_lodge_boards_keep_a_least_width_only_as_a_table(monkeypatch):
    css = programs.LODGE_CSS
    # As a table: the room's column and 6.5rem a day, only in a frame wider than ui's card switch. Kept as cards
    # too, the width scrolled the whole page sideways at 768 px with extra-large text.
    assert ("@container rb-bd (min-width: 36.01rem) { .rb-lb-full .rb-board { min-width:calc(6.5rem + "
            "var(--rb-days, 7) * 6.5rem); } }") in css
    assert "@container rb-bd (max-width: 36rem)" in _page_css(monkeypatch)  # ui's card switch, at the same width
    assert "@media (max-width: 640px) { .rb-lb-full .rb-board { min-width:0; } }" in css  # a phone: cards
    assert "<" not in css.removeprefix("<style>").removesuffix("</style>")  # Streamlit drops a style block with one


def test_the_days_folded_before_today_leave_the_least_width(monkeypatch):
    thursday = _fold_css(monkeypatch, WEEK[3])
    assert ".st-key-rb_foldbox_rooms_lodge .rb-board { --rb-days: 4; }" in thursday  # Thursday to Sunday
    assert "@container (max-width: 56rem)" in thursday
    # Monday folds nothing, so the whole week keeps its width (and scrolls sideways where it doesn't fit).
    assert "--rb-days" not in _fold_css(monkeypatch, WEEK[0])
    # The earlier days shown again (the toggle): every day, every column's width.
    assert "--rb-days" not in _fold_css(monkeypatch, WEEK[3], shown=True)
