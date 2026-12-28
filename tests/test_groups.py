"""Planning depth (invented data only): banners, the Big Picture plan, plan vs reserved, lodge turnovers,
Equestrian against GoMeddo, and instructor levels."""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from roundup import catalog, eqsync, groupsplan, planning, rules
from roundup.sources import bigpicture, outlook
from tests.conftest import MON, WED, ev, events
from tests.test_parsers import row


# ---------------------------------------------------------------------------
# Banners: week-long all-day entries are containers, not events
# ---------------------------------------------------------------------------
def test_a_week_long_all_day_entry_on_the_intern_calendar_is_a_banner():
    b = outlook.parse_row(row("Winter Internship Week 2", start="2026-12-14T00:00:00", end="2026-12-21T00:00:00",
                              cal="internschedule", all_day="True"))
    assert b["event_type"] == "banner"
    short = outlook.parse_row(row("Intern social", start="2026-12-14T00:00:00", end="2026-12-15T00:00:00",
                                  cal="internschedule", all_day="True"))
    assert short["event_type"] != "banner"
    elsewhere = outlook.parse_row(row("Winter Internship Week 2", start="2026-12-14T00:00:00",
                                      end="2026-12-21T00:00:00", cal="adventureschedule", all_day="True"))
    assert elsewhere["event_type"] != "banner"


# ---------------------------------------------------------------------------
# Big Picture workbook
# ---------------------------------------------------------------------------
def test_clean_group_keeps_the_organization_only():
    assert bigpicture.clean_group("Sample Troop 435-555-0100") == "Sample Troop"
    assert bigpicture.clean_group("Demo Club pat@example.org") == "Demo Club"
    assert bigpicture.clean_group("Sample Retreat (24) 5 rooms") == "Sample Retreat"
    assert bigpicture.clean_group("Demo Camp - contact Pat Doe") == "Demo Camp"
    assert len(bigpicture.clean_group("A" * 90)) == 60


def test_big_picture_table_layout():
    rows = [["Big Picture 2027"], ["Group", "Arrive", "Depart", "People", "Rooms"],
            ["Sample Retreat 435-555-0100", datetime(2027, 1, 4), datetime(2027, 1, 7), 12, 5],
            ["Demo Day Group", datetime(2027, 1, 9), None, "20 ppl", None],
            [None, None, None, None, None]]
    at, cols = bigpicture._find_table(rows)
    df = bigpicture.finish(bigpicture._from_table(rows, at, cols, "Groups"))
    assert list(df["group"]) == ["Sample Retreat", "Demo Day Group"]
    first = df.iloc[0]
    assert (first["first_day"], first["last_day"], first["people"], first["lodge_rooms"], first["kind"]) == \
        ("2027-01-04", "2027-01-07", "12", "5", "overnight")
    assert df.iloc[1]["kind"] == "day" and df.iloc[1]["people"] == "20"
    assert set(df.columns) == set(bigpicture.COLUMNS)


def test_big_picture_grid_layout_joins_runs_of_days():
    days = [datetime(2027, 1, d) for d in range(4, 11)]
    rows = [["Lane", *days],
            ["Lodge", "Sample Retreat (12) 4 rooms", "Sample Retreat", "Sample Retreat", None, None, None, None],
            ["Hub", None, None, None, None, "Demo Club 9 ppl", None, "Demo Club"]]
    df = bigpicture.finish(bigpicture._from_grid(rows, "Grid"))
    retreat = df[df["group"] == "Sample Retreat"].iloc[0]
    assert (retreat["first_day"], retreat["last_day"], retreat["people"], retreat["lodge_rooms"]) == \
        ("2027-01-04", "2027-01-06", "12", "4")
    club = df[df["group"] == "Demo Club"]
    assert len(club) == 2  # not side by side: two visits


def test_big_picture_workbook_round_trip(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Groups"
    ws.append(["Organization", "Start", "End", "Participants", "Lodge rooms"])
    ws.append(["Sample Retreat", datetime(2027, 2, 1), datetime(2027, 2, 3), 10, 3])
    path = tmp_path / "plan.xlsx"
    wb.save(path)
    df = bigpicture.parse_workbook(path)
    assert len(df) == 1 and df.iloc[0]["group"] == "Sample Retreat" and df.iloc[0]["lodge_rooms"] == "3"


# ---------------------------------------------------------------------------
# Plan vs reserved, and lodge turnovers
# ---------------------------------------------------------------------------
def _plan(*rows) -> pd.DataFrame:
    return pd.DataFrame([dict(zip(bigpicture.COLUMNS, r)) for r in rows], columns=bigpicture.COLUMNS)


def _stay(room: int, first: str, last: str, title: str = "Program") -> dict:
    return ev(f"Lodge Room {room} – {title}", event_type="lodge stay", rooms=[f"Lodge Room {room}"],
              start=f"{first} 16:00", end=f"{last} 11:00", department="Lodge")


def test_same_group_matches_spellings():
    assert groupsplan.same_group("Sample Veterans Retreat", "GF - Veterans Retreat")
    assert not groupsplan.same_group("Sample Veterans Retreat", "Demo Youth League")


def test_by_group_booked_estimate_and_not_yet():
    plan = _plan((WED, WED, "Sample Scout Troop", "day", "8", "", "Day", 2),
                 (WED, WED, "Demo Adult Program", "day", "16", "", "Day", 3),
                 ("2026-12-11", "2026-12-11", "Sample Family Camp", "day", "10", "", "Day", 4))
    evs = events(ev("IC - Sample Scout Troop", group_name="Sample Scout Troop"),
                 ev("Demo Adult Program", event_type="day group", status="estimate", booked=12,
                    group_name="Demo Adult Program", source="group_estimates"))
    out = groupsplan.by_group(plan, evs).set_index("group")
    assert out.loc["Sample Scout Troop", "status"] == groupsplan.BOOKED
    assert out.loc["Demo Adult Program", "status"] == groupsplan.ESTIMATE
    assert out.loc["Demo Adult Program", "people_note"] == "Plan says 16, Salesforce's estimate 12"
    assert out.loc["Sample Family Camp", "status"] == groupsplan.NOT_YET
    assert out.loc["Sample Family Camp", "event_ids"] == []


def test_by_night_compares_rooms_as_totals():
    plan = _plan((MON, WED, "Sample Retreat", "overnight", "10", "3", "Groups", 2))
    evs = events(_stay(101, MON, WED), _stay(102, MON, WED), _stay(103, MON, WED, "Non-Program"))
    nights = groupsplan.by_night(plan, evs, date(2026, 12, 7), date(2026, 12, 9)).set_index("night")
    first = nights.loc[date(2026, 12, 7)]
    assert (first["planned_rooms"], first["reserved_rooms"], first["status"]) == (3, 2, groupsplan.MORE_PLANNED)
    assert date(2026, 12, 9) not in nights.index  # the plan's last day is check-out, not a night


def test_turnovers_count_out_in_and_same_day():
    evs = events(*[_stay(n, MON, WED) for n in range(101, 106)], _stay(101, WED, "2026-12-11"))
    with catalog.using({"lodge_turnover": {"settings": {"rooms": 4}}}):  # as set on Conflicts > Rules
        turns = groupsplan.turnovers(evs, date(2026, 12, 9), date(2026, 12, 9)).iloc[0]
    assert (turns["out"], turns["in"], turns["same_day"]) == (5, 1, 1)
    assert turns["over"] and turns["capacity"] == 4


def test_turnovers_read_the_rules_own_limit():
    """The Lodge board and the Big Picture count against the lodge_turnover rule's own number (rules.turnover_limit):
    25 rooms by default, so 5 rooms out is no problem, and a day the board flags is a day the rule flags."""
    evs = events(*[_stay(n, MON, WED) for n in range(101, 106)])
    turns = groupsplan.turnovers(evs, date(2026, 12, 9), date(2026, 12, 9)).iloc[0]
    assert turns["capacity"] == rules.turnover_limit()[0] == 25 and not turns["over"]
    assert rules.check_lodge_turnover(evs) == []
    with catalog.using({"lodge_turnover": {"settings": {"rooms": 4}}}):
        assert groupsplan.turnovers(evs, date(2026, 12, 9), date(2026, 12, 9)).iloc[0]["over"]
        assert [h.date for h in rules.check_lodge_turnover(evs)] == [date(2026, 12, 9)]


# ---------------------------------------------------------------------------
# Equestrian: the session sheet against GoMeddo
# ---------------------------------------------------------------------------
def _sheet(*rows) -> pd.DataFrame:
    base = {"kind": "private", "group_name": "", "instructors": "Ash", "horses": "Comet", "riders": "1",
            "volunteer_roles": "", "volunteers_filled": "", "volunteer_start": "", "volunteer_end": "",
            "status": "", "sheet": "Week 1", "row": 1}
    return pd.DataFrame([{**base, **r} for r in rows])


def _gm(title, start, end, status="Ready", instructor="Ash") -> dict:
    return {"Id": f"a0R{abs(hash((title, start))) % 10**15:015d}", "B25__Title__c": title,
            "B25__StartLocal__c": start, "B25__EndLocal__c": end,
            "B25__Resource__r": {"Name": "Track 1", "B25__Resource_Type__r": {"Name": "Track"}},
            "B25__Status__r": {"Name": status}, "Instructor__r": {"Name": instructor} if instructor else None}


def test_sheet_against_gomeddo():
    sheet = _sheet({"date": WED, "start": "15:00", "end": "15:50", "title": "Private lesson · A.B."},
                   {"date": WED, "start": "16:00", "end": "16:50", "title": "Private lesson · C.D.", "row": 2},
                   {"date": WED, "start": "17:00", "end": "17:50", "title": "Private lesson · E.F.", "row": 3})
    recs = [_gm("Private lesson · A.B.", f"{WED}T15:00:00", f"{WED}T15:50:00"),
            _gm("Private lesson · C.D.", f"{WED}T16:00:00", f"{WED}T17:05:00", "Partly ready", "Birch"),
            _gm("Open lesson slot", f"{WED}T18:00:00", f"{WED}T18:50:00", "Open", None),
            _gm("Later lesson", "2026-12-30T15:00:00", "2026-12-30T15:50:00")]  # not a sheet day: left out
    out = eqsync.compare_gomeddo(sheet, eqsync.gomeddo_lessons(recs))
    by = {r["sheet_title"] or r["gomeddo_title"]: r for r in out.to_dict("records")}
    assert by["Private lesson · A.B."]["status"] == "same" and by["Private lesson · A.B."]["readiness"] == "Ready"
    assert by["Private lesson · C.D."]["status"] == "times differ"
    assert by["Private lesson · C.D."]["check"] == "GoMeddo says Birch"
    assert by["Private lesson · E.F."]["status"] == "only on the sheet"
    assert by["Open lesson slot"]["status"] == "only in GoMeddo"
    assert "Later lesson" not in by


def test_readiness_is_said_in_words_with_an_icon():
    for name, (icon, _color, meaning) in eqsync.READINESS.items():
        assert eqsync.readiness_label(name) == f"{icon} {name}" and meaning
    # Each one told apart by its mark and its word (Wave 22: "Partly ready" and "Needs work" both need people, "!");
    # ◐ is a hold's alone, never GoMeddo's.
    assert len({(icon, name) for name, (icon, *_) in eqsync.READINESS.items()}) == len(eqsync.READINESS)
    assert "◐" not in {icon for icon, *_ in eqsync.READINESS.values()}
    assert eqsync.readiness_label("Partly ready") == "! Partly ready"
    assert eqsync.readiness_label("") == ""


# ---------------------------------------------------------------------------
# Instructor levels
# ---------------------------------------------------------------------------
def test_levels_use_the_latest_one_set():
    lv = pd.DataFrame([{"id": 1, "staff_id": "ann", "level": "Level 1"},
                       {"id": 3, "staff_id": "ann", "level": "Level 2"},
                       {"id": 2, "staff_id": "bo", "level": "Lead"}])
    assert planning.levels(planning.Plans(staff_levels=lv)) == {"ann": "Level 2", "bo": "Lead"}
    assert planning.levels(planning.Plans()) == {}
