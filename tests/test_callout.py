"""Someone called out (roundup/views/callout.py): from the person to every shift they leave, with who could cover
each; and a hand up for an open need ("I can take this", "I can help").

- store.decline_shifts: one "can't make it" per shift, in one transaction, with no note, and the audit log's
  words as confirm_shift writes them; a shift already said no to is left as it is.
- fixes.cover and left_out: who could cover (never the person who called out, never a volunteer), My programs
  first, and a plain reason for everyone else who could do it. rules.why_not gives free_staff's answer, which
  the refactor left as it was.
- Assign and publish on one of the shifts lowers Home's red tile by 1 and clears its To do item.
- The page: closed to roles that don't assign; Mark them out, then Assign beside a name and publish.
- Hands up: only your own, nothing written; they reach the program manager's To do (the volunteer team's for a
  volunteer, counted and never named).

Invented data only: invented people and bookings, and the committed sample (searched for what a test needs,
never named here), with the clock pinned."""
from __future__ import annotations

import re
from datetime import date, timedelta

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, fixes, needs, people, planning, rules, store, todo, ui
from roundup.store import NotAllowed
from roundup.views import assign, callout, fill
from roundup.views import needs as needs_page

from .conftest import ev, events, person, staff_df
from .test_home import tile, tiles
from .test_pages import RUNNER, errors, h1s, helps
from .test_todo import NOW, PM, STAFF, TODAY, VOL, context, fresh

LEAD, VT = "Leadership", "Volunteer team"
THU, FRI = date(2026, 12, 17), date(2026, 12, 18)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)   # never the real time of day
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)


def crew() -> pd.DataFrame:
    """Pat calls out. Sky and Lark are free; the rest each have a reason not to be; Ivy teaches another program
    (not in the pool); Wren is a volunteer (never listed)."""
    return staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"),
                    person("rowan-ash", name="Rowan Ash"), person("fern-oak", name="Fern Oak"),
                    person("moss-reed", name="Moss Reed", max_hours=10), person("dale-ridge", name="Dale Ridge"),
                    person("lark-pine", name="Lark Pine", department="Adventure"),
                    person("ivy-dale", name="Ivy Dale", department="Equestrian"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False))


def week() -> pd.DataFrame:
    """Pat's three shifts over two days, and what keeps the others busy."""
    dale = [ev(f"AR - Dale {d}", start=f"2026-12-{d} 07:00", end=f"2026-12-{d} 08:00", staff=["dale-ridge"],
               event_id=f"dale-{d}") for d in (14, 15, 16, 18, 19)]  # five days that week, but not Thursday
    return events(
        ev("AR - Morning Group", start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"], event_id="m"),
        ev("AR - Afternoon Group", start=f"{THU} 12:45", end=f"{THU} 14:00", staff=["pat-ember"], event_id="a"),
        ev("AR - Friday Group", start=f"{FRI} 09:00", end=f"{FRI} 11:00", staff=["pat-ember"], event_id="f"),
        ev("AR - Sky Group", start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["rowan-ash"], event_id="r"),
        ev("AR - Long Day", start="2026-12-14 08:00", end="2026-12-14 17:30", staff=["moss-reed"], event_id="l"),
        *dale)


def ctx_for(db: store.Store, role: str = PM, staff_id: str = "", programs=("Recreation",)) -> ui.Context:
    return context(db, role, staff_id, programs=list(programs) if role == PM else (), evs=week(), staff=crew())


def with_fern_off(db: store.Store) -> store.Store:
    db.propose_availability(PM, "", "fern-oak", "Added Fern Oak: time off", "availability_exceptions",
                            day=THU.isoformat(), kind="off", start_time=None, end_time=None)
    return db


def mark_pat_out(db: store.Store, role: str = PM) -> list[int]:
    return db.decline_shifts(role, "", "pat-ember", ["m", "a", "f"],
                             summaries={"m": "Pat E. can't make it: AR - Morning Group, Thu Dec 17 at 9:00 AM"})


# ---------------------------------------------------------------------------
# Mark them out (store.decline_shifts)
# ---------------------------------------------------------------------------
def test_mark_them_out_says_cant_make_it_for_each_shift_with_no_note():
    db = fresh()
    ids = mark_pat_out(db)
    rows = db.rows("confirmations")
    assert len(ids) == 3 and sorted(rows["event_id"]) == ["a", "f", "m"]
    assert set(rows["state"]) == {store.DECLINED} and set(rows["staff_id"]) == {"pat-ember"}
    assert rows["note"].isna().all() and set(rows["by_role"]) == {PM} and set(rows["status"]) == {"active"}
    log = db.rows("audit_log")
    log = log[log["table_name"] == "confirmations"]
    assert len(log) == 3 and set(log["action"]) == {"added"}
    assert all("can't make it" in s.lower() for s in log["summary"])  # confirm_shift's words, never a reason
    assert "Pat E. can't make it: AR - Morning Group, Thu Dec 17 at 9:00 AM" in set(log["summary"])
    # Marked out again: what's already said stands (a cover found since stays found).
    assert mark_pat_out(db) == [] and len(db.rows("confirmations")) == 3


def test_mark_them_out_is_one_transaction_and_only_for_roles_that_answer_for_others(monkeypatch):
    db = fresh()
    with pytest.raises(NotAllowed):
        db.decline_shifts(STAFF, "sky-larch", "pat-ember", ["m"])  # a staff member answers only for themselves
    assert db.decline_shifts(STAFF, "pat-ember", "pat-ember", ["m"])  # ... which they may
    calls = {"n": 0}
    real = db._answer

    def second_fails(*a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("the disk is full")
        return real(*a, **k)
    monkeypatch.setattr(db, "_answer", second_fails)
    with pytest.raises(RuntimeError):
        db.decline_shifts(LEAD, "", "pat-ember", ["a", "f"])
    assert list(db.rows("confirmations")["event_id"]) == ["m"]  # nothing of the failed batch was written


def test_the_page_lists_the_shifts_they_are_on_and_then_the_ones_they_left():
    db = fresh()
    ctx = ctx_for(db)
    days = [THU, FRI]
    on, off = callout.shifts(ctx, "pat-ember", days, NOW)
    assert list(on["event_id"]) == ["m", "a", "f"] and off.empty
    mark_pat_out(db)
    ctx = ctx_for(db)
    on, off = callout.shifts(ctx, "pat-ember", days, NOW)
    assert on.empty and list(off["event_id"]) == ["m", "a", "f"]
    assert all(callout.staffing_need(e) == "instructor" for e in off.to_dict("records"))
    # Shifts already over aren't listed: at 11:30 AM on Thursday the morning group is over.
    later = pd.Timestamp(f"{THU} 11:30").to_pydatetime()
    assert list(callout.shifts(ctx, "pat-ember", days, later)[1]["event_id"]) == ["a", "f"]


def test_time_off_for_the_days_is_added_at_once_with_no_reason_and_only_once():
    db = fresh()
    ctx = ctx_for(db)
    assert callout.add_time_off(ctx, "pat-ember", [THU, FRI]) == 2
    rows = db.rows("availability_exceptions")
    assert sorted(rows["day"]) == [THU.isoformat(), FRI.isoformat()] and set(rows["kind"]) == {"off"}
    assert set(rows["status"]) == {"approved"} and rows["start_time"].isna().all()  # all day, approved at once
    assert callout.add_time_off(ctx_for(db), "pat-ember", [THU, FRI]) == 0  # already off: nothing added twice
    log = db.rows("audit_log")
    assert list(log.loc[log["table_name"] == "availability_exceptions", "summary"]) == [
        "Added Pat Ember: time off, Thu Dec 17, all day", "Added Pat Ember: time off, Fri Dec 18, all day"]


def test_who_called_out_lists_staff_only_my_programs_first():
    crew_ = staff_df(*[person(**p) for p in (
        {"staff_id": "ivy-dale", "name": "Ivy Dale", "department": "Equestrian"},
        {"staff_id": "sky-larch", "name": "Sky Larch"},
        {"staff_id": "ash-moor", "name": "Ash Moor"},
        {"staff_id": "ash-moor-2", "name": "Ash Moor", "department": "Equestrian"},
        {"staff_id": "wren-vale", "role": "volunteer", "name": "Wren Vale", "hourly": False})])
    pm = context(fresh(), PM, programs=["Recreation"], evs=week(), staff=crew_)
    assert list(callout.people_list(pm).items()) == [
        ("ash-moor", "Ash Moor · Recreation"), ("sky-larch", "Sky Larch"), ("ash-moor-2", "Ash Moor · Equestrian"),
        ("ivy-dale", "Ivy Dale")]  # a name two people share says whose program; never a volunteer
    assert list(callout.people_list(context(fresh(), LEAD, evs=week(), staff=crew_))) == [
        "ash-moor", "ash-moor-2", "ivy-dale", "sky-larch"]  # every program: by name


def test_a_shift_card_says_all_day_for_a_booking_that_takes_the_day():
    duty = ev("MOD: Pat", start=f"{THU} 00:00", end=f"{FRI} 00:00", all_day=True, staff=["pat-ember"])
    assert callout.when(duty) == "Thu Dec 17, all day"
    assert callout.when(ev(start=f"{THU} 09:00", end=f"{THU} 11:00")) == "Thu Dec 17, 9:00 AM–11:00 AM"


def test_marking_out_says_what_it_did_in_real_plurals():
    """One line, counted as the cover plan under it lists the shifts (cp2 #31)."""
    assert callout.marked_words("Pat E.", 3) == "Marked Pat E. out of 3 shifts · 3 need someone"
    assert callout.marked_words("Pat E.", 1, off_days=2) == ("Marked Pat E. out of 1 shift · 1 needs someone · "
                                                             "Time off added for 2 days.")
    # Counted from what each shift needs now, as its row says it: some still have someone on them.
    assert callout.marked_words("Pat E.", 2, 2) == "Marked Pat E. out of 4 shifts · 2 need someone · 2 still have someone"
    assert callout.marked_words("Pat E.", 1, 1, spare=1) == (
        "Marked Pat E. out of 3 shifts · 1 needs someone · 1 still has someone · 1 needs nobody else")
    assert callout.marked_words("Pat E.", 0, 1) == "Marked Pat E. out of 1 shift · 1 still has someone"
    assert callout.marked_words("Pat E.", 0, 2, off_days=1) == ("Marked Pat E. out of 2 shifts · 2 still have someone · "
                                                                "Time off added.")
    assert callout.marked_words("Pat E.", 0, spare=2) == "Marked Pat E. out of 2 shifts · 2 need nobody else"
    assert callout.covered_words(["Sky L."]) == "Covered: Sky L. is on it."
    assert callout.covered_words(["Sky L.", "Lark P."]) == "Covered: Sky L. and Lark P. are on it."


def test_marking_out_counts_what_each_shift_needs_once_they_are_off_it():
    """Pat is alone on the morning group, teaches the afternoon one with Sky, and is the only one at a meeting.
    Marked out of all three: the morning group needs someone, the afternoon one still has Sky, and the meeting needs
    nobody else. The words count each as its card below says it, never "each now needs someone" for all three."""
    db = fresh()
    evs = events(ev("AR - Morning Group", start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"], event_id="m"),
                 ev("AR - Afternoon Group", start=f"{THU} 12:45", end=f"{THU} 14:00", staff=["pat-ember", "sky-larch"],
                    event_id="a"),
                 ev("Planning meeting", start=f"{FRI} 08:00", end=f"{FRI} 08:30", staff=["pat-ember"],
                    event_type="meeting", code="", event_id="meet"))
    db.decline_shifts(PM, "", "pat-ember", ["m", "a", "meet"])
    ctx = context(db, PM, programs=["Recreation"], evs=evs, staff=crew())
    assert callout.staffing_need(ctx.by_id["m"]) == "instructor" and callout.staffing_need(ctx.by_id["a"]) == ""
    assert callout.marked_counts(ctx, ["m", "a", "meet"]) == (1, 1, 1)
    assert callout.marked_words("Pat E.", *callout.marked_counts(ctx, ["m", "a"])[:2]) == (
        "Marked Pat E. out of 2 shifts · 1 needs someone · 1 still has someone")


def test_a_day_already_off_is_said_under_the_pickers_and_left_out_of_the_time_off_box():
    db = fresh()
    db.propose_availability(PM, "", "pat-ember", "Added Pat Ember: time off", "availability_exceptions",
                            day=THU.isoformat(), kind="off", start_time=None, end_time=None)
    ctx = ctx_for(db)
    plain = (lambda s: s.replace("\u00a0", " "))
    assert callout.off_already(ctx, "pat-ember", [THU, FRI]) == [THU]
    assert callout.off_already(ctx, "sky-larch", [THU, FRI]) == []
    assert plain(callout.days_words([THU])) == "Thu Dec 17"
    assert plain(callout.days_words([THU, FRI, FRI + timedelta(days=1)])) == "Thu Dec 17, Fri Dec 18 and Sat Dec 19"
    # The box names only the days it would add: none already off, the one left, the others, or no box at all.
    assert callout.off_label([THU, FRI], []) == "Also add time off for these days"
    assert plain(callout.off_label([THU, FRI], [THU])) == "Also add time off for Fri Dec 18"
    assert callout.off_label([THU, FRI, FRI + timedelta(days=1)], [THU]) == "Also add time off for the other 2 days"
    assert callout.off_label([THU], [THU]) == ""


# ---------------------------------------------------------------------------
# Who could cover, and why not
# ---------------------------------------------------------------------------
def test_who_could_cover_leaves_out_the_person_and_says_why_for_everyone_else():
    db = with_fern_off(fresh())
    mark_pat_out(db)
    ctx = ctx_for(db)
    morning = ctx.by_id["m"]
    free, left = fixes.cover(morning, ctx.snap.events, ctx.snap.staff, ctx.plans, mine=["Recreation"],
                             instead_of="pat-ember")
    # Free then: Sky (My programs) before Lark (Adventure, in the program's pool too). Never Pat, never a volunteer.
    assert [p["staff_id"] for p in free] == ["sky-larch", "lark-pine"]
    why = {p["staff_id"]: w for p, w in left}
    assert why == {"dale-ridge": "would have fewer than 2 days off this week",
                   "fern-oak": "on time off",
                   "moss-reed": "would go over 10 hours this week",
                   "pat-ember": "said they can't make it",
                   "rowan-ash": "already on Archery \u00b7 Sky Group then (9:00 AM–11:00 AM)"}
    assert [p["name"] for p, _ in left] == sorted(p["name"] for p, _ in left)  # by name
    # Everyone in the program's pool is either free or has a reason; nobody is both, and Ivy (Equestrian) and Wren
    # (a volunteer) are neither.
    assert not set(why) & {p["staff_id"] for p in free} and not {"ivy-dale", "wren-vale"} & (set(why) | {
        p["staff_id"] for p in free})
    # The same people as Details' best fit (free_people), only in another order.
    assert {p["staff_id"] for p in fixes.free_people(morning, ctx.snap.events, ctx.snap.staff, ctx.plans,
                                                     n=99)} == {p["staff_id"] for p in free}
    # No reason for time off is ever kept or said: "on time off" is all.
    assert all("time off" not in w or w == "on time off" for _, w in left)


def _free_staff_before(candidate, people_by_id, pool, week_hours, week_days):
    """rules.free_staff as it was before why_not (Dec 21, 2026): the refactor must give the same people."""
    pad_s, pad_e = rules.padded_window(candidate)
    need_h = (pad_e - pad_s).total_seconds() / 3600
    d = candidate["start"].date()
    min_off = rules.min_days_off()
    free = []
    for p in (pool.to_dict("records") if isinstance(pool, pd.DataFrame) else pool):
        sid = p["staff_id"]
        evs = people_by_id.get(sid, [])
        if any(e["event_type"] == "time off" for e in evs):
            continue
        timed = [e for e in evs if not e["all_day"]]
        if any(e["event_type"] not in C.SHIFT_EVENT_TYPES and rules.staff_overlap(candidate, e) for e in timed):
            continue
        on_shift = any(e["event_type"] in C.SHIFT_EVENT_TYPES and e["start"] <= pad_s and e["end"] >= pad_e
                       for e in timed)
        if not on_shift:
            limit = rules.hour_limit(p)
            if limit is not None and week_hours.get(sid, 0.0) + need_h > limit:
                continue
            days = week_days.get(sid, set())
            if p["role"] not in C.NO_DAYS_OFF_RULE_ROLES and d not in days and len(days) >= 7 - min_off:
                continue
        free.append(sid)
    return free


def test_why_not_never_disagrees_with_free_staff_and_free_staff_is_unchanged(sample_snapshot):
    """On the sample's busiest days, every program time block: free_staff lists the same people as before, and
    why_not gives a reason for exactly the people it leaves out."""
    staff = sample_snapshot.staff[sample_snapshot.staff["role"] != "volunteer"]
    checked = left_out = 0
    for d in (date(2026, 12, 12), date(2026, 12, 16), date(2026, 12, 19)):
        by_person, hours, days = rules.staff_week(sample_snapshot.events, d)
        for hour in (8, 9, 10, 12, 13, 15):
            start = pd.Timestamp(f"{d} {hour:02d}:00")
            cand = {"event_id": rules.CANDIDATE_ID, "source": "candidate", "start": start,
                    "end": start + pd.Timedelta(hours=2), "buffer_before_min": 15, "buffer_after_min": 15,
                    "event_type": "day group", "all_day": False, "title": "", "staff": [], "group_name": ""}
            got = rules.free_staff(cand, by_person, staff, hours, days)
            assert got == _free_staff_before(cand, by_person, staff, hours, days)
            for p in staff.to_dict("records"):
                code, _ = rules.why_not(cand, p, by_person.get(p["staff_id"], []), hours.get(p["staff_id"], 0.0),
                                        days.get(p["staff_id"], set()))
                assert (code == "") == (p["staff_id"] in got)
                left_out += bool(code)
            checked += 1
    assert checked == 18 and left_out  # the sample has people busy then


def test_staff_week_reads_what_who_is_free_reads(sample_snapshot):
    """rules.staff_week is the day and week needs.who_is_free works out for free_staff: the same people free."""
    d = date(2026, 12, 16)
    start, end = pd.Timestamp(f"{d} 09:00"), pd.Timestamp(f"{d} 11:00")
    by_person, hours, days = rules.staff_week(sample_snapshot.events, d)
    cand = {"event_id": rules.CANDIDATE_ID, "source": "candidate", "start": start, "end": end,
            "buffer_before_min": 0, "buffer_after_min": 0, "event_type": "day group", "all_day": False,
            "title": "", "staff": [], "group_name": ""}
    pool = sample_snapshot.staff[sample_snapshot.staff["role"] != "volunteer"]
    free = set(needs.who_is_free(sample_snapshot.events, sample_snapshot.staff, start, end)["staff_id"])
    assert free and free == set(rules.free_staff(cand, by_person, pool, hours, days))


# ---------------------------------------------------------------------------
# Covering one shift updates Home
# ---------------------------------------------------------------------------
def _publish(ctx: ui.Context, event_id: str, staff_id: str) -> None:
    """What the Assign form's "Assign and publish" does (assign.save_assignment): a draft, published at once."""
    draft = ctx.store.add("assignments", ctx.view.role, f"Draft: {staff_id} on {event_id}",
                          created_by_role=ctx.view.role, status="draft", event_id=event_id, kind="staff",
                          value=staff_id, replaces="")
    assign.publish_drafts(ctx, "assignments", [draft], f"Published: {staff_id} on {event_id}")


def test_assign_and_publish_on_one_shift_lowers_the_red_tile_by_one_and_clears_its_to_do():
    db = fresh()
    assert tile(tiles(ctx_for(db), THU), "needs")["n"] == 0
    mark_pat_out(db)
    ctx = ctx_for(db)
    red = tile(tiles(ctx, THU), "needs")
    assert red["n"] == 2 and set(red["ids"]) == {"m", "a"}
    titles = [t.title for t in todo.items(ctx, now=NOW)]
    assert {"Find someone else for Archery · Morning Group", "Find someone else for Archery · Afternoon Group",
            "Find someone else for Archery · Friday Group"} <= set(titles)
    _publish(ctx, "m", "sky-larch")
    ctx = ctx_for(db)
    red = tile(tiles(ctx, THU), "needs")
    assert red["n"] == 1 and red["ids"] == ["a"]
    titles = [t.title for t in todo.items(ctx, now=NOW)]
    assert "Find someone else for Archery · Morning Group" not in titles
    assert "Find someone else for Archery · Afternoon Group" in titles
    assert callout.staffing_need(ctx.by_id["m"]) == ""  # covered: the page says so in its card


# ---------------------------------------------------------------------------
# Hands up: "I can take this", "I can help"
# ---------------------------------------------------------------------------
def test_a_hand_is_only_your_own_and_keeps_nothing_written():
    db = fresh()
    first = db.offer_help(STAFF, "sky-larch", "m", "instructor", "Sky L. can take AR - Morning Group")
    assert db.offer_help(STAFF, "sky-larch", "m", "instructor") == first  # said twice: still one hand
    with pytest.raises(NotAllowed):
        db.offer_help(PM, "", "m", "instructor")  # a manager assigns instead
    with pytest.raises(NotAllowed):
        db.withdraw_help(STAFF, "rowan-ash", first)  # someone else's hand
    rows = db.rows("help_offers")
    assert len(rows) == 1 and set(rows.columns) == set(store.columns("help_offers"))
    assert not {"note", "reason", "details"} & set(rows.columns)  # nowhere to write a reason
    db.withdraw_help(STAFF, "sky-larch", first)
    assert db.get("help_offers", first)["status"] == store.HELP_WITHDRAWN
    assert callout.hands(db, "m").empty
    log = db.rows("audit_log")
    assert list(log.loc[log["table_name"] == "help_offers", "action"]) == ["added", "withdrawn"]


def test_i_can_take_this_reaches_the_program_managers_to_do_until_the_shift_is_covered():
    db = fresh()
    mark_pat_out(db)
    db.offer_help(STAFF, "sky-larch", "m", "instructor", "Sky L. can take AR - Morning Group")
    found = todo.items(ctx_for(db), now=NOW)
    [hand] = [t for t in found if t.key == "hands-m"]
    assert hand.title == "Assign Sky L. to Archery · Morning Group"  # a To do starts with what to do
    # One row for the booking: the shift Pat can't make is the hand's, saying both.
    assert hand.detail == "Pat E. can't make it · Sky L. says they can take it · 9:00 AM–11:00 AM · The Ranch"
    assert "Find someone else for Archery · Morning Group" not in [t.title for t in found]
    assert todo.headline(found).startswith("You have ") and "First: assign Sky L. to Archery · Morning Group" in \
        todo.headline(found)
    # Two hands up for one booking: one row, counted.
    db.offer_help("Staff member", "lark-pine", "m", "instructor")
    [two] = [t for t in todo.items(ctx_for(db), now=NOW) if t.key == "hands-m"]
    assert two.title == "Pick who takes Archery · Morning Group" and "2 people say they can take it" in two.detail
    assert (hand.action, hand.page, hand.params, hand.label) == ("assign", "assign", {"event": "m"}, "Assign")
    assert found.index(hand) < next(i for i, t in enumerate(found) if t.key.startswith("noinst-") or
                                    t.key.startswith("declined-"))
    assert any(t.key == "hands-m" for t in todo.items(ctx_for(db, LEAD), now=NOW))  # Leadership too
    _publish(ctx_for(db), "m", "sky-larch")
    assert not [t for t in todo.items(ctx_for(db), now=NOW) if t.key.startswith("hands-")]


def test_i_can_help_reaches_the_volunteer_team_counted_and_never_named():
    db = fresh()
    evs = events(ev("AR - Open Group", start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"],
                    notes="Interns/Volunteer: 2 needed", event_id="v"))
    db.offer_help(VOL, "wren-vale", "v", "volunteers", "A volunteer can help with AR - Open Group", volunteer=True)
    ctx = context(db, VT, evs=evs, staff=crew())
    [hand] = [t for t in todo.items(ctx, now=NOW) if t.key == "hands-v"]
    assert hand.title == "Offer Archery · Open Group to the volunteer who can help"
    assert (hand.page, hand.params, hand.label) == ("needs", {"offer": "v"}, "Offer it to them")
    assert "Wren" not in hand.title + hand.detail
    assert set(db.rows("audit_log")["summary"]) >= {"A volunteer can help with AR - Open Group"}
    # A program manager's To do has no volunteer's hand.
    assert not [t for t in todo.items(context(db, PM, programs=["Recreation"], evs=evs, staff=crew()), now=NOW)
                if t.key.startswith("hands-")]
    # The volunteer team offers it to them: the volunteer's Home then asks them to pick it up.
    ctx = context(db, VT, evs=evs, staff=crew())
    assert needs_page.helpers_up(ctx, ctx.by_id["v"]) == ["wren-vale"]


def test_who_could_cover_marks_who_said_they_can_take_it():
    p = {"staff_id": "sky-larch", "name": "Sky Larch", "role": "instructor", "department": "Recreation",
         "status": needs.OFF_SHIFT, "usual": "", "hours_this_week": 0.0, "before": "", "after": ""}
    assert "Said they can take it" not in needs_page.person_html(p)
    assert "Said they can take it" not in needs_page.person_html({**p, "hand": False})
    # As a planner's Who could cover has it: a column of numpy booleans, one row's value each.
    marked = pd.DataFrame([p]).assign(hand=[True]).to_dict("records")[0]
    assert "Said they can take it" in needs_page.person_html(marked)
    assert "Said they can take it" in needs_page.person_html({**p, "hand": pd.Series([True]).to_numpy()[0]})


def test_the_hand_words():
    assert callout.hand_words("instructor")[0] == "I can take this"
    assert callout.hand_words("volunteers")[0] == "I can help"
    assert "program manager" in callout.hand_words("staff")[1] and "volunteer team" in callout.hand_words(
        "volunteers")[1]


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def visit(monkeypatch, role: str, at: AppTest | None = None, page: str = "callout", **state) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = at or AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def _texts(at: AppTest) -> str:
    return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])


def _store(at: AppTest) -> store.Store:
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


def test_the_page_is_closed_to_a_role_that_does_not_assign_and_in_no_menu_of_theirs(monkeypatch):
    at = None
    for role in (STAFF, VT):  # a role that works shifts, and one that plans without assigning
        at = visit(monkeypatch, role, at)
        assert errors(at) == [], role
        assert h1s(at) == ["Someone called out"] and helps(at) == 0, role  # no Help for a page they can't use
        said = _texts(at)
        assert "This page is for " in said and "Your shifts, and any shift offered to you, are on Home." in said
        assert [str(link.proto.label) for link in at.main.get("page_link")] == ["Go to Home"], role
        assert not (at.main.button or at.main.selectbox or at.main.date_input or at.main.checkbox), role
        assert "Someone called out" not in [str(link.proto.label) for link in at.sidebar.get("page_link")], role
    for role in (PM, LEAD):
        at = visit(monkeypatch, role, at)
        assert errors(at) == [] and "This page is for" not in _texts(at), role
        assert h1s(at) == ["Someone called out"] and helps(at) == 1, role
        assert "Someone called out" in [str(link.proto.label) for link in at.sidebar.get("page_link")], role
        assert "Pick who called out." in _texts(at)  # it starts by asking whom


def _three_shifts(sample_snapshot) -> tuple[str, list[date]]:
    """A sample instructor (never a volunteer) teaching at least 3 bookings, alone, over 2 days from NOW."""
    staff = sample_snapshot.staff
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    act = rules.active(sample_snapshot.events)
    days = [TODAY, TODAY + timedelta(days=1)]
    win = act[(act["start"] >= pd.Timestamp(NOW)) & (act["start"].dt.date <= days[-1])
              & act["event_type"].isin(C.PROGRAM_EVENT_TYPES) & (act["source"] == "outlook")]
    for sid in sorted(set(staff["staff_id"]) - vols):
        alone = win[win["staff"].apply(lambda s: [x for x in s if x not in vols] == [sid])]
        if len(alone) >= 3 and alone["start"].dt.date.nunique() == 2:
            return sid, days
    pytest.skip("No one in the sample teaches 3 bookings alone over those 2 days")


def _their_program(sample_snapshot, sid: str) -> dict:
    """My programs holding the person, so a program manager's time off for them is added at once (store.decides_for)."""
    staff = sample_snapshot.staff
    return {ui.MY_PROGRAMS_KEY: [staff.loc[staff["staff_id"] == sid, "department"].iloc[0]]}


def test_mark_them_out_then_assign_and_publish_from_the_page(monkeypatch, sample_snapshot):
    sid, days = _three_shifts(sample_snapshot)
    at = visit(monkeypatch, PM, **{callout.WHO: sid, callout.FROM: days[0], callout.TO: days[1]},
               **_their_program(sample_snapshot, sid))
    assert errors(at) == []
    assert h1s(at) == ["Someone called out"]
    db = _store(at)
    before, off_before = len(db.rows("confirmations")), len(db.rows("availability_exceptions"))
    # A day they already have time off on is skipped (the sample seed plants one on the Wednesday).
    plans = planning.Plans.from_store(db)
    want = [d.isoformat() for d in days if not planning.time_off(plans, sid, d)]
    assert want
    [mark] = [b for b in at.button if b.key == "callout_mark"]
    assert re.match(r"Mark .+ out of \d+ shifts", mark.label) and mark.proto.type == "primary"
    at.checkbox(key=callout.OFF).check().run()  # Also add time off for these days
    [mark] = [b for b in at.button if b.key == "callout_mark"]
    mark.click().run()
    assert errors(at) == []
    rows = db.rows("confirmations")
    new = rows.iloc[before:]
    assert len(new) >= 3 and set(new["staff_id"]) == {sid} and set(new["state"]) == {store.DECLINED}
    assert new["note"].isna().all()
    off = db.rows("availability_exceptions").iloc[off_before:]
    assert set(off["staff_id"]) == {sid} and sorted(off["day"]) == want
    said = _texts(at).replace("\u00a0", " ")
    n = len(new)
    line = re.search(rf"Marked .+ out of {n} shifts · (\d+) needs? someone( · .+)? · "
                     + re.escape(assign.time_off_done(True, len(want))), said)
    assert line
    # Out of every shift then: nothing left to mark them out of.
    assert not [b for b in at.button if b.key == "callout_mark"] and not at.checkbox
    labels = " ".join(e.label for e in at.expander)
    assert said.count("rb-plan-head") == int(line.group(1)) and ("Everyone else free then (" in labels or "Not free then:" in labels)
    # Assign beside the first shift's best fit: the check opens under their name (their day, what putting them on
    # it breaks, the Assign form's buttons), then Assign and publish there.
    assign_btn = next(b for b in at.button if b.label == "Assign")
    assign_btn.click().run()
    assert errors(at) == []
    [(form, who)] = [(k, s) for k, s in at.session_state[fill.UNDER].items() if s]
    assert assign_btn.key == ui.wkey(form, "assign", who)
    publish = next(b for b in at.button if str(b.key).endswith(f"-u-{ui.wkey(form, who)}-publish"))
    assert publish.label == "Assign and publish"
    published = len(db.rows("assignments"))
    publish.click().run()
    assert errors(at) == []
    asg = db.rows("assignments")
    assert len(asg) == published + 1 and asg.iloc[-1]["status"] == store.PUBLISHED and asg.iloc[-1]["value"] == who
    said = _texts(at)
    # Said once, in the done line (the done line's words go through ui.keep_together: match words, not spaces); the
    # card's "Covered: ..." line would say it twice (cp2 #31).
    assert "Covered:" not in said and "rb-fill-done" in said and "✓" in said and "Assigned" in said
    # Said on the card, with the Calendar on that day, their week and Undo; Back to To do only from To do.
    links = [p.proto.label for p in at.get("page_link")]
    name = people.short_name(sample_snapshot.staff.set_index("staff_id").loc[who, "name"])
    assert f"{name}'s week" in links and "Back to To do" not in links
    # The Calendar is a button: it opens on that day in Day view (views/fill._go), which a page link can't set.
    assert any(str(b.label).startswith("See it on the Calendar (") for b in at.button)
    assert [b for b in at.button if b.label == "Undo"]


def test_the_page_says_which_days_are_already_off_and_the_box_adds_only_the_others(monkeypatch, sample_snapshot):
    sid, days = _three_shifts(sample_snapshot)
    at = visit(monkeypatch, PM, **{callout.WHO: sid, callout.FROM: days[0], callout.TO: days[1]},
               **_their_program(sample_snapshot, sid))
    assert errors(at) == []
    db = _store(at)
    already = [d for d in days if planning.time_off(planning.Plans.from_store(db), sid, d)]
    rest = [d for d in days if d not in already]
    assert rest  # one of the two days is still to add
    said = _texts(at)
    if already:
        assert f"Already on time off: {callout.days_words(already)}." in said
    else:
        assert "Already on time off" not in said
    assert at.checkbox(key=callout.OFF).label == callout.off_label(days, already)
    # Time off added for one more of the days (as a manager adds it: approved at once): the line names it too, and
    # the box adds only the day left, or isn't there when none is.
    db.propose_availability(PM, "", sid, "Added: time off", "availability_exceptions", day=rest[0].isoformat(),
                            kind="off", start_time=None, end_time=None)
    at.run()
    assert errors(at) == []
    now_off = sorted([*already, rest[0]])
    assert f"Already on time off: {callout.days_words(now_off)}." in _texts(at)
    left = [d for d in days if d not in now_off]
    if left:
        label = at.checkbox(key=callout.OFF).label
        assert label == callout.off_label(days, now_off) and label.startswith("Also add time off for ")
        assert f"{left[0]:%b}" in label and "these days" not in label
    else:
        assert not at.checkbox


def test_open_needs_leads_to_the_page_and_a_staff_member_can_say_i_can_take_this(monkeypatch, sample_snapshot):
    # A program manager's Who's free has the way to Someone called out.
    at = visit(monkeypatch, PM, page="needs")
    assert errors(at) == []
    links = [str(link.proto.label) for link in at.main.get("page_link")]
    assert "Mark someone out of all their shifts at once" in links
    # ... and so does a need someone left: the sample's one "can't make it" (a group nobody else is on).
    gone = planning.declines(planning.Plans.from_store(store.Store.open("sample"))).iloc[0]
    who = people.short_name(sample_snapshot.staff.set_index("staff_id").loc[gone["staff_id"], "name"])
    assert f"{who}'s other shifts" in links
    # A staff member free for a booking that needs someone (the schedule as the page has it, with the store's
    # plans): "I can take this" in Who could cover.
    snap = sample_snapshot
    plans = planning.Plans.from_store(store.Store.open("sample")).published_only()
    merged = planning.merge(snap.events, plans, snap.staff)
    found = needs.open_needs(rules.active(merged), TODAY, TODAY + timedelta(days=13))
    found = found[found["kind"].isin(callout.STAFFING) & (found["start"] > pd.Timestamp(NOW))]
    by_id = merged.set_index("event_id")
    for need in found.sort_values("kind", key=lambda k: k != "instructor", kind="stable").to_dict("records"):
        evx = by_id.loc[need["event_id"]]
        free = needs.who_is_free(merged, snap.staff, evx["start"], evx["end"], evx["program_code"] or "", plans)
        free = free[~free["staff_id"].isin(planning.declined_by(evx.to_dict()))]
        if not free.empty:
            break
    else:
        pytest.skip("No booking needing someone with someone free in the sample's two weeks")
    me = free.iloc[0]["staff_id"]
    cover = {k: need[k] for k in needs_page.NEED_KEYS}
    at = visit(monkeypatch, STAFF, page="needs", view_person=me, needs_cover=cover)
    assert errors(at) == []
    [box] = at.get("dialog")
    take = [b for b in box.button if b.label == "I can take this"]
    assert take and take[0].proto.icon == ":material/pan_tool:"
    take[0].click().run()
    assert errors(at) == []
    rows = _store(at).rows("help_offers")
    assert list(rows["staff_id"]) == [me] and list(rows["event_id"]) == [need["event_id"]]
    [box] = at.get("dialog")
    said = " ".join(m.value for m in box.markdown)
    assert "You said you can take it." in said and [b for b in box.button if b.label == "Withdraw"]


def test_a_volunteer_says_i_can_help_in_details_and_a_planner_never_sees_it(monkeypatch, sample_snapshot):
    # A sample booking still short of volunteers that hasn't started, and two volunteers free then who aren't on it
    # and haven't been asked (the schedule as a volunteer's Details has it: published plans only).
    from roundup import offers
    snap = sample_snapshot
    plans = planning.Plans.from_store(store.Store.open("sample")).published_only()
    merged = rules.active(planning.merge(snap.events, plans, snap.staff))
    pick = None
    for evx in merged[merged["start"] > pd.Timestamp(NOW)].sort_values(["start", "title"]).to_dict("records"):
        if not any(k == "volunteers" for k, _, _ in needs.needs_of(evx)):
            continue
        free = [v for v in offers.free_volunteers(merged, snap.staff, evx["start"], evx["end"], plans,
                                                  skip=offers.decliners(evx, plans))
                if not planning.on_it(evx, v) and v not in offers.asked(plans, evx["event_id"], "volunteers")]
        if len(free) >= 2:
            pick = evx, free[0], free[1]
            break
    if pick is None:
        pytest.skip("No booking short of volunteers with two volunteers free then in the sample")
    evx, me, other = pick
    opened = {"_rb_dialog": {"ids": [evx["event_id"]], "page": "home", "heading": ""}}
    at = visit(monkeypatch, VOL, page="home", view_volunteer=me, **opened)
    assert errors(at) == []
    [box] = at.get("dialog")
    # Not sent out to volunteers yet: volunteers see only the spots the volunteer team offers, so no hand to put up.
    assert not [b for b in box.button if b.label == "I can help"]
    # The volunteer team offers the spot to another volunteer free then: this one may say they can help.
    _store(at).offer_shift(VT, evx["event_id"], "volunteers", [other])
    at.run()
    assert errors(at) == []
    [box] = at.get("dialog")
    hand = [b for b in box.button if b.label == "I can help"]
    assert hand, [b.label for b in box.button]
    hand[0].click().run()
    assert errors(at) == []
    rows = _store(at).rows("help_offers")
    assert list(rows["staff_id"]) == [me] and list(rows["event_id"]) == [evx["event_id"]]
    assert list(rows["kind"]) == ["volunteers"] and list(rows["volunteer"].astype(int)) == [1]
    # A program manager's Details on the same booking has no hand to put up: they assign or offer instead.
    at = visit(monkeypatch, PM, page="home", **opened)
    assert errors(at) == []
    [box] = at.get("dialog")
    assert not [b for b in box.button if b.label == "I can help"]


def test_what_a_mark_out_saves_names_each_booking_in_words():
    """The words saved with each "can't make it" (answer.words: Your changes and History in Roundup read them) name
    the booking's program in words, never its code."""
    from roundup.views import answer
    lesson = {"title": "AR - Morning Group", "program_code": "AR", "start": pd.Timestamp("2026-12-17 09:00"),
              "all_day": False, "event_type": "group lesson"}
    assert answer.words(lesson) == "Archery · Morning Group, Thu Dec 17 at 9:00 AM"
