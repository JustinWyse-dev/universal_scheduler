"""Home for program managers and Leadership, day first (views/manager_home.py; the report's main ask, and owner
answers 4a and 4b, Dec 22, 2026): the day's picture before To do, the ski and Equestrian managers on their own
boards, the week strip, the Team day's people with problems first, the Program switcher keeping its pick, and a
guard that a helper home.render calls on the planners' path is called by manager_home.render too.

Invented people and bookings only, or the sample (its invented names are never written here: the sample is searched
for what a test needs). The pages run in sample mode with data/raw/ pointed at an empty folder and the clock pinned."""
from __future__ import annotations

import ast
import html
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from roundup import config as C
from roundup import overview, readiness, ui
from roundup.views import home, manager_home

from .conftest import ev, person, staff_df
from .test_home import LEAD, PM, TODAY, VT, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_manager_home import _ctx, _lines
from .test_pages import again, errors, h1s, open_as

WHOLE = manager_home.WHOLE
SKI, EQ = manager_home.SKI, manager_home.EQ
VIEWS = Path(__file__).resolve().parents[1] / "roundup" / "views"


def _md(at) -> list[str]:
    return [str(m.value) for m in at.markdown]


def _first(at, needle: str) -> int:
    """The place of the first markdown on the page holding `needle` (the page's elements in the order drawn)."""
    return next(i for i, text in enumerate(_md(at)) if needle in text)


TODO_HEAD = "<h2 class='rb-h2'>To do</h2>"


def _page_links(node) -> list[tuple[str, str]]:
    """Every st.page_link under `node`: (its words, its address's query)."""
    found = []
    if getattr(node, "type", None) == "page_link":
        found.append((node.proto.label, node.proto.query_string))
    for child in getattr(node, "children", {}).values():
        found += _page_links(child)
    return found


def _strip(at) -> list[str]:
    """The week strip's days, as they read (no-break spaces as spaces)."""
    return [b.label.replace(ui.NBSP, " ") for b in at.button if str(b.key or "").startswith(manager_home.WEEK_KEY)]


# ---------------------------------------------------------------------------
# (b) The ski and Equestrian managers land on their own boards
# ---------------------------------------------------------------------------
def test_a_ski_program_manager_lands_on_the_ski_board(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[SKI])
    assert errors(at) == []
    assert at.session_state["home_view"] == manager_home.SKI_BOARD
    assert at.segmented_control(key="home_view").options[0] == manager_home.SKI_BOARD
    text = "\n".join(_md(at))
    assert "rb-halves" in text  # the ski sheet's board
    assert f"**Short · Wed{ui.NBSP}Dec{ui.NBSP}16:**" in text  # the Short strip, Home's own copy
    keys = {str(b.key) for b in at.button}
    assert f"rb_strip_r_ski_home_{TODAY.isoformat()}" in keys and f"rb_strip_r_ski_{TODAY.isoformat()}" not in keys
    # (d) The page's name first, the program in the visible words.
    title = html.unescape(h1s(at)[0])
    assert title.startswith("Home") and "Ski & Snowboard today" in title
    # Under the board, the rest of it on Program schedules, each naming its program and its tab.
    links = dict(_page_links(at.main))
    assert links["Ski & Snowboard on Program schedules"] == "cal=ski&tab=day"
    assert links["Audit"] == "cal=ski&tab=audit"
    # The calendars and "Only what needs attention" pick bookings: greyed out on the board, saying why.
    assert at.toggle(key="home_focus").disabled


def test_an_equestrian_manager_and_leadership_picking_equestrian_land_on_the_day_sheet(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[EQ])
    assert errors(at) == []
    assert at.session_state["home_view"] == manager_home.DAY_SHEET
    assert any("rb-daysheet" in m for m in _md(at))
    links = dict(_page_links(at.main))
    assert links["Horses"] == "cal=equestrian&tab=horses" and links["Week"] == "cal=equestrian&tab=week"
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == [] and at.session_state["home_view"] == "Time blocks"
    at.segmented_control(key=manager_home.KEY).set_value(EQ).run()
    assert errors(at) == [] and at.session_state["home_view"] == manager_home.DAY_SHEET
    assert any("rb-daysheet" in m for m in _md(at))
    # Another program opens on its Team day, as before.
    other = next(p for p in at.segmented_control(key=manager_home.KEY).options
                 if p not in (EQ, SKI, WHOLE) and not p.startswith((EQ, SKI)))
    at.segmented_control(key=manager_home.KEY).set_value(other.split(ui.NBSP)[0]).run()
    assert errors(at) == [] and at.session_state["home_view"] == manager_home.TEAM


def test_a_click_on_a_board_opens_details_on_home(monkeypatch):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[SKI])
    assert errors(at) == []
    [board] = [m for m in _md(at) if "rb-halves" in m]
    asked = json.loads(html.unescape(re.search(r'data-rb-open="([^"]*)"', board).group(1)))
    # The browser's click on a lesson, handed on by ui.board_clicks (no browser here: its answer stands in).
    monkeypatch.setattr(ui, "_board_component", lambda **kw: SimpleNamespace(open=json.dumps(asked)))
    at.run()
    assert errors(at) == []
    shown = at.session_state["_rb_dialog"]
    assert shown["page"] == home.PAGE and shown["ids"] == asked["ids"]
    # The Short strip's count opens its lessons in Home's Details too.
    monkeypatch.setattr(ui, "_board_component", None)
    at.session_state["_rb_dialog"] = None
    at.button(key=f"rb_strip_r_ski_home_{TODAY.isoformat()}").click().run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["page"] == home.PAGE
    # The Equestrian Day sheet's lessons too.
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[EQ])
    [sheet] = [m for m in _md(at) if "rb-daysheet" in m]
    asked = json.loads(html.unescape(re.search(r'data-rb-open="([^"]*)"', sheet).group(1)))
    monkeypatch.setattr(ui, "_board_component", lambda **kw: SimpleNamespace(open=json.dumps(asked)))
    at.run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["ids"] == asked["ids"]


def test_the_one_place_a_programs_board_comes_first():
    assert manager_home.DEFAULT_PICTURE == {SKI: "Ski board", EQ: "Day sheet"}
    assert manager_home.pictures_for(SKI)[0] == "Ski board" and manager_home.pictures_for(EQ)[0] == "Day sheet"
    assert manager_home.pictures_for("Recreation") == manager_home.PICTURES
    assert manager_home.pictures_for(WHOLE) == home.VIEWS
    assert manager_home.default_picture(SKI, PM) == "Ski board"
    assert manager_home.default_picture(SKI, PM, lists=True) == "List"  # "Show schedules as: Lists", a phone


# ---------------------------------------------------------------------------
# (c) Day first
# ---------------------------------------------------------------------------
def test_the_day_comes_before_to_do_for_program_managers_and_leadership(monkeypatch):
    for role, depts, picture in ((PM, ["Recreation"], "rb-dp-grid"), (PM, [SKI], "rb-halves"),
                                 (PM, [EQ], "rb-daysheet"), (LEAD, [], "rb-overlay")):
        at = open_as(monkeypatch, "home", role, {"day": TODAY.isoformat()}, view_depts=depts)
        assert errors(at) == [], (role, depts)
        assert _first(at, picture) < _first(at, TODO_HEAD), (role, depts)
        # The week strip and the tiles come before the day.
        keys = [str(b.key) for b in at.button]
        assert keys.index(f"{manager_home.WEEK_KEY}0") < keys.index("rb_kpi_0")
    # Leadership's rail sits under the picture, before To do; Whole center's program lines after To do.
    assert _first(at, "rb-rail-head") < _first(at, TODO_HEAD) < _first(at, "rb-plines")
    # The volunteer team keeps To do before its picture (home.render).
    at = open_as(monkeypatch, "home", VT, {"day": TODAY.isoformat()}, home_view="Time blocks")
    assert errors(at) == []
    assert _first(at, TODO_HEAD) < _first(at, "rb-overlay")
    assert not [b for b in at.button if str(b.key or "").startswith(manager_home.WEEK_KEY)]


def test_on_a_phone_needs_attention_then_the_day_then_to_do_then_on_duty(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    attention, todo_head = _first(at, "Needs attention</div>"), _first(at, TODO_HEAD)
    assert attention < todo_head < _first(at, "On duty</div>")
    assert not _strip(at)  # no week strip on a phone


# ---------------------------------------------------------------------------
# (e) The guard: what home.render draws for planners, manager_home.render draws too
# ---------------------------------------------------------------------------
# Helpers home.render calls that manager_home replaces on purpose, each with its own copy:
KNOWN_OWN = {
    "_filters",       # manager_home._filters: its picture control, and no Whole center switch (the switcher does it)
    "_view_choice",   # the picture control, in manager_home._filters
    "_whole_center",  # the Program switcher's Whole center (manager_home._widen)
    "home_conflicts",  # called by manager_home.program_conflicts and render (for the switcher)
}


def _defs(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def planner_calls() -> set[str]:
    """The home-module functions home.render calls after its routing lines (the volunteer team's, Lodge's and
    Group reservations' Home, which was every planner's)."""
    tree = ast.parse((VIEWS / "home.py").read_text(encoding="utf-8"))
    defs = _defs(tree)
    body = defs["render"].body
    routed = next(i for i, node in enumerate(body) if isinstance(node, ast.If) and "manager_home.ROLES"
                  in ast.unparse(node.test))
    calls = {n.func.id for stmt in body[routed + 1:] for n in ast.walk(stmt)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return calls & set(defs)


def manager_calls() -> set[str]:
    """The home.<name> calls manager_home.render makes, itself or through manager_home's own functions it calls
    (manager_home._picture draws home._day_view)."""
    tree = ast.parse((VIEWS / "manager_home.py").read_text(encoding="utf-8"))
    defs = _defs(tree)
    seen, todo_, found = set(), ["render"], set()
    while todo_:
        name = todo_.pop()
        if name in seen:
            continue
        seen.add(name)
        for n in ast.walk(defs[name]):
            if not isinstance(n, ast.Call):
                continue
            if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "home":
                found.add(n.func.attr)
            elif isinstance(n.func, ast.Name) and n.func.id in defs:
                todo_.append(n.func.id)
    return found


def test_every_helper_home_draws_for_planners_is_drawn_for_program_managers_and_leadership_too():
    found = planner_calls()
    assert {"_todo_panel", "_tiles", "_day_view", "_rail_attention", "_working"} <= found  # the guard reads them
    missing = found - manager_calls() - KNOWN_OWN
    assert not missing, (
        f"home.render calls {sorted(missing)} on the planners' path, and manager_home.render (program managers' and "
        "Leadership's Home) doesn't: port the call to manager_home.render, or, if manager_home replaces it on "
        "purpose, add it to KNOWN_OWN with a comment.")


def test_the_guard_finds_a_new_helper_call(monkeypatch, tmp_path):
    """A helper call added to home.render's planner part (say "Your changes today" in the rail) is found."""
    text = (VIEWS / "home.py").read_text(encoding="utf-8")
    anchor = "    st.session_state[CONF_SETS] = sets\n"
    assert text.count(anchor) == 1
    added = text.replace(anchor, "    _your_changes(ctx)\n" + anchor)
    added += "\n\ndef _your_changes(ctx):\n    pass\n"
    (tmp_path / "home.py").write_text(added, encoding="utf-8")
    (tmp_path / "manager_home.py").write_text((VIEWS / "manager_home.py").read_text(encoding="utf-8"),
                                              encoding="utf-8")
    monkeypatch.setattr(__import__(__name__, fromlist=["VIEWS"]), "VIEWS", tmp_path)
    assert "_your_changes" in planner_calls() - manager_calls() - KNOWN_OWN


# ---------------------------------------------------------------------------
# (e) The Program switcher keeps its pick
# ---------------------------------------------------------------------------
def test_the_pick_survives_a_change_in_its_counts(monkeypatch, sample_snapshot):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Equestrian", "Recreation"])
    assert errors(at) == [] and at.segmented_control(key=manager_home.KEY).value == "Equestrian"
    at.segmented_control(key=manager_home.KEY).set_value("Recreation").run()
    assert errors(at) == [] and at.segmented_control(key=manager_home.KEY).value == "Recreation"

    def label() -> str:
        options = at.segmented_control(key=manager_home.KEY).options
        return next(o for o in options if o.startswith("Recreation")).replace(ui.NBSP, " ")

    before = label()
    # A Recreation lesson today with an instructor on it: everyone on it says they can't make it, through the store.
    evs, staff = sample_snapshot.events, sample_snapshot.staff
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    day = evs[(evs["start"].dt.date == TODAY) & (evs["department"] == "Recreation")]
    lesson = next(e for e in day.to_dict("records") if overview.is_lesson(e) and e["status"] != "cancelled"
                  and [s for s in e["staff"] if s not in vols]
                  and readiness.status_of(e, vols).key == readiness.READY)
    db = at.session_state["_rb_store_sample"]
    for sid in [s for s in lesson["staff"] if s not in vols]:
        db.confirm_shift(PM, "", sid, lesson["event_id"], "declined")
    at.run()
    assert errors(at) == []
    assert label() != before and re.search(r"✕ \d+ needs? an instructor", label()), (before, label())
    assert at.segmented_control(key=manager_home.KEY).value == "Recreation"
    assert "Recreation today" in html.unescape(h1s(at)[0])


def test_a_first_visit_pick_on_home_opens_program_schedules_on_it(monkeypatch):
    """Leadership has no program of its own (Program schedules would open on Ski & Snowboard): picking Equestrian on
    Home in a fresh session opens Program schedules on Equestrian."""
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    at.segmented_control(key=manager_home.KEY).set_value(EQ).run()
    assert errors(at) == []
    again(monkeypatch, at, "programs")
    assert errors(at) == []
    assert html.unescape(h1s(at)[0]).startswith(f"Program schedules · {C.CALENDARS['equestrian']['label']}")


# ---------------------------------------------------------------------------
# (f) The week strip
# ---------------------------------------------------------------------------
def _marks(text: str) -> dict[str, int]:
    """A strip day's counts by its marks: "Wed 16 · ✕ 1 · ⚠︎ 8" -> {"no_instructor": 1, "conflicts": 8}."""
    out = {}
    for key, mark in (("no_instructor", "✕"), ("need_people", "!"), ("conflicts", "\u26a0\ufe0e")):
        found = re.search(rf"{re.escape(mark)} (\d+)", text)
        out[key] = int(found.group(1)) if found else 0
    return out


def _line_counts(text: str) -> dict[str, int]:
    """A program line's counts: "Recreation today: 8 lessons · 1 needs an instructor · 2 conflicts"."""
    out = {}
    for key, words in (("no_instructor", r"needs? an instructor"), ("need_people", r"needs? people"),
                       ("conflicts", r"conflicts?")):
        found = re.search(rf"(\d+) {words}\b", text)
        out[key] = int(found.group(1)) if found else 0
    return out


def test_the_week_strip_has_seven_days_and_todays_counts_are_the_program_lines(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    days = _strip(at)
    assert [d.split(" · ")[0] for d in days] == ["Mon 14", "Tue 15", "Wed 16", "Thu 17", "Fri 18", "Sat 19", "Sun 20"]
    lines = _lines(at)
    # Whole center: today is every program's line summed; a conflict two programs share counts once.
    counts = [_line_counts(t) for t in lines.values()]
    today = _marks(days[2])
    for key in ("no_instructor", "need_people"):
        assert today[key] == sum(c[key] for c in counts), key
    assert max(c["conflicts"] for c in counts) <= today["conflicts"] <= sum(c["conflicts"] for c in counts)
    # One program: today is its own line.
    for program in [p for p in lines if p in C.DEPARTMENT_CALENDARS][:3]:
        at.segmented_control(key=manager_home.KEY).set_value(program).run()
        assert errors(at) == []
        assert _marks(_strip(at)[2]) == _line_counts(lines[program]), program
    # The day shown is navy and bold (the heading color), never orange; the key says what each mark means.
    css = next(m for m in _md(at) if "rb-week-key" in m)
    assert f".st-key-{manager_home.WEEK_KEY}2 button p {{ color:var(--rb-heading)" in css
    assert "C75B12" not in css.upper() and manager_home.WEEK_LEGEND in html.unescape(css)


def test_a_click_on_the_week_strip_opens_that_day_and_the_week_is_worked_out_once(monkeypatch):
    calls = []
    real = overview.week
    monkeypatch.setattr(overview, "week", lambda *a, **kw: calls.append(1) or real(*a, **kw))
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == [] and len(calls) == 1
    at.button(key=f"{manager_home.WEEK_KEY}4").click().run()  # Friday
    assert errors(at) == []
    assert at.query_params["day"] in ("2026-12-18", ["2026-12-18"])
    assert "Friday, December 18" in html.unescape(h1s(at)[0])
    assert len(calls) == 1  # the same week: kept
    css = next(m for m in _md(at) if "rb-week-key" in m)
    assert f".st-key-{manager_home.WEEK_KEY}4 button p" in css
    # Its spoken name says what each mark means.
    names = json.loads(html.unescape(re.search(r'data-names="([^"]*)"', "".join(_md(at))).group(1)))
    assert names[f"{manager_home.WEEK_KEY}4"].startswith("Friday 18") and "(the day shown)" in names[
        f"{manager_home.WEEK_KEY}4"]
    # Another week is worked out again.
    at.button(key="home_next").click().run()
    at.button(key="home_next").click().run()
    at.button(key="home_next").click().run()
    assert errors(at) == [] and len(calls) == 2


# ---------------------------------------------------------------------------
# (g) and note 5: the Team day
# ---------------------------------------------------------------------------
def test_a_recreation_lesson_with_no_instructor_is_on_the_needs_an_instructor_line(monkeypatch, sample_snapshot):
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == [] and at.session_state["home_view"] == manager_home.TEAM
    assert any(manager_home.NEEDS_HEAD in html.unescape(m) for m in _md(at))
    found = [b.key.removeprefix(manager_home.NEED_KEY) for b in at.button
             if str(b.key or "").startswith(manager_home.NEED_KEY)]
    by_id = sample_snapshot.events.set_index("event_id")
    assert found and {by_id.loc[i, "department"] for i in found} == {"Recreation"}
    # As many as the strip's ✕ for today.
    assert _marks(_strip(at)[2])["no_instructor"] == len(found)


def test_the_people_on_a_booking_with_a_problem_come_first():
    sam = ev("Sample Recreation lesson B", start="2026-12-16 13:00", end="2026-12-16 15:00", department="Recreation",
             cal="rec", staff=["sam"], event_id="recB", notes="Interns/Volunteer: 2 needed")
    ctx = _ctx(PM, ["Recreation"], extra=(sam,))
    ctx.snap.staff = pd.concat([ctx.snap.staff, staff_df(person("sam", name="Sam Invented"))], ignore_index=True)
    day_live = manager_home.scoped(ctx, "Recreation")
    day_live = day_live[day_live["start"].dt.date == TODAY]
    plain = manager_home.team_people(ctx, TODAY, "Recreation")
    assert set(plain) == {"pat", "sam"}
    assert ctx.status(day_live.set_index("event_id").loc["recB"].to_dict() | {"event_id": "recB"}).key == readiness.NEEDS
    assert manager_home.with_problems(ctx, day_live) == {"sam"}
    ordered = manager_home.team_people(ctx, TODAY, "Recreation", day_live)
    assert ordered[0] == "sam" and sorted(ordered) == sorted(plain)
    # Nothing wrong: the team panel's own order.
    calm = day_live[day_live["event_id"] != "recB"]
    assert manager_home.team_people(ctx, TODAY, "Recreation", calm) == plain
