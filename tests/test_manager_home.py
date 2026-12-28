"""Home for a program manager and Leadership, one program at a time (views/manager_home.py; owner answers 4a and
4c, Dec 22, 2026): the Program switcher, the program's scope, its Team day, and Whole center as before.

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
from roundup import planning, rules, todo, ui
from roundup.store import Store
from roundup.views import center_home, day_panel, home, manager_home, team_day, team_home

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


def test_each_choice_says_its_worst_count_as_a_mark_a_number_and_words():
    lines = [{"program": "Equestrian", "no_instructor": 1, "need_people": 3, "conflicts": 2},
             {"program": "Recreation", "no_instructor": 0, "need_people": 2, "conflicts": 1},
             {"program": "Adventure", "no_instructor": 0, "need_people": 0, "conflicts": 1},
             {"program": "Competition", "no_instructor": 2, "need_people": 0, "conflicts": 0},
             {"program": "Lodge", "no_instructor": 0, "need_people": 1, "conflicts": 0},
             {"program": "Moab Rafting", "no_instructor": 0, "need_people": 0, "conflicts": 2},
             {"program": "Groups & Military", "no_instructor": 0, "need_people": 0, "conflicts": 0}]
    said = {p: manager_home.label_for(p, lines).replace(ui.NBSP, " ")
            for p in ("Equestrian", "Recreation", "Adventure", "Competition", "Lodge", "Moab Rafting",
                      "Groups & Military", "Ski & Snowboard", WHOLE)}
    assert said == {"Equestrian": "Equestrian · ✕ 1 needs an instructor",
                    "Recreation": "Recreation · ! 2 need people",
                    "Adventure": "Adventure · \u26a0\ufe0e 1 conflict",
                    "Competition": "Competition · ✕ 2 need an instructor",
                    "Lodge": "Lodge · ! 1 needs people",
                    "Moab Rafting": "Moab Rafting · \u26a0\ufe0e 2 conflicts",
                    "Groups & Military": "Groups & Military", "Ski & Snowboard": "Ski & Snowboard", WHOLE: WHOLE}
    # The "·" never starts a line, and the mark keeps its number.
    assert manager_home.label_for("Equestrian", lines).startswith(f"Equestrian{ui.NBSP}· ✕{ui.NBSP}1 ")
    # A phone's select box shows its choice on one line, which can't wrap: the mark and the number only.
    short = {p: manager_home.label_for(p, lines, short=True).replace(ui.NBSP, " ")
             for p in ("Equestrian", "Recreation", "Adventure", "Groups & Military", WHOLE)}
    assert short == {"Equestrian": "Equestrian · ✕ 1", "Recreation": "Recreation · ! 2",
                     "Adventure": "Adventure · \u26a0\ufe0e 1", "Groups & Military": "Groups & Military", WHOLE: WHOLE}


def test_more_choices_than_a_row_or_two_holds_and_a_phone_pick_in_a_select_box():
    assert manager_home.MOST_SEGMENTS == 8
    assert not manager_home.as_select_box(["Recreation", "Equestrian", WHOLE], phone=False)
    assert not manager_home.as_select_box([*"abcdefg", WHOLE], phone=False)
    assert manager_home.as_select_box([*"abcdefgh", WHOLE], phone=False)
    assert manager_home.as_select_box(["Recreation", WHOLE], phone=True)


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


def test_picking_a_program_opens_program_schedules_on_it_and_its_own_picture(state):
    state.session_state[manager_home.KEY] = "Equestrian"
    manager_home._picked("Program manager · Recreation and Equestrian||Recreation,Equestrian", PM, False)
    assert state.session_state["prog_cal"] == "equestrian"
    assert state.session_state["_prog_role"] == "Program manager · Recreation and Equestrian||Recreation,Equestrian"
    # Equestrian's own picture is its Day sheet (manager_home.DEFAULT_PICTURE); a program without one, FIRST_PICTURE.
    assert state.session_state[manager_home.VIEW_KEY] == manager_home.DEFAULT_PICTURE["Equestrian"] == "Day sheet"
    assert manager_home.FIRST_PICTURE == "Team day"
    # Whole center has no calendar of its own: Program schedules stays where it was; the day opens By program, for
    # both roles (Home, round 2).
    state.session_state[manager_home.KEY] = WHOLE
    manager_home._picked("who", LEAD, False)
    assert state.session_state["prog_cal"] == "equestrian"
    assert state.session_state[manager_home.VIEW_KEY] == manager_home.BY_PROGRAM == "By program"
    manager_home._picked("who", PM, False)
    assert state.session_state[manager_home.VIEW_KEY] == "By program"
    manager_home._picked("who", PM, True)  # a phone, or "Show schedules as: Lists"
    assert state.session_state[manager_home.VIEW_KEY] == "List"


def test_the_one_place_to_change_a_programs_first_picture(monkeypatch):
    """TO CONFIRM with the program managers (answer 4a): two constants decide it."""
    assert manager_home.default_picture("Recreation", PM) == "Team day"
    monkeypatch.setitem(manager_home.DEFAULT_PICTURE, "Equestrian", "Timeline")
    assert manager_home.default_picture("Equestrian", LEAD) == "Timeline"
    assert manager_home.default_picture("Recreation", LEAD) == "Team day"
    assert manager_home.pictures_for("Recreation") == ["Team day", "Timeline", "Time blocks", "List"]
    assert manager_home.pictures_for(WHOLE) == manager_home.CENTER_PICTURES == ["By program", "Time blocks", "List"]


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
    opens). A booking on someone's lane says its title first, so it is never one of them."""
    found = []
    for bar in re.findall(r'<button type="button" class="[^"]*rb-td-bar[^"]*"[^>]*>', markup):
        label = html.unescape(re.search(r'aria-label="([^"]*)"', bar).group(1))
        if label.startswith("\u2715 No instructor: "):
            found.append((label, json.loads(html.unescape(re.search(r'data-rb-open="([^"]*)"', bar).group(1)))["ids"]))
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
    assert ids == ["adv18"] and label.startswith("\u2715 No instructor: Sample Adventure lesson 18, 9:00")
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
    """The Program switcher: a segmented control, or a select box when its choices wouldn't fit one row (cp3a #40,
    manager_home.as_select_box: Leadership's every program with its count is one of those on a computer too)."""
    found = [w for w in (*at.segmented_control, *at.selectbox) if w.key == manager_home.KEY]
    assert len(found) == 1, found
    return found[0]


def _board(at) -> dict[str, dict[str, int]]:
    """Whole center's scoreboard (the center board), by program: each count it shows, from its buttons
    (home-sb-<slug>-<kind>, "\u2715 1"). A program with nothing to count in a column has no button there."""
    names = {str(b.key).removesuffix("-name"): b.label.replace(ui.ZWSP, "") for b in at.button
             if str(b.key or "").startswith("home-sb-") and str(b.key).endswith("-name")}
    found: dict[str, dict[str, int]] = {name: {} for name in names.values()}
    for b in at.button:
        key = str(b.key or "")
        if key.startswith("home-sb-") and not key.endswith("-name"):
            head, kind = key.rsplit("-", 1)
            found[names[head]][kind] = int(re.search(r"\d+", b.label).group(0))
    return found


def test_the_team_day_opens_a_sample_lesson_with_no_instructor_in_details(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    counts = {p: row["no_instructor"] for p, row in _board(at).items() if row.get("no_instructor")}
    counts = {p: n for p, n in counts.items() if manager_home.default_picture(p, LEAD) == manager_home.TEAM}
    assert counts, "the sample has a lesson with no instructor today"
    program, n = next(iter(counts.items()))
    assert not [m for m in at.markdown if "rb-td-need" in str(m.value)]  # Whole center: no Team day
    switcher(at).set_value(program).run()
    assert errors(at) == [] and at.session_state["home_view"] == "Team day"
    [grid] = [str(m.value) for m in at.markdown if "rb-td-need" in str(m.value)]
    bars = need_bars(grid)
    assert len(bars) == n  # as many as the scoreboard and the switcher say
    asked = {"ids": bars[0][1]}
    # The browser's click on the bar, handed on by ui.board_clicks (no browser here: its answer stands in).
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
    assert switch.label == "Program" and switch.value == "Recreation"
    assert at.session_state["home_view"] == "Team day"
    names = _grid_names(at)
    depts = dict(zip(sample_snapshot.staff["name"], sample_snapshot.staff["department"]))
    roles = dict(zip(sample_snapshot.staff["name"], sample_snapshot.staff["role"]))
    assert names and {depts[n] for n in names} == {"Recreation"} and "volunteer" not in {roles[n] for n in names}
    # The Team day's key (views/team_day.key_line) says what its marks mean, and nothing of a booking being
    # considered (there is none on Home).
    foot = " ".join(str(m.value) for m in at.markdown if "rb-td-key" in str(m.value))
    assert "dotted: draft" in foot and "grey: Time off" in foot and "this booking" not in foot
    # No scoreboard for one program: the chips say its day.
    assert not _board(at)
    # Whole center: the center board's scoreboard, a row for every program with lessons, and the day By program.
    switcher(at).set_value(WHOLE).run()
    assert errors(at) == []
    assert "Whole center today" in html.unescape(h1s(at)[0])
    assert at.session_state["home_view"] == "By program"
    assert len(_board(at)) > 1 and "Recreation" in _board(at)
    assert not _grid_names(at)


def test_leadership_opens_on_the_whole_center_as_before(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert "Whole center today" in html.unescape(h1s(at)[0])
    assert at.session_state["home_view"] == "By program"
    assert switcher(at).value == WHOLE
    # To do is one click away: its short form in the fold "All of To do (N)" (Home, round 2).
    [fold] = [e for e in at.expander if e.label.startswith("All of To do (")]
    shown = sum("rb-todo-title" in str(m.value) for m in fold.markdown)
    assert 0 < shown <= todo.SHOWN
    # (d) Beside each program its worst count, as the scoreboard counts it: \u2715 for a lesson with no instructor.
    board = _board(at)
    options = [o.replace(ui.NBSP, " ") for o in switcher(at).options]  # on screen
    marked = 0
    for program, row in board.items():
        found = [o for o in options if o == program or o.startswith(f"{program} · ")]
        if not found:
            # A department with no lessons this week (Lodge, Equipment) is on the board only for a conflict that day
            # (overview.program_lines), so the chips' count is every conflict that day; its name still opens it.
            assert not row.get("lessons") and row.get("conflicts"), (program, row)
            continue
        [label] = found
        if n := row.get("no_instructor"):
            marked += 1
            words = "needs" if n == 1 else "need"
            assert label == f"{program} · \u2715 {n} {words} an instructor", label
    assert marked, "the sample has a lesson with no instructor today"
    assert options[-1] == WHOLE
    # One program: its Team day, its title.
    program = next(iter(board))
    switcher(at).set_value(program).run()
    assert errors(at) == []
    assert f"{program} today" in html.unescape(h1s(at)[0]).replace(ui.ZWSP, "")
    assert at.session_state["home_view"] == "Team day"
    assert at.session_state["prog_cal"] == C.DEPARTMENT_CALENDARS[program]


def test_a_department_on_the_board_only_for_a_conflict_opens_on_home(monkeypatch):
    # The sample's Tuesday of week B: a lodge room double-booked from the day the second stay arrives (a double-booking
    # is dated the day the two meet), and Lodge has no lessons (overview.program_lines gives it a row of its own, so
    # Whole center counts every conflict that day). Its name opens it as any other.
    day = date(2026, 12, 15)
    at = open_as(monkeypatch, "home", LEAD, {"day": day.isoformat()})
    assert errors(at) == []
    found = {p: row for p, row in _board(at).items() if not row.get("lessons") and row.get("conflicts")}
    assert "Lodge" in found, _board(at)
    at.button(key=center_home.count_key("Lodge", "name")).click().run()
    assert errors(at) == []
    assert at.session_state[manager_home.KEY] == "Lodge"
    # Kept a choice while it is picked (a segmented control, or a select box past MOST_SEGMENTS choices).
    [switch] = [w for w in (*at.segmented_control, *at.selectbox) if w.key == manager_home.KEY]
    assert str(switch.options[-2]).startswith("Lodge") and switch.options[-1] == WHOLE
    title = html.unescape(h1s(at)[0]).replace(ui.ZWSP, "").replace(ui.NBSP, " ")
    assert "Lodge \u00b7 " in title and "Tuesday, December 15" in title, title  # "Yesterday" between, in the tests
    assert at.session_state["prog_cal"] == C.DEPARTMENT_CALENDARS["Lodge"]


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
    other = next(p for p in _board(at) if p != "Recreation")
    switcher(at).set_value(other).run()
    assert errors(at) == [] and switcher(at).value == other
    at.session_state[ui.MY_PROGRAMS_KEY] = ["Recreation"]
    at.selectbox(key="view_role").set_value(PM).run()
    assert errors(at) == []
    assert switcher(at).value == "Recreation"
    assert at.session_state["home_view"] == "Team day"


def test_a_phone_picks_the_program_in_a_select_box(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation", "Equestrian"])
    assert errors(at) == []
    [box] = [s for s in at.selectbox if s.key == manager_home.KEY]
    assert box.label == "Program" and box.value == "Recreation"
    assert not [s for s in at.segmented_control if s.key == manager_home.KEY]
    # Each choice's count as a mark and a number, never words a one-line box would cut off.
    assert box.options[-1] == WHOLE
    assert all(re.fullmatch(r"(Recreation|Equestrian)( · [✕!\u26a0\ufe0e]+ \d+)?", o.replace(ui.NBSP, " "))
               for o in box.options[:-1]), box.options


def test_more_choices_than_most_segments_pick_in_a_select_box_and_the_pick_carries_over(monkeypatch):
    """Both sample weeks have lessons in seven programs, so Leadership's eight choices (Whole center too) are a
    segmented control. With room for only seven, the week of Dec 9 picks from a select box, and the pick still opens
    the program; with room for eight again, the week of Dec 14 keeps the same program picked in a segmented control."""
    monkeypatch.setattr(manager_home, "MOST_SEGMENTS", 7)
    monkeypatch.setattr(manager_home, "SEGMENTS_REM", 1000.0)  # here only the number of choices decides (cp3a #40)
    at = open_as(monkeypatch, "home", LEAD, {"day": "2026-12-09"})
    assert errors(at) == []
    [box] = [s for s in at.selectbox if s.key == manager_home.KEY]
    assert box.label == "Program" and box.value == WHOLE and len(box.options) > manager_home.MOST_SEGMENTS
    assert not [s for s in at.segmented_control if s.key == manager_home.KEY]
    assert at.session_state["home_view"] == "By program"
    # A computer's select box is wide enough for the words.
    counted = [o.replace(ui.NBSP, " ") for o in box.options if " · " in o.replace(ui.NBSP, " ")]
    assert counted and all(re.search(r" \d+ [a-z]", o) for o in counted), counted
    program = box.options[0].split(ui.NBSP)[0]  # the busiest, its name before its count
    box.set_value(program).run()
    assert errors(at) == []
    assert f"{program} · Wednesday, December 9" in html.unescape(h1s(at)[0]).replace(ui.ZWSP, "").replace(ui.NBSP, " ")
    assert at.session_state["home_view"] == manager_home.default_picture(program, LEAD)  # its board, or Team day
    assert at.session_state["prog_cal"] == C.DEPARTMENT_CALENDARS[program]
    # The week of Dec 14 with room for its eight choices: the same program stays picked, now in a segmented control.
    assert len(box.options) == 8
    monkeypatch.setattr(manager_home, "MOST_SEGMENTS", 8)
    at.query_params["day"] = "2026-12-16"
    at.run()
    assert errors(at) == []
    assert at.segmented_control(key=manager_home.KEY).value == program
    # Eight choices whose words wouldn't fit one row are a select box again (cp3a #40: never two rows), still picked.
    monkeypatch.setattr(manager_home, "SEGMENTS_REM", 50.0)
    at.run()
    assert errors(at) == [] and at.selectbox(key=manager_home.KEY).value == program


def test_a_pick_that_leaves_nothing_timed_says_the_chips_picked_it(monkeypatch):
    """cp3a #42: Leadership's Whole center opened at night on its problems (a conflict on an all-day hold, drawn above
    the chart) and By program said "Nothing with a start and end time on the calendars that are switched on" under a
    scoreboard of 11 lessons, 9 ready. A pick that leaves nothing timed says the chips picked it, with Show all; so does
    one program's Timeline."""
    from roundup.views import chips
    real = chips.line

    def picked(*a, **kw):  # the chips as drawn, their pick one booking with no start and end time on the chart
        real(*a, **kw)
        return frozenset({"no-such-booking"})

    monkeypatch.setattr(chips, "line", picked)
    for role, kw in ((LEAD, {}), (PM, {"view_depts": ["Recreation"], "home_view": "Timeline"})):
        at = open_as(monkeypatch, "home", role, {"day": TODAY.isoformat()}, **kw)
        assert errors(at) == [], role
        said = " ".join([str(m.value) for m in at.markdown] + [str(i.value) for i in at.info])
        assert chips.TIMED_EMPTY in said or chips.EMPTY in said, role
        assert "switched on" not in said, role
        assert [b for b in at.button if b.key == "home_chips_all_empty"], role
