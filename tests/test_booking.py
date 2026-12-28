"""Group schedules (roundup/booking.py). Invented availability only."""
from __future__ import annotations

import re
from datetime import date, datetime

import pandas as pd
from streamlit.testing.v1 import AppTest

from roundup import booking, data, rules, ui
from roundup import config as C
from roundup.views import availability
from tests.test_pages import RUNNER, errors, run_page

GROUP_TAB = "Build a group schedule"

MON, TUE = date(2026, 12, 14), date(2026, 12, 15)


def _row(d: date, start: str, end: str, status: str = "Open", reasons: str = "") -> dict:
    return {"date": d, "day": f"{d:%a}", "block": f"{start}–{end}", "start": pd.Timestamp(f"{d} {start}"),
            "end": pd.Timestamp(f"{d} {end}"), "status": status, "staff_free": 4, "staff_needed": 2,
            "portal_spots": None, "reasons": reasons}


def _avail(table: dict[str, list[dict]]):
    return lambda code: pd.DataFrame(table.get(code, []))


def test_a_group_is_never_in_two_places_at_once():
    table = {"AR": [_row(MON, "09:00", "10:15")],
             "IC": [_row(MON, "09:00", "10:15"), _row(MON, "10:30", "11:45")]}
    placed, unplaced = booking.plan_group(_avail(table), [MON], [booking.Need("AR"), booking.Need("IC")], per_day=3)
    assert list(placed["code"]) == ["AR", "IC"]
    assert list(placed["block"]) == ["09:00–10:15", "10:30–11:45"]  # Archery had only 9:00, so it went first
    assert unplaced.empty


def test_the_day_limit_and_spreading_across_days():
    table = {"IC": [_row(d, t, e) for d in (MON, TUE) for t, e in (("09:00", "10:15"), ("10:30", "11:45"))]}
    placed, _ = booking.plan_group(_avail(table), [MON, TUE], [booking.Need("IC", 2)], per_day=1)
    assert sorted(placed["date"]) == [MON, TUE]


def test_what_cannot_be_placed_says_why():
    table = {"PS": [_row(MON, "09:00", "10:15", "Blocked", "Paddle Sports runs in Summer only.")]}
    placed, unplaced = booking.plan_group(_avail(table), [MON], [booking.Need("PS")], per_day=2)
    assert placed.empty
    assert unplaced.iloc[0]["reason"] == "Paddle Sports runs in Summer only."


def test_a_preset_leaves_out_what_does_not_run_on_its_dates():
    """One preset works all year: an activity that runs on none of the group's days is left out with one line
    saying when it runs, never failed ("Couldn't place …")."""
    needs = tuple(C.BOOKING_PRESETS["day-camp-week"]["needs"])
    codes = lambda kept: {code for code, _, _ in kept}  # noqa: E731
    kept, left = availability._in_season(needs, booking.group_days(MON, date(2026, 12, 18), True))
    assert codes(kept) == {"IC", "AR", "PB", "TB", "CY", "SS"}
    assert left == "Left out: Challenge Course runs in Spring, Summer and Fall only. Paddle Sports runs in Summer only."
    kept, left = availability._in_season(needs, booking.group_days(date(2027, 7, 12), date(2027, 7, 16), True))
    assert codes(kept) == {"IC", "AR", "PB", "TB", "CY", "CC", "PS"}
    assert left == "Left out: Snowshoeing runs in Winter only."
    # A week from fall into winter keeps what runs on any of its days.
    kept, left = availability._in_season(needs, booking.group_days(date(2026, 11, 23), date(2026, 11, 27), True))
    assert codes(kept) == {"IC", "AR", "PB", "TB", "CY", "SS", "CC"}
    assert left == "Left out: Paddle Sports runs in Summer only."
    assert availability._in_season(needs, []) == (needs, "")  # no day to judge by


def test_the_draft_board_writes_a_day_as_every_page_does():
    head = availability._day_head(date(2026, 12, 21))
    assert re.sub(r"<[^>]+>", "", head).replace("&nbsp;", " ") == "Mon Dec 21"


def test_bookings_default_preset_works_in_winter(monkeypatch, tmp_path):
    """The sample's dates are winter: the group schedule opens on Day camp week, which leaves out Challenge Course
    and Paddle Sports in plain words instead of failing them."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    at = run_page(monkeypatch, "availability", role="Program manager")
    at.session_state["booking_tab"] = GROUP_TAB  # Booking opens on Find a time
    at.run()
    assert errors(at) == []
    assert at.selectbox(key="gb_preset").value == "day-camp-week"
    assert not [w.value for w in at.warning if "Challenge Course" in w.value or "Paddle Sports" in w.value]
    left = "Left out: Challenge Course runs in Spring, Summer and Fall only. Paddle Sports runs in Summer only."
    assert [c.value for c in at.caption if left in c.value]  # after the days it's closed, if any
    assert not [m.value for m in [*at.markdown, *at.caption, *at.warning] if "(config)" in m.value]


def test_a_group_schedule_with_nothing_in_season_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "availability")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = "Program manager"
    at.session_state["booking_tab"] = GROUP_TAB
    at.session_state["gb_preset"] = "day-camp-week"  # picked already, so the table below stays as it is
    at.session_state["gb_needs"] = pd.DataFrame([{"Program": "Paddle Sports (PS)", "How many": 1, "When": "Any time"}])
    at.run()
    assert errors(at) == []
    assert [i.value for i in at.info] == ["Left out: Paddle Sports runs in Summer only. Add a program that runs on "
                                          "these dates, or pick other dates."]
    assert not at.warning


def test_part_of_day_and_request_only():
    table = {"CY": [_row(MON, "09:00", "10:15", "Request only", "Needs approval."), _row(MON, "12:45", "14:00")]}
    placed, _ = booking.plan_group(_avail(table), [MON], [booking.Need("CY", 1, "morning")], per_day=2)
    assert list(placed["status"]) == ["Request only"]
    placed, _ = booking.plan_group(_avail(table), [MON], [booking.Need("CY", 1, "any")], per_day=2)
    assert list(placed["block"]) == ["12:45–14:00"]  # an open block before a request-only one


def test_drafts_are_dotted_drafts_and_checked_against_the_calendars(sample_snapshot):
    placed = pd.DataFrame([{**_row(MON, "09:00", "10:15"), "code": "AR", "program": "Archery", "part": "any",
                            "note": ""}])[booking.PLACED_COLUMNS]
    drafts = booking.draft_events(placed, "Sample Group", "camp", 12)
    assert drafts.iloc[0]["status"] == "draft" and drafts.iloc[0]["title"] == "AR - Sample Group"
    problems = booking.check_draft(sample_snapshot.events, sample_snapshot.staff, sample_snapshot.resources, drafts)
    assert all(any(str(i).startswith(booking.DRAFT_ID) for i in ids) for ids in problems["event_ids"])


def test_presets_use_known_programs_and_dates_start_on_a_weekday():
    for key, preset in C.BOOKING_PRESETS.items():
        assert preset["booking_type"] in C.GROUP_BOOKING_TYPES, key
        assert all(code in C.PROGRAMS and part in C.DAY_PARTS for code, _, part in preset["needs"]), key
    first, last = booking.preset_dates(C.BOOKING_PRESETS["day-camp-week"], date(2026, 12, 10),
                                       date(2026, 11, 30), date(2027, 1, 4))
    assert (first, last) == (MON, date(2026, 12, 18))


# ---------------------------------------------------------------------------
# Closed is closed: red days, center closures and full-lodge days are never offered, and say why
# ---------------------------------------------------------------------------
XMAS = date(2026, 12, 25)


def test_a_red_day_is_skipped_with_its_reason(monkeypatch):
    monkeypatch.setattr(C, "RED_DAYS", {"12-25": "Christmas Day", "01-01": "New Year's Day"})
    first, last = date(2026, 12, 21), date(2027, 1, 3)
    days = booking.group_days(first, last, False)
    assert XMAS not in days and date(2027, 1, 1) not in days and len(days) == 12
    assert booking.group_days(first, last, True) == [d for d in days if d.weekday() < 5]
    assert XMAS in booking.group_days(first, last, False, closed={})  # told there are none
    closed = rules.closed_days(first, last)
    assert booking.closed_line(closed) == "Closed: Fri Dec 25 (Christmas Day) and Fri Jan 1 (New Year's Day)."
    assert booking.closed_line(closed, [XMAS]) == "Closed: Fri Dec 25 (Christmas Day)."
    assert booking.closed_line(closed, [first]) == "" and booking.closed_line({}) == ""


def test_a_full_lodge_day_closes_the_lodge_to_overnight_groups_only(monkeypatch):
    monkeypatch.setattr(C, "RED_DAYS", {})
    monkeypatch.setattr(C, "FULL_LODGE_DAYS", {"2027-02-13": "Retreat"})
    sat = date(2027, 2, 13)
    lodge = rules.closed_days(sat, sat, booking_type="overnight group")
    assert lodge == {sat: ("Lodge full", "Retreat")} and rules.closed_days(sat, sat, booking_type="day group") == {}
    assert booking.closed_line(lodge) == "Lodge full: Sat Feb 13 (Retreat)."
    assert booking.closed_line({**lodge, XMAS: ("Closed", "")}) == "Closed: Fri Dec 25. Lodge full: Sat Feb 13 (Retreat)."


def test_find_a_time_never_offers_a_holiday_on_the_sample(sample_snapshot):
    s = sample_snapshot
    found = rules.find_availability(s.events, s.staff, s.resources, date(2026, 12, 21), date(2027, 1, 3), "IC", 8,
                                    "I")
    shut = found[found["date"].isin([XMAS, date(2027, 1, 1)])]
    assert len(shut) and set(shut["status"]) == {"Blocked"}
    assert set(shut["reasons"]) == {"Closed: Christmas Day.", "Closed: New Year's Day."}
    assert (found.loc[~found["date"].isin([XMAS, date(2027, 1, 1)]), "status"] == "Open").any()


def _page(monkeypatch, tmp_path, role: str = "Program manager", **state) -> AppTest:
    """Booking on the sample at 7:00 AM on Mon Dec 21 (the sample's own dates)."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 21, 7, 0))
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "availability")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def _plain(text) -> str:
    return str(text).replace("\u00a0", " ").replace("\u2060", "")


def _cells(at: AppTest) -> dict[str, str]:
    """Find a time's grid: {button key: the cell's words}."""
    return {str(b.key): _plain(b.label).replace("\\", "") for b in at.button if str(b.key or "").startswith("bkc_")}


def _cell(at: AppTest, d: date, column: str) -> str:
    end = f"_{ui.wkey(d, column)}"
    return next(w for k, w in _cells(at).items() if k.endswith(end))


def test_booking_opens_on_find_a_time_and_names_the_closed_days(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path)
    assert errors(at) == []
    assert [t.label for t in at.tabs][:2] == ["Find a time", GROUP_TAB]
    assert at.selectbox(key="avail_prog").value == "IC"  # no programs picked: Indoor Climbing, as before
    said = [_plain(c.value) for c in at.caption]
    assert "Closed: Fri Dec 25 (Christmas Day) and Fri Jan 1 (New Year's Day)." in said
    # A grid: a cell per time block, each with its word; Christmas's say why.
    blocks = [b["label"] for b in rules.candidate_blocks("IC", "day group")]
    assert {_cell(at, XMAS, b) for b in blocks} == {"Closed: Christmas Day"}
    assert not [d for d in at.dataframe if "Qualified staff free" in getattr(d.value, "columns", [])]


def test_the_support_level_pickers_show_the_level_whole_and_say_what_it_means(monkeypatch, tmp_path):
    """A picked choice is drawn in a one-line box that can't wrap: "Level III · one-to-one support" was cut off in a
    narrow column (layout_check, 375 and 768 px). Each picker shows the level alone, and its help says what each
    level means, in Booking's own words (words.support)."""
    from roundup import words
    at = _page(monkeypatch, tmp_path)
    assert errors(at) == []
    for key in ("avail_support", "gb_support"):  # both forms are always drawn
        box = at.selectbox(key=key)
        # Wave 22: the level and a few words, no longer than "III · one-to-one", so Find a time is one row at 1366.
        assert box.options == ["I · independent", "II · some support", "III · one-to-one"]
        assert box.help == availability.SUPPORT_TIP
    for level in C.SUPPORT_LEVELS:
        name, means = words.support(level).split(" · ")
        assert f"{level}, {means}" in availability.SUPPORT_TIP


def test_find_a_time_starts_on_my_programs(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path, view_depts=["Adventure"])
    assert errors(at) == []
    prog = at.selectbox(key="avail_prog")
    assert prog.value == "MTB"  # Adventure's first program: Indoor Climbing isn't one of them
    assert prog.options[:3] == ["Any program", "All Adventure programs", "Mountain Biking"]  # never "(MTB)"
    at = _page(monkeypatch, tmp_path, view_depts=["Recreation"])
    assert at.selectbox(key="avail_prog").value == "IC"


def test_find_a_time_searches_any_program(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path, role="Group reservations", avail_prog="Any program",
               avail_dates=(date(2026, 12, 22), date(2026, 12, 25)))
    assert errors(at) == []
    out = [C.PROGRAMS[c]["name"] for c in C.PROGRAMS if rules.out_of_season(c, date(2026, 12, 22))]
    words = ", ".join(out[:-1]) + " and " + out[-1]
    said = " ".join(_plain(c.value) for c in at.caption)
    assert f"Left out: {words} run in another season." in said
    assert "Closed: Fri Dec 25 (Christmas Day)." in said
    # Each cell counts the programs open in it; a click lists each program with its staff free.
    assert _cell(at, XMAS, "morning") == "Closed: Christmas Day"
    key, word = next((k, w) for k, w in _cells(at).items() if re.fullmatch(r":material/event_available: \d+ programs open", w))
    assert int(word.split()[1]) > 3
    at.button(key=key).click().run()
    assert errors(at) == []
    lines = [_plain(re.sub(r"<[^>]+>", "", m.value)) for m in at.markdown if "rb-bk-why'" in m.value]
    named = {ln.split(" ")[0] for ln in lines if "staff free" in ln}
    assert len(named) > 3 and not [ln for ln in lines if any(ln.startswith(f"{n} ") for n in out)]


def test_the_group_builder_skips_a_closed_day_and_says_why(monkeypatch, tmp_path):
    needs = pd.DataFrame([{"Program": "Indoor Climbing (IC)", "How many": 1, "When": "Any time"}])
    at = _page(monkeypatch, tmp_path, booking_tab=GROUP_TAB, gb_preset="day-camp-week", gb_needs=needs,
               gb_dates=(date(2026, 12, 22), XMAS), gb_weekdays=True)
    assert errors(at) == []
    assert "Closed: Fri Dec 25 (Christmas Day)." in [_plain(c.value) for c in at.caption]
    heads = [_plain(re.sub(r"<[^>]+>", "", m.value)).replace("&nbsp;", " ") for m in at.markdown
             if "rb-dayhead" in m.value]
    assert heads and "Fri Dec 25" not in heads
    at = _page(monkeypatch, tmp_path, booking_tab=GROUP_TAB, gb_preset="day-camp-week", gb_needs=needs,
               gb_dates=(XMAS, XMAS))
    assert errors(at) == []
    assert [_plain(i.value) for i in at.info] == ["Closed: Fri Dec 25 (Christmas Day). Pick other dates."]

