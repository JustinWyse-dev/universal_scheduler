"""The center board on Home's Whole center (views/center_home.py): the scoreboard worst first, the day by program
beside the rail, the next 14 days; on a phone, cards, the rail and the days ahead that need help.

Sample mode only (data/raw/ pointed at an empty folder), drawn in a page of its own (AppTest.from_function) as
Leadership, with a stand-in rail."""
from __future__ import annotations

import re

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import ui
from roundup.views import center_home

from .test_pages import errors


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    from datetime import date, datetime

    from roundup import data
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(ui, "PAGES", {})  # no page menu here (another test's app run may have filled it)
    # Roundup opens on today (tests/test_today.py): a Wednesday the committed sample covers, never the real date.
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 9, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: date(2026, 12, 16))


def _board_app(with_open: bool = True):
    """The center board as Leadership, with a rail that says where it is drawn and a program opener that remembers."""
    import streamlit as st

    from roundup import ui as _ui
    from roundup.views import center_home as _center

    def _open(program):
        st.session_state["_opened"] = program

    def _rail():
        st.markdown("RAIL-DRAWN-HERE")

    st.session_state.setdefault("view_role", "Leadership")
    ctx = _ui.context()
    day = _ui.current_day(ctx)
    _center.render(ctx, day, _ui.today(ctx), rail=_rail, open_program=_open if with_open else None)


def run(phone: bool = False, monkeypatch=None, **kw) -> AppTest:
    if monkeypatch is not None:
        monkeypatch.setattr(ui, "is_phone", lambda: phone)
    at = AppTest.from_function(_board_app, kwargs=kw, default_timeout=180)
    at.run()
    return at


def texts(at: AppTest) -> list[str]:
    return [m.value for m in at.markdown]


def headings(at: AppTest) -> list[str]:
    return [re.sub(r"<[^>]+>", "", h) for m in at.markdown for h in re.findall(r"<h2[^>]*>(.*?)</h2>", m.value)]


def test_the_scoreboard_lists_each_program_worst_first_and_each_count_opens_its_bookings(monkeypatch):
    at = run(monkeypatch=monkeypatch)
    assert errors(at) == []
    heads = headings(at)
    assert heads[0] == "Programs today, worst first" and "Next 14 days" in heads
    # A row per program: its name is a button (open_program given), then a count or "–" per column.
    names = [b for b in at.button if str(b.key or "").endswith("-name")]
    assert len(names) >= 3
    shown = "".join(texts(at))
    assert "\u2013" in shown  # a zero is a dash, words
    # The rows come worst first: the first row's no-instructor count is the largest.
    ni = {b.key: int(b.label.split()[-1]) for b in at.button
          if str(b.key or "").startswith("home-sb-") and b.key.endswith("-no_instructor")}
    order = [b.key.removeprefix("home-sb-").removesuffix("-name") for b in names]
    counts = [ni.get(f"home-sb-{s}-no_instructor", 0) for s in order]
    assert counts == sorted(counts, reverse=True)
    # Each count's mark stays with its number (a tablet's narrow column put "✓" over "7"; Wave 22).
    marked = [b.label for b in at.button if re.fullmatch(r"home-sb-[a-z0-9-]+-(no_instructor|need_people|conflicts|"
                                                          r"staffing_unknown|ready)", str(b.key or ""))]
    assert marked and all(re.fullmatch(rf"\S+{ui.NBSP}\d+", label) for label in marked), marked
    # A count's click puts its ids in Details' state.
    count = next(b for b in at.button if str(b.key or "").startswith("home-sb-") and b.key.endswith("-lessons"))
    count.click().run()
    asked = at.session_state["_rb_dialog"]
    assert asked["page"] == "home" and asked["ids"] and "lesson" in asked["heading"].lower()
    # A program's name opens it (the callback).
    at.button(key=names[0].key).click().run()
    assert at.session_state["_opened"] == names[0].label.replace(ui.ZWSP, "")


def test_the_conflicts_count_opens_homes_conflicts_pop_up(monkeypatch):
    at = run(monkeypatch=monkeypatch)
    conf = [b for b in at.button if str(b.key or "").startswith("home-sb-") and b.key.endswith("-conflicts")]
    if not conf:
        pytest.skip("no conflicts on the sample's day")
    conf[0].click().run()
    from roundup.views import home
    want = at.session_state[home.CONFLICTS]
    assert want["keys"] and want["program"]


def test_the_rail_is_drawn_beside_the_day_by_program_and_14_days_follow(monkeypatch):
    at = run(monkeypatch=monkeypatch)
    assert at.segmented_control(key=center_home.VIEW_KEY).value == center_home.BY_PROGRAM
    assert at.segmented_control(key=center_home.VIEW_KEY).options == center_home.PICTURES
    shown = texts(at)
    rail = next(i for i, t in enumerate(shown) if t == "RAIL-DRAWN-HERE")
    table = next(i for i, t in enumerate(shown) if "rb-c14-t" in t)
    assert table < rail  # under the day in the same column, beside the rail (cp3a #41)
    assert any(center_home.BY_PROGRAM_NOTE in c.value for c in at.caption)
    # Two weeks of 7 day columns, each after its Program column, a mark that opens its bookings, and the key line.
    t = shown[table]
    assert t.count("<table class='rb-c14-t'>") == 2 and len(re.findall(r"<th scope='col'", t)) == 16
    assert "data-rb-open" in t and "rb-c14-today" in t
    assert "Each mark is its day" in t and "nothing needs anyone." in t
    # The other pictures still draw.
    for view in ("Time blocks", "List"):
        at.segmented_control(key=center_home.VIEW_KEY).set_value(view).run()
        assert errors(at) == []
        assert "RAIL-DRAWN-HERE" in texts(at)


def test_without_an_opener_a_programs_name_is_words(monkeypatch):
    at = run(monkeypatch=monkeypatch, with_open=False)
    assert errors(at) == []
    assert not [b for b in at.button if str(b.key or "").endswith("-name")]
    assert any("rb-sb-name" in t for t in texts(at))


def test_on_a_phone_cards_then_the_rail_then_the_days_ahead_and_no_picture(monkeypatch):
    at = run(phone=True, monkeypatch=monkeypatch)
    assert errors(at) == []
    heads = headings(at)
    assert heads[0] == "Programs today, worst first" and heads[-1] == "Days ahead that need help"
    assert "Next 14 days" not in heads
    assert not at.segmented_control  # no picture
    shown = texts(at)
    cards = [i for i, t in enumerate(shown) if "rb-cc-head" in t]
    rail = shown.index("RAIL-DRAWN-HERE")
    ahead = next(i for i, t in enumerate(shown) if "Days ahead that need help" in t)
    assert cards and max(cards) < rail < ahead
    assert not any("rb-c14-t" in t for t in shown)
    opens = [b.label for b in at.button if str(b.key or "").startswith("home-sbp-") and b.key.endswith("-open")]
    assert opens and set(opens) <= {"Open", "Open the board"}
    days = [b for b in at.button if str(b.key or "").startswith("home-ahead-")]
    nothing = any(center_home.NOTHING_AHEAD in t for t in shown)
    assert days or nothing
    if days:
        days[0].click().run()
        assert ui.DAY_KEY in at.session_state


def test_late_in_the_day_a_phones_card_says_what_ended_short_staffed_in_words(monkeypatch):
    """cp3a walk: at night Whole center on a phone broke ("This page couldn't load", KeyError 'ended'). A card says
    the lessons that ended short-staffed (overview.ENDED) in quiet words, as the chips above it do: never a count to
    open or a problem to fix."""
    from datetime import datetime

    from roundup import data, overview
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 23, 0))  # every lesson that day is over
    at = run(phone=True, monkeypatch=monkeypatch)
    assert errors(at) == []
    assert any("ended short-staffed" in t and "rb-sb-zero" in t for t in texts(at))
    assert not [b for b in at.button if str(b.key or "").endswith(f"-{overview.ENDED}")]


def test_the_14_days_keep_a_weeks_days_in_view_in_a_narrow_box():
    """At 768 px with extra-large text the table's last day scrolled out of its box (the lead's layout check): a
    program's name wraps after a slash, and in a narrow box the name column gives up its share of the width."""
    from datetime import date, timedelta
    first = date(2026, 12, 14)
    days = [first + timedelta(days=i) for i in range(7)]
    f = {"days": days, "rows": [{"program": "Camps/Community/Education",
                                 "cells": [{"day": d, "marks": [], "ids": [], "counts": {}} for d in days]}]}
    page = center_home.table_html(f, first)
    assert "Camps/<wbr>Community/<wbr>Education" in page
    css = center_home.CSS
    assert ".rb-c14 { container-type:inline-size; }" in css
    assert re.search(r"@container \(max-width: [\d.]+rem\) \{ table\.rb-c14-t tbody th \{ width:auto; \} \}", css)
