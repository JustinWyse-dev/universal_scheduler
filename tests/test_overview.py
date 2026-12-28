"""One line per program (roundup/overview.py).

Every name, session, lesson and booking here is invented.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from roundup import overview, readiness, rules, twins
from roundup.theme import READY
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
    # Folded first or not (here the twin changes no status), and with statuses given or worked out here,
    # the line is the same.
    assert overview.program_lines(twins.fold(evs), statuses, None, DAY, ["Recreation"]) == [rec]
    assert overview.program_lines(evs, None, None, DAY, ["Recreation"]) == [rec]
    # Each part opens as many lessons as it counts.
    for key in ("lessons", *overview.STATUS_KEYS.values()):
        assert len(rec["ids"][key]) == rec[key]


def test_a_lesson_counts_under_the_status_its_card_shows():
    # A sheet's group lesson with no rider count, and its Salesforce offering with three signed up. Folding
    # carries the sign-ups onto the lesson, but its status stays the one every card shows (worked out from
    # the lesson as loaded), whether the statuses are given or not.
    eq = {"department": "Equestrian", "code": "EAL"}
    evs = events(ev("Group lesson", f"{WED} 10:00", f"{WED} 11:00", source="equestrian_schedule",
                    event_type="session", staff=["rae"], equipment=["Sample Horse"], event_id="eq", **eq),
                 ev("Equestrian - Group Lesson", f"{WED} 10:00", f"{WED} 11:00", source="portal",
                    event_type="offering", capacity=4, booked=3, event_id="eq-sf", **eq))
    statuses = readiness.statuses(evs)
    assert twins.fold(evs).set_index("event_id").at["eq", "booked_of"] == "3 of 4"
    [row] = overview.program_lines(evs, statuses, None, DAY, ["Equestrian"])
    assert (row["lessons"], row["ready"]) == (1, 1) and statuses["eq"].key == READY
    assert overview.program_lines(evs, None, None, DAY, ["Equestrian"]) == [row]


def test_a_folded_row_takes_the_more_cautious_status():
    rows = rec_rows()
    rows[1] = {**rows[1], "staff_expected": 2, "staff_assigned": 0}  # Salesforce expects two staff
    evs = events(*rows)
    [rec] = overview.program_lines(evs, readiness.statuses(evs), None, DAY, ["Recreation"])
    assert "ar" in rec["ids"]["need_people"] and "ar" not in rec["ids"]["ready"]  # short, not uncovered


def test_a_session_short_of_volunteers_with_a_twin_short_of_staff_needs_people():
    # Someone teaches it: Salesforce counting fewer staff than it expects makes it short, never "No instructor".
    rows = rec_rows()
    rows[0] = {**rows[0], "notes": "Interns/Volunteer: 2 needed"}
    rows[1] = {**rows[1], "staff_expected": 2, "staff_assigned": 0}
    evs = events(*rows)
    for statuses in (readiness.statuses(evs), None):
        [rec] = overview.program_lines(evs, statuses, None, DAY, ["Recreation"])
        assert "ar" in rec["ids"]["need_people"] and "ar" not in rec["ids"]["no_instructor"]
    lone = events(rows[0], rows[1])
    [rec] = overview.program_lines(lone, readiness.statuses(lone), None, DAY, ["Recreation"])
    assert overview.words(rec) == "Recreation today: 1 lesson · 1 needs people"


def test_all_day_entries_are_not_lessons():
    # A session's six weeks, the ski sheet's banner for the day, a group's three nights: containers, not lessons.
    evs = events(ev("AR - Winter Session 1 (6 Weeks)", "2026-11-30 00:00", "2027-01-04 00:00", all_day=True,
                    event_type="session", event_id="weeks"),
                 ev("Session 1", *ALL_DAY, all_day=True, source="ski_schedule", department="Ski & Snowboard",
                    code="SKI", event_type="session", event_id="banner"),
                 ev("TB - Sample Scouts", "2026-12-08 00:00", "2026-12-11 00:00", all_day=True,
                    event_type="overnight group", event_id="nights"))
    assert overview.program_lines(evs, None, None, DAY, None) == []
    assert overview.program_lines(evs, None, None, DAY, ["Recreation"])[0]["lessons"] == 0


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
    every = overview.program_lines(evs, statuses, None, DAY, None)
    assert [r["program"] for r in every] == ["Recreation", "Equestrian"]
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
    assert rec["off"] == ["pat"]
    # `away`: off all day (Roundup's approved time off).
    [rec] = overview.program_lines(evs, statuses, None, DAY, ["Recreation"], away={"kai"}, volunteer_ids={"val"})
    assert rec["on_time_off"] == 2 and set(rec["ids"]["on_time_off"]) == {"ar", "ic", "ss"}
    assert rec["off"] == ["kai", "pat"]
    assert "2 instructors on time off" in overview.words(rec)


def test_a_lessons_away_mark_counts_as_time_off():
    """Time off reaches every page through each lesson's away mark (away.py: the sources' time off and Roundup's
    approved time off). The line counted only "time off" entries in the frame and `away`, so a lesson the cards
    show as "No instructor, on time off" (time off approved in Roundup, no entry on the calendars) wasn't counted."""
    from roundup import away
    evs = events(ev("AR - Winter Session 1", *AT, event_type="session", staff=["pat"], event_id="ar"),
                 ev("IC - Winter Session 1", f"{WED} 09:00", f"{WED} 10:15", event_type="session", staff=["kai"],
                    event_id="ic"))
    marked = away.mark(evs, off=lambda sid, start, end: sid == "pat")  # Roundup's approved time off, no entry
    assert away.who(marked.set_index("event_id").loc["ar"]) == ["pat"]
    statuses = readiness.statuses(marked)
    [rec] = overview.program_lines(marked, statuses, None, DAY, ["Recreation"])
    assert (rec["on_time_off"], rec["off"], rec["ids"]["on_time_off"]) == (1, ["pat"], ["ar"])
    assert (rec["no_instructor"], rec["ids"]["no_instructor"]) == (1, ["ar"])  # as its card says
    assert "1 instructor on time off" in overview.words(rec)
    # Unmarked, nobody is away.
    [rec] = overview.program_lines(evs, readiness.statuses(evs), None, DAY, ["Recreation"])
    assert rec["on_time_off"] == 0


def test_is_lesson_is_the_test_home_counts_by():
    rows = {r["event_id"]: r for r in events(*rec_rows()).to_dict("records")}
    assert {i for i, r in rows.items() if overview.is_lesson(r)} == {"ar", "ar-sf", "ic", "pb", "ss", "eq"}


def test_away_may_be_a_test_of_a_person_and_a_day():
    evs = events(ev("AR - Winter Session 1", *AT, event_type="session", staff=["pat"], event_id="ar"),
                 ev("IC - Winter Session 1", f"{WED} 09:00", f"{WED} 10:15", event_type="session", staff=["kai"],
                    event_id="ic"))
    statuses = readiness.statuses(evs)
    asked = []

    def away(staff_id, day):  # the shape of planning.time_off with the plans filled in
        asked.append(day)
        return staff_id == "kai" and day == DAY

    [rec] = overview.program_lines(evs, statuses, None, DAY, ["Recreation"], away=away)
    assert (rec["on_time_off"], rec["off"], rec["ids"]["on_time_off"]) == (1, ["kai"], ["ic"])
    assert set(asked) == {DAY}
    assert overview.program_lines(evs, statuses, None, DAY, ["Recreation"], away={"kai"}) == [rec]
    # The day may come as a timestamp: the test is still asked about the day.
    assert overview.program_lines(evs, statuses, None, pd.Timestamp(DAY), ["Recreation"], away=away) == [rec]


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
    # The conflicts themselves, one key each, to open them.
    assert len(set(rec["conflict_keys"])) == rec["conflicts"] == 2
    assert set(rec["conflict_keys"]) <= set(found["key"]) and eq["conflict_keys"] == [hit(["ic", "eq"]).key]


def test_whole_center_counts_a_conflict_whose_department_has_no_lessons_that_day():
    """cp2 #6: Whole center's chips and lines counted a conflict only under a program with lessons that day, so a
    lodge room or a van double-booked on a day the Lodge and Equipment have no lessons (they never do) was in the
    Conflicts pop-up and missing from every count. Now each department a conflict is about gets a line ("no
    lessons", its conflicts), and the week strip and the chips count every conflict that day, one about no program
    too (its bookings have none)."""
    from roundup.views import chips
    lodge = {"department": "Lodge", "source": "lodge", "event_type": "lodge stay", "code": ""}
    van = {"department": "Equipment", "event_type": "vehicle", "code": ""}
    nobody = {"department": "Unassigned", "event_type": "meeting", "code": ""}
    evs = events(*rec_rows(),
                 ev("Lodge Room 202 · Sample Family", f"{WED} 15:00", "2026-12-10 11:00", event_id="stay-1", **lodge),
                 ev("Lodge Room 202 · Sample Group", f"{WED} 15:00", "2026-12-10 11:00", event_id="stay-2", **lodge),
                 ev("Van 12 · Sample trip", f"{WED} 08:00", f"{WED} 12:00", event_id="van-1", **van),
                 ev("Van 12 · Sample errand", f"{WED} 09:00", f"{WED} 10:00", event_id="van-2", **van),
                 ev("Room hold", f"{WED} 13:00", f"{WED} 14:00", event_id="hold-1", **nobody),
                 ev("Room hold", f"{WED} 13:00", f"{WED} 14:00", event_id="hold-2", **nobody))

    def hit(rule: str, ids: tuple, subject: str) -> rules.Violation:
        return rules.Violation(rule, "Double-booked", DAY, ids, subject, "Two bookings at once.")

    found = rules.violations_frame([hit("room_double_booked", ("stay-1", "stay-2"), "Lodge Room 202"),
                                    hit("vehicle_double_booked", ("van-1", "van-2"), "Van 12"),
                                    hit("room_double_booked", ("hold-1", "hold-2"), "MPR3"),
                                    hit("room_double_booked", ("ic", "pb"), "MPR2")])
    statuses = readiness.statuses(evs)
    lines = overview.program_lines(evs, statuses, found, DAY, None)
    # Every program with lessons, then each department a conflict that day is about, in the departments' order.
    assert [(r["program"], r["lessons"], r["conflicts"]) for r in lines] == [
        ("Recreation", 4, 1), ("Equestrian", 1, 0), ("Equipment", 0, 1), ("Lodge", 0, 1)]
    assert set(lines[-1]["ids"]["conflicts"]) == {"stay-1", "stay-2"}
    assert overview.words(lines[-1]) == "Lodge today: no lessons · 1 conflict"
    # One program picked: its own conflicts only, as before.
    [rec] = overview.program_lines(evs, statuses, found, DAY, ["Recreation"])
    assert rec["conflicts"] == 1
    # The week strip and the chips: every conflict that day (4), the one about no program too.
    [w] = overview.week(evs, statuses, found, DAY, days=1)
    assert w["conflicts"] == len(set(found["key"])) == 4
    total = chips.summed(lines, conflicts=overview.day_conflicts(found, DAY))
    assert total["conflicts"] == 4 and set(total["conflict_keys"]) == set(found["key"])
    assert {"hold-1", "hold-2", "van-1", "stay-2"} <= set(chips.ids_for(total, ["conflicts"]))
    # Without the day's conflicts the chips count only the lines' (what Whole center showed before).
    assert chips.summed(lines)["conflicts"] == 3
    # Another day: nothing.
    assert overview.program_lines(evs, statuses, found, date(2026, 12, 1), None) == []


def test_a_hit_about_a_person_counts_for_their_own_program_as_on_conflicts():
    """The overview and Conflicts match a hit to programs with one helper (rulesettings.hit_departments): a rule
    about people counts for the person's own program too, whose manager answers for them."""
    from tests.conftest import person, staff_df
    evs = events(*rec_rows())
    staff = staff_df(person("rae", name="Rae Example", department="Equestrian"))
    hit = rules.Violation("staff_double_booked", "Double-booked", DAY, ("ic", "pb"), "Rae Example",
                          "Two Recreation bookings at once.")
    found = rules.violations_frame([hit])
    rec, eq = overview.program_lines(evs, readiness.statuses(evs), found, DAY, ["Recreation", "Equestrian"],
                                     staff=staff)
    assert (rec["conflicts"], eq["conflicts"]) == (1, 1) and eq["conflict_keys"] == [hit.key]
    assert set(eq["ids"]["conflicts"]) == {"ic", "pb"}  # its bookings, to open them
    # Without the staff list, the bookings' program only.
    rec, eq = overview.program_lines(evs, readiness.statuses(evs), found, DAY, ["Recreation", "Equestrian"])
    assert (rec["conflicts"], eq["conflicts"]) == (1, 0)


def test_words_read_plainly():
    assert overview.words(line(lessons=10, ready=7, staffing_unknown=3, on_time_off=1, conflicts=8)) == \
        "Recreation today: 10 lessons · 7 ready · 3 staffing unknown · 1 instructor on time off · 8 conflicts"
    assert overview.words(line(lessons=3, no_instructor=2, need_people=1)) == \
        "Recreation today: 3 lessons · 2 need an instructor · 1 needs people"
    assert overview.words(line(lessons=3, no_instructor=1, need_people=2, on_time_off=2, conflicts=1)) == \
        "Recreation today: 3 lessons · 1 needs an instructor · 2 need people · 2 instructors on time off · 1 conflict"


def test_each_part_says_which_lessons_it_opens():
    assert overview.parts(line(lessons=10, ready=7, staffing_unknown=3, on_time_off=1, conflicts=8)) == [
        ("lessons", "10 lessons"), ("ready", "7 ready"), ("staffing_unknown", "3 staffing unknown"),
        ("on_time_off", "1 instructor on time off"), ("conflicts", "8 conflicts")]
    assert overview.parts(line(lessons=3, no_instructor=1, need_people=2)) == [
        ("lessons", "3 lessons"), ("no_instructor", "1 needs an instructor"), ("need_people", "2 need people")]
    assert overview.parts(line(lessons=6, ready=6)) == [("lessons", "All 6 lessons ready")]
    assert overview.parts(line("Lodge")) == [("lessons", "No lessons")]
    assert {key for key, _, _ in overview.PART_WORDS} | {"lessons"} == set(overview.KEYS)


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


def test_two_lessons_ready_read_as_both():
    assert overview.body(line(lessons=2, ready=2)) == "Both lessons ready"
    assert overview.words(line("Adventure", lessons=2, ready=2)) == "Adventure today: both lessons ready"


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


# ---------------------------------------------------------------------------
# A week, one entry a day (Home's week strip, overview.week)
# ---------------------------------------------------------------------------
def test_a_weeks_days_are_the_program_lines_summed(sample_snapshot):
    evs = sample_snapshot.events
    vols = set(sample_snapshot.staff.loc[sample_snapshot.staff["role"] == "volunteer", "staff_id"])
    statuses = readiness.statuses(evs, vols)
    monday = date(2026, 12, 14)
    for programs in (None, ["Recreation"], ["Equestrian"]):
        week = overview.week(evs, statuses, None, monday, programs=programs, volunteer_ids=vols)
        assert [w["day"] for w in week] == [date(2026, 12, d) for d in range(14, 21)]
        for w in week:
            lines = overview.program_lines(evs, statuses, None, w["day"], programs, volunteer_ids=vols)
            for key in overview.WEEK_KEYS:
                if key != "conflicts":
                    assert w[key] == sum(r[key] for r in lines), (programs, w["day"], key)
            assert w["conflicts"] == len({k for r in lines for k in r["conflict_keys"]})
        assert any(w["lessons"] for w in week), programs
    # A day with nothing on it is all zeros, for a program and for every program.
    for programs in (None, ["Recreation"]):
        [empty] = overview.week(evs, statuses, None, date(2031, 1, 6), days=1, programs=programs)
        assert {k: empty[k] for k in overview.WEEK_KEYS} == dict.fromkeys(overview.WEEK_KEYS, 0)


def test_a_weeks_conflicts_are_the_program_lines_own():
    rows = events(*rec_rows())
    hit = pd.DataFrame([{"key": "k1", "rule_id": "double_booked", "severity": "conflict", "subject": "",
                         "date": DAY, "event_ids": ("ar", "ss")}])
    [w] = overview.week(rows, None, hit, DAY, days=1, programs=["Recreation"])
    assert w["conflicts"] == 1 and w["lessons"] >= 3
    [w] = overview.week(rows, None, hit, DAY, days=1, programs=["Equestrian"])
    assert w["conflicts"] == 0 and w["lessons"] == 1
    # A conflict between two programs: once in the week (as in Home's tile), though each program's line counts it.
    both = pd.concat([hit, hit.assign(key="k2", event_ids=[("ar", "eq")])], ignore_index=True)
    lines = overview.program_lines(rows, None, both, DAY, ["Recreation", "Equestrian"])
    assert [r["conflicts"] for r in lines] == [2, 1]
    [w] = overview.week(rows, None, both, DAY, days=1, programs=["Recreation", "Equestrian"])
    assert w["conflicts"] == 2


def test_a_days_words_in_the_week_strip():
    day = date(2026, 12, 24)
    row = dict(day=day, lessons=5, no_instructor=1, need_people=0, ready=3, conflicts=2)
    assert overview.week_day_words(row) == ("Thu 24 · ✕ 1 · \u26a0\ufe0e 2",
                                            "Thursday 24: 1 needs an instructor, 2 conflicts")
    row.update(no_instructor=2, need_people=1, conflicts=1)
    assert overview.week_day_words(row) == ("Thu 24 · ✕ 2 · ! 1 · \u26a0\ufe0e 1",
                                            "Thursday 24: 2 need an instructor, 1 needs people, 1 conflict")
    assert overview.week_day_words(dict(day=day, lessons=4, no_instructor=0, need_people=0, ready=4,
                                        conflicts=0))[0] == "Thu 24 · ✓ All ready"
    # Some with staffing unknown: never "All ready".
    assert overview.week_day_words(dict(day=day, lessons=3, no_instructor=0, need_people=0, ready=2,
                                        conflicts=0)) == ("Thu 24 · 3 lessons", "Thursday 24: 3 lessons")
    assert overview.week_day_words(dict(day=day, lessons=0, no_instructor=0, need_people=0, ready=0,
                                        conflicts=0)) == ("Thu 24 · No lessons", "Thursday 24: no lessons")


def test_a_lesson_whose_only_instructor_is_a_draft_counts_under_no_instructor():
    """Only a draft puts an instructor on it: it still needs one ("(1 with a draft)", as the ski lines say), never
    ready; the program line and the week strip say so (cp2 #9)."""
    evs = events(ev("AR - Winter Session 1", *AT, event_type="session", staff=["pat"],
                    tags=["draft:staff:pat"], event_id="ar"),
                 ev("IC - Sample Scout Troop", f"{WED} 09:00", f"{WED} 10:15", staff=["lee"], event_id="ic"))
    [rec] = overview.program_lines(evs, readiness.statuses(evs), None, DAY, ["Recreation"])
    assert (rec["lessons"], rec["no_instructor"], rec["with_draft"], rec["ready"]) == (2, 1, 1, 1)
    assert overview.words(rec) == ("Recreation today: 2 lessons · 1 needs an instructor (1 with a draft) · 1 ready")
    [day] = overview.week(evs, readiness.statuses(evs), None, DAY, days=1)
    assert (day["no_instructor"], day["with_draft"], overview.week_day_words(day)[0]) == (1, 1, "Wed 9 · ✕ 1")


def test_cp3a_a_lesson_over_before_it_was_staffed_is_no_longer_one_to_fix():
    """At 6 PM the switcher said "✕ 1 needs an instructor" for a lesson that ended at 10:15 while Fix first said
    "Nothing to fix today". With `now`, such a lesson counts as ended (said quietly, "1 ended short-staffed"), never
    under its problem; one still to come keeps its count, and so does a ready one that ended."""
    evs = events(*rec_rows())
    statuses = readiness.statuses(evs)
    [before] = overview.program_lines(evs, statuses, None, DAY, ["Recreation"], now=pd.Timestamp(f"{WED} 08:00"))
    assert (before["no_instructor"], before["need_people"], before["ended"]) == (1, 1, 0)
    [late] = overview.program_lines(evs, statuses, None, DAY, ["Recreation"], now=pd.Timestamp(f"{WED} 18:00"))
    assert (late["no_instructor"], late["need_people"], late["ended"]) == (0, 0, 2)
    assert late["lessons"] == before["lessons"] and late["ready"] == before["ready"]
    assert set(late["ids"]["ended"]) == {"pb", "ss"}
    assert ("ended", "2 ended short-staffed") in overview.parts(late)
    assert "need an instructor" not in overview.body(late)
