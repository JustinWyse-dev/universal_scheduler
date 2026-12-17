"""Phase 3: the ski TV board, the season, and the volunteer and CE sheets (counts only). Invented data only."""
from __future__ import annotations

import re
from datetime import date, datetime

import pandas as pd

from roundup import config as C
from roundup import skiseason, tv
from roundup.sources import ski_extra
from roundup.views import tv as tv_view

from .conftest import SAT, ev, events, person, staff_df

DAY = date.fromisoformat(SAT)


def _ski(title, start, end, **kw):
    kw.setdefault("event_type", "individual lesson")
    return ev(title, start=f"{SAT} {start}", end=f"{SAT} {end}", source="ski_schedule", department="Ski & Snowboard",
              location=kw.pop("location", C.SKI_DEFAULT_LOCATION), **kw)


def _crew():
    return staff_df(person("ana", name="Ana Avalanche"), person("ben", name="Ben Bluebird"),
                    person("flo", name="Flo Flurry"), person("vic", name="Vic Volunteer", role="volunteer"))


def _day():
    return events(
        _ski("Ski lesson · A.B.", "09:00", "11:30", staff=["ana", "vic"],
             notes="Requested this instructor; uses a sit-ski", event_id="l1"),
        _ski("Snowboard lesson · C.D.", "09:00", "11:30", staff=[], notes="NOT STAFFED: needs an instructor",
             event_id="l2"),
        _ski("Ski lesson · Erin Example", "12:30", "15:00", staff=["ben"], event_id="l3"),
        _ski("Ski lesson · G.H.", "12:30", "15:00", staff=["ben"], notes="At Canyons", location="Offsite",
             event_id="l4"),
        _ski("Team Flyers", "12:30", "15:00", event_type="session", staff=["ana"], booked=8, event_id="t1"),
        _ski("Ski lesson · Z.Z.", "09:00", "11:30", staff=["ben"], status="cancelled", event_id="gone"),
        _ski("Ski & Snowboard shift", "08:30", "15:30", event_type="staff shift", staff=["ana"], event_id="s1"),
        ev("Flo Flurry · on call (flex)", start=f"{SAT} 00:00", end="2026-12-13 00:00", all_day=True,
           source="ski_schedule", event_type="on call", staff=["flo"], event_id="oc"),
        {**_ski("Ski lesson · J.K.", "09:00", "11:30", staff=["ana"], event_id="sun"),
         "start": "2026-12-13 09:00", "end": "2026-12-13 11:30"},
    )


# ---------------------------------------------------------------------------
# The board
# ---------------------------------------------------------------------------
def test_board_rows_needs_crew_and_places():
    b = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 08:30"))
    assert [r.event_id for r in b.rows] == ["l1", "l2", "l3", "l4", "t1"]  # in time order, cancelled left out
    assert b.total == 5 and b.done == 0
    l1, l2, l3, l4, t1 = b.rows
    assert (l1.lesson, l1.who, l1.instructors, l1.volunteers) == ("Ski lesson", "A.B.", ["Ana Avalanche"], 1)
    assert l2.needs and [r.event_id for r in b.needs] == ["l2"]
    assert l3.who == "E.E."  # a name that slipped into the sheet is cut to initials
    assert (l4.where, l4.offsite) == ("Canyons", True) and (l1.where, l1.offsite) == (C.SKI_DEFAULT_LOCATION, False)
    assert (t1.lesson, t1.who) == ("Team Flyers", "8 people")
    assert b.on_call == ["Flo Flurry"] and b.flex == []
    assert l1.state == "next" and l3.state == "later"  # 9:00 is within TV_NEXT_MINUTES of 8:30


def test_lessons_drop_off_once_over_and_the_next_day_is_named():
    b = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 13:00"))
    assert [r.event_id for r in b.rows] == ["l3", "l4", "t1"] and b.done == 2
    assert all(r.state == "now" for r in b.rows)
    late = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 16:00"))
    assert late.rows == [] and late.next_day == date(2026, 12, 13) and late.next_count == 1


def test_pages_and_states():
    rows = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 08:00")).rows
    assert [len(p) for p in tv.pages(rows, 2)] == [2, 2, 1]
    assert tv.pages([], 9) == [[]]
    t = pd.Timestamp
    assert tv.state_of(t(f"{SAT} 09:00"), t(f"{SAT} 10:00"), datetime.fromisoformat(f"{SAT} 06:00")) == "later"
    assert tv.state_of(t(f"{SAT} 09:00"), t(f"{SAT} 10:00"), datetime.fromisoformat(f"{SAT} 10:00")) == "done"


def test_initials():
    assert tv.initials("N.H.") == "N.H." and tv.initials("A.B. & C.D.") == "A.B. & C.D."
    assert tv.initials("Nora Hale") == "N.H." and tv.initials("Nora Hale & Sam Lee") == "N.H. & S.L."


def test_board_html_shows_only_what_the_wall_may_show():
    b = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 08:30"))
    page = tv_view.board_html(b, as_of="Sat Dec 12, 7:00 AM", per_page=3)
    text = re.sub(r"<script>.*?</script>", "", page, flags=re.S)
    for word in ("Ana Avalanche", "Ben Bluebird", "A.B.", "E.E.", "No instructor", "On call", "Flo Flurry",
                 "Offsite", "Canyons", "Starting soon", "Page 1 of 2"):
        assert word in text, word
    # Never notes, support needs, volunteers' names or a participant's name
    for word in ("sit-ski", "Requested", "Vic Volunteer", "Erin", "Example", "NOT STAFFED"):
        assert word not in text, word
    assert "<a " not in text and "<button" not in text and "onclick" not in text  # nothing to click
    assert 'data-reduce="0"' in page and 'data-reduce="1"' in tv_view.board_html(b, as_of="", reduce=True)
    assert "Sample data" in tv_view.board_html(b, as_of="", sample=True)


def test_board_html_says_when_the_day_is_done_or_stale():
    late = tv.build(_day(), _crew(), DAY, datetime.fromisoformat(f"{SAT} 16:00"))
    page = tv_view.board_html(late, as_of="", stale_minutes=200)
    assert "That's all of today's lessons." in page and "Sunday, December 13" in page
    assert "may be out of date" in page and "3 hours old" in page
    assert "8 days old" in tv_view.board_html(late, as_of="", stale_minutes=8 * 24 * 60)


def test_stale_only_with_real_data_past_the_limit():
    now = datetime.fromisoformat(f"{SAT} 12:00")
    assert tv.stale(f"{SAT}T07:00:00", now, "real") == 300
    assert tv.stale(f"{SAT}T11:30:00", now, "real") is None
    assert tv.stale(f"{SAT}T07:00:00", now, "sample") is None and tv.stale("", now, "real") is None


def test_demo_day_keeps_the_sample_board_busy():
    df = _day()
    assert tv.demo_day(df, DAY) == DAY
    assert tv.demo_day(df, date(2026, 12, 1)) == DAY  # before the sheet: its first lesson day
    assert tv.demo_day(df, date(2027, 1, 5)) == date(2026, 12, 13)  # after it: its last


# ---------------------------------------------------------------------------
# Shifts to pick up (the band along the bottom)
# ---------------------------------------------------------------------------
NEXT_MON = "2026-12-14"


def _week():
    return events(
        _ski("Snowboard lesson · C.D.", "13:00", "15:30", staff=[], notes="NOT STAFFED: needs an instructor",
             event_id="pm"),
        _ski("Ski lesson · A.B.", "09:00", "11:30", staff=[], notes="NOT STAFFED", event_id="early"),
        ev("AR - Rocky Ridge Rotary", start=f"{NEXT_MON} 10:00", end=f"{NEXT_MON} 12:00", staff=["ana"],
           booked=12, notes="Volunteers: 2 needed", event_id="grp"),
        ev("Therapeutic riding", start=f"{NEXT_MON} 13:00", end=f"{NEXT_MON} 14:00", event_type="session",
           department="Equestrian", staff=["ben"], notes="Interns/Volunteer: 1 more needed", event_id="eq"),
        ev("Barn chores", start=f"{NEXT_MON} 07:00", end=f"{NEXT_MON} 09:00", source="roundup", event_type="duty",
           program="Barn chores", department="Equestrian", notes="NOT STAFFED", event_id="duty-1"),
        ev("AR - Cancelled Club", start=f"{NEXT_MON} 09:00", end=f"{NEXT_MON} 10:00", status="cancelled",
           notes="NOT STAFFED", event_id="gone"),
        ev("AR - Far Away Group", start="2026-12-22 09:00", end="2026-12-22 10:00", notes="NOT STAFFED",
           event_id="far"),
        ev("All-staff meeting", start=f"{NEXT_MON} 08:00", end=f"{NEXT_MON} 09:00", event_type="meeting",
           notes="NOT STAFFED", event_id="mtg"),
        ev("AR - Fully Staffed Club", start=f"{NEXT_MON} 14:00", end=f"{NEXT_MON} 15:00", staff=["ana"],
           event_id="ok"),
    )


def test_shifts_to_pick_up_are_what_still_needs_someone_soonest_first():
    now = datetime.fromisoformat(f"{SAT} 10:00")
    shifts = tv.open_shifts(_week(), now)
    # Not one under way, cancelled, past the week ahead, a meeting, or one with everything it needs
    assert [s.event_id for s in shifts] == ["pm", "duty-1", "grp", "eq"]
    pm, duty, grp, eq = shifts
    assert (pm.what, pm.needs, pm.urgent) == ("Snowboard lesson", [("instructor", "Needs an instructor")], True)
    assert (duty.what, duty.needs, duty.urgent) == ("Barn chores", [("staff", "Needs staff")], True)
    assert (grp.what, grp.needs, grp.urgent) == ("Archery · group", [("volunteers", "2 volunteer spots")], False)
    assert eq.needs == [("volunteers", "1 volunteer spot")]
    # The red band already names the board's lessons with no instructor; a board for some programs keeps to them
    assert [s.event_id for s in tv.open_shifts(_week(), now, skip={"pm"})] == ["duty-1", "grp", "eq"]
    assert [s.event_id for s in tv.open_shifts(_week(), now, departments=["Equestrian"])] == ["duty-1", "eq"]
    assert [s.event_id for s in tv.open_shifts(_week(), now, days=1)] == ["pm"]
    assert tv.need_words("staff", 2) == "Needs 2 staff" and tv.need_words("instructor", 1) == "Needs an instructor"


def test_the_board_lists_shifts_to_pick_up_without_names():
    now = datetime.fromisoformat(f"{SAT} 10:00")
    board = tv.build(_day(), _crew(), DAY, now)
    page = tv_view.board_html(board, as_of="", now=now, shifts=tv.open_shifts(_week(), now))
    band = re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)
    for words in ("Shifts to pick up", "Today 1:00 PM", "Mon Dec 14 7:00 AM", "Barn chores", "Archery · group",
                  "Needs an instructor", "2 volunteer spots", "1 volunteer spot",
                  "Can you help? Pick it up on your Roundup Home page, or tell a program manager."):
        assert words in band, words
    # What it is and what it needs: never who it's for, a note, or a volunteer's name
    for words in ("Rocky Ridge", "Rotary", "C.D.", "NOT STAFFED", "Volunteers:", "Ana", "Ben"):
        assert words not in band, words
    assert "<a " not in band and "<button" not in band  # nothing to click on a wall
    assert "tv-shifts" not in tv_view.board_html(board, as_of="", now=now)  # nothing open: no band
    many = tv.open_shifts(_week(), now) * 2
    page = tv_view.board_html(board, as_of="", now=now, shifts=many)
    assert f"8 shifts in the next {C.TV_SHIFT_DAYS} days · {C.TV_SHIFTS_SHOWN} soonest shown" in page
    band = re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)
    assert band.count("<li>") == C.TV_SHIFTS_SHOWN
    assert "Offered on Home" not in band  # nothing offered in Roundup yet


def test_offered_shifts_say_so_never_to_whom_and_leave_the_band_once_taken():
    """What a program manager offers in Roundup (roundup/offers.py) shows on the wall as "Offered on Home";
    once someone picks it up it's filled, so the next reload (every C.TV_REFRESH_SECONDS) drops it."""
    from roundup import offers, planning
    from roundup.store import Store
    now = datetime.fromisoformat(f"{SAT} 10:00")
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    db.offer_shift("Program manager", "duty-1", "staff", ["flo"])
    db.offer_shift("Program manager", "grp", "volunteers", ["vic"])

    def wall():
        # What views/tv.py _live_board reads: the published plans and the offers still open.
        plans = planning.Plans.from_store(db).published_only()
        shifts = tv.open_shifts(planning.merge(_week(), plans, _crew()), now, offered=offers.open_event_ids(plans))
        page = tv_view.board_html(tv.build(_day(), _crew(), DAY, now), as_of="", now=now, shifts=shifts)
        return shifts, re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)

    shifts, band = wall()
    assert [(s.event_id, s.offered) for s in shifts] == [("pm", False), ("duty-1", True), ("grp", True),
                                                         ("eq", False)]
    assert band.count("<span class='tv-offered'>Offered on Home</span>") == 2
    for words in ("Flo", "Flurry", "Vic"):  # never who was asked
        assert words not in band, words
    # Flo picks up the barn chores on Home: filled, so they leave the band; Vic hasn't answered yet.
    assert db.take_offer("Staff member", "flo", int(db.rows("shift_offers", staff_id="flo").iloc[0]["id"])) == "ok"
    shifts, band = wall()
    assert [(s.event_id, s.offered) for s in shifts] == [("pm", False), ("grp", True), ("eq", False)]
    assert band.count("Offered on Home") == 1 and "Barn chores" not in band and "Flo" not in band
    # Vic says not now: still open to anyone walking past, but no longer offered in Roundup.
    db.pass_offer("Volunteer", "vic", int(db.rows("shift_offers", staff_id="vic").iloc[0]["id"]))
    shifts, band = wall()
    assert [(s.event_id, s.offered) for s in shifts] == [("pm", False), ("grp", False), ("eq", False)]
    assert "Offered on Home" not in band


# ---------------------------------------------------------------------------
# Volunteer and CE sheets: counts in, names out
# ---------------------------------------------------------------------------
def test_volunteer_sheet_with_counts():
    raw = pd.DataFrame({"Date": ["2026-12-12", "2026-12-12"], "Area": ["FOH", "back"], "Shift": ["pm", ""],
                        "Position": ["Lift assist", "Equipment tuning"], "Spots": ["3", "2"], "Filled": ["1", "2"],
                        "Volunteer": ["Erin Example", "Sam Sample"]})
    out = ski_extra.clean_volunteers(raw)
    assert list(out.columns) == ski_extra.VOLUNTEER_COLUMNS
    assert out.to_dict("records")[1] == {"date": DAY, "area": "front of house", "shift": "PM", "role": "Lift assist",
                                         "needed": 3, "filled": 1}
    assert out.iloc[0]["area"] == "back of house" and out.iloc[0]["shift"] == "Day"
    assert "Erin" not in out.to_csv()


def test_volunteer_sheet_with_one_name_per_row_is_counted():
    raw = pd.DataFrame({"date": ["2026-12-12"] * 3, "area": ["front of house"] * 3, "shift": ["AM"] * 3,
                        "role": ["Check-in desk"] * 3, "volunteer name": ["Erin Example", "", "Sam Sample"]})
    out = ski_extra.clean_volunteers(raw)
    assert out[["needed", "filled"]].values.tolist() == [[3, 2]]
    assert "Erin" not in out.to_csv() and "Sam" not in out.to_csv()


def test_ce_sheet_counts_sign_ups():
    raw = pd.DataFrame({"Date": ["2026-12-15"] * 3, "Start time": ["17:30"] * 3, "End time": ["19:30"] * 3,
                        "Training": ["Teaching Progressions"] * 3, "Max": ["10"] * 3,
                        "Name": ["Erin Example", "Sam Sample", ""]})
    out = ski_extra.clean_ce(raw)
    assert out.to_dict("records") == [{"date": date(2026, 12, 15), "start": "17:30", "end": "19:30",
                                       "title": "Teaching Progressions", "capacity": 10, "signed_up": 2}]
    assert "Erin" not in out.to_csv()


def test_missing_exports_load_as_none(tmp_path):
    assert ski_extra.load_volunteers(tmp_path) is None and ski_extra.load_ce(tmp_path) is None


# ---------------------------------------------------------------------------
# The season and the volunteer sums
# ---------------------------------------------------------------------------
def _vols():
    return pd.DataFrame([
        {"date": DAY, "area": "front of house", "shift": "PM", "role": "Lift assist", "needed": 3, "filled": 1},
        {"date": DAY, "area": "front of house", "shift": "AM", "role": "Lift assist", "needed": 2, "filled": 3},
        {"date": date(2026, 12, 14), "area": "back of house", "shift": "Day", "role": "Tuning", "needed": 2,
         "filled": 2},
    ])


def test_volunteer_sums():
    v = _vols()
    assert skiseason.totals(v, date(2026, 12, 7), DAY) == {"front of house": (3, 5), "back of house": (0, 0)}
    s = skiseason.short(v, date(2026, 12, 7), date(2026, 12, 20))
    assert s[["role", "shift", "short"]].values.tolist() == [["Lift assist", "PM", 2]]
    grid = skiseason.week_grid(v, [date(2026, 12, 7 + i) for i in range(7)], "front of house")
    assert [g[0] for g in grid] == ["Lift assist · AM", "Lift assist · PM"] and grid[1][1][DAY] == (1, 3)
    month = skiseason.by_month(v, "back of house")
    assert month[["needed", "filled", "short"]].values.tolist() == [[2, 2, 0]]


def test_season_weeks():
    sync = pd.DataFrame([
        {"date": DAY, "half": "AM", "on_sheet": True, "lessons": 3, "people": 3, "open": 1, "booked": 5,
         "spots_left": 2, "gap": 2},
        {"date": date(2027, 1, 5), "half": "PM", "on_sheet": False, "lessons": 0, "people": 0, "open": 0,
         "booked": 4, "spots_left": 1, "gap": None},
    ])
    ce = pd.DataFrame({"date": [date(2026, 12, 10)], "title": ["CE"]})
    weeks = skiseason.season_weeks(sync, _vols(), ce, (date(2026, 12, 1), date(2027, 1, 10)))
    assert weeks["week"].iloc[0] == date(2026, 11, 30) and len(weeks) == 6
    wk = weeks.set_index("week")
    assert wk.loc[date(2026, 12, 7), ["booked", "people", "open", "gap", "sheet_days", "ce"]].tolist() == [5, 3, 1, 2, 1, 1]
    assert wk.loc[date(2026, 12, 7), ["vol_needed", "vol_filled"]].tolist() == [5, 3]  # 3 filled counts as 2
    assert wk.loc[date(2027, 1, 4), ["booked", "people", "sheet_days"]].tolist() == [4, 0, 0]


def test_ce_split():
    ce = pd.DataFrame({"date": [date(2026, 12, 1), date(2026, 12, 20)], "start": ["", ""], "end": ["", ""],
                       "title": ["Held", "Coming"], "capacity": pd.array([10, 8], "Int64"),
                       "signed_up": pd.array([10, 8], "Int64")})
    coming, held = skiseason.ce_split(ce, DAY)
    assert list(coming["title"]) == ["Coming"] and int(coming["left"].iloc[0]) == 0
    assert list(held["title"]) == ["Held"]


# ---------------------------------------------------------------------------
# Live: a change made in Roundup is seen to land on the wall
# ---------------------------------------------------------------------------
def _live_parts():
    from dataclasses import replace
    from datetime import timedelta
    row = tv.Row("e1", pd.Timestamp(f"{SAT} 10:00"), pd.Timestamp(f"{SAT} 11:00"), "Ski lesson", "A.B.", [], 0,
                 "Mountain", False, True)
    shift = tv.Shift("e2", pd.Timestamp(f"{SAT} 15:00") + pd.Timedelta(days=1),
                     pd.Timestamp(f"{SAT} 16:00") + pd.Timedelta(days=1), "Cycling · group",
                     [("instructor", "Needs an instructor")])
    evs = pd.DataFrame({"event_id": ["e1", "e2"], "status": ["confirmed", "confirmed"],
                        "start": [row.start, shift.start]})
    return replace, timedelta, row, shift, evs


def test_the_wall_marks_what_changed_in_roundup_and_what_was_just_filled():
    replace, timedelta, row, shift, evs = _live_parts()
    now = datetime.fromisoformat(f"{SAT}T09:00")
    seen, changes = tv.track(None, tv.Board(DAY, [row], [row]), [shift], evs, now)
    assert not changes.rows and not changes.shifts and not changes.filled  # the first look marks nothing
    # Someone is assigned to the lesson, and the shift is picked up: it leaves the band.
    taught = replace(row, instructors=["Ana Avalanche"], needs=False)
    later = now + timedelta(seconds=15)
    seen, changes = tv.track(seen, tv.Board(DAY, [taught], []), [], evs, later)
    assert changes.rows == {"e1": later}
    assert [(what, start) for what, start, _ in changes.filled] == [("Cycling · group", shift.start)]
    html_out = tv_view.board_html(tv.Board(DAY, [taught], []), as_of="Mon 7:00 AM", sample=True, now=later,
                                  changes=changes, last_change="Last change in Roundup 9:00 AM", shifts=[])
    assert "Just updated" in html_out and "Just filled: Cycling · group, Tomorrow 3:00 PM" in html_out
    assert "Every shift is filled" in html_out and "Last change in Roundup 9:00 AM" in html_out
    assert "is-fresh" in html_out  # it flashes once, when it lands
    assert " as of " not in html_out  # the invented schedule's date would make a live wall look old
    assert "Schedule as of Mon 7:00 AM" in tv_view.board_html(tv.Board(DAY, [taught], []), as_of="Mon 7:00 AM",
                                                              source="Schedule", now=later)
    # A minute on it is still marked but no longer flashes; a few minutes on it is no longer news.
    seen, changes = tv.track(seen, tv.Board(DAY, [taught], []), [], evs, later + timedelta(minutes=1))
    assert changes.rows and "is-fresh" not in tv_view.board_html(
        tv.Board(DAY, [taught], []), as_of="x", sample=True, now=later + timedelta(minutes=1), changes=changes)
    seen, changes = tv.track(seen, tv.Board(DAY, [taught], []), [], evs, later + timedelta(minutes=4))
    assert not changes.rows and not changes.filled


def test_a_shift_that_was_cancelled_or_started_is_not_called_filled():
    replace, timedelta, row, shift, evs = _live_parts()
    now = datetime.fromisoformat(f"{SAT}T09:00")
    seen, _ = tv.track(None, tv.Board(DAY, [row], []), [shift], evs, now)
    cancelled = evs.assign(status=["confirmed", "cancelled"])
    _, changes = tv.track(seen, tv.Board(DAY, [row], []), [], cancelled, now + timedelta(seconds=15))
    assert not changes.filled
    # A shift whose people changed says so in the band.
    more = replace(shift, needs=[("instructor", "Needs an instructor"), ("volunteers", "1 volunteer spot")])
    _, changes = tv.track(seen, tv.Board(DAY, [row], []), [more], evs, now + timedelta(seconds=15))
    assert set(changes.shifts) == {"e2"} and not changes.filled


def test_the_wall_counts_volunteers_who_picked_up_a_spot_in_roundup_and_says_when_roundup_changed():
    assert tv._volunteers({"staff": ["vic", "ana"], "tags": ["vol-added:val"]}, {"vic", "val"}) == 2
    now = datetime.fromisoformat(f"{SAT}T18:00")
    assert tv_view.change_words(f"{SAT}T17:58:04", now) == "Last change in Roundup 5:58 PM"
    assert tv_view.change_words("2020-01-01T08:00:00", now) == "No changes in Roundup yet today"
    assert tv_view.change_words("", now) == "No changes in Roundup yet today"
