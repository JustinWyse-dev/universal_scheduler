"""Parser and cleanup tests. Every value here is invented."""
from __future__ import annotations

import json

import pandas as pd

from roundup import config as C
from roundup import refresh
from roundup.sources import common, metabase, outlook

DOMAIN = "@nationalabilitycenter.org"


def row(subject, start="2026-12-09T12:30:00", end="2026-12-09T14:15:00", cal="adventureschedule", **kw):
    base = {"calendar": cal, "event_id": f"AAMk{abs(hash(subject + start)) % 10**12}", "subject": subject,
            "start": start, "end": end, "all_day": "False", "location": "", "attendees": "[]",
            "categories": "[]", "show_as": "busy", "cancelled": "False", "notes": ""}
    for key in ("attendees", "categories"):
        if key in kw and not isinstance(kw[key], str):
            kw[key] = json.dumps(kw[key])
    base.update(kw)
    return base


# ---------------------------------------------------------------------------
# Cleanup (data minimization)
# ---------------------------------------------------------------------------


def test_strip_contact_removes_phones_emails_links_and_meeting_ids():
    text = "Call 435-555-0199 or pat@example.org https://teams.microsoft.com/l/x Meeting ID: 123 456 789 Passcode: ab12"
    out = common.strip_contact(text)
    assert "555" not in out and "@" not in out and "http" not in out
    assert "123 456" not in out and "ab12" not in out


def test_clean_notes_keeps_only_whitelisted_lines():
    notes = ("Lesson Time: 10:30am – 11:45am | Participant: Jamie Doe, wheelchair user | Staff: Sam Aspen | "
             "Join on Teams https://teams.microsoft.com/x | Scheduled By Pat")
    out = common.clean_notes(notes)
    assert out == "Lesson Time: 10:30am – 11:45am | Staff: Sam Aspen | Scheduled By Pat"


def test_clean_location_drops_online_meetings():
    assert common.clean_location("Microsoft Teams Meeting") == ""
    assert common.clean_location("MPR2; The Hub") == "MPR2; The Hub"


def test_clean_subject_drops_bracketed_name_lists():
    assert outlook.clean_subject("IC - Family Day [Jo Smith, Al Jones]") == "IC - Family Day"


def test_parse_time_range():
    assert common.parse_time_range("Lesson Time: 10:30am – 11:45am") is not None
    s, e = common.parse_time_range("Lesson Time: 1pm-2:15pm")
    assert (s.hour, e.hour, e.minute) == (13, 14, 15)


def test_staff_id_merges_two_mailboxes():
    assert common.staff_id_for("Sam Aspen", "sam.aspen" + DOMAIN) == common.staff_id_for("Sam Aspen", "sam@discovernac.org")


# ---------------------------------------------------------------------------
# Outlook subject conventions
# ---------------------------------------------------------------------------


def test_hold_and_request_prefixes():
    hold = outlook.parse_row(row("HOLD - AR - Sample School"))
    assert hold["status"] == "hold" and hold["program_code"] == "AR" and hold["title"] == "AR - Sample School"
    req = outlook.parse_row(row("REQUEST PS - Sample Camp"))
    assert req["status"] == "request" and req["program_code"] == "PS"


def test_gf_shift():
    ev = outlook.parse_row(row("GF - Sample Veterans Retreat", cal="customschedule",
                               attendees=[["Sam Aspen", "sam" + DOMAIN]]))
    assert ev["event_type"] == "GF shift" and ev["group_name"] == "Sample Veterans Retreat"
    assert ev["staff"] == ["sam-aspen"]


def test_vehicle_booking():
    ev = outlook.parse_row(row("B05- Sample School pickup", cal="vehicleschedule",
                               attendees=[["Bus 05", "B05" + DOMAIN], ["Car 02", "C02" + DOMAIN]]))
    assert ev["event_type"] == "vehicle" and ev["vehicles"] == ["B05", "C02"]


def test_mod_drops_phone():
    ev = outlook.parse_row(row("MOD: Pat Lupine 435-555-0100", all_day="True",
                               start="2026-12-09T00:00:00", end="2026-12-10T00:00:00"))
    assert ev["event_type"] == "MOD" and "555" not in ev["title"]


def test_unparseable_is_marked_not_guessed():
    ev = outlook.parse_row(row("RD - MC Full Day", cal="camps", all_day="True",
                               start="2026-12-11T00:00:00", end="2026-12-12T00:00:00"))
    assert ev["parse_confidence"] == "unparsed"


def test_individual_lesson_names_masked():
    ev = outlook.parse_row(row("PB - Quinn Mesa"), mask_participants=True)
    assert ev["event_type"] == "individual lesson" and ev["title"] == "PB - Q.M."
    unmasked = outlook.parse_row(row("PB - Quinn Mesa"), mask_participants=False)
    assert unmasked["title"] == "PB - Quinn Mesa"


def test_group_names_not_masked():
    ev = outlook.parse_row(row("TB - Sample Veterans Retreat", cal="customschedule"))
    assert ev["title"] == "TB - Sample Veterans Retreat" and ev["event_type"] == "overnight group"


def test_lesson_time_gives_program_window_and_buffers():
    ev = outlook.parse_row(row("AR - Sample School", start="2026-12-09T12:30:00", end="2026-12-09T14:15:00",
                               notes="Lesson Time: 12:45pm – 2:00pm"))
    assert (ev["start"].hour, ev["start"].minute, ev["end"].hour) == (12, 45, 14)
    assert ev["buffer_before_min"] == 15 and ev["buffer_after_min"] == 15


def test_block_inference_without_lesson_time():
    ev = outlook.parse_row(row("AR - Sample School", start="2026-12-09T12:30:00", end="2026-12-09T14:15:00"))
    assert (ev["start"].hour, ev["start"].minute) == (12, 45) and ev["parse_confidence"] == "high"


def test_multi_code_subject_and_switch_note():
    ev = outlook.parse_row(row("AR/IC (switched from CY due to snow) - Sample School"))
    assert ev["program_code"] == "AR/IC"


def test_time_off_belongs_to_named_person():
    ev = outlook.parse_row(row("Rowan OFF - flex day", cal="camps", all_day="True",
                               start="2026-12-09T00:00:00", end="2026-12-10T00:00:00",
                               attendees=[["Sam Aspen", "sam" + DOMAIN], ["Rowan Birch", "rowan" + DOMAIN]]))
    assert ev["event_type"] == "time off" and ev["staff"] == ["rowan-birch"]
    assert ev["title"] == "Rowan · Time off"


def test_outlook_link_uses_the_original_exchange_id():
    # The connector's id writes "/" as "-" and "+" as "_"; Outlook on the web needs them back.
    link = outlook.web_link_for("AAkAbc-Def_Ghi=")
    assert "itemid=AAkAbc%2FDef%2BGhi%3D&" in link
    assert link.startswith("https://outlook.office365.com/owa/?itemid=")
    assert outlook.web_link_for("") == ""


def test_sample_events_have_nothing_to_open(sample_snapshot):
    assert (sample_snapshot.events["web_link"] == "").all()


def test_time_off_reasons_never_shown():
    t = outlook.time_off_title
    assert t("Robin sick") == "Robin · Time off" and t("Robin OFF - dentist appt") == "Robin · Time off"
    assert t("Robin PTO surgery recovery") == "Robin · Time off" and t("Robin Ash OFF") == "Robin Ash · Time off"
    assert t("Dentist - Robin off") == "Time off" and t("PTO") == "Time off"
    ev = outlook.parse_row(row("Wren OFF - family trip", cal="coachinterns", all_day="True",
                               start="2026-12-09T00:00:00", end="2026-12-10T00:00:00"))
    assert ev["event_type"] == "time off" and ev["title"] == "Wren · Time off"
    assert outlook.mask_names_in_title(ev["title"]) == "W. · Time off"
    assert outlook.mask_names_in_title("Time off") == "Time off"  # "Time" is not a name


def test_medical_reason_never_kept_in_notes():
    ev = outlook.parse_row(row("Sam PTO", notes="Doctor appointment for knee surgery | Staff: Sam"))
    assert "surgery" not in ev["notes"].lower()


def test_rooms_and_shared_mailboxes():
    people, rooms, vehicles = outlook.classify_attendees([
        ["MPR2", "mpr2@discovernac.org"], ["MMC Training Room", "MMCTrainingRoom" + DOMAIN],
        ["NAC Equestrian", "equestrian" + DOMAIN], ["Adventure Schedule", "adventureschedule" + DOMAIN],
        ["Sam Aspen", "sam" + DOMAIN]])
    assert rooms == ["MPR2", "Mountain Center Training Room"]
    assert [p[0] for p in people] == ["Sam Aspen"] and vehicles == []


def test_closure_subjects_are_closures_with_the_places_they_name():
    """'CLOSED -', 'Closure:', 'Room closed' and a place 'closed': its own kind of entry (never a room booking), with
    the rooms it names (one name each, as a booking's), nobody's work and no program."""
    cases = {
        "CLOSED - MPR2: floor refinishing": ["MPR2"],
        "Closure: Board Room": ["Board Room"],
        "MPR2 closed": ["MPR2"],
        "Board Room is closed": ["Board Room"],
        "Room closed - MPR3": ["MPR3"],
        "Multi-Purpose Room 2 closed for cleaning": ["MPR2"],
        "Lodge Room 104 closed": ["Lodge Room 104"],
        "The Hub Conference Room closed": ["Hub Conference Room"],
        "CLOSED - Building maintenance": [],  # names no place: the whole center
        "CLOSED": [],
    }
    for subject, rooms in cases.items():
        ev = outlook.parse_row(row(subject, start="2026-12-10T00:00:00", end="2026-12-11T00:00:00", all_day="True",
                                   attendees=[["Sam Aspen", "sam" + DOMAIN]]))
        assert (ev["event_type"], ev["rooms"]) == ("closure", rooms), subject
        assert ev["title"] == subject and ev["staff"] == [] and ev["program_code"] == ""


def test_a_closure_keeps_its_room_mailbox_and_its_hold_or_cancellation():
    ev = outlook.parse_row(row("HOLD - CLOSED - MPR3: painting", attendees=[["MPR2", "mpr2@discovernac.org"]],
                               location="MPR2"))
    assert (ev["event_type"], ev["rooms"], ev["status"]) == ("closure", ["MPR2", "MPR3"], "hold")
    off = outlook.parse_row(row("CANCELLED - CLOSED - MPR2: floor refinishing"))
    assert (off["event_type"], off["status"]) == ("closure", "cancelled")


def test_words_that_only_look_like_a_closure_are_not_one():
    for subject in ("Closed captioning training", "Classroom closed", "Reservations closed for the season",
                    "AR - Sample Club", "Weekly Scheduling Meeting"):
        assert outlook.parse_row(row(subject))["event_type"] != "closure", subject
    # A day off stays time off, a room booking a room booking.
    assert outlook.parse_row(row("Sam OFF"))["event_type"] == "time off"
    booked = outlook.parse_row(row("Floor plan walkthrough", attendees=[["Board Room", "nacboardroom" + DOMAIN]]))
    assert booked["event_type"] == "room booking"


def test_partner_and_guest_attendees_are_not_staff():
    people, _, _ = outlook.classify_attendees([
        ["Sam Aspen", "sam" + DOMAIN], ["Pat Teacher", "pat@school.example.edu"],
        ["Lee Partner", "lee@partner.example.com"], ["HR", "hr@discovernac.org"]])
    assert [p[0] for p in people] == ["Sam Aspen"]


def test_not_staffed_category_is_noted():
    ev = outlook.parse_row(row("AR - Sample School", categories=["Not Staffed"]))
    assert ev["notes"].startswith("NOT STAFFED")


def test_cross_calendar_copies_merge():
    a = outlook.parse_row(row("Weekly Scheduling Meeting", cal="adventureschedule",
                              attendees=[["Sam Aspen", "sam" + DOMAIN]]))
    b = outlook.parse_row(row("Weekly Scheduling Meeting", cal="customschedule",
                              attendees=[["Pat Lupine", "pat" + DOMAIN]]))
    merged = outlook.merge_cross_calendar([a, b])
    assert len(merged) == 1 and set(merged.iloc[0]["staff"]) == {"sam-aspen", "pat-lupine"}


def test_volunteer_and_coach_mailboxes_are_not_staff():
    people, _, _ = outlook.classify_attendees([
        ["NAC Volunteer", "volunteer" + DOMAIN], ["COACH Interns", "coachinterns" + DOMAIN],
        ["COACH Interns", "coach.interns" + DOMAIN], ["Intern Schedule", "intern.schedule" + DOMAIN],
        ["Sam Aspen", "sam" + DOMAIN]])
    assert [p[0] for p in people] == ["Sam Aspen"]


def test_coach_intern_shift():
    ev = outlook.parse_row(row("COACH Intern Shift", cal="coachinterns", attendees=[["Sam Aspen", "sam" + DOMAIN]]))
    assert ev["event_type"] == "staff shift" and ev["calendar"] == "COACH Interns"
    assert ev["department"] == "Camps/Community/Education"


def test_coach_gathering_is_a_meeting_not_a_shift():
    crowd = [[f"Person {i}", f"person{i}" + DOMAIN] for i in range(C.COACH_SHIFT_MAX_PEOPLE + 1)]
    ev = outlook.parse_row(row("Sample Staff Breakfast", cal="coachinterns", attendees=crowd))
    assert ev["event_type"] == "meeting" and len(ev["staff"]) == len(crowd)
    # The same crowd on the Intern Schedule keeps its old reading.
    assert outlook.parse_row(row("Sample Staff Breakfast", cal="internschedule", attendees=crowd))["event_type"] == "staff shift"


def test_shared_mailboxes_are_not_people():
    people, _, _ = outlook.classify_attendees([
        ["NAC Lodging", "lodging" + DOMAIN], ["Reservations", "reservations" + DOMAIN],
        ["Program Office", "Program.Office" + DOMAIN], ["HR", "hr@discovernac.org"],
        ["Sam Aspen", "sam" + DOMAIN]])
    assert [p[0] for p in people] == ["Sam Aspen"]


def test_volunteer_calendar_item_of_its_own():
    ev = outlook.parse_row(row("Volunteer Orientation", cal="volunteer", categories=["Training"]))
    assert ev["event_type"] == "training" and ev["department"] == "Volunteers"
    assert ev["calendar"] == "NAC Volunteer"


def test_supported_volunteer_names_masked_in_coach_subjects():
    m = outlook.mask_names_in_title
    assert m("Barn Chores - Wren") == "Barn Chores - W."
    assert m("Admin Tasks - Wren, Arden, Lane & Teagan") == "Admin Tasks - W., A., L. & T."
    assert m("Archery Set up & Support - Wren") == "Archery Set up & Support - W."
    assert m("Wren OFF") == "W. OFF" and m("Wren on Campus") == "W. on Campus"
    assert m("Wren Out of Town") == "W. Out of Town" and m("Pancakes with Wren") == "Pancakes with W."
    # NAC people invited to the event keep their names.
    assert m("Admin Tasks - Wren & Sage", keep={"sage"}) == "Admin Tasks - W. & Sage"
    assert m("Sage on Campus", keep={"sage"}) == "Sage on Campus"
    # Programs, places and plain titles are left alone.
    for title in ("PC ALL - Kite Making", "AR - Sample School", "Horse Greetings - Spring Open House",
                  "Morning Check-In & Coat Drop", "First Day of Spring Session", "Sage 9-5:30"):
        assert m(title) == title


def test_names_masked_only_on_coach_and_equestrian_and_after_merging():
    coach = outlook.parse_row(row("Barn Chores - Wren", cal="coachinterns", attendees=[["Sam Aspen", "sam" + DOMAIN]]))
    eq = outlook.parse_row(row("Barn Chores - Wren", cal="equestrian"))
    other = outlook.parse_row(row("Lodge Support - Wren", cal="customschedule", start="2026-12-10T09:00:00",
                                  end="2026-12-10T10:00:00"))
    out = outlook.mask_names(outlook.merge_cross_calendar([coach, eq, other])).set_index("calendar")["title"]
    assert out["NAC Equestrian + COACH Interns"] == "Barn Chores - W."   # the copies still merged
    assert out["Custom Schedule"] == "Lodge Support - Wren"


def test_equestrian_calendar_item_of_its_own():
    ev = outlook.parse_row(row("Barn Team Huddle", cal="equestrian", attendees=[["Sam Aspen", "sam" + DOMAIN]]))
    assert ev["calendar"] == "NAC Equestrian" and ev["department"] == "Equestrian"
    assert ev["event_type"] == "meeting" and ev["staff"] == ["sam-aspen"]


def test_program_calendar_decides_when_a_volunteer_copy_merges():
    # The Volunteer copy comes first on purpose: calendar order decides, not row order.
    vol = outlook.parse_row(row("Sample Family Day", cal="volunteer"))
    prog = outlook.parse_row(row("Sample Family Day", cal="adventureschedule",
                                 attendees=[["Sam Aspen", "sam" + DOMAIN]]))
    assert vol["department"] == "Volunteers" and prog["department"] == "Recreation"
    merged = outlook.merge_cross_calendar([vol, prog])
    assert len(merged) == 1
    ev = merged.iloc[0]
    assert ev["calendar"] == "Adventure Schedule + NAC Volunteer"
    assert ev["department"] == "Recreation" and ev["staff"] == ["sam-aspen"]


def test_event_ids_unique_for_similar_outlook_ids():
    a = outlook.parse_row({**row("A"), "event_id": "AAMkX" + "1" * 40 + "SAMETAIL" * 3})
    b = outlook.parse_row({**row("A"), "event_id": "AAMkY" + "2" * 40 + "SAMETAIL" * 3})
    assert a["event_id"] != b["event_id"]


# ---------------------------------------------------------------------------
# Metabase sources
# ---------------------------------------------------------------------------


def test_portal_offering_time_is_local_and_capacity_read():
    ev = metabase.parse_offering({"id": "a0X1", "class_name": "Ski & Snowboard Single Lesson", "program_c": "Ski",
                                  "start_date_c": "2026-12-12T00:00:00Z", "start_time_c": "09:00:00.000Z",
                                  "duration_mins_c": "150", "total_spots_available_c": "4", "spots_remaining": "-1"})
    assert ev["start"] == pd.Timestamp("2026-12-12 09:00") and ev["end"] == pd.Timestamp("2026-12-12 11:30")
    assert ev["booked"] == 5 and "Overbooked by 1" in ev["notes"]


def test_portal_cxl_name_flagged():
    ev = metabase.parse_offering({"id": "a0X2", "class_name": "CXL Nordic", "start_date_c": "2026-12-12",
                                  "start_time_c": "13:00:00Z", "duration_mins_c": "60"})
    assert ev["parse_confidence"] == "medium"


def test_lodge_room_name():
    assert metabase.lodge_room_name("Room 215 - 2 Twin (Lodge, National Ability Center)") == ("Lodge Room 215", "2 Twin")


def test_group_estimate_is_labelled_estimate():
    ev = metabase.parse_group_estimate({"id": "006X", "service_date": "2026-12-20", "group_name": "Sample School",
                                        "opp_stage": "Prospecting", "product_name": "Archery", "opp_days": "1",
                                        "exp_people": "12"})
    assert ev["status"] == "estimate" and "estimate" in ev["title"]


def test_metabase_reader_ignores_columns_outside_whitelist(tmp_path):
    pd.DataFrame([{"id": "1", "name": "x", "contact_phone": "435-555-0100"}]).to_csv(tmp_path / metabase.PORTAL_FILE)
    df = metabase._read(tmp_path, metabase.PORTAL_FILE, metabase.PORTAL_COLUMNS)
    assert "contact_phone" not in df.columns


# ---------------------------------------------------------------------------
# Refresh (staging -> snapshot)
# ---------------------------------------------------------------------------


def test_build_outlook_cleans_and_dedupes(tmp_path):
    folder = tmp_path / "outlook" / "adventureschedule_w1"
    folder.mkdir(parents=True)
    item = {"cal": "adventureschedule", "id": "AAMk1", "subject": "AR - Group 435-555-0100", "start": "2026-12-09T12:30:00",
            "end": "2026-12-09T14:15:00", "tz": "Mountain Standard Time", "all_day": False,
            "location": "Microsoft Teams Meeting",
            "attendees": [["Sam", "sam" + DOMAIN], ["bad", "not-an-email"], ["Guest", "guest@partner.example.com"]],
            "categories": [], "show_as": "busy", "cancelled": False,
            "notes": "Lesson Time: 12:45pm – 2:00pm | Participant needs: x"}
    lines = "\n".join(json.dumps(i) for i in (item, item))  # duplicate row
    (folder / "page_0000.jsonl").write_text(lines, encoding="utf-8")
    df = refresh.build_outlook(tmp_path)
    assert len(df) == 1
    r = df.iloc[0]
    assert "555" not in r["subject"] and r["location"] == "" and "Participant" not in r["notes"]
    assert json.loads(r["attendees"]) == [["Sam", "sam" + DOMAIN]]


def test_build_outlook_reads_another_spelling_as_the_same_calendar(tmp_path):
    item = {"id": "AAMk2", "subject": "COACH Intern Shift", "start": "2026-12-09T09:00:00",
            "end": "2026-12-09T13:00:00", "all_day": False, "attendees": [], "categories": []}
    for cal in ("coachinterns", "coach.interns"):
        folder = tmp_path / "outlook" / cal
        folder.mkdir(parents=True)
        (folder / "page_0000.jsonl").write_text(json.dumps({**item, "cal": cal}), encoding="utf-8")
    df = refresh.build_outlook(tmp_path)
    assert list(df["calendar"]) == ["coachinterns"]


def test_sample_snapshot_loads_through_same_parsers(sample_snapshot):
    s = sample_snapshot
    assert s.mode == "sample" and len(s.events) > 300
    assert set(s.events["source"]) >= {"outlook", "portal", "lodge", "group_estimates"}
    assert not s.events["event_id"].duplicated().any()
    assert s.events["title"].str.contains(r"\d{3}-\d{3}-\d{4}").sum() == 0
    assert set(C.STATUSES) >= set(s.events["status"])
