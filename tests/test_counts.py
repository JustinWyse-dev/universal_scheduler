"""Counts you can trust (roundup/counts.py): one "this week", one count of a day's conflicts, of volunteer spots and
of lessons whose only instructor is a draft, and a duty with nobody that reads "Needs staff", never "No instructor".

Every name, session, lesson and booking here is invented; the pages run in sample mode with data/raw/ pointed at an
empty folder."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import counts, data, needs, overview, planning, rules, signoffs, store, todo, ui
from roundup.store import Store
from roundup.theme import NO_INSTRUCTOR

from .conftest import ev, events, person, staff_df
from .test_pages import errors, run_page
from .test_todo import NOW, PM, STAFF, TODAY, context, fresh, team

LODGE = "Lodge & operations"
VT = "Volunteer team"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)      # never the real time of day
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


def _hit(rule_id: str, day: date, ids: list[str], subject: str = "", severity: str = "conflict", **kw) -> dict:
    return {"key": f"{rule_id}-{day}-{'-'.join(ids)}", "rule_id": rule_id, "rule": rule_id.replace("_", " "),
            "date": day, "event_ids": ids, "subject": subject, "message": "", "recommendation": "",
            "request_only": False, "severity": severity, "approved_by": "", **kw}


# ---------------------------------------------------------------------------
# (a) One "this week"
# ---------------------------------------------------------------------------
def test_this_week_runs_from_today_to_sunday_and_next_week_is_the_monday_after():
    wed, sun = date(2026, 12, 16), date(2026, 12, 20)
    assert counts.this_week(wed) == (wed, sun)
    assert counts.this_week(sun) == (sun, sun)  # Sunday alone
    assert counts.this_week(date(2026, 12, 14)) == (date(2026, 12, 14), sun)  # a Monday: the whole week
    assert counts.next_week(wed) == (date(2026, 12, 21), date(2026, 12, 27))
    assert counts.next_week(sun) == (date(2026, 12, 21), date(2026, 12, 27))


# ---------------------------------------------------------------------------
# (b) One count of conflicts
# ---------------------------------------------------------------------------
def test_open_conflicts_keeps_a_programs_hits_and_says_its_scope():
    evs = events(ev("AR - Sky Group", start="2026-12-17 09:00", end="2026-12-17 11:00", event_id="rec"),
                 ev("Lodge Room 1", start="2026-12-17 09:00", end="2026-12-18 11:00", department="Lodge",
                    event_type="lodge", event_id="lodge-a"),
                 ev("Lodge Room 1 too", start="2026-12-17 10:00", end="2026-12-18 11:00", department="Lodge",
                    event_type="lodge", event_id="lodge-b"))
    by_id = {e["event_id"]: e for e in evs.to_dict("records")}
    hits = pd.DataFrame([_hit("room_double_booked", date(2026, 12, 17), ["lodge-a", "lodge-b"], "Lodge Room 1"),
                         _hit("too_many_in_block", date(2026, 12, 17), ["rec"]),
                         _hit("too_many_in_block", date(2026, 12, 17), ["rec"], severity="approved"),
                         _hit("too_many_in_block", date(2026, 12, 17), ["rec"], severity="check"),
                         _hit("too_many_in_block", date(2026, 12, 25), ["rec"])], columns=rules.VIOLATION_COLUMNS)
    day = date(2026, 12, 17)
    every = counts.open_conflicts(hits, by_id, None, first=day, last=day)
    assert len(every) == 2  # never a check, an approved exception, or another day
    rec = counts.open_conflicts(hits, by_id, None, first=day, last=day, programs=["Recreation"])
    assert list(rec["event_ids"]) == [["rec"]]  # the Lodge room's double-booking is left out
    assert list(counts.open_conflicts(hits, by_id, None, first=day, last=day,
                                      rule_ids=["room_double_booked"])["subject"]) == ["Lodge Room 1"]
    assert counts.conflict_words(2, "Recreation") == "2 conflicts in Recreation"
    assert counts.conflict_words(2, "your programs") == "2 conflicts in your programs"
    assert counts.conflict_words(1) == "1 conflict"


def test_a_weeks_hit_counts_while_its_week_is_in_the_range_or_once_on_its_monday():
    hits = pd.DataFrame([_hit("weekly_hours", date(2026, 12, 14), ["a"], "Pat Ember")],
                        columns=rules.VIOLATION_COLUMNS)
    wed = date(2026, 12, 16)
    assert len(counts.open_conflicts(hits, {}, None, first=wed, last=date(2026, 12, 20))) == 1  # as Conflicts
    assert counts.open_conflicts(hits, {}, None, first=wed, last=wed, whole_week=False).empty   # a day's picture
    on_it = hits.assign(review_state=["in_hand"])
    assert len(counts.open_conflicts(on_it, {}, None, first=wed, last=wed)) == 1  # still open
    assert counts.open_conflicts(on_it, {}, None, first=wed, last=wed, to_decide=True).empty  # not to decide


# ---------------------------------------------------------------------------
# (c) A lesson whose only instructor is a draft (overview: tests/test_overview.py too)
# ---------------------------------------------------------------------------
def test_a_lesson_whose_only_instructor_is_a_draft_needs_an_instructor():
    drafted = ev("AR - Morning Group", start="2026-12-16 09:00", end="2026-12-16 10:00", staff=["pat-ember"],
                 tags=[f"{planning.DRAFT_TAG}:staff:pat-ember"], event_id="drafted")
    published = ev("AR - Afternoon Group", start="2026-12-16 13:00", end="2026-12-16 14:00", staff=["sky-larch"],
                   event_id="published")
    evs = events(drafted, published)
    rows = {e["event_id"]: e for e in evs.to_dict("records")}
    assert counts.draft_only(rows["drafted"]) and not counts.draft_only(rows["published"])
    [rec] = overview.program_lines(evs, None, None, TODAY, ["Recreation"])
    assert (rec["no_instructor"], rec["with_draft"], rec["ready"]) == (1, 1, 1)
    assert rec["ids"]["no_instructor"] == ["drafted"] and rec["ids"]["with_draft"] == ["drafted"]
    assert dict(overview.parts(rec))["no_instructor"] == "1 needs an instructor (1 with a draft)"
    assert "All" not in overview.body(rec)  # never "All ready"
    [day] = overview.week(evs, None, None, TODAY, days=1, programs=["Recreation"])
    assert (day["no_instructor"], day["with_draft"]) == (1, 1)


# ---------------------------------------------------------------------------
# (d) The ski team's shifts count with what needs people
# ---------------------------------------------------------------------------
def _ski_vols(day: date, needed: int = 3, filled: int = 1) -> pd.DataFrame:
    return pd.DataFrame([{"date": day, "area": "back of house", "shift": "AM", "role": "Lift", "needed": needed,
                          "filled": filled},
                         {"date": day, "area": "front of house", "shift": "PM", "role": "Desk", "needed": 2,
                          "filled": 2}])


def test_ski_snowboards_line_counts_a_short_back_of_house_shift_under_need_people():
    ski = C.PROGRAM_DEPARTMENTS["SKI"]
    evs = events(ev("Ski lesson · K.M.", start="2026-12-16 09:00", end="2026-12-16 11:00", department=ski,
                    event_type="individual lesson", code="SKI", staff=["pat-ember"], event_id="ski"))
    spots = needs.volunteer_spots(None, _ski_vols(TODAY), TODAY, TODAY)
    assert counts.spots_and_bookings(spots, TODAY) == (2, 1)
    assert counts.spots_short(spots, TODAY, [ski]) == 2 and counts.spots_short(spots, TODAY, ["Recreation"]) == 0
    assert counts.shifts_short(spots, TODAY) == 1
    assert counts.spots_words(17, 11) == "17 spots on 11 bookings" and counts.spots_words(3, 1) == "3 spots on 1 booking"
    [before] = overview.program_lines(evs, None, None, TODAY, [ski])
    [after] = overview.program_lines(evs, None, None, TODAY, [ski], spots=spots)
    assert before["need_people"] == 0 and overview.body(before) == "1 lesson ready"
    assert (after["need_people"], after["shifts_short"], after["lessons"]) == (1, 1, 1)
    assert dict(overview.parts(after))["need_people"] == "1 needs people (1 volunteer shift)"
    [day] = overview.week(evs, None, None, TODAY, days=1, programs=[ski], spots=spots)
    assert day["need_people"] == 1
    # Another program's line never counts the ski team's shifts.
    [rec] = overview.program_lines(evs, None, None, TODAY, ["Recreation"], spots=spots)
    assert rec["need_people"] == 0


def test_todo_program_lines_count_the_sample_ski_shifts(sample_snapshot):
    """Home's program lines (todo.program_lines) count the sample's short ski shifts with what needs people, as Open
    needs' Volunteers tab lists them."""
    s = sample_snapshot
    ski = C.PROGRAM_DEPARTMENTS["SKI"]
    short = needs.volunteer_spots(None, s.ski_volunteers, TODAY, TODAY + timedelta(days=13))
    day = next(d for d in sorted(set(short["date"])))
    ctx = context(fresh(), "Leadership", evs=s.events, staff=s.staff)
    ctx.snap.ski_volunteers = s.ski_volunteers
    [line] = [r for r in todo.program_lines(ctx, day) if r["program"] == ski]
    assert line["shifts_short"] == counts.shifts_short(short, day) > 0


# ---------------------------------------------------------------------------
# (e) To do's conflicts: this week, the count Conflicts' bottom line says
# ---------------------------------------------------------------------------
def _sample_ctx(sample_snapshot, role: str, programs=()) -> ui.Context:
    s = sample_snapshot
    db = Store.open("sample", seed=C.SAMPLE_DIR / store.SEED_FILE)
    ctx = context(db, role, programs=programs, evs=s.events, staff=s.staff)
    hits = rules.run_all_checks(ctx.snap.events, s.staff, planning.resources_with(s.resources, ctx.snap.events,
                                                                                   ctx.plans), s.window,
                                plans=ctx.plans)
    ctx.snap.window = s.window
    return ui.Context(snap=ctx.snap, violations=hits, attention=pd.DataFrame(), view=ctx.view, default_day=TODAY,
                      store=db, plans=ctx.plans)


def test_to_dos_conflicts_are_this_weeks_and_review_opens_this_week(sample_snapshot):
    ctx = _sample_ctx(sample_snapshot, PM, ["Recreation"])
    first, last = counts.this_week(TODAY)
    want = counts.open_conflicts(ctx.scoped_violations, ctx.by_id, ctx.snap.staff, first=first, last=last,
                                 to_decide=True, yours=(PM, ["Recreation"]))
    [row] = [t for t in todo.items(ctx, now=NOW) if t.key == "conflicts"]
    assert row.params["range"] == "week" and row.params["mine"] == "1"
    assert (row.params["from"], row.params["to"]) == (first.isoformat(), last.isoformat())
    assert row.count == len(want) and row.title.startswith(f"Decide {len(want)} conflict")
    # The same number the menu and Conflicts' bottom line count for these days (ui.decisions_due over this week).
    assert row.count == ui.decisions_due(ctx, days=(last - first).days + 1)


# ---------------------------------------------------------------------------
# (f) Never asked to confirm a shift on their own time off
# ---------------------------------------------------------------------------
def test_to_confirm_leaves_out_a_shift_on_time_off_approved_or_asked_for():
    db = fresh()
    evs = events(ev("AR - Thursday Group", start="2026-12-17 12:45", end="2026-12-17 14:00", staff=["pat-ember"],
                    event_id="thu"),
                 ev("AR - Friday Group", start="2026-12-18 09:00", end="2026-12-18 11:00", staff=["pat-ember"],
                    event_id="fri"),
                 ev("AR - Saturday Group", start="2026-12-19 09:00", end="2026-12-19 11:00", staff=["pat-ember"],
                    event_id="sat"),
                 ev("AR - Saturday Late", start="2026-12-19 15:00", end="2026-12-19 16:00", staff=["pat-ember"],
                    event_id="late"))

    def asked() -> list[str]:
        return list(todo.to_confirm(context(db, STAFF, "pat-ember", evs=evs), "pat-ember", NOW)["event_id"])

    assert asked() == ["thu", "fri", "sat", "late"]
    db.add("availability_exceptions", PM, "Time off approved", check=False, staff_id="pat-ember",
           day=date(2026, 12, 17), kind="off", status="approved")
    db.add("availability_exceptions", STAFF, "Time off asked for", check=False, staff_id="pat-ember",
           day=date(2026, 12, 18), kind="off", status="proposed")
    # Part of a day: only the booking its hours overlap.
    db.add("availability_exceptions", STAFF, "Time off asked for", check=False, staff_id="pat-ember",
           day=date(2026, 12, 19), kind="off", status="proposed", start_time="08:00", end_time="12:00")
    assert asked() == ["late"]
    found = todo.items(context(db, STAFF, "pat-ember", evs=evs), now=NOW)
    assert not [t for t in found if {"thu", "fri", "sat"} & set(t.event_ids) and t.action.startswith("confirm")]


# ---------------------------------------------------------------------------
# (g) The volunteer team's heading counts bookings, and the line under it spots
# ---------------------------------------------------------------------------
def test_signoffs_count_words_say_spots_on_bookings():
    found = [{"event_id": "a", "spots": 1}, {"event_id": "b", "spots": 2}, {"event_id": "c", "spots": 4}]
    assert signoffs.heading(found) == "Urgent spots to offer (3)"
    assert signoffs.count_words(found) == "7 spots on 3 bookings"
    assert signoffs.count_words(found[:1]) == "1 spot on 1 booking"
    assert signoffs.count_words([]) == ""


def test_the_volunteer_teams_home_says_spots_on_bookings_under_the_heading(monkeypatch):
    at = run_page(monkeypatch, "home", VT)
    assert errors(at) == []
    text = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption]).replace(ui.NBSP, " ")
    head = re.search(r"Urgent spots to offer \((\d+)\)", text)
    assert head, "no heading"
    n = int(head.group(1))
    if n:
        said = re.search(r"(\d+) spots? on (\d+) bookings?\.", text)
        assert said and int(said.group(2)) == n and int(said.group(1)) >= n


# ---------------------------------------------------------------------------
# (h) A duty with nobody needs staff; a person's day as asks
# ---------------------------------------------------------------------------
def test_a_duty_with_nobody_needs_staff_and_a_lesson_with_nobody_needs_an_instructor():
    duty = ev("Horse schooling", event_type="duty", code="", notes="NOT STAFFED", event_id="duty")
    lesson = ev("AR - Open Group", notes="NOT STAFFED", event_id="lesson")
    training = ev("Ski training", event_type="training", code="", notes="NOT STAFFED", event_id="training")
    assert counts.duty_needs_staff(duty, NO_INSTRUCTOR, "staff")
    assert counts.duty_needs_staff(duty, NO_INSTRUCTOR, "need_staff")
    assert not counts.duty_needs_staff(lesson, NO_INSTRUCTOR, "staff")
    assert not counts.duty_needs_staff(training, NO_INSTRUCTOR, "staff")  # an instructor teaches it
    assert not counts.duty_needs_staff(duty, NO_INSTRUCTOR, "volunteers")
    assert not counts.duty_needs_staff({**duty, "status": "cancelled"}, "", "staff")


def test_a_shift_and_the_lessons_inside_it_are_one_ask():
    evs = events(ev("Front desk", start="2026-12-17 08:00", end="2026-12-17 13:00", event_type="staff shift", code="",
                    staff=["pat-ember"], event_id="shift"),
                 ev("AR - Early Group", start="2026-12-17 08:30", end="2026-12-17 09:30", staff=["pat-ember"],
                    event_id="early"),
                 ev("AR - Late Morning", start="2026-12-17 11:00", end="2026-12-17 12:00", staff=["pat-ember"],
                    event_id="mid"),
                 ev("AR - Afternoon Group", start="2026-12-17 14:00", end="2026-12-17 15:00", staff=["pat-ember"],
                    event_id="after"),
                 ev("AR - Sky Group", start="2026-12-17 09:00", end="2026-12-17 10:00", staff=["sky-larch"],
                    event_id="sky"),
                 ev("AR - Friday Group", start="2026-12-18 09:00", end="2026-12-18 10:00", staff=["pat-ember"],
                    event_id="fri"))
    groups = counts.day_groups(evs, "pat-ember", date(2026, 12, 17))
    assert [(g["lead"], g["ids"]) for g in groups] == [("shift", ["shift", "early", "mid"]), ("after", ["after"])]
    assert groups[0]["words"] == "your shift and 2 lessons" and groups[1]["words"] == "1 lesson"
    assert counts.day_words(groups) == "your shift and 3 lessons"
    duty = events(ev("Barn chores", start="2026-12-17 16:00", end="2026-12-17 17:00", event_type="duty", code="",
                     staff=["pat-ember"], event_id="chores"))
    both = counts.day_groups(pd.concat([evs, duty], ignore_index=True), "pat-ember", date(2026, 12, 17))
    assert counts.day_words(both) == "your shift, 3 lessons and 1 duty"
    assert counts.day_groups(evs, "pat-ember", date(2026, 12, 19)) == []


# ---------------------------------------------------------------------------
# (i) Lead: what readiness says for a duty with nobody and a lesson whose only instructor is a draft
# ---------------------------------------------------------------------------
def test_readiness_says_a_duty_with_nobody_needs_staff_and_a_lesson_still_needs_an_instructor():
    from roundup import readiness
    duty = ev("Horse schooling", event_type="duty", code="", notes="NOT STAFFED", event_id="duty")
    lesson = ev("AR - Open Group", notes="NOT STAFFED", event_id="lesson")
    st = readiness.status_of(duty)
    assert (st.key, st.label, st.rule_id) == (readiness.NEEDS, "Needs 1 staff", "need_staff")
    assert st.chip == "! Needs 1 staff"  # orange, never "No instructor"
    st = readiness.status_of(lesson)
    assert (st.key, st.label) == (readiness.NO_INSTRUCTOR, "No instructor")


def test_a_lesson_whose_only_instructor_is_a_draft_reads_no_instructor_with_its_own_rule():
    from roundup import readiness
    drafted = ev("AR - Morning Group", start="2026-12-16 09:00", end="2026-12-16 10:00", staff=["pat-ember"],
                 tags=[f"{planning.DRAFT_TAG}:staff:pat-ember"], event_id="drafted")
    st = readiness.status_of(drafted)
    assert (st.key, st.rule_id, st.detail) == (readiness.NO_INSTRUCTOR, readiness.DRAFT_RULE, readiness.DRAFT_ONLY)
    assert readiness.DRAFT_RULE in readiness.NEED_RULES
    # Asked without drafts (skidays.needs_instructor tells "draft" from "none" this way), it is ready.
    assert readiness.status_of(drafted, drafts=False).key == readiness.READY
    # Its To do row is the drafts' Publish, never "Find an instructor" for a second one.
    assert not todo._nobody_on(drafted, st)
    published = ev("AR - Afternoon Group", start="2026-12-16 13:00", end="2026-12-16 14:00", staff=["sky-larch"],
                   event_id="published")
    assert readiness.status_of(published).key == readiness.READY


# ---------------------------------------------------------------------------
# (j) Lead: the attention strip counts what Home counts
# ---------------------------------------------------------------------------
def test_the_strip_counts_a_programs_conflicts_as_its_home_does(sample_snapshot):
    """A program manager on Recreation: the strip's conflicts each day are the Recreation line's (overview.program_lines
    on Home's own conflicts, as its This week counts them), in the same words; Leadership's strip counts every
    program's."""
    from roundup.views import manager_home
    ctx = _sample_ctx(sample_snapshot, PM, ["Recreation"])
    open_conf = manager_home.program_conflicts(ctx, "Recreation")
    seen = 0
    for day in (date(2026, 12, 7) + timedelta(days=i) for i in range(14)):
        hits, scope = ui.strip_conflicts(ctx, day)
        rows = overview.program_lines(ctx.snap.events, ctx.statuses, open_conf, day, ["Recreation"],
                                      volunteer_ids=ctx.volunteer_ids, staff=ctx.snap.staff,
                                      spots=todo.ski_shifts(ctx, day), now=todo.now_for(ctx.snap.mode, ctx.default_day))
        row = rows[0] if rows else {"conflict_keys": [], "conflicts": 0}  # a day with nothing in Recreation
        assert set(hits["key"]) == set(row["conflict_keys"]), day
        assert len(hits) == row["conflicts"], day
        assert scope == "Recreation"
        seen += len(hits)
    assert seen, "the sample has Recreation conflicts in its two weeks"
    assert counts.conflict_words(2, "Recreation") == "2 conflicts in Recreation"
    # In the chips' unit too (cp3a #13): how many bookings they are on, when that differs.
    assert counts.conflict_words(8, "Recreation", bookings=6) == "8 conflicts on 6 bookings in Recreation"
    assert counts.conflict_words(1, "", bookings=1) == "1 conflict"
    lead = _sample_ctx(sample_snapshot, "Leadership")
    hits, scope = ui.strip_conflicts(lead, TODAY)
    assert scope == ""
    assert len(hits) == len(overview.day_conflicts(ui.active_violations(lead), TODAY))
    # Every program's strip names the programs its counts are about, as "in Recreation" does (cp3a #13).
    ids = list(dict.fromkeys(i for ids_ in hits["event_ids"] for i in ids_))
    named = ui._strip_programs(lead, ids)
    depts = {str(lead.by_id[i]["department"]) for i in ids if i in lead.by_id}
    assert (named != "") == bool(depts & set(C.DEPARTMENTS) - {C.UNASSIGNED})


def test_the_lodge_strip_counts_what_lodges_home_counts(sample_snapshot):
    """Lodge & operations: the strip's conflicts each day are the count line's and the week strip's, and its
    turnovers are the lodge turnover checks Lodge's lanes and This week read."""
    from roundup.views import lodge_home
    ctx = _sample_ctx(sample_snapshot, LODGE)
    hits = lodge_home.lodge_hits(ctx)
    seen_conf = seen_turn = 0
    for monday in (date(2026, 12, 7), date(2026, 12, 14)):
        week = {r["day"]: r for r in lodge_home.week_rows(ctx, monday, hits)}
        for day in (monday + timedelta(days=i) for i in range(7)):
            conf, turn = ui.lodge_strip_hits(ctx, day)
            line = {t["kind"]: t for t in lodge_home.counts(ctx, day, hits)}
            n = int(line["conflicts"]["n"]) if "conflicts" in line else 0
            assert len(conf) == n == week[day]["conflicts"], day
            assert set(conf["rule_id"]) <= set(ui.LODGE_RULES)
            on_day = hits[(hits["date"] == day) & (hits["rule_id"] == "lodge_turnover")] if not hits.empty else hits
            assert set(turn["key"]) == set(on_day["key"]) - set(conf["key"]), day
            seen_conf += len(conf)
            seen_turn += len(turn)
    assert seen_conf and seen_turn, "the sample double-books a room or vehicle and turns over more rooms than it can"
