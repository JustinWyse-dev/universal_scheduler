"""Someone's schedule (views/my_schedule.py, a role that plans looking at someone): the picker starts empty and
reads "Name I. · Role · Program"; tabs Schedule and Availability; the week drawn like the Team day, the hours in
words and the answers counted; Confirm for them saves an answer for that person and says so with Undo; the
Availability tab is their My availability in the third person. Also: a fresh visit to a day gone by opens on today
and offers that day; My availability's "Nothing has changed" waits while the grid differs from what's on file.

The invented sample, never named here: it is searched for what a test needs. The pages run in sample mode with
data/raw/ pointed at an empty folder, at a pinned Wednesday morning."""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

import pytest

from roundup import config as C
from roundup import data, people, planning, store
from roundup.views import my_schedule as my

from .test_my_schedule import booked, seeded, staff_ids, waiting
from .test_pages import errors, h1s, open_as
from .test_todo import LEAD, NOW, PM, STAFF, _store

WED = NOW.date()
MON = date(2026, 12, 14)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: WED)


def plain(text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(str(text))).replace("\u00a0", " ")
                    .replace("\u2060", "").split())


def shown(at) -> str:
    return " ".join(plain(m.value) for m in at.markdown) + " " + " ".join(plain(c.value) for c in at.caption)


def staff() -> "data.pd.DataFrame":
    return data.load_snapshot("sample").staff


def short(sid: str) -> str:
    return people.short_name(staff().set_index("staff_id").loc[sid, "name"])


def busy_this_week() -> str:
    """A sample staff member with bookings still to come this week that wait for a Confirm."""
    evs = seeded()
    return next(s for s in staff_ids() if len(waiting(evs, s, WED, MON + timedelta(days=6))) >= 2)


# ---------------------------------------------------------------------------
# (e) The picker
# ---------------------------------------------------------------------------
def test_the_picker_starts_empty_and_each_option_reads_name_role_program(monkeypatch):
    at = open_as(monkeypatch, "my", PM)
    assert errors(at) == []
    pick = at.selectbox(key="my_person")
    assert pick.value is None and pick.proto.placeholder == "Pick a person"
    team = staff()
    team = team[team["role"] != "volunteer"].set_index("staff_id")
    labels = my.option_labels(team.reset_index())
    for sid, label in labels.items():
        r = team.loc[sid]
        want = f"{people.short_name(r['name'])} · {r['role'][:1].upper()}{r['role'][1:]} · {r['department']}"
        assert label == want or label == f"{r['name']} · {r['role'][:1].upper()}{r['role'][1:]} · {r['department']}"
    assert set(pick.options) == set(labels.values())
    assert all(re.fullmatch(r"\S.* · [A-Z][a-z ]+ · .+", o) for o in pick.options)


def test_two_people_whose_words_would_match_get_their_full_names():
    from .conftest import person, staff_df
    two = staff_df(person("a", name="Sam Reed"), person("b", name="Sam Rowe"), person("c", name="Ash Cedar"))
    labels = my.option_labels(two)
    assert labels["a"].startswith("Sam Reed · ") and labels["b"].startswith("Sam Rowe · ")
    assert labels["c"].startswith("Ash C. · ")


# ---------------------------------------------------------------------------
# The week drawn, the hours in words, the answers counted (f)
# ---------------------------------------------------------------------------
def test_someones_schedule_draws_the_week_with_the_counts_line(monkeypatch):
    sid = busy_this_week()
    at = open_as(monkeypatch, "my", LEAD, my_person=sid)
    assert errors(at) == []
    assert [t.label for t in at.tabs] == list(my.TABS)
    assert at.button_group(key=my.SPAN_KEY).value == my.WEEK  # Someone's schedule opens on their week
    grids = [m.value for m in at.markdown if "rb-dp-box" in m.value]
    assert len(grids) == 5  # Wednesday to Sunday, each drawn on the Team day's grid: Monday and Tuesday fold
    text = shown(at)
    asks = len(waiting(seeded(), sid, WED, MON + timedelta(days=6)))
    found = re.search(r"\u2713 (\d+) confirmed \u00b7 \? (\d+) not confirmed yet", text)
    assert found and int(found.group(2)) == asks
    assert re.search(r"of \d+ h this week \u00b7 (no days off|days? off [A-Z][a-z]{2})", text)
    assert not at.metric  # the week in words, not tiles
    assert not at.get("download_button")  # no calendar file of someone else's


def test_the_days_before_today_fold_so_today_is_on_the_first_screen(monkeypatch):
    """Today (a pinned Wednesday) is the week's third day: Monday and Tuesday fold under one quiet toggle, today's
    picture comes first, and Show draws the whole week."""
    days = [MON + timedelta(days=i) for i in range(7)]
    assert my.earlier_days(days, WED) == days[:2]
    assert my.earlier_days(days, MON) == [] and my.earlier_days(days, date(2026, 12, 28)) == []
    words = my.early_words(days[:2], False)
    assert plain(words) == "Before today: Mon Dec 14 \u2013 Tue Dec 15 \u00b7 Show"
    assert "Mon\u00a0Dec\u00a014" in words and "\u00a0\u00b7" in words  # a date never splits; no line starts "·"
    assert plain(my.early_words(days[:1], True)) == "Before today: Mon Dec 14 \u00b7 Hide"
    sid = busy_this_week()
    at = open_as(monkeypatch, "my", PM, my_person=sid)
    assert errors(at) == []
    text = shown(at)
    assert "Monday, December 14" not in text and "Wednesday, December 16 · today" in text
    at.button(key="my_early").click().run()
    assert errors(at) == []
    assert len([m for m in at.markdown if "rb-dp-box" in m.value]) == 7
    assert plain(at.button(key="my_early").label).endswith("· Hide")


def test_the_counts_line_in_words():
    assert my.counts_words(4, 3, 1) == "\u2713 4 confirmed \u00b7 ? 3 not confirmed yet \u00b7 \u26a0\ufe0e 1 conflict"
    assert my.counts_words(0, 2, 0) == "\u2713 0 confirmed \u00b7 ? 2 not confirmed yet"
    assert my.counts_words(1, 0, 2).endswith("2 conflicts")


# ---------------------------------------------------------------------------
# (g) Confirm for them
# ---------------------------------------------------------------------------
def test_confirm_for_them_saves_an_answer_for_that_person_and_undo_takes_it_back(monkeypatch):
    sid = busy_this_week()
    at = open_as(monkeypatch, "my", PM, my_person=sid)
    assert errors(at) == []
    yes = [b for b in at.button if str(b.key or "").startswith("my-s-yes-")]
    assert yes and all(b.label == "Confirm for them" for b in yes)
    asks = waiting(seeded(), sid, WED, MON + timedelta(days=6))
    yes[0].click().run()
    assert errors(at) == []
    db = _store(at)
    plans = planning.Plans.from_store(db)
    done = [e for e in asks if planning.answer_for(plans, e, sid) == "confirmed"]
    assert len(done) == 1
    line = shown(at)
    assert f"Confirmed for {short(sid)}: " in line
    assert len([b for b in at.button if str(b.key or "").startswith("my-s-yes-")]) == len(yes) - 1
    undo = at.button(key="my-confirmed-undo")
    assert undo.label == "Undo"
    undo.click().run()
    assert errors(at) == []
    assert planning.answer_for(planning.Plans.from_store(db), done[0], sid) == ""
    assert "waiting for a confirm again" in shown(at)
    assert len([b for b in at.button if str(b.key or "").startswith("my-s-yes-")]) == len(yes)


def test_each_booking_offers_mark_out_and_find_cover(monkeypatch):
    sid = busy_this_week()
    at = open_as(monkeypatch, "my", PM, my_person=sid)
    assert errors(at) == []
    links = [p for p in at.get("page_link") if p.proto.label == f"Mark {short(sid)} out"]
    covers = [b for b in at.button if str(b.key or "").startswith("my-s-cover-")]
    assert links and covers and all(b.label == "Find cover" for b in covers)
    covers[0].click().run()
    assert errors(at) == []
    asked = at.session_state["_rb_assign"]
    assert asked["replaces"] == sid and asked["page"] == my.PAGE


# ---------------------------------------------------------------------------
# (h) The Availability tab, in the third person
# ---------------------------------------------------------------------------
def test_the_availability_tab_reads_in_the_third_person(monkeypatch):
    from roundup import ui
    sid = busy_this_week()
    at = open_as(monkeypatch, "my", PM, query={"tab": "availability"}, my_person=sid, **{ui.MY_PROGRAMS_KEY: []})
    assert errors(at) == []
    assert at.session_state[my.TAB_KEY] == my.TABS[1]
    text = shown(at)
    assert "Their usual week" in text and "Your regular week" not in text
    assert "You're sending" not in text and "Send your availability" not in text
    labels = [m.label for m in at.multiselect]
    assert "Dates they can't make (optional)" in labels
    assert [b.label for b in at.button if b.key == f"ma_send_{sid}"] == ["Save their availability"]
    assert any("they can work" in plain(c.value) for c in at.caption)


def test_a_role_that_cant_save_someones_availability_reads_it_only(monkeypatch):
    vol = staff_ids(volunteers=True)[0]
    at = open_as(monkeypatch, "my-availability", "Volunteer team", ma_person=vol)
    assert errors(at) == []
    assert "They change it on My availability." in shown(at)
    assert not [b for b in at.button if str(b.key or "").startswith("ma_send_")]
    assert "Their usual week" in shown(at)


# ---------------------------------------------------------------------------
# Wave 16's leftover: a fresh visit to a day gone by opens on today and offers that day
# ---------------------------------------------------------------------------
def test_a_fresh_visit_to_a_day_gone_by_opens_on_today_and_offers_it(monkeypatch):
    from roundup import ui
    from streamlit.testing.v1 import AppTest

    from .test_pages import RUNNER
    sid = staff_ids()[0]
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "my")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = PM
    for k, v in {"person": sid, "day": "2026-12-10", "span": "day"}.items():
        at.query_params[k] = v
    at.run()  # a fresh visit: no run of this session before it
    assert errors(at) == []
    assert at.session_state[ui.DAY_KEY] == WED and at.query_params.get("day") == WED.isoformat()
    assert "You had Thu Dec 10 open." in shown(at)
    at.button(key=f"rb_had_open_{my.PAGE}").click().run()
    assert errors(at) == [] and at.session_state[ui.DAY_KEY] == date(2026, 12, 10)
    # Inside the session, a link to a day gone by opens it (as before).
    at = open_as(monkeypatch, "my", PM, query={"person": sid, "day": "2026-12-10", "span": "day"})
    assert errors(at) == [] and at.session_state[ui.DAY_KEY] == date(2026, 12, 10)
    assert "You had" not in shown(at)


# ---------------------------------------------------------------------------
# cp2 finding 24: "Nothing has changed" waits while the grid differs, and the grid starts over after a send
# ---------------------------------------------------------------------------
def test_nothing_has_changed_waits_while_a_tick_differs_and_the_grid_starts_over_after_sending(monkeypatch):
    sid = staff_ids()[0]
    at = open_as(monkeypatch, "my-availability", STAFF, view_person=sid)
    assert errors(at) == []
    at.radio(key=f"ma_for_{sid}").set_value("open").run()
    same = at.button(key=f"ma_same_{sid}")
    grid = f"ma_grid_{sid}_open"
    at.session_state[grid] = {"edited_rows": {"6": {"Evening": True}}, "added_rows": [], "deleted_rows": []}
    at.run()
    assert errors(at) == []
    assert "You're sending" in shown(at)
    same = at.button(key=f"ma_same_{sid}")
    assert same.disabled and "send that, or put it back first" in same.help
    send = at.button(key=f"ma_send_{sid}")
    if send.disabled:  # a booking would fall outside: say yes to it
        at.checkbox(key=f"ma_anyway_{sid}_open").check().run()
    at.button(key=f"ma_send_{sid}").click().run()
    assert errors(at) == []
    assert "Sent: a program manager will approve it." in shown(at)
    assert "You're sending" not in shown(at)  # the grid started over from what is now on file
    assert not at.button(key=f"ma_same_{sid}").disabled  # as on file again


# ---------------------------------------------------------------------------
# Wave 18, L2: Someone's schedule in a planner's People menu; Someone's availability is its tab
# ---------------------------------------------------------------------------
def test_a_planners_people_menu_has_someones_schedule_and_no_someones_availability():
    from roundup import ui
    for role in (PM, LEAD, "Volunteer team"):
        sections, more = ui.menu_for(role)
        if role == "Volunteer team":
            people_pages = dict(sections)["People"]
        else:  # Wave 23 pared these menus: Someone's schedule opens from every name, and from More pages
            people_pages = more
            assert "People" not in dict(sections), role
        assert "my" in people_pages and ui.menu_label("my", role) == "Someone's schedule", role
        assert "my-availability" not in people_pages and "my-availability" not in more, role
    for role in ("Lodge & operations", "Group reservations"):  # no People group: it stays under More pages
        assert "my-availability" not in ui.menu_for(role)[1], role
    for role in ("Staff member", "Volunteer"):  # their own My availability stays theirs
        assert "my-availability" in [k for _, keys in ui.menu_for(role)[0] for k in keys], role


def test_someones_availability_by_address_opens_their_schedule_on_availability(monkeypatch):
    from roundup.views import my_availability
    went = []
    monkeypatch.setattr(my_availability.st, "switch_page",
                        lambda page, query_params=None: went.append(query_params))
    sid = staff_ids()[0]
    from .test_pages import run_page
    at = run_page(monkeypatch, "my-availability", PM, {"person": sid})
    assert errors(at) == []
    assert went == [{"person": sid, "tab": "availability"}]
    went.clear()
    at = run_page(monkeypatch, "my-availability", PM)  # no person: the page opens as it did, picker first
    assert errors(at) == [] and went == []
    at = run_page(monkeypatch, "my-availability", STAFF, {"person": sid})  # their own page: never sent away
    assert errors(at) == [] and went == []
