"""Home's To do list (roundup/todo.py), shift answers ("Confirm" / "Can't make it", store.confirm_shift)
and where they show (Home, My schedule). Invented data only; the pages run in sample mode with data/raw/
pointed at an empty folder."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from html import unescape
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import avail, data, needs, overview, people, planning, readiness, rules, store, todo, ui
from roundup.store import NotAllowed, Store
from roundup.views import answer, assign

from .conftest import ev, events, person, staff_df
from .test_pages import errors, h1s, run_page

PM, STAFF, LEAD, VOL = "Program manager", "Staff member", "Leadership", "Volunteer"
TODAY = date(2026, 12, 16)          # a Wednesday
NOW = datetime(2026, 12, 16, 7, 0)  # before the day's first lesson


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)   # never the real time of day


def fresh() -> Store:
    """An empty in-memory store (no seed)."""
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def team() -> pd.DataFrame:
    return staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False))


def week() -> pd.DataFrame:
    """Pat's next two weeks, a colleague's lesson, and a group nobody is teaching."""
    return events(
        ev("AR - Early Group", start="2026-12-16 06:00", end="2026-12-16 06:45", staff=["pat-ember"],
           event_id="early"),  # started before NOW: nothing to confirm
        ev("AR - Morning Group", start="2026-12-16 09:00", end="2026-12-16 11:00", staff=["pat-ember"],
           event_id="today"),
        ev("AR - Afternoon Group", start="2026-12-17 12:45", end="2026-12-17 14:00", staff=["pat-ember"],
           event_id="tomorrow"),
        ev("Staff meeting", start="2026-12-17 08:00", end="2026-12-17 08:30", staff=["pat-ember"],
           event_type="meeting", event_id="meeting"),  # a meeting isn't confirmed
        ev("AR - Monday Group", start="2026-12-21 12:45", end="2026-12-21 14:00", staff=["pat-ember"],
           event_id="mon"),
        ev("AR - Tuesday Group", start="2026-12-22 12:45", end="2026-12-22 14:00", staff=["pat-ember"],
           event_id="tue"),
        ev("AR - Sky Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["sky-larch"], event_id="sky"),
        ev("AR - Open Group", start="2026-12-18 09:00", end="2026-12-18 11:00", notes="NOT STAFFED",
           event_id="open"),
    )


def context(db: Store, role: str, staff_id: str = "", programs=(), violations: pd.DataFrame | None = None,
            evs: pd.DataFrame | None = None, staff: pd.DataFrame | None = None) -> ui.Context:
    """What Home hands todo.items: the schedule with the store's plans in it, as `role` sees it."""
    staff = team() if staff is None else staff
    plans = planning.Plans.from_store(db)
    if not store.can(role, "publish"):
        plans = plans.published_only()
    merged = planning.merge(week() if evs is None else evs, plans, staff)
    names = dict(zip(staff["staff_id"], staff["name"]))
    snap = SimpleNamespace(events=merged, staff=staff, mode="sample", window=(None, None))
    view = ui.View(role=role, staff_id=staff_id, staff_name=names.get(staff_id, ""), departments=list(programs))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS) if violations is None
                      else violations, attention=pd.DataFrame(), view=view, default_day=TODAY, store=db, plans=plans)


def titles(found: list[todo.Todo]) -> list[str]:
    return [t.title for t in found]


def ask_for_january(db: Store) -> int:
    return db.add("availability_requests", PM, "Asked Recreation instructors for January", title="January",
                  audience="instructors", department="Recreation", first_day=date(2027, 1, 4),
                  last_day=date(2027, 1, 31), due_day=date(2026, 12, 19), status="open", created_by_role=PM)


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def test_due_dates_are_said_in_words_with_real_plurals():
    assert todo.due_words(TODAY, TODAY) == "due today"
    assert todo.due_words(date(2026, 12, 17), TODAY) == "due tomorrow"
    assert todo.due_words(date(2027, 1, 8), TODAY) == "due Fri Jan 8"
    assert todo.due_words(date(2026, 12, 15), TODAY) == "1 day late"
    assert todo.due_words(date(2026, 12, 14), TODAY) == "2 days late"
    assert [todo.urgency(d, TODAY) for d in (date(2026, 12, 10), TODAY, date(2026, 12, 22), date(2026, 12, 23))] \
        == [0, 0, 1, 2]
    assert todo.headline([]) == "Nothing to do. You're all set."
    info = todo.Todo(key="off", title="Time off on Fri Dec 18 is waiting for approval", info=True)
    assert todo.headline([info]) == "Nothing to do. You're all set."
    work = todo.Todo(key="a", title="Send your availability for January", when="due Sat Dec 19")
    assert todo.headline([work, info]) == ("You have 1 thing to do. First: send your availability for January, "
                                           "due Sat Dec 19.")


# ---------------------------------------------------------------------------
# A staff member's list
# ---------------------------------------------------------------------------
def test_a_staff_member_is_asked_for_availability_and_to_confirm_their_shifts():
    """One row a day (owner question 2: staff confirm the day), each booking named with its program in words, and one
    "Confirm all" for the days together, right after the first."""
    db = fresh()
    ask_for_january(db)
    found = todo.items(context(db, STAFF, "pat-ember"), now=NOW)
    assert titles(found) == ["Confirm Archery · Morning Group", "Confirm all 4 days at once",
                             "Confirm Archery · Afternoon Group", "Send your availability for January",
                             "Confirm Archery · Monday Group", "Confirm Archery · Tuesday Group"]
    today, every, tomorrow, avail_, mon, tue = found
    # Each fact once: the day in `when`, the hours and place in the detail.
    assert (today.when, today.urgency, today.action, today.event_ids) == ("today", 0, "confirm", ("today",))
    assert today.detail == "9:00 AM–11:00 AM · The Ranch"
    assert tomorrow.when == "tomorrow" and tomorrow.urgency == 1
    assert (avail_.when, avail_.page, avail_.label) == ("due Sat Dec 19", "my-availability", "Send availability")
    assert (mon.when, mon.event_ids, tue.when) == ("Mon Dec 21", ("mon",), "Tue Dec 22")
    assert every.action == "confirm_all" and every.event_ids == ("today", "tomorrow", "mon", "tue")
    assert every.count == 4 and every.detail == "4 bookings, today to Tue Dec 22"
    # The shortcut isn't a thing of its own: the headline counts the days and the availability.
    assert todo.headline(found) == "You have 5 things to do. First: confirm Archery · Morning Group, today."
    # Someone else's list has none of Pat's things; Sky has one lesson tomorrow and the January request.
    assert titles(todo.items(context(db, STAFF, "sky-larch"), now=NOW)) == [
        "Confirm Archery · Sky Group", "Send your availability for January"]


def test_a_staff_member_confirms_a_day_at_once():
    """A day with a shift and two lessons inside it is one row, "Confirm Thu Dec 17: your shift and 2 lessons",
    carrying all three; two such days add one "Confirm all" for both."""
    db = fresh()

    def day(d: str, tag: str) -> list[dict]:
        return [ev("Front desk", start=f"{d} 08:00", end=f"{d} 13:00", event_type="staff shift", code="",
                   staff=["pat-ember"], event_id=f"{tag}-shift"),
                ev("AR - Early Group", start=f"{d} 08:30", end=f"{d} 09:30", staff=["pat-ember"],
                   event_id=f"{tag}-early"),
                ev("AR - Late Morning", start=f"{d} 11:00", end=f"{d} 12:00", staff=["pat-ember"],
                   event_id=f"{tag}-mid")]

    one = events(*day("2026-12-17", "thu"))
    [row] = todo.items(context(db, STAFF, "pat-ember", evs=one), now=NOW)
    assert row.title == "Confirm tomorrow: your shift and 2 lessons"
    assert (row.action, row.event_ids, row.count) == ("confirm_all", ("thu-shift", "thu-early", "thu-mid"), 3)
    assert (row.when, row.page, row.params) == ("first one 8:00 AM", "my", {"day": "2026-12-17"})
    assert row.detail == "Front desk"  # the ask's lead: the lessons are inside the shift
    two = events(*day("2026-12-17", "thu"), *day("2026-12-21", "mon"))
    found = todo.items(context(db, STAFF, "pat-ember", evs=two), now=NOW)
    assert titles(found) == ["Confirm tomorrow: your shift and 2 lessons", "Confirm all 2 days at once",
                             "Confirm Mon Dec 21: your shift and 2 lessons"]
    every = found[1]
    assert every.action == "confirm_all" and len(every.event_ids) == 6 and every.count == 6


def test_sending_availability_and_confirming_clear_the_list():
    db = fresh()
    req = ask_for_january(db)
    db.submit_availability(STAFF, "pat-ember", "pat-ember", spans=[(0, "08:00", "16:00")], off_days=[],
                           effective_from=date(2027, 1, 4), effective_to=date(2027, 1, 31), request_id=req)
    for eid in ("today", "tomorrow", "mon", "tue"):
        db.confirm_shift(STAFF, "pat-ember", "pat-ember", eid, store.CONFIRMED)
    ctx = context(db, STAFF, "pat-ember")
    assert todo.items(ctx, now=NOW) == []
    assert todo.next_up(ctx, now=NOW) == "Next on your schedule: Archery · Morning Group, today, 9:00 AM."
    # Sent and waiting for approval: the manager now has it to approve.
    manager = todo.items(context(db, PM, programs=["Recreation"]), now=NOW)
    approve = next(t for t in manager if t.key == "approve")
    assert approve.title == "Approve 1 availability answer"
    assert (approve.page, approve.params) == ("team", {"tab": "approve"})


def test_time_off_waiting_is_for_information_and_never_says_why():
    db = fresh()
    for day in (date(2026, 12, 23), date(2026, 12, 24)):
        db.add("availability_exceptions", STAFF, "Time off asked for", check=False, staff_id="pat-ember", day=day,
               kind="off", status="proposed")
    found = [t for t in todo.items(context(db, STAFF, "pat-ember"), now=NOW) if t.info]
    assert titles(found) == ["2 days off waiting for approval"] and found[0].page == "my"
    assert todo.items(context(db, STAFF, "pat-ember"), now=NOW)[-1].info  # listed last


# ---------------------------------------------------------------------------
# Answers: Confirm and Can't make it
# ---------------------------------------------------------------------------
def test_only_the_person_or_a_program_manager_can_answer_for_a_shift():
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "today", store.CONFIRMED)
    db.confirm_shift(VOL, "wren-vale", "wren-vale", "today", store.CONFIRMED)
    db.confirm_shift(PM, "", "sky-larch", "sky", store.DECLINED, note="  I could swap   with someone  ")
    for role, own, sid in ((STAFF, "pat-ember", "sky-larch"), ("Lodge & operations", "", "pat-ember"),
                           ("Volunteer team", "", "wren-vale"), (STAFF, "", "")):
        with pytest.raises(NotAllowed):
            db.confirm_shift(role, own, sid, "today", store.CONFIRMED)
    with pytest.raises(ValueError):
        db.confirm_shift(STAFF, "pat-ember", "pat-ember", "today", "maybe")
    rows = db.rows("confirmations")
    assert list(rows["state"]) == ["confirmed", "confirmed", "declined"]
    assert rows.iloc[2]["note"] == "I could swap with someone" and rows.iloc[2]["by_role"] == PM
    # Only the fixed choices are kept: free text (where a health or personal reason would go) never is.
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "mon", store.DECLINED, note="Invented free text " + "x" * 500)
    assert not db.rows("confirmations").iloc[-1]["note"]
    # Leadership answers for anyone too, as a program manager does (it fixes problems the same way, Dec 21, 2026).
    db.confirm_shift(LEAD, "", "sky-larch", "sky", store.CONFIRMED)
    assert db.rows("confirmations").iloc[-1]["by_role"] == LEAD


def test_a_newer_answer_replaces_the_older_one_and_the_log_never_holds_the_note():
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.DECLINED, note=store.ANSWER_NOTES[0])
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.CONFIRMED)
    rows = db.rows("confirmations")
    assert list(rows["status"]) == ["replaced", "active"]
    plans = planning.Plans.from_store(db)
    assert planning.answer_for(plans, "tomorrow", "pat-ember") == "confirmed"
    assert planning.answer_for(plans, "tomorrow", "sky-larch") == ""
    log = db.rows("audit_log")
    assert len(log) == 2 and set(log["role"]) == {STAFF}
    assert not log["summary"].str.contains("another shift").any()


def test_a_plain_confirm_leaves_the_merged_schedule_alone_but_a_decline_does_not():
    db = fresh()
    before = db.fingerprint()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "today", store.CONFIRMED)
    assert db.fingerprint() == before
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.DECLINED)
    assert db.fingerprint() != before


def test_cant_make_it_takes_the_person_off_and_the_manager_is_asked_to_find_someone():
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.DECLINED, note=store.ANSWER_NOTES[0])
    ctx = context(db, PM, programs=["Recreation"])
    group = ctx.snap.events.set_index("event_id").loc["tomorrow"]
    assert group["staff"] == [] and "declined:pat-ember" in group["tags"] and planning.UNCOVERED_TAG in group["tags"]
    row = group.to_dict() | {"event_id": "tomorrow"}
    assert ("instructor", 1, "The person on it can't make it (said so in Roundup)") in needs.needs_of(row)
    assert readiness.status_of(row).key == readiness.NO_INSTRUCTOR
    found = todo.items(ctx, now=NOW)
    ask = next(t for t in found if t.key == "declined-tomorrow-pat-ember")
    assert ask.title == "Find someone else for Archery · Afternoon Group"
    assert ask.detail == "Pat E. can't make it · note: “I could take another shift that week”"
    assert (ask.action, ask.page, ask.params, ask.when) == ("assign", "assign", {"event": "tomorrow"},
                                                            "tomorrow, 12:45 PM")
    # Said once: not again as a group with no instructor (the open group still is).
    assert titles(found).count("Find an instructor for Archery · Open Group") == 1
    assert not any("Afternoon" in t.title for t in found if t.key != ask.key)
    # Pat isn't asked to confirm it any more.
    assert "Confirm Archery · Afternoon Group" not in titles(todo.items(context(db, STAFF, "pat-ember"), now=NOW))
    # Someone else put on it: done. (Or Pat can make it after all.)
    db.add("assignments", PM, "Sky on the afternoon group", event_id="tomorrow", kind="staff", value="sky-larch",
           status="published", created_by_role=PM)
    assert not any(t.key == ask.key for t in todo.items(context(db, PM, programs=["Recreation"]), now=NOW))


def test_a_sub_is_asked_to_confirm_covering_for_someone():
    db = fresh()
    # Pat can't make tomorrow's group; the manager puts Sky on it in Pat's place (an assignment that replaces).
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.DECLINED)
    db.add("assignments", PM, "Sky in place of Pat", event_id="tomorrow", kind="staff", value="sky-larch",
           replaces="pat-ember", status="published", created_by_role=PM)
    ctx = context(db, STAFF, "sky-larch")
    group = ctx.by_id["tomorrow"]
    assert group["staff"] == ["sky-larch"] and planning.UNCOVERED_TAG not in group["tags"]
    cover = next(t for t in todo.items(ctx, now=NOW) if t.key.startswith("cover-"))
    assert cover.title == "Cover Archery · Afternoon Group for Pat E."
    assert (cover.action, cover.event_ids) == ("confirm", ("tomorrow",))
    # The day once (when), the hours once (detail).
    assert (cover.when, cover.detail) == ("tomorrow", "12:45 PM–2:00 PM · The Ranch · you're taking it over")
    assert "Confirm Archery · Afternoon Group" not in titles(todo.items(context(db, STAFF, "pat-ember"), now=NOW))
    # The manager isn't asked to find someone any more; once Sky confirms, Sky's item is done too.
    assert not any(t.key.startswith("declined-") for t in todo.items(context(db, PM, programs=["Recreation"]),
                                                                     now=NOW))
    db.confirm_shift(STAFF, "sky-larch", "sky-larch", "tomorrow", store.CONFIRMED)
    assert not any(t.key.startswith("cover-") for t in todo.items(context(db, STAFF, "sky-larch"), now=NOW))


def test_a_shift_covered_since_leaves_to_do_whatever_the_clock_said(monkeypatch):
    """Pat's "can't make it" was stamped a week ahead (a clock that was ahead) and Sky was put on the group today,
    so the cover's stamp is the older of the two. The group has someone on it, so To do no longer asks anyone to
    find someone, and nothing waits to be covered: avail.cover reads the booking as the schedule has it."""
    db = fresh()
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 23, 7, 0))
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.DECLINED)
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    ask = "declined-tomorrow-pat-ember"
    assert ask in [t.key for t in todo.items(context(db, PM, programs=["Recreation"]), now=NOW)]
    db.add("assignments", PM, "Sky on the afternoon group", event_id="tomorrow", kind="staff", value="sky-larch",
           status="published", created_by_role=PM)
    plans = planning.Plans.from_store(db)
    [said] = planning.declines(plans).to_dict("records")
    assert str(plans.assignments.iloc[0]["created_at"]) < str(said["created_at"])  # the cover's stamp is older
    for ctx in (context(db, PM, programs=["Recreation"]), context(db, LEAD)):
        assert ctx.by_id["tomorrow"]["staff"] == ["sky-larch"]
        assert not any(t.key == ask for t in todo.items(ctx, now=NOW)), ctx.view.role
        assert avail.waiting_for(ctx, NOW)["cover"] == []


def test_a_shift_someone_else_still_teaches_asks_nobody_to_find_someone():
    """Pat can't make a group Sky teaches too: Sky is still on it, so it needs nobody and To do asks nothing about
    it. Alone on a group, Pat's "can't make it" still asks the manager to find someone else."""
    db = fresh()
    evs = events(ev("AR - Two Instructor Group", start="2026-12-17 09:00", end="2026-12-17 11:00",
                    staff=["pat-ember", "sky-larch"], event_id="pair"),
                 ev("AR - Afternoon Group", start="2026-12-17 12:45", end="2026-12-17 14:00", staff=["pat-ember"],
                    event_id="alone"))
    for eid in ("pair", "alone"):
        db.confirm_shift(STAFF, "pat-ember", "pat-ember", eid, store.DECLINED)
    for ctx in (context(db, PM, programs=["Recreation"], evs=evs), context(db, LEAD, evs=evs)):
        pair = ctx.by_id["pair"]
        assert pair["staff"] == ["sky-larch"] and needs.needs_of(pair) == []
        keys = [t.key for t in todo.items(ctx, now=NOW)]
        assert "declined-pair-pat-ember" not in keys and "declined-alone-pat-ember" in keys, ctx.view.role
        assert [r["event_id"] for r, _ in avail.waiting_for(ctx, NOW)["cover"]] == ["alone"]


def test_someone_not_on_the_staff_list_is_someone_never_an_id():
    """A person the staff list no longer has (off the shared calendars, say) is "Someone", as
    ui.name_or_someone says it: in the manager's "can't make it" and in a sub's "Cover … for", never a raw id."""
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.DECLINED)
    without_pat = staff_df(person("sky-larch", name="Sky Larch"),
                           person("wren-vale", role="volunteer", name="Wren Vale", hourly=False))
    manager = todo.items(context(db, PM, programs=["Recreation"], staff=without_pat), now=NOW)
    ask = next(t for t in manager if t.key == "declined-tomorrow-pat-ember")
    assert ask.detail == "Someone can't make it"
    db.add("assignments", PM, "Sky in place of Pat", event_id="tomorrow", kind="staff", value="sky-larch",
           replaces="pat-ember", status="published", created_by_role=PM)
    cover = next(t for t in todo.items(context(db, STAFF, "sky-larch", staff=without_pat), now=NOW)
                 if t.key.startswith("cover-"))
    assert cover.title == "Cover Archery · Afternoon Group for someone"
    assert not any("pat-ember" in f"{t.title} {t.detail}" for t in [*manager, cover])
    # On the staff list, they're named as before.
    assert todo._who(context(db, PM), "pat-ember", set()) == "Pat E."
    assert todo._who(context(db, PM), "wren-vale", {"wren-vale"}, start=False) == "a volunteer"


def test_a_volunteer_who_cant_make_it_is_never_named_to_the_volunteer_team():
    db = fresh()
    evs = events(ev("HR - Sample Lesson", start="2026-12-17 10:00", end="2026-12-17 11:00", event_type="session",
                    staff=["sky-larch", "wren-vale"], event_id="lesson"))
    db.confirm_shift(VOL, "wren-vale", "wren-vale", "lesson", store.DECLINED, note=store.ANSWER_NOTES[1])
    ctx = context(db, "Volunteer team", evs=evs)
    lesson = ctx.snap.events.iloc[0]
    assert lesson["staff"] == ["sky-larch"] and planning.UNCOVERED_TAG not in lesson["tags"]
    assert ("volunteers", 1, "1 more volunteer needed") in needs.needs_of(lesson.to_dict())
    ask = next(t for t in todo.items(ctx, now=NOW) if t.key.startswith("declined-"))
    # To do says titles as Home does (words.title): a code Roundup doesn't know ("HR") is left out.
    assert ask.title == "Find another volunteer for Sample Lesson"
    assert ask.detail == "A volunteer can't make it" and "Wren" not in ask.detail  # nor the note
    assert (ask.page, ask.params) == ("needs", {"tab": "volunteers"})


def test_the_cant_make_it_note_is_for_planners_only():
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.DECLINED, note=store.ANSWER_NOTES[0])
    [row] = planning.answers_on(planning.Plans.from_store(db), "tomorrow")
    said = "Pat E. can't make it (said so in Roundup)"
    # The planners who find someone else: a program manager, and Leadership (which does it the same way).
    for ctx in (context(db, PM, programs=["Recreation"]), context(db, LEAD)):
        assert ui.answer_line(ctx, row) == f"{said} · note: “I could take another shift that week”"
    for role in (STAFF, VOL, "Volunteer team", "Lodge & operations"):
        assert ui.answer_line(context(db, role), row) == said, role


def test_someone_who_cant_make_it_is_off_the_assign_form_as_everywhere_else():
    # Pat is the only one on tomorrow's group, and its note line, written before, still says "Staff: Pat". Wren
    # volunteers on a lesson whose note line names her too.
    db = fresh()
    evs = events(ev("AR - Afternoon Group", start="2026-12-17 12:45", end="2026-12-17 14:00", staff=["pat-ember"],
                    notes="Staff: Pat", event_id="tomorrow"),
                 ev("HR - Sample Lesson", start="2026-12-17 10:00", end="2026-12-17 11:00", event_type="session",
                    staff=["sky-larch", "wren-vale"], notes="Interns/Volunteer: Wren", event_id="lesson"))
    before = context(db, PM, programs=["Recreation"], evs=evs)
    assert assign.on_it_now(before, before.event("tomorrow")) == ["Staff: Pat Ember"]
    assert "pat-ember" not in assign._staff_options(before, before.event("tomorrow"), True)[0]  # on it already
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.DECLINED, note=store.ANSWER_NOTES[0])
    db.confirm_shift(VOL, "wren-vale", "wren-vale", "lesson", store.DECLINED)
    ctx = context(db, PM, programs=["Recreation"], evs=evs)
    group = ctx.event("tomorrow")
    # Off it on every list of who is on it, as on the TV board and My schedule: the note line can't put Pat back
    # on Home's cards, in Details or above the Assign form, which says why instead.
    assert ui.who(group, ctx)["teach"] == [] and "Pat" not in ui.card_text(ctx.by_id["tomorrow"], ctx)
    assert assign.on_it_now(ctx, group) == [
        "No staff yet", "Pat E. can't make it (said so in Roundup) · note: “I could take another shift that week”"]
    # Never offered for it again, even under "Show everyone" (as in Who could cover): put back on, Pat would come
    # straight off until confirming it themselves.
    for show_all in (False, True):
        ids, _ = assign._staff_options(ctx, group, show_all)
        assert "pat-ember" not in ids and "sky-larch" in ids
    # A volunteer who can't make it isn't named back on by the "Interns/Volunteer:" line, nor above the form.
    lesson = ctx.event("lesson")
    assert ui.who(lesson, ctx)["vol"] == [] and assign.on_it_now(ctx, lesson) == ["Staff: Sky Larch"]


# ---------------------------------------------------------------------------
# The people who plan
# ---------------------------------------------------------------------------
def test_a_program_manager_sees_drafts_and_groups_with_no_instructor():
    db = fresh()
    db.add("assignments", PM, "Draft: Sky on Monday", event_id="mon", kind="staff", value="sky-larch",
           status="draft", created_by_role=PM)
    found = todo.items(context(db, PM, programs=["Recreation"]), now=NOW)
    drafts = next(t for t in found if t.key == "drafts")
    assert (drafts.title, drafts.when, drafts.page, drafts.params) == ("Publish 1 draft", "Mon Dec 21", "assign",
                                                                       {"tab": "drafts"})
    open_ = next(t for t in found if t.title == "Find an instructor for Archery · Open Group")
    assert (open_.action, open_.params, open_.when) == ("assign", {"event": "open"}, "Fri Dec 18")
    assert open_.detail == "9:00 AM–11:00 AM · The Ranch"  # the hours once, under the day
    # Another program's manager isn't asked about Recreation's groups.
    assert todo.items(context(db, PM, programs=["Equestrian"]), now=NOW) == []
    # Leadership publishes drafts in every program too (its yes is final), but looks only at today and tomorrow
    # for a group nobody teaches: Friday's open group isn't on its list yet.
    assert titles(todo.items(context(db, LEAD), now=NOW)) == ["Publish 1 draft"]


def test_leadership_finds_someone_in_every_program_as_a_program_manager_does():
    """The owner, Dec 21, 2026: Leadership assigns instructors and fixes problems the way a program manager does,
    for every program. A group nobody teaches tomorrow and a shift someone can't make are Leadership's to fill
    (the Assign pop-up), next to what waits for its yes; a program manager sees only their own programs'."""
    db = fresh()
    crew = staff_df(person("pat-ember", name="Pat Ember"),
                    person("sky-larch", name="Sky Larch", department="Equestrian"))
    evs = events(ev("AR - Open Group", start="2026-12-17 09:00", end="2026-12-17 11:00", notes="NOT STAFFED",
                    event_id="open"),
                 ev("HR - Sample Ride", start="2026-12-17 13:00", end="2026-12-17 14:00", staff=["sky-larch"],
                    department="Equestrian", event_type="session", event_id="ride"))
    db.confirm_shift(STAFF, "sky-larch", "sky-larch", "ride", store.DECLINED)
    found = todo.items(context(db, LEAD, evs=evs, staff=crew), now=NOW)
    assert titles(found) == ["Find someone else for Sample Ride", "Find an instructor for Archery · Open Group"]
    for t in found:
        assert (t.action, t.page, t.label) == ("assign", "assign", "Find someone"), t.title
    assert found[1].params == {"event": "open"} and found[0].detail == "Sky L. can't make it"
    # A Recreation manager is asked about the Recreation group only.
    assert titles(todo.items(context(db, PM, programs=["Recreation"], evs=evs, staff=crew), now=NOW)) == [
        "Find an instructor for Archery · Open Group"]


def _hit(rule_id: str, day: date, ids: list[str], subject: str = "") -> dict:
    return {"key": f"{rule_id}-{day}-{'-'.join(ids)}", "rule_id": rule_id, "rule": rule_id.replace("_", " "),
            "date": day, "event_ids": ids, "subject": subject, "message": "", "recommendation": "",
            "request_only": False, "severity": "conflict", "approved_by": ""}


def test_leadership_decides_the_exceptions_only_leadership_can_approve():
    db = fresh()
    evs = events(ev("AR - Sky Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["sky-larch"],
                    rooms=["MPR1"], event_id="sky"),
                 ev("AR - Afternoon Group", start="2026-12-17 10:00", end="2026-12-17 12:00", staff=["pat-ember"],
                    rooms=["MPR1"], event_id="tomorrow"))
    hits = pd.DataFrame([_hit("weekly_hours", date(2026, 12, 14), ["today"], "Pat Ember"),
                         _hit("staff_double_booked", date(2026, 12, 17), ["sky", "tomorrow"], "Sky Larch"),
                         _hit("room_double_booked", date(2026, 12, 17), ["sky", "tomorrow"], "MPR1"),
                         _hit("room_double_booked", date(2027, 1, 7), ["sky", "tomorrow"], "MPR1")],  # not this week
                        columns=rules.VIOLATION_COLUMNS)
    found = todo.items(context(db, LEAD, violations=hits, evs=evs), now=NOW)
    # A program manager's rule is Leadership's to decide too; a double-booked room waits on Lodge & operations.
    assert titles(found) == ["Decide on 1 exception only Leadership can approve", "Decide 1 conflict this week"]
    assert found[0].page == "conflicts" and found[0].when == "today"  # a weekly rule counts from its Monday
    assert found[1].detail == f"Recreation{ui.NBSP}1" and found[1].when == "tomorrow"  # never split from its count
    # Dismissed in this browser session: gone.
    assert titles(todo.items(context(db, LEAD, violations=hits, evs=evs), now=NOW,
                             dismissed={hits.iloc[1]["key"]})) == ["Decide on 1 exception only Leadership can approve"]
    ops = todo.items(context(db, "Lodge & operations", violations=hits, evs=evs), now=NOW)
    assert titles(ops) == ["Fix 1 double-booked room this week"] and ops[0].detail == "MPR1"


def test_find_an_instructor_for_several_carries_their_ids_to_open_needs():
    """Keep the path: "Find an instructor for 3 programs" opens Open needs on those 3, each with its best fit (?ids=,
    views/needs.from_todo), never on the whole list."""
    db = fresh()
    evs = events(*[ev(f"AR - Open {n}", start=start, end=end, notes="NOT STAFFED", event_id=f"open-{n}")
                   for n, start, end in (("A", "2026-12-16 09:00", "2026-12-16 10:00"),
                                         ("B", "2026-12-16 12:45", "2026-12-16 14:00"),
                                         ("C", "2026-12-17 09:00", "2026-12-17 10:00"))])
    for role, programs in ((LEAD, ()), (PM, ("Recreation",))):
        found = todo.items(context(db, role, programs=programs, evs=evs), now=NOW)
        [item] = [t for t in found if t.title == "Find an instructor for 3 programs"]
        assert (item.page, item.label, item.count) == ("needs", "Find someone", 3)
        assert item.params == {"ids": "open-A,open-B,open-C"}


def test_a_conflict_someone_is_on_isnt_one_to_decide_and_review_opens_on_this_week():
    """"Decide 2 conflicts this week" counts what Conflicts' "To review" counts (not one someone said they're on), and
    Review opens Conflicts on the same days: this week, today to Sunday (counts.this_week; ?range=week&mine=1, with
    from and to for conflicts._from_address)."""
    db = fresh()
    evs = events(ev("AR - Sky Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["sky-larch"],
                    event_id="sky"),
                 ev("AR - Afternoon Group", start="2026-12-17 10:00", end="2026-12-17 12:00", staff=["sky-larch"],
                    event_id="tomorrow"),
                 ev("AR - Friday Group", start="2026-12-18 09:00", end="2026-12-18 11:00", staff=["pat-ember"],
                    event_id="fri"),
                 ev("AR - Friday Too", start="2026-12-18 10:00", end="2026-12-18 12:00", staff=["pat-ember"],
                    event_id="fri2"))
    hits = pd.DataFrame([_hit("staff_double_booked", date(2026, 12, 17), ["sky", "tomorrow"], "Sky Larch"),
                         _hit("staff_double_booked", date(2026, 12, 18), ["fri", "fri2"], "Pat Ember")],
                        columns=rules.VIOLATION_COLUMNS)

    def decide(v):
        found = todo.items(context(db, PM, programs=["Recreation"], violations=v, evs=evs), now=NOW)
        return [t for t in found if t.page == "conflicts"]

    [item] = decide(hits)
    assert (item.title, item.count) == ("Decide 2 conflicts this week", 2)
    assert item.params == {"range": "week", "mine": "1", "from": "2026-12-16", "to": "2026-12-20"}  # Wed to Sun
    on_it = hits.copy()
    on_it["review_state"] = ["in_hand", ""]  # someone said "I'm on it" about the first: not one to decide now
    [item] = decide(on_it)
    assert (item.title, item.count) == ("Decide 1 conflict this week", 1)


def _plain_text(at) -> str:
    return unescape(re.sub(r"<[^>]+>", " ", " ".join(m.value for m in at.markdown))).replace(ui.NBSP, " ")


def test_to_do_links_carry_the_bookings_and_the_week_with_the_same_count(monkeypatch):
    """Home's To do and the page each row opens agree: Leadership's "Find an instructor for N lessons" opens
    Open needs on those N ("The N from To do", each with its best fit, then "Show all"), and a program manager's
    "Decide N conflicts this week" opens Conflicts on this week, its bottom line counting the same N."""
    from urllib.parse import parse_qs

    home = run_page(monkeypatch, "home", LEAD)
    assert errors(home) == []
    [link] = [p for p in home.get("page_link") if "ids=" in p.proto.query_string]
    ids = parse_qs(link.proto.query_string)["ids"][0].split(",")
    said = re.search(r"Find an instructor for (\d+) (?:lessons|programs)", _plain_text(home))
    assert said and int(said.group(1)) == len(ids) > 1
    [item] = [p for p in home.get("page_link") if "ids=" in p.proto.query_string]
    assert item.proto.page.endswith("needs")  # Open needs, not Assignments
    page = run_page(monkeypatch, "needs", LEAD, {"ids": ",".join(ids)})
    assert errors(page) == []
    assert f"The {len(ids)} from To do" in _plain_text(page)
    shown = re.findall(r"rb-st rb-st-\w+'><span aria-hidden='true'>", " ".join(m.value for m in page.markdown))
    assert len(shown) >= len(ids)  # a card for each, at least (one may need volunteers too)
    [show] = [b for b in page.button if b.key == "needs_show_all"]
    show.click().run()
    assert errors(page) == [] and "from To do" not in _plain_text(page)

    home = run_page(monkeypatch, "home", PM)
    assert errors(home) == []
    [link] = [p for p in home.get("page_link") if "mine=1" in p.proto.query_string]
    query = {k: v[0] for k, v in parse_qs(link.proto.query_string).items()}
    assert query["range"] == "week"
    assert (query["from"], query["to"]) == (TODAY.isoformat(), (TODAY + timedelta(days=6 - TODAY.weekday())).isoformat())
    said = re.search(r"Decide (\d+) conflicts? this week", _plain_text(home))
    assert said
    page = run_page(monkeypatch, "conflicts", PM, query)
    assert errors(page) == []
    # Conflicts opens on This week (today to Sunday, counts.this_week), the dates To do counted.
    assert page.session_state["conf_range"] == "week" and "conf_dates" not in page.session_state
    bluf = re.search(r"(\d+) yours to decide", _plain_text(page))
    assert bluf and int(bluf.group(1)) == int(said.group(1))
    assert "mine" not in page.query_params  # said once: a later change of dates stays


def test_lodge_and_operations_moves_a_booking_out_of_a_closed_room():
    """Closed is closed: a booking in a closed room this week is Lodge & operations' to move, as a double-booked room
    is theirs to fix. It is never called a double-booking, and a program manager's To do leaves it to Lodge."""
    db = fresh()
    evs = events(ev("CLOSED - MPR1: floor refinishing", start="2026-12-17 00:00", end="2026-12-18 00:00", all_day=True,
                    rooms=["MPR1"], event_type="closure", code="", event_id="shut"),
                 ev("AR - Sky Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["sky-larch"],
                    rooms=["MPR1"], event_id="sky"))
    hits = pd.DataFrame([_hit("room_closed", date(2026, 12, 17), ["shut", "sky"], "MPR1")],
                        columns=rules.VIOLATION_COLUMNS)
    ops = todo.items(context(db, "Lodge & operations", violations=hits, evs=evs), now=NOW)
    assert titles(ops) == ["Move 1 booking out of a closed room this week"] and ops[0].detail == "MPR1"
    assert ops[0].page == "conflicts" and ops[0].when == "tomorrow"
    assert titles(todo.items(context(db, PM, programs=["Recreation"], violations=hits, evs=evs), now=NOW)) == []


# ---------------------------------------------------------------------------
# Each fact once, and what comes first
# ---------------------------------------------------------------------------
def test_an_availability_request_says_its_dates_once():
    db = fresh()
    ask_for_january(db)
    db.add("availability_requests", PM, "Asked Recreation instructors for the winter", title="Winter season",
           audience="instructors", department="Recreation", first_day=date(2027, 1, 4), last_day=date(2027, 3, 28),
           due_day=date(2026, 12, 23), status="open", created_by_role=PM)
    found = {t.title.replace(ui.NBSP, " "): t.detail.replace(ui.NBSP, " ")  # a date is kept on one line
             for t in todo.items(context(db, STAFF, "pat-ember"), now=NOW) if t.key.startswith("avail-")}
    # The month in the title, its dates under it; dates in the title, the request's name under it.
    assert found == {"Send your availability for January": "Jan 4 – Jan 31",
                     "Send your availability for Jan 4 – Mar 28": "Winter season"}


def test_an_offered_shift_says_its_day_once_and_its_hours_once():
    db = fresh()
    db.offer_shift(PM, "open", "staff", ["sky-larch"])
    [pick] = [t for t in todo.items(context(db, STAFF, "sky-larch"), now=NOW) if t.action == "offer"]
    assert (pick.when, pick.detail) == ("Fri Dec 18", "9:00 AM–11:00 AM · The Ranch · needs someone on it")


def test_a_shift_today_comes_before_something_due_today():
    """A day with no time counts as the end of that day: the 9:00 AM group today is listed before the
    availability due today (it came first, as if due at midnight)."""
    db = fresh()
    db.add("availability_requests", PM, "Asked Recreation instructors for January", title="January",
           audience="instructors", department="Recreation", first_day=date(2027, 1, 4),
           last_day=date(2027, 1, 31), due_day=TODAY, status="open", created_by_role=PM)
    found = todo.items(context(db, STAFF, "pat-ember"), now=NOW)
    # (The day rows' "Confirm all" shortcut follows the first day's row.)
    assert titles(found)[:3] == ["Confirm Archery · Morning Group", "Confirm all 4 days at once",
                                 "Send your availability for January"]


def test_someone_who_cant_make_a_shift_comes_before_a_group_nobody_was_teaching():
    """Weighed by kind: a shift someone just dropped out of is asked about before a group with no instructor,
    even one that starts earlier the same day."""
    db = fresh()
    evs = events(ev("AR - Open Group", start="2026-12-16 09:00", end="2026-12-16 10:00", notes="NOT STAFFED",
                    event_id="open"),
                 ev("AR - Morning Group", start="2026-12-16 10:00", end="2026-12-16 11:00", staff=["pat-ember"],
                    event_id="today"))
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "today", store.DECLINED)
    found = todo.items(context(db, PM, programs=["Recreation"], evs=evs), now=NOW)
    assert [t.key for t in found][:2] == ["declined-today-pat-ember", "noinst-programs"]


def test_volunteer_spots_are_the_volunteer_teams_job_and_a_managers_information():
    db = fresh()
    evs = events(ev("HR - Sample Lesson", start="2026-12-16 10:00", end="2026-12-16 11:00", event_type="session",
                    staff=["sky-larch", "wren-vale"], event_id="lesson"),
                 ev("HR - Early Lesson", start="2026-12-16 08:00", end="2026-12-16 09:00", event_type="session",
                    staff=["sky-larch"], notes="Interns/Volunteer: 2 needed", event_id="early"))
    evs["cals"] = [["equestrian"] for _ in range(len(evs))]  # on the calendars the volunteer team looks after
    db.confirm_shift(VOL, "wren-vale", "wren-vale", "lesson", store.DECLINED)
    # The volunteer team: the volunteer who can't make it first, then the spots to fill (the first starts earlier).
    team_ = todo.items(context(db, "Volunteer team", evs=evs), now=NOW)
    assert [(t.key, t.info) for t in team_] == [("declined-lesson-wren-vale", False), ("vol-spots", False)]
    assert team_[1].title == "Fill 3 volunteer spots within 3 days"  # as Open needs says it ("within 3 days")
    assert team_[1].params == {"tab": "volunteers", "day": "2026-12-16"}  # Open needs, from today
    # A program manager: for their information only, after anything to do, and never counted as a thing to do.
    [spots] = todo.items(context(db, PM, programs=["Recreation"], evs=evs), now=NOW)
    assert (spots.key, spots.info, spots.title) == ("vol-spots", True, "3 volunteer spots still open within 3 days")
    assert todo.headline([spots]) == "Nothing to do. You're all set."


def test_a_spot_a_volunteer_picked_up_is_next_on_their_schedule():
    db = fresh()
    db.add("assignments", PM, "Wren picked up a spot", event_id="sky", kind=store.VOLUNTEER, value="wren-vale",
           status="published", created_by_role=PM)
    ctx = context(db, VOL, "wren-vale")
    assert todo.next_up(ctx, now=NOW) == "Next on your schedule: Archery · Sky Group, tomorrow, 9:00 AM."
    # Nothing ahead: says where the schedule Roundup has stops, never "in the dates loaded".
    assert todo.next_up(context(fresh(), VOL, "wren-vale"), now=NOW) == "Nothing else booked through Tue Dec 22."


def test_volunteer_spots_count_the_days_open_needs_counts_and_nothing_already_over():
    """Today through soon_days() days on (Open needs' "within 3 days"), the ski team's short shifts too, and never a
    booking that's already over: nobody can fill it now."""
    db = fresh()
    evs = events(ev("HR - Over Lesson", start="2026-12-16 05:00", end="2026-12-16 06:00", event_type="session",
                    staff=["sky-larch"], notes="Interns/Volunteer: 1 needed", event_id="over"),
                 ev("HR - Last Lesson", start="2026-12-19 15:00", end="2026-12-19 16:00", event_type="session",
                    staff=["sky-larch"], notes="Interns/Volunteer: 2 needed", event_id="last"),
                 ev("HR - Too Late", start="2026-12-20 09:00", end="2026-12-20 10:00", event_type="session",
                    staff=["sky-larch"], notes="Interns/Volunteer: 4 needed", event_id="later"))
    assert needs.soon_days() == 3
    [spots] = [t for t in todo.items(context(db, "Volunteer team", evs=evs), now=NOW) if t.key == "vol-spots"]
    assert (spots.count, spots.event_ids, spots.title) == (2, ("last",), "Fill 2 volunteer spots within 3 days")
    assert spots.when == "Sat Dec 19" and spots.detail == "Last Lesson (2)"  # "HR": a code Roundup doesn't know


def test_confirm_all_says_both_for_two():
    assert [answer.confirm_all_label(n) for n in (1, 2, 3)] == ["Confirm", "Confirm both", "Confirm all 3 bookings"]


# ---------------------------------------------------------------------------
# The sample
# ---------------------------------------------------------------------------
def test_the_sample_has_a_confirmed_shift_and_someone_who_cant_make_a_group(sample_snapshot):
    s = sample_snapshot
    plans = planning.Plans.from_store(Store.open("sample"))
    answers = planning._active_answers(plans)
    assert set(answers["state"]) == {"confirmed", "declined"}
    gone = planning.declines(plans).iloc[0]
    merged = planning.merge(s.events, plans, s.staff).set_index("event_id")
    group = merged.loc[gone["event_id"]]
    assert gone["staff_id"] not in group["staff"] and planning.UNCOVERED_TAG in group["tags"]


def test_the_assign_pop_up_says_who_cant_make_it_and_never_lists_them(monkeypatch):
    # The sample's one "can't make it" is on a group nobody else is on, and the group's note line names them. The
    # Assign pop-up for it (from Home's "Find someone else", or Details) says they can't make it, never lists them
    # under Staff, and never offers them for it, even under "Show everyone".
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    gone = planning.declines(planning.Plans.from_store(Store.open("sample"))).iloc[0]
    eid, name = gone["event_id"], data.load_snapshot("sample").staff.set_index("staff_id").loc[gone["staff_id"], "name"]
    at = run_page(monkeypatch, "assign", PM, {"event": eid})
    assert errors(at) == []
    line = next(c.value for c in at.caption if c.value.startswith(("Staff:", "No staff yet")))
    assert line.startswith("No staff yet") and f"{people.short_name(name)} can't make it" in line
    at.toggle(key=f"dlg-{eid}-all").set_value(True).run()
    assert errors(at) == []
    options = at.selectbox(key=f"dlg-{eid}-who").options
    assert options and not any(name in o for o in options)


# ---------------------------------------------------------------------------
# Under To do: one line per program (todo.program_lines, roundup/overview.py)
# ---------------------------------------------------------------------------
def _two_programs() -> pd.DataFrame:
    """Today: a Recreation group Pat teaches and one nobody is teaching, and an Equestrian lesson Sky teaches."""
    day = TODAY.isoformat()
    return events(
        ev("AR - Pat Group", start=f"{day} 09:00", end=f"{day} 11:00", staff=["pat-ember"], event_id="pat"),
        ev("AR - Open Group", start=f"{day} 12:00", end=f"{day} 13:00", notes="NOT STAFFED", event_id="open"),
        ev("EQ - Sample Lesson", start=f"{day} 10:00", end=f"{day} 11:00", department="Equestrian",
           staff=["sky-larch"], event_id="eq"),
    )


def _lines(db: Store, role: str, programs=(), violations=None, whole: bool = False) -> list[str]:
    ctx = context(db, role, programs=programs, evs=_two_programs())
    return [overview.words(r, "today") for r in todo.program_lines(ctx, TODAY, violations, whole=whole)]


def test_program_lines_follow_my_programs_and_leadership_reads_every_program():
    db = fresh()
    rec, eq = "Recreation today: 2 lessons · 1 needs an instructor · 1 ready", "Equestrian today: 1 lesson ready"
    # A program manager reads My programs, in their order, one with nothing on that day too.
    assert _lines(db, PM, ["Recreation"]) == [rec]
    assert _lines(db, PM, ["Equestrian", "Recreation"]) == [eq, rec]
    assert _lines(db, PM, ["Recreation", "Ski & Snowboard"]) == [rec, "Ski & Snowboard today: no lessons"]
    # "Whole center", or no program picked, and Leadership: every program with lessons that day.
    assert _lines(db, PM, ["Recreation"], whole=True) == _lines(db, PM) == _lines(db, LEAD) == [rec, eq]
    # The roles that don't run programs get none: their tiles say their day.
    for role in ("Volunteer team", "Lodge & operations", "Group reservations", STAFF, VOL):
        assert _lines(db, role, whole=True) == [], role


def test_program_lines_count_the_open_conflicts_of_their_own_day():
    def hit(day: date, ids: tuple) -> rules.Violation:
        return rules.Violation("room_double_booked", "Room double-booked", day, ids, "MPR2", "Two bookings at once.")

    found = rules.violations_frame([hit(TODAY, ("open", "eq")), hit(date(2026, 12, 17), ("pat",))])
    assert _lines(fresh(), LEAD, violations=found) == [
        "Recreation today: 2 lessons · 1 needs an instructor · 1 ready · 1 conflict",
        "Equestrian today: 1 lesson · 1 ready · 1 conflict"]


# ---------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------
# Each role's Home opens on its own first part (Home, round 2), the first box under the toolbar and the switcher.
FIRST_PART = {LEAD: "rb_hold_home_chips", PM: "rb_hold_home_chips", "Volunteer team": "rb_hold_signoff_home",
              "Lodge & operations": "rb_hold_lodge_counts", "Group reservations": "rb_hold_groups_counts",
              STAFF: "rb_my_cols", VOL: "rb_hold_next"}


def _top_keys(at) -> list[str]:
    """The keys of the page's top-level parts, in the order drawn (the toolbar and the switchers left out: the Program
    switcher, and a Ski & Snowboard staff member's My day | Front desk, views/front_desk.py)."""
    from roundup.views import front_desk
    keys = [str(getattr(at.main.children[i], "key", "") or "") for i in sorted(at.main.children)]
    return [k for k in keys if k and k not in ("home_toolbar", "home_program_row", front_desk.ROW)]


@pytest.mark.parametrize("role", [r for r in C.VIEW_ROLES if r != C.DISPLAY_ROLE])
def test_home_starts_with_what_each_role_needs_first_and_keeps_to_do(monkeypatch, role):
    """A program manager and Leadership open on the day's chips (To do one click away, folded), the volunteer team on
    the urgent spots to offer and its coverage board, Lodge & operations and Group reservations on their count lines,
    a staff member on their day and a volunteer on their spots or shifts. To do is on every planner's Home."""
    at = run_page(monkeypatch, "home", role)
    assert errors(at) == []
    assert len(h1s(at)) == 1
    assert _top_keys(at)[0] == FIRST_PART[role], _top_keys(at)
    h2s = [m.value for m in at.markdown if "<h2" in m.value]
    if role == VOL:  # Spots that need you, the shift card, then To do (views/volunteer_day.py), when there is any
        assert h2s and any(w in h2s[0] for w in ("Spots that need you", "To do", "Your shifts"))
        return
    assert any(">To do<" in h for h in h2s), h2s
    if role == STAFF:  # their working day (views/my_day.py): the day on the left, To do in the right column
        assert ">Today<" in h2s[0]
    if role == LEAD:  # Whole center: Programs today, worst first, before To do
        assert "worst first" in h2s[0]
    if role == "Volunteer team":
        assert "Urgent spots to offer (" in h2s[0] and ">Volunteer coverage<" in h2s[1] and ">To do<" in h2s[2]
    if role == "Group reservations":  # its groups table, then the holds to follow up, then To do
        assert "Holds to follow up" in h2s[0]


@pytest.mark.parametrize("role", [PM, LEAD, "Volunteer team", "Lodge & operations", "Group reservations"])
def test_whole_center_reads_a_row_per_program_before_to_do(monkeypatch, role):
    """A program manager and Leadership read every program's day on Whole center's scoreboard (views/center_home.py),
    worst first, a row per program with lessons that day, before To do (folded: "All of To do (N)"). The other roles
    have no program rows: their own count lines say their day."""
    from roundup.views import center_home

    from .test_manager_boards import TODO_FOLD, _at, _order
    at = run_page(monkeypatch, "home", role)
    assert errors(at) == []
    if role == PM:  # one program at a time (views/manager_home.py): the scoreboard is Whole center's
        assert center_home.SCOREBOARD not in _top_keys(at)
        at.segmented_control(key="home_program").set_value("Whole center").run()
        assert errors(at) == []
    names = [unescape(b.label).replace(ui.ZWSP, "") for b in at.button
             if str(b.key or "").startswith("home-sb-") and str(b.key).endswith("-name")]
    if role not in todo.LINE_ROLES:
        assert center_home.SCOREBOARD not in _top_keys(at) and not names
        assert not [m for m in at.markdown if "rb-plines" in str(m.value)]
        return
    order = _order(at.main)
    assert _at(order, "rb_hold_home_chips") < _at(order, center_home.SCOREBOARD) < _at(order, TODO_FOLD)
    assert names and all(n in C.DEPARTMENT_CALENDARS for n in names), names
    if role == PM:  # Whole center: every program with lessons that day, My programs' among them
        assert set(at.session_state["view_depts"]) <= set(names)


def _store(at):
    """The store the page wrote to: this session's sample copy (or the one shared copy, if sample mode
    keeps one for everybody)."""
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


def _button(at, ending: str):
    return next((b for b in at.button if str(b.key or "").endswith(ending)), None)


def test_a_staff_member_confirms_a_shift_from_home(monkeypatch):
    at = run_page(monkeypatch, "home", STAFF)
    yes = _button(at, "-yes")
    if yes is None:
        pytest.skip("No shift to confirm in the sample on this date")
    sid = at.session_state["view_person"]
    before = len(_store(at).rows("confirmations"))
    yes.click().run()
    assert errors(at) == []
    rows = _store(at).rows("confirmations")
    assert len(rows) == before + 1
    new = rows.iloc[-1]
    assert (new["staff_id"], new["state"], new["status"], new["by_role"]) == (sid, "confirmed", "active", STAFF)
    log = _store(at).rows("audit_log").iloc[-1]
    assert log["role"] == STAFF and " confirmed: " in log["summary"]
    assert any("Confirmed: " in m.value for m in at.markdown)


def test_a_staff_member_says_they_cant_make_a_shift_from_home(monkeypatch):
    at = run_page(monkeypatch, "home", STAFF)
    no = _button(at, "-no")
    if no is None:
        pytest.skip("No shift to answer in the sample on this date")
    # The note is a fixed choice, never free text, so no reason can be written down.
    assert not [t for t in at.text_input if str(t.key or "").endswith("-note")]
    note = next(r for r in at.radio if str(r.key or "").endswith("-note"))
    assert list(note.options) == list(store.ANSWER_NOTES)
    assert any("Roundup never asks for or keeps a reason." in c.value for c in at.caption)
    note.set_value(store.ANSWER_NOTES[1]).run()
    _button(at, "-no").click().run()
    assert errors(at) == []
    new = _store(at).rows("confirmations").iloc[-1]
    assert (new["state"], new["note"]) == ("declined", "I could swap with someone")
    assert "swap" not in _store(at).rows("audit_log").iloc[-1]["summary"]  # the note stays out of the log
    assert any("Got it: you can" in m.value for m in at.markdown)


def test_my_schedule_shows_whether_each_shift_is_confirmed(monkeypatch):
    for role in (STAFF, VOL, PM):
        at = run_page(monkeypatch, "my", role)
        assert errors(at) == []
        assert h1s(at) and "My schedule" in h1s(at)[0]
    at = run_page(monkeypatch, "my", STAFF)
    shown = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "Confirm each shift" in shown
    yes = _button(at, "-yes")
    if yes is not None:
        assert "Not confirmed yet" in shown
        yes.click().run()
        assert errors(at) == [] and _store(at).rows("confirmations").iloc[-1]["state"] == "confirmed"


def _opens_on(at) -> list[str]:
    """The tab each set of tabs on the page opens on (st.tabs(default=...))."""
    found = []

    def walk(node) -> None:
        proto = getattr(node, "proto", None)
        try:
            kind = proto.WhichOneof("type") if proto is not None else None
        except (AttributeError, ValueError, TypeError):
            kind = None
        if kind == "tab_container":
            labels = [c.proto.label for c in node.children.values()]
            found.append(labels[proto.tab_container.default_tab_index])
        for child in getattr(node, "children", {}).values():
            walk(child)

    walk(at._tree)
    return found


def test_to_do_links_open_the_right_tab(monkeypatch):
    # ... and Home's On duty link to Who's free (home.duty_links, ?tab=free). Wave 17: Assignments' drafts tab carries
    # its count ("Drafts (1)") and comes first while there are drafts to publish, and its old Needs someone address
    # opens Open needs (tests/test_assignments_page.py).
    for page, tab, word in (("team", "To approve", "approve"), ("assign", "Drafts", "drafts"),
                            ("assign", "Your changes", "changes"),
                            ("needs", "Volunteers", "volunteers"), ("needs", "Who's free", "free")):
        at = run_page(monkeypatch, page, PM, {"tab": word})
        assert errors(at) == []
        # A tab may carry its count ("Drafts (1)", "To approve (3)").
        assert [t for t in _opens_on(at) if t == tab or t.startswith(f"{tab} (")], (tab, _opens_on(at))
        # Assignments opens on its drafts when it has some, else on Your changes; Team availability's To approve is
        # its first tab (Wave 18), so it opens there anyway.
        if page not in ("assign", "team"):
            assert tab not in _opens_on(run_page(monkeypatch, page, PM))


def test_show_all_counts_what_the_headline_counts():
    """'You have 9 things to do' over 'Show all 10' (cp3a #48): both count the same things, never "Confirm all N days
    at once" (a shortcut for rows already counted) nor a row for information."""
    rows = [todo.Todo(key="confirm-a", title="Confirm Thu Dec 24: your shift"),
            todo.Todo(key="confirm-b", title="Confirm Fri Dec 25: 2 lessons"),
            todo.Todo(key=f"{todo.ALL_DAYS}s-1", title="Confirm all 2 days at once"),
            todo.Todo(key="fyi", title="Pick up Archery · Open Group", info=True)]
    assert [t.key for t in todo.work(rows)] == ["confirm-a", "confirm-b"]
    assert todo.headline(rows).startswith("You have 2 things to do.")
    src = (C.ROOT / "roundup" / "views" / "home.py").read_text(encoding="utf-8")
    assert "many = len(todo.work(found)) or len(found)" in src and 'f"Show all {many}"' in src


def test_one_date_format_and_lodge_turnovers_in_words():
    """To do wrote "Sat, Jan 9" where every other page writes "Sat Jan 2", and Lodge's turnover row read "today ·
    Sun, Dec 27: 0 out, 1 in" (cp3a #22)."""
    assert todo.day_words(date(2026, 12, 21), date(2026, 12, 14)) == "Mon Dec 21"
    assert todo.due_words(date(2027, 1, 8), date(2026, 12, 14)) == "due Fri Jan 8"
    day = {"day": date(2026, 12, 27), "out": 0, "in": 1}
    assert todo.turnover_words([day]) == "1 check-in"  # its day is the row's `when`
    assert todo.turnover_words([{**day, "out": 2, "in": 1}]) == "2 check-outs, 1 check-in"
    two = [day, {"day": date(2026, 12, 28), "out": 2, "in": 0}]
    assert todo.turnover_words(two) == "Sun Dec 27: 1 check-in · Mon Dec 28: 2 check-outs"


def test_a_weekly_hit_whose_week_is_over_is_never_asked_again():
    """cp3a #50: on Sunday evening, "Give Pat a second day off in the week of Dec 21" can change nothing once Pat has no
    booking left that week, so Only Leadership decides (and its To do row) drop it; too few hours can be made up any
    day of the week, until its Sunday has gone by; every other rule is untouched."""
    staff = staff_df(person("pat", name="Pat Example"))
    df = events(ev("AR - Morning", staff=["pat"], start="2026-12-27 09:00", end="2026-12-27 10:00"))
    off = {"rule_id": "days_off", "date": date(2026, 12, 21), "subject": "Pat Example",
           "recommendation": "Give Pat Example a second day off in the week of Dec 21."}
    assert todo.week_over(off, df, staff, datetime(2026, 12, 27, 19, 0))
    assert not todo.week_over(off, df, staff, datetime(2026, 12, 27, 8, 0))  # the Sunday lesson is still to come
    under = {**off, "rule_id": "weekly_hours", "recommendation": "Add 4 hours for Pat Example."}
    assert not todo.week_over(under, df, staff, datetime(2026, 12, 27, 19, 0))
    assert todo.week_over(under, df, staff, datetime(2026, 12, 28, 7, 0))
    assert not todo.week_over({**off, "rule_id": "room_double_booked"}, df, staff, datetime(2026, 12, 28, 7, 0))
    kept = todo.weeks_still_open(pd.DataFrame([off, under]), df, staff, datetime(2026, 12, 27, 19, 0))
    assert list(kept["rule_id"]) == ["weekly_hours"]
