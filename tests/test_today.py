"""Roundup opens on today (owner, Dec 26, 2026: "roundup should load on current day"), by Utah's clock.

- A fresh visit never opens in the past: an address's day gone by (a tab restored days later, a bookmark, an old
  link) opens on today and offers that day once ("You had Fri Dec 11 open." with "Open Fri Dec 11"); a day to come
  opens, so a shared link to it still works; inside a session every day works, past days included.
- The address names the day only when it isn't today.
- A session that hasn't picked a day follows the clock past midnight; a picked day stays.
- "Today" is Utah's, never the server's own date (a server on UTC is already tomorrow after 5 PM in Utah).
- The Calendar's first view holds today: Week includes a Saturday, Work week on a weekend opens on the next work week
  and says so, a week wider than its frame opens scrolled to today, and the hours open near now.

Sample data only (data/raw/ pointed at an empty folder); the clock is pinned inside the sample's weeks.
"""
from __future__ import annotations

import ast
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, ui
from roundup.views import calendar_view as cv

ROOT = Path(__file__).resolve().parents[1]
RUNNER = str(Path(__file__).resolve().parent / "apps" / "page_runner.py")
SAT = date(2026, 12, 12)           # a Saturday inside the committed sample (Dec 7-20, 2026)
FRI, SUN = SAT - timedelta(days=1), SAT + timedelta(days=1)


def _clock(monkeypatch, day: date, hour: int = 15, minute: int = 30) -> None:
    """Utah's clock, pinned (the sample's today follows it while the sample covers it)."""
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(day, datetime.min.time()).replace(
        hour=hour, minute=minute))
    monkeypatch.setattr(data, "mountain_today", lambda: day)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    _clock(monkeypatch, SAT)


def _open(monkeypatch, page: str = "calendar", day: str = "", **state) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=180)
    for key, value in state.items():
        at.session_state[key] = value
    if day:
        at.query_params["day"] = day
    return at.run()


def _errors(at: AppTest) -> list[str]:
    from .test_pages import errors
    return errors(at)


def _day_param(at: AppTest):
    value = at.query_params.get("day")
    return value[0] if isinstance(value, list) and value else value


def _had_button(at: AppTest):
    return next((b for b in at.button if str(b.label).startswith("Open ") and "rb_had_open" in str(b.key)), None)


# ---------------------------------------------------------------------------
# A fresh visit never opens in the past
# ---------------------------------------------------------------------------
def test_a_fresh_visit_with_a_day_gone_by_opens_on_today_and_offers_that_day(monkeypatch):
    at = _open(monkeypatch, day=FRI.isoformat())
    assert _errors(at) == []
    assert at.session_state[ui.DAY_KEY] == SAT
    assert any(c.value == "You had Fri\u00a0Dec\u00a011 open." for c in at.caption)
    button = _had_button(at)
    assert button is not None and button.label == "Open Fri\u00a0Dec\u00a011"
    assert _day_param(at) is None  # today: the address leaves the day out
    button.click().run()
    assert _errors(at) == [] and at.session_state[ui.DAY_KEY] == FRI
    assert _day_param(at) == FRI.isoformat()
    assert _had_button(at) is None and not any("You had" in c.value for c in at.caption)


def test_the_offer_goes_once_the_day_changes(monkeypatch):
    at = _open(monkeypatch, day=FRI.isoformat())
    at.button(key="cal_next").click().run()
    assert at.session_state[ui.DAY_KEY] == SAT + timedelta(days=7)
    assert _had_button(at) is None
    at.button(key="cal_today").click().run()  # back on today: the offer doesn't come back
    assert at.session_state[ui.DAY_KEY] == SAT and _had_button(at) is None


def test_a_day_to_come_in_the_address_opens(monkeypatch):
    at = _open(monkeypatch, day=SUN.isoformat())
    assert _errors(at) == [] and at.session_state[ui.DAY_KEY] == SUN
    assert _day_param(at) == SUN.isoformat() and _had_button(at) is None


def test_inside_a_session_a_day_gone_by_opens(monkeypatch):
    """A page link, Back, To do's links: the session has run already, so the day opens as it is."""
    at = _open(monkeypatch)
    at.query_params["day"] = FRI.isoformat()
    at.run()
    assert at.session_state[ui.DAY_KEY] == FRI and _had_button(at) is None


def test_the_address_names_the_day_only_when_it_isnt_today(monkeypatch):
    at = _open(monkeypatch, day=SAT.isoformat())
    assert at.session_state[ui.DAY_KEY] == SAT and _day_param(at) is None
    at.button(key="cal_next").click().run()
    assert _day_param(at) == (SAT + timedelta(days=7)).isoformat()
    at.button(key="cal_today").click().run()
    assert _day_param(at) is None


# ---------------------------------------------------------------------------
# Midnight
# ---------------------------------------------------------------------------
def test_a_session_that_picked_no_day_follows_the_clock_past_midnight(monkeypatch):
    at = _open(monkeypatch)
    assert at.session_state[ui.DAY_KEY] == SAT
    _clock(monkeypatch, SUN, 0, 5)
    at.run()
    assert _errors(at) == [] and at.session_state[ui.DAY_KEY] == SUN


def test_a_picked_day_stays_picked_past_midnight(monkeypatch):
    at = _open(monkeypatch)
    at.button(key="cal_next").click().run()
    picked = at.session_state[ui.DAY_KEY]
    assert picked == SAT + timedelta(days=7)
    _clock(monkeypatch, SUN, 0, 5)
    at.run()
    assert at.session_state[ui.DAY_KEY] == picked


def test_current_day_without_streamlit(monkeypatch):
    """The same rules on a plain session (no page): first look, midnight, a pick, the address."""
    import streamlit as st
    state: dict = {}
    params: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(st, "query_params", params)
    ctx = SimpleNamespace(default_day=SAT)
    assert ui.current_day(ctx) == SAT
    ui.keep_day_in_address(SAT)
    assert "day" not in params
    ctx.default_day = SUN  # midnight
    assert ui.current_day(ctx) == SUN
    ui.set_day(SUN + timedelta(days=3))  # a pick
    ctx.default_day = SUN + timedelta(days=1)
    assert ui.current_day(ctx) == SUN + timedelta(days=3)
    ui.keep_day_in_address(SUN + timedelta(days=3))
    assert params["day"] == (SUN + timedelta(days=3)).isoformat()


# ---------------------------------------------------------------------------
# Utah's today, never the server's
# ---------------------------------------------------------------------------
def test_shift_day_starts_from_utahs_today(monkeypatch):
    import streamlit as st
    state: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    utah = date(2031, 7, 4)  # never the machine's own date
    monkeypatch.setattr(data, "mountain_today", lambda: utah)
    ui.shift_day(1)
    assert state[ui.DAY_KEY] == utah + timedelta(days=1)


def test_real_data_opens_on_utahs_today_even_past_its_copy(monkeypatch):
    import pandas as pd
    monkeypatch.setattr(data, "mountain_today", lambda: date(2031, 5, 1))
    evs = pd.DataFrame({"start": [datetime(2031, 3, 3, 9)], "end": [datetime(2031, 3, 3, 12)]})
    assert data.app_today(evs, "real", ("2031-02-24", "2031-03-31")) == date(2031, 5, 1)


def test_a_files_time_is_read_on_utahs_clock():
    from datetime import timezone
    stamp = datetime(2026, 12, 27, 3, 30, tzinfo=timezone.utc).timestamp()
    assert data.utah_time(stamp) == datetime(2026, 12, 26, 20, 30)  # 8:30 PM the evening before in Utah


def test_a_date_range_nobody_changed_follows_the_clock(monkeypatch):
    import streamlit as st
    state: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    ctx = SimpleNamespace(default_day=SAT, first_day=SAT - timedelta(days=30), last_day=SAT + timedelta(days=60))
    first = ui.date_range_value(ctx, 7, "dates")
    assert first == (SAT, SAT + timedelta(days=6))
    state["dates"] = first  # the widget's own choice, still its first
    ctx.default_day = SUN
    assert ui.date_range_value(ctx, 7, "dates") == (SUN, SUN + timedelta(days=6))
    state["dates"] = (SAT - timedelta(days=3), SAT)  # a range someone picked stays
    ctx.default_day = SUN + timedelta(days=1)
    assert ui.date_range_value(ctx, 7, "dates") == (SAT - timedelta(days=3), SAT)


# Each server-clock call left, where it is (file, the function around it) and why it may stay.
ALLOWED = {
    ("roundup/data.py", "mountain_now"): "Utah's clock itself, falling back to the machine's without a tz database",
    ("roundup/data.py", "utah_time"): "the same fallback, for a file's time",
    ("roundup/snapshots.py", "utah_now"): "the snapshots' own copy of Utah's clock and its fallback",
    ("roundup/refresh.py", "main"): "stamps refreshed_at.txt with its own UTC offset (an aware time)",
    ("roundup/profile_exports.py", "main"): "stamps the profile it writes, a tool run by hand",
    # Another package's files this wave: the fix is in the today package's notes for the lead.
    ("roundup/views/conflicts.py", "agenda_markdown"): "the conflicts package's file (notes_for_lead)",
    ("roundup/salesforce/ski_bookings.py", "__init__"): "a file's as-of (notes_for_lead: data.utah_time)",
}
CLOCK_CALLS = {("date", "today"), ("datetime", "now"), ("datetime", "today"), ("datetime", "utcnow"),
               ("datetime", "fromtimestamp"), ("Timestamp", "now"), ("Timestamp", "today")}


def _server_clock_calls() -> list[tuple[str, str, int]]:
    found = []
    for path in sorted((ROOT / "roundup").rglob("*.py")) + [ROOT / "app.py"]:
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            owner = node.func.value
            name = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", "")
            if (name, node.func.attr) not in CLOCK_CALLS:
                continue
            # An aware time (a zone given) is Utah's or says its offset: fine.
            zone = len(node.args) > (1 if node.func.attr == "fromtimestamp" else 0) or any(
                k.arg in ("tz", "tzinfo") for k in node.keywords)
            if zone:
                continue
            around = [f for f in funcs if f.lineno <= node.lineno <= (f.end_lineno or f.lineno)]
            inner = max(around, key=lambda f: f.lineno).name if around else ""
            found.append((rel, inner, node.lineno))
    return found


def test_today_is_never_the_servers_own_date():
    left = [f"{rel}:{line} in {func or 'the module'}" for rel, func, line in _server_clock_calls()
            if (rel, func) not in ALLOWED]
    assert left == [], "use data.mountain_today() / data.mountain_now() (or ui.today(ctx), ctx.default_day)"


# ---------------------------------------------------------------------------
# The Calendar's first view
# ---------------------------------------------------------------------------
def test_week_holds_a_saturday_and_work_week_opens_the_next_one():
    assert cv._range("Week", SAT) == (SAT - timedelta(days=5), SUN)
    nxt = SAT + timedelta(days=2)  # Monday Dec 14
    assert cv._range("Work week", SAT) == (nxt, nxt + timedelta(days=4))
    assert cv._range("Work week", SUN) == (nxt, nxt + timedelta(days=4))
    assert cv._range("Work week", nxt) == (nxt, nxt + timedelta(days=4))
    assert cv.title_for("Work week", nxt, nxt + timedelta(days=4), SAT).endswith(f"· {cv.NEXT_WORK_WEEK}")
    assert cv.NEXT_WORK_WEEK not in cv.title_for("Work week", nxt, nxt + timedelta(days=4), nxt)  # a weekday
    assert cv.NEXT_WORK_WEEK not in cv.title_for("Week", SAT - timedelta(days=5), SUN, SAT)


def _main_calendar(at: AppTest) -> dict:
    from .test_calendar_page import main_calendar
    return main_calendar(at)


def test_the_calendar_opens_on_today_on_a_saturday(monkeypatch):
    at = _open(monkeypatch, cal_view="Week")
    assert _errors(at) == []
    opts = _main_calendar(at)["options"]
    assert opts["validRange"]["start"] <= SAT.isoformat() < opts["validRange"]["end"]
    assert opts["scrollTime"] == "14:00:00"  # an hour before now (3:30 PM), so the now line is on screen
    # A week wider than its frame opens scrolled to today's column, once per calendar.
    assert any("__rbCalToday" in h.proto.body for h in at.get("html"))
    at = _open(monkeypatch, cal_view="Work week")
    assert _errors(at) == []
    opts = _main_calendar(at)["options"]
    assert opts["initialDate"] == "2026-12-14" and opts["validRange"] == {"start": "2026-12-14",
                                                                         "end": "2026-12-19"}
    assert any(cv.NEXT_WORK_WEEK in m.value for m in at.markdown)
