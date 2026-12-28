"""Home for a program manager and Leadership, one program at a time (views/manager_home.py; owner answers 4a and
4c, Dec 22, 2026; Wave 23): Showing (names only), the program's scope, its Team day, and Whole center's day by
program.

Invented people and bookings only, or the sample (its invented names are never written here: the sample is searched
for what a test needs). The pages run in sample mode with data/raw/ pointed at an empty folder and the clock pinned."""
from __future__ import annotations

import html
import json
import re
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import planning, rules, ui
from roundup.store import Store
from roundup.views import day_panel, home, manager_home, team_day, team_home

from .conftest import ev, events, person, staff_df
from .test_home import LEAD, PM, TODAY, VT, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_pages import again, errors, h1s, open_as

WHOLE = manager_home.WHOLE


# ---------------------------------------------------------------------------
# Invented data: a week with lessons in three programs
# ---------------------------------------------------------------------------
def _staff() -> pd.DataFrame:
    return staff_df(person("pat", name="Pat Example"), person("kim", name="Kim Invented", department="Equestrian"),
                    person("lee", name="Lee Sample", department="Adventure"),
                    person("val", role="volunteer", name="Val Helper", hourly=False, department="Volunteers"))


def _week(*extra: dict) -> pd.DataFrame:
    """Mon Dec 14 to Sun Dec 20, 2026: Equestrian three lessons, Adventure two, Recreation one. A cancelled lesson,
    an all-day entry and next week's lessons never count. Adventure's lesson on Friday Dec 18 has nobody on it."""
    def lesson(day: int, dept: str, cal: str, **kw) -> dict:
        return ev(f"Sample {dept} lesson {day}", start=f"2026-12-{day:02d} 09:00", end=f"2026-12-{day:02d} 11:00",
                  department=dept, cal=cal, **kw)
    return events(
        lesson(14, "Equestrian", "equestrian", staff=["kim"]), lesson(15, "Equestrian", "equestrian", staff=["kim"]),
        lesson(16, "Equestrian", "equestrian", staff=["kim", "val"], event_id="eq16"),
        lesson(16, "Adventure", "adventure", staff=["lee"]),
        lesson(18, "Adventure", "adventure", event_id="adv18", notes="NOT STAFFED"),  # the calendar's red category
        lesson(16, "Recreation", "rec", staff=["pat"], event_id="rec16"),
        lesson(17, "Recreation", "rec", status="cancelled"), lesson(17, "Recreation", "rec", status="cancelled"),
        ev("Sample Recreation session", start="2026-12-14 00:00", end="2026-12-21 00:00", all_day=True,
           department="Recreation", event_type="banner"),
        *[lesson(22, "Recreation", "rec") for _ in range(5)],  # the week after
        *extra)


def _off(sid: str, day: int, dept: str) -> dict:
    """An invented day off on the shared calendars (never a reason)."""
    return ev("Time off", start=f"2026-12-{day:02d} 00:00", end=f"2026-12-{day + 1:02d} 00:00", all_day=True,
              event_type="time off", staff=[sid], department=dept, cal="timeoff")


def _ctx(role: str, programs=(), extra=()) -> ui.Context:
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    plans = planning.Plans.from_store(db)
    staff = _staff()
    snap = SimpleNamespace(events=planning.merge(_week(*extra), plans, staff), staff=staff, mode="sample",
                           window=(None, None), ski_sync=pd.DataFrame())
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=ui.View(role=role, departments=list(programs)), default_day=TODAY, store=db, plans=plans)


@pytest.fixture
def state(monkeypatch):
    """A stand-in for Streamlit's session and address, for the pure parts that read them."""
    fake = SimpleNamespace(session_state={}, query_params={})
    monkeypatch.setattr(manager_home, "st", fake)
    return fake


# ---------------------------------------------------------------------------
# (a) The switcher's choices
# ---------------------------------------------------------------------------
def test_a_program_manager_picks_from_my_programs_and_leadership_from_the_weeks_busiest():
    assert manager_home.programs_for(_ctx(PM, ["Recreation", "Equestrian"]), TODAY) == [
        "Recreation", "Equestrian", WHOLE]
    # Every program with lessons that week (Monday to Sunday), busiest first; a cancelled lesson, an all-day entry
    # and the next week's lessons don't count.
    assert manager_home.programs_for(_ctx(LEAD), TODAY) == ["Equestrian", "Adventure", "Recreation", WHOLE]
    assert manager_home.programs_for(_ctx(PM), date(2026, 12, 20)) == ["Equestrian", "Adventure", "Recreation", WHOLE]
    assert manager_home.programs_for(_ctx(LEAD), date(2026, 12, 22)) == ["Recreation", WHOLE]
    assert manager_home.programs_for(_ctx(LEAD), date(2027, 3, 1)) == [WHOLE]


def test_showing_is_a_select_box_of_names_wide_enough_for_the_longest():
    """Showing ▾ is a plain select of names (what each needs is in Needs you today and This week): its box is as
    wide as its longest choice, so a picked choice never wraps or is cut."""
    assert manager_home.SHOWING == "Showing"
    short = manager_home.showing_px(["Recreation", WHOLE])
    assert manager_home.showing_px(["Camps/Community/Education", WHOLE]) > short >= 12 * 8.6
    for gone in ("label_for", "SWITCH_HELP", "segments_rem", "SEGMENTS_REM", "as_select_box", "MOST_SEGMENTS",
                 "VIEW_KEY", "PICTURES", "pictures_for", "filters_on", "BOARD_HELP", "BOARD_LINKS", "WEEK_LEGEND",
                 "under_links", "double_booked", "DOUBLE_RULES", "open_program", "_PICK_ARGS"):
        assert not hasattr(manager_home, gone), gone


# ---------------------------------------------------------------------------
# (b) Which program Home opens on, and what a pick changes
# ---------------------------------------------------------------------------
def test_leadership_opens_on_the_whole_center_and_a_program_manager_on_the_first_of_my_programs(state):
    options = ["Recreation", "Equestrian", WHOLE]
    assert manager_home.default_program(_ctx(LEAD), options) == WHOLE
    assert manager_home.default_program(_ctx(PM), options) == WHOLE  # none picked: every program, as Leadership
    mine = _ctx(PM, ["Recreation", "Equestrian"])
    assert manager_home.default_program(mine, options) == "Recreation"
    # Program schedules' last program opens here for a program manager, never for Leadership (Program schedules
    # opens on Ski & Snowboard for a role with no program of its own).
    state.session_state["prog_cal"] = "equestrian"
    assert manager_home.default_program(mine, options) == "Equestrian"
    assert manager_home.default_program(_ctx(LEAD), options) == WHOLE
    state.session_state["prog_cal"] = "moab"  # not a choice
    assert manager_home.default_program(mine, options) == "Recreation"
    # The address names a program: it opens there, for anyone.
    state.query_params["cal"] = "equestrian"
    assert manager_home.default_program(mine, options) == "Equestrian"
    assert manager_home.default_program(_ctx(LEAD), options) == "Equestrian"
    # What was picked here comes first, while it is still a choice.
    state.session_state[manager_home.KEY] = WHOLE
    assert manager_home.default_program(mine, options) == WHOLE
    state.session_state[manager_home.KEY] = "Ski & Snowboard"
    assert manager_home.default_program(mine, options) == "Equestrian"


def test_picking_a_program_opens_program_schedules_on_it(state):
    state.session_state[manager_home.KEY] = "Equestrian"
    manager_home._picked("Program manager · Recreation and Equestrian||Recreation,Equestrian")
    assert state.session_state["prog_cal"] == "equestrian"
    assert state.session_state["_prog_role"] == "Program manager · Recreation and Equestrian||Recreation,Equestrian"
    # Whole center has no calendar of its own: Program schedules stays where it was.
    state.session_state[manager_home.KEY] = WHOLE
    manager_home._picked("who")
    assert state.session_state["prog_cal"] == "equestrian"


def test_the_title_names_the_program_and_the_day():
    assert manager_home.heading("Recreation", TODAY, TODAY) == "Recreation today · Wednesday, December 16"
    assert manager_home.heading(WHOLE, TODAY, TODAY) == "Whole center today · Wednesday, December 16"
    assert manager_home.heading("Equestrian", date(2026, 12, 17), TODAY) == \
        "Equestrian · Tomorrow · Thursday, December 17"
    assert manager_home.heading(WHOLE, date(2026, 12, 18), TODAY) == "Whole center · Friday, December 18"
    # A name with slashes may wrap after one, never inside a word.
    assert manager_home.heading("Camps/Community/Education", TODAY, TODAY).startswith(
        f"Camps/{ui.ZWSP}Community/{ui.ZWSP}Education today")


# ---------------------------------------------------------------------------
# The scope: one program's bookings and its people
# ---------------------------------------------------------------------------
def test_one_program_reads_its_bookings_and_its_staffs():
    ctx = _ctx(LEAD)
    shown = manager_home.scoped(ctx, "Equestrian")
    assert set(shown["department"]) == {"Equestrian"} and len(shown) == 3
    assert len(manager_home.scoped(ctx, WHOLE)) == len(ctx.snap.events)
    # Its staff, as lanes: only the program's own people working that day, never a volunteer.
    assert manager_home.team_people(ctx, TODAY, "Equestrian") == ["kim"]
    assert manager_home.team_people(ctx, TODAY, "Recreation") == ["pat"]
    assert manager_home.team_people(ctx, date(2026, 12, 18), "Adventure") == []
    # Volunteers on the program's bookings that day are counted, never named.
    assert manager_home.program_volunteers(ctx, TODAY, "Equestrian") == 1
    assert manager_home.program_volunteers(ctx, TODAY, "Recreation") == 0


def test_a_programs_conflicts_are_the_ones_about_it(monkeypatch):
    ctx = _ctx(LEAD)
    hits = pd.DataFrame([
        {"key": "a", "rule_id": "double_booked", "severity": "conflict", "event_ids": ("eq16",), "subject": "",
         "date": TODAY, "message": "", "recommendation": "", "rule": ""},
        {"key": "b", "rule_id": "double_booked", "severity": "conflict", "event_ids": ("rec16",), "subject": "",
         "date": TODAY, "message": "", "recommendation": "", "rule": ""},
        {"key": "c", "rule_id": "double_booked", "severity": "check", "event_ids": ("rec16",), "subject": "",
         "date": TODAY, "message": "", "recommendation": "", "rule": ""}])
    ctx = manager_home.dataclasses.replace(ctx, violations=hits)
    monkeypatch.setattr(ui, "dismissed", lambda: set())
    assert list(manager_home.program_conflicts(ctx, "Equestrian")["key"]) == ["a"]
    assert list(manager_home.program_conflicts(ctx, "Recreation")["key"]) == ["b"]
    assert list(manager_home.program_conflicts(ctx, WHOLE)["key"]) == ["a", "b"]


# ---------------------------------------------------------------------------
# (f) What the Team day's rows can't show: a lesson with nobody on it, and anyone off all day
# ---------------------------------------------------------------------------
def _day_live(ctx: ui.Context, program: str, day: date) -> pd.DataFrame:
    return rules.active(ctx.fold_ski(ui.on_day(manager_home.scoped(ctx, program), day)))


def test_the_team_day_finds_the_lessons_with_no_instructor_and_counts_who_is_off():
    friday = date(2026, 12, 18)
    ctx = _ctx(LEAD, extra=[_off("lee", 18, "Adventure")])
    # The lesson with nobody on it (it has no row), as the program lines count lessons.
    assert [e["event_id"] for e in manager_home.no_instructor(ctx, _day_live(ctx, "Adventure", friday))] == ["adv18"]
    assert manager_home.no_instructor(ctx, _day_live(ctx, "Equestrian", TODAY)) == []  # someone on each
    assert manager_home.no_instructor(ctx, _day_live(ctx, "Recreation", date(2026, 12, 17))) == []  # cancelled
    # Its people off that day, counted as the rail counts them, never named.
    assert manager_home.off_count(ctx, friday, "Adventure", manager_home.scoped(ctx, "Adventure")) == 1
    assert manager_home.off_count(ctx, friday, "Equestrian", manager_home.scoped(ctx, "Equestrian")) == 0
    assert [team_day.off_words(n) for n in (0, 1, 2)] == ["", "1 on time off", "2 on time off"]


def _words(markup: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup)).replace(ui.NBSP, " ")).strip()


def need_bars(markup: str) -> list[tuple[str, list[str]]]:
    """The Team day's first row: each lesson nobody teaches, (its spoken words, "\u2715 No instructor: ...", the ids it
    opens; [] for Home's still bars, whose fix is in Needs you today). A booking on someone's lane says its title
    first, so it is never one of them."""
    found = []
    for bar in re.findall(r'<(?:button type="button"|div) class="[^"]*rb-td-bar[^"]*"[^>]*>', markup):
        label = html.unescape(re.search(r'aria-label="([^"]*)"', bar).group(1))
        if label.startswith("\u2715 No instructor: "):
            opens = re.search(r'data-rb-open="([^"]*)"', bar)
            found.append((label, json.loads(html.unescape(opens.group(1)))["ids"] if opens else []))
    return found


def test_with_nobody_working_the_team_day_says_so_for_the_program_and_its_lessons_still_show(monkeypatch):
    """Friday Dec 18: Adventure's only lesson has nobody on it, and its one instructor is off all day."""
    drawn: list[dict] = []

    class Box:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(manager_home, "st", SimpleNamespace(container=lambda **kw: Box()))
    monkeypatch.setattr(team_day, "draw", lambda ctx, day, **kw: drawn.append(kw))
    friday = date(2026, 12, 18)
    ctx = _ctx(LEAD, extra=[_off("lee", 18, "Adventure")])
    manager_home._team_day(ctx, friday, "Adventure", _day_live(ctx, "Adventure", friday),
                           manager_home.scoped(ctx, "Adventure"))
    [kw] = drawn
    assert kw["program"] == "Adventure" and kw["people"] == [] and kw["off"] == 1
    assert [e["event_id"] for e in kw["lessons"]] == ["adv18"]
    markup, n = team_day.html_of(ctx, friday, **kw)
    words = _words(markup)
    # The lesson with nobody on it is the grid's first row, a red bar that opens it; then the program's empty words.
    assert n and words.index(team_day.NEEDS_HEAD) < words.index("Nobody on the Adventure staff")
    assert "Fri Dec 18" in words and "1 on time off" in words
    [(label, ids)] = need_bars(markup)
    # Home's Open row is a still picture (fix_buttons=False): its fix is in Needs you today, never twice on one screen.
    assert kw["fix_buttons"] is False and ids == []
    assert label.startswith("\u2715 No instructor: Sample Adventure lesson 18, 9:00")
    [(_, opens)] = need_bars(team_day.html_of(ctx, friday, **{**kw, "fix_buttons": True})[0])
    assert opens == ["adv18"]  # the Calendar's Staff lanes and Open needs keep the bar that opens it
    assert "Lee" not in words  # off all day: counted, never named
    # With people working: their lanes, and no row for a day with every lesson taught.
    drawn.clear()
    manager_home._team_day(ctx, TODAY, "Equestrian", _day_live(ctx, "Equestrian", TODAY),
                           manager_home.scoped(ctx, "Equestrian"))
    [kw] = drawn
    assert kw["people"] == ["kim"] and kw["lessons"] == [] and kw["off"] == 0
    markup, n = team_day.html_of(ctx, TODAY, **kw)
    assert n and "Kim Invented" in _words(markup) and team_day.NEEDS_HEAD not in _words(markup)


def switcher(at):
    """Showing ▾: a plain select box of names (Wave 23)."""
    found = [w for w in at.selectbox if w.key == manager_home.KEY]
    assert len(found) == 1, found
    return found[0]


def _choices(at) -> list[str]:
    return [str(o) for o in switcher(at).options]


def _needs_ids(at) -> list[list[str]]:
    """What each Needs you today row opens (its booking's button, ui.open_attr), in order."""
    out = []
    for m in at.markdown:
        body = str(m.value)
        if "class='rb-ff'" in body:
            found = re.search(r'data-rb-open="([^"]*)"', body)
            if found:
                out.append(json.loads(html.unescape(found.group(1)))["ids"])
    return out


def test_the_team_day_marks_a_sample_lesson_with_no_instructor_and_needs_you_today_opens_it(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert not [m for m in at.markdown if "rb-td-need" in str(m.value)]  # Whole center: no Team day
    found = None
    for program in _choices(at)[:-1]:
        if program in (manager_home.SKI, manager_home.EQ):
            continue  # their own boards
        switcher(at).set_value(program).run()
        assert errors(at) == [], program
        grids = [str(m.value) for m in at.markdown if "rb-td-need" in str(m.value)]
        if grids and need_bars(grids[0]):
            found = program, need_bars(grids[0])
            break
    assert found, "the sample has a lesson with no instructor today"
    program, bars = found
    # Each still bar carries its Needs you today number; the row there opens it.
    assert all(ids == [] for _, ids in bars)
    opens = _needs_ids(at)
    assert opens, "Needs you today lists it"
    asked = {"ids": opens[0]}
    # The browser's click on the row's booking, handed on by ui.board_clicks (no browser here: its answer stands in).
    monkeypatch.setattr(ui, "_board_component", lambda **kw: SimpleNamespace(open=json.dumps(asked)))
    at.run()
    assert errors(at) == []
    assert at.session_state["_rb_dialog"]["ids"] == asked["ids"] and at.session_state["_rb_dialog"]["page"] == home.PAGE


# ---------------------------------------------------------------------------
# (e) The day panel lists exactly the people asked for; the volunteer team's part of Home
# ---------------------------------------------------------------------------
def test_the_team_panel_lists_exactly_the_people_asked_for():
    ctx = _ctx(PM, ["Recreation"])
    assert day_panel.team_ids(ctx, TODAY, ids=["kim", "val", "pat"]) == ["kim", "pat"]  # in that order, no volunteer
    assert day_panel.team_ids(ctx, TODAY, highlight="pat", ids=["kim", "pat"]) == ["pat", "kim"]
    assert day_panel.team_ids(ctx, TODAY, ids=[]) == []
    team, n = day_panel.team_html(ctx, TODAY, ids=["kim"])
    words = html.unescape(re.sub(r"<[^>]+>", " ", team))
    assert n and "Kim Invented" in words and "Pat Example" not in words and "Lee Sample" not in words
    assert "Val" not in words
    assert day_panel.team_html(ctx, TODAY, ids=[]) == ("", 0)
    # Without `ids`, everyone working that day, as before.
    every, _ = day_panel.team_html(ctx, TODAY)
    assert all(name in html.unescape(every) for name in ("Kim Invented", "Pat Example", "Lee Sample"))


def test_the_volunteer_teams_part_of_home_runs_for_the_volunteer_team_only(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(team_home, "_draw", lambda ctx, day: seen.append(ctx.view.role))
    for role in (VT, "Lodge & operations", PM, LEAD):
        at = open_as(monkeypatch, "home", role, {"day": TODAY.isoformat()})
        assert errors(at) == [], role
    assert seen and set(seen) == {VT}


# ---------------------------------------------------------------------------
# (c) and (d) The page, with the sample
# ---------------------------------------------------------------------------
def _grid_names(at) -> list[str]:
    """The names on the Team day's lanes (the team panel's name buttons)."""
    grids = [str(m.value) for m in at.markdown if "rb-dp-grid" in str(m.value)]
    return [html.unescape(n) for g in grids for n in re.findall(r"class=\"rb-who\"[^>]*>([^<]+)</button>", g)]


def test_a_recreation_manager_opens_on_recreations_team_day(monkeypatch, sample_snapshot):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    assert "Recreation today" in html.unescape(h1s(at)[0])
    assert h1s(at)[0].startswith("Home")  # the page's name first, for screen readers
    switch = switcher(at)
    assert switch.label == manager_home.SHOWING and switch.value == "Recreation"
    assert _choices(at) == ["Recreation", WHOLE]
    names = _grid_names(at)
    depts = dict(zip(sample_snapshot.staff["name"], sample_snapshot.staff["department"]))
    roles = dict(zip(sample_snapshot.staff["name"], sample_snapshot.staff["role"]))
    assert names and {depts[n] for n in names} == {"Recreation"} and "volunteer" not in {roles[n] for n in names}
    # No key line under the Team day: what its marks mean is in Help.
    assert not [m for m in at.markdown if "rb-td-key" in str(m.value)]
    # Whole center: the day by program, no scoreboard and no lanes.
    switcher(at).set_value(WHOLE).run()
    assert errors(at) == []
    assert "Whole center today" in html.unescape(h1s(at)[0])
    assert not [b for b in at.button if str(b.key or "").startswith("home-sb-")]
    assert not _grid_names(at)


def test_leadership_opens_on_the_whole_center(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert "Whole center today" in html.unescape(h1s(at)[0])
    assert switcher(at).value == WHOLE
    # Nothing under the day: no fold of To do, no Who's working.
    assert not [e for e in at.expander if e.label.startswith("All of To do")]
    options = _choices(at)
    assert options[-1] == WHOLE and len(options) > 2
    assert all(o in C.DEPARTMENTS for o in options[:-1]), options  # names only
    # One program: its picture, its title; Program schedules follows.
    program = next(o for o in options if o not in (manager_home.SKI, manager_home.EQ, WHOLE))
    switcher(at).set_value(program).run()
    assert errors(at) == []
    assert f"{program} today" in html.unescape(h1s(at)[0]).replace(ui.ZWSP, "")
    assert at.session_state["prog_cal"] == C.DEPARTMENT_CALENDARS[program]


def test_program_schedules_opens_on_the_program_picked_on_home(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation", "Equestrian"])
    assert errors(at) == [] and switcher(at).value == "Recreation"
    switcher(at).set_value("Equestrian").run()
    assert errors(at) == [] and at.session_state["prog_cal"] == "equestrian"
    again(monkeypatch, at, "programs")
    assert errors(at) == []
    assert html.unescape(h1s(at)[0]).startswith(f"Program schedules · {C.CALENDARS['equestrian']['label']}")
    # Back on Home, the program picked is still picked.
    again(monkeypatch, at, "home")
    assert errors(at) == [] and switcher(at).value == "Equestrian"
    assert "Equestrian today" in html.unescape(h1s(at)[0])


def test_another_view_as_opens_on_its_own_program(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    other = next(p for p in _choices(at)[:-1] if p != "Recreation")
    switcher(at).set_value(other).run()
    assert errors(at) == [] and switcher(at).value == other
    at.session_state[ui.MY_PROGRAMS_KEY] = ["Recreation"]
    at.selectbox(key="view_role").set_value(PM).run()
    assert errors(at) == []
    assert switcher(at).value == "Recreation"


def test_a_phone_picks_the_program_from_names(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation", "Equestrian"])
    assert errors(at) == []
    box = switcher(at)
    assert box.label == manager_home.SHOWING and box.value == "Recreation"
    assert _choices(at) == ["Recreation", "Equestrian", WHOLE]


def test_a_pick_carries_over_into_the_next_week(monkeypatch):
    """A program picked on Dec 9 stays picked on Dec 16, kept a choice even in a week where it has no lessons."""
    at = open_as(monkeypatch, "home", LEAD, {"day": "2026-12-09"})
    assert errors(at) == [] and switcher(at).value == WHOLE
    program = _choices(at)[0]  # the busiest that week
    switcher(at).set_value(program).run()
    assert errors(at) == []
    assert f"{program} · Wednesday, December 9" in html.unescape(h1s(at)[0]).replace(ui.ZWSP, "").replace(ui.NBSP, " ")
    assert at.session_state["prog_cal"] == C.DEPARTMENT_CALENDARS[program]
    at.query_params["day"] = "2026-12-16"
    at.run()
    assert errors(at) == [] and switcher(at).value == program and program in _choices(at)
