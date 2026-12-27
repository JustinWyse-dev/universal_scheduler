"""Staff & hours (views/staff.py): two tabs, Hours and What your staff see; an answer line that names who needs a
look; one row per person with an hours bar against their limit and plain flags; no chart and no canvas table;
volunteers one counted line, never a row.

Invented people, or the invented sample, which is never named here: it is searched for what a test needs. The page
runs in sample mode with data/raw/ pointed at an empty folder, at a pinned Wednesday morning."""
from __future__ import annotations

import html
import re
from datetime import date

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, icons, planning, ui
from roundup.views import staff as page

from .test_pages import RUNNER, errors
from .test_todo import LEAD, NOW, PM, _store

WED = NOW.date()
MON = date(2026, 12, 14)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: WED)


def go(monkeypatch, role: str, **state) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "staff")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    assert errors(at) == []
    return at


def plain(text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(str(text))).replace("\u00a0", " ")
                    .replace("\u2060", "").split())


def shown(at: AppTest) -> str:
    return " ".join(plain(m.value) for m in at.markdown) + " " + " ".join(plain(c.value) for c in at.caption)


# ---------------------------------------------------------------------------
# (a) The answer line names who needs a look, and why
# ---------------------------------------------------------------------------
def test_the_answer_line_names_someone_over_their_limit_and_someone_with_no_usual_week():
    over = {"short": "Pat E.", "flags": page.flags_of({"hours": 42, "limit": 40, "days_worked": 4,
                                                       "role": "instructor"}, has_week=True)}
    no_week = {"short": "Sky L.", "flags": page.flags_of({"hours": 12, "limit": 40, "days_worked": 2,
                                                          "role": "instructor"}, has_week=False)}
    fine = {"short": "Ash C.", "flags": page.flags_of({"hours": 20, "limit": 40, "days_worked": 3,
                                                       "role": "instructor"}, has_week=True)}
    assert over["flags"] == [("Over 40 hours", "is over 40 hours")]
    assert no_week["flags"] == [("No usual week on file", "has no usual week on file")]
    assert fine["flags"] == []
    words, ok = page.answer_words([over, no_week, fine], "this week")
    assert not ok and words == ("2 people need a look this week: Pat E. is over 40 hours; Sky L. has no usual week "
                                "on file.")
    assert page.answer_words([fine], "this week") == ("Nobody needs a look this week.", True)
    assert page.answer_words([over], "in the week of Dec 7")[0] == ("1 person needs a look in the week of Dec 7: "
                                                                    "Pat E. is over 40 hours.")
    many = [{"short": f"P{i} E.", "flags": over["flags"]} for i in range(5)]
    assert page.answer_words(many, "this week")[0].endswith("; and 2 more.")


def test_the_answer_line_never_wears_the_conflict_sign():
    """A week that needs a look isn't a conflict: a clock, never the warning sign (⚠︎ means only a conflict)."""
    need = page.answer_html("1 person needs a look this week: Pat E. is over 40 hours.", ok=False)
    assert icons.icon("time") in need and icons.icon("warning") not in need
    assert icons.icon("ok") in page.answer_html("Nobody needs a look this week.", ok=True)
    import inspect
    assert "page_help.answer(" not in inspect.getsource(page._hours_page)


def test_the_filters_are_one_row_that_wraps_never_four_squeezed_columns():
    """At 768 px four columns squeezed "Show people with nothing scheduled" until "scheduled" broke mid-word: the
    filters are one horizontal row that wraps, the toggle going under the pickers where it must."""
    import inspect
    src = inspect.getsource(page._hours_page)
    assert 'key="staff_filters"' in src and "horizontal=True" in src and "st.columns(" not in src


def test_six_days_in_a_row_reads_so_and_a_week_cut_off_checks_only_the_usual_week():
    six = page.flags_of({"hours": 30, "limit": 40, "days_worked": 6, "role": "instructor"}, has_week=True, run=6)
    assert six == [("6 days in a row", "works 6 days in a row")]
    apart = page.flags_of({"hours": 30, "limit": 40, "days_worked": 6, "role": "instructor"}, has_week=True, run=3)
    assert apart == [("Only 1 day off", "has only 1 day off")]
    cut = page.flags_of({"hours": 50, "limit": 40, "days_worked": 7, "role": "instructor"}, has_week=False,
                        checked=False, run=7)
    assert cut == [("No usual week on file", "has no usual week on file")]
    assert page.longest_run({date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 17)}) == 2


def test_the_page_names_someone_whose_usual_week_is_taken_off_file(monkeypatch):
    at = go(monkeypatch, LEAD)
    assert "Nobody needs a look this week." in shown(at) or "need a look this week" in shown(at)
    snap = data.load_snapshot("sample")
    db = _store(at)
    plans = planning.Plans.from_store(db)
    from roundup import avail, rules
    busy = rules.staff_week_summary(snap.events, snap.staff[snap.staff["role"] == "instructor"], [MON])
    busy = busy[busy["hours"] > 0].sort_values("name")
    sid = next(s for s in busy["staff_id"] if avail.week_spans(plans, s, MON) is not None)
    pats = db.rows("availability_patterns", staff_id=sid)
    for r in pats[pats["status"] == "approved"].to_dict("records"):
        db.update("availability_patterns", int(r["id"]), LEAD, "Taken off file for a test", status="replaced")
    at.run()
    assert errors(at) == []
    name = snap.staff.set_index("staff_id").loc[sid, "name"]
    short = f"{name.split()[0]} {name.split()[-1][0]}."
    text = shown(at)
    assert "need a look this week" in text or "needs a look this week" in text
    assert "No usual week on file" in text and short in text


# ---------------------------------------------------------------------------
# (b) The hours bar, and no chart or canvas table
# ---------------------------------------------------------------------------
def test_the_hours_bar_reads_42_of_40_with_over_hours_in_navy_never_orange():
    bar = page.hours_bar_html(42, 40)
    assert "42 of 40 h" in plain(bar) and "Over hours" in plain(bar)
    assert icons.icon("time") in bar and "rb-sh-over" in bar
    assert 'aria-label="42 hours of 40 hours, over hours"' in bar
    calm = page.hours_bar_html(8.75, 40)
    assert plain(calm) == "8\u00be of 40 h" and "Over hours" not in calm
    assert plain(page.hours_bar_html(32, None)) == "32 h salaried"
    assert "C75B12" not in page.CSS.upper() and "orange" not in page.CSS.lower()


def test_no_altair_chart_and_no_canvas_table(monkeypatch):
    at = go(monkeypatch, LEAD)
    assert not at.main.get("vega_lite_chart") and not at.main.get("arrow_vega_lite_chart")
    assert not at.main.dataframe
    rows = [m.value for m in at.markdown if "rb-sh-row" in m.value]
    assert rows and "Their week" in rows[0] and " of " in plain(rows[0])
    import inspect
    assert "altair" not in inspect.getsource(page)


# ---------------------------------------------------------------------------
# (c) Volunteers: one counted line, never a row
# ---------------------------------------------------------------------------
def test_volunteers_are_one_line_never_rows(monkeypatch):
    assert page.volunteers_line(18, 64, "this week", past=True) == "18 volunteers worked 64 hours this week."
    assert page.volunteers_line(1, 2.5, "in the week of Dec 28", past=False) == \
        "1 volunteer is scheduled for 2\u00bd hours in the week of Dec 28."
    week = date(2026, 12, 7)
    snap = data.load_snapshot("sample")
    vols = snap.staff[snap.staff["role"] == "volunteer"]
    at = go(monkeypatch, LEAD, staff_week=week)
    text = shown(at)
    lines = [plain(c.value) for c in at.caption if "volunteer" in plain(c.value)]
    assert len(lines) == 1 and re.fullmatch(r"\d+ volunteers? (worked|is scheduled for|are scheduled for) .+\.",
                                            lines[0])
    for name in vols["name"]:
        assert name not in text and f"{name.split()[0]} {name.split()[-1][0]}." not in text
    assert "volunteer" not in [o.lower() for o in at.multiselect(key="staff_role").options]


# ---------------------------------------------------------------------------
# (d) What your staff see is its own tab, and says what it saved
# ---------------------------------------------------------------------------
def test_what_your_staff_see_is_a_tab_and_saving_says_what_staff_now_see(monkeypatch):
    rec = "Recreation"
    at = go(monkeypatch, PM, **{ui.MY_PROGRAMS_KEY: [rec]})
    assert [t.label for t in at.tabs] == list(page.TABS)
    assert not [t for t in at.toggle if (t.key or "").startswith("privacy_")]  # only the open tab is drawn
    at.session_state[page.TAB_KEY] = page.TABS[1]
    at.run()
    assert errors(at) == []
    toggle = at.toggle(key=f"privacy_{rec}_coworkers")
    toggle.set_value(False).run()
    assert errors(at) == []
    assert "Saved: Recreation staff no longer see who else is working today." in shown(at)
    at.toggle(key=f"privacy_{rec}_coworkers").set_value(True).run()
    assert "Saved: Recreation staff now see who else is working today." in shown(at)
    assert page.saved_words(rec, "shift_partners", False) == \
        "Saved: Recreation staff no longer see who is on their bookings with them."


def test_a_role_without_the_privacy_right_gets_no_tabs(monkeypatch):
    at = go(monkeypatch, "Volunteer team")
    assert not at.tabs and [m for m in at.markdown if "rb-sh-row" in m.value]


# ---------------------------------------------------------------------------
# Their week opens Someone's schedule on that week
# ---------------------------------------------------------------------------
def test_their_week_opens_someones_schedule_on_that_week(monkeypatch):
    at = go(monkeypatch, LEAD)
    [row] = [m.value for m in at.markdown if "rb-sh-row" in m.value][:1]
    token = re.search(r"data-rb-open=\"([^\"]+)\"", row).group(1)
    import json
    ids = json.loads(html.unescape(token))["ids"]
    assert ids[0].startswith(page.WEEK_MARK) and ids[0].endswith(f"|{WED.isoformat()}")
    called = {}
    from types import SimpleNamespace
    fake = SimpleNamespace(session_state={"_rb_dialog": {"ids": ids, "page": page.PAGE}, "view_role": LEAD},
                           switch_page=lambda target, query_params=None: called.update(q=query_params))
    monkeypatch.setattr(page, "st", fake)
    monkeypatch.setitem(ui.PAGES, "my", object())
    assert page.week_clicked(page.PAGE)
    assert "_rb_dialog" not in fake.session_state  # never Details
    sid = ids[0].removeprefix(page.WEEK_MARK).split("|")[0]
    assert called["q"]["person"] == sid and called["q"]["span"] == "week" and called["q"]["day"] == WED.isoformat()
    assert called["q"]["as"] == ui.role_slug(LEAD)
