"""The ski Audit's core (roundup/skiaudit.py), on invented frames only: which bookings belong, lesson-by-lesson
matching, AUD-01 to AUD-12, the counts, What changed and the summary command. Every name, key and initial here is
invented."""
from __future__ import annotations

import ast
import itertools
import logging
import subprocess
import sys
import types
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import catalog
from roundup import config as C
from roundup import skiaudit as A
from roundup import skischema as S

MON, TUE, WED, THU, FRI, SAT, SUN = (f"2026-12-{d:02d}" for d in range(7, 14))
WEEK = (MON, TUE, WED, THU, FRI, SAT, SUN)
FIRST, LAST = date(2026, 12, 7), date(2026, 12, 13)
ALL = frozenset(A.OPTIONAL_FIELDS)
NOW = datetime(2026, 12, 7, 7, 0)  # the sample's own as-of: Monday 7:00 AM
_ids = itertools.count(1)


def row(day=TUE, half="AM", start="09:00", pkey="s-0001", initials="Q.S.", **kw) -> dict:
    """One lesson row on the ski sheet's grid (skischema.SHEET_COLUMNS plus event_id)."""
    n = next(_ids)
    rec = {c: "" for c in S.SHEET_COLUMNS}
    rec.update(date=day, half=half, kind="lesson", title=f"Ski lesson · {initials}", instructor="Avery Testwood",
               location=C.SKI_DEFAULT_LOCATION, status="confirmed", start=start, section="Single", lesson_type="Ski",
               pkey=pkey, initials=initials, discipline="two-track", tab=f"Sheet {day}", event_id=f"ski:fake{n}")
    rec.update(kw)
    return rec


def booking(day=TUE, half="AM", start="09:00", pkey="s-0001", initials="Q.S.", status="Registered", **kw) -> dict:
    """One Salesforce ski booking (skischema.BOOKING_COLUMNS)."""
    n = next(_ids)
    rec = {c: "" for c in S.BOOKING_COLUMNS}
    rec.update(booking_key=f"bk-{n}", record_id=f"a0Zfake{n:011d}", date=day, half=half, start=start,
               section="Single", equipment="0", discipline="two-track", resort="", status=status, initials=initials,
               pkey=pkey, created="2026-12-01")
    rec.update(kw)
    return rec


def shift(day) -> dict:
    """An instructor's shift row: the sheet holds that day, and it is no lesson."""
    rec = {c: "" for c in S.SHEET_COLUMNS}
    rec.update(date=day, half="AM", kind="shift", title="Instructor", instructor="Avery Testwood")
    return rec


def edges() -> tuple[list[dict], list[dict]]:
    """Both copies reach the whole week: an instructor shift on the sheet each day, and a booking that doesn't
    belong (so it is no lesson) on its first and last days."""
    return [shift(d) for d in WEEK], [booking(MON, pkey="edge-a", status="Cancelled"),
                                      booking(SUN, pkey="edge-b", status="Cancelled")]


def frames(rows, books):
    return (pd.DataFrame(rows, columns=[*S.SHEET_COLUMNS, "event_id"]),
            pd.DataFrame(books, columns=list(S.BOOKING_COLUMNS)))


def run(rows, books, fields=ALL, first=FIRST, last=LAST, now=NOW, cover=True, **kw) -> A.Audit:
    shifts, far = edges() if cover else ([], [])
    sheet, bks = frames([*rows, *shifts], [*books, *far])
    return A.audit(sheet, bks, fields, first, last, now=now, **kw)


def rules(result: A.Audit) -> list[str]:
    return list(result.issues["rule"])


def one(result: A.Audit, rule: str) -> dict:
    hits = result.issues[result.issues["rule"] == rule]
    assert len(hits) == 1, result.issues[["rule", "what"]]
    return hits.iloc[0].to_dict()


# ---------------------------------------------------------------------------
# Which bookings belong
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("status, belongs, reads", [
    *[(s, True, "offered" if s == "Waitlist Scheduled" else "belongs") for s in S.BELONG_STATUSES],
    *[(s, False, "not") for s in S.NOT_BELONG_STATUSES],
    ("Cancelled", False, "not"),
    ("Cancelled - Weather", False, "not"),
    ("Cancelled by Participant", False, "not"),
    ("cancelled", False, "not"),
    ("Pending Review", None, "unknown"),
    ("", None, "unknown"),
    (None, None, "unknown"),
])
def test_belongs_reads_every_status(status, belongs, reads):
    assert A.belongs(status) is belongs
    assert A.reading(status) == reads


def test_a_hyphen_or_an_en_dash_in_a_status_reads_the_same():
    for status in ("Waitlist/Request - Cancelled", "Waitlist/Request\u2013Cancelled",
                   "waitlist/request \u2013 cancelled", "Waitlist/Request \u2014 Cancelled"):
        assert A.belongs(status) is False
        assert A._declined(status)
    assert A.belongs("Make-up Registered") is True and A.belongs("Make\u2011up Registered") is True


@pytest.mark.parametrize("setting", [True, False])
def test_alternative_lesson_follows_its_setting(monkeypatch, setting):
    monkeypatch.setattr(C, "SKI_ALTERNATIVE_LESSON_BELONGS", setting)
    assert A.belongs(S.ALTERNATIVE_STATUS) is setting
    on_grid = run([row()], [booking(status=S.ALTERNATIVE_STATUS)])
    assert rules(on_grid) == ([] if setting else ["ski_aud_02"])
    alone = run([], [booking(status=S.ALTERNATIVE_STATUS)])
    assert rules(alone) == (["ski_aud_01"] if setting else [])


def test_the_statuses_with_a_part_of_their_own_are_in_skischemas_tables():
    assert A.OFFERED_STATUS in S.BELONG_STATUSES and A.ACCEPTED_STATUS in S.BELONG_STATUSES
    assert A.DECLINED_STATUS in S.NOT_BELONG_STATUSES


def test_an_unknown_status_cant_be_checked_yet():
    paired = run([row()], [booking(status="Pending Review")])
    hit = one(paired, A.CANT_CHECK)
    assert hit["what"] == "Can't check yet: needs a known status." and hit["needs"] == "status"
    assert hit["severity"] == "unknown" and hit["label"] == "Can't check yet"
    alone = run([], [booking(status="Pending Review")])
    assert rules(alone) == [A.CANT_CHECK]  # never AUD-01: it may not belong
    assert alone.total == 1 and alone.matched == 0


# ---------------------------------------------------------------------------
# Matching: the seven cases
# ---------------------------------------------------------------------------
def test_a_lesson_pairs_on_day_half_and_participant_key():
    found = run([row()], [booking()])
    assert (found.total, found.matched, found.possible) == (1, 1, 0)
    assert found.issues.empty
    lesson = found.lessons.iloc[0]
    assert lesson["on"] == "both" and lesson["how"] == "exact" and bool(lesson["matched"])
    assert lesson["event_id"].startswith("ski:fake") and lesson["booking_key"].startswith("bk-")


def test_a_group_pairs_on_its_own_key_and_counts_once():
    group = dict(pkey="g-0001", initials="Q.S. & R.F.")
    found = run([row(**group)], [booking(**group, group="1", participants="2")])
    assert (found.total, found.matched) == (1, 1)
    # A member's own key isn't the group's: nothing pairs.
    apart = run([row(pkey="s-0009", initials="Q.S.")], [booking(**group, group="1", participants="2")])
    assert sorted(rules(apart)) == ["ski_aud_01", "ski_aud_02"] and apart.total == 2


def test_equal_keys_pair_when_both_sides_have_as_many_and_the_starts_agree():
    found = run([row(start="09:00"), row(start="10:30")], [booking(start="10:30"), booking(start="09:00")])
    assert (found.total, found.matched) == (2, 2)


def test_equal_keys_whose_starts_dont_agree_are_each_a_possible_match():
    found = run([row(start="09:00"), row(start="10:30")], [booking(start="09:00"), booking(start="11:00")])
    assert (found.total, found.possible, found.matched) == (4, 4, 0)
    assert set(found.issues["what"]) == {A.POSSIBLE_WORDS}
    assert set(found.issues["severity"]) == {"check"} and set(found.issues["label"]) == {"Possible match"}
    assert "2 rows on the ski sheet and 2 bookings in Salesforce" in found.issues.iloc[0]["fix"]


def test_one_side_with_more_is_a_possible_match_for_each_never_a_guess():
    found = run([row(start="09:00"), row(start="10:30")], [booking(start="09:00")])
    assert (found.total, found.possible) == (3, 3)
    assert set(rules(found)) == {A.POSSIBLE}
    assert "2 rows on the ski sheet and 1 booking in Salesforce" in found.issues.iloc[0]["fix"]


def test_the_same_initials_under_another_key_is_a_possible_match_never_a_pair():
    found = run([row(pkey="s-0001", initials="Q.S.")], [booking(pkey="s-0002", initials="Q.S.")])
    assert (found.total, found.possible) == (2, 2)
    assert rules(found) == [A.POSSIBLE, A.POSSIBLE]
    assert set(found.lessons["on"]) == {"sheet", "salesforce"}  # never paired
    assert "same initials" in found.issues.iloc[0]["fix"]
    # Other initials: each side keeps its own issue.
    apart = run([row(pkey="s-0001", initials="Q.S.")], [booking(pkey="s-0002", initials="T.W.")])
    assert sorted(rules(apart)) == ["ski_aud_01", "ski_aud_02"]
    # The same initials in the other half day: no near match.
    other_half = run([row(pkey="s-0001", initials="Q.S.")],
                     [booking(pkey="s-0002", initials="Q.S.", half="PM", start="13:00")])
    assert sorted(rules(other_half)) == ["ski_aud_01", "ski_aud_02"]


def test_one_person_in_the_morning_and_the_afternoon_is_two_lessons():
    found = run([row(half="AM", start="09:00"), row(half="PM", start="13:00")],
                [booking(half="PM", start="13:00"), booking(half="AM", start="09:00")])
    assert (found.total, found.matched) == (2, 2)


def test_one_person_on_several_days_is_one_lesson_a_day():
    found = run([row(day=TUE), row(day=WED), row(day=THU)], [booking(day=THU), booking(day=TUE), booking(day=WED)])
    assert (found.total, found.matched) == (3, 3)


def test_rows_and_bookings_with_no_key_never_pair():
    found = run([row(pkey="")], [booking(pkey="")])
    assert (found.total, found.matched) == (2, 0)
    assert found.cant_check == {"pkey": 2}
    assert set(rules(found)) == {A.CANT_CHECK}
    assert set(found.issues["what"]) == {"Can't check yet: needs lesson-by-lesson matching."}


def test_a_row_on_a_day_salesforces_copy_doesnt_reach_cant_be_checked():
    """Salesforce's copy reaches Mon to Tue; the sheet holds Mon to Wed: Wednesday's row can't be checked."""
    sheet, bks = frames([row(day=TUE), row(day=WED, pkey="s-0005"), shift(MON), shift(WED)],
                        [booking(day=MON, pkey="x", status="Cancelled"), booking(day=TUE)])
    found = A.audit(sheet, bks, ALL, FIRST, LAST, now=NOW)
    assert found.cant_check == {"salesforce": 1}
    assert one(found, A.CANT_CHECK)["what"] == "Can't check yet: needs this day's Salesforce bookings."
    assert "ski_aud_02" not in rules(found) and found.total == 2 and found.matched == 1


def test_a_booking_on_a_day_the_sheet_doesnt_hold_cant_be_checked_never_an_accusation():
    """The sheet holds Mon to Wed; a Saturday booking can't be checked, and Wednesday's row has its copy."""
    sheet, bks = frames([row(day=WED, pkey="s-0005"), shift(MON), shift(TUE)],
                        [booking(day=MON, pkey="x", status="Cancelled"), booking(day=SAT, pkey="s-0006")])
    found = A.audit(sheet, bks, ALL, FIRST, LAST, now=NOW)
    assert found.cant_check == {"sheet": 1}
    assert "ski_aud_01" not in rules(found)
    assert rules(found).count("ski_aud_02") == 1  # Wednesday's row: Salesforce's copy reaches it, with no booking


def test_with_no_bookings_at_all_every_row_cant_be_checked():
    found = A.audit(*frames([row(), row(pkey="s-0002", day=WED)], []), ALL, FIRST, LAST, now=NOW)
    assert found.cant_check == {"salesforce": 2} and found.total == 2 and found.matched == 0
    assert A.audit(None, None, ALL, FIRST, LAST, now=NOW).total == 0


def test_the_window_keeps_only_its_days():
    found = run([row(day=TUE), row(day=FRI, pkey="s-0002")], [booking(day=TUE), booking(day=FRI, pkey="s-0002")],
                first=date(2026, 12, 9), last=date(2026, 12, 12))
    assert found.total == 1 and found.lessons.iloc[0]["day"] == date(2026, 12, 11)


# ---------------------------------------------------------------------------
# The issues, each with its fix, and the "none" twin each names
# ---------------------------------------------------------------------------
def test_aud_01_a_booking_that_belongs_with_no_row_on_the_grid():
    hit = one(run([], [booking()]), "ski_aud_01")
    assert hit["label"] == "AUD-01" and hit["severity"] == "check"  # a data check (owner, Wave 22 question 2)
    assert hit["fix"].startswith("Add to the day's grid with a checked-off instructor")
    assert hit["sheet_says"] == "Not on the grid" and hit["salesforce_says"].startswith("Registered")
    assert hit["booking_key"].startswith("bk-") and hit["event_id"] == ""
    # An offered booking (Waitlist Scheduled) belongs too.
    assert rules(run([], [booking(status="Waitlist Scheduled")])) == ["ski_aud_01"]


def test_aud_01_says_so_when_its_row_sits_below_the_grid_as_cancelled():
    hit = one(run([row(below_grid="1")], [booking()]), "ski_aud_01")
    assert "cancelled" in hit["what"] and hit["sheet_says"] == "Cancelled on the ski sheet"
    assert hit["tab"].startswith("Sheet ")  # the tab where the cancelled row sits


def test_a_booking_that_doesnt_belong_with_no_row_is_nothing():
    for status in ("Waitlist", "Requested", "Online Cart", "Cancelled"):
        found = run([], [booking(status=status)])
        assert found.total == 0 and found.issues.empty


def test_aud_02_a_row_on_the_grid_whose_booking_doesnt_belong():
    hit = one(run([row()], [booking(status="Cancelled")]), "ski_aud_02")
    assert hit["fix"] == "Move below the grid as cancelled." and "Cancelled" in hit["what"]


def test_aud_02_a_row_on_the_grid_with_no_booking():
    found = run([row()], [])
    hit = one(found, "ski_aud_02")
    assert hit["what"] == "On the grid, but Salesforce has no booking for it."
    assert hit["salesforce_says"] == "No booking" and hit["event_id"].startswith("ski:fake")


def test_a_cancelled_row_below_the_grid_is_the_sheets_normal_record():
    found = run([row(below_grid="1")], [booking(status="Cancelled")])
    assert found.total == 0 and found.issues.empty
    # Nor a row below the grid with nothing in Salesforce, nor one marked cancelled on the grid.
    assert run([row(below_grid="1")], []).issues.empty
    assert run([row(status="cancelled")], [booking(status="Cancelled")]).issues.empty


def test_a_cancelled_rebooking_is_one_lesson():
    """The same participant cancelled once (below the grid, a cancelled booking) and booked again: one lesson."""
    found = run([row(), row(below_grid="1")], [booking(status="Cancelled"), booking()])
    assert (found.total, found.matched) == (1, 1)


def test_aud_03_an_offered_row_whose_offer_was_taken():
    hit = one(run([row(fill="offered")], [booking(status="Waitlist Registered")]), "ski_aud_03")
    assert hit["severity"] == "check" and hit["fix"].startswith("Change the fill to normal")
    assert "marked offered" in hit["sheet_says"]


def test_a_pink_row_still_waitlist_scheduled_is_nothing():
    found = run([row(fill="offered")], [booking(status="Waitlist Scheduled")])
    assert (found.total, found.matched) == (1, 1)


def test_aud_04_a_declined_offer_still_on_the_grid_and_never_also_aud_02():
    found = run([row(fill="offered")], [booking(status=A.DECLINED_STATUS)])
    assert rules(found) == ["ski_aud_04"]
    assert one(found, "ski_aud_04")["fix"] == "Remove from the grid."
    # A hyphen in the export reads the same.
    assert rules(run([row()], [booking(status="Waitlist/Request - Cancelled")])) == ["ski_aud_04"]
    # Beside another booking that doesn't belong, the declined offer is the one the row goes with.
    both = run([row(start="09:00")], [booking(status="Cancelled", start="09:00"),
                                      booking(status=A.DECLINED_STATUS, start="10:00")])
    assert rules(both) == ["ski_aud_04"]


def test_a_declined_offer_off_the_grid_is_nothing():
    assert run([row(below_grid="1")], [booking(status=A.DECLINED_STATUS)]).issues.empty
    assert run([], [booking(status=A.DECLINED_STATUS)]).issues.empty


def test_aud_05_the_same_day_another_start():
    found = run([row(start="09:00")], [booking(start="10:30")])
    hit = one(found, "ski_aud_05")
    assert hit["what"] == "Another start time: 9:00 AM on the ski sheet, 10:30 AM in Salesforce."
    assert hit["fix"] == "Move to the Salesforce time, or fix Salesforce."
    assert found.total == 1


def test_aud_05_the_same_day_another_half():
    found = run([row(half="AM", start="09:00")], [booking(half="PM", start="13:00")])
    assert rules(found) == ["ski_aud_05"] and found.total == 1
    assert "Another half day: AM on the ski sheet, PM in Salesforce." == one(found, "ski_aud_05")["what"]


def test_aud_05_the_only_unmatched_row_and_booking_with_one_key_on_another_day():
    found = run([row(day=TUE)], [booking(day=THU)])
    hit = one(found, "ski_aud_05")
    assert hit["what"] == "Another day: Tue Dec 8 on the ski sheet, Thu Dec 10 in Salesforce."
    assert hit["day"] == date(2026, 12, 8) and found.total == 1  # the sheet's day: where the row is moved from
    assert "Thu Dec 10" in hit["salesforce_says"]


def test_aud_05_never_guesses_with_more_than_one_left():
    found = run([row(day=TUE)], [booking(day=WED), booking(day=THU)])
    assert sorted(rules(found)) == ["ski_aud_01", "ski_aud_01", "ski_aud_02"] and found.total == 3
    two_that_day = run([row(day=TUE, half="AM")], [booking(day=TUE, half="PM", start="13:00"),
                                                   booking(day=TUE, half="PM", start="14:00")])
    assert A.POSSIBLE not in rules(two_that_day) and "ski_aud_05" not in rules(two_that_day)


def test_aud_05_a_pair_on_another_day_still_compares_the_rest():
    hit = one(run([row(day=TUE, resort="DV")], [booking(day=THU, resort="CY")]), "ski_aud_06")
    assert "Deer Valley" in hit["what"]


def test_aud_06_resorts_differ():
    hit = one(run([row(resort="DV")], [booking(resort="CY")]), "ski_aud_06")
    assert hit["what"] == "Another resort: Deer Valley on the ski sheet, Canyons in Salesforce."
    home = one(run([row(resort="")], [booking(resort="PCM")]), "ski_aud_06")
    assert "the home mountain on the ski sheet" in home["what"] and "Park City Mountain" in home["what"]


def test_a_resort_written_as_a_name_reads_as_its_code():
    assert run([row(resort="DV")], [booking(resort="Deer Valley")]).matched == 1
    assert run([row(resort="")], [booking(resort="National Ability Center")]).matched == 1
    assert run([row(resort="CY")], [booking(resort="Canyons Village")]).matched == 1


def test_a_backend_without_resort_cant_check_any_lesson_and_none_matches():
    lessons = [("s-0001", TUE), ("s-0002", WED), ("s-0003", THU)]
    found = run([row(day=d, pkey=k, resort="DV") for k, d in lessons],
                [booking(day=d, pkey=k, resort="CY") for k, d in lessons], fields=ALL - {"resort"})
    assert found.total == 3 and found.matched == 0
    assert found.cant_check == {"resort": 3}
    assert "ski_aud_06" not in rules(found)
    assert all("resort" in needs for needs in found.lessons["needs"])
    assert set(found.issues["what"]) == {"Can't check yet: needs resort."}


def test_aud_07_equipment_against_non_equipment_even_without_a_discipline():
    found = run([row(lesson_type="Equipment", section="Equipment", discipline="")], [booking(equipment="0")])
    hit = one(found, "ski_aud_07")
    assert hit["what"] == "An equipment lesson on the ski sheet, not in Salesforce."
    assert found.cant_check == {"discipline": 1}
    other = one(run([row()], [booking(equipment="1")]), "ski_aud_07")
    assert other["what"] == "An equipment lesson in Salesforce, not on the ski sheet."


def test_aud_07_another_discipline_only_when_both_sides_have_one():
    hit = one(run([row(discipline="bi-ski")], [booking(discipline="mono-ski")]), "ski_aud_07")
    assert hit["what"] == "Another discipline: bi-ski on the ski sheet, mono-ski in Salesforce."
    assert hit["discipline"] == "bi-ski"  # beside the initials
    assert run([row(discipline="Bi-Ski")], [booking(discipline="bi ski")]).matched == 1
    missing = run([row(discipline="")], [booking(discipline="bi-ski")])
    assert rules(missing) == [A.CANT_CHECK] and missing.cant_check == {"discipline": 1}
    assert missing.issues.iloc[0]["what"] == "Can't check yet: needs discipline."


def test_what_each_source_says_never_carries_a_discipline():
    found = run([row(discipline="bi-ski", resort="DV")], [booking(discipline="mono-ski", resort="CY")])
    for col in ("sheet_says", "salesforce_says"):
        assert not any(d in text for text in found.issues[col] for d in ("bi-ski", "mono-ski", "two-track")), col
    hit = found.issues.iloc[0]
    assert hit["sheet_says"] == "9:00 AM · Deer Valley · Ski · Avery T."
    assert hit["salesforce_says"] == "Registered · 9:00 AM · Canyons · Single"


def test_a_backend_without_discipline_equipment_or_start_cant_check_them():
    found = run([row()], [booking()], fields=frozenset({"resort", "participants"}))
    assert found.cant_check == {"discipline": 1, "equipment": 1, "start": 1}
    assert found.matched == 0
    words = set(found.issues["what"])
    assert {"Can't check yet: needs the start time.",
            "Can't check yet: needs the lesson type (equipment or not)."} <= words


def _problem(rule, words, cant=False, needs="", label=None):
    return SimpleNamespace(rule=rule, label=f"AUD-{rule[-2:]}" if label is None else label, severity="conflict",
                           words=words, cant_check=cant, needs=needs)


def test_aud_08_and_09_come_from_must_with_who_could_cover():
    seen = []

    def must(r: dict):
        seen.append(r)
        if r["instructor"] == "Blake Mockley":
            return [_problem("ski_aud_08", "Not checked off for this lesson.")]
        if r["instructor"] == "Casey Fakerson":
            return [_problem("ski_aud_09", "On approved time off."), _problem("ski_aud_09", "Two lessons this half.")]
        if r["discipline"] == "slider":
            return [_problem("ski_aud_08", "Can't check: no mapping.", cant=True, needs="mapping")]
        return []

    rows = [row(pkey="s-0001", instructor="Blake Mockley"), row(pkey="s-0002", instructor="Casey Fakerson"),
            row(pkey="s-0003", discipline="slider"), row(pkey="s-0004", below_grid="1")]
    found = run(rows, [booking(pkey="s-0001"), booking(pkey="s-0002"), booking(pkey="s-0003", discipline="slider")],
                must=must)
    a8, a9 = one(found, "ski_aud_08"), one(found, "ski_aud_09")
    assert a8["what"] == "Not checked off for this lesson." and "Who could cover" in a8["fix"]
    assert a9["what"] == "On approved time off. Two lessons this half."  # one row a lesson: its words joined
    assert a8["event_id"] and a9["event_id"]
    cant = one(found, A.CANT_CHECK)
    assert cant["what"] == "Can't check: no mapping." and cant["needs"] == "mapping"
    # must gets each row on the grid as a dict (with its event id), never a row below the grid.
    assert {r["pkey"] for r in seen} == {"s-0001", "s-0002", "s-0003"} and all("event_id" in r for r in seen)


def test_must_problems_given_as_dicts_work_too():
    found = run([row()], [booking()], must=lambda r: [{"rule": "ski_aud_09", "label": "AUD-09",
                                                       "severity": "conflict", "words": "Off that day's grid.",
                                                       "cant_check": False, "needs": ""}])
    assert one(found, "ski_aud_09")["what"] == "Off that day's grid."


@pytest.mark.parametrize("rule, label, aud", [
    ("ski_checked_off", "", "ski_aud_08"),
    ("ski_available", "", "ski_aud_09"),
    ("ski_one_lesson_per_half", "", "ski_aud_09"),
    ("something_else", "AUD-08", "ski_aud_08"),
])
def test_a_problem_named_by_its_must_rule_or_label_is_its_aud_check(rule, label, aud):
    found = run([row()], [booking()], must=lambda r: [_problem(rule, "Words.", label=label)])
    hit = one(found, aud)
    assert hit["label"] == f"AUD-{aud[-2:]}" and found.counts[hit["label"]] == 1


def test_a_problem_from_another_check_is_counted_under_its_own_label():
    found = run([row()], [booking()], must=lambda r: [_problem("ski_other", "Something else.", label="SKI-X")])
    hit = one(found, "ski_other")
    assert hit["label"] == "SKI-X" and found.counts["SKI-X"] == 1 and found.matched == 0
    assert len(A.rows_for(found, "SKI-X")) == A.count_for(found, "SKI-X") == 1


def test_aud_10_from_needs_none_and_draft():
    rows = [row(pkey="s-0001", instructor=""), row(pkey="s-0002", tab="draft"), row(pkey="s-0003")]
    states = {"": "none", "draft": "draft"}
    found = run(rows, [booking(pkey=f"s-000{n}") for n in (1, 2, 3)],
                needs=lambda r: "none" if not r["instructor"] else states.get(r["tab"], ""))
    hits = found.issues[found.issues["rule"] == "ski_aud_10"]
    assert sorted(hits["what"]) == ["Draft assignment, not published.", "Needs an instructor."]
    assert all("Who could cover" in fix for fix in hits["fix"])
    assert found.counts["AUD-10"] == 2 and found.matched == 1
    assert set(hits["severity"]) == {"conflict"}


def test_aud_10_counts_each_row_on_the_grid_that_needs_an_instructor_whatever_salesforce_has():
    """So the Audit, the TV and the Day strip count the same lessons (skidays.day_lines): paired or not, with a key
    or not, on a day Salesforce's copy reaches or not; never a row below the grid."""
    rows = [row(day=TUE, pkey="s-0001", instructor=""), row(day=TUE, pkey="s-0002", instructor=""),
            row(day=WED, pkey="", instructor=""), row(day=WED, pkey="s-0004", instructor="", start="10:00"),
            row(day=WED, pkey="s-0004", instructor="", start="11:00"),
            row(day=THU, pkey="s-0006", instructor="", below_grid="1"),
            row(day=FRI, pkey="s-0007", instructor="")]
    books = [booking(day=TUE, pkey="s-0001"), booking(day=WED, pkey="s-0004", start="09:00"),
             booking(day=FRI, pkey="s-0007", status="Cancelled")]
    found = run(rows, books, needs=lambda r: "" if r["instructor"] else "none")
    per_day = found.issues[found.issues["rule"] == "ski_aud_10"].groupby("day").size().to_dict()
    assert per_day == {date(2026, 12, 8): 2, date(2026, 12, 9): 3, date(2026, 12, 11): 1}


def test_aud_11_a_group_with_no_participant_rows_is_a_reminder():
    group = dict(pkey="g-0001", initials="Q.S. & R.F.")
    hit = one(run([row(**group)], [booking(**group, group="1", participants="0")]), "ski_aud_11")
    assert hit["severity"] == "check" and hit["fix"].startswith("Reminder only")
    assert run([row(**group)], [booking(**group, group="1", participants="3")]).matched == 1
    missing = run([row(**group)], [booking(**group, group="1", participants="3")], fields=ALL - {"participants"})
    assert missing.cant_check == {"participants": 1}
    # A group booking with no row is AUD-01 and AUD-11 both.
    alone = run([], [booking(**group, group="1", participants="0")])
    assert rules(alone) == ["ski_aud_01", "ski_aud_11"] and alone.total == 1


def _dv(day, start, half="AM", resort="DV", taken=("2026-12-07T01:00", "2026-12-07T07:00"), before="Avery Testwood",
        after="Blake Mockley", resort_before=None):
    """A lesson whose instructor changed between two snapshots of the sheet, and its booking."""
    first = row(day=day, start=start, half=half, resort=resort_before or resort, pkey="s-0042", instructor=before)
    second = dict(first, instructor=after, resort=resort)
    snaps = [(taken[0], pd.DataFrame([{S.TAKEN_AT: taken[0], **first}])),
             (taken[1], pd.DataFrame([{S.TAKEN_AT: taken[1], **second}]))]
    return second, booking(day=day, start=start, half=half, resort=resort, pkey="s-0042"), snaps


def test_aud_12_a_deer_valley_swap_less_than_48_hours_before_the_start():
    lesson, book, snaps = _dv(TUE, "09:00")  # seen Mon 7:00 AM: 26 hours ahead
    hit = one(run([lesson], [book], sheet_snapshots=snaps), "ski_aud_12")
    assert hit["what"] == ("Instructor changed from Avery T. to Blake M., 26 hours before the start (between "
                           "1:00 AM and 7:00 AM today).")
    assert hit["fix"] == "Call Deer Valley." and hit["severity"] == "check" and hit["label"] == "AUD-12"


def test_aud_12_says_who_was_put_on_or_taken_off():
    lesson, book, snaps = _dv(TUE, "09:00", before="")
    assert one(run([lesson], [book], sheet_snapshots=snaps), "ski_aud_12")["what"].startswith(
        "Instructor put on: Blake M., 26 hours")
    lesson, book, snaps = _dv(TUE, "09:00", after="")
    assert one(run([lesson], [book], sheet_snapshots=snaps), "ski_aud_12")["what"].startswith(
        "Instructor taken off: Avery T., 26 hours")


def test_no_aud_12_for_a_swap_60_hours_before_the_start():
    lesson, book, snaps = _dv(WED, "19:00", half="PM")  # Wed 7:00 PM is 60 hours after Mon 7:00 AM
    assert "ski_aud_12" not in rules(run([lesson], [book], sheet_snapshots=snaps))


def test_no_aud_12_for_a_swap_away_from_deer_valley():
    lesson, book, snaps = _dv(TUE, "09:00", resort="CY")
    assert "ski_aud_12" not in rules(run([lesson], [book], sheet_snapshots=snaps))
    # Nor for a lesson moved from Deer Valley to Canyons with its swap.
    lesson, book, snaps = _dv(TUE, "09:00", resort="CY", resort_before="DV")
    assert "ski_aud_12" not in rules(run([lesson], [book], sheet_snapshots=snaps))
    # Nor with the same instructor on both snapshots.
    lesson, book, snaps = _dv(TUE, "09:00", after="Avery Testwood")
    assert "ski_aud_12" not in rules(run([lesson], [book], sheet_snapshots=snaps))


def test_aud_12_follows_the_hours_set_on_the_rules_tab():
    lesson, book, snaps = _dv(WED, "19:00", half="PM")
    with catalog.using({"ski_dv_change": {"settings": {"hours": 72}}}):
        found = run([lesson], [book], sheet_snapshots=snaps)
    assert "60 hours before the start" in one(found, "ski_aud_12")["what"]
    assert one(found, "ski_aud_12")["severity"] == "check"  # a changed number changes nothing else


def test_aud_12_follows_ski_dv_change_turned_off_or_made_a_conflict_on_the_rules_tab():
    lesson, book, snaps = _dv(TUE, "09:00")
    with catalog.using({"ski_dv_change": {"enabled": False}}):
        off = run([lesson], [book], sheet_snapshots=snaps)
    assert "ski_aud_12" not in rules(off) and "AUD-12" not in off.counts
    with catalog.using({"ski_dv_change": {"severity": "conflict"}}):
        assert one(run([lesson], [book], sheet_snapshots=snaps), "ski_aud_12")["severity"] == "conflict"
    with catalog.using({"ski_dv_change": {"severity": "conflict"}, "ski_aud_12": {"severity": "check"}}):
        assert one(run([lesson], [book], sheet_snapshots=snaps), "ski_aud_12")["severity"] == "check"


def test_aud_12_stays_after_the_lesson_has_begun():
    """A custom range of past days still shows it (sample mode's week moves on, Utah's clock with it)."""
    lesson, book, snaps = _dv(TUE, "09:00")
    found = run([lesson], [book], sheet_snapshots=snaps, now=datetime(2026, 12, 10, 9, 30))
    assert "between 1:00 AM and 7:00 AM on Mon Dec 7" in one(found, "ski_aud_12")["what"]


def test_aud_12_uses_the_fallback_key_while_matching_is_off():
    lesson, book, snaps = _dv(TUE, "09:00")
    snaps = [(t, f.assign(pkey="")) for t, f in snaps]
    found = run([dict(lesson, pkey="")], [], sheet_snapshots=snaps)
    assert one(found, "ski_aud_12")["what"].startswith("Instructor changed from Avery T. to Blake M.")


def test_issues_and_lessons_carry_their_column_lists():
    found = run([row()], [booking(start="10:00")])
    assert list(found.issues.columns) == list(S.ISSUE_COLUMNS)
    assert list(found.lessons.columns) == list(A.AUDIT_LESSON_COLUMNS)
    empty = run([], [])
    assert list(empty.issues.columns) == list(S.ISSUE_COLUMNS) and empty.total == 0 and empty.matched == 0


# ---------------------------------------------------------------------------
# Counting
# ---------------------------------------------------------------------------
def _mixed():
    rows = [row(pkey="s-0001"), row(pkey="s-0002", day=WED),                        # two that match
            row(pkey="s-0003", resort="DV", discipline="bi-ski"),                   # AUD-06 and AUD-07
            row(pkey="s-0004", start="09:00", day=THU),                             # AUD-05
            row(pkey="s-0005", day=FRI),                                            # AUD-02
            row(pkey="s-0006", day=FRI, half="PM", start="13:00"),                  # with the next: possible
            row(pkey="s-0006", day=FRI, half="PM", start="14:00"),
            row(pkey="s-0007", day=SAT, discipline=""),                             # can't check discipline
            row(pkey="s-0009", day=SAT, half="PM", start="13:00", instructor="")]   # AUD-10, and its pair: AUD-06
    books = [booking(pkey="s-0001"), booking(pkey="s-0002", day=WED),
             booking(pkey="s-0003", resort="CY", discipline="mono-ski"),
             booking(pkey="s-0004", start="10:00", day=THU),
             booking(pkey="s-0006", day=FRI, half="PM", start="13:00"),
             booking(pkey="s-0007", day=SAT),
             booking(pkey="s-0008", day=SAT, half="PM", start="13:00", initials="T.W."),   # AUD-01
             booking(pkey="s-0009", day=SAT, half="PM", start="13:00", resort="PCM")]
    return run(rows, books, needs=lambda r: "" if r["instructor"] else "none")


def test_the_counts_m_n_and_each_label_equal_the_rows_its_filter_lists():
    found = _mixed()
    # 6 pairs (s-0001, 2, 3, 4, 7 and 9), 1 row and 1 booking left alone, and s-0006's 2 rows and 1 booking.
    assert found.total == 6 + 1 + 1 + 3 == 11
    assert found.matched == 2 == int(found.lessons["matched"].sum())
    issues = found.issues
    for name, n in found.counts.items():
        assert n == int((issues["label"] == name).sum())
    assert found.counts["AUD-06"] == 2 and found.counts["AUD-07"] == 1  # one lesson carries AUD-06 and AUD-07
    assert (found.counts["AUD-01"], found.counts["AUD-02"], found.counts["AUD-05"], found.counts["AUD-10"]) == (
        1, 1, 1, 1)
    assert found.possible == 3 == int((issues["rule"] == A.POSSIBLE).sum()) == int(found.lessons["possible"].sum())
    assert found.cant_check == {"discipline": 1}
    for need, n in found.cant_check.items():
        assert n == int((issues["needs"] == need).sum())
    # Every rule that is on is counted, nothing found included, in order.
    assert list(found.counts) == [f"AUD-{n:02d}" for n in range(1, 13)]
    # A lesson that matches has no issue row; one that doesn't has at least one.
    assert all(n > 0 for n in issues.groupby(["day", "half", "start", "initials"]).size())
    assert set(found.lessons.loc[~found.lessons["matched"].astype(bool), "initials"]) <= set(issues["initials"])


def test_each_filter_lists_as_many_rows_as_its_count():
    found = _mixed()
    whiches = [*found.counts, A.POSSIBLE_LABEL, A.CANT_LABEL] + [(A.CANT_LABEL, need) for need in found.cant_check]
    for which in whiches:
        args = which if isinstance(which, tuple) else (which,)
        assert len(A.rows_for(found, *args)) == A.count_for(found, *args), which
    assert A.count_for(found, "AUD-06") == 2 and A.count_for(found, A.CANT_LABEL) == 1


def test_match_words_use_real_plurals():
    assert A.match_words(3, 12) == "3 of 12 lessons match"
    assert A.match_words(0, 1) == "0 of 1 lesson matches"
    assert A.match_words(0, 0) == "0 of 0 lessons match"


def test_a_rule_turned_off_drops_its_issues_and_its_count():
    with catalog.using({"ski_aud_06": {"enabled": False}}):
        found = run([row(resort="DV")], [booking(resort="CY")])
    assert found.issues.empty and "AUD-06" not in found.counts and found.matched == 1
    on = run([row(resort="DV")], [booking(resort="CY")])
    assert rules(on) == ["ski_aud_06"] and on.counts["AUD-06"] == 1


def test_a_rule_turned_off_takes_the_cant_checks_only_it_needed():
    with catalog.using({"ski_aud_06": {"enabled": False}}):
        found = run([row()], [booking()], fields=ALL - {"resort"})
    assert found.cant_check == {} and found.matched == 1
    with catalog.using({"ski_aud_10": {"enabled": False}}):
        quiet = run([row(instructor="")], [booking()], needs=lambda r: "none")
    assert quiet.issues.empty


def test_severity_comes_from_the_catalog_when_the_audit_runs():
    assert one(run([row()], []), "ski_aud_02")["severity"] == "check"
    with catalog.using({"ski_aud_02": {"severity": "conflict"}}):
        assert one(run([row()], []), "ski_aud_02")["severity"] == "conflict"
    checks = ("ski_aud_01", "ski_aud_02", "ski_aud_03", "ski_aud_11", "ski_aud_12")  # AUD-01 and 02: Wave 22
    assert {r: A.rule_state(r)["severity"] for r in checks} == dict.fromkeys(checks, "check")
    assert {A.rule_state(r)["severity"] for r in A.RULES if r not in checks} == {"conflict"}


def test_a_label_is_the_catalogs_when_it_has_one(monkeypatch):
    assert [A.label(r) for r in A.RULES] == [f"AUD-{n:02d}" for n in range(1, 13)]
    real = catalog.rule
    fake = SimpleNamespace(label="AUD-1A", severity="check", settings={})
    monkeypatch.setattr(catalog, "rule", lambda rid: fake if rid == "ski_aud_01" else real(rid))
    assert A.label("ski_aud_01") == "AUD-1A"
    found = run([], [booking()])
    assert one(found, "ski_aud_01")["label"] == "AUD-1A" and found.counts["AUD-1A"] == 1
    assert one(found, "ski_aud_01")["severity"] == "check"  # the catalog's own, once it has the rule


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------
def _sheet_snap(rows, taken):
    return taken, pd.DataFrame([{S.TAKEN_AT: taken, **r} for r in rows], columns=[S.TAKEN_AT, *S.SHEET_COLUMNS,
                                                                                  "event_id"])


def _sf_snap(books, taken):
    return taken, pd.DataFrame([{S.TAKEN_AT: taken, **b} for b in books], columns=[S.TAKEN_AT, *S.BOOKING_COLUMNS])


def test_the_sheets_changes_each_kind():
    a, b, c, d = (row(pkey=f"s-010{n}", day=WED) for n in (1, 2, 3, 4))
    e = row(pkey="s-0105", day=WED)
    before = [a, b, c, d]
    after = [dict(a, instructor="Blake Mockley"), dict(b, fill="offered"), dict(d, below_grid="1"), e]
    found = A.changes([_sheet_snap(before, "2026-12-07T01:00"), _sheet_snap(after, "2026-12-07T07:00")], "sheet",
                      NOW)
    assert sorted(found["kind"]) == sorted(["instructor swapped", "fill changed", "row removed", "row removed",
                                            "row added"])
    assert set(found["kind"]) == set(A.SHEET_KINDS)
    whats = set(found["what"])
    assert "Instructor changed from Avery T. to Blake M." in whats
    assert "Fill changed from normal to offered." in whats
    assert {"Taken off the grid.", "Moved below the grid as cancelled.", "Added to the grid."} <= whats
    assert set(found["side"]) == {"sheet"}
    swap = found[found["kind"] == "instructor swapped"].iloc[0]
    assert (swap["before"], swap["after"]) == ("Avery T.", "Blake M.")


def test_the_sheets_instructor_put_on_and_taken_off():
    a, b = row(pkey="s-0111", day=WED, instructor=""), row(pkey="s-0112", day=WED)
    found = A.changes([_sheet_snap([a, b], "2026-12-07T01:00"),
                       _sheet_snap([dict(a, instructor="Blake Mockley"), dict(b, instructor="")],
                                   "2026-12-07T07:00")], "sheet", NOW)
    assert set(found["what"]) == {"Instructor put on: Blake M.", "No instructor now: Avery T. was taken off."}


def test_salesforces_changes_each_kind():
    keep, gone, wait, move, place, part, left = (booking(pkey=f"s-020{n}", day=WED) for n in range(1, 8))
    wait["status"] = "Waitlist"
    before = [keep, gone, wait, move, place, part, left]
    new = booking(pkey="s-0209", day=WED)
    after = [keep, dict(gone, status="Cancelled"), dict(wait, status="Waitlist Scheduled"), dict(move, start="10:30"),
             dict(place, resort="DV"), dict(part, section="Priority Booking"), new]
    found = A.changes([_sf_snap(before, "2026-12-07T01:00"), _sf_snap(after, "2026-12-07T07:00")], "salesforce", NOW)
    by_kind = found.groupby("kind")["what"].apply(list).to_dict()
    assert sorted(by_kind) == sorted(A.SALESFORCE_KINDS)
    assert by_kind["new booking"] == ["New booking in Salesforce: Registered."]
    assert sorted(by_kind["cancellation"]) == ["No longer in Salesforce's ski bookings.",
                                               "Status changed from Registered to Cancelled."]
    assert by_kind["status change"] == ["Status changed from Waitlist to Waitlist Scheduled."]
    assert by_kind["time change"] == ["Time changed from 9:00 AM to 10:30 AM on Wed Dec 9."]
    assert by_kind["resort change"] == ["Resort changed from the home mountain to Deer Valley."]
    assert by_kind["section change"] == ["Section changed from Single to Priority Booking."]
    assert set(found["side"]) == {"salesforce"}
    # The same snapshots, side named the way snapshots.load names it.
    assert len(A.changes([_sf_snap(before, "2026-12-07T01:00"), _sf_snap(after, "2026-12-07T07:00")],
                         "ski_bookings", NOW)) == len(found)


def test_a_booking_moved_to_another_day_is_a_time_change_on_its_own_key():
    moved = booking(pkey="s-0210", day=WED)
    found = A.changes([_sf_snap([moved], "2026-12-07T01:00"),
                       _sf_snap([dict(moved, date=THU, half="PM", start="13:00")], "2026-12-07T07:00")],
                      "salesforce", NOW)
    assert list(found["kind"]) == ["time change"]
    assert found.iloc[0]["what"] == "Time changed from Wed Dec 9, 9:00 AM to Thu Dec 10, 1:00 PM."


def test_a_copy_that_moves_on_a_day_adds_and_drops_nothing():
    """The posted sheet and Salesforce's copy of the next 14 days each take a day on and drop one: not a change."""
    old_day, both, new_day = row(pkey="s-0301", day=MON), row(pkey="s-0302", day=TUE), row(pkey="s-0303", day=WED)
    sheet = A.changes([_sheet_snap([old_day, both], "2026-12-07T01:00"),
                       _sheet_snap([both, new_day], "2026-12-08T01:00")], "sheet", NOW)
    assert sheet.empty
    a, b, c = booking(pkey="s-0311", day=MON), booking(pkey="s-0312", day=TUE), booking(pkey="s-0313", day=WED)
    sf = A.changes([_sf_snap([a, b], "2026-12-07T01:00"), _sf_snap([b, c], "2026-12-08T01:00")], "salesforce", NOW)
    assert sf.empty
    # A booking made after the earlier copy, on the new day, is new all the same.
    fresh = dict(c, created="2026-12-07T15:00")
    sf = A.changes([_sf_snap([a, b], "2026-12-07T01:00"), _sf_snap([b, fresh], "2026-12-08T01:00")], "salesforce",
                   NOW)
    assert list(sf["kind"]) == ["new booking"]


def test_a_change_carries_its_two_snapshot_times():
    lesson = row(pkey="s-0301", day=WED)
    found = A.changes([_sheet_snap([lesson], "2026-12-07T01:00"),
                       _sheet_snap([dict(lesson, instructor="Blake Mockley")], "2026-12-07T07:00")], "sheet",
                      datetime(2026, 12, 7, 9, 0))
    first = found.iloc[0]
    assert first["before_at"] == pd.Timestamp("2026-12-07 01:00") and first["after_at"] == pd.Timestamp(
        "2026-12-07 07:00")
    assert first["between"] == "Between 1:00 AM and 7:00 AM today"
    assert A.between("2026-12-07T01:00", "2026-12-07T07:00", "2026-12-08T09:00") == (
        "Between 1:00 AM and 7:00 AM yesterday")
    assert A.between("2026-12-07T01:00", "2026-12-07T07:00", "2026-12-10T09:00") == (
        "Between 1:00 AM and 7:00 AM on Mon Dec 7")
    assert A.between("2026-12-06T19:00", "2026-12-07T01:00", "2026-12-07T09:00") == (
        "Between yesterday 7:00 PM and today 1:00 AM")
    assert A.between("2026-12-06T19:00", "2026-12-07T01:00", "2026-12-09T09:00") == (
        "Between Sun Dec 6, 7:00 PM and Mon Dec 7, 1:00 AM")
    # An instant with a zone is read on Utah's clock.
    assert A.between("2026-12-07T08:00Z", "2026-12-07T14:00Z", "2026-12-07T09:00") == (
        "Between 1:00 AM and 7:00 AM today")


def test_a_change_more_than_7_days_out_says_no_one_was_alerted():
    near, far = row(pkey="s-0401", day=THU), row(pkey="s-0402", day="2026-12-15")  # 3 days and 8 days out
    found = A.changes([_sheet_snap([near, far], "2026-12-07T01:00"),
                       _sheet_snap([dict(near, fill="offered"), dict(far, fill="offered")], "2026-12-07T07:00")],
                      "sheet", NOW)
    tagged = dict(zip(found["day"], zip(found["unalerted"], found["note"])))
    assert tagged[date(2026, 12, 15)] == (True, "No one was alerted: more than 7 days out.")
    assert tagged[date(2026, 12, 10)] == (False, "")
    far_booking = booking(pkey="s-0403", day="2026-12-15")
    books = A.changes([_sf_snap([far_booking], "2026-12-07T01:00"),
                       _sf_snap([dict(far_booking, status="Cancelled")], "2026-12-07T07:00")], "salesforce", NOW)
    assert list(books["kind"]) == ["cancellation"] and list(books["unalerted"]) == [True]


def test_changes_are_newest_first_and_key_on_the_participant_never_the_event_id():
    lesson = row(pkey="s-0501", day=WED)
    snaps = [_sheet_snap([lesson], "2026-12-06T07:00"),
             _sheet_snap([dict(lesson, instructor="Blake Mockley", event_id="ski:other")], "2026-12-07T01:00"),
             _sheet_snap([dict(lesson, instructor="Casey Fakerson", event_id="ski:third")], "2026-12-07T07:00")]
    found = A.changes(snaps, "sheet", NOW)
    assert list(found["kind"]) == ["instructor swapped", "instructor swapped"]  # never removed and added
    assert list(found["after_at"]) == sorted(found["after_at"], reverse=True)
    assert found.iloc[0]["what"] == "Instructor changed from Blake M. to Casey F."


def test_changes_without_a_key_match_on_the_fallback_fields():
    lesson = row(pkey="", day=WED)
    found = A.changes([_sheet_snap([lesson], "2026-12-07T01:00"),
                       _sheet_snap([dict(lesson, instructor="")], "2026-12-07T07:00")], "sheet", NOW)
    assert list(found["what"]) == ["No instructor now: Avery T. was taken off."]
    assert A.changes([], "sheet", NOW).empty and list(A.changes([], "sheet", NOW).columns) == list(A.CHANGE_COLUMNS)
    with pytest.raises(ValueError):
        A.changes([], "outlook", NOW)


def _feed(times: list[str]) -> pd.DataFrame:
    """A row added at each snapshot after the first."""
    snaps, rows = [], [row(pkey="s-0600", day=WED)]
    for n, t in enumerate(times):
        if n:
            rows = [*rows, row(pkey=f"s-06{n:02d}", day=WED)]
        snaps.append(_sheet_snap(rows, t))
    return A.changes(snaps, "sheet", times[-1])


UTAH_CLOCK = (datetime(2026, 12, 10, 15, 0), ["2026-12-02T07:00", "2026-12-04T07:00", "2026-12-07T00:30",
                                              "2026-12-09T09:00", "2026-12-10T07:00", "2026-12-10T14:00"],
              {"Last refresh": 1, "24 hours": 2, "Since Monday": 4, "Custom": 2}, (date(2026, 12, 4),
                                                                                  date(2026, 12, 7)))
SAMPLE_CLOCK = (datetime(2026, 12, 7, 7, 0), ["2026-11-30T07:00", "2026-12-03T07:00", "2026-12-06T08:00",
                                              "2026-12-07T01:00", "2026-12-07T07:00"],
                {"Last refresh": 1, "24 hours": 3, "Since Monday": 2, "Custom": 1}, (date(2026, 12, 3),
                                                                                    date(2026, 12, 3)))


@pytest.mark.parametrize("now, times, expected, custom", [UTAH_CLOCK, SAMPLE_CLOCK], ids=["utah", "sample"])
def test_each_since_choice_on_both_clocks(now, times, expected, custom):
    found = _feed(times)
    assert len(found) == len(times) - 1
    last = A.latest([_sheet_snap([], t) for t in times])
    assert last == pd.Timestamp(times[-1])
    for choice, n in expected.items():
        picked = A.since(found, choice, now, last, custom=custom if choice == "Custom" else None)
        assert len(picked) == n, choice
    assert len(A.since(found, custom, now, last)) == expected["Custom"]  # a pair is Custom too
    assert len(A.since(found, "Last refresh", now, None)) == 1  # no time given: the newest change's
    with pytest.raises(ValueError):
        A.since(found, "Last week", now, last)


def test_last_refresh_goes_by_each_sides_own_newest_snapshot():
    lesson = row(pkey="s-0701", day=WED)
    sheet = A.changes([_sheet_snap([lesson], "2026-12-07T01:00"),
                       _sheet_snap([dict(lesson, fill="offered")], "2026-12-07T07:00")], "sheet", NOW)
    book = booking(pkey="s-0701", day=WED)
    sf = A.changes([_sf_snap([book], "2026-12-06T07:00"), _sf_snap([dict(book, start="10:00")], "2026-12-07T05:00"),
                    _sf_snap([dict(book, start="10:00")], "2026-12-07T07:30")], "salesforce", NOW)
    both = pd.concat([sheet, sf], ignore_index=True)
    by_side = {"sheet": "2026-12-07T07:00", "salesforce": "2026-12-07T07:30"}
    # Salesforce's newest read found nothing new; the sheet's found the fill.
    assert list(A.since(both, "Last refresh", NOW, by_side)["side"]) == ["sheet"]
    # With no times, each side's newest change.
    assert sorted(A.since(both, "Last refresh", NOW, None)["side"]) == ["salesforce", "sheet"]


def test_latest_is_the_newest_snapshots_time():
    snaps = [_sheet_snap([], "2026-12-07T07:00"), _sheet_snap([], "2026-12-07T01:00")]
    assert A.latest(snaps) == pd.Timestamp("2026-12-07 07:00") and A.latest([]) is None
    # A frame alone is read by its taken_at column.
    assert A.latest([_sheet_snap([row(day=WED)], "2026-12-07T05:00")[1]]) == pd.Timestamp("2026-12-07 05:00")


# ---------------------------------------------------------------------------
# The clocks, the summary and the command
# ---------------------------------------------------------------------------
def _snap(mode="sample", rows=(), books=()):
    sheet, bks = frames(list(rows), list(books))
    events = pd.DataFrame([{"event_id": r["event_id"], "staff": [] if not r["instructor"] else ["fake-staff"]}
                           for r in rows if r.get("kind") == "lesson"], columns=["event_id", "staff"])
    return SimpleNamespace(mode=mode, folder=Path("unused"), refreshed_at="2026-12-07T07:00-07:00",
                           ski_imported_at="", eq_imported_at="", ski_bookings_as_of="2026-12-07T07:00-07:00",
                           salesforce={"offerings": SimpleNamespace(as_of="2026-12-07T06:00-07:00")}, events=events,
                           staff=pd.DataFrame(columns=["staff_id", "name"]), ski_rows=sheet, ski_bookings=bks,
                           ski_bookings_fields=ALL)


def test_the_clock_is_the_datas_own_as_of_in_sample_mode_and_utahs_in_real_mode(monkeypatch):
    from roundup import data
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 17, 15, 0))
    sample = _snap()
    sample.ski_bookings_as_of = "2026-12-14T07:00-07:00"
    assert A.clock(sample) == datetime(2026, 12, 14, 7, 0)  # the newest source's as-of
    assert A.default_from(sample) == date(2026, 12, 14)
    real = _snap(mode="real")
    assert A.clock(real) == datetime(2026, 12, 17, 15, 0) and A.default_from(real) == date(2026, 12, 17)


def test_summary_is_counts_only():
    found = run([row(resort="DV")], [booking(resort="CY")])
    s = A.summary(found)
    assert set(s) == {"lessons", "match", "counts", "possible", "cant_check"}
    assert (s["lessons"], s["match"], s["counts"]["AUD-06"]) == (1, 0, 1)
    assert all(isinstance(v, int) for v in s["counts"].values())


@pytest.fixture
def fake_parts(monkeypatch):
    """Stand-ins for the modules built beside this one (skicover, skidays, snapshots)."""
    seen = {"must": [], "needs": []}
    cover = types.ModuleType("roundup.skicover")
    cover.inputs = lambda snap: "inputs" if len(snap.ski_rows) else None

    def must_problems(r, events, staff, ski):
        seen["must"].append((dict(r), ski))
        if r["instructor"] == "Blake Mockley":
            return [_problem("ski_aud_08", "Not checked off for this lesson.")]
        return []

    cover.must_problems = must_problems
    days = types.ModuleType("roundup.skidays")

    def needs_instructor(ev, away=None):
        seen["needs"].append(dict(ev))
        return "" if len(ev["staff"]) else "none"

    days.needs_instructor = needs_instructor
    snaps = types.ModuleType("roundup.snapshots")
    snaps.load = lambda source, folder: []
    for name, module in (("roundup.skicover", cover), ("roundup.skidays", days), ("roundup.snapshots", snaps)):
        monkeypatch.setitem(sys.modules, name, module)
    return seen


def _invented():
    rows = [row(pkey="s-0701", initials="Q.S.", instructor="Blake Mockley", discipline="bi-ski"),
            row(pkey="s-0702", initials="R.F.", instructor="", day=WED, discipline=""),
            row(pkey="s-0703", initials="T.W.", instructor="Casey Fakerson", day=THU, resort="DV",
                discipline="mono-ski")]
    books = [booking(pkey="s-0701", initials="Q.S.", discipline="bi-ski"),
             booking(pkey="s-0702", day=WED, initials="R.F."),
             booking(pkey="s-0703", initials="T.W.", day=THU, resort="CY", discipline="mono-ski"),
             booking(pkey="s-0704", initials="V.Y.", day=FRI, record_id="a0Zfake98765432101")]
    shifts, _ = edges()
    return [*rows, *shifts], books


def test_for_snapshot_passes_the_sheets_rows_and_their_events(fake_parts):
    rows, books = _invented()
    found = A.for_snapshot(_snap(rows=rows, books=books), FIRST, date(2026, 12, 20))
    assert {r["pkey"] for r, _ in fake_parts["must"]} == {"s-0701", "s-0702", "s-0703"}
    assert all(ski == "inputs" for _, ski in fake_parts["must"])
    assert {ev["event_id"] for ev in fake_parts["needs"]} == {r["event_id"] for r in rows if r["kind"] == "lesson"}
    assert (found.counts["AUD-08"], found.counts["AUD-10"]) == (1, 1)


def test_the_summary_command_prints_counts_only_never_a_name(monkeypatch, capsys, caplog, fake_parts):
    from roundup import data
    rows, books = _invented()
    monkeypatch.setattr(data, "load_snapshot", lambda *a, **k: _snap(rows=rows, books=books))
    caplog.set_level(logging.DEBUG)
    assert A.main(["summary"]) == 0
    out = capsys.readouterr()
    lines = out.out.splitlines()
    assert lines[0] == "Ski audit (sample data), Mon Dec 7 to Sun Dec 20, 2026"  # --from: the as-of day; 14 days
    assert lines[1] == "0 of 4 lessons match"
    assert "AUD-01: 1 lesson" in lines and "AUD-06: 1 lesson" in lines and "AUD-08: 1 lesson" in lines
    assert "AUD-10: 1 lesson" in lines and "AUD-12: 0 lessons" in lines and "Possible match: 0 lessons" in lines
    assert "Can't check yet, needs discipline: 1 lesson" in lines
    assert lines[-1] == "What changed: 0 changes on the ski sheet, 0 in Salesforce"
    said = out.out + out.err + caplog.text
    for word in ("Blake", "Mockley", "Casey", "Fakerson", "Avery", "Testwood", "Q.S.", "R.F.", "T.W.", "V.Y.",
                 "bi-ski", "mono-ski", "two-track", "s-07", "a0Zfake", "bk-", "Sheet 2026", "ski:fake"):
        assert word not in said, word


def test_the_summary_command_takes_from_and_days(monkeypatch, capsys, fake_parts):
    from roundup import data
    rows, books = _invented()
    monkeypatch.setattr(data, "load_snapshot", lambda *a, **k: _snap(rows=rows, books=books))
    assert A.main(["summary", "--from", "2026-12-09", "--days", "2"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Ski audit (sample data), Wed Dec 9 to Thu Dec 10, 2026"
    assert lines[1] == "0 of 2 lessons match"
    with pytest.raises(SystemExit):
        A.main(["summary", "--days", "0"])
    with pytest.raises(SystemExit):
        A.main(["summary", "--from", "Dec 9"])


def test_the_summary_command_starts_on_utahs_today_with_real_data(monkeypatch, capsys, fake_parts):
    from roundup import data
    rows, books = _invented()
    monkeypatch.setattr(data, "load_snapshot", lambda *a, **k: _snap(mode="real", rows=rows, books=books))
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 10, 15, 0))
    assert A.main(["summary", "--days", "1"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Ski audit (real data), Thu Dec 10 to Thu Dec 10, 2026" and lines[1] == "0 of 1 lesson matches"


def test_a_rule_turned_off_says_so_in_the_summary():
    with catalog.using({"ski_aud_04": {"enabled": False}}):
        found = run([row()], [booking()])
    lines = A.summary_lines(A.summary(found), FIRST, LAST)
    assert "AUD-04: turned off" in lines and "AUD-03: 0 lessons" in lines


def test_the_summary_never_prints_a_field_it_doesnt_know():
    """A can't-check from must(row) names its own field: one the summary doesn't know is 'another field'."""
    found = run([row()], [booking()], must=lambda r: [_problem("ski_aud_08", "Can't check.", cant=True,
                                                               needs="bi-ski")])
    lines = A.summary_lines(A.summary(found), FIRST, LAST)
    assert not any("bi-ski" in line for line in lines)
    assert "Can't check yet, another field: 1 lesson" in lines
    other = run([row()], [booking()], must=lambda r: [_problem("ski_other", "Something else.", label="SKI-X")])
    lines = A.summary_lines(A.summary(other), FIRST, LAST)
    assert "Other checks: 1 lesson" in lines and not any("SKI-X" in line for line in lines)


# ---------------------------------------------------------------------------
# The module itself
# ---------------------------------------------------------------------------
def test_the_module_never_says_real_time():
    text = Path(A.__file__).read_text(encoding="utf-8").casefold()
    assert "real time" not in text and "real-time" not in text


def _imported(nodes) -> set[str]:
    found = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mod = ".".join(x for x in ("roundup" if node.level else "", node.module or "") if x)
            found |= {mod} | {f"{mod}.{a.name}" for a in node.names}
    return found


def test_the_module_is_pure_and_imports_the_modules_built_beside_it_only_inside_functions():
    tree = ast.parse(Path(A.__file__).read_text(encoding="utf-8"))
    top, every = _imported(tree.body), _imported(ast.walk(tree))
    assert not any(n == "streamlit" or n.startswith("streamlit.") for n in every)
    for name in ("roundup.skicover", "roundup.skidays", "roundup.snapshots", "roundup.salesforce", "roundup.data",
                 "roundup.views"):
        assert not any(n == name or n.startswith(name + ".") for n in top), name
    # Importing it loads neither Streamlit nor Roundup's data.
    code = "import sys, roundup.skiaudit; print('streamlit' in sys.modules, 'roundup.data' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(A.__file__).parents[1],
                          check=True)
    assert done.stdout.split() == ["False", "False"]
