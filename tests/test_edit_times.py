"""Change this booking suggests only times that work (refinement 13, cp2 #28 and #34): a suggested time clears what
the pop-up was opened to fix, keeps everyone inside their usual hours and the booking in its program's time blocks,
and says why; with none that day it says which day to try; moving From moves To with it; the pop-up's top line
names what it was opened to fix; its footer keeps its buttons on screen and says what a save did in one short line.
Invented data only: the committed sample, its clock pinned to Tuesday, December 8, 2026 at 7 AM (so the sample's
Wednesday-to-Saturday blocks over their limit are still to come), data/raw/ pointed at an empty folder. Bookings
and people are found by what they are, never by their invented names or by counts of the whole sample."""
from __future__ import annotations

from datetime import date, datetime, time

import pandas as pd
import pytest

from roundup import assistant, data, planning, rules, store, ui
from roundup import config as C
from roundup.views import edit

PM = "Program manager"
TODAY = date(2026, 12, 8)
NOW = datetime(2026, 12, 8, 7, 0)


@pytest.fixture(scope="module")
def ctx():
    with pytest.MonkeyPatch.context() as m:
        m.setattr(data, "mountain_now", lambda: NOW)
        m.setattr(data, "mountain_today", lambda: TODAY)
        db = store.Store.open("sample")
        snap, violations, attention, plans = ui.load_planned("sample", PM, db)
        yield ui.Context(snap, violations, attention, ui.View(role=PM), TODAY, db, plans, db.version())


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


def _prop(ev: dict) -> assistant.Proposed:
    return assistant.Proposed(pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"]), ev["title"], ev["event_id"],
                              ev["event_type"])


def _on_it(ctx, ev: dict) -> tuple[list[str], list[tuple[str, str]]]:
    return edit.current(ctx, ev, "staff"), [("room", r) for r in ev["rooms"]]


def _movable(ctx, ev) -> bool:
    return (ev is not None and ev["source"] == "outlook" and edit.can_change(ctx, ev)
            and edit.fields_for(ev)["when"] == edit.EDITS and bool(edit.current(ctx, ev, "staff")))


def _block_hit(ctx) -> tuple[dict, dict]:
    """A block over its limit still to come, and the Outlook booking in it to move: the last in booking order that
    Roundup can move (rules.check_block_capacity lists them so; Conflicts' "Move it" opens on it)."""
    v = ctx.violations
    hits = v[(v["rule_id"] == "block_capacity") & (v["severity"] == "conflict")].sort_values("date")
    for hit in hits.to_dict("records"):
        for eid in reversed(list(hit["event_ids"])):
            ev = ctx.by_id.get(eid)
            if _movable(ctx, ev) and pd.Timestamp(ev["start"]) > pd.Timestamp(NOW):
                return hit, ev
    raise AssertionError("the sample plants blocks over their limit after Tue Dec 8")


def _block_of(hit: dict, day: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    [b] = [b for b in C.REC_BLOCKS if b["label"] == hit["subject"]]
    return pd.Timestamp.combine(day, b["start"]), pd.Timestamp.combine(day, b["end"])


@pytest.fixture(scope="module")
def block_case(ctx):
    with pytest.MonkeyPatch.context() as m:
        m.setattr(data, "mountain_now", lambda: NOW)
        m.setattr(data, "mountain_today", lambda: TODAY)
        hit, ev = _block_hit(ctx)
        staff, rooms = _on_it(ctx, ev)
        look = edit.look_for_times(ctx, ev, _prop(ev), staff, rooms, rule="block_capacity")
        yield hit, ev, look


# ---------------------------------------------------------------------------
# a. For a block over its limit, no suggested time is in that block on that day
# ---------------------------------------------------------------------------
def test_a_block_over_its_limit_gets_times_outside_that_block(ctx, block_case):
    hit, ev, look = block_case
    assert look.times, "a booking in a block over its limit gets somewhere else to go"
    assert len(look.times) <= edit.SUGGESTED
    day = pd.Timestamp(hit["date"]).date()
    lo, hi = _block_of(hit, day)
    for s in look.times:
        assert not (s.day == day and rules.overlaps(s.start, s.end, lo, hi)), s
        assert s.end - s.start == pd.Timestamp(ev["end"]) - pd.Timestamp(ev["start"])  # it keeps its length
        assert s.start > pd.Timestamp(NOW) and s.start.minute % 15 == 0
    # The soonest first: on the day shown, then the days after it.
    assert [s.start for s in look.times] == sorted(s.start for s in look.times)


def test_a_suggested_time_leaves_no_hit_of_that_rule_and_nothing_new_on_the_booking(ctx, block_case):
    hit, ev, look = block_case
    eid = ev["event_id"]
    for s in look.times:
        move = {"event_id": eid, "kind": planning.MOVE, "value": planning.span_text(s.start, s.end),
                "replaces": planning.span_text(pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"]))}
        found = edit.judge(ctx, ev, [move])
        assert "Too many programs in one time block" in found["fixes"], s
        new = found["new"]
        on = new[new["event_ids"].map(lambda ids: eid in ids)] if not new.empty else new
        assert on.empty or not on["severity"].isin(("conflict", "check")).any(), (s, on["rule"].tolist())


def test_a_suggested_time_sits_in_the_programs_time_blocks(ctx, block_case):
    _hit, ev, look = block_case
    windows = edit.block_windows(ev)
    assert windows, "a Recreation program has time blocks"
    for s in look.times:
        assert any(a <= s.start.time() and s.end.time() <= b for a, b in windows), s
    assert edit.block_windows({**ev, "program_code": "", "title": "Staff meeting"}) is None  # no blocks: no test
    assert edit.block_windows({**ev, "source": "school_district"}) is None  # it sets its own times


# ---------------------------------------------------------------------------
# b. No suggested time puts someone on the booking outside their usual hours
# ---------------------------------------------------------------------------
def _ends_with_their_day(ctx) -> dict:
    """An Outlook lesson still to come whose one instructor's usual hours end when it ends: a time later that day
    would be outside them."""
    for ev in ctx.snap.events.sort_values(["start", "title"]).to_dict("records"):
        if not _movable(ctx, ev) or ev["event_type"] not in C.PROGRAM_EVENT_TYPES:
            continue
        staff = edit.current(ctx, ev, "staff")
        if len(staff) != 1 or pd.Timestamp(ev["start"]) <= pd.Timestamp(NOW):
            continue
        hours = planning.hours_on(ctx.plans, staff[0], pd.Timestamp(ev["start"]).date())
        if hours and any(b == pd.Timestamp(ev["end"]).time() for _a, b in hours):
            return ev
    raise AssertionError("the sample has a lesson that ends when its instructor's day does")


def test_b_no_suggested_time_is_outside_anyones_usual_hours(ctx, block_case):
    for ev in (_ends_with_their_day(ctx), block_case[1]):
        staff, rooms = _on_it(ctx, ev)
        times = edit.suggested(ctx, ev, _prop(ev), staff, rooms)
        assert times
        for s, e in times:
            for sid in staff:
                assert planning.available(ctx.plans, sid, s, e) is not False, (ev["title"], s, sid)


def test_b_someone_with_no_hours_on_file_is_not_judged(monkeypatch):
    class _Ctx:
        plans = planning.Plans()
    said = {"pat": False, "ash": True, "sam": None}  # outside their hours, inside them, nothing on file
    monkeypatch.setattr(planning, "available", lambda plans, sid, s, e: said[sid])
    wed = pd.Timestamp("2026-12-09 12:00")
    later = wed + pd.Timedelta(hours=1)
    assert edit._in_hours(_Ctx(), ["ash", "sam"], wed, later) is True
    assert edit._in_hours(_Ctx(), ["ash", "pat"], wed, later) is False


# ---------------------------------------------------------------------------
# c. Each suggestion has its reason, starting "Clears"
# ---------------------------------------------------------------------------
def test_c_each_suggestion_says_what_it_clears_and_who_is_free(ctx, block_case):
    hit, ev, look = block_case
    block = hit["subject"].split("–")[0].strip()
    staff, rooms = _on_it(ctx, ev)
    for s in look.times:
        assert s.reason.startswith(f"Clears the {block} block"), s.reason
        assert all(f"{ui.name_or_someone(ctx, p)}" in s.reason for p in staff)
        assert all(ctx.resource_name(r) in s.reason for _k, r in rooms)
        assert "free" in s.reason
    # The same through suggested(), which the pop-up calls: (start, end) pairs, each with its reason.
    times = edit.suggested(ctx, ev, _prop(ev), staff, rooms, rule="block_capacity")
    assert [tuple(t) for t in times] == [tuple(t) for t in look.times]
    assert all(t.reason.startswith("Clears") for t in times)


def test_c_the_words_for_what_a_time_clears():
    assert edit._cleared_words({"rule_id": "block_capacity", "subject": "12:45–2:00 PM"}) == "Clears the 12:45 block"
    assert edit._cleared_words({"rule_id": "staff_double_booked", "subject": "Pat Example"}) == \
        "Clears Pat E.'s double-booking"
    assert edit._cleared_words({"rule_id": "room_double_booked", "subject": "MPR2"}) == "Clears MPR2's double-booking"
    assert edit._cleared_words({"rule_id": "weekdays_only", "subject": "PS"}).startswith("Clears: ")
    lunch = {"rule_id": "time_blocks", "subject": "PB", "message": "x overlaps the 12:00–12:30 PM lunch block."}
    assert edit._cleared_words(lunch) == "Clears the lunch block"
    off = {"rule_id": "time_blocks", "subject": "PB", "message": "x doesn't line up with the Recreation time blocks."}
    assert edit._still_words(off) == "\u24d8 Still a check: its length doesn't fit a time block"


def _lunch_hit(ctx) -> dict:
    """A booking still to come whose conflict is the lunch block and whose length fits no block (a 30-minute lesson
    in 75-minute blocks): no time can line it up, so every time that clears the conflict leaves a check."""
    v = ctx.violations
    hits = v[(v["rule_id"] == "time_blocks") & (v["severity"] == "conflict")
             & v["message"].str.contains("lunch block", regex=False)]
    for hit in hits.to_dict("records"):
        for eid in hit["event_ids"]:
            ev = ctx.by_id.get(eid)
            if not _movable(ctx, ev) or pd.Timestamp(ev["start"]) <= pd.Timestamp(NOW):
                continue
            length = pd.Timestamp(ev["end"]) - pd.Timestamp(ev["start"])
            windows = edit.block_windows(ev) or []
            if windows and not any(pd.Timestamp.combine(TODAY, b) - pd.Timestamp.combine(TODAY, a) == length
                                   for a, b in windows):
                return ev
    pytest.skip("no lunch-block booking of a length no block has in the committed sample")


def test_c_a_time_that_turns_the_conflict_into_a_check_is_offered_and_says_so(ctx):
    ev = _lunch_hit(ctx)
    staff, rooms = _on_it(ctx, ev)
    look = edit.look_for_times(ctx, ev, _prop(ev), staff, rooms, rule="time_blocks")
    assert look.times, "a time out of the lunch block, inside usual hours, is offered"
    for t in look.times:
        assert t.reason.startswith("Clears the lunch block")
        assert t.reason.endswith("\u24d8 Still a check: its length doesn't fit a time block")
        lunch = pd.Timestamp.combine(t.day, time(12, 0)), pd.Timestamp.combine(t.day, time(12, 30))
        assert not assistant._overlaps(t.start, t.end, *lunch)


def test_c_times_that_clear_it_outright_come_before_ones_that_leave_a_check():
    day = date(2026, 12, 10)
    at = lambda h: edit.Suggestion(pd.Timestamp(f"{day} {h}"), pd.Timestamp(f"{day} {h}") + pd.Timedelta("30min"),
                                   h)
    look = edit._with_partial([at("15:45")], [at("09:00"), at("10:30"), at("12:45")], day, 3, True, False)
    assert [t.reason for t in look.times] == ["09:00", "10:30", "15:45"]   # the clear one kept, soonest first
    assert [t.reason for t in edit._with_partial([at("09:00")] * 3, [at("08:00")], day, 3, True, False).times] \
        == ["09:00"] * 3


# ---------------------------------------------------------------------------
# d. With no time that day: "No time on <day> clears it." and the next day that has one
# ---------------------------------------------------------------------------
def test_d_no_time_that_day_names_the_next_day_that_has_one(ctx, block_case, monkeypatch):
    hit, ev, _look = block_case
    day = pd.Timestamp(ev["start"]).date()
    starts = edit._starts
    monkeypatch.setattr(edit, "_starts", lambda e, d, length: [] if d == day else starts(e, d, length))
    staff, rooms = _on_it(ctx, ev)
    look = edit.look_for_times(ctx, ev, _prop(ev), staff, rooms, rule="block_capacity")
    assert look.on_day == [] and look.times and look.next_day is not None and look.next_day > day
    assert look.next_day == look.times[0].day
    words = edit.no_time_words(look)
    assert words.startswith(f"No time on {day:%a} clears it.")
    assert words.endswith(f"Try {look.next_day:%a %b} {look.next_day.day}.")


def test_d_the_words_when_nothing_is_found_or_the_look_stopped():
    thu, fri = date(2026, 12, 10), date(2026, 12, 11)
    found = edit.Suggestion(pd.Timestamp("2026-12-11 12:45"), pd.Timestamp("2026-12-11 14:00"), "Clears the x block")
    assert edit.no_time_words(edit.Look([found], thu, fri, clears=True)) == "No time on Thu clears it. Try Fri Dec 11."
    assert edit.no_time_words(edit.Look([], thu, None, clears=True, capped=True)) == \
        "No time on Thu clears it. Pick another day to look further."
    none = edit.no_time_words(edit.Look([], thu, None, clears=True))
    assert none.startswith("No time on Thu clears it. Nor does any of the 7 days after it")
    assert edit.no_time_words(edit.Look([], thu, None)).startswith("No other time on Thu works for everyone on it.")
    s, e = found  # still unpacks as a (start, end) pair
    assert (s, e, found.day, found.reason) == (found.start, found.end, fri, "Clears the x block")


# ---------------------------------------------------------------------------
# e. When: moving From moves To by the same amount; To is never before From
# ---------------------------------------------------------------------------
def test_e_to_follows_from_and_is_never_before_it():
    assert edit.follow_to(time(9, 0), time(10, 15), time(10, 0)) == time(11, 15)   # an hour later, an hour later
    assert edit.follow_to(time(9, 0), time(10, 15), time(8, 30)) == time(9, 45)    # earlier too
    assert edit.follow_to(time(9, 0), time(10, 15), time(23, 0)) == time(23, 45)   # never past the last time
    assert edit.follow_to(time(9, 0), time(10, 15), time(23, 30)) == time(23, 45)
    assert edit.follow_to(time(10, 0), time(9, 0), time(11, 0)) == time(11, 15)    # a To before From: a quarter hour
    opts = edit._time_options()
    later = edit.to_options(opts, time(10, 30))
    assert later[0] == time(10, 45) and all(t > time(10, 30) for t in later)


# ---------------------------------------------------------------------------
# f. open_edit(why=...) shows that line on top
# ---------------------------------------------------------------------------
def test_f_open_edit_keeps_what_it_was_opened_to_fix(monkeypatch):
    import streamlit as st
    seen: dict = {}
    monkeypatch.setattr(st, "session_state", seen, raising=False)
    edit.open_edit("e1", field="when", page="conflicts", why="Too many programs in the 10:30 AM block",
                   rule="block_capacity")
    assert seen[edit.EDIT]["why"] == "Too many programs in the 10:30 AM block"
    assert seen[edit.EDIT]["rule"] == "block_capacity" and seen[edit.EDIT]["field"] == "when"
    edit.open_edit("e1", field="when", page="conflicts")  # the callers that pass no why still work
    assert seen[edit.EDIT]["why"] == "" and seen[edit.EDIT]["rule"] == ""


def test_f_the_top_line_marks_a_conflict_and_says_nothing_without_a_why(ctx, block_case):
    hit, ev, _look = block_case
    line = edit.top_line(ctx, ev, "too many programs in the 10:30 AM block", "block_capacity")
    assert line == "⚠︎ Conflict: too many programs in the 10:30 AM block."
    assert edit.top_line(ctx, ev, "") == ""
    assert edit.top_line(ctx, ev, "ⓘ Check: outside the program's time blocks.") == \
        "ⓘ Check: outside the program's time blocks."


# ---------------------------------------------------------------------------
# The grid's lanes and a phone's list say what else someone would be on then
# ---------------------------------------------------------------------------
def _two_on_one_day(ctx) -> tuple[dict, dict]:
    """Two timed Outlook programs still to come, the same instructor on both, the same day, not at the same time."""
    evs = ctx.snap.events
    evs = evs[(evs["source"] == "outlook") & evs["event_type"].isin(C.PROGRAM_EVENT_TYPES) & ~evs["all_day"]
              & (evs["start"] > pd.Timestamp(NOW)) & (evs["status"] == "confirmed")].sort_values("start")
    seen: dict = {}
    for ev in evs.to_dict("records"):
        for sid in edit._not_volunteers(ctx, ev["staff"]):
            key = (sid, pd.Timestamp(ev["start"]).date())
            other = seen.get(key)
            if other is not None and not rules.overlaps(other["start"], other["end"], ev["start"], ev["end"]) \
                    and _movable(ctx, other):
                return other, ev
            seen.setdefault(key, ev)
    raise AssertionError("someone in the sample teaches twice in one day")


def test_a_lane_says_on_this_booking_and_what_else_they_are_on_then(ctx):
    a, b = _two_on_one_day(ctx)
    prop = assistant.Proposed(pd.Timestamp(b["start"]), pd.Timestamp(b["start"]) + (a["end"] - a["start"]),
                              a["title"], a["event_id"], a["event_type"])
    staff = [s for s in edit.current(ctx, a, "staff") if s in b["staff"]]
    grid, _n, rows, busy = edit.assistant_html(ctx, a, prop, staff, [])
    assert busy >= 1
    words = edit.clash_words(ctx, rows[0], prop, assistant._identity(prop, ctx.snap.events))
    assert words.startswith("On this booking · also on ") and words.endswith(" then")
    assert words in grid and "⚠︎" in grid
    listed = edit.busy_html(ctx, a, prop, staff, [])
    assert words in listed and "Who is on what then" in listed
    # At its own time nobody clashes, and the lane keeps its usual words.
    assert edit.clash_words(ctx, rows[0], _prop(a), assistant._identity(_prop(a), ctx.snap.events)) == ""


def test_on_a_phone_the_suggestions_come_before_a_list_and_there_is_no_grid(ctx, block_case, monkeypatch):
    import streamlit as st
    _hit, ev, _look = block_case
    drawn: list[str] = []
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    monkeypatch.setattr(st, "markdown", lambda body, *a, **k: drawn.append(str(body)))
    monkeypatch.setattr(st, "html", lambda body, *a, **k: None)
    monkeypatch.setattr(st, "button", lambda label, *a, **k: drawn.append(f"button:{label}"))
    staff, rooms = _on_it(ctx, ev)
    edit.assistant_panel(ctx, ev, _prop(ev), staff, rooms, rule="block_capacity")
    text = "\n".join(drawn)
    assert "rb-dp-grid" not in text and "rb-ed-slot" not in text  # no grid on a phone
    first_time = next(i for i, w in enumerate(drawn) if w.startswith("button:"))
    busy = next(i for i, w in enumerate(drawn) if "Who is on what then" in w)
    assert drawn.index(next(w for w in drawn if "Suggested times" in w)) < first_time < busy


# ---------------------------------------------------------------------------
# The footer: on screen at the pop-up's bottom, and the done line short
# ---------------------------------------------------------------------------
def test_the_footer_stays_on_screen_like_fill_this_bookings():
    css = edit.CSS
    assert '[data-testid="stLayoutWrapper"]:has(> .st-key-rb_edit_footer) { position: sticky;' in css
    assert ".st-key-rb_edit_footer { background: var(--rb-card, #fff);" in css
    assert "<" not in css  # Streamlit's sanitizer drops a style block with one


def test_the_footer_covers_the_grid_scrolling_under_it():
    """The grid's names and bars (day_panel's CSS, z-index up to 5) never show through the footer: its z-index is
    above every one of theirs, so a long done line never sits on a lane's words."""
    import re

    from roundup.views import day_panel
    footer = re.search(r':has\(> \.st-key-rb_edit_footer\) \{[^}]*z-index:\s*(\d+)', edit.CSS)
    assert footer, "the footer has a z-index"
    grid = [int(z) for z in re.findall(r"z-index:\s*(\d+)", day_panel.CSS + edit.CSS.split("[data-testid")[0])]
    assert int(footer.group(1)) > max(grid)


def test_a_move_saved_in_the_pop_up_says_it_short(ctx):
    assert edit.short_words(ctx, {"kind": planning.MOVE, "value": "2026-12-10T12:45/2026-12-10T14:00",
                                  "replaces": ""}) == f"Moved to Thu{ui.NBSP}12:45 PM"  # the day and its time on one line
    assert edit.dialog_where("e1") == f"{ui.wkey('eddlg', 'e1')}-said"


# ---------------------------------------------------------------------------
# In the running app (AppTest): the pop-up opened from a block over its limit, as Conflicts' "Move it" opens it
# ---------------------------------------------------------------------------
@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    yield
    store.reset_demo_store()


WHY = "Move it to another time: too many programs in the block"


def _open_moving(monkeypatch, ev: dict, why: str = WHY):
    from .test_pages import errors, open_as
    at = open_as(monkeypatch, "conflicts", PM, {"day": pd.Timestamp(ev["start"]).date().isoformat()},
                 _rb_edit={"event_id": ev["event_id"], "page": "conflicts", "field": "when", "start": "", "end": "",
                           "why": why, "rule": "block_capacity"})
    assert errors(at) == []
    [box] = list(at.get("dialog"))
    assert str(box.proto.dialog.title) == "Change this booking"
    return at, box


def test_the_pop_up_says_what_it_was_opened_to_fix_on_top_and_suggests_times_that_clear_it(monkeypatch, app, ctx,
                                                                                              block_case):
    hit, ev, look = block_case
    at, box = _open_moving(monkeypatch, ev)
    said = [m.value for m in box.markdown]
    top = next(i for i, w in enumerate(said) if "rb-ed-top" in w)
    assert "⚠︎ Conflict:" in said[top].replace(ui.NBSP, " ")
    assert "too many programs in the block." in said[top].replace(ui.NBSP, " ")
    assert top < next(i for i, w in enumerate(said) if "rb-ed-head" in w)  # first, before the fields
    labels = [b.label for b in box.button]
    for s in look.times:
        assert ui.keep_times(edit._when_label(s, look.day)) in labels
    reasons = [w for w in said if "rb-ed-reason" in w]
    assert len(reasons) == len(look.times) and all("Clears the" in w for w in reasons)
    # The footer: Cancel, and nothing to save until something changes.
    assert "Cancel" in labels and "Publish" not in labels


def test_from_moves_to_in_the_pop_up_and_a_suggestion_saves_with_a_short_done_line(monkeypatch, app, ctx,
                                                                                   block_case):
    from .test_pages import errors
    hit, ev, look = block_case
    at, box = _open_moving(monkeypatch, ev)
    eid = ev["event_id"]
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    later = (start + pd.Timedelta(hours=1)).time()
    box.selectbox(key=edit.wkey(eid, "dlg", "from")).set_value(later).run()
    assert errors(at) == []
    [box] = list(at.get("dialog"))
    to = box.selectbox(key=edit.wkey(eid, "dlg", "to"))
    assert to.value == (end + pd.Timedelta(hours=1)).time()
    assert to.options[0] == edit._fmt_time((start + pd.Timedelta(hours=1, minutes=15)).time())  # only after From
    # The first suggestion fills in Day, From and To; Publish saves it; the footer says it in one short line.
    first = look.times[0]
    next(b for b in box.button if b.label == ui.keep_times(edit._when_label(first, look.day))).click().run()
    [box] = list(at.get("dialog"))
    assert box.selectbox(key=edit.wkey(eid, "dlg", "from")).value == first.start.time()
    assert box.selectbox(key=edit.wkey(eid, "dlg", "to")).value == first.end.time()
    said = " ".join(m.value for m in box.markdown)
    assert "What it would break: nothing Roundup checks" in said  # a suggestion never breaks a rule
    next(b for b in box.button if b.label == "Publish").click().run()
    assert errors(at) == []
    [box] = list(at.get("dialog"))
    said = " ".join(m.value for m in box.markdown)
    assert ui.keep_together(f"Moved to {first.start:%a}{ui.NBSP}{rules.fmt_time(first.start)}.") in said
    assert "Undo" in [b.label for b in box.button]
    db = store.shared_demo_store(day=TODAY.isoformat())
    moves = db.rows("assignments", event_id=eid)
    assert moves.iloc[-1]["value"] == planning.span_text(first.start, first.end)


# ---------------------------------------------------------------------------
# A hit already there, made smaller by the move, is not something the move breaks
# ---------------------------------------------------------------------------
def _hit(rule_id, subject, day, ids, severity="conflict"):
    return {"key": f"{rule_id}|{subject}|{day}|{','.join(ids)}", "rule_id": rule_id, "rule": rule_id, "date": day,
            "event_ids": tuple(ids), "subject": subject, "message": "", "severity": severity}


def test_a_block_left_with_one_booking_fewer_is_not_a_new_break():
    day = date(2026, 12, 9)
    before = pd.DataFrame([_hit("block_capacity", "12:45–2:00 PM", day, ["a", "b", "c", "d"])])
    smaller = _hit("block_capacity", "12:45–2:00 PM", day, ["a", "b", "c"])
    elsewhere = _hit("block_capacity", "10:30–11:45 AM", day, ["d", "x", "y"])
    worse = _hit("room_double_booked", "MPR2", day, ["a", "b"])
    new = pd.DataFrame([smaller, elsewhere, worse])
    kept = edit.really_new(new, before)
    assert kept["subject"].tolist() == ["10:30–11:45 AM", "MPR2"]
    # A check that became a conflict is new; a quiet hit never is.
    checked = pd.DataFrame([_hit("block_capacity", "12:45–2:00 PM", day, ["a", "b", "c", "d"], "check")])
    assert len(edit.really_new(pd.DataFrame([smaller]), checked)) == 1
    assert edit.really_new(pd.DataFrame([{**elsewhere, "severity": "approved"}]), before).empty


def _crowded_block(ctx) -> tuple[dict, dict]:
    """A block over its limit by two or more, still to come, and a booking in it Roundup can move: moving it out
    leaves the block over its limit with the others (a hit on fewer bookings, a new key)."""
    v = ctx.violations
    hits = v[(v["rule_id"] == "block_capacity") & (v["severity"] == "conflict")].sort_values("date")
    for hit in hits.to_dict("records"):
        if len(hit["event_ids"]) < 4:
            continue
        for eid in reversed(list(hit["event_ids"])):
            ev = ctx.by_id.get(eid)
            if ev is not None and edit.can_change(ctx, ev) and edit.fields_for(ev)["when"] == edit.EDITS \
                    and pd.Timestamp(ev["start"]) > pd.Timestamp(NOW):
                return hit, ev
    pytest.skip("no block over its limit by two in the committed sample")


def test_a_time_out_of_a_crowded_block_can_be_published(ctx):
    hit, ev = _crowded_block(ctx)
    staff, rooms = edit.current(ctx, ev, "staff"), [("room", r) for r in ev["rooms"]]
    look = edit.look_for_times(ctx, ev, _prop(ev), staff, rooms, rule="block_capacity")
    assert look.times, "a booking in a crowded block gets somewhere else to go"
    for s in look.times:
        move = {"event_id": ev["event_id"], "kind": planning.MOVE, "value": planning.span_text(s.start, s.end),
                "replaces": planning.span_text(pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"]))}
        found = edit.judge(ctx, ev, [move])
        assert found["conflict"] is False, (s, found["new"][["rule", "subject"]].values.tolist())
        assert edit.save_choices(True, True, found["conflict"]) == ("publish", "draft")
