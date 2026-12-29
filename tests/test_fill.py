"""The Assign pop-up (views/fill.py): every door to fill a booking opens it on what the booking needs, the best picks
first with what each settles and breaks, the picked person's day beside them, then the Assign form's buttons; after
a save it says what it did, with the Calendar on that day, the person's week, To do and Undo. One pop-up at a time on
every page that opens it (ui.show_details, the one router). Invented data only: the committed sample, data/raw/
pointed at an empty folder, the clock pinned to Wednesday, December 16, 2026 at 7 AM. Bookings and people are found
by what they are, never by their invented names."""
from __future__ import annotations

import html
import re
from datetime import date, datetime

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, fixes, planning, skicover, store, todo, ui
from roundup.people import short_name
from roundup.views import fill, home

from .test_pages import errors, open_as

PM, LEAD = "Program manager", "Leadership"
TODAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 7, 0)


@pytest.fixture(autouse=True)
def pinned(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    yield
    store.reset_demo_store()  # the shared store every visitor uses: as the next test expects it


@pytest.fixture
def reruns(monkeypatch):
    """Counts st.rerun: a click that saves in its callback is one run."""
    import streamlit as st
    seen = {"rerun": 0}
    real = st.rerun

    def counted(*args, **kwargs):
        seen["rerun"] += 1
        return real(*args, **kwargs)
    monkeypatch.setattr(st, "rerun", counted)
    return seen


def _text(value: str) -> str:
    """Words as read: tags out, no-break spaces and word joiners as plain spaces, runs of space as one."""
    words = html.unescape(re.sub(r"<[^>]+>", " ", value)).replace(ui.NBSP, " ").replace(ui.WJ, "")
    return re.sub(r"\s+", " ", words).strip()


def _said(box) -> str:
    return _text(" ".join(m.value for m in box.markdown))


def _planned(role: str = PM) -> ui.Context:
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role), TODAY, db, plans, db.version())


def _short(ctx: ui.Context, staff_id: str) -> str:
    return short_name(dict(zip(ctx.snap.staff["staff_id"].astype(str), ctx.snap.staff["name"]))[staff_id])


def _away(ctx: ui.Context) -> tuple[dict, dict]:
    """A booking from today on, not on the ski sheet, whose instructor is on time off then, and its need: a swap."""
    ski = skicover.inputs(ctx.snap)
    for ev in ctx.snap.events.sort_values(["start", "title"]).to_dict("records"):
        if pd.Timestamp(ev["start"]).date() < TODAY or not fill.fillable(ctx, ev):
            continue
        if ski is not None and skicover.is_sheet_lesson(ev, ski):
            continue
        for n in fill.needs_here(ctx, ev):
            if n["kind"] == "instructor" and n["replaces"] and any(k.startswith("on_time_off|") for k in n["settles"]):
                return ev, n
    raise AssertionError("the sample plants a lesson whose instructor is on time off (the seed's Wednesday)")


def _dialogs(at) -> list:
    return list(at.get("dialog"))


def _title(box) -> str:
    return str(box.proto.dialog.title)


def _assign_state(ev: dict, need: dict, page: str, **more) -> dict:
    return {"event_id": ev["event_id"], "kind": fixes.FORM_KIND[need["kind"]], "replaces": need["replaces"],
            "why": need["why"], "page": page, "pick": "", "hit": "", **more}


# ---------------------------------------------------------------------------
# Lodge & operations: another room or vehicle only
# ---------------------------------------------------------------------------
def test_lodge_fills_a_double_booked_vehicle_and_never_a_lesson_that_needs_an_instructor():
    lodge = "Lodge & operations"
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", lodge, db)
    sat = date(2026, 12, 12)  # Bus 05 is double-booked that morning
    ctx = ui.Context(snap, violations, attention, ui.View(role=lodge), sat, db, plans, db.version())
    assert fill.places_only(ctx)
    bus = violations[violations["rule_id"] == "vehicle_double_booked"]
    bus = bus[bus["date"].apply(lambda d: pd.Timestamp(d).date()) == sat]
    trips = [ctx.by_id[i] for i in bus.iloc[0]["event_ids"]]
    assert any(fill.fillable(ctx, t) for t in trips)
    for t in trips:
        assert {n["kind"] for n in fill.needs_here(ctx, t)} <= {"vehicle", "room"}
    pm = _planned()
    lessons = [e for e in snap.events.sort_values("start").to_dict("records")
               if pd.Timestamp(e["start"]).date() >= sat and fill.fillable(pm, e)
               and any(n["kind"] == "instructor" for n in fill.needs_here(pm, e))]
    assert lessons, "the sample has a lesson from Dec 12 on that needs an instructor"
    assert not fill.fillable(ctx, lessons[0])


# ---------------------------------------------------------------------------
# Details: a button per need, worded by it, opening the pop-up on it
# ---------------------------------------------------------------------------
def test_details_offer_a_button_per_need_worded_by_it_that_opens_the_pop_up_on_it(monkeypatch):
    ctx = _planned()
    ev, need = _away(ctx)
    away = _short(ctx, need["replaces"])
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()},
                 _rb_dialog={"ids": [ev["event_id"]], "page": "calendar", "heading": ""})
    assert errors(at) == []
    [box] = _dialogs(at)
    labels = [b.label for b in box.button]
    found = fill.needs_here(ctx, ev)
    for i, n in enumerate(found):  # each need its own button, worded by it
        assert box.button(key=ui.wkey("fill", "dlg", ev["event_id"], i)).label == fill.button_words(ctx, n)
    assert f"Find someone to take {away}'s place" in labels
    assert "Assign someone or something to this" not in [p.proto.label for p in at.get("page_link")]
    i = next(i for i, n in enumerate(found) if n["replaces"] == need["replaces"])
    box.button(key=ui.wkey("fill", "dlg", ev["event_id"], i)).click().run()
    assert errors(at) == []
    asked = at.session_state["_rb_assign"]
    assert (asked["event_id"], asked["kind"], asked["replaces"], asked["page"]) == (
        ev["event_id"], "staff", need["replaces"], "calendar")
    assert "_rb_dialog" not in at.session_state
    [box] = _dialogs(at)  # one pop-up: Assign in Details' place
    assert _title(box) == fill.TITLE
    said = _said(box)
    assert f"✕ No instructor: {away} is on time off then." in said
    assert "Settles:" in said and "Breaks:" in said and "Best fit" in said and fill.PICKED in said
    picks = [b for b in box.button if b.label == "Pick" and "-pick" in str(b.key)]  # the cards, not More
    assert 1 <= len(picks) <= fill.TOP - 1  # the one picked says so in words, never a greyed Pick
    assert {(b.proto.type, b.proto.icon) for b in picks} == {ui.ACTIONS["pick_up"]}
    key = fill.form_key(ev["event_id"])
    go = box.button(key=f"{key}-publish")
    assert (go.label, go.proto.type) == ("Assign and publish", "primary")
    assert box.button(key=f"{key}-add").label == "Save as a draft"
    assert box.button(key=f"{key}-cancel").label == "Cancel"
    # The best fit is picked to start with: the one whose row says Best fit, its day beside it.
    [picked] = [m.value for m in box.markdown if "rb-fill-picked" in m.value]
    assert "Best" in _text(picked)


def test_nothing_missing_draws_no_fill_button_and_never_on_time_off_or_a_meeting(monkeypatch):
    """A booking that needs nothing gets no "Assign someone or something" (Wave 22, L4): Change this booking changes
    who is on it. A lodge stay keeps "Assign a room"."""
    ctx = _planned()
    evs = ctx.snap.events
    ok = next(e for e in evs.sort_values("start").to_dict("records")
              if pd.Timestamp(e["start"]).date() >= TODAY and fill.fillable(ctx, e) and not fill.needs_here(ctx, e)
              and e["event_type"] in C.PROGRAM_EVENT_TYPES)
    at = open_as(monkeypatch, "calendar", PM, {"day": pd.Timestamp(ok["start"]).date().isoformat()},
                 _rb_dialog={"ids": [ok["event_id"]], "page": "calendar", "heading": ""})
    assert errors(at) == []
    [box] = _dialogs(at)
    labels = [b.label for b in box.button]
    assert "Assign someone or something" not in labels, labels
    assert not [b for b in box.button if b.key == ui.wkey("fill", "dlg", ok["event_id"], "any")]
    for kind in ("time off", "meeting"):
        assert not fill.fillable(ctx, {**ok, "event_type": kind}), kind
    assert not fill.fillable(ctx, {**ok, "status": "estimate"}) and not fill.fillable(ctx, {**ok, "status": "cancelled"})
    assert not fill.fillable(_planned("Staff member"), ok)  # only a role that assigns
    assert fill.button_words(ctx, {"kind": "room", "count": 1, "replaces": "MPR3"}) == "Find another room"
    assert fill.button_words(ctx, {"kind": "horse", "count": 1, "replaces": ""}) == "Find a horse"
    assert fill.button_words(ctx, {"kind": "instructor", "count": 1, "replaces": ""}) == "Find an instructor"


# ---------------------------------------------------------------------------
# Pick, then Assign and publish: what it did, the links and Undo
# ---------------------------------------------------------------------------
def test_pick_shows_their_day_and_assign_and_publish_says_what_it_did_with_links_and_undo(monkeypatch, reruns):
    ctx = _planned()
    ev, need = _away(ctx)
    away = _short(ctx, need["replaces"])
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()},
                 _rb_assign=_assign_state(ev, need, "calendar"))
    assert errors(at) == []
    [box] = _dialogs(at)
    key = fill.form_key(ev["event_id"])
    picks = [b for b in box.button if b.label == "Pick" and "-pick" in str(b.key)]  # the cards, not More
    assert picks and not [b for b in picks if b.disabled]  # the best fit, picked to start with, says "✓ Picked"
    other = picks[0]  # the next best (the last card may be someone not working then, which fills nothing)
    other.click().run()  # someone else: their day beside them, the buttons theirs
    assert errors(at) == [] and reruns["rerun"] == 0
    chosen = at.session_state[f"{key}-pick"]
    name = ctx.staff_name(chosen)
    [box] = _dialogs(at)
    [picked] = [m.value for m in box.markdown if "rb-fill-picked" in m.value]
    # The card names them as its check and its done line do ("Sawyer T."); the full name is its hover (cp3a #5).
    assert _text(picked).startswith(short_name(name)) and "Best fit" not in _text(picked)
    assert f"title='{name}'" in picked
    assert other.key not in [b.key for b in box.button if b.label == "Pick"] and fill.PICKED in _said(box)
    assert box.button(key=f"{key}-cancel").label == "Cancel"
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    box.button(key=f"{key}-publish").click().run()
    assert errors(at) == [] and reruns["rerun"] == 0  # saved in its callback: one run
    rows = db.rows("assignments")
    assert len(rows) == before + 1
    row = rows.iloc[-1]
    assert (row["event_id"], row["kind"], row["value"], row["replaces"], row["status"]) == (
        ev["event_id"], "staff", chosen, need["replaces"], store.PUBLISHED)
    [box] = _dialogs(at)  # still open over the Calendar, saying what it did
    said = _said(box)
    start = pd.Timestamp(ev["start"])
    assert f"✓ Filled · {short_name(name)} takes {away}'s place" in said
    assert "Needs someone in" not in said and "No instructor:" not in said
    # The Calendar on that day (a button here: the pop-up is over it), their week and To do (links), Undo.
    cal = box.button(key=f"{key}-cal")
    assert (cal.label, cal.proto.type) == (f"See it on the Calendar ({start:%a %b} {start.day})", "tertiary")
    links = {p.proto.label: p.proto for p in box.get("page_link")}
    week = links[f"{short_name(name)}'s week"]
    assert (week.page, week.query_string) == ("my", f"person={chosen}&day={TODAY.isoformat()}&span=week")
    assert "Back to To do" not in links  # only when To do opened it (fill.open_fill(back="todo"))
    undo = box.button(key=f"{key}-undo")
    assert (undo.label, undo.proto.type) == ("Undo", "tertiary")
    undo.click().run()
    assert errors(at) == [] and len(db.rows("assignments")) == before
    [box] = _dialogs(at)
    assert f"Undone: {short_name(name)} is off {ev['title']} again, and {away} is back on it." in _said(box)
    # Put on again, then the Calendar's own link: the pop-up closes on that day, in Day view.
    box.button(key=f"{key}-publish").click().run()
    assert errors(at) == [] and len(db.rows("assignments")) == before + 1
    [box] = _dialogs(at)
    box.button(key=f"{key}-cal").click().run()
    assert errors(at) == []
    assert "_rb_assign" not in at.session_state and _dialogs(at) == []
    assert at.session_state["cal_view"] == "Day" and at.session_state[ui.DAY_KEY] == TODAY


def test_once_what_it_opened_for_is_filled_it_says_filled_and_the_rest_waits_under_also_needs(monkeypatch):
    ctx = _planned()
    ev, need = _away(ctx)
    real = fill.needs_here
    room = {"kind": "room", "count": 1, "replaces": "", "why": "Booked in no room.", "settles": []}

    def and_a_room(c, e):  # the booking needs a room too (a lesson in a closed room, say)
        found = real(c, e)
        return [*found, room] if str(dict(e)["event_id"]) == ev["event_id"] else found
    monkeypatch.setattr(fill, "needs_here", and_a_room)
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()},
                 _rb_assign=_assign_state(ev, need, "calendar"))
    assert errors(at) == []
    key = fill.form_key(ev["event_id"])
    [box] = _dialogs(at)
    assert "Also needs:" in _said(box)
    box.button(key=f"{key}-publish").click().run()
    assert errors(at) == []
    [box] = _dialogs(at)
    said = _said(box)
    assert "✓ Filled ·" in said
    assert "Needs a room" not in said and "No instructor:" not in said  # never straight on to the next need
    assert "Also needs:" in said and "Find a room" in [b.label for b in box.button]


def test_after_a_save_only_the_done_line_shows_and_a_check_the_pick_raised_never_becomes_the_need(monkeypatch):
    """cp3a #31: once the pick is saved, the pop-up says what it did with its links, and nothing else to pick: a check
    the pick itself raised ("ⓘ Check: … isn't working then") never turns into the pop-up's need, and no empty list,
    Left out, How we pick or Someone or something else follows the done line."""
    ctx = _planned()
    ev, need = _away(ctx)
    real = fill.needs_here

    def then_a_check(c, e):  # after the save, the new person is outside their usual hours: a check, nothing missing
        if str(dict(e)["event_id"]) == ev["event_id"] and fill.filled(ev["event_id"]) is not None:
            return [{"kind": "instructor", "count": 1, "replaces": "someone-new", "why": "Someone isn't working then.",
                     "settles": ["outside_availability|x"], "check": True}]
        return real(c, e)
    monkeypatch.setattr(fill, "needs_here", then_a_check)
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()},
                 _rb_assign=_assign_state(ev, need, "calendar"))
    assert errors(at) == []
    key = fill.form_key(ev["event_id"])
    [box] = _dialogs(at)
    box.button(key=f"{key}-publish").click().run()
    assert errors(at) == []
    [box] = _dialogs(at)
    said = _said(box)
    assert "✓ Filled ·" in said
    assert "Check" not in said and "No one who can do it" not in said
    assert [x.label for x in box.expander] == []  # no Left out, How we pick or Someone or something else
    assert f"{key}-publish" not in [b.key for b in box.button]


def test_leadership_assigns_from_the_pop_up_and_its_yes_is_published(monkeypatch):
    ctx = _planned(LEAD)
    ev, need = _away(ctx)
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()}, _rb_assign=_assign_state(ev, need, "home"))
    assert errors(at) == []
    [box] = _dialogs(at)
    key = fill.form_key(ev["event_id"])
    db = at.session_state["_rb_store_sample"]
    box.button(key=f"{key}-publish").click().run()
    assert errors(at) == []
    row = db.rows("assignments").iloc[-1]
    assert (row["status"], row["created_by_role"], row["replaces"]) == (store.PUBLISHED, LEAD, need["replaces"])
    [box] = _dialogs(at)
    links = [p.proto.label for p in box.get("page_link")]
    assert "Back to To do" not in links  # over Home: To do is right behind it
    # The Calendar from Home: a button, so it opens on that day in Day view (a page link can't set the view).
    start = pd.Timestamp(ev["start"])
    cal = box.button(key=f"{key}-cal")
    assert cal.label == f"See it on the Calendar ({start:%a %b} {start.day})"
    cal.click().run()
    assert errors(at) == []
    assert "_rb_assign" not in at.session_state
    assert at.session_state["cal_view"] == "Day" and at.session_state[ui.DAY_KEY] == start.date()
    assert at.session_state["view_role"] == LEAD  # "View as" carried over the switch


# ---------------------------------------------------------------------------
# One pop-up at a time, on every page that opens it
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("page", ["home", "calendar", "needs", "conflicts", "assign"])
def test_one_pop_up_at_a_time_and_assign_comes_first(monkeypatch, page):
    ctx = _planned()
    ev, need = _away(ctx)
    state = {"_rb_dialog": {"ids": [ev["event_id"]], "page": page, "heading": ""},
             "_rb_assign": _assign_state(ev, need, page)}
    if page == "home":  # Home's own pop-ups wait too
        state.update({home.MORE: TODAY.isoformat(), home.CONFLICTS: "x"})
    if page == "needs":  # and Open needs' Who could cover
        state["needs_cover"] = {"event_id": ev["event_id"], "title": ev["title"], "start": ev["start"],
                                "end": ev["end"], "program_code": ev["program_code"], "kind": "instructor", "count": 1}
    at = open_as(monkeypatch, page, PM, {"day": TODAY.isoformat()}, **state)
    assert errors(at) == []
    [box] = _dialogs(at)
    assert _title(box) == fill.TITLE
    assert "_rb_dialog" not in at.session_state


def test_an_assign_pop_up_opened_over_another_page_closes_here(monkeypatch):
    ctx = _planned()
    ev, need = _away(ctx)
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()}, _rb_assign=_assign_state(ev, need, "home"))
    assert errors(at) == []
    assert _dialogs(at) == [] and "_rb_assign" not in at.session_state


# ---------------------------------------------------------------------------
# Every door: To do, Conflicts' Fix it, Details' Free then, Open needs' Who could cover, a horse
# ---------------------------------------------------------------------------
def test_needs_you_today_opens_the_pop_up_over_home_without_who_cant_make_it(monkeypatch):
    """Wave 23: a shift someone can't make is Needs you today's first kind on its day; its Other options (Find someone
    when nobody on file is free) opens Fill this booking over Home, never listing who said they can't make it."""
    from roundup import fixfirst
    from roundup.views import home_rail
    ctx = _planned()
    found = None
    for r in planning.declines(ctx.plans).to_dict("records"):
        eid, sid = str(r["event_id"]), str(r["staff_id"])
        ev = ctx.event(eid)
        if ev is None or eid.startswith("ski:") or pd.Timestamp(ev["start"]) < pd.Timestamp(NOW):
            continue  # a ski sheet lesson is the ski board's: its own test
        day, dept = pd.Timestamp(ev["start"]).date(), str(ev["department"])
        mine = ui.Context(ctx.snap, ctx.violations, ctx.attention, ui.View(role=PM, departments=[dept]), TODAY,
                          ctx.store, ctx.plans, ctx.version)
        it = next((i for i in fixfirst.items(mine, day, program=dept, now=NOW)
                   if i.kind == fixfirst.COVER and i.event_id == eid and i.n <= home_rail.SHOWN), None)
        if it is not None:
            found = (eid, sid, day, dept, it)
            break
    assert found, "the sample has a shift someone can't make, still to come, in Needs you today"
    eid, sid, day, dept, it = found
    at = open_as(monkeypatch, "home", PM, {"day": day.isoformat()}, view_depts=[dept])
    assert errors(at) == []
    k = ui.wkey("home-ff", f"{it.n}-{it.what}", it.event_id)
    [find] = [b for b in at.button if b.key in (f"{k}-other", f"{k}-find")]
    assert not [p for p in at.get("page_link") if p.proto.query_string == f"offer={eid}"]  # no trip to Open needs
    find.click().run()
    assert errors(at) == []
    asked = at.session_state["_rb_assign"]
    assert (asked["event_id"], asked["page"], asked["kind"]) == (eid, "home", "staff")
    [box] = _dialogs(at)
    assert _title(box) == fill.TITLE
    said = _said(box)
    assert f"{_short(ctx, sid)} can't make it." in said
    assert asked.get("back") != fill.BACK_TODO  # Needs you today isn't To do: no "Back to To do"
    rows = [_text(m.value) for m in box.markdown if "rb-fill-row" in m.value]
    assert rows and not [r for r in rows if r.startswith(ctx.staff_name(sid))]  # never who said they can't make it
    # Someone put on it settles what the one who can't make it left: worked out as the full merge has it.
    assert [r for r in rows if "Settles: No instructor" in r]


def test_conflicts_fix_it_opens_the_pop_up_with_the_hits_ready_made_fixes_first(monkeypatch):
    ctx = _planned()
    hits = ctx.violations[(ctx.violations["rule_id"] == "vehicle_double_booked")
                          & (ctx.violations["date"] >= TODAY)]
    assert not hits.empty, "the sample plants a vehicle double-booked this week"
    hit = hits.iloc[0].to_dict()
    at = open_as(monkeypatch, "conflicts", PM)
    assert errors(at) == []
    # Conflicts lists each hit as a row (Wave 16): open the vehicle's, then its Fill it another way.
    from .test_conflicts_list import context, find_row
    h = find_row(at, context(at, PM), lambda r: r["key"] == hit["key"])
    assert h
    at.button(key=f"cr-{h}").click().run()
    keys = {ui.wkey("fixit", f"cp{h}", eid): eid for eid in hit["event_ids"]}
    fix = [b for b in at.button if b.key in keys]
    assert fix and all(b.label.startswith("Fill it another way") for b in fix)
    eid = keys[fix[0].key]
    ev = ctx.event(eid)
    fix[0].click().run()
    assert errors(at) == []
    asked = at.session_state["_rb_assign"]
    repl = fixes.replaces_of(hit, dict(ev), "vehicle", ctx.snap.staff, ctx.snap.resources)
    assert (asked["event_id"], asked["kind"], asked["replaces"], asked["page"], asked["hit"]) == (
        eid, "vehicle", repl, "conflicts", hit["key"])
    assert asked["why"] == fixes.why_of(hit, "vehicle", repl, ctx.snap.staff)
    [box] = _dialogs(at)
    said = _said(box)
    assert f"{fill.WARN} Needs another vehicle: {asked['why']}" in said
    # The hit's own ready-made fixes for this booking come first, in their order (Ways to fix it's answer).
    found, _ = fixes.options(hit, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, today=TODAY,
                             ski=skicover.inputs(ctx.snap), now=todo.now_for(ctx.snap.mode, TODAY))
    ready = [f.rows[0]["value"] for f in found if len(f.rows) == 1 and f.rows[0]["event_id"] == eid
             and f.rows[0]["kind"] == "vehicle" and f.rows[0].get("replaces") == repl]
    assert ready
    [row0] = [m.value for m in box.markdown if "rb-fill-row" in m.value][:1]
    assert _text(row0).startswith(str(ctx.resource_name(ready[0])))


def test_details_free_then_rows_each_assign_into_the_pop_up_on_that_person(monkeypatch, reruns):
    ctx = _planned()
    ev, need = _away(ctx)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()},
                 _rb_dialog={"ids": [ev["event_id"]], "page": "home", "heading": ""})
    assert errors(at) == []
    [box] = _dialogs(at)
    said = _said(box)
    # The best fit takes the away instructor's place, so the time-off conflict settles with it.
    away = _short(ctx, need["replaces"])
    assert re.search(rf"How to fix: .+ is the best fit: .+ takes {re.escape(away)}'s place: "
                     rf"{re.escape(away)} is on time off then\.", said)
    ranked = fixes.rank_people(ev, ctx.snap.events, ctx.snap.staff, ctx.plans, mine=(),
                               instead_of=need["replaces"])
    keys = {ui.wkey(ui.wkey("free", "dlg", ev["event_id"]), "assign", p["staff_id"]): p["staff_id"]
            for p in ranked}
    rows = [b for b in box.button if b.key in keys]
    assert rows and all(b.label == "Assign" for b in rows)
    sid = keys[rows[-1].key]
    rows[-1].click().run()
    assert errors(at) == []
    asked = at.session_state["_rb_assign"]
    assert (asked["event_id"], asked["pick"], asked["replaces"], asked["page"]) == (
        ev["event_id"], sid, need["replaces"], "home")
    [box] = _dialogs(at)
    assert _title(box) == fill.TITLE
    [picked] = [m.value for m in box.markdown if "rb-fill-picked" in m.value]
    assert _text(picked).startswith(short_name(ctx.staff_name(sid)))
    assert reruns["rerun"] <= 1  # Details' own run asks for the page once: one pop-up at a time


def test_who_could_cover_assigns_under_the_name_then_says_filled(monkeypatch):
    ctx = _planned()
    ev, need = _away(ctx)
    away = _short(ctx, need["replaces"])
    at = open_as(monkeypatch, "needs", PM, {"day": TODAY.isoformat(), "offer": ev["event_id"]})
    assert errors(at) == []
    [box] = _dialogs(at)
    assert _title(box) == "Who could cover"
    list_key = f"cover-{ev['event_id']}"
    ids = set(ctx.snap.staff["staff_id"].astype(str))
    mine = {ui.wkey(list_key, "assign", s): s for s in ids}
    picks = [b for b in box.button if b.key in mine]
    assert picks
    sid = mine[picks[0].key]
    picks[0].click().run()
    assert errors(at) == []
    assert at.session_state[fill.UNDER][list_key] == sid
    [box] = _dialogs(at)
    under = f"{fill.form_key(ev['event_id'])}-u-{ui.wkey(list_key, sid)}"
    go = box.button(key=f"{under}-publish")
    assert go.label == "Assign and publish"
    db = at.session_state["_rb_store_sample"]
    go.click().run()
    assert errors(at) == []
    row = db.rows("assignments").iloc[-1]
    assert (row["value"], row["replaces"], row["status"]) == (sid, need["replaces"], store.PUBLISHED)  # a swap
    [box] = _dialogs(at)
    said = _said(box)
    assert "✓ Filled ·" in said and f"takes {away}'s place" in said
    assert not re.search(r"\b(is|are) free then\b", said)  # never "N people are free then" once it's filled
    assert box.button(key=f"{fill.form_key(ev['event_id'])}-undo").label == "Undo"


def _short_of_a_horse(monkeypatch, ctx: ui.Context) -> dict:
    """An Equestrian sheet lesson from today on, made to need one more horse (the sample's lessons have theirs)."""
    from roundup import needs as needs_mod
    evs = ctx.snap.events
    lesson = evs[(evs["source"] == "equestrian_schedule") & (evs["start"] >= pd.Timestamp(TODAY))
                 & (evs["equipment"].map(len) > 0)].sort_values("start").iloc[0].to_dict()
    real = needs_mod.needs_of

    def short(ev, *args, **kwargs):
        found = list(real(ev, *args, **kwargs))
        if str(ev.get("event_id")) == lesson["event_id"] and not any(k == "horse" for k, _, _ in found):
            found.append(("horse", 1, "2 riders, 1 horse assigned"))
        return found
    monkeypatch.setattr(needs_mod, "needs_of", short)
    return lesson


def test_find_a_horse_lists_free_horses_with_their_lessons_that_day(monkeypatch):
    ctx = _planned()
    lesson = _short_of_a_horse(monkeypatch, ctx)
    [need] = [n for n in fill.needs_here(ctx, lesson) if n["kind"] == "horse"]
    assert fill.button_words(ctx, need) == "Find a horse"
    assert fill.head_words(ctx, need) == ("Needs a horse", "2 riders, 1 horse assigned. Pick a horse.")
    found = fill._candidates(ctx, lesson, need)
    assert found and len(found) <= fill.TOP
    for c in found:
        assert c["value"] not in lesson["equipment"]
        assert re.fullmatch(r"\d+ lessons? that day(, at most \d+)?", c["why"]), c["why"]
    # Open needs' row for it: Assign opens the pop-up on a horse.
    at = open_as(monkeypatch, "needs", PM, {"day": TODAY.isoformat()})
    at.selectbox(key="needs_dept").set_value("All programs").run()
    assert errors(at) == []
    keys = {ui.wkey("need-h", lesson["event_id"], i) for i in range(400)}
    [go] = [b for b in at.button if b.key in keys]
    assert go.label == "Assign"
    go.click().run()
    assert errors(at) == []
    asked = at.session_state["_rb_assign"]
    assert (asked["event_id"], asked["kind"], asked["page"]) == (lesson["event_id"], "horse", "needs")
    [box] = _dialogs(at)
    said = _said(box)
    assert "Needs a horse: 2 riders, 1 horse assigned." in said
    assert re.search(r"\d+ lessons? that day", said)


def test_volunteers_are_counted_and_offered_never_picked(monkeypatch):
    ctx = _planned()
    ev = next(e for e in ctx.snap.events.sort_values("start").to_dict("records")
              if pd.Timestamp(e["start"]).date() >= TODAY and fill.fillable(ctx, e)
              and fill.volunteers_needed(e) and not fill.needs_here(ctx, e))
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()},
                 _rb_assign={"event_id": ev["event_id"], "kind": "staff", "replaces": "", "why": "",
                             "page": "calendar", "pick": "", "hit": ""})
    assert errors(at) == []
    [box] = _dialogs(at)
    said = _said(box)
    n = fill.volunteers_needed(ev)
    assert f"{n} volunteer spot{'s' if n != 1 else ''} open." in said
    assert not [b for b in box.button if b.label == "Pick"]  # nobody picked for a volunteer spot


def test_a_need_only_a_check_asks_for_reads_as_a_check_never_no_instructor():
    """A pick that only breaks a check (outside someone's usual hours, say) leaves nothing missing: fixes.need_of marks
    that need "check", and Fill's top line says "ⓘ Check: …", never "✕ No instructor" (seen after Assign and publish on
    a busy ski day)."""
    ev = {"title": "AR - Morning Group", "program_code": "AR", "start": pd.Timestamp("2026-12-17 09:00"),
          "end": pd.Timestamp("2026-12-17 10:00"), "all_day": False, "event_id": "x"}
    check = {"kind": "instructor", "count": 1, "replaces": "ash-ridge", "why": "Ash R. isn't working then.",
             "settles": ["outside_availability|x"], "check": True}
    assert fill.need_label(None, check) == ("ⓘ", "Check")
    assert fill.top_words(None, ev, check)[-1] == "ⓘ Check: Ash R. isn't working then."
    missing = {**check, "replaces": "", "check": False}
    assert fill.need_label(None, missing)[1] == "No instructor"
    # need_of says which: a hit that is only a check is a check.
    hits = [{"key": "outside_availability|x", "rule_id": "outside_availability", "severity": "check",
             "event_ids": ["x"], "subject": "Ash Ridge"}]
    from .conftest import ev as booking
    from .conftest import person, staff_df
    staff = staff_df(person("ash-ridge", name="Ash Ridge"))
    row = booking("AR - Morning Group", start="2026-12-17 09:00", end="2026-12-17 10:00", staff=["ash-ridge"],
                  event_id="x")
    found = [n for n in fixes.need_of(row, hits, staff=staff) if n["settles"] == ["outside_availability|x"]]
    assert found and all(n["check"] for n in found)
