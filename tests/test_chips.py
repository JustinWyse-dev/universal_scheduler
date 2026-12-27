"""The chip line under a program manager's and Leadership's Home title (views/chips.py; Home, round 2): it counts the
day in the order every card says it and filters the picture in place. Invented counts and ids only."""
from __future__ import annotations

from datetime import date

from streamlit.testing.v1 import AppTest

from roundup import ui
from roundup.views import chips

TODAY = date(2026, 12, 16)

ROW = {"program": "Recreation", "lessons": 9, "no_instructor": 1, "need_people": 3, "conflicts": 2,
       "staffing_unknown": 2, "ready": 4, "on_time_off": 1,
       "ids": {"no_instructor": ["a"], "need_people": ["b", "c", "d"], "conflicts": ["c", "e"],
               "staffing_unknown": ["f", "g"], "ready": ["h", "i", "j", "k"], "lessons": list("abcdefghijk")},
       "conflict_keys": ["k1", "k2"]}


def _draw():
    """The chip line for a row with every count, on the day in st.session_state['day'] (today when unset); what it
    returned goes back in st.session_state['kept']."""
    from datetime import date

    import streamlit as st

    from roundup.views import chips
    from tests.test_chips import ROW, TODAY
    day = st.session_state.get("day", TODAY)
    kept = chips.line(None, ROW, day=day, today=TODAY, key="home_chips", filter=st.session_state.get("filter", True))
    st.session_state["kept"] = kept
    assert isinstance(day, date)


def _run(**state) -> AppTest:
    at = AppTest.from_function(_draw, default_timeout=60)
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def test_the_chips_say_each_count_in_the_order_a_card_says_it():
    assert chips.label("no_instructor", 1) == f"✕{ui.NBSP}1 needs an instructor"
    assert chips.label("no_instructor", 2) == f"✕{ui.NBSP}2 need an instructor"
    assert chips.label("need_people", 3) == f"!{ui.NBSP}3 need people"
    # The conflicts chip counts bookings, as the Calendar's does (Wave 16): "⚠︎ 2 with a conflict".
    assert chips.label("conflicts", 1) == f"\u26a0\ufe0e{ui.NBSP}1 with a conflict"
    assert chips.ORDER == chips.KINDS and chips.words("need_people", 1) == "needs people"
    assert chips.label("staffing_unknown", 2) == f"?{ui.NBSP}2 staffing unknown"
    assert chips.label("ready", 4, short=True) == f"✓{ui.NBSP}4"  # a phone: the mark and the number
    assert chips.head(ROW, TODAY, TODAY) == "Recreation today: 9 lessons"
    assert chips.head({"program": "Whole center", "lessons": 1}, TODAY, TODAY) == "Center today: 1 lesson"
    at = _run()
    assert not at.exception
    [pills] = [p for p in at.button_group if p.key == "home_chips_pick"]
    assert [o.replace(ui.NBSP, " ") for o in pills.options] == [
        "✕ 1 needs an instructor", "! 3 need people", "\u26a0\ufe0e 2 with a conflict", "? 2 staffing unknown", "✓ 4 ready"]
    assert any("Recreation today: 9 lessons" in str(m.value) for m in at.markdown)
    assert any("1 instructor on time off" in str(m.value) for m in at.markdown)
    assert at.session_state["kept"] is None  # nothing picked: everything shows


def test_a_pick_keeps_its_kinds_bookings_only_problems_and_show_all():
    at = _run()
    [pills] = [p for p in at.button_group if p.key == "home_chips_pick"]
    pills.set_value(["no_instructor", "conflicts"]).run()
    assert not at.exception
    assert at.session_state["kept"] == frozenset({"a", "c", "e"})
    at.button(key="home_chips_only").click().run()
    assert set(at.session_state["home_chips_pick"]) == set(chips.PROBLEMS)
    assert at.session_state["kept"] == frozenset("abcdefg")
    assert not [b for b in at.button if b.key == "home_chips_only"]  # already only the problems
    at.button(key="home_chips_all").click().run()
    assert at.session_state["home_chips_pick"] == [] and at.session_state["kept"] is None
    assert not [b for b in at.button if b.key == "home_chips_all"]  # nothing to clear


def test_a_new_day_clears_the_pick():
    at = _run()
    [pills] = [p for p in at.button_group if p.key == "home_chips_pick"]
    pills.set_value(["ready"]).run()
    assert at.session_state["kept"] == frozenset("hijk")
    at.session_state["day"] = date(2026, 12, 17)
    at.run()
    assert not at.exception
    assert at.session_state["home_chips_pick"] == [] and at.session_state["kept"] is None


def test_a_board_that_cant_be_filtered_gets_buttons_that_open_what_they_count():
    at = _run(filter=False)
    assert not at.exception
    assert not [p for p in at.button_group if p.key == "home_chips_pick"]
    keys = [b.key for b in at.button]
    assert keys == [f"home_chips_open_{k}" for k in chips.KINDS]
    assert not [b for b in at.button if b.key in ("home_chips_only", "home_chips_all")]
    assert at.session_state["kept"] is None


def test_whole_center_sums_the_lines_and_counts_a_shared_conflict_once():
    other = {"program": "Equestrian", "lessons": 2, "no_instructor": 1, "conflicts": 1,
             "ids": {"no_instructor": ["z"], "conflicts": ["c", "z"]}, "conflict_keys": ["k2"]}
    total = chips.summed([ROW, other])
    assert total["program"] == "Whole center" and total["lessons"] == 11 and total["no_instructor"] == 2
    assert total["conflicts"] == 2  # k2 is in both lines
    assert total["ids"]["no_instructor"] == ["a", "z"]
    assert chips.ids_for(total, ["no_instructor"]) == frozenset({"a", "z"})
    assert chips.ids_for(total, []) is None


def test_the_phone_key_line_keeps_each_mark_with_its_words():
    """At 375 px the key line broke after "?", leaving "staffing unknown" alone on the next line."""
    parts = chips.KEY_LINE.split(" · ")
    assert len(parts) == 5 and all(" " not in p for p in parts)
    assert parts[3] == f"?{ui.NBSP}staffing{ui.NBSP}unknown"


def test_the_head_keeps_its_look_where_the_counts_are_buttons():
    """On the ski board and the Day sheet the head was plain text: its style came only with the pills."""
    at = _run(filter=False)
    css = " ".join(str(h.proto.body) for h in at.get("html"))
    assert "p.rb-chips-head" in css and "button:nth-of-type" not in css
