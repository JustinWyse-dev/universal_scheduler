"""Change this booking in the running app (AppTest): Details' rows open their control in place for a program manager
and Leadership; a staff member sees Details as before; the pop-up opens from Details, from a Calendar drop and from
Assignments → Duties; Publish moves the card, which then carries "Changed in Roundup". Invented data only: the
committed sample, data/raw/ pointed at an empty folder, the clock pinned to Wednesday, December 16, 2026 at 7 AM.
Bookings and people are found by what they are, never by their invented names."""
from __future__ import annotations

from datetime import date, datetime, time

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, planning, store, ui
from roundup.views import calendar_view, edit

from .test_pages import errors, open_as

PM, LEAD, STAFF = "Program manager", "Leadership", "Staff member"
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
    store.reset_demo_store()


def _db() -> store.Store:
    """The store every visitor shares in sample mode (ui.open_store), where the pages save."""
    return store.shared_demo_store(day=TODAY.isoformat())  # noqa: the one place it is opened


def _planned(role: str = PM) -> ui.Context:
    db = _db()
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role), TODAY, db, plans, db.version())


def _lesson(ctx: ui.Context) -> dict:
    """An Outlook lesson later today or after, with someone teaching it, whose time Roundup can change."""
    for ev in ctx.snap.events.sort_values(["start", "title"]).to_dict("records"):
        if (ev["source"] == "outlook" and ev["event_type"] in C.PROGRAM_EVENT_TYPES and not ev["all_day"]
                and pd.Timestamp(ev["start"]) > pd.Timestamp(NOW) and ev["status"] == "confirmed"
                and edit.can_change(ctx, ev) and ctx.status(ev).key == "ready"
                and len([s for s in ev["staff"] if s not in ctx.volunteer_ids]) == 1):
            return ev
    raise AssertionError("the sample has a ready Outlook lesson with one instructor after the clock")


def _dialogs(at) -> list:
    return list(at.get("dialog"))


def _title(box) -> str:
    return str(box.proto.dialog.title)


def _details(ev: dict) -> dict:
    return {"_rb_dialog": {"ids": [ev["event_id"]], "page": "calendar", "heading": ""}}


def _row_key(ev: dict, field: str) -> str:
    return f"edrow-{ui.wkey('edrow', 'dlg|' + ev['event_id'], field)}"


def test_each_field_row_is_a_button_for_a_program_manager_and_leadership(monkeypatch):
    ctx = _planned()
    ev = _lesson(ctx)
    for role in (PM, LEAD):
        at = open_as(monkeypatch, "calendar", role, {"day": TODAY.isoformat()}, **_details(ev))
        assert errors(at) == []
        [box] = _dialogs(at)
        assert _title(box) == "Details"
        for field in ("when", "where", "staff"):
            b = box.button(key=_row_key(ev, field))
            assert b.proto.icon == ":material/edit:"
        assert "Change this booking" in [b.label for b in box.button]


def test_a_staff_member_sees_details_as_before(monkeypatch):
    ctx = _planned(STAFF)
    ev = _lesson(_planned())
    at = open_as(monkeypatch, "calendar", STAFF, {"day": TODAY.isoformat()}, **_details(ev))
    assert errors(at) == []
    boxes = _dialogs(at)
    if boxes:
        labels = [b.label for b in boxes[0].button]
        assert "Change this booking" not in labels
        assert not any(str(b.key or "").startswith("edrow-") for b in boxes[0].button)
    del ctx


def test_when_opens_in_place_and_publish_moves_the_card_with_the_mark(monkeypatch):
    ctx = _planned()
    ev = _lesson(ctx)
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()}, **_details(ev))
    [box] = _dialogs(at)
    box.button(key=_row_key(ev, "when")).click().run()
    assert errors(at) == []
    [box] = _dialogs(at)
    start = pd.Timestamp(ev["start"])
    later = (start + pd.Timedelta(hours=1)).time()
    end = (pd.Timestamp(ev["end"]) + pd.Timedelta(hours=1)).time()
    # Moving From moves To with it (cp2 #28): the booking keeps its length.
    box.selectbox(key=edit.wkey(ev["event_id"], "in", "from")).set_value(later).run()
    assert errors(at) == []
    [box] = _dialogs(at)
    assert box.selectbox(key=edit.wkey(ev["event_id"], "in", "to")).value == end
    said = " ".join(m.value for m in box.markdown)
    assert "What it would break" in said
    pub = [b for b in box.button if b.label == "Publish"]
    assert pub, [b.label for b in box.button]
    pub[0].click().run()
    assert errors(at) == []
    db = _db()
    rows = db.rows("assignments", event_id=ev["event_id"])
    moves = rows[rows["kind"] == planning.MOVE]
    assert len(moves) == 1 and moves.iloc[0]["status"] == "published"
    assert moves.iloc[0]["value"] == planning.span_text(pd.Timestamp.combine(start.date(), later),
                                                       pd.Timestamp.combine(start.date(), end))
    [box] = _dialogs(at)
    said = " ".join(m.value for m in box.markdown)
    assert "Changed:" in said and "Change it in Outlook too." in said
    assert "Undo" in [b.label for b in box.button]
    after = _planned()
    moved = after.by_id[ev["event_id"]]
    assert pd.Timestamp(moved["start"]).time() == later
    assert planning.is_changed(moved)
    fc = calendar_view._fc_event(moved, after, False, ui.pal(), "Week")
    assert "rb-changed" in fc["classNames"]


def test_change_this_booking_opens_the_pop_up_with_the_assistant(monkeypatch):
    ctx = _planned()
    ev = _lesson(ctx)
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()}, **_details(ev))
    [box] = _dialogs(at)
    next(b for b in box.button if b.label == "Change this booking").click().run()
    assert errors(at) == []
    [box] = _dialogs(at)
    assert _title(box) == "Change this booking"
    text = " ".join(m.value for m in box.markdown)
    assert "Everyone" in text and "Suggested times" in text
    assert "rb-ed-slot" in text  # the grid's top row moves the time there
    assert [s.label for s in box.selectbox][:2] == ["From", "To"]


def test_a_calendar_drop_opens_the_pop_up_with_the_new_time_and_saves_nothing(monkeypatch):
    ctx = _planned()
    ev = _lesson(ctx)
    start = pd.Timestamp(ev["start"]) + pd.Timedelta(hours=2)
    end = pd.Timestamp(ev["end"]) + pd.Timedelta(hours=2)
    state = {"callback": "eventChange",
             "eventChange": {"event": {"id": ev["event_id"], "start": f"{start:%Y-%m-%dT%H:%M:%S}Z",
                                       "end": f"{end:%Y-%m-%dT%H:%M:%S}Z"}}}
    import streamlit as st
    seen = {}
    with monkeypatch.context() as m:
        m.setattr(st, "session_state", seen, raising=False)
        calendar_view._handle_click(state, {})
    assert seen[edit.EDIT]["event_id"] == ev["event_id"]
    assert seen[edit.EDIT]["field"] == "when"
    before = len(_db().rows("assignments"))
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()},
                 _rb_edit={"event_id": ev["event_id"], "page": "calendar", "field": "when",
                           "start": f"{start:%Y-%m-%dT%H:%M:%S}Z", "end": f"{end:%Y-%m-%dT%H:%M:%S}Z"})
    assert errors(at) == []
    [box] = _dialogs(at)
    assert _title(box) == "Change this booking"
    assert box.selectbox(key=edit.wkey(ev["event_id"], "dlg", "from")).value == start.time()
    assert box.selectbox(key=edit.wkey(ev["event_id"], "dlg", "to")).value == end.time()
    assert len(_db().rows("assignments")) == before  # nothing saved on the drop


def test_a_duty_changes_from_assignments(monkeypatch):
    db = _db()
    duties = db.rows("duties")
    d = duties[duties["day"].astype(str) >= TODAY.isoformat()].iloc[0]
    at = open_as(monkeypatch, "assign", PM, {"day": TODAY.isoformat()},
                 _rb_edit={"event_id": f"duty-{int(d['id'])}", "page": "assign", "field": "", "start": "", "end": ""})
    assert errors(at) == []
    [box] = _dialogs(at)
    assert _title(box) == "Change this booking"
    box.text_input(key=edit.wkey(f"duty-{int(d['id'])}", "dlg", "place")).input("Sample barn aisle").run()
    [box] = _dialogs(at)
    save = [b for b in box.button if b.label in ("Publish", "Save", "Save as a draft")]
    assert save
    save[0].click().run()
    assert errors(at) == []
    assert _db().get("duties", int(d["id"]))["location"] == "Sample barn aisle"


def test_week_view_asks_for_day_clicks_and_drops_for_a_planner():
    ctx = _planned()
    ev = _lesson(ctx)
    fc = [calendar_view._fc_event(ev, ctx, False, ui.pal(), "Week")]
    assert calendar_view.drag_events(fc, ctx, "Week")[0].get("editable") is True
    staff = _planned(STAFF)
    assert calendar_view.drag_events(fc, staff, "Week")[0].get("editable") is None
    assert calendar_view.drag_events(fc, ctx, "Agenda")[0].get("editable") is None
    opts = calendar_view._options(ctx, "Week", TODAY)
    assert opts["editable"] is False and opts["snapDuration"] == "00:15:00"


def test_the_people_list_never_offers_a_volunteer():
    ctx = _planned()
    ev = _lesson(ctx)
    opts = edit._people_options(ctx, ev, edit.current(ctx, ev, "staff"))
    assert opts and not set(opts) & set(ctx.volunteer_ids)
    assert opts[0] in ev["staff"]  # who is on it comes first


def test_on_a_phone_the_grid_shows_the_hours_around_the_booking():
    from roundup import assistant
    ctx = _planned()
    ev = _lesson(ctx)
    prop = assistant.Proposed(pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"]), ev["title"], ev["event_id"],
                              ev["event_type"])
    staff = edit.current(ctx, ev, "staff")
    rooms = [("room", r) for r in ev["rooms"]]
    _, wide, _, _ = edit.assistant_html(ctx, ev, prop, staff, rooms)
    _, narrow, _, _ = edit.assistant_html(ctx, ev, prop, staff, rooms, narrow=True)
    span_h = (pd.Timestamp(ev["end"]).ceil("h") - pd.Timestamp(ev["start"]).floor("h")) / pd.Timedelta(hours=1)
    assert narrow <= (span_h + 4) * 4 and narrow <= wide


def test_a_room_closed_all_day_never_stretches_the_grid_to_midnight(monkeypatch):
    """A closure (or a stay) that fills the day says nothing about which hours to show: the grid keeps the working
    day, as time off all day does (assistant.hours), and draws the closure across it. Before, a room closed all day
    stretched Everyone's day from 12 AM, the booking a sliver in it. And the pop-up names the booking in words."""
    from roundup import assistant
    ctx = _planned()
    ev = _lesson(ctx)
    prop = assistant.Proposed(pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"]), ev["title"], ev["event_id"],
                              ev["event_type"])
    staff = edit.current(ctx, ev, "staff")
    day = pd.Timestamp(prop.start.date())
    whole = assistant.Block("shut", "Closed · floor refinishing", day, day + pd.Timedelta(days=1), "other", "closure")
    part = assistant.Block("early", "Closed early", day + pd.Timedelta(hours=5), day + pd.Timedelta(hours=6), "other",
                           "closure")
    _, plain, _, _ = edit.assistant_html(ctx, ev, prop, staff, [])
    monkeypatch.setattr(edit, "_resource_blocks", lambda *a, **k: [whole])
    grid, closed, _, _ = edit.assistant_html(ctx, ev, prop, staff, [("room", "MPR3")])
    assert closed == plain < 24 * 4 and "Closed · floor refinishing" in grid
    monkeypatch.setattr(edit, "_resource_blocks", lambda *a, **k: [part])
    _, early, _, _ = edit.assistant_html(ctx, ev, prop, staff, [("room", "MPR3")])
    assert early > plain  # a closure for part of the day still shows its hours
    assert edit._fills_the_day(whole, day.date()) and not edit._fills_the_day(part, day.date())


def test_move_it_on_another_booking_opens_on_the_problem_not_on_the_headline():
    """Too many programs in a block: the headline says to move the last in booking order. Move it on that booking
    opens Change this booking on the headline; on another one it opens on the problem itself, never "Move “another
    booking” …" over this one (cp3a #30)."""
    from roundup import clash
    from roundup.views import conflicts
    ctx = _planned()
    hits = ctx.violations[ctx.violations["rule_id"] == "block_capacity"].to_dict("records")
    hit = next(h for h in hits if sum(str(i) in ctx.by_id for i in h["event_ids"]) >= 2)
    ids = [str(i) for i in hit["event_ids"] if str(i) in ctx.by_id]
    head = clash.headline(hit, ctx.by_id)
    assert conflicts.move_why(hit, ctx.by_id[ids[-1]], ctx) == head
    other = conflicts.move_why(hit, ctx.by_id[ids[0]], ctx)
    assert other == f"Too many programs in the {str(hit['subject']).split('–')[0].strip()} block" and "“" not in other


def test_move_it_and_a_drag_open_change_this_booking_saying_what_it_was_opened_to_fix(monkeypatch):
    """Conflicts' Move it passes the conflict's headline and rule (edit.top_line marks it), and so does a Calendar drag
    of a card with an open conflict (calendar_view.drag_whys); a card with none opens with no top line."""
    import streamlit as st

    from roundup import clash
    from roundup.views import conflicts
    ctx = _planned()
    hits = ctx.violations[ctx.violations["severity"] == "conflict"]
    hit = next(h for h in hits.to_dict("records") if any(str(i) in ctx.by_id for i in h["event_ids"]))
    eid = next(str(i) for i in hit["event_ids"] if str(i) in ctx.by_id)
    seen = {}
    with monkeypatch.context() as m:
        m.setattr(st, "session_state", seen, raising=False)
        conflicts._move_it(eid, "conflicts", clash.headline(hit, ctx.by_id), str(hit["rule_id"]))
    assert seen[edit.EDIT]["why"] == clash.headline(hit, ctx.by_id) and seen[edit.EDIT]["rule"] == hit["rule_id"]
    assert edit.top_line(ctx, ctx.by_id[eid], seen[edit.EDIT]["why"], hit["rule_id"]).startswith("⚠︎ Conflict: ")
    hit_ids = {str(i) for ids in ctx.violations["event_ids"] for i in (ids or ())}
    calm = next(e for e in ctx.snap.events["event_id"].astype(str)
                if not hit_ids & {e, *map(str, ctx.twin_pairs.get(e, ()))})
    whys = calendar_view.drag_whys([{"id": eid, "editable": True}, {"id": calm, "editable": True},
                                    {"id": eid + "-not-dragged"}], ctx)
    assert list(whys) == [eid] and whys[eid][0] and whys[eid][1]
    state = {"callback": "eventChange", "eventChange": {"event": {"id": eid, "start": "2026-12-16T15:00:00Z",
                                                                  "end": "2026-12-16T16:00:00Z"}}}
    seen = {}
    with monkeypatch.context() as m:
        m.setattr(st, "session_state", seen, raising=False)
        calendar_view._handle_click(state, {}, None, whys)
    assert seen[edit.EDIT]["why"] == whys[eid][0] and seen[edit.EDIT]["rule"] == whys[eid][1]


def test_move_it_and_fill_it_another_way_say_the_booking_in_words(monkeypatch):
    """The buttons under a conflict's ways to fix it name the booking as the clash above them draws it, "Move it:
    Indoor Climbing · Sample Scout Troop", in their labels and their spoken names, never by its code ("IC - ...", cp3a
    #30)."""
    import streamlit as st

    from roundup import rules, words
    from roundup.views import conflicts
    ctx = _planned()

    def coded(ev: dict) -> bool:
        return words.title(ev, ctx.snap.resources) != str(ev["title"]) and edit.can_change(ctx, ev)

    def bookings(h: dict) -> list:
        return [ctx.by_id[str(i)] for i in h["event_ids"] if str(i) in ctx.by_id
                and ctx.by_id[str(i)]["event_type"] not in ("time off", rules.CLOSURE)]

    hit = next((h for h in ctx.violations.to_dict("records")
                if len(bookings(h)) > 1 and any(coded(e) for e in bookings(h))), None)
    assert hit is not None, "the sample has a conflict between bookings, one of them named by a program code"
    labels, names = [], []
    monkeypatch.setattr(st, "button", lambda label, **k: labels.append(label) or False)
    monkeypatch.setattr(ui, "name_button", lambda key, name: names.append(name))
    conflicts._other_ways(hit, ctx, "h", "conflicts")
    ev = next(e for e in bookings(hit) if coded(e))
    said = ui.title_words(ev, ctx)
    assert f"Move it: {said}" in names, names
    assert any(lab.replace("\\", "") == f"Move it: {said}" for lab in labels), labels
    assert not [w for w in labels + names if str(ev["title"]) in w or rules._short_title(ev) in w], (labels, names)
