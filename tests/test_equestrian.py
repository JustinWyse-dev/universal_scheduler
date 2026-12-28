"""The Equestrian session sheet: reading the workbook, keeping only the schedule, the Outlook comparison, and the
page's Volunteer spots and Day sheet.

Every name, horse and group here is invented.
"""
import html
import json
import re
from datetime import datetime, time

import pandas as pd
import pytest

from roundup import calendars, data, eqsync
from roundup import config as C
from roundup.schema import normalize_events
from roundup.sources import equestrian as E

HEADER = ["Date", "Time", "Staff", "Participant", "Horse", "Vol. Need", "Vol. Time", "Volunteers assigned", "Notes"]
PRIVATE_WORDS = ["Avery", "Birch", "Ember", "Drift", "Dakota", "Flint", "Lark", "Moss", "Nova", "wheelchair", "anxious",
                 "seizure", "extra", "Blocked", "Wren"]


def _sheet(ws, rows):
    ws.append(HEADER)
    for r in rows:
        ws.append(list(r) + [None] * (9 - len(r)))


@pytest.fixture
def workbook(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    master = wb.active
    master.title = "MASTER Winter"
    _sheet(master, [("Tuesday",), (datetime(2027, 1, 5),), ("P", "9:00-9:50", "Rowan", "Template Rider", "Biscuit")])
    week = wb.create_sheet("(1) Jan 4- Jan 10")
    _sheet(week, [
        ("Tuesday", "MOD: Rowan"),
        (datetime(2027, 1, 5),),
        ("Schooling:",),
        (None, "Open", "Sage"),
        (None, "Close", "Rowan"),
        ("P", "2:30-3:20", "Rowan", "Avery Birch", "Biscuit", "Leader", "2:15-3:30", "Lark Moss 1234",
         "uses a wheelchair", "anxious around dogs"),
        (None, None, None, None, None, "SW", "2:15-3:30"),
        ("P", "4:00-4:50", "Sage *needs extra support", None, None, "Leader ", "3:45-5:00"),
        ("G", "5:00-6:20", "Rowan/Sage", "Ember Drift", "Comet", "Leader", "4:45-6:30", "Nova"),
        (None, None, None, "Dakota Flint", "Pepper", "Leader", "4:45-6:30"),
        (None, None, None, None, None, "SW Shadow"),
        ("EAL", "11:45-1:15", None, "Sample Rehab Partners 6 participants/6 caregivers", None, "EAL Assist:",
         "11:30-1:30"),
        ("GRP\nRiding", None, "Sage", "Demo Youth League", None, "3 Leaders, 3 SW\nEAL Assist", "9:45-11:45"),
        (None, "Rotation 1:"),
        (None, "10:00-10:45"),
        (None, "Rotation 2:"),
        (None, "10:45-11:30"),
        ("EAL", "1:30-2:15", "Sage", "Wren Talus", None, "0", None, None, "seizure plan on file"),
        ("P", "6:30-7:20", "Rowan", "Blocked for EALs"),
        ("Wednesday", "MOD:"),
        (datetime(2027, 1, 6),),
        ("P", "3:00-3:50", "Sage", "Avery Birch", "Biscuit", "TBD", "2:45-4:00"),
        ("Sunday",),
        (datetime(2027, 1, 10),),
        (None, "Horses:", None, None, "Biscuit"),
    ])
    again = wb.create_sheet("(2) copy")
    _sheet(again, [("Tuesday",), (datetime(2027, 1, 5),), ("P", "8:00-8:50", "Rowan", "Ember Drift", "Comet")])
    path = tmp_path / "Winter.xlsx"
    wb.save(path)
    return path


@pytest.fixture
def rows(workbook):
    return E.parse_workbook(workbook, mask=True)


def _one(rows, **match):
    hit = rows
    for col, value in match.items():
        hit = hit[hit[col] == value]
    assert len(hit) == 1, match
    return hit.iloc[0]


def test_no_rider_volunteer_or_note_text_is_kept(rows):
    text = rows.astype(str).to_csv(index=False)
    for word in PRIVATE_WORDS:
        assert word not in text, word


def test_template_tab_and_repeated_dates_are_skipped(rows):
    assert "Template" not in rows.astype(str).to_csv()
    assert not (rows["start"] == "08:00").any()  # 1/5 again on a later tab
    assert set(rows["date"]) == {"2027-01-05", "2027-01-06"}


def test_private_lesson(rows):
    r = _one(rows, date="2027-01-05", start="14:30")
    assert (r["end"], r["kind"], r["title"]) == ("15:20", "private", "Private lesson · A.B.")
    assert (r["instructors"], r["horses"], r["riders"]) == ("Rowan", "Biscuit", 1)
    assert r["volunteer_roles"] == "Leader; Sidewalker"
    assert (r["volunteers_filled"], r["volunteer_start"], r["volunteer_end"]) == (1, "14:15", "15:30")


def test_open_private_keeps_the_instructor_and_drops_the_note(rows):
    r = _one(rows, date="2027-01-05", start="16:00")
    assert (r["title"], r["instructors"], r["riders"], r["volunteers_filled"]) == ("Private lesson · open", "Sage", 0, 0)


def test_group_lesson_counts_riders_and_collects_horses(rows):
    r = _one(rows, date="2027-01-05", start="17:00")
    assert (r["kind"], r["title"], r["riders"]) == ("group lesson", "Group lesson · 2 riders", 2)
    assert (r["instructors"], r["horses"]) == ("Rowan; Sage", "Comet; Pepper")
    assert r["volunteer_roles"] == "Leader; Leader; Sidewalker shadow" and r["volunteers_filled"] == 1


def test_eal_group_keeps_the_organization_only(rows):
    r = _one(rows, date="2027-01-05", start="11:45")
    assert (r["end"], r["kind"], r["group_name"], r["title"]) == ("13:15", "eal", "Sample Rehab Partners",
                                                                 "EAL · Sample Rehab Partners")
    assert r["volunteer_roles"] == "EAL assist" and r["instructors"] == ""


def test_eal_for_one_person_is_initials(rows):
    r = _one(rows, date="2027-01-05", start="13:30")
    assert (r["title"], r["group_name"], r["volunteer_roles"]) == ("EAL · W.T.", "", "")


def test_group_takes_its_times_from_the_rotations(rows):
    r = _one(rows, kind="group")
    assert (r["start"], r["end"], r["title"], r["group_name"]) == ("10:00", "11:30", "Demo Youth League",
                                                                  "Demo Youth League")
    roles = r["volunteer_roles"].split("; ")
    assert roles.count("Leader") == 3 and roles.count("Sidewalker") == 3 and roles.count("EAL assist") == 1


def test_blocked_time_is_a_hold(rows):
    r = _one(rows, date="2027-01-05", start="18:30")
    assert (r["status"], r["title"]) == ("hold", "Private lesson time held")


def test_manager_on_duty_only_when_named(rows):
    mods = rows[rows["kind"] == "mod"]
    assert list(mods["date"]) == ["2027-01-05"] and list(mods["instructors"]) == ["Rowan"]


def test_tbd_volunteer_role(rows):
    assert _one(rows, date="2027-01-06")["volunteer_roles"] == "Volunteer"


@pytest.mark.parametrize("text,expected", [
    ("2:30-3:20", (time(14, 30), time(15, 20))), ("11:45-1:15", (time(11, 45), time(13, 15))),
    ("9:00 - 10:15", (time(9, 0), time(10, 15))), ("6:00-7:15", (time(18, 0), time(19, 15))),
    ("12:15-1:00", (time(12, 15), time(13, 0))), ("Open", None)])
def test_times_without_am_pm(text, expected):
    assert E.span(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("Rowan", ["Rowan"]), ("Rowan/Sage", ["Rowan", "Sage"]), ("Rowan\nSage", ["Rowan", "Sage"]),
    ("Sage *needs extra support", ["Sage"]), ("*sidewalker on the left/right", []), ("Sage?", ["Sage"]),
    ("Rowan (sub)", ["Rowan"]), ("TBD", [])])
def test_instructor_names(text, expected):
    assert E.instructor_names(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("Leader", ["Leader"]), ("SW", ["Sidewalker"]), ("L Shadow", ["Leader shadow"]),
    ("SW Shadow", ["Sidewalker shadow"]), ("Spotter", ["Spotter"]), (0.0, []),
    ("4 Leaders, 8 SW", ["Leader"] * 4 + ["Sidewalker"] * 8)])
def test_volunteer_roles(text, expected):
    assert E.roles_from(text) == expected


def test_events_from_rows(rows):
    ev = E.events_from_rows(rows)
    private = ev[ev["title"] == "Private lesson · A.B."].iloc[0]
    assert private["equipment"] == ["Biscuit"] and private["rooms"] == [E.ARENA]
    assert private["program_code"] == ""  # the sheet sets its own times: no time-block rules
    assert "Volunteers: 1 needed" in private["notes"] and "Leader, Sidewalker (1 of 2 filled)" in private["notes"]
    assert private["tags"] == ["private", "volunteers needed"]
    open_one = ev[ev["title"] == "Private lesson · open"].iloc[0]
    assert E.NO_RIDER_NOTE in open_one["notes"]
    mod = ev[ev["event_type"] == "MOD"].iloc[0]
    assert mod["all_day"] and mod["staff_roles"] == ["manager"]
    assert {e for e in ev["event_id"]} == {E.row_event_id(r) for r in rows.fillna("").astype(str).to_dict("records")}


def _outlook(title, start, end, staff=(), names=()):
    return {"event_id": f"o-{title}-{start}", "source": "outlook", "title": title, "calendar": "NAC Equestrian",
            "department": "Equestrian", "event_type": "meeting", "start": pd.Timestamp(start),
            "end": pd.Timestamp(end), "all_day": False, "staff": list(staff), "staff_names": list(names),
            "web_link": "https://outlook.example.org/x", "rooms": [], "vehicles": [], "equipment": [], "tags": [],
            "notes": ""}


def _combined(rows, *outlook):
    raw = pd.concat([E.events_from_rows(rows), pd.DataFrame(list(outlook))], ignore_index=True)
    return raw


def test_first_names_become_the_person_on_the_equestrian_calendar(rows):
    raw = _combined(rows, _outlook("Barn Team Huddle", "2027-01-04 09:00", "2027-01-04 10:00",
                                   ["rowan-talus", "sage-birch", "sage-cedar"],
                                   ["Rowan Talus", "Sage Birch", "Sage Cedar"]))
    linked = eqsync.link_instructors(raw)
    sheet = linked[linked["source"] == E.SOURCE]
    staff = {s for ids in sheet["staff"] for s in ids}
    assert "rowan-talus" in staff and "rowan" not in staff
    assert "sage" in staff  # two people called Sage: left as written


def test_outlook_comparison(rows):
    raw = _combined(
        rows,
        _outlook("Sample Rehab Partners", "2027-01-05 12:15", "2027-01-05 13:15"),      # same group, other time
        _outlook("Demo Youth League", "2027-01-05 10:00", "2027-01-05 11:30"),          # the same
        _outlook("Sample Scout Troop visit", "2027-01-06 10:00", "2027-01-06 11:00"),   # only in Outlook
        _outlook("EQ Team Meeting", "2027-01-06 11:00", "2027-01-06 12:00"),            # not a lesson
    )
    events = normalize_events(raw)
    merged, sync = eqsync.merge(events, ("2027-01-01", "2027-01-31"))
    status = dict(zip(sync["outlook_title"].where(sync["outlook_title"] != "", sync["sheet_title"]), sync["status"]))
    assert status == {"Sample Rehab Partners": "times differ", "Demo Youth League": "same",
                      "Sample Scout Troop visit": "only in Outlook"}
    # A group on both shows once: the sheet's line, with Outlook's link and time.
    from_outlook = merged[merged["source"] == "outlook"]
    assert not from_outlook["title"].isin(["Sample Rehab Partners", "Demo Youth League"]).any()
    eal = merged[merged["title"] == "EAL · Sample Rehab Partners"].iloc[0]
    assert eal["web_link"] and "Outlook has: 12:15 PM–1:15 PM" in eal["notes"]
    assert calendars.home_calendar(eal.to_dict()) == "equestrian"
    assert (merged["title"] == "EQ Team Meeting").sum() == 1


def test_sheet_groups_outside_the_outlook_window_are_not_missing(rows):
    _, sync = eqsync.merge(normalize_events(E.events_from_rows(rows)), ("2026-12-01", "2027-01-04"))
    assert sync.empty
    _, sync = eqsync.merge(normalize_events(E.events_from_rows(rows)), ("2026-12-01", "2027-01-31"))
    assert set(sync["status"]) == {"only on the sheet"} and len(sync) == 2


def test_school_groups_on_the_sheet_stay_on_equestrian():
    ev = {"source": E.SOURCE, "event_type": "day group", "title": "EAL · Demo School District",
          "group_name": "Demo School District", "department": "Equestrian", "calendar": E.CALENDAR_LABEL}
    assert calendars.home_calendar(ev) == "equestrian"


def test_sample_sheet(sample_snapshot):
    snap = sample_snapshot
    sheet = snap.events[snap.events["source"] == E.SOURCE]
    assert len(sheet) and set(sheet["cal"]) <= {"equestrian", "staff"}
    horses = snap.resources[snap.resources["resource_type"] == "horse"]
    assert len(horses) and not horses["resource_id"].str.startswith("HORSE-").any()
    assert set(snap.eq_sync["status"]) == {"times differ", "only on the sheet", "only in Outlook"}
    rows = snap.eq_rows[snap.eq_rows["kind"] != "mod"]
    assert (rows["title"] == "Private lesson · open").any()


def test_import_writes_only_the_cleaned_rows(workbook, tmp_path, monkeypatch):
    from roundup import import_schedule

    raw = tmp_path / "raw"
    # The real guard asks git whether data/raw/ is ignored; a temp folder is outside the repo.
    monkeypatch.setattr(import_schedule, "ensure_ignored", lambda folder: None)
    import_schedule.main(["equestrian", str(workbook), "--raw-dir", str(raw)])
    assert [p.name for p in raw.iterdir()] == [C.EQUESTRIAN_SCHEDULE_FILE]
    text = (raw / C.EQUESTRIAN_SCHEDULE_FILE).read_text(encoding="utf-8")
    for word in PRIVATE_WORDS:
        assert word not in text, word
    assert list(pd.read_csv(raw / C.EQUESTRIAN_SCHEDULE_FILE).columns) == E.SNAPSHOT_COLUMNS


# ---------------------------------------------------------------------------
# The Equestrian page: Volunteer spots names the week it shows, and the Day sheet never cuts a volunteer line
# ---------------------------------------------------------------------------
NOW = datetime(2026, 12, 15, 9, 0)  # Tue Dec 15, 2026: inside the sample's copy; its session sheet ends Sun Dec 20


@pytest.fixture
def equestrian_page(monkeypatch, tmp_path):
    """Opens the Equestrian program page on the invented sample data, with data/raw/ an empty folder and one fixed
    "now", so nothing depends on the real date."""
    from .test_pages import run_page

    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    return lambda **query: run_page(monkeypatch, "programs", "Leadership", {"cal": "equestrian", **query})


def _h2s(at) -> list[str]:
    return [html.unescape(re.sub(r"<[^>]+>", "", h)).strip()
            for m in at.markdown for h in re.findall(r"<h2[^>]*>(.*?)</h2>", m.value, re.S)]


def test_volunteer_spots_name_the_week_shown(equestrian_page):
    at = equestrian_page(tab="volunteer-spots", day="2026-12-15")
    assert not at.exception
    assert at.session_state["prog_tab_equestrian"] == "Volunteer spots"
    assert "Week of Mon Dec 14" in _h2s(at)
    # Next week: the heading says which week, the tab stays open, and a week past the sheet says it isn't out yet.
    at.button(key="prog_next").click().run()
    assert not at.exception
    assert at.session_state["prog_tab_equestrian"] == "Volunteer spots"
    assert "Week of Mon Dec 21" in _h2s(at) and "Week of Mon Dec 14" not in _h2s(at)
    assert "No sheet yet for this week." in [i.value for i in at.info]
    assert not any("asks for no volunteers" in i.value for i in at.info)


def test_the_day_sheet_is_a_board_that_never_cuts_a_volunteer_line(equestrian_page):
    """A table cut its volunteer line off at its side at 1366 px ("1 of 1 filled · Le"), its last columns in a
    sideways scroll nobody could see. The board's words wrap in their cells (a phone shows each lesson as a card),
    and each lesson opens its details."""
    at = equestrian_page(day="2026-12-08")  # the day the sheet and Outlook have the EAL group at other times
    assert not at.exception
    assert not [df for df in at.dataframe if {"Lesson", "Instructor", "Volunteers"} <= set(df.value.columns)]
    [board] = [m.value for m in at.markdown if 'aria-label="Day sheet, Tuesday, December 8"' in m.value]
    heads = re.findall(r"<th scope='col'>([^<]*)</th>", board)
    assert heads == ["Time", "Lesson", "Instructor", "Horses", "Volunteers", "GoMeddo"]
    assert "class='rb-board-wrap rb-daysheet'" in board  # its times may wrap after their dash
    # A lesson's notes are under its name (a column of them was mostly dashes, and took the others' room).
    assert re.search(r"<small>[^<]*Outlook: \d", board)
    lessons = re.findall(r"<th scope='row' class='rb-name'>", board)
    assert lessons and board.count('<button type="button" class="rb-cell rb-cal-equestrian') == len(lessons)
    # The whole line, roles and all, in its own cell: it wraps, never cut. Its seats are the coverage board's
    # (team_home.seats_html, the one seats look): a square a seat, "2 of 3 volunteers", read as spots filled.
    cells = re.findall(r'<td data-label="Volunteers">(.*?)</td>', board, flags=re.S)
    seats = [c for c in cells if "rb-seats-row" in c]
    assert seats, cells
    assert all(re.search(r'aria-label="\d+ of \d+ volunteer spots? filled"', c) for c in seats)
    assert all(re.search(r"class='rb-seats-n' aria-hidden='true'>\d+ of \d+ volunteers?</span>", c) for c in seats)
    assert any(re.search(r"<span class='rb-seats-roles'>\w", c) for c in seats)


def test_todays_lessons_needing_volunteers_show_their_whole_day(monkeypatch, tmp_path):
    """"Lessons that still need volunteers" starts with today's, whose day reads "Tue 12/8 · today" in a line of its
    own that wraps between words (a table's 80 px column cut it to "Tue 12/8 · t"). Each lesson is a row: it opens
    its details, counts its seats the coverage board's way and has its way to fill it in place."""
    from .test_pages import run_page

    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 7, 0))  # before that day's lessons
    at = run_page(monkeypatch, "programs", "Program manager",
                  {"cal": "equestrian", "day": "2026-12-08", "tab": "volunteer-spots"})
    assert not at.exception
    assert not [df for df in at.dataframe if list(df.value.columns)[:3] == ["Day", "Lesson", "Volunteer time"]]
    whens = [html.unescape(re.sub(r"<[^>]+>", "", m.value)).replace("\u00a0", " ")
             for m in at.markdown if m.value.startswith("<p class='rb-eqneed-when'>") and re.search(r"\d/\d", m.value)]
    # (Volunteer spots' rows name their day, "Tue 12/8"; the Day sheet's own rows under it, only a time)
    assert whens and whens[0].startswith("Tue 12/8 · today")
    seats = [m.value for m in at.markdown if "rb-seats-row" in m.value]
    assert seats and all("volunteer spot" in s for s in seats)
    # A program manager asks the volunteer team; the volunteer team offers it (views/offer.py's pop-ups)
    labels = [b.label for b in at.button if str(b.key or "").startswith("eq_need_vol_")]
    assert labels and set(labels) <= {"Ask the volunteer team", "See where it stands"}


def test_a_lessons_volunteer_state_counts_only_an_offer_someone_may_still_take(monkeypatch):
    """"Offered to volunteers" only while someone asked may still take it: an offer partly taken with nobody left
    to ask is over, so the lesson offers its button again."""
    from types import SimpleNamespace

    from roundup import offers, signoffs
    from roundup.views import programs

    ctx = SimpleNamespace(plans=None)
    monkeypatch.setattr(signoffs, "rows", lambda plans: pd.DataFrame())
    for state, said in [("open", "Offered to volunteers"), ("part", ""), ("taken", ""), ("withdrawn", "")]:
        monkeypatch.setattr(offers, "batches", lambda plans, s=state: [
            {"event_id": "eq-1", "kind": "volunteers", "state": s}])
        assert programs._vol_state(ctx, "eq-1") == said, state
    assert programs._vol_state(ctx, "eq-2") == ""


@pytest.mark.parametrize("role,verb", [("Program manager", "Ask the volunteer team"), ("Volunteer team", "Offer it")])
def test_a_lesson_short_of_volunteers_asks_the_team_or_offers_it_in_place(monkeypatch, tmp_path, role, verb):
    """Volunteer spots: a program manager's lesson short of volunteers gets Ask the volunteer team, the volunteer
    team's Offer it; either opens the volunteer pop-up (views/needs._volunteer_body, offer.py's form) over the page."""
    from roundup.views import programs

    from .test_pages import run_page

    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 7, 0))
    at = run_page(monkeypatch, "programs", role, {"cal": "equestrian", "day": "2026-12-08", "tab": "volunteer-spots"})
    assert not at.exception
    asks = [b for b in at.button if str(b.key or "").startswith("eq_need_vol_") and b.label == verb]
    assert asks, [b.label for b in at.button if str(b.key or "").startswith("eq_need_vol_")]
    asks[0].click().run()
    assert not at.exception
    need = at.session_state[programs.EQ_OFFER_KEY]
    assert need["kind"] == "volunteers" and need["count"] >= 1
    # The pop-up opens on that lesson (its heading names it and its day)
    said = html.unescape(" ".join(m.value for m in at.markdown)).replace("\u00a0", " ").replace("\u2060", "")
    assert re.search(r"<h3[^>]*>[^<]*· Tue Dec 8, ", said), said[-400:]


# ---------------------------------------------------------------------------
# Spots picked up in Roundup count on the Day sheet and in Volunteer spots, as Open needs counts them
# ---------------------------------------------------------------------------
def test_a_spot_picked_up_in_roundup_fills_one_and_a_volunteer_who_cant_make_it_opens_one():
    from roundup import planning
    from roundup.views import programs

    added, declined = f"{planning.VOL_ADDED_TAG}:wren-vale", f"{planning.DECLINED_VOL_TAG}:rue-aster"
    assert programs._eq_filled({"tags": ["private"]}, 1, 2) == 1  # the sheet's count
    assert programs._eq_filled({"tags": ["private", added]}, 1, 2) == 2
    assert programs._eq_filled({"tags": [declined]}, 1, 2) == 0
    assert programs._eq_filled(pd.Series({"tags": [added], "staff": []}), 0, 1) == 1  # an event row reads the same
    # Never below none or above the lesson's spots.
    assert programs._eq_filled({"tags": [added, f"{planning.VOL_ADDED_TAG}:lark-moss"]}, 2, 2) == 2
    assert programs._eq_filled({"tags": [declined, f"{planning.DECLINED_VOL_TAG}:sage-fern"]}, 1, 2) == 0
    # A sheet row with no event keeps the sheet's count.
    assert programs._eq_filled(None, 1, 2) == 1


def test_a_spot_picked_up_in_roundup_shows_on_the_day_sheet_and_in_volunteer_spots(monkeypatch, tmp_path):
    from roundup import store

    from .test_pages import run_page
    from .test_todo import _store

    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 9, 0))  # before that day's lessons
    at = run_page(monkeypatch, "programs", "Program manager", {"cal": "equestrian", "day": "2026-12-08"})
    assert not at.exception

    def day_sheet() -> dict[str, str]:
        """{event id: its Volunteers line} from the Day sheet board (each lesson is a button that opens it)."""
        [board] = [m.value for m in at.markdown if 'aria-label="Day sheet, Tuesday, December 8"' in m.value]
        out = {}
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", board, flags=re.S):
            opens = re.search(r'data-rb-open="([^"]*)"', row)
            line = re.search(r"class='rb-seats-n' aria-hidden='true'>([^<]*)</span>", row)
            if opens and line:
                [eid] = json.loads(html.unescape(opens.group(1)))["ids"]
                out[eid] = html.unescape(line.group(1)).replace("\u00a0", " ")
        return out

    def filled(text: str) -> tuple[int, int]:  # "1 of 2 volunteers" (its seats) -> (1, 2)
        m = re.match(r"(\d+) of (\d+) volunteers?", text)
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    def still_open() -> int:
        found = [re.search(r"<b>(\d+)</b> still open", m.value) for m in at.markdown]
        return int(next(f for f in found if f).group(1))

    before, open_before = day_sheet(), still_open()
    # A lesson that day with a volunteer spot still open, found from the invented sample (never a fixed id).
    snap = data.load_snapshot("sample")
    day = snap.events[(snap.events["source"] == E.SOURCE) & (snap.events["event_type"] != "MOD")
                      & (snap.events["start"].dt.date == datetime(2026, 12, 8).date())]
    lesson = next(k for k, v in before.items() if k in set(day["event_id"]) and filled(v)[0] < filled(v)[1])
    volunteer = snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"].iloc[0]
    db = _store(at)
    db.offer_shift("Volunteer team", lesson, "volunteers", [volunteer])  # only the team sends a spot out
    offers = db.rows("shift_offers")
    offer = int(offers[(offers["staff_id"] == volunteer) & (offers["event_id"] == lesson)].iloc[-1]["id"])
    assert db.take_offer("Volunteer", volunteer, offer) == store.TAKE_OK
    at.run()
    assert not at.exception
    have, spots = filled(before[lesson])
    assert filled(day_sheet()[lesson]) == (have + 1, spots)
    assert still_open() == open_before - 1


# ---------------------------------------------------------------------------
# A lesson with no rider yet is a check, never a conflict mark; the seats are the coverage board's look
# ---------------------------------------------------------------------------
def test_no_rider_yet_is_a_check_never_a_conflict_mark():
    from roundup.views import programs

    assert programs.NO_RIDER == "ⓘ No rider yet"
    assert "⚠" not in programs.NO_RIDER


def test_the_seats_are_the_coverage_boards_one_look():
    from roundup.views import programs, team_home

    drawn = programs.seats_html(2, 3)
    board = team_home.seats_html(2, 3)
    # The same squares and the same spoken words; only "volunteers" is added after the count
    assert drawn.replace(" volunteers</span>", "</span>") == board
    assert 'aria-label="2 of 3 volunteer spots filled"' in drawn and ">2 of 3 volunteers</span>" in drawn
    assert ">1 of 1 volunteer</span>" in programs.seats_html(1, 1)  # a real plural
    assert "rb-seats-roles" in programs.seats_cell(1, 2, "Leader, Sidewalker")


def test_the_day_sheet_says_no_rider_yet_as_a_check(equestrian_page):
    at = equestrian_page(day="2026-12-09")  # the sample's open private lesson that asks for volunteers
    assert not at.exception
    [board] = [m.value for m in at.markdown if 'aria-label="Day sheet, Wednesday, December 9"' in m.value]
    assert "ⓘ No rider yet" in html.unescape(board).replace("\u00a0", " ")
    assert "⚠" not in html.unescape(board)
