"""Program schedules: each board shows this session's statuses, keeps its tab, opens on the role's own program,
and says where each source's data stops.

Invented data only. Page tests run the sample (invented) data with data/raw/ pointed at an empty folder, and the
clock is pinned to Tue Dec 15, 2026, so nothing here depends on the real date or time of day.
"""
from __future__ import annotations

import ast
import dataclasses
import html
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import catalog, data, groupsplan, readiness, skisync, ui
from roundup.salesforce.gateway import SourceStatus
from roundup.sources import manual
from roundup.views import programs

from .conftest import ev, events, person, staff_df
from .test_pages import errors, h1s, run_page

NOW = datetime(2026, 12, 15, 9, 0)  # Tue Dec 15, 2026: inside the sample's copy (Nov 30 – Jan 4)
SOURCE = Path(programs.__file__).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _qp(at, key: str) -> str | None:
    value = at.query_params.get(key)
    return value[0] if isinstance(value, list) else value


def _texts(at) -> str:
    """Every line of text on the page, as a reader sees it (HTML entities such as &#x27; turned back into text)."""
    return html.unescape(" ".join([m.value for m in at.markdown] + [c.value for c in at.caption]
                                  + [b.label for b in at.button] + [i.value for i in at.info]))


def _h2s(at) -> list[str]:
    return [html.unescape(re.sub(r"<[^>]+>", "", h)).strip()
            for m in at.markdown for h in re.findall(r"<h2[^>]*>(.*?)</h2>", m.value, re.S)]


def _calls(name: str, tree: ast.AST | None = None) -> list[ast.Call]:
    tree = tree or ast.parse(SOURCE)
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == name]


# ---------------------------------------------------------------------------
# 1. Each session sees its own statuses
# ---------------------------------------------------------------------------
def _ctx(lesson: dict) -> ui.Context:
    snap = data.Snapshot("sample", Path("."), events(lesson), staff_df(person("inst-a")), pd.DataFrame())
    return ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(), date(2026, 12, 15))


def _lesson(**kw) -> dict:
    return ev("Private lesson · A.B.", "2026-12-15 09:00", "2026-12-15 11:00", event_id="lesson-1",
              source="ski_schedule", event_type="individual lesson", department="Ski & Snowboard", code="", **kw)


def test_programs_keeps_no_session_of_its_own():
    assert not hasattr(programs, "_CTX")
    assert "global _CTX" not in SOURCE


def test_two_sessions_each_see_their_own_marks():
    # The same lesson in two sessions: one copy has nobody teaching, the other has an instructor.
    uncovered = _ctx(_lesson(notes="NOT STAFFED"))
    covered = _ctx(_lesson(staff=["inst-a"]))
    red = programs._cell("A.B.", "ski", ids=["lesson-1"], ctx=uncovered)
    green = programs._cell("A.B.", "ski", ids=["lesson-1"], ctx=covered)
    assert f"rb-st-{readiness.NO_INSTRUCTOR}" in red and "✕\u00a0A.B." in red and "No instructor" in red
    assert f"rb-st-{readiness.READY}" in green and "✕" not in green and "No instructor" not in green
    # Drawing one session's board never changes the other's.
    assert programs._cell("A.B.", "ski", ids=["lesson-1"], ctx=uncovered) == red
    # With no session at all, a cell shows no status rather than a guess.
    bare = programs._cell("A.B.", "ski", ids=["lesson-1"])
    assert "rb-st-" not in bare and "✕" not in bare and "lesson-1" in bare


def test_every_board_cell_with_events_is_given_this_sessions_context():
    cells = _calls("_cell")
    assert len(cells) > 10
    for call in cells:
        named = {k.arg for k in call.keywords}
        if "ids" in named or len(call.args) >= 6:
            assert "ctx" in named, f"programs.py line {call.lineno}: a cell with events needs ctx=ctx"


# ---------------------------------------------------------------------------
# 2. Tabs keep their place
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("label,slug", [("Week at a glance", "week-at-a-glance"), ("Day sheet", "day-sheet"),
                                        ("Sheet and GoMeddo", "sheet-and-gomeddo"), ("CE trainings", "ce-trainings")])
def test_a_tab_has_a_plain_name_in_the_address(label, slug):
    assert programs._tab_slug(label) == slug


def test_every_program_view_keeps_its_tab():
    tree = ast.parse(SOURCE)
    funcs = {f.name: f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)}
    for f in funcs.values():
        for n in ast.walk(f):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "tabs":
                assert f.name == "_tabs", f"{f.name} (line {n.lineno}) calls st.tabs without a key: use _tabs"
    for view in ("view_ski", "view_equestrian", "view_lodge", "view_interns", "view_school"):
        assert _calls("_tabs", funcs[view]), view
    # Group reservations' board is Groups & holds (views/groups_board.py), through programs._tabs too.
    board = (Path(programs.__file__).parent / "groups_board.py").read_text(encoding="utf-8")
    assert "programs._tabs(\"groups\", TABS)" in board


def test_lodge_opens_on_lodge_and_keeps_its_tab_until_the_data_ends(monkeypatch):
    at = run_page(monkeypatch, "programs", "Lodge & operations", {"tab": "turnovers", "day": "2026-12-15"})
    assert errors(at) == []
    assert at.session_state["prog_cal"] == "lodge" and _qp(at, "cal") == "lodge"
    assert html.unescape(h1s(at)[0]).startswith("Program schedules · Lodge")
    assert at.session_state["prog_tab_lodge"] == "Turnovers" and _qp(at, "tab") == "turnovers"
    assert "Next 14 days" in _h2s(at)
    # Next week: the same tab, and the address still names it.
    at.button(key="prog_next").click().run()
    assert errors(at) == []
    assert _qp(at, "day") == "2026-12-22"
    assert at.session_state["prog_tab_lodge"] == "Turnovers" and _qp(at, "tab") == "turnovers"
    # The arrows go as far as the last week the data reaches (the sample's copy ends Mon Jan 4), and say why.
    at.button(key="prog_next").click().run()
    assert not at.button(key="prog_next").disabled
    at.button(key="prog_next").click().run()
    assert errors(at) == [] and _qp(at, "day") == "2027-01-05"
    stop = at.button(key="prog_next")
    assert stop.disabled and "ends Mon Jan 4" in stop.help
    assert at.session_state["_rb_btn_names"]["prog_next"] == "Next week: the data ends Mon Jan 4"
    assert "Roundup's copy of GoMeddo reservations ends Mon Jan 4; later days aren't in it yet." in _texts(at)
    assert at.session_state["prog_tab_lodge"] == "Turnovers"


def test_a_program_remembers_its_tab_when_you_come_back(monkeypatch):
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "lodge", "tab": "turnovers", "day": "2026-12-15"})
    assert errors(at) == [] and at.session_state["prog_tab_lodge"] == "Turnovers"
    at.selectbox(key="prog_pick").set_value("ski").run()
    assert errors(at) == [] and at.session_state["prog_cal"] == "ski"
    assert _qp(at, "tab") is None  # Ski opens on its first tab, so the address names none
    at.selectbox(key="prog_pick").set_value("lodge").run()
    assert errors(at) == []
    assert at.session_state["prog_tab_lodge"] == "Turnovers" and _qp(at, "tab") == "turnovers"


# ---------------------------------------------------------------------------
# 3. The right program for the role
# ---------------------------------------------------------------------------
def _as(role: str, departments=()) -> SimpleNamespace:
    return SimpleNamespace(view=ui.View(role=role, departments=list(departments)))


def test_each_role_has_a_program_to_open_on():
    assert programs._role_cal(_as("Lodge & operations")) == "lodge"
    assert programs._role_cal(_as("Group reservations")) == "groups"
    assert programs._role_cal(_as("Program manager", ["Equestrian", "Lodge"])) == "equestrian"
    assert programs._role_cal(_as("Leadership")) is None
    # Anyone with My programs opens on the first of them (before falling back to Ski & Snowboard).
    assert programs._first_program(_as("Leadership", ["Lodge", "Recreation"])) == "lodge"
    assert programs._first_program(_as("Leadership")) is None


@pytest.mark.parametrize("role,cal,label", [("Group reservations", "groups", "Groups & Military"),
                                            ("Lodge & operations", "lodge", "Lodge")])
def test_lodge_and_groups_open_on_their_own_board(monkeypatch, role, cal, label):
    at = run_page(monkeypatch, "programs", role, {"day": "2026-12-15"})
    assert errors(at) == []
    assert at.session_state["prog_cal"] == cal and _qp(at, "cal") == cal
    assert html.unescape(h1s(at)[0]).startswith(f"Program schedules · {label}")


# ---------------------------------------------------------------------------
# 4. Lodge: turnovers across two weeks, with the whole lodge flagged
# ---------------------------------------------------------------------------
def _stay(room: str, start: str, end: str, event_id: str) -> dict:
    return ev("Lodge stay – Sample Group", start, end, event_id=event_id, source="lodge", event_type="lodge stay",
              department="Lodge", rooms=[room], code="")


def test_turnovers_list_two_weeks_and_flag_a_whole_lodge_day():
    rooms = [f"Lodge Room 10{i}" for i in range(1, 6)]
    stays = [_stay(r, "2026-12-16 16:00", "2026-12-20 10:00", f"stay-{r[-3:]}") for r in rooms]  # all five leave Sun
    stays.append(_stay(rooms[0], "2026-12-20 16:00", "2026-12-23 10:00", "stay-next"))  # one turns the same day
    with catalog.using({"lodge_turnover": {"settings": {"rooms": 4}}}):  # as set on Conflicts > Rules
        turns = groupsplan.turnovers(events(*stays), date(2026, 12, 15), date(2026, 12, 28))
    ahead = programs.turnover_list(turns, len(rooms))
    assert [r["day"] for r in ahead] == [date(2026, 12, 16), date(2026, 12, 20), date(2026, 12, 23)]
    sunday = ahead[1]
    assert sunday["whole"] and (sunday["out"], sunday["in"], sunday["same_day"]) == (5, 1, 1)
    assert sunday["watch"] == "⚠︎ Whole lodge turns over (all 5 rooms); 1 room more than housekeeping can turn"
    assert not ahead[0]["whole"] and ahead[0]["watch"] == ""
    assert set(sunday["event_ids"]) == {f"stay-{r[-3:]}" for r in rooms} | {"stay-next"}
    # The week's board takes every day, quiet ones too.
    assert len(programs.turnover_list(turns, len(rooms), every_day=True)) == 14


# ---------------------------------------------------------------------------
# 5. Ski: a Day tab, a Tomorrow button, and one line for flex and offsite
# ---------------------------------------------------------------------------
def _ski(title: str, kind: str, staff=(), start="2026-12-15 09:00", end="2026-12-15 12:00", **kw) -> dict:
    return ev(title, start, end, source="ski_schedule", event_type=kind, department="Ski & Snowboard",
              staff=list(staff), code="", **kw)


def test_the_ski_day_says_who_is_on_flex_and_what_is_offsite():
    day = date(2026, 12, 15)
    df = events(
        _ski("Flex", "flex", ["flex-1"]),
        _ski("On call", "on call", ["flex-2"]),
        _ski("BI SKI · A.B.", "individual lesson", ["inst-a"], notes="At Canyons", location="Offsite"),
        _ski("BI SKI · C.D.", "individual lesson", ["inst-b"], "2026-12-15 13:00", "2026-12-15 15:00",
             notes="At Canyons", location="Offsite"),
        _ski("BI SKI · E.F.", "individual lesson", ["inst-c"], notes="At Deer Valley", location="Offsite"),
        _ski("BI SKI · G.H.", "individual lesson", ["inst-d"]),  # on the mountain
        _ski("BI SKI · J.K.", "individual lesson", [], notes="At Brighton", location="Offsite", status="cancelled"),
        _ski("Team training", "training", ["inst-a"], location="Moab"),  # the team's own, not a lesson
    )
    ctx = SimpleNamespace(snap=SimpleNamespace(events=df))
    x = programs.ski_flex_offsite(ctx, day)
    assert x["sheet"] and x["flex"] == {"flex-1", "flex-2"} and x["on_call"] == {"flex-2"}
    assert programs.flex_text(x) == "2 flex instructors, 1 on call"
    assert programs.offsite_text(x) == "3 offsite lessons: 2 at Canyons, 1 at Deer Valley"
    assert len(x["flex_ids"]) == 2 and sum(len(ids) for ids in x["offsite"].values()) == 3
    # Real plurals, and plain words for none.
    one = {"flex": {"flex-1"}, "on_call": set(), "offsite": {"Canyons": ["x"]}}
    assert programs.flex_text(one) == "1 flex instructor" and programs.offsite_text(one) == "1 offsite lesson at Canyons"
    none = {"flex": set(), "on_call": set(), "offsite": {}}
    assert programs.flex_text(none) == "No flex instructors" and programs.offsite_text(none) == "No offsite lessons"
    # A day the sheet doesn't reach has nothing to say.
    assert not programs.ski_flex_offsite(ctx, date(2026, 12, 16))["sheet"]


@pytest.mark.parametrize("mode, names_on", [("sample", False), ("real", True), ("real", False)])
def test_the_ski_day_names_a_lessons_volunteers_only_where_names_may_show(monkeypatch, mode, names_on):
    """The ski sheet puts a lesson's volunteers on it (staff list role "volunteer"). The Day board names them by
    first name and initial where volunteer names may show (sample data, or real data with the setting on);
    otherwise it counts them: "with 1 volunteer", "with 2 volunteers". Never a full name."""
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", names_on)
    one = _ski("BI SKI · A.B.", "individual lesson", ["inst-a", "vol-w"], event_id="one")
    two = _ski("BI SKI · C.D.", "individual lesson", ["inst-a", "vol-w", "vol-r"], event_id="two")
    team = staff_df(person("inst-a", name="Indy Alder"), person("vol-w", role="volunteer", name="Wren Vale"),
                    person("vol-r", role="volunteer", name="Rue Aster"))
    snap = data.Snapshot(mode, Path("."), events(one, two), team, pd.DataFrame())
    ctx = ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(), date(2026, 12, 15))
    named = ctx.volunteer_names_ok
    assert named is (mode == "sample" or names_on)
    raw = [html.unescape(programs._ski_cell(ctx.by_id[i], ctx, {"vol-w", "vol-r"})) for i in ("one", "two")]
    # A board cell's names keep their first name and initial on one line (ui.keep_together's no-break spaces).
    cells = [c.replace("\xa0", " ") for c in raw]
    assert "Wren Vale" not in " ".join(cells) and "Rue Aster" not in " ".join(cells)
    if named:
        assert "with Wren V." in cells[0] and "with Wren V., Rue A." in cells[1]
        assert "Wren\xa0V." in raw[0] and "Rue\xa0A." in raw[1]
    else:
        assert "with 1 volunteer" in cells[0] and "with 2 volunteers" in cells[1]
        assert "Wren" not in " ".join(cells) and "Rue" not in " ".join(cells)


def test_the_ski_board_has_a_day_tab_and_a_tomorrow_button(monkeypatch):
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "ski", "day": "2026-12-15"})
    assert errors(at) == []
    labels = [t.label for t in at.tabs]
    assert labels[:2] == ["Audit", "Day"] and "Today" not in labels  # a manager's Audit first (tests/test_ski_audit_tab)
    assert "Flex and offsite · Tue Dec 15:" in _texts(at)
    tv = [b for b in at.get("link_button") if b.proto.label == "Open the TV board"]
    assert tv and f"reloads every {ui.plural(C.TV_REFRESH_SECONDS, 'second')}" in tv[0].proto.help
    at.button(key="ski_tomorrow").click().run()
    assert errors(at) == []
    assert _qp(at, "day") == "2026-12-16" and at.session_state["ski_day"] == date(2026, 12, 16)
    assert "Flex and offsite · Wed Dec 16:" in _texts(at)


# ---------------------------------------------------------------------------
# 7. Where each source's data stops
# ---------------------------------------------------------------------------
def test_every_source_says_where_it_stops_in_sample_mode(sample_snapshot):
    snap = sample_snapshot
    times = data.source_times(snap)
    ends = {s.key: s.covers_to for s in times}
    # Every source the copy has says where it stops; only HandsOn Connect, which the sample has no copy of, and the
    # ski check-offs, which are not dated, can't.
    assert {s.key for s in times if s.covers_to is None} == {"handson", "ski_checkoffs"}
    assert all(s.as_of for s in times if s.key != "handson")
    window_end = date.fromisoformat(snap.window[1])
    assert ends["outlook"] == ends["sf:offerings"] == ends["sf:gomeddo_reservations"] == window_end
    assert ends["ski"] == max(skisync.sheet_days(snap.events))
    last_lesson = pd.to_datetime(snap.eq_rows["date"]).max().date()
    # The session sheet has a tab per Monday-to-Sunday week: it covers to its last tab's Sunday.
    assert ends["equestrian"] == last_lesson - timedelta(days=last_lesson.weekday()) + timedelta(days=6)
    assert ends["equestrian"].weekday() == 6
    assert ends["handson"] is None  # HandsOn Connect comes in as a drop in data/raw/manual/: real data only
    assert data.source_ends(snap)["equestrian"] == ends["equestrian"]


def _real_copy(folder: Path) -> data.Snapshot:
    """A real-mode copy, all invented: Outlook and Salesforce read to Jan 10, the ski sheet to Fri Dec 18, the
    session sheet to Sun Dec 20 (its last lesson Sat Dec 19), and a HandsOn Connect export with shifts to Tue Dec 22."""
    drops = folder / "manual"
    drops.mkdir(parents=True)
    export = drops / "handson_shifts.csv"
    export.write_text("Opportunity,Date,Start Time,End Time\n"
                      "Sample Trail Crew,2026-12-18,9:00 AM,12:00 PM\n"
                      "Sample Desk Help,2026-12-22,1:00 PM,4:00 PM\n", encoding="utf-8")
    when = datetime(2026, 12, 15, 5, 0).timestamp()
    os.utime(export, (when, when))
    shifts, messages = manual.load(drops)
    assert messages == [] and set(shifts["calendar"]) == {manual.calendar_name(export)}
    rows = [ev("AR - Sample Group", "2026-12-28 12:45", "2026-12-28 14:00"),
            _ski("BI SKI · A.B.", "individual lesson", ["inst-a"], "2026-12-16 09:00", "2026-12-16 12:00"),
            _ski("BI SKI · C.D.", "individual lesson", ["inst-a"], "2026-12-18 09:00", "2026-12-18 12:00"),
            *shifts.to_dict("records")]
    sheet = pd.DataFrame({"date": ["2026-12-15", "2026-12-19"], "kind": ["private", "private"]})
    return data.Snapshot(
        "real", folder, events(*rows), staff_df(person("inst-a")), pd.DataFrame(),
        refreshed_at="2026-12-15T06:00", window=("2026-11-30", "2027-01-10"),
        salesforce={"offerings": SourceStatus("offerings", "Salesforce offerings", "2026-12-15T06:00", True, 2),
                    "gomeddo_reservations": SourceStatus("gomeddo_reservations", "GoMeddo reservations",
                                                         "2026-12-15T06:00", True, 1)},
        ski_imported_at="2026-12-14T08:00", eq_imported_at="2026-12-14T08:00", eq_rows=sheet)


def test_every_source_says_where_it_stops_in_real_mode(tmp_path):
    snap = _real_copy(tmp_path / "raw")
    times = {s.key: s for s in data.source_times(snap, now=NOW)}
    assert not [k for k, s in times.items() if s.as_of and s.covers_to is None]  # every copy says where it stops
    assert {k: times[k].covers_to for k in ("outlook", "sf:offerings", "sf:gomeddo_reservations", "ski",
                                            "equestrian", "handson")} == {
        "outlook": date(2027, 1, 10), "sf:offerings": date(2027, 1, 10), "sf:gomeddo_reservations": date(2027, 1, 10),
        "ski": date(2026, 12, 18), "equestrian": date(2026, 12, 20), "handson": date(2026, 12, 22)}
    assert times["handson"].as_of == "2026-12-15T05:00" and not times["handson"].stale


def test_a_copy_with_other_events_works_out_its_own_ends(tmp_path):
    # Where each source stops is kept with the snapshot it was worked out for; a copy made with other events
    # (Roundup's own plans laid over the sources make one) works its own out.
    snap = _real_copy(tmp_path / "raw")
    assert data.source_ends(snap)["ski"] == date(2026, 12, 18)
    more = events(_ski("BI SKI · E.F.", "individual lesson", ["inst-a"], "2026-12-20 09:00", "2026-12-20 12:00"))
    later = dataclasses.replace(snap, events=pd.concat([snap.events, more], ignore_index=True))
    assert data.source_ends(later)["ski"] == date(2026, 12, 20)
    assert data.source_ends(snap)["ski"] == date(2026, 12, 18)


def test_one_plain_line_says_where_the_data_stops(tmp_path):
    snap = _real_copy(tmp_path / "raw")
    assert data.where_data_stops(snap, ["equestrian"], date(2026, 12, 19)) == ""
    assert data.where_data_stops(snap, ["equestrian"], date(2026, 12, 20)) == ""  # the last tab's Sunday
    assert data.where_data_stops(snap, ["equestrian"], date(2026, 12, 27)) == \
        "The session sheet ends Sun Dec 20; later weeks aren't on it yet."
    # Several stop before the end of the answer: the first to stop is the one named.
    assert data.where_data_stops(snap, ["outlook", "equestrian", "ski"], date(2027, 2, 1)) == \
        "The ski sheet ends Fri Dec 18; later days aren't on it yet."
    assert data.where_data_stops(snap, ["handson"], date(2026, 12, 31)) == \
        "The HandsOn Connect export ends Tue Dec 22; later shifts aren't in it yet."
    assert data.where_data_stops(snap, ["outlook"], date(2027, 1, 31)) == \
        "Roundup's copy of the Outlook calendars ends Sun Jan 10; later days aren't in it yet."
    assert data.where_data_stops(snap, ["not-a-source"], date(2030, 1, 1)) == ""


def test_an_old_handson_drop_is_never_out_of_date(tmp_path):
    # HandsOn Connect comes in when someone drops an export, not with /refresh-data: like the district's term,
    # its age says nothing, so an export five days old never puts "Some data may be out of date" on every page.
    snap = _real_copy(tmp_path / "raw")
    when = (NOW - timedelta(days=5)).timestamp()
    for export in (tmp_path / "raw" / "manual").glob("*.csv"):
        os.utime(export, (when, when))
    times = {s.key: s for s in data.source_times(snap, now=NOW)}
    assert times["handson"].as_of and not times["handson"].stale
    assert times["handson"].covers_to == date(2026, 12, 22)  # where it stops still shows
    assert not [s.key for s in times.values() if s.stale]


def test_a_stale_source_is_flagged_in_sample_mode_too(tmp_path):
    # Sample data goes by Utah's clock, as real data does (the sample is as of midnight each day): a source is out of
    # date when it is older than STALE_AFTER_HOURS, never measured against the rest of the copy.
    snap = data.Snapshot("sample", tmp_path, events(), staff_df(), pd.DataFrame(), refreshed_at="2026-12-07T07:00",
                         salesforce={"offerings": SourceStatus("offerings", "Salesforce offerings",
                                                               "2026-12-03T07:00", True, 5)},
                         ski_imported_at="2026-12-06T23:00")
    times = {s.key: s for s in data.source_times(snap, now=datetime(2026, 12, 7, 9, 0))}
    assert times["sf:offerings"].stale  # four days old
    assert not times["outlook"].stale and not times["ski"].stale  # two and ten hours: fresh
    years = {s.key: s for s in data.source_times(snap, now=datetime(2030, 1, 1))}
    assert years["outlook"].stale and years["ski"].stale and years["sf:offerings"].stale


def test_a_ski_day_past_the_sheet_says_the_sheet_isnt_out_yet(monkeypatch):
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "ski", "day": "2026-12-21"})
    assert errors(at) == []
    text = _texts(at)
    assert "The ski sheet ends Sun Dec 20; later days aren't on it yet." in text  # its two template weeks
    assert "No sheet yet for this day" in text


def test_a_ski_day_past_roundups_salesforce_copy_says_it_isnt_in_it_yet(monkeypatch):
    # Past where Roundup's copy of Salesforce stops, an empty day is "not in Roundup yet", never "nothing booked".
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "ski", "day": "2027-01-06"})
    assert errors(at) == []
    text = _texts(at)
    assert "Roundup's copy of Salesforce offerings ends Mon Jan 4; this day isn't in it yet." in text
    assert "nothing booked in Salesforce" not in text


def test_the_tv_board_button_opens_the_live_board():
    # The board as the screen upstairs shows it, today: never a day picked here (the board never takes `?day=`).
    [call] = [c for c in ast.walk(ast.parse(SOURCE)) if isinstance(c, ast.Call)
              and getattr(c.func, "attr", None) == "link_button" and getattr(c.args[0], "value", "") == "Open the TV board"]
    assert getattr(call.args[1], "value", None) == "./?board=ski-tv"


def test_an_equestrian_day_past_the_sheet_says_the_sheet_isnt_out_yet(monkeypatch):
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "equestrian", "day": "2026-12-23"})
    assert errors(at) == []
    text = _texts(at)
    assert "The session sheet ends Sun Dec 20; later weeks aren't on it yet." in text
    assert "No sheet yet for this day." in text and "Nothing on the session sheet for" not in text


# ---------------------------------------------------------------------------
# A program with nothing on it says why: out of season, or nothing booked (CALENDARS' optional "seasons")
# ---------------------------------------------------------------------------
WINTER_DAY, SUMMER_DAY = date(2026, 12, 15), date(2026, 7, 14)
MOAB_LINE = ("Moab Rafting runs in spring, summer and fall (Apr\u00a016 to Nov\u00a024): nothing is booked in "
             "winter.")


def test_moab_rafting_runs_spring_to_fall_and_no_other_calendar_has_seasons():
    assert C.CALENDARS["moab"]["seasons"] == ("Spring", "Summer", "Fall")
    assert [k for k, c in C.CALENDARS.items() if c.get("seasons")] == ["moab"]


def _picker_said(key: str, day: date) -> str:
    """The Program picker's choice for `key` in the week of `day` with nothing booked that week (programs._picker_words
    through _program_choice). The side list that said it before is gone (cp3a #55: it was drawn nowhere)."""
    snap = data.Snapshot("sample", Path("."), events(), staff_df(), pd.DataFrame())
    ctx = ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(), day)
    return programs._program_choice(key, programs._picker_words(ctx, day - timedelta(days=day.weekday()), [key]))


def test_an_empty_program_out_of_season_says_so_on_a_winter_day():
    assert _picker_said("moab", WINTER_DAY) == "Moab Rafting · out of season"
    assert programs._program_choice("moab", {}) == "Moab Rafting"  # nothing to say: its name


def test_an_empty_program_in_season_says_nothing_booked():
    assert _picker_said("moab", SUMMER_DAY) == "Moab Rafting · nothing this week"
    assert _picker_said("rec", WINTER_DAY) == f"{C.CALENDARS['rec']['label']} · nothing this week"
    assert not any(" · empty" in _picker_said(k, d) for k in C.CALENDARS for d in (WINTER_DAY, SUMMER_DAY))


def test_a_calendar_with_no_seasons_is_never_out_of_season():
    # One day in each season, the turn of the year and both ends of Winter included.
    days = [date(2026, m, d) for m, d in ((1, 1), (4, 15), (4, 16), (5, 31), (6, 1), (8, 31), (9, 1), (11, 24),
                                          (11, 25), (12, 31))]
    for key, cal in C.CALENDARS.items():
        if cal.get("seasons"):
            continue
        assert not programs._out_of_season(key, days), key
        assert not any("out of season" in _picker_said(key, d) for d in days), key
    assert not programs._out_of_season("no-such-calendar", days)


def test_moabs_empty_week_out_of_season_says_when_it_runs():
    assert programs._season_line("moab", WINTER_DAY) == MOAB_LINE
    # Built from config.SEASONS, never from literals: move Spring's start and the line follows.
    moved = [("Spring", (4, 1), (5, 31)) if s[0] == "Spring" else s for s in C.SEASONS]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(C, "SEASONS", moved)
        assert "(Apr\u00a01 to Nov\u00a024)" in programs._season_line("moab", SUMMER_DAY)
        assert programs._season_line("moab", SUMMER_DAY).endswith("nothing is booked in summer.")


def test_a_seasonal_program_round_the_turn_of_the_year_gives_one_span(monkeypatch):
    monkeypatch.setitem(C.CALENDARS, "moab", {**C.CALENDARS["moab"], "seasons": ("Fall", "Winter")})
    assert programs._season_line("moab", SUMMER_DAY) == \
        "Moab Rafting runs in fall and winter (Sep\u00a01 to Apr\u00a015): nothing is booked in summer."
    monkeypatch.setitem(C.CALENDARS, "moab", {**C.CALENDARS["moab"], "seasons": ("Spring", "Fall")})
    assert programs._season_line("moab", SUMMER_DAY) == \
        "Moab Rafting runs in spring and fall: nothing is booked in summer."  # not one run: no dates


def test_moab_rafting_in_winter_says_out_of_season_on_the_page(monkeypatch):
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "moab", "day": WINTER_DAY.isoformat()})
    assert errors(at) == []
    assert MOAB_LINE in [i.value for i in at.info]
    assert "Nothing on Moab Rafting this week." not in _texts(at)
    options = at.selectbox(key="prog_pick").options
    assert "Moab Rafting · out of season" in options
    # A program in season with nothing that week still says so in the picker's own words.
    assert not [o for o in options if o.endswith("out of season") and not o.startswith("Moab Rafting")]


def test_an_in_season_empty_week_keeps_its_line(monkeypatch):
    monkeypatch.setitem(C.CALENDARS, "moab", {k: v for k, v in C.CALENDARS["moab"].items() if k != "seasons"})
    at = run_page(monkeypatch, "programs", "Leadership", {"cal": "moab", "day": WINTER_DAY.isoformat()})
    assert errors(at) == []
    assert "Nothing on Moab Rafting this week." in [i.value for i in at.info]
    assert "Moab Rafting · nothing this week" in at.selectbox(key="prog_pick").options
