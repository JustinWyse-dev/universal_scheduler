"""Whole center's day on Home (views/center_home.py, Wave 23): one picture, the day by program, beside Needs you
today and This week; on a phone, with extra-large text or Lists, the day itself as one list in time order. No
scoreboard, no program cards, no next 14 days.

Sample mode only (data/raw/ pointed at an empty folder), drawn in a page of its own (AppTest.from_function) as
Leadership."""
from __future__ import annotations

import re

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import ui
from roundup.views import center_home

from .conftest import ev, events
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


def _center_app():
    """Whole center's picture as Leadership, for the day shown."""
    import streamlit as st

    from roundup import ui as _ui
    from roundup.views import center_home as _center

    st.session_state.setdefault("view_role", "Leadership")
    ctx = _ui.context()
    day = _ui.current_day(ctx)
    _center.render(ctx, day, ctx.fold_ski(_ui.on_day(ctx.snap.events, day)))


def run(monkeypatch, phone: bool = False) -> AppTest:
    monkeypatch.setattr(ui, "is_phone", lambda: phone)
    monkeypatch.setattr(ui, "use_lists", lambda: phone)
    at = AppTest.from_function(_center_app, default_timeout=180)
    at.run()
    return at


def texts(at: AppTest) -> str:
    return "\n".join(str(m.value) for m in at.markdown) + "\n".join(str(c.value) for c in at.caption)


def test_on_a_computer_the_day_by_program_and_nothing_else(monkeypatch):
    at = run(monkeypatch)
    assert errors(at) == []
    shown = texts(at)
    for gone in ("Programs today, worst first", "Next 14 days", "rb-c14", "rb-sb-", "Days ahead that need help"):
        assert gone not in shown, gone
    assert not [b for b in at.button if str(b.key or "").startswith(("home-sb-", "home-sbp-", "home-ahead-"))]
    assert not at.segmented_control  # one picture: nothing to switch
    assert "rb-cday" not in shown  # the list is the phone's


def test_on_a_phone_the_day_is_one_list_in_time_order(monkeypatch):
    at = run(monkeypatch, phone=True)
    assert errors(at) == []
    shown = texts(at)
    assert "rb-cday" in shown and "Programs today" not in shown
    [lst] = [str(m.value) for m in at.markdown if "rb-cday" in str(m.value) and "<ul" in str(m.value)]
    rows = re.findall(r"<li>.*?</li>", lst)
    assert rows and all("data-rb-open" in r and r.count("<button") == 1 for r in rows)
    # Timed rows in time order, after any all-day ones.
    whens = re.findall(r"class='rb-cday-when'>([^<]+)<", lst)
    timed = [pd.Timestamp(f"2026-12-16 {w}") for w in whens if w != "All day"]
    assert timed == sorted(timed)
    assert whens.index(next(w for w in whens if w != "All day")) >= sum(w == "All day" for w in whens)


def test_the_list_leaves_off_what_the_day_by_program_leaves_off_and_names_programs(monkeypatch):
    from datetime import date
    from types import SimpleNamespace

    day = date(2026, 12, 16)
    found = events(
        ev("AR - Morning Group", start="2026-12-16 10:30", end="2026-12-16 12:00", department="Recreation",
           cal="rec", event_id="a"),
        ev("Sample shift", start="2026-12-16 08:00", end="2026-12-16 14:00", department="Recreation", cal="rec",
           event_type="staff shift", event_id="s", staff=["pat"]),
        ev("Sample early lesson", start="2026-12-16 09:00", end="2026-12-16 10:00", department="Adventure",
           cal="adventure", event_id="b", staff=["kim"]))
    status = SimpleNamespace(applies=False, key="", chip="")
    ctx = SimpleNamespace(conflict_ids=set(), status=lambda e: status)
    monkeypatch.setattr(ui, "title_words", lambda e, c: str(e.get("title")))
    rows = center_home.rows(ctx, day, found)
    assert [r["event_id"] for r in rows] == ["b", "a"]  # time order; the shift isn't on the day by program
    assert [r["program"] for r in rows] == ["Adventure", "Recreation"]
    assert center_home.row_words({**rows[0], "status": "✕ No instructor"}) == \
        "9:00 AM · Adventure · Sample early lesson · ✕ No instructor"
    assert center_home.row_words({**rows[1], "conflict": True}).endswith(" · \u26a0\ufe0e Conflict")


def test_the_scoreboard_and_the_14_days_are_gone():
    for gone in ("_scoreboard", "_cards", "SCOREBOARD", "SB_WIDTHS", "_count", "idle_html", "_name", "count_key",
                 "spoken", "cell_html", "table_html", "_fourteen", "_ahead", "days_ahead", "CACHE", "WEEK", "KEY_LINE",
                 "BY_PROGRAM_NOTE", "NOTHING_AHEAD", "OWN_BOARDS", "open_program", "_PICK_ARGS", "PICTURES",
                 "VIEW_KEY", "every_conflict"):
        assert not hasattr(center_home, gone), gone
    with pytest.raises(ImportError):
        from roundup import center  # noqa: F401  (the scoreboard's sums, gone with it)
