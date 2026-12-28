"""Home's numbers and words agree with the lists they open (views/home.py): the day's tiles, To do, and a
staff member's or volunteer's own day.

Invented people and bookings only. The pages run in sample mode with data/raw/ pointed at an empty folder, and
the clock is pinned, so nothing depends on the real time of day. Sample groups and people are never named here
(their invented names may change): the sample is searched for what a test needs."""
from __future__ import annotations

import html
import json
import re
from dataclasses import replace
from datetime import date, timedelta

import pandas as pd
import pytest

from roundup import avail, data, needs, planning, rules, store, todo, ui, words
from roundup import config as C
from roundup.store import Store
from roundup.views import home
from roundup.views.my_schedule import given_up

from .conftest import ev, events, person, staff_df
from .test_pages import errors, open_as
from .test_todo import LEAD, NOW, PM, STAFF, TODAY, VOL, _store, ask_for_january, context, fresh

VT, LODGE, GROUPS = "Volunteer team", "Lodge & operations", "Group reservations"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)   # never the real time of day


def tiles(ctx: ui.Context, day: date) -> list[dict]:
    """The day's tiles as Home works them out: the role's bookings on the day, each ski lesson once,
    cancelled ones left out."""
    day_live = rules.active(ctx.fold_ski(ui.on_day(ctx.events, day)))
    return home.day_tiles(ctx, day_live, pd.DataFrame(columns=rules.VIOLATION_COLUMNS),
                          needs.open_needs(day_live, day, day), day)


def tile(found: list[dict], icon: str) -> dict:
    [hit] = [t for t in found if t["icon"] == icon]
    return hit


# ---------------------------------------------------------------------------
# The tiles (pure)
# ---------------------------------------------------------------------------
def test_the_approvals_tile_is_the_number_to_do_and_the_menu_show():
    """One count for what waits for a program manager's yes: avail.to_approve(avail.waiting_for(ctx)), which
    app.py also puts in the menu's "Team availability (N)"."""
    db = fresh()
    db.submit_availability(STAFF, "pat-ember", "pat-ember", spans=[(0, "08:00", "16:00")], off_days=[],
                           effective_from=date(2027, 1, 4), effective_to=date(2027, 1, 31),
                           request_id=ask_for_january(db))
    ctx = context(db, PM, programs=["Recreation"])
    found = avail.waiting_for(ctx)
    approve = next(t for t in todo.items(ctx, now=NOW) if t.key == "approve")
    shown = tile(tiles(ctx, TODAY), "approve")
    assert avail.to_approve(found) == approve.count == shown["n"] == 1
    # A number and a few words on the tile; its help says in full what it counts, in To do's words.
    assert shown["label"] == "to approve" and shown["help"] == f"{avail.label(found)}."
    assert avail.label(found) == "1 availability answer to approve"


def test_red_is_a_lesson_with_no_instructor_and_a_duty_with_nobody_needs_people():
    """The red tile counted a draft duty with nobody on it as a lesson with no instructor. Red is for what an
    instructor teaches; the duty needs someone, so it is with what needs people (orange), as To do says."""
    db = fresh()
    day = date(2026, 12, 17)
    db.add("duties", PM, "Added Barn chores", title="Barn chores", kind="barn", department="Recreation",
           day=day.isoformat(), start_time="08:00", end_time="09:00")  # a draft, with nobody on it
    evs = events(ev("AR - Open Group", start=f"{day} 09:00", end=f"{day} 11:00", notes="NOT STAFFED", event_id="open"),
                 ev("AR - Pat Group", start=f"{day} 12:00", end=f"{day} 13:00", staff=["pat-ember"], event_id="pat"))
    ctx = context(db, PM, programs=["Recreation"], evs=evs)
    [duty] = [e for e in ctx.snap.events["event_id"] if e.startswith("duty-")]
    found = tiles(ctx, day)
    red, orange = tile(found, "needs"), tile(found, "volunteer")
    assert (red["n"], red["label"], red["ids"]) == (1, "no instructor", ["open"])
    assert (orange["n"], orange["label"], orange["ids"]) == (1, "needs people", [duty])
    # To do: the group needs an instructor, the duty someone on it.
    found = {t.key: t for t in todo.items(ctx, now=NOW)}
    assert found["noinst-programs"].event_ids == ("open",)
    assert found["noinst-duties or shifts"].event_ids == (duty,)


def _operations_day() -> pd.DataFrame:
    """One of each today: a lodge room, a vehicle, a room, a group; and a booking on hold next week."""
    day = TODAY.isoformat()
    return events(
        ev("Lodge Room 101 - Sample Stay", start=f"{day} 15:00", end="2026-12-17 11:00", event_type="lodge stay",
           source="lodge", department="Lodge", rooms=["Lodge Room 101"], event_id="stay"),
        ev("V1 - Sample Trip", start=f"{day} 09:00", end=f"{day} 12:00", event_type="vehicle", vehicles=["V1"],
           event_id="van"),
        ev("MPR1 - Sample Meeting", start=f"{day} 13:00", end=f"{day} 14:00", event_type="room booking",
           rooms=["MPR1"], event_id="room"),
        ev("FTB - Sample Troop", start=f"{day} 10:00", end=f"{day} 14:00", department="Groups & Military",
           event_id="group"),
        ev("FTB - Sample Club", start="2026-12-22 10:00", end="2026-12-22 14:00", department="Groups & Military",
           status="hold", event_id="held"),
    )


def test_lodge_and_group_tiles_say_one_in_the_singular_and_count_what_to_do_counts():
    db = fresh()
    lodge = tiles(context(db, LODGE, evs=_operations_day()), TODAY)
    assert [(t["n"], t["label"]) for t in lodge[:3]] == [(1, "lodge stay"), (1, "vehicle trip"),
                                                         (1, "room booking")]
    groups_ctx = context(db, GROUPS, evs=_operations_day())
    groups = tiles(groups_ctx, TODAY)
    # Groups, then what's on hold or requested over the two weeks To do follows up on, then lodge stays (not the
    # same groups counted again as "programs, groups & lessons").
    assert [(t["n"], t["label"]) for t in groups[:3]] == [(1, "group"), (1, "to follow up"), (1, "lodge stay")]
    assert groups[1]["ids"] == ["held"] and f"on hold or requested from this day through the next {todo.HOLD_DAYS}" \
        in groups[1]["help"]
    [hold] = [t for t in todo.items(groups_ctx, now=NOW) if t.key == "holds"]
    assert hold.count == groups[1]["n"] and hold.event_ids == ("held",)
    # One booking: its day once (in when), its title as the detail, its program in words.
    assert (hold.title, hold.when, hold.detail) == ("Follow up on 1 booking on hold or requested", "Tue Dec 22",
                                                    "Fat Tire Biking · Sample Club")


# ---------------------------------------------------------------------------
# Every count on Home opens as many as it counts (invented day)
# ---------------------------------------------------------------------------
def _crew() -> pd.DataFrame:
    """Two Recreation instructors, an Equestrian one and two volunteers (invented)."""
    return staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"),
                    person("ivy-reed", name="Ivy Reed", department="Equestrian"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False),
                    person("fern-dale", role="volunteer", name="Fern Dale", hourly=False))


def _busy_day() -> pd.DataFrame:
    """One of everything Home counts, today."""
    d = TODAY.isoformat()
    return events(
        ev("AR - Pat Group", start=f"{d} 08:00", end=f"{d} 09:00", staff=["pat-ember"], event_id="ready"),
        ev("AR - Open Group", start=f"{d} 12:00", end=f"{d} 13:00", notes="NOT STAFFED", event_id="open"),
        # Sky's group, on a day Sky is off: no instructor, because of time off.
        ev("AR - Sky Group", start=f"{d} 13:00", end=f"{d} 14:00", staff=["sky-larch"], event_id="away"),
        ev("Time off", start=f"{d} 12:30", end=f"{d} 15:00", event_type="time off", staff=["sky-larch"],
           event_id="off"),
        # Two volunteers on one group: one booking with volunteers on it.
        ev("AR - Helper Group", start=f"{d} 10:00", end=f"{d} 11:30", staff=["pat-ember", "wren-vale", "fern-dale"],
           event_id="helped"),
        ev("AR - Short Group", start=f"{d} 14:00", end=f"{d} 15:00", staff=["pat-ember"],
           notes="Interns/Volunteer: 2 needed", event_id="short"),
        # A volunteer on a group that asks for one more: still a spot to fill.
        ev("AR - Half Group", start=f"{d} 15:15", end=f"{d} 16:00", staff=["pat-ember", "wren-vale"],
           notes="Interns/Volunteer: 1 needed", event_id="half"),
        # Staffing unknown: a class nobody is listed on. Not a lesson: an all-day container, a group estimate and a
        # Salesforce class nobody has booked.
        ev("Sample Walk-in Class", start=f"{d} 16:00", end=f"{d} 17:00", event_id="unknown"),
        ev("AR - Sample Week", start=f"{d} 00:00", end="2026-12-17 00:00", all_day=True, event_id="container"),
        ev("FTB - Sample Estimate", start=f"{d} 10:00", end=f"{d} 12:00", status="estimate", source="metabase",
           department="Groups & Military", event_id="estimate"),
        ev("Sample Unsold Class", start=f"{d} 18:00", end=f"{d} 19:00", source="portal", event_type="offering",
           booked=0, capacity=8, event_id="unsold"),
        # A stay in two lodge rooms, a trip in two vans and a meeting in two rooms: one booking each.
        ev("Lodge Room 101 - Sample Stay", start=f"{d} 15:00", end="2026-12-17 11:00", event_type="lodge stay",
           source="lodge", department="Lodge", rooms=["Lodge Room 101", "Lodge Room 102"], event_id="stay"),
        ev("V1 - Sample Trip", start=f"{d} 09:00", end=f"{d} 12:00", event_type="vehicle", vehicles=["V1", "V2"],
           event_id="vans"),
        ev("MPR1 - Sample Meeting", start=f"{d} 13:00", end=f"{d} 14:00", event_type="room booking",
           rooms=["MPR1", "MPR2"], event_id="rooms"),
        ev("FTB - Sample Troop", start=f"{d} 10:00", end=f"{d} 14:00", department="Groups & Military",
           event_id="group"),
        ev("FTB - Sample Club", start="2026-12-22 10:00", end="2026-12-22 14:00", department="Groups & Military",
           status="hold", event_id="held"),
    )


def _one_conflict(day: date = TODAY) -> pd.DataFrame:
    """One conflict between two bookings (two event ids, one conflict)."""
    return rules.violations_frame([rules.Violation("room_double_booked", "Room double-booked", day, ("open", "away"),
                                                   "MPR2", "Two bookings at once.")])


def _ctx(role: str, db: Store | None = None) -> ui.Context:
    programs = ["Recreation"] if role == PM else []
    return context(fresh() if db is None else db, role, programs=programs, evs=_busy_day(), staff=_crew(),
                   violations=_one_conflict())


def _day_tiles(ctx: ui.Context, day: date = TODAY) -> list[dict]:
    """The day's tiles as Home works them out (render): the role's bookings, each once, its open conflicts."""
    day_live = rules.active(ctx.fold_ski(ui.on_day(ctx.events, day)))
    conf = home.home_conflicts(ctx, False)
    conf = conf[conf["date"] == day] if not conf.empty else conf
    found = needs.open_needs(day_live, day, day, needs_for=ctx.needs_of)
    return home.day_tiles(ctx, day_live, conf, found, day, ctx.events)


def _opened(ctx: ui.Context, t: dict) -> int:
    """How many a tile opens: Team availability's approvals, its conflicts' pop-up, or its bookings in Details."""
    if t["icon"] == "approve":
        return avail.to_approve(avail.waiting_for(ctx))
    if t.get("keys") is not None:
        assert len(set(t["keys"])) == len(t["keys"])
        return len(home.conflicts_opened(ctx, home.home_conflicts(ctx, False), t["keys"]))
    assert len(set(t["ids"])) == len(t["ids"])
    return len(t["ids"])


@pytest.mark.parametrize("role", [PM, LEAD, VT, LODGE, GROUPS])
def test_every_tile_opens_as_many_as_it_counts(role):
    """Lodge counted rooms and vehicles and opened bookings; the volunteer team counted people and opened bookings;
    the conflicts tile counted conflicts and opened every booking in them. Each number is now what it opens."""
    ctx = _ctx(role)
    found = _day_tiles(ctx)
    assert found and all(t["n"] == _opened(ctx, t) for t in found), [(t["label"], t["n"], _opened(ctx, t))
                                                                       for t in found]
    said = [(t["n"], t["label"]) for t in found]
    if role in (PM, LEAD):
        # Leadership's staffing unknown has the Groups & Military troop too (nobody listed on it).
        assert said == [(2, "no instructor"), (2, "need people"), (1, "conflict"),
                        (1 if role == PM else 2, "staff unknown"), (0, "to approve")]
    elif role == VT:
        # Filled and to fill: one with its volunteers, one still short of one (a volunteer on it already).
        assert said == [(1, "filled"), (1, "to fill"), (2, "bookings"), (0, "conflicts")]
        assert (tile(found, "people")["ids"], tile(found, "volunteer")["ids"]) == (["helped"], ["half"])
    elif role == LODGE:
        assert said == [(1, "lodge stay"), (1, "vehicle trip"), (1, "room booking"), (0, "conflicts")]  # not theirs
    else:
        assert said[2] == (1, "lodge stay")


def test_staffing_unknown_is_a_lesson_nobody_is_listed_on():
    """Its own tile (a "?" as on its card), counting lessons as the program lines do: never an all-day container, a
    group estimate or a Salesforce class nobody has booked. Its words fit the narrowest tile."""
    unknown = tile(_day_tiles(_ctx(LEAD)), "unknown")
    assert (unknown["n"], unknown["label"], set(unknown["ids"])) == (2, "staff unknown", {"unknown", "group"})
    assert len(unknown["label"]) <= home.TILE_WORDS_MAX and unknown["help"].startswith("Staffing unknown: ")
    assert tile(_day_tiles(_ctx(PM)), "unknown")["ids"] == ["unknown"]  # My programs: Recreation's


def test_on_time_off_is_a_line_under_the_red_tile_never_a_tile():
    found = _day_tiles(_ctx(PM))
    red = tile(found, "needs")
    assert (red["n"], red["ids"], red["away"]) == (2, ["open", "away"], 1)
    assert red["help"].endswith(" 1 of them has its instructor on time off.")
    assert not [t for t in found if "time off" in t["label"]]
    # The line under it: a rule for the red tile's place in the row (its words stay a number and two words).
    at = found.index(red)
    assert home._away_css(found) == (f'.st-key-rb_kpis .st-key-rb_kpi_{at} button p::after {{ content:"1 on time off"; '
                                     "display:block; margin-top:.15rem; font-weight:600; }")
    assert home._away_css([{**red, "away": 0}]) == ""


def _buttons(markup: str) -> list[dict]:
    """Each count's button in Home's HTML: what it opens (data-rb-open) and its words."""
    found = re.findall(r'<button[^>]*?data-rb-open="([^"]*)"[^>]*>(.*?)</button>', markup)
    return [{**json.loads(html.unescape(attr)), "text": re.sub(r"<[^>]+>", "", html.unescape(inner)).replace(ui.NBSP, " ")}
            for attr, inner in found]


def _number(text: str) -> int:
    return int(re.search(r"\d+", text).group())


def test_each_count_in_a_program_line_opens_as_many_as_it_says():
    ctx = _ctx(LEAD)
    open_conf = home.home_conflicts(ctx, False)
    sets: dict = {}
    markup = home.lines_html(todo.program_lines(ctx, TODAY, open_conf), TODAY, "today", sets)
    [rec] = [li for li in re.findall(r"<li>(.*?)</li>", markup) if "Recreation today:" in li]
    assert [b["text"] for b in _buttons(rec)] == ["7 lessons", "✕ 2 need an instructor", "! 2 need people",
                                                  "✓ 2 ready", "? 1 staffing unknown", "⚠︎ 1 conflict"]
    found = _buttons(markup)
    assert len(found) == 8  # and Groups & Military's "1 lesson · ? 1 staffing unknown"
    for b in found:
        if b["ids"][0].startswith(home.CONF_MARK):  # a conflicts count: its conflicts, by a token
            keys = sets[b["ids"][0].removeprefix(home.CONF_MARK)]["keys"]
            assert len(home.conflicts_opened(ctx, open_conf, keys)) == _number(b["text"])
        else:
            assert len(set(b["ids"])) == len(b["ids"]) == _number(b["text"]), b
    # Who is on time off is counted in people: words, under the counts that open their lessons.
    assert "1 instructor on time off" in re.sub(r"<[^>]+>", "", markup).replace(ui.NBSP, " ")
    # No rule's key (it names bookings and people) is ever written into the page.
    assert not any(k in markup for k in open_conf["key"])


def test_the_next_day_counts_by_todays_definitions_and_opens_the_same():
    """The Tomorrow tab said "N bookings · N with no instructor" by its own definitions. It now counts what today's
    tiles count (the approvals tile counts what waits now, not a day's), each opening what its tile opens."""
    ctx = _ctx(PM)
    open_conf = home.home_conflicts(ctx, False)
    nxt = home.next_day_tiles(ctx, ctx.events, TODAY, open_conf)  # the busy day, as some day's next day
    assert nxt == [t for t in _day_tiles(ctx) if t["icon"] != "approve"]
    sets: dict = {}
    markup = home.counts_html(nxt, TODAY, sets)
    opened = _buttons(markup)
    assert len(opened) == len(nxt)
    for t, b in zip(nxt, opened):
        if t.get("keys"):
            assert sets[b["ids"][0].removeprefix(home.CONF_MARK)]["keys"] == t["keys"]
        else:
            assert b["ids"] == t["ids"]
        assert _number(b["text"]) == t["n"]
    assert "2 no instructor, 1 on time off" in re.sub(r"<[^>]+>", "", markup).replace(ui.NBSP, " ")


def test_the_time_blocks_grid_takes_each_cells_status_from_the_session():
    """Each cell is colored and marked by its booking's status as every card shows it (ctx.status), says what it
    needs in words with the thick edge, and a conflict says so with a dashed outline."""
    from roundup import overlay
    ctx = _ctx(LEAD)
    day_live = ctx.fold_ski(ui.on_day(ctx.events, TODAY))
    o = overlay.build(day_live, TODAY, ctx.conflict_ids)
    cells = {it.ids[0]: home.overlay_cell(ctx, it, cal, "Morning") for cal, row in o["rows"]
             for items in row.values() for it in items}
    words = {i: re.sub(r"<[^>]+>", " ", c).replace(ui.NBSP, " ") for i, c in cells.items()}
    assert "rb-st-no_instructor" in cells["away"] and "rb-needs" in cells["away"] and "rb-conflict" in cells["away"]
    assert "✕ Archery · Sky Group" in words["away"] and "⚠︎ Conflict · 1 staff · needs an instructor" in words["away"]
    assert "rb-st-needs" in cells["short"] and "! Archery · Short Group" in words["short"]
    assert "1 staff · needs 2 volunteers" in words["short"]
    assert "rb-st-ready" in cells["ready"] and "rb-needs" not in cells["ready"] and "needs" not in words["ready"]
    assert not any("Conflict: " in c for c in cells.values())


def test_the_whole_center_counts_everyones_time_off_on_duty():
    """On duty counted My programs' people even with "Whole center" on."""
    db = fresh()
    db.add("availability_exceptions", PM, "Time off", check=False, staff_id="ivy-reed", day=TODAY, kind="off",
           status="approved")
    ctx = _ctx(PM, db)
    assert home.duty_off(ctx, TODAY) == {"sky-larch"}  # Recreation's: the time-off entry on its calendar
    assert home.duty_off(ctx, TODAY, ctx.snap.events, whole=True) == {"sky-larch", "ivy-reed"}


# ---------------------------------------------------------------------------
# The counts on the page (the sample)
# ---------------------------------------------------------------------------
def _opens_its_conflicts(at, button, n: int, program: str) -> None:
    """Clicking a count of `n` conflicts opens Home's Conflicts pop-up on exactly those, each drawn as the Conflicts
    page draws it (conflicts.hit_pane: one pane for a conflict from every entry point), never every booking in them in
    one Details list; Details takes its place; no rule's key is ever written into the page."""
    button.click().run()
    assert errors(at) == []
    opened = at.session_state[home.CONFLICTS]
    assert opened["day"] == TODAY.isoformat() and len(opened["keys"]) == n and opened["program"] == program
    assert "_rb_dialog" not in at.session_state or not at.session_state["_rb_dialog"]
    shown = " ".join(str(m.value) for m in at.markdown)
    assert not any(k in shown for k in opened["keys"])
    # A pane per conflict, each tagged with its hit's one-way key (ui.wkey), never the rule key itself.
    assert set(re.findall(r"data-hit='([0-9a-f]{12})'", shown)) == {ui.wkey(k) for k in opened["keys"]}
    # Its rule's words name the bookings as Details does: never a title Roundup says in words ("SS - ...", "V12- ...").
    whys = " ".join(html.unescape(w).replace(ui.NBSP, " ")
                    for w in re.findall(r"<p class='rb-cp-why'>(.*?)</p>", shown, flags=re.S))
    snap = data.load_snapshot("sample")
    raw = {str(e["title"]) for e in snap.events.to_dict("records") if words.title(e) != str(e["title"])}
    assert whys and not [t for t in raw if f"“{t}”" in whys]
    at.session_state["_rb_dialog"] = {"ids": [], "page": home.PAGE, "heading": ""}  # Details takes the pop-up's place
    at.run()
    assert errors(at) == [] and home.CONFLICTS not in at.session_state
    at.session_state["_rb_dialog"] = None
    at.run()


def test_a_count_of_conflicts_opens_them_in_a_pop_up(monkeypatch):
    """The center board's ⚠︎ count for a program (Whole center's scoreboard), and the conflicts chip above a
    program's own board (which can't be filtered), open their conflicts in Home's Conflicts pop-up."""
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert at.session_state["home_program"] == "Whole center"
    counts = [b for b in at.button if re.fullmatch(r"home-sb-[a-z0-9-]+-conflicts", str(b.key or ""))]
    if not counts:
        pytest.skip("No conflict in the sample on this day")
    first = counts[0]
    n = int(re.search(r"(\d+)", first.label).group(1))
    slug = first.key.removeprefix("home-sb-").removesuffix("-conflicts")
    [program] = [p for p in C.DEPARTMENTS if re.sub(r"[^a-z0-9]+", "-", p.lower()).strip("-") == slug]
    _opens_its_conflicts(at, first, n, program)
    # A program whose own board can't be filtered: its chips are buttons, and the conflicts one opens them.
    for program in ("Equestrian", "Ski & Snowboard"):
        at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=[program])
        assert errors(at) == []
        chip = next((b for b in at.button if b.key == "home_chips_open_conflicts"), None)
        if chip is None:
            continue
        _opens_its_conflicts(at, chip, int(re.search(r"(\d+)", chip.label).group(1)), program)


@pytest.mark.parametrize("role", [PM, LEAD, LODGE])
def test_on_duty_leads_to_whos_free_and_someone_called_out(monkeypatch, role):
    """For the roles that assign, the two ways to cover a gap, on the day on screen."""
    at = open_as(monkeypatch, "home", role, {"day": TODAY.isoformat()})
    assert errors(at) == []
    links = {str(p.proto.label): str(p.proto.query_string) for p in at.main.get("page_link")}
    if role == LODGE:
        assert "Who's free" not in links and "Someone called out" not in links
    else:
        assert links["Who's free"] == f"tab=free&day={TODAY.isoformat()}"
        assert links["Someone called out"] == f"day={TODAY.isoformat()}"


def _rail_columns(at) -> list:
    return [c for c in at.columns if any("rb-rail-head" in str(m.value) for m in c.markdown)]


def test_leadership_and_a_program_manager_keep_the_rail_beside_the_day(monkeypatch):
    """Leadership's center board puts the day by program beside its rail: Only Leadership decides, To approve,
    Changed since you looked, On duty. A program manager's day keeps its rail (Fix first first) beside it too, the
    narrower column."""
    def heads(col) -> str:
        return " ".join(str(m.value) for m in col.markdown if "rb-rail-head" in str(m.value))

    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    [rail] = _rail_columns(at)
    said = heads(rail)
    order = [said.index(w) for w in ("Only Leadership decides", "To approve", "On duty")]
    assert order == sorted(order) and rail.weight < 0.5
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()}, view_depts=["Recreation"])
    assert errors(at) == []
    [rail] = _rail_columns(at)
    said = heads(rail)
    order = [said.index(w) for w in ("Fix first", "To approve", "On duty")]
    assert order == sorted(order) and rail.weight < 0.5


def _all_blocks(node) -> list:
    out = []
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        if hasattr(child, "children"):
            out += [child, *_all_blocks(child)]
    return out


# ---------------------------------------------------------------------------
# A volunteer's and a staff member's own Home (the pages)
# ---------------------------------------------------------------------------
def _merged(db: Store, snap: data.Snapshot) -> tuple[data.Snapshot, planning.Plans]:
    """The sample with the store's published plans in it, as a staff member or volunteer sees it."""
    plans = planning.Plans.from_store(db).published_only()
    return replace(snap, events=planning.merge(snap.events, plans, snap.staff)), plans


def _person(snap: data.Snapshot, plans: planning.Plans, role: str, staff_id: str) -> ui.Context:
    names = dict(zip(snap.staff["staff_id"], snap.staff["name"]))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=ui.View(role=role, staff_id=staff_id, staff_name=names.get(staff_id, "")),
                      default_day=TODAY, store=None, plans=plans)


def _free_volunteer(sample: data.Snapshot) -> str | None:
    """A sample volunteer with nothing to do and nothing booked from today through the next 7 days."""
    snap, plans = _merged(Store.open("sample"), sample)
    last = TODAY + timedelta(days=7)
    week = rules.active(ui.in_range(snap.events, TODAY, last))
    for sid in snap.staff.loc[snap.staff["role"] == "volunteer"].sort_values("name")["staff_id"]:
        ctx = _person(snap, plans, VOL, sid)
        if not planning.on_mask(week, sid).any() and given_up(ctx, sid, TODAY, last).empty \
                and not todo.items(ctx, now=NOW):
            return sid
    return None


def _words(at) -> str:
    return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [b.label for b in at.button])


def _h2s(at) -> list[str]:
    return [h for m in at.markdown for h in re.findall(r"<h2[^>]*>(.*?)</h2>", m.value)]


def test_a_volunteer_sees_one_empty_state_then_the_spot_they_picked_up(monkeypatch, sample_snapshot):
    """With nothing to do and nothing booked: one empty state with the next step, not three in a row. After
    picking up a spot, Home never says there's nothing on their schedule, and the spot is under Coming up as a
    button that opens its details."""
    sid = _free_volunteer(sample_snapshot)
    if sid is None:
        pytest.skip("No sample volunteer is free this week")
    at = open_as(monkeypatch, "home", VOL, view_volunteer=sid)
    assert errors(at) == []
    shown = _words(at)
    assert "Nothing booked" in shown and "Nothing on your schedule" not in shown
    assert "Tell us when you're free" in [p.proto.label for p in at.get("page_link")]
    assert "Coming up" not in _h2s(at)
    # A spot short of volunteers in the next 7 days, offered to them by the volunteer team, and picked up.
    db = _store(at)
    snap, _ = _merged(db, sample_snapshot)
    spots = needs.open_needs(snap.events, TODAY + timedelta(days=1), TODAY + timedelta(days=7))
    spots = spots[spots["kind"] == "volunteers"]
    if spots.empty:
        pytest.skip("No volunteer spot open in the sample this week")
    eid = str(spots.iloc[0]["event_id"])
    db.offer_shift(VT, eid, "volunteers", [sid])
    offer = db.rows("shift_offers").iloc[-1]
    assert db.take_offer(VOL, sid, int(offer["id"])) == store.TAKE_OK
    at.run()
    assert errors(at) == []
    shown = _words(at)
    assert "Nothing booked through" not in shown and "Nothing booked yet" not in shown and "Nothing else" not in shown
    assert "in the dates loaded" not in shown
    assert "Your shifts" in _h2s(at)
    start = pd.Timestamp(snap.events.set_index("event_id").loc[eid, "start"])
    [card] = [b for b in at.button if str(b.key or "").startswith("evb-")]
    assert card.label.replace(ui.NBSP, " ").startswith(f"**{start:%a %b} {start.day} · ")  # Coming up: its day first
    card.click().run()
    assert errors(at) == []
    assert at.session_state["_rb_dialog"]["ids"] == [eid]


def test_the_rail_leaves_out_the_day_already_on_screen():
    day = date(2026, 12, 16)
    hit = ("Van 12 is booked for “A” (Wed Dec 16, 8:00 AM–3:00 PM) and “B” (Thu Dec 17, 9:00 AM–10:15 AM). "
           "Room 3 is booked for “C” (Wed Dec 16). 3 programs in the Afternoon block on Wed Dec 16; the limit is 2.")
    assert home.on_day(hit, day) == ("Van 12 is booked for “A” (8:00 AM–3:00 PM) and “B” (Thu Dec 17, 9:00 AM–10:15 "
                                     "AM). Room 3 is booked for “C” (all day). 3 programs in the Afternoon block; the "
                                     "limit is 2.")
    # A day in a list of days, or another day, stays.
    listed = "Days worked: Mon Dec 14, Wed Dec 16, Fri Dec 18. Time off on Wed Dec 16 (Thu Dec 17)."
    assert home.on_day(listed, day) == listed


def test_someone_who_cant_make_a_shift_still_sees_it_on_home_and_can_take_it_back(monkeypatch, sample_snapshot):
    """After "Can't make it" the shift was only on My schedule. Home keeps it, muted, saying so, with
    "I can make it after all"."""
    gone = planning.declines(planning.Plans.from_store(Store.open("sample"))).iloc[0]
    eid, sid = str(gone["event_id"]), str(gone["staff_id"])
    day = pd.Timestamp(sample_snapshot.events.set_index("event_id").loc[eid, "start"]).date()
    staff = sample_snapshot.staff.set_index("staff_id")
    role, key = (VOL, "view_volunteer") if staff.loc[sid, "role"] == "volunteer" else (STAFF, "view_person")
    at = open_as(monkeypatch, "home", role, {"day": day.isoformat()}, **{key: sid})
    assert errors(at) == []
    [card] = [b for b in at.button if "You said you can't make it" in b.label]
    assert str(card.key).startswith("evb-")
    # Its title in words, as the rows beside it say theirs ("Cycling · Sample Community Club"), never a code.
    named = words.title(sample_snapshot.events.set_index("event_id").loc[eid].to_dict(), sample_snapshot.resources)
    assert named in html.unescape(card.label.replace("\\", "")).replace("\u00a0", " ")
    [back] = [b for b in at.button if b.label == "I can make it after all"]
    back.click().run()
    assert errors(at) == []
    assert planning.answer_for(planning.Plans.from_store(_store(at)), eid, sid) == "confirmed"
    assert not any("You said you can't make it" in b.label for b in at.button)
    # What it did shows where its button was, under the row (back to normal), not at the top of To do far above.
    from .test_polish_home import _block, _blocks, _texts
    assert "Confirmed: " not in _texts(_block(at, "home_todo_list"))
    [place] = [b for b in _blocks(at.main) if str(b.key or "").startswith("rb_gone_") and "Confirmed: " in _texts(b)]
    rows = [b for b in at.button if str(b.key or "").startswith("evb-")]
    [row] = [b for b in rows if str(b.key).endswith(place.key.removeprefix("rb_gone_"))]
    assert "You said you can't make it" not in row.label
    at.run()  # the next click: it has said what it did
    assert errors(at) == [] and not any("Confirmed: " in str(m.value) for m in at.markdown)


# ---------------------------------------------------------------------------
# A person's rows read as the rows drawn in HTML do (no line starts with a dot)
# ---------------------------------------------------------------------------
def test_a_rows_label_never_starts_a_line_with_a_dot_nor_parts_a_mark_from_its_word():
    label = home.row_label("**Thu Dec 17 · 9:00 AM–10:00 AM**", "",
                           "IC - Sample Transition Program · ✓ Ready · Hollis G. · \u26a0\ufe0e Conflict")
    # Every " · " keeps a no-break space before its dot: a line may end with the dot, never start with it.
    assert " ·" not in label and label.count(f"{ui.NBSP}· ") == 5
    assert f"✓{ui.NBSP}Ready" in label and f"\u26a0\ufe0e{ui.NBSP}Conflict" in label  # a mark keeps its word
    assert f"9:00{ui.NBSP}AM" in label and f"Thu{ui.NBSP}Dec{ui.NBSP}17" in label and f"Hollis{ui.NBSP}G." in label
    assert home.row_label("**all day**", "On hold", "! Needs 2 volunteers") == (
        f"**all day**{ui.NBSP}· On hold{ui.NBSP}· !{ui.NBSP}Needs 2 volunteers")
    assert home.row_label("a", "", "b") == f"a{ui.NBSP}· b"  # nothing between two dots for an empty part


def test_a_persons_rows_on_home_never_start_a_line_with_a_dot(monkeypatch, sample_snapshot):
    """Coming up and the day's rows are buttons, whose labels wrap like any text: " · IC - Sample Transition Program"
    started a line on a phone at extra-large text, and "⚠" sat on one line with "Conflict" on the next."""
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    week = rules.active(ui.in_range(snap.events, TODAY, TODAY + timedelta(days=7)))
    staff = snap.staff[snap.staff["role"] != "volunteer"].sort_values("name")
    sid = next((s for s in staff["staff_id"] if planning.on_mask(week, s).sum() >= 3), None)
    if sid is None:
        pytest.skip("No sample staff member has three bookings this week")
    at = open_as(monkeypatch, "home", STAFF, view_person=sid)
    assert errors(at) == []
    labels = [b.label for b in at.button if str(b.key or "").startswith("evb-")]
    assert len(labels) >= 3
    for label in labels:
        assert " ·" not in label and not label.startswith("·"), label
        assert not re.search(r"(^|\s)([✕!✓?]|\u26a0\ufe0e?) ", label), label


# ---------------------------------------------------------------------------
# What's next is said once
# ---------------------------------------------------------------------------
def _later_today_only(snap: data.Snapshot, plans: planning.Plans) -> tuple[str, date, pd.Timestamp] | None:
    """A staff member, a day and a booking that starts after 8 AM that day, with nothing else on their schedule
    in the 7 days after it (and nothing they gave up): what's next is on the page under the day, and only there."""
    act = rules.active(snap.events)
    act = act[act["event_type"] != "time off"]
    first, last = data.app_today(snap.events, snap.mode, snap.window), pd.Timestamp(snap.window[1]).date()
    for sid in snap.staff.loc[snap.staff["role"] != "volunteer"].sort_values("name")["staff_id"]:
        mine = act[planning.on_mask(act, sid)].sort_values("start")
        for e in mine.to_dict("records"):
            d = e["start"].date()
            if not (first <= d <= last - timedelta(days=7)) or e["start"].hour < 8 or e["all_day"]:
                continue
            after = pd.concat([mine[(mine["start"].dt.date == d) & (mine["start"] > e["start"])],
                               ui.in_range(mine, d + timedelta(days=1), d + timedelta(days=7))])
            before = mine[(mine["start"].dt.date == d) & (mine["start"] < e["start"])
                          & (mine["end"] > e["start"] - pd.Timedelta(hours=1))]
            ctx = _person(snap, plans, STAFF, sid)
            if after.empty and before.empty and given_up(ctx, sid, d, d + timedelta(days=7)).empty:
                return sid, d, e["start"]
    return None


def test_whats_next_is_said_once_when_the_day_lists_it(monkeypatch, sample_snapshot):
    """With nothing to do, To do says what's next on the person's schedule, unless the page lists it below: under
    Coming up, or under the day when it's later today (it said "Next on your schedule: …, today, 2:15 PM." over
    the same booking under Today)."""
    snap, plans = _merged(Store.open("sample"), sample_snapshot)
    found = _later_today_only(snap, plans)
    if found is None:
        pytest.skip("No sample staff member has a booking later in a day and nothing in the week after it")
    sid, day, start = found
    now = (start - pd.Timedelta(hours=1)).to_pydatetime()
    monkeypatch.setattr(data, "mountain_now", lambda: now)
    monkeypatch.setattr(todo, "items", lambda *_, **__: [])  # nothing to do: what's next would show here
    at = open_as(monkeypatch, "home", STAFF, {"day": day.isoformat()}, view_person=sid)
    assert errors(at) == []
    assert "Coming up" in _h2s(at) and "Nothing on your schedule in the next 7 days." in _words(at)
    # Today, Now and next (views/my_day.py) comes first and says what's next; with nothing to do, To do isn't drawn.
    assert "Next, " in _words(at).replace(ui.NBSP, " ") and "To do" not in _h2s(at)
    assert "Next on your schedule" not in _words(at)  # it's the row under Today


# ---------------------------------------------------------------------------
# Volunteer spots: To do counts what Open needs lists
# ---------------------------------------------------------------------------
def _spots_on_open_needs(monkeypatch, at) -> tuple[int, int]:
    from .test_pages import again
    at.query_params["tab"] = "volunteers"
    again(monkeypatch, at, "needs")
    assert errors(at) == []
    [pill] = [m for m in (re.search(r"<b>(\d+)</b> spots? within (\d+) days?", x.value) for x in at.markdown) if m]
    return int(pill.group(1)), int(pill.group(2))


def test_the_volunteer_teams_spots_to_fill_are_the_number_open_needs_shows(monkeypatch):
    """To do said "Fill 1 volunteer spot in the next 3 days" over an Open needs that said "12 spots within 3 days".
    Wave 16 (home-roles): the team's Home lists its spots once, on the coverage board (one count, in spots, over
    the next 14 days, ski shifts included, as Open needs' Next 14 days counts them), so To do's volunteer-spots row
    isn't drawn there; Open needs keeps its "within 3 days" pill (needs.soon_days)."""
    at = open_as(monkeypatch, "home", VT)
    assert errors(at) == []
    said = r"Fill (\d+) volunteer spots? (within|in the next) (\d+) days?"
    assert not [m for m in (re.search(said, x.value) for x in at.markdown) if m]  # never twice on this Home
    flat = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", " ".join(str(x.value) for x in at.markdown)))
    flat = flat.replace(ui.NBSP, " ").replace("\u2060", "")
    assert re.search(r"Volunteer spots short: ! \d+ spots? on \d+ bookings?.* in the next 14 days|No volunteer spots "
                     r"short in the next 14 days", flat)
    count, days = _spots_on_open_needs(monkeypatch, at)
    assert days == needs.soon_days() and count >= 0