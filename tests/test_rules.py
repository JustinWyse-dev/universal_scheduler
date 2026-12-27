"""One or more tests per NAC rule in roundup/rules.py (invented data only)."""
from __future__ import annotations

from datetime import date

import pandas as pd

from roundup import config as C
from roundup import rules
from tests.conftest import MON, SAT, WED, ev, events, person, resources_df, staff_df

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_overlap_is_half_open():
    t = pd.Timestamp
    assert rules.overlaps(t("2026-12-09 9:00"), t("2026-12-09 10:00"), t("2026-12-09 9:30"), t("2026-12-09 11:00"))
    assert not rules.overlaps(t("2026-12-09 9:00"), t("2026-12-09 10:00"), t("2026-12-09 10:00"), t("2026-12-09 11:00"))


def test_seasons_and_block_limits():
    assert rules.season_for(date(2026, 12, 9)) == "Winter"
    assert rules.season_for(date(2027, 7, 1)) == "Summer"
    assert rules.max_programs_per_block(date(2026, 12, 9)) == 2
    assert rules.max_programs_per_block(date(2027, 7, 1)) == 6


def test_complete_weeks_skip_partial_edges():
    weeks = rules.complete_weeks(date(2026, 12, 2), date(2026, 12, 27))
    assert weeks == [date(2026, 12, 7), date(2026, 12, 14), date(2026, 12, 21)]


def test_booking_priority_order():
    session = ev("IC - Winter Session 1", event_type="session")
    lesson = ev("IC - A.B.", event_type="individual lesson")
    assert "Keep “IC - Winter Session 1”" in rules.recommend_resolution(
        events(lesson).iloc[0], events(session).iloc[0])


# ---------------------------------------------------------------------------
# Program rules
# ---------------------------------------------------------------------------


def test_no_double_booked_programs_flags_same_code():
    df = events(ev("AR - Group One"), ev("AR - Group Two", status="hold"))
    hits = rules.check_no_double_booked_programs(df)
    assert len(hits) == 1 and hits[0].subject == "AR"
    assert "Keep “AR - Group One”" in hits[0].recommendation  # confirmed beats hold


def test_no_double_booked_programs_ignores_other_codes_and_cancelled():
    df = events(ev("AR - Group One"), ev("IC - Group Two"), ev("AR - Group Three", status="cancelled"))
    assert rules.check_no_double_booked_programs(df) == []


def test_no_double_booked_programs_multi_code_subject():
    df = events(ev("AR/IC - Group One", code="AR/IC"), ev("AR - Group Two"))
    assert len(rules.check_no_double_booked_programs(df)) == 1


def test_no_double_booked_programs_same_booking_in_two_systems():
    df = events(ev("AR - Group One"), ev("Archery - Group One", code="AR", source="portal", event_type="offering"))
    assert rules.check_no_double_booked_programs(df) == []


def test_bike_sharing_needs_approval():
    cy, mtb = ev("CY - Group One"), ev("MTB - Group Two")
    assert len(rules.check_bike_sharing(events(cy, mtb))) == 1
    assert rules.check_bike_sharing(events(cy, {**mtb, "manager_approved": True})) == []


def test_program_vs_session():
    df = events(ev("IC - Winter Session 1", event_type="session"), ev("IC - Scout Troop"))
    hits = rules.check_program_vs_session(df)
    assert len(hits) == 1 and "Sessions come first" in hits[0].recommendation
    assert rules.check_program_vs_session(events(ev("IC - Winter Session 1", event_type="session"),
                                                  ev("AR - Scout Troop"))) == []


def test_block_capacity_winter_limit_two():
    three = [ev("AR - One"), ev("IC - Two"), ev("TB - Three")]
    hits = rules.check_block_capacity(events(*three))
    assert len(hits) == 1 and len(hits[0].event_ids) == 3
    assert rules.check_block_capacity(events(*three[:2])) == []


def test_block_capacity_counts_the_same_whatever_the_row_order():
    # A school-district copy of Group One must fold into Group One's calendar entry, not into Group Two's.
    copy = ev("IC/TB - Group One", code="IC/TB", source="school_district", event_type="day group")
    rows = [ev("IC/TB - Group One", code="IC/TB"), ev("IC - Group Two"), ev("SS - Group Three", code="SS"), copy]
    for order in (rows, [copy, *rows[:3]], list(reversed(rows))):
        hits = rules.check_block_capacity(events(*order))
        assert len(hits) == 1 and hits[0].message.startswith("3 programs"), order


def test_block_capacity_summer_limit_six():
    day = "2027-07-07"
    rows = [ev(f"{c} - G{i}", start=f"{day} 12:45", end=f"{day} 14:00") for i, c in
            enumerate(["AR", "IC", "TB", "CY", "PB", "SH"])]
    assert rules.check_block_capacity(events(*rows)) == []
    rows.append(ev("FTB - G7", start=f"{day} 12:45", end=f"{day} 14:00"))
    assert len(rules.check_block_capacity(events(*rows))) == 1


def test_time_blocks_lunch_is_conflict_when_time_known():
    hits = rules.check_time_blocks(events(ev("PB - A.B.", start=f"{WED} 12:00", end=f"{WED} 12:30",
                                              event_type="individual lesson")))
    assert len(hits) == 1 and hits[0].severity == "conflict"


def test_time_blocks_lunch_is_check_when_time_unconfirmed():
    hits = rules.check_time_blocks(events(ev("AR - School", start=f"{WED} 11:45", end=f"{WED} 13:30")))
    assert len(hits) == 1 and hits[0].severity == "check"


def test_time_blocks_evening_for_overnight_groups_only():
    day_group = ev("PB - Club", start=f"{WED} 18:45", end=f"{WED} 20:00")
    assert len(rules.check_time_blocks(events(day_group))) == 1
    stay = ev("Veterans Retreat", start=f"{WED} 00:00", end="2026-12-11 00:00", all_day=True,
              event_type="overnight group", code="", group_name="Veterans Retreat")
    evening = ev("PB - Veterans Retreat", start=f"{WED} 18:45", end=f"{WED} 20:00")
    assert rules.check_time_blocks(events(stay, evening)) == []


def test_time_blocks_by_request_block():
    hits = rules.check_time_blocks(events(ev("IC - Retreat", start=f"{WED} 20:15", end=f"{WED} 21:30",
                                              event_type="overnight group")))
    assert len(hits) == 1 and hits[0].request_only


def test_time_blocks_skip_offsite():
    assert rules.check_time_blocks(events(ev("IC - Gym", start=f"{WED} 18:45", end=f"{WED} 20:00",
                                              location="Offsite"))) == []


def test_ski_lessons_only_in_ski_season():
    off = ev("SKI - Lesson", start="2027-05-01 09:00", end="2027-05-01 11:30", location="McGrath Mountain Center")
    hits = rules.check_time_blocks(events(off))
    assert any("ski season" in h.message for h in hits)


def test_weekdays_only_ps_ws():
    sat = ev("PS - Camp", start="2027-06-12 10:30", end="2027-06-12 11:45", location="Offsite")
    hits = rules.check_weekdays_only(events(sat))
    assert len(hits) == 1 and hits[0].severity == "conflict"
    mon = {**sat, "start": "2027-06-14 10:30", "end": "2027-06-14 11:45"}
    assert rules.check_weekdays_only(events(mon)) == []


def test_oc_groups_by_request():
    oc = ev("OC - Scout Troop", start="2027-06-15 09:00", end="2027-06-15 11:45", location="Offsite")
    hits = rules.check_oc_groups_by_request(events(oc))
    assert len(hits) == 1 and hits[0].request_only
    assert rules.check_oc_groups_by_request(events({**oc, "status": "request"})) == []
    assert rules.check_oc_groups_by_request(events({**oc, "manager_approved": True})) == []


# ---------------------------------------------------------------------------
# Staff rules
# ---------------------------------------------------------------------------


def test_staff_double_booked():
    a = ev("AR - One", staff=["sam"])
    b = ev("FTB - Two", staff=["sam"])
    hits = rules.check_staff_double_booking(events(a, b), staff_df(person("sam")))
    assert len(hits) == 1 and hits[0].severity == "conflict" and hits[0].subject == "Sam"


def test_two_lessons_at_once_is_double_booking():
    # Masked lesson titles look alike; two different lessons for one instructor still clash.
    a = ev("Ski lesson · A.B.", event_type="individual lesson", code="SKI", staff=["sam"])
    b = ev("Ski lesson · C.D.", event_type="individual lesson", code="SKI", staff=["sam"])
    hits = rules.check_staff_double_booking(events(a, b), staff_df(person("sam")))
    assert len(hits) == 1 and hits[0].severity == "conflict"
    same_entry_twice = ev("Ski lesson · A.B.", event_type="individual lesson", code="SKI", staff=["sam"])
    assert rules.check_staff_double_booking(events(a, same_entry_twice), staff_df(person("sam"))) == []


def test_staff_buffers_overlap_is_tight_turnaround_check():
    a = ev("IC - One", start=f"{WED} 10:30", end=f"{WED} 11:45", buffer_after_min=15, staff=["sam"])
    b = ev("AR - Two", start=f"{WED} 11:45", end=f"{WED} 13:00", staff=["sam"])
    hits = rules.check_staff_double_booking(events(a, b), staff_df(person("sam")))
    assert len(hits) == 1 and hits[0].severity == "check"


def test_staff_back_to_back_blocks_are_fine():
    a = ev("IC - One", start=f"{WED} 10:30", end=f"{WED} 11:45", buffer_before_min=15, buffer_after_min=15, staff=["sam"])
    b = ev("AR - Two", start=f"{WED} 12:45", end=f"{WED} 14:00", buffer_before_min=15, buffer_after_min=15, staff=["sam"])
    assert rules.check_staff_double_booking(events(a, b), staff_df(person("sam"))) == []


def test_programs_inside_own_shift_are_fine():
    shift = ev("REC SUPPORT", start=f"{WED} 08:00", end=f"{WED} 16:00", event_type="staff shift", code="", staff=["sam"])
    prog = ev("AR - One", staff=["sam"])
    assert rules.check_staff_double_booking(events(shift, prog), staff_df(person("sam"))) == []


def test_same_group_rotation_is_not_double_booking():
    a = ev("IC/AR - West High (Horizonte)", code="IC/AR", start=f"{WED} 10:30", end=f"{WED} 11:45", staff=["sam"])
    b = ev("TB - West High (Horizonte)", start=f"{WED} 11:30", end=f"{WED} 13:00", staff=["sam"])
    assert rules.check_staff_double_booking(events(a, b), staff_df(person("sam"))) == []


def test_program_during_a_coach_gathering_is_a_check():
    crowd = ["sam", *[f"p{i}" for i in range(C.COACH_SHIFT_MAX_PEOPLE)]]
    prog = ev("AR - One", staff=["sam"])
    lunch = ev("Sample Intern Lunch", start=f"{WED} 13:00", end=f"{WED} 13:30", event_type="meeting", code="",
               calendar="COACH Interns", staff=crowd)
    hits = rules.check_staff_double_booking(events(prog, lunch), staff_df(person("sam")))
    assert len(hits) == 1 and hits[0].severity == "check" and "invited to" in hits[0].message
    # A small COACH meeting, or a big meeting on another calendar, still clashes.
    small = {**lunch, "event_id": "small", "staff": ["sam"]}
    other = {**lunch, "event_id": "other", "calendar": "Adventure Schedule + COACH Interns"}
    for meeting in (small, other):
        hits = rules.check_staff_double_booking(events(prog, meeting), staff_df(person("sam")))
        assert [h.severity for h in hits] == ["conflict"]


def test_work_during_time_off():
    off = ev("Sam PTO", start=f"{WED} 00:00", end="2026-12-10 00:00", all_day=True, event_type="time off",
             code="", staff=["sam"])
    prog = ev("AR - One", staff=["sam"])
    meeting = ev("Team meeting", start=f"{WED} 09:00", end=f"{WED} 10:00", event_type="meeting", code="", staff=["sam"])
    hits = rules.check_staff_double_booking(events(off, prog, meeting), staff_df(person("sam")))
    assert sorted(h.severity for h in hits) == ["check", "conflict"]


def _week_of_shifts(staff_id, days, hours_per_day, start_day=MON):
    first = pd.Timestamp(start_day)
    rows = []
    for i in range(days):
        d = (first + pd.Timedelta(days=i)).strftime("%Y-%m-%d")
        end = pd.Timestamp(f"{d} 08:00") + pd.Timedelta(hours=hours_per_day)
        rows.append(ev("Shift", start=f"{d} 08:00", end=str(end), event_type="staff shift", code="", staff=[staff_id]))
    return rows


def test_weekly_hours_over_41():
    df = events(*_week_of_shifts("gf", 5, 9))  # 45 h
    hits = rules.check_weekly_hours(df, staff_df(person("gf", role="group facilitator")))
    assert len(hits) == 1 and "45" in hits[0].message


def test_weekly_hours_salaried_not_flagged():
    df = events(*_week_of_shifts("mgr", 5, 10))
    assert rules.check_weekly_hours(df, staff_df(person("mgr", role="manager", hourly=False))) == []


def test_days_off():
    df = events(*_week_of_shifts("intern", 6, 3))
    assert len(rules.check_days_off(df, staff_df(person("intern", role="intern")))) == 1
    df5 = events(*_week_of_shifts("intern", 5, 3))
    assert rules.check_days_off(df5, staff_df(person("intern", role="intern"))) == []


def test_days_off_skips_volunteers():
    df = events(*_week_of_shifts("vol", 6, 2))
    assert rules.check_days_off(df, staff_df(person("vol", role="volunteer", hourly=False))) == []


def test_specialist_hours_range():
    spec = staff_df(person("spec", role="program specialist", max_hours=40))
    assert len(rules.check_specialist_hours(events(*_week_of_shifts("spec", 4, 6)), spec)) == 1  # 24 h
    assert rules.check_specialist_hours(events(*_week_of_shifts("spec", 5, 7)), spec) == []  # 35 h


def test_staff_week_summary_open_hours():
    df = events(*_week_of_shifts("gf", 4, 8))
    s = rules.staff_week_summary(df, staff_df(person("gf", role="group facilitator")))
    row = s.iloc[0]
    assert row["hours"] == 32 and row["open_hours"] == 9 and row["days_off"] == 3


def test_partial_weeks_not_judged():
    df = events(*_week_of_shifts("spec", 2, 6))  # Mon–Tue only
    spec = staff_df(person("spec", role="program specialist", max_hours=40))
    res = resources_df()
    window = ("2026-12-07", "2026-12-10")  # the snapshot ends mid-week
    v = rules.run_all_checks(df, spec, res, window)
    assert (v["rule_id"] == "specialist_hours").sum() == 0


# ---------------------------------------------------------------------------
# Resource rules
# ---------------------------------------------------------------------------


def test_vehicle_double_booked():
    a = ev("B05- Pickup", start=f"{SAT} 09:00", end=f"{SAT} 11:00", event_type="vehicle", code="", vehicles=["B05"])
    b = ev("B05- Field trip", start=f"{SAT} 10:00", end=f"{SAT} 12:00", event_type="vehicle", code="", vehicles=["B05"])
    res = resources_df(("B05", "Bus 05", "vehicle"))
    assert len(rules.check_vehicle_double_booking(events(a, b), res)) == 1


def test_vehicle_trip_and_its_program_are_one_use():
    trip = ev("B05- SH Session transport", start=f"{SAT} 08:00", end=f"{SAT} 10:45", event_type="vehicle",
              code="", vehicles=["B05"])
    prog = ev("SH - Winter Session 1", start=f"{SAT} 09:00", end=f"{SAT} 10:15", event_type="session",
              vehicles=["B05"], location="Offsite")
    res = resources_df(("B05", "Bus 05", "vehicle"))
    assert rules.check_vehicle_double_booking(events(trip, prog), res) == []


def test_room_double_booked_but_areas_shared():
    a = ev("Meeting A", start=f"{MON} 13:00", end=f"{MON} 14:00", event_type="meeting", code="", rooms=["Board Room", "The Hub"])
    b = ev("Partner call", start=f"{MON} 13:30", end=f"{MON} 14:30", event_type="meeting", code="",
           rooms=["Board Room", "The Hub"], status="hold")
    res = resources_df(("Board Room", "Board Room", "room"), ("The Hub", "The Hub", "area"))
    hits = rules.check_room_double_booking(events(a, b), res)
    assert len(hits) == 1 and hits[0].subject == "Board Room"


def test_two_holds_on_one_room_are_a_check_and_a_hold_against_a_confirmed_booking_stays_a_conflict():
    """Early holds may share a date until one is confirmed (Wave 20): a check, said as two holds, never a conflict.
    The rule id and the subject stay; a hold against a confirmed booking is still a conflict."""
    res = resources_df(("MPR2", "MPR2", "room"), ("V12", "Van 12", "vehicle"))
    one = ev("AR - Scout Troop", start=f"{SAT} 10:00", end=f"{SAT} 12:00", rooms=["MPR2"], status="hold")
    two = ev("TB - Therapy Group", start=f"{SAT} 11:00", end=f"{SAT} 13:00", rooms=["MPR2"], status="hold")
    [hit] = rules.check_room_double_booking(events(one, two), res)
    assert hit.rule_id == "room_double_booked" and hit.subject == "MPR2" and hit.severity == "check"
    assert hit.message.startswith("Two holds on MPR2, Sat Dec 12:")
    assert hit.recommendation == "Decide which to confirm, then release the other where it was booked."
    asked = ev("TB - Therapy Group", start=f"{SAT} 11:00", end=f"{SAT} 13:00", rooms=["MPR2"], status="request")
    [hit] = rules.check_room_double_booking(events(one, asked), res)
    assert hit.severity == "check" and hit.message.startswith("A hold and a request on MPR2")
    # A vehicle too.
    vans = [ev(f"V12- {what}", start=f"{SAT} 09:00", end=f"{SAT} 11:00", event_type="vehicle", code="",
               vehicles=["V12"], status="request") for what in ("Pickup", "Field trip")]
    [hit] = rules.check_vehicle_double_booking(events(*vans), res)
    assert hit.severity == "check" and hit.message.startswith("Two requests on Van 12")
    # A hold against a confirmed booking stays a conflict, as it was.
    sure = ev("TB - Therapy Group", start=f"{SAT} 11:00", end=f"{SAT} 13:00", rooms=["MPR2"])
    [hit] = rules.check_room_double_booking(events(one, sure), res)
    assert hit.severity == "conflict" and "is booked for" in hit.message
    # Horses are not rooms or vehicles: two holds on one horse are still a conflict.
    horses = [ev(f"EAL - {n}", equipment=["HORSE-01"], start=f"{WED} 13:00", end=f"{WED} 14:15", status="hold")
              for n in ("One", "Two")]
    [hit] = rules.check_horse_double_booking(events(*horses), resources_df(("HORSE-01", "Horse 1", "horse")))
    assert hit.severity == "conflict"


def test_lodge_rooms_all_day_overlap():
    a = ev("Lodge Room 202", start=f"{SAT} 00:00", end="2026-12-15 00:00", all_day=True, event_type="lodge stay",
           code="", rooms=["Lodge Room 202"])
    b = ev("Lodge Room 202", start="2026-12-14 00:00", end="2026-12-16 00:00", all_day=True, event_type="lodge stay",
           code="", rooms=["Lodge Room 202"], source="lodge")
    res = resources_df(("Lodge Room 202", "Lodge Room 202", "lodge room"))
    assert len(rules.check_room_double_booking(events(a, b), res)) == 1


def test_horse_double_booked():
    a = ev("EAL - One", equipment=["HORSE-01"], start=f"{WED} 13:00", end=f"{WED} 14:15")
    b = ev("EAL - Two", equipment=["HORSE-01"], start=f"{WED} 13:30", end=f"{WED} 14:30")
    res = resources_df(("HORSE-01", "Horse 1", "horse"))
    assert len(rules.check_horse_double_booking(events(a, b), res)) == 1


# ---------------------------------------------------------------------------
# Who needs to know, availability and the sample snapshot
# ---------------------------------------------------------------------------


def test_who_needs_to_know():
    e = events(ev("AR - Veterans Retreat", event_type="overnight group", vehicles=["B05"], staff=["sam"])).iloc[0]
    teams = rules.who_needs_to_know(e, staff_df(person("sam")))
    assert "Recreation (owner)" in teams and "Group reservations" in teams and "Lodge" in teams
    assert any(t.startswith("Vehicle schedule") for t in teams)


def test_find_availability_marks_blocked_and_open():
    taken = ev("AR - One", staff=["sam"])
    staff = staff_df(person("sam"), person("alex"))
    res = resources_df(("MPR2", "MPR2", "room"))
    out = rules.find_availability(events(taken), staff, res, date(2026, 12, 9), date(2026, 12, 9), "AR", 6, "I")
    by_block = out.set_index("block")
    assert by_block.loc["12:45–2:00 PM", "status"] == "Blocked"
    assert by_block.loc["9:00–10:15 AM", "status"] == "Open"
    assert "6:45–8:00 PM" not in by_block.index  # evening blocks only for overnight groups


def test_find_availability_staffing_shortfall():
    staff = staff_df(person("sam"))
    out = rules.find_availability(events(ev("IC - Other", start=f"{WED} 09:00", end=f"{WED} 10:15")), staff,
                                  resources_df(), date(2026, 12, 9), date(2026, 12, 9), "TB", 12, "III")
    assert (out["status"] == "Blocked").all()
    assert out["reasons"].str.contains("needs 12").all()


def test_find_availability_out_of_season():
    out = rules.find_availability(events(), staff_df(person("sam")), resources_df(),
                                  date(2026, 12, 9), date(2026, 12, 9), "CC", 6, "I")
    assert (out["status"] == "Blocked").all()
    assert out["reasons"].str.startswith("Challenge Course runs in Spring, Summer and Fall only.").all()
    assert not out["reasons"].str.contains("config").any()


def test_out_of_season_says_when_a_program_runs():
    assert rules.out_of_season("CC", date(2026, 12, 9)) == "Challenge Course runs in Spring, Summer and Fall only."
    assert rules.out_of_season("PS", date(2026, 12, 9)) == "Paddle Sports runs in Summer only."
    assert rules.out_of_season("SS", date(2027, 7, 1)) == "Snowshoeing runs in Winter only."
    assert rules.out_of_season("CC", date(2027, 7, 1)) == rules.out_of_season("IC", date(2026, 12, 9)) == ""
    # A winter day outside the ski season's dates.
    assert rules.out_of_season("SKI", date(2027, 12, 1)) == \
        "Ski & Snowboard Lesson runs in ski season only (Nov 25 to Apr 15)."


def test_sample_snapshot_has_planted_violations(sample_snapshot):
    s = sample_snapshot
    v = rules.run_all_checks(s.events, s.staff, s.resources, s.window)
    found = set(v["rule_id"])
    for rule_id in ("double_booked_program", "bike_sharing", "program_vs_session", "block_capacity",
                    "time_blocks", "weekdays_only", "oc_groups_by_request", "staff_double_booked",
                    "weekly_hours", "days_off", "specialist_hours", "vehicle_double_booked", "room_double_booked"):
        assert rule_id in found, rule_id
    assert {"conflict", "check"} <= set(v["severity"])


def test_sample_approved_bike_sharing_not_flagged(sample_snapshot):
    v = rules.check_bike_sharing(sample_snapshot.events)
    assert len(v) == 1  # only the planted, unapproved pair


def test_every_rule_has_a_name():
    assert set(rules.RULE_NAMES) >= {"double_booked_program", "staff_double_booked", "room_double_booked"}
    assert all(code in C.PROGRAMS for code in C.BLOCK_CAP_CODES)


def test_days_off_text_reads_plainly():
    assert rules.days_off_text(0) == "No days off"
    assert rules.days_off_text(1) == "Only 1 day off"
    assert rules.days_off_text(2) == "Only 2 days off"


# ---------------------------------------------------------------------------
# Phase 6: department checks from the rules catalog
# ---------------------------------------------------------------------------
def _horses(*names) -> pd.DataFrame:
    return resources_df(*[(f"horse:{n}", n, "horse") for n in names])


def test_arena_horse_limit_counts_horses_at_once():
    herd = ["Ash", "Birch", "Cedar", "Dune", "Elm", "Fern"]
    a = ev("Group lesson · 3 riders", start=f"{WED} 15:00", end=f"{WED} 16:00", location="The Ranch",
           equipment=herd[:3], department="Equestrian")
    b = ev("Group lesson · 3 riders", start=f"{WED} 15:30", end=f"{WED} 16:30", location="The Ranch",
           equipment=herd[3:], department="Equestrian")
    hits = rules.check_arena_horse_limit(events(a, b), _horses(*herd))
    assert len(hits) == 1 and "6 horses" in hits[0].message and hits[0].severity == "conflict"
    later = {**b, "start": f"{WED} 16:00", "end": f"{WED} 17:00"}  # back to back: never more than 3 at once
    assert rules.check_arena_horse_limit(events(a, later), _horses(*herd)) == []


def test_arena_horse_limit_only_in_indoor_seasons():
    herd = ["Ash", "Birch", "Cedar", "Dune", "Elm", "Fern"]
    summer = "2027-07-07"
    a = ev("Lesson", start=f"{summer} 15:00", end=f"{summer} 16:00", location="The Ranch", equipment=herd[:3])
    b = ev("Lesson", start=f"{summer} 15:00", end=f"{summer} 16:00", location="The Ranch", equipment=herd[3:])
    assert rules.check_arena_horse_limit(events(a, b), _horses(*herd)) == []


def test_volunteer_unfilled_is_a_check_within_days_out():
    notes = "Interns/Volunteer: 2 needed"
    soon = ev("IC - Group One", notes=notes)
    later = ev("IC - Group Two", start="2026-12-20 12:45", end="2026-12-20 14:00", notes=notes)
    hits = rules.check_volunteer_unfilled(events(soon, later), date(2026, 12, 8))
    assert len(hits) == 1 and hits[0].severity == "check" and "tomorrow" in hits[0].message
    assert rules.check_volunteer_unfilled(events(soon), None) == []


def test_staffable_capacity_needs_hours_on_file():
    from roundup import planning
    team = staff_df(person("ann", department="Equestrian"), person("bo", department="Equestrian"))
    lessons = events(*[ev(f"Private lesson · {i}", department="Equestrian", event_type="individual lesson",
                          start=f"{WED} 15:00", end=f"{WED} 15:50") for i in "ABC"])
    assert rules.check_staffable_capacity(lessons, team, planning.Plans()) == []  # nobody's hours: not judged
    pats = pd.DataFrame([{"id": i, "staff_id": sid, "weekday": 2, "start_time": "09:00", "end_time": "17:00",
                          "effective_from": "2026-01-01", "effective_to": None, "status": "approved"}
                         for i, sid in enumerate(["ann", "bo"], 1)])
    plans = planning.Plans(availability_patterns=pats)
    hits = rules.check_staffable_capacity(lessons, team, plans)
    assert len(hits) == 1 and "3 Equestrian lessons" in hits[0].message and "only 2" in hits[0].message
    assert hits[0].severity == "check"


def _stays(n: int, first: int = 101) -> list[dict]:
    return [ev(f"Lodge Room {r} – Program", event_type="lodge stay", rooms=[f"Lodge Room {r}"],
               start=f"{MON} 16:00", end=f"{WED} 11:00", department="Lodge") for r in range(first, first + n)]


def test_lodge_turnover_over_housekeeping():
    """Housekeeping turns 25 rooms in the 6 hours before the 4 PM check-in (the catalog's defaults, TO CONFIRM):
    30 rooms out on one day is a check, 20 isn't, and 25 is just enough."""
    assert rules.turnover_limit() == (25, 6, "4:00 PM")
    hits = rules.check_lodge_turnover(events(*_stays(30)))
    assert len(hits) == 1 and hits[0].severity == "check"
    assert hits[0].message == ("30 lodge rooms check out on Wed Dec 9; housekeeping can turn 25 in the 6 hours "
                               "before the 4:00 PM check-in.")
    assert rules.check_lodge_turnover(events(*_stays(20))) == []
    assert rules.check_lodge_turnover(events(*_stays(25))) == []


def test_lodge_turnover_follows_the_rooms_and_window_set_on_the_rules_tab():
    from roundup import catalog
    with catalog.using({"lodge_turnover": {"settings": {"rooms": 4, "window_hours": 1, "check_in": "15:00"}}}):
        assert rules.turnover_limit() == (4, 1, "3:00 PM")
        [hit] = rules.check_lodge_turnover(events(*_stays(5)))
        assert hit.message.endswith("housekeeping can turn 4 in the 1 hour before the 3:00 PM check-in.")
        assert rules.check_lodge_turnover(events(*_stays(4))) == []


# ---------------------------------------------------------------------------
# Closed is closed: a closure is its own kind of entry
# ---------------------------------------------------------------------------
_ROOMS = (("MPR2", "MPR2", "room"), ("The Hub", "The Hub", "area"), ("Lodge Room 104", "Lodge Room 104", "lodge room"))


def _closure(title="CLOSED - MPR2: floor refinishing", rooms=("MPR2",), start=f"{WED} 00:00",
             end="2026-12-10 00:00", all_day=True, **kw) -> dict:
    return ev(title, start=start, end=end, all_day=all_day, event_type="closure", code="", rooms=list(rooms), **kw)


def test_a_closure_is_never_one_side_of_a_double_booking():
    """A booking in a closed room is its own hit (room_closed), never a room double-booking, in a room, a lodge
    room or a shared area alike; nor is a closure ever a double-booking with another closure. One hit a booking,
    however many closures it falls in."""
    lesson = ev("AR - Sample Club", rooms=["MPR2"])
    stay = ev("Lodge Room 104 – Program", event_type="lodge stay", rooms=["Lodge Room 104"], code="",
              start=f"{MON} 00:00", end="2026-12-11 00:00", all_day=True, department="Lodge")
    climb = ev("IC - Sample Troop", rooms=["The Hub"])
    shut = events(_closure(), _closure("CLOSED - MPR2: paint", start=f"{WED} 12:00", end=f"{WED} 15:00"),
                  _closure("Lodge Room 104 closed", rooms=("Lodge Room 104",)),
                  _closure("CLOSED - The Hub: inspection", rooms=("The Hub",)), lesson, stay, climb)
    res = resources_df(*_ROOMS)
    assert rules.check_room_double_booking(shut, res) == []
    hits = rules.check_room_closed(shut, res)
    assert sorted((h.subject, h.event_ids[1]) for h in hits) == sorted([
        ("MPR2", lesson["event_id"]), ("Lodge Room 104", stay["event_id"]), ("The Hub", climb["event_id"])])
    assert {h.rule_id for h in hits} == {"room_closed"} and {h.severity for h in hits} == {"conflict"}
    first = next(h for h in hits if h.subject == "MPR2")
    assert first.message.startswith("“AR - Sample Club” (Wed Dec 9, 12:45")
    assert first.message.endswith("is booked in MPR2, which is closed then (floor refinishing).")
    assert first.recommendation == "Move the booking to another room, or to a time the room is open."
    assert first.date == date(2026, 12, 9)
    # Two real bookings in the closed room are still a double-booking between themselves.
    other = ev("AR - Sample Academy", rooms=["MPR2"], status="hold")
    assert [h.subject for h in rules.check_room_double_booking(events(_closure(), lesson, other), res)] == ["MPR2"]


def test_a_closure_that_ends_before_the_booking_or_is_cancelled_closes_nothing():
    res = resources_df(*_ROOMS)
    lesson = ev("AR - Sample Club", rooms=["MPR2"])  # 12:45 to 2:00 PM
    morning = _closure(start=f"{WED} 08:00", end=f"{WED} 12:00")
    off = _closure(status="cancelled")
    assert rules.check_room_closed(events(morning, off, lesson), res) == []
    # A closure that names no place closes the center (Booking skips it), never one room.
    assert rules.check_room_closed(events(_closure("CLOSED - Building maintenance", rooms=()), lesson), res) == []


def test_a_room_closed_hit_says_to_move_the_booking_never_to_decline_the_closure():
    shut, lesson = _closure(), ev("AR - Sample Club", rooms=["MPR2"])
    evs = events(shut, lesson)
    [hit] = rules.check_room_closed(evs, resources_df(*_ROOMS))
    assert rules.headline(hit, evs) == "Move “AR - Sample Club” to another room or time: MPR2 is closed then"
    assert "closure" not in hit.recommendation.lower() and "decline" not in hit.recommendation.lower()
    assert rules.RULE_NAMES["room_closed"] == "Booked in a closed room"
    assert "room_closed" in rules.RULE_URGENCY


def test_closure_reason_in_a_few_words():
    def why(title, place=""):
        return rules.closure_reason({"title": title}, place)
    assert why("CLOSED - MPR2: floor refinishing", "MPR2") == "floor refinishing"
    assert why("MPR2 closed for cleaning", "MPR2") == "for cleaning"
    assert why("Room closed - MPR3", "MPR3") == ""
    assert why("Board Room is closed", "Board Room") == ""
    assert why("CLOSED - Building maintenance") == "Building maintenance"
    assert why("CLOSED") == ""
    # A closure of several rooms: what it says after them, never the other room's name.
    two = {"title": "CLOSED - MPR2 and MPR3: floor refinishing", "rooms": ["MPR2", "MPR3"]}
    assert rules.closure_reason(two, "MPR2") == rules.closure_reason(two, "MPR3") == "floor refinishing"
    # The school district's day the rooms are unavailable says nothing more than that they're closed.
    assert rules.closure_reason({"title": "Unavailable: MPR2, MPR3", "rooms": ["MPR2", "MPR3"]}, "MPR3") == ""
    assert rules.closure_reason({"title": "Closure: MPR2 & The Hub", "rooms": ["MPR2", "The Hub"]}, "The Hub") == ""


def test_closed_days_are_red_days_and_center_closures_by_their_own_date(monkeypatch):
    monkeypatch.setattr(C, "RED_DAYS", {"12-25": "Christmas Day", "2026-12-31": "Staff day"})
    monkeypatch.setattr(C, "FULL_LODGE_DAYS", {"2026-12-30": "Retreat"})
    center = _closure("CLOSED - Building maintenance", rooms=(), start="2026-12-27 00:00", end="2026-12-28 00:00")
    evening = _closure("CLOSED - Party", rooms=(), start="2026-12-29 17:00", end="2026-12-29 22:00", all_day=False)
    found = rules.closed_days(date(2026, 12, 24), date(2027, 1, 1), events(center, evening))
    assert found == {date(2026, 12, 25): ("Closed", "Christmas Day"),
                     date(2026, 12, 27): ("Closed", "Building maintenance"),
                     date(2026, 12, 31): ("Closed", "Staff day")}  # a closure for part of a day isn't a closed day
    assert rules.closed_days(date(2026, 12, 30), date(2026, 12, 30), booking_type="overnight group") == {
        date(2026, 12, 30): ("Lodge full", "Retreat")}
    assert rules.closed_days(date(2027, 12, 25), date(2027, 12, 25)) == {date(2027, 12, 25): ("Closed", "Christmas Day")}
    assert rules.closed_reason("Closed", "Christmas Day") == "Closed: Christmas Day."
    assert rules.closed_reason("Closed", "") == "Closed."


def test_find_a_time_never_offers_a_closed_day_or_a_block_in_a_closed_room(monkeypatch):
    """Closed is closed: Christmas, a day the center is closed and an Archery block while its room is closed are
    blocked, and the closure is the whole reason, whatever else the block has."""
    monkeypatch.setattr(C, "RED_DAYS", {"12-25": "Christmas Day"})
    staff = staff_df(person("pat-example"), person("sam-sample"))
    res = resources_df(*_ROOMS)
    evs = events(_closure(start="2026-12-21 00:00", end="2026-12-22 00:00"),
                 _closure("CLOSED - Building maintenance", rooms=(), start="2026-12-23 00:00", end="2026-12-24 00:00"),
                 _closure("CLOSED - Fire drill", rooms=(), start="2026-12-22 09:00", end="2026-12-22 10:00",
                          all_day=False))
    found = rules.find_availability(evs, staff, res, date(2026, 12, 21), date(2026, 12, 25), "AR", 8, "I")
    by_day = {d: set(g["reasons"]) for d, g in found.groupby("date")}
    assert set(found.loc[found["date"] == date(2026, 12, 25), "status"]) == {"Blocked"}
    assert by_day[date(2026, 12, 25)] == {"Closed: Christmas Day."}
    assert by_day[date(2026, 12, 23)] == {"Closed: Building maintenance."}
    assert by_day[date(2026, 12, 21)] == {"MPR2 is closed then: floor refinishing."}
    tue = found[found["date"] == date(2026, 12, 22)].set_index("block")
    assert tue.loc["9:00–10:15 AM", "reasons"] == "Closed: Fire drill."
    assert tue.loc["12:45–2:00 PM", "status"] == "Open"
    assert set(found.loc[found["date"] == date(2026, 12, 24), "status"]) == {"Open"}
    # Indoor Climbing isn't in MPR2: the room's closure doesn't close it.
    climb = rules.find_availability(evs, staff, res, date(2026, 12, 21), date(2026, 12, 21), "IC", 8, "I")
    assert set(climb["status"]) == {"Open"}


def test_the_sample_plants_a_room_closure(sample_snapshot):
    s = sample_snapshot
    shut = s.events[s.events["event_type"] == "closure"]
    assert sorted(shut["title"]) == ["CLOSED - Building maintenance", "CLOSED - MPR2: floor refinishing",
                                     "Unavailable: MPR2, MPR3"]  # the last from the school district's schedule
    v = rules.run_all_checks(s.events, s.staff, s.resources, s.window)
    closed = v[v["rule_id"] == "room_closed"]
    [hit] = closed[closed["subject"] == "MPR2"].to_dict("records")
    assert pd.Timestamp(hit["date"]).date() == date(2026, 12, 10)
    assert "(floor refinishing)" in hit["message"]
    # The school district's Wednesday the MPRs are unavailable: each of MPR3's five bookings that day is in a closed
    # room (they were five double-bookings with the closure before closed was closed).
    school = closed[closed["subject"] == "MPR3"]
    assert len(school) == 5 and {pd.Timestamp(d).date() for d in school["date"]} == {date(2026, 12, 16)}
    assert all(m.endswith("is booked in MPR3, which is closed then.") for m in school["message"])
    assert set(closed["subject"]) == {"MPR2", "MPR3"}
    doubles = v[v["rule_id"] == "room_double_booked"]
    assert not any(set(ids) & set(shut["event_id"]) for ids in doubles["event_ids"])
    [turn] = v[v["rule_id"] == "lodge_turnover"].to_dict("records")
    assert pd.Timestamp(turn["date"]).date() == date(2026, 12, 12)
    assert turn["message"].startswith("26 lodge rooms check out")


def test_equipment_pool_keeps_sessions_first():
    from roundup import catalog
    fat = next(p for p in catalog.pools() if "FTB" in p.programs)
    a = ev("FTB - Group One", booked=fat.count - 1, department="Adventure")
    b = ev("FTB - Winter Session", booked=3, event_type="session", department="Adventure")
    hits = rules.check_equipment_pools(events(a, b))
    assert len(hits) == 1 and fat.name in hits[0].message
    assert "move “FTB - Group One”" in hits[0].recommendation
    assert rules.check_equipment_pools(events(a)) == []  # one program alone is never flagged
    use = rules.pool_use(events(a, b))
    assert int(use.loc[use["pool"] == fat.name, "needed"].iloc[0]) == fat.count + 2


def test_two_departments_first_name_matches_one_other_person():
    staff = staff_df(person("ski-rowan", name="Rowan", department="Ski & Snowboard"),
                     person("rowan-drift", name="Rowan Drift", department="Recreation"),
                     person("sam-oak", name="Sam Oak", department="Recreation"))
    work = events(ev("Ski lesson", staff=["ski-rowan"]))
    hits = rules.check_two_departments(work, staff)
    assert len(hits) == 1 and "Rowan Drift" in hits[0].message and hits[0].severity == "check"
    twin = staff_df(person("ski-rowan", name="Rowan", department="Ski & Snowboard"),
                    person("rowan-drift", name="Rowan Drift", department="Recreation"),
                    person("rowan-pine", name="Rowan Pine", department="Adventure"))
    assert rules.check_two_departments(work, twin) == []  # two possible matches: can't say


def test_allowed_overlap_is_listed_as_approved():
    gf = ev("GF - Sample Troop", event_type="GF shift", start=f"{WED} 8:00", end=f"{WED} 16:00", staff=["fac"],
            group_name="Sample Troop", department="Groups & Military")
    prog = ev("IC - Other Group", staff=["fac"])
    hits = rules.check_allowed_overlaps(events(gf, prog), staff_df(person("fac", role="group facilitator")))
    assert len(hits) == 1 and hits[0].severity == "approved" and hits[0].approved_by == "Program manager"
    same = {**prog, "group_name": "Sample Troop", "title": "IC - Sample Troop"}
    assert rules.check_allowed_overlaps(events(gf, same), staff_df(person("fac"))) == []


def test_apply_approvals_marks_hits_approved_and_skips_withdrawn():
    found = rules.violations_frame(rules.check_no_double_booked_programs(
        events(ev("AR - Group One"), ev("AR - Group Two"))))
    key = found["key"].iloc[0]
    ok = pd.DataFrame([{"violation_key": key, "approved_by_role": "Program manager", "status": "active"}])
    out = rules.apply_approvals(found.copy(), ok)
    assert out["severity"].iloc[0] == "approved" and out["approved_by"].iloc[0] == "Program manager"
    gone = ok.assign(status="withdrawn")
    assert rules.apply_approvals(found.copy(), gone)["severity"].iloc[0] == "conflict"


def test_pilot_can_turn_a_check_off_for_its_own_bookings(monkeypatch):
    from roundup import catalog
    df = events(ev("AR - Group One", department="Equestrian"), ev("AR - Group Two", department="Equestrian"))
    found = rules.violations_frame(rules.check_no_double_booked_programs(df))
    monkeypatch.setattr(catalog, "checks_off", lambda: {"Equestrian": {"double_booked_program"}})
    assert rules.drop_pilot_checks(found, df).empty
    monkeypatch.setattr(catalog, "checks_off", lambda: {"Recreation": {"double_booked_program"}})
    assert len(rules.drop_pilot_checks(found, df)) == 1


def test_sample_plants_each_department_check(sample_snapshot):
    s = sample_snapshot
    v = rules.run_all_checks(s.events, s.staff, s.resources, s.window, today=date(2026, 12, 15))
    found = set(v["rule_id"])
    for rule_id in ("arena_horse_limit", "equipment_pool", "lodge_turnover", "two_departments",
                    "volunteer_unfilled"):
        assert rule_id in found, rule_id
    assert "approved" in set(v["severity"])
