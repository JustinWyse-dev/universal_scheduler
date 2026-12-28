"""A count with no booking behind it is its chip with no control (Wave 22a lead, walking Leadership's Whole center on
Mon Dec 28, 2026). The ski team's short volunteer shifts count under Ski & Snowboard's "need people" but aren't
bookings: the scoreboard's "! 3" and its Next 14 days cell opened an empty Details ("This event isn't in the current
snapshot any more."), and the Whole center chip "! 3 need people", picked, left the whole day shown, beside "17 ready"
and "1 staffing unknown" of 18 lessons. Invented counts and ids only."""
from __future__ import annotations

from datetime import date

from streamlit.testing.v1 import AppTest

from roundup import ui
from roundup.views import center_home, chips

TODAY = date(2026, 12, 16)
SKI = {"program": "Ski & Snowboard", "lessons": 9, "no_instructor": 0, "need_people": 3, "shifts_short": 3,
       "conflicts": 0, "staffing_unknown": 0, "ready": 9, "on_time_off": 0,
       "ids": {"need_people": [], "ready": list("abcdefghi"), "lessons": list("abcdefghi")}, "conflict_keys": []}
REC = {"program": "Recreation", "lessons": 3, "no_instructor": 1, "need_people": 1, "conflicts": 0,
       "staffing_unknown": 0, "ready": 1, "on_time_off": 0, "with_draft": 1,
       "ids": {"no_instructor": ["r1"], "need_people": ["r3"], "ready": ["r2"], "with_draft": ["r1"],
               "lessons": ["r1", "r2", "r3"]}, "conflict_keys": []}


def _plain(text: str) -> str:
    return text.replace(ui.NBSP, " ")


def test_whole_center_says_what_its_lines_add_in_brackets():
    total = chips.summed([SKI, REC])
    assert total["need_people"] == 4 and total["shifts_short"] == 3 and total["with_draft"] == 1
    assert _plain(chips.label("need_people", 4, row=total)) == "! 4 need people (3 volunteer shifts)"
    assert _plain(chips.label("no_instructor", 1, row=total)) == "✕ 1 needs an instructor (1 with a draft)"
    assert total["ids"]["need_people"] == ["r3"]  # a shift is no booking: only the booking opens


def _draw():
    import streamlit as st

    from roundup.views import chips
    from tests.test_counts_nothing_to_open import SKI, TODAY
    st.session_state["kept"] = chips.line(None, st.session_state.get("row", SKI), day=TODAY, today=TODAY,
                                          key="home_chips", preset=chips.PROBLEMS)


def test_a_count_with_no_booking_behind_it_is_a_chip_never_a_pill():
    at = AppTest.from_function(_draw, default_timeout=60).run()
    assert not at.exception
    [pills] = [p for p in at.button_group if p.key == "home_chips_pick"]
    assert [_plain(o) for o in pills.options] == ["✓ 9 ready"]
    assert any("rb-chip-look" in str(m.value) and "3 need people (3 volunteer shifts)" in _plain(str(m.value))
               for m in at.markdown)
    # Leadership's preset picks the problems: none of them is a pill, so nothing is picked and the whole day shows.
    assert at.session_state["home_chips_pick"] == [] and at.session_state["kept"] is None
    assert not [b for b in at.button if b.key in ("home_chips_only", "home_chips_all")]


def test_the_head_and_a_chip_drawn_as_words_sit_level_with_the_pills():
    """Streamlit's markdown margin left them 8 px below the pills (measured at 1366 x 768), as the Calendar's were."""
    css = chips.css("home_chips", ["ready"])
    assert (f".st-key-{chips.BOX} [data-testid='stMarkdownContainer']:has(> p.rb-chips-zero, > p.rb-chips-head) "
            "{ margin-bottom:0 !important; }") in css


def test_a_need_with_bookings_behind_it_stays_a_pill_that_picks_them():
    at = AppTest.from_function(_draw, default_timeout=60)
    at.session_state["row"] = REC
    at.run()
    assert not at.exception
    [pills] = [p for p in at.button_group if p.key == "home_chips_pick"]
    assert "! 1 needs people" in [_plain(o) for o in pills.options]
    assert set(at.session_state["home_chips_pick"]) == {"no_instructor", "need_people"}  # the preset
    assert at.session_state["kept"] == frozenset({"r1", "r3"})


def test_the_scoreboard_draws_a_count_with_no_booking_behind_it_as_words(monkeypatch):
    drawn: list[str] = []
    buttons: list[str] = []
    monkeypatch.setattr(center_home.st, "markdown", lambda body, **kw: drawn.append(body))
    monkeypatch.setattr(center_home.st, "button", lambda *a, **kw: buttons.append(kw.get("key")))
    monkeypatch.setattr(center_home.ui, "name_button", lambda *a, **kw: None)
    center_home._count(SKI, "need_people", TODAY)
    assert not buttons
    [cell] = drawn
    assert "rb-st-needs" in cell and "<button" not in cell
    assert "Ski &amp; Snowboard: 3 need people (3 volunteer shifts)" in cell  # its hover and spoken words
    center_home._count(SKI, "ready", TODAY)  # a count with bookings behind it still opens them
    assert buttons == ["home-sb-ski-snowboard-ready"]


def test_a_day_ahead_with_no_booking_behind_it_is_no_button():
    cell = {"day": TODAY, "marks": [("!", 3)], "ids": [], "text": "! 3",
            "counts": {"no_instructor": 0, "need_people": 3, "conflicts": 0, "staffing_unknown": 0}}
    idle = center_home.cell_html("Ski & Snowboard", cell)
    assert "<button" not in idle and "data-rb-open" not in idle and "rb-st-needs" in idle
    assert "Ski &amp; Snowboard, Wed Dec 16: 3 need people" in idle
    opens = center_home.cell_html("Ski & Snowboard", {**cell, "ids": ["a"]})
    assert "<button" in opens and "data-rb-open" in opens
