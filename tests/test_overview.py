"""One line per program (roundup/overview.py).

Every name, session, lesson and booking here is invented.
"""
from __future__ import annotations

from datetime import date

from roundup import overview, readiness, rules, twins
from tests.conftest import WED, ev, events

DAY = date(2026, 12, 9)
AT = (f"{WED} 15:45", f"{WED} 17:00")
ALL_DAY = (f"{WED} 00:00", "2026-12-10 00:00")


def rec_rows() -> list[dict]:
    """Recreation's Wednesday: a session and its Salesforce twin, a group with nobody invited, a session
    in the "Not Staffed" category, one short of volunteers; and what never counts (a cancelled session,
    a group estimate, an offering nobody has booked). One Equestrian lesson beside them."""
    return [
        ev("AR - Winter Session 1", *AT, event_type="session", staff=["pat"], event_id="ar"),
        ev("Archery - Winter Session 1", *AT, source="portal", event_type="offering", code="AR", capacity=8,
           booked=6, spots_remaining=2, event_id="ar-sf"),
        ev("IC - Sample Scout Troop", f"{WED} 09:00", f"{WED} 10:15", event_id="ic"),
        ev("PB - Winter Session 1", f"{WED} 12:45", f"{WED} 14:00", event_type="session", notes="NOT STAFFED",
           event_id="pb"),
        ev("SS - Winter Session 1", f"{WED} 14:15", f"{WED} 15:30", event_type="session", staff=["lee"],
           notes="Interns/Volunteer: 2 needed", event_id="ss"),
        ev("SH - Winter Session 1", *AT, event_type="session", staff=["kai"], status="cancelled", event_id="sh"),
        ev("TB - Sample Company", f"{WED} 09:00", f"{WED} 12:00", source="group_estimates", status="estimate",
           booked=20, event_id="tb"),
        ev("Pickleball - Open Play", f"{WED} 17:15", f"{WED} 18:30", source="portal", event_type="offering",
           code="PB", capacity=8, booked=0, event_id="pb-sf"),
        ev("Equestrian lesson · R.T.", f"{WED} 10:00", f"{WED} 11:00", department="Equestrian",
           source="equestrian_schedule", event_type="individual lesson", staff=["rae"], event_id="eq"),
    ]


def line(program="Recreation", **counts) -> dict:
    return {"program": program, **{k: 0 for k in overview.KEYS}, **counts}


def test_program_lines_counts_equal_the_readiness_statuses():
    evs = events(*rec_rows())
    statuses = readiness.statuses(evs)
    [rec] = overview.program_lines(evs, statuses, None, DAY, ["Recreation"])
    # Each booking once: the session and its Salesforce twin are one lesson. Cancelled, estimated and
    # unbooked ones aren't lessons.
    assert set(rec["ids"]["lessons"]) == {"ar", "ic", "pb", "ss"}
    assert (rec["lessons"], rec["no_instructor"], rec["need_people"], rec["ready"], rec["staffing_unknown"]) == \
        (4, 1, 1, 1, 1)
    same = readiness.counts({i: statuses[i] for i in rec["ids"]["lessons"]})
    assert {overview.STATUS_KEYS[k]: n for k, n in same.items() if k in overview.STATUS_KEYS} == \
        {k: rec[k] for k in overview.STATUS_KEYS.values()}
    for key in overview.STATUS_KEYS.values():
        assert {statuses[i].key for i in rec["ids"][key]} <= {k for k, v in overview.STATUS_KEYS.items() if v == key}
    # Folded first or not, and with statuses given or worked out here, the line is the same.
    assert overview.program_lines(twins.fold(evs), statuses, None, DAY, ["Recreation"]) == [rec]
    assert overview.program_lines(evs, None, None, DAY, ["Recreation"]) == [rec]


def test_a_folded_row_takes_the_more_cautious_status():
    rows = rec_rows()
    rows[1] = {**rows[1], "staff_expected": 2, "staff_assigned": 0}  # Salesforce expects two staff
    evs = events(*rows)
    [rec] = overview.program_lines(evs, readiness.statuses(evs), None, DAY, ["Recreation"])
    assert "ar" in rec["ids"]["need_people"] and "ar" not in rec["ids"]["ready"]  # short, not uncovered


def test_a_ski_lesson_keeps_its_own_status():
    # Salesforce and the ski sheet agree only as half-day totals: the half day's offering is hidden, and
    # Salesforce counting fewer staff than it expects doesn't make the sheet's lesson short.
    ski = {"department": "Ski & Snowboard", "code": "SKI"}
    evs = events(ev("Ski lesson · A.B.", f"{WED} 09:00", f"{WED} 11:30", source="ski_schedule",
                    event_type="individual lesson", staff=["sam"], event_id="line", **ski),
                 ev("Ski & Snowboard Single Lesson", f"{WED} 09:00", f"{WED} 11:30", source="portal",
                    event_type="offering", capacity=4, booked=2, staff_expected=2, staff_assigned=0,
                    event_id="sf", **ski))
    statuses = readiness.statuses(evs)
    assert statuses["sf"].rule_id == "need_staff"
    [row] = overview.program_lines(evs, statuses, None, DAY, ["Ski & Snowboard"])
    assert (row["lessons"], row["ready"], row["ids"]["lessons"]) == (1, 1, ["line"])


def test_every_program_with_lessons_when_none_are_picked():
    evs = events(*rec_rows())
    statuses = readiness.statuses(evs)
    assert [r["program"] for r in overview.program_lines(evs, statuses, None, DAY, None)] == ["Recreation", "Equestrian"]
    picked = overview.program_lines(evs, statuses, None, DAY, ["Equestrian", "Lodge"])
    assert [(r["program"], r["lessons"], r["ready"]) for r in picked] == [("Equestrian", 1, 1), ("Lodge", 0, 0)]
    assert overview.program_lines(evs.iloc[0:0], statuses, None, DAY, ["Lodge"])[0]["lessons"] == 0
    assert overview.program_lines(evs, statuses, None, date(2026, 12, 1), None) == []


def test_instructors_on_time_off_are_people_counted_once():
    evs = events(
        ev("AR - Winter Session 1", *AT, event_type="session", staff=["pat", "val"], event_id="ar"),
        ev("IC - Winter Session 1", f"{WED} 09:00", f"{WED} 10:15", event_type="session", staff=["pat"],
           event_id="ic"),
        ev("PB - Winter Session 1", f"{WED} 12:45", f"{WED} 14:00", event_type="session", staff=["lee"],
           event_id="pb"),
        ev("SS - Winter Session 1", f"{WED} 14:15", f"{WED} 15:30", event_type="session", staff=["kai"],
           event_id="ss"),
        ev("Time off", *ALL_DAY, all_day=True, event_type="time off", staff=["pat"]),
        ev("Time off", f"{WED} 08:00", f"{WED} 11:00", event_type="time off", staff=["lee"]),  # back before PB
        ev("Time off", *ALL_DAY, all_day=True, event_type="time off", staff=["val"]),          # a volunteer
    )
    statuses = readiness.statuses(evs)
    [rec] = overview.program_lines(evs, statuses, None, DAY, ["Recreation"], volunteer_ids={"val"})
    assert rec["on_time_off"] == 1 and set(rec["ids"]["on_time_off"]) == {"ar", "ic"}  # one person, two lessons
    # `away`: off all day (Roundup's approved time off).
    [rec] = overview.program_lines(evs, statuses, None, DAY, ["Recreation"], away={"kai"}, volunteer_ids={"val"})
    assert rec["on_time_off"] == 2 and set(rec["ids"]["on_time_off"]) == {"ar", "ic", "ss"}
    assert "2 instructors on time off" in overview.words(rec)


def test_conflicts_are_the_open_ones_that_day_touching_the_program():
    evs = events(*rec_rows())

    def hit(ids, severity="conflict", day=DAY):
        return rules.Violation("room_double_booked", "Room double-booked", day, tuple(ids), "MPR2",
                               "Two bookings at once.", severity=severity)

    found = rules.violations_frame([
        hit(["ic", "eq"]),                         # touches both programs
        hit(["ar-sf", "other"]),                   # on the hidden Salesforce twin: still Recreation's
        hit(["pb"], severity="check"),             # worth a look, not a conflict
        hit(["ss"], severity="approved"),          # an allowed exception
        hit(["ss"], day=date(2026, 12, 10)),       # another day
    ])
    rec, eq = overview.program_lines(evs, readiness.statuses(evs), found, DAY, ["Recreation", "Equestrian"])
    assert (rec["conflicts"], eq["conflicts"]) == (2, 1)
    assert set(rec["ids"]["conflicts"]) == {"ic", "eq", "ar-sf", "other"}


def test_words_read_plainly():
    assert overview.words(line(lessons=10, ready=7, staffing_unknown=3, on_time_off=1, conflicts=8)) == \
        "Recreation today: 10 lessons · 7 ready · 3 staffing unknown · 1 instructor on time off · 8 conflicts"
    assert overview.words(line(lessons=3, no_instructor=2, need_people=1)) == \
        "Recreation today: 3 lessons · 2 need an instructor · 1 needs people"
    assert overview.words(line(lessons=3, no_instructor=1, need_people=2, on_time_off=2, conflicts=1)) == \
        "Recreation today: 3 lessons · 1 needs an instructor · 2 need people · 2 instructors on time off · 1 conflict"


def test_plurals():
    assert overview.words(line(lessons=1, staffing_unknown=1)) == "Recreation today: 1 lesson · 1 staffing unknown"
    assert overview.words(line(lessons=2, staffing_unknown=2)) == "Recreation today: 2 lessons · 2 staffing unknown"
    for text in (overview.body(line(lessons=n, ready=n, conflicts=n)) for n in range(0, 3)):
        assert "(s)" not in text and " 0 " not in f" {text} "


def test_nothing_wrong_says_so():
    assert overview.body(line(lessons=6, ready=6)) == "All 6 lessons ready"  # on its own, under the name
    assert overview.body(line("Lodge")) == "No lessons"
    assert overview.words(line(lessons=6, ready=6)) == "Recreation today: all 6 lessons ready"
    assert overview.words(line("Equestrian", lessons=1, ready=1)) == "Equestrian today: 1 lesson ready"
    # Something else wrong: the counts, so nothing is hidden.
    assert overview.words(line(lessons=6, ready=6, conflicts=1)) == "Recreation today: 6 lessons · 6 ready · 1 conflict"
    assert overview.words(line("Lodge")) == "Lodge today: no lessons"
    assert overview.words(line("Lodge", conflicts=2)) == "Lodge today: no lessons · 2 conflicts"
    assert overview.words(line(lessons=6, ready=6), "tomorrow") == "Recreation tomorrow: all 6 lessons ready"
    assert overview.words(line(lessons=6, ready=6), "") == "Recreation: all 6 lessons ready"


def test_sample_data_lines_add_up(sample_snapshot):
    evs = sample_snapshot.events
    vols = set(sample_snapshot.staff.loc[sample_snapshot.staff["role"] == "volunteer", "staff_id"])
    statuses = readiness.statuses(evs, vols)
    lines = overview.program_lines(evs, statuses, None, DAY, None, volunteer_ids=vols)
    assert lines and all(r["lessons"] for r in lines)
    for r in lines:
        assert r["lessons"] == sum(r[k] for k in overview.STATUS_KEYS.values())
        assert not set(r["ids"]["lessons"]) & twins.hidden(evs)  # each booking once
        assert overview.words(r).startswith(f"{r['program']} today: ")
