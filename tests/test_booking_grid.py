"""Booking's Find a time as a grid (roundup/views/availability.py): a word in every cell, its reason on a click, and
a time found to copy for Salesforce or print for the group. Invented data only (the sample)."""
from __future__ import annotations

import re
from datetime import date, datetime

import pandas as pd
from streamlit.testing.v1 import AppTest

from roundup import access, data, rules
from roundup import config as C
from roundup import ui
from roundup.views import availability as A
from tests.test_pages import RUNNER, errors

MON, TUE, WED = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)
XMAS = date(2026, 12, 25)
GROUP_TAB = A.GROUP_TAB


def _row(d: date = TUE, *, status: str = "Open", free: int = 3, needed: int = 2, spots=None, reasons: str = "",
         code: str = "AR", started: bool = False) -> dict:
    return {"date": d, "day": f"{d:%a}", "block": "9:00–10:15 AM", "start": pd.Timestamp(f"{d} 09:00"),
            "end": pd.Timestamp(f"{d} 10:15"), "status": status, "staff_free": free, "staff_needed": needed,
            "portal_spots": spots, "reasons": reasons, "code": code, "started": started}


# An open cell's button label: its icon (icons.py's "available", in Streamlit's own words), then "Open" (Wave 22).
OPEN = A.mark_md(A.OPEN_MARK) + "Open"


def _plain(text) -> str:
    return str(text).replace("\u00a0", " ").replace("\u2060", "").replace("\\", "")


# ---------------------------------------------------------------------------
# a. A word in every cell, from the row's numbers and the rules' own functions
# ---------------------------------------------------------------------------
def test_cell_words_says_each_kind_of_cell():
    none = {}
    assert A.cell_words(_row(XMAS), size=8) == ("", "Closed: Christmas Day", "Closed: Christmas Day.")
    assert A.cell_words(_row(XMAS, status="Blocked", reasons="Closed: Christmas Day."), size=8,
                        closed={XMAS: ("Closed", "Christmas Day")})[1] == "Closed: Christmas Day"
    assert A.cell_words(_row(code="PS"), size=8, closed=none)[1] == "Out of season"
    assert A.cell_words(_row(spots=4, status="Blocked"), size=12, closed=none)[1] == "Full"
    assert A.cell_words(_row(free=1, needed=2, status="Blocked"), size=8, closed=none)[1] == "Needs staff"
    assert A.cell_words(_row(status="Blocked"), size=8, closed=none, blocked="Room in use")[1] == "Room in use"
    assert A.cell_words(_row(status="Blocked"), size=8, closed=none)[1] == "Not open"
    assert A.cell_words(_row(status="Request only", reasons="Needs approval."), size=8, closed=none) == \
        (A.ASK_MARK, "By request", "Needs approval.")
    # Wave 22: an icon (icons.py's "available" and "waiting") beside the word, never ✓ or ?, which mean Ready and
    # Staffing unknown on every card.
    assert A.cell_words(_row(free=3), size=8, closed=none) == (A.OPEN_MARK, "Open · 3 staff free", "")
    assert A.cell_words(_row(free=3, spots=6), size=6, closed=none)[1] == "Open · 3 staff free · 6 spots"
    assert A.cell_words(_row(started=True), size=8, closed=none)[1] == "Already started"
    # Never the conflict marks, never orange's word: a cell is open, by request, grey or not open.
    words = [A.cell_words(_row(**kw), size=8, closed=none) for kw in
             ({"status": "Blocked"}, {"free": 0}, {"spots": 0, "status": "Blocked"}, {})]
    assert not any(m in w for mark, word, _ in words for w in (mark, word) for m in ("✕", "⚠"))
    assert A.tone("", "Closed: Christmas Day") == A.tone("", "Out of season") == A.SHUT
    assert A.tone("", "Needs staff") == A.NOT_OPEN and A.tone(A.OPEN_MARK, "Open") == A.OPEN and A.tone(A.ASK_MARK, "x") == A.ASK


def test_several_programs_count_the_programs_open_and_list_each():
    rows = pd.DataFrame([_row(code="AR", free=3), _row(code="IC", free=5), _row(code="CY", status="Blocked")])
    cols = [("morning", "Morning"), ("afternoon", "Afternoon")]
    cells = A.grid_cells(rows, cols, many=True, size=8, closed={})
    cell = cells[(TUE, "morning")]
    assert (cell["mark"], cell["word"]) == (A.OPEN_MARK, "2 programs open")
    lines = cell["reason"].split("\n")
    assert lines[0].startswith("Archery 9:00–10:15 AM: Open · 3 staff free")
    assert any(ln.startswith("Cycling") and "Not open · 3 staff free" in ln for ln in lines)


def test_grid_html_draws_the_same_words_with_no_clicks():
    rows = pd.DataFrame([_row(MON), _row(XMAS)])
    out = A.grid_html(rows, key="Open times for groups", size=8)
    assert "<button" not in out and "rb-bk-open-times-for-groups" in out
    text = _plain(out)
    assert "Mon Dec 14" in text and "event_available</span>Open · 3 staff free" in text and "Closed: Christmas Day" in text
    assert A.grid_html(pd.DataFrame(), key="x") == ""
    # Sales draws Booking's words for a block the rules keep closed (rule_words: "Block full"), never "Not open".
    shut = pd.DataFrame([_row(MON, status="Blocked")])
    assert "Not open" in _plain(A.grid_html(shut, key="Open times for groups", size=8))
    full = _plain(A.grid_html(shut, key="Open times for groups", size=8, blocked={(MON, "9:00–10:15 AM"): "Block full"}))
    assert "Block full" in full and "Not open" not in full
    # A narrow column breaks a block's heading after its dash, never inside "AM" (the layout check at 768 px).
    assert "<th scope='col'>9:00–<wbr>10:15\u00a0AM</th>" in out
    assert A._head("10:30–11:45 AM") == "10:30–<wbr>11:45\u00a0AM"


# ---------------------------------------------------------------------------
# c. The staffing line
# ---------------------------------------------------------------------------
def test_the_staffing_line_never_counts_below_zero(sample_snapshot):
    assert A.staff_line(6, 2) == "6 working · 4 in use · 2 free"
    assert A.staff_line(1, 3) == "3 working · 0 in use · 3 free"  # someone free for it could work then
    assert A.staff_line(0, -1) == "0 working · 0 in use · 0 free"
    s = sample_snapshot
    at_work = A.working(s.events, s.staff, None, MON, WED, "AR", "day group")
    assert set(at_work) == {MON, TUE, WED} and all(n >= 0 for n in at_work.values())
    assert max(at_work.values()) > 0  # Archery's people have bookings on the sample's weekdays
    # In use is the working less the free, never fewer than the pool on another booking during the block (counted
    # from the calendars), so the three numbers always add up.
    assert A.staff_line(6, 2, 3) == "6 working · 4 in use · 2 free"
    assert A.staff_line(4, 2, 3) == "5 working · 3 in use · 2 free"  # never fewer working than in use and free
    busy = A.in_use(s.events, s.staff, None, MON, WED, "AR", "day group")
    assert set(busy) == {(d, b) for d in (MON, TUE, WED) for b in _blocks()}
    assert all(n >= 0 for n in busy.values()) and max(busy.values()) > 0
    # One "working" a day: at least the most in use and free together in any of its blocks.
    rows = pd.DataFrame([_row(MON, free=3), {**_row(MON, free=5), "block": "10:30–11:45 AM"}])
    day = A.day_working({"day": {MON: 2}, "block": {(MON, "9:00–10:15 AM"): 4, (MON, "10:30–11:45 AM"): 1}}, rows)
    assert day["day"][MON] == 7
    assert A._staffing(day, MON, "10:30–11:45 AM", 5) == "7 working · 2 in use · 5 free"
    assert A._staffing({}, MON, "x", 2) == "2 working · 0 in use · 2 free"


# ---------------------------------------------------------------------------
# The page itself (AppTest on the sample)
# ---------------------------------------------------------------------------
def _page(monkeypatch, tmp_path, role: str = "Group reservations", now=datetime(2026, 12, 14, 7, 0),
          **state) -> AppTest:
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: now)
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "availability")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    for k, v in {"avail_prog": "AR", "avail_dates": (MON, WED), "avail_size": 12, "avail_support": "II",
                 "avail_type": "day group", **state}.items():
        at.session_state[k] = v
    return at.run()


def _blocks(code: str = "AR") -> list[str]:
    return [b["label"] for b in rules.candidate_blocks(code, "day group")]


def _cell(at: AppTest, d: date, block: str):
    end = f"_{ui.wkey(d, block)}"
    found = [b for b in at.button if str(b.key or "").startswith("bkc_") and str(b.key).endswith(end)]
    assert len(found) == 1, (d, block)
    return found[0]


def _grid_words(at: AppTest, days, code: str = "AR") -> dict[date, list[str]]:
    return {d: [_plain(_cell(at, d, b).label) for b in _blocks(code)] for d in days}


def _store(at: AppTest):
    return at.session_state["_rb_store_sample"]


def test_three_days_of_one_program_are_three_rows_with_a_word_in_every_cell(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path)
    assert errors(at) == []
    shown = _grid_words(at, (MON, TUE, WED))
    cells = [b for b in at.button if str(b.key or "").startswith("bkc_")]
    assert len(cells) == 3 * len(_blocks())  # a row per day, a cell per block, nothing else
    assert all(w.strip() for row in shown.values() for w in row)
    assert any(w.startswith(OPEN + " · ") and w.endswith(" staff free") for w in shown[MON])
    # The Ranch's archery room is closed on the sample's Wednesday: every block says so, in grey.
    assert set(shown[WED]) == {"Room closed"}
    assert all("_shut_" in str(_cell(at, WED, b).key) for b in _blocks())
    assert not [w for row in shown.values() for w in row if "✕" in w or "⚠" in w]
    assert not [t for t in at.dataframe if "Qualified staff free" in getattr(t.value, "columns", [])]  # a grid


def test_a_click_shows_the_reason_and_the_staffing_under_the_grid(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path)
    block = next(b for b in _blocks() if _plain(_cell(at, MON, b).label).startswith(OPEN))
    _cell(at, MON, block).click().run()
    assert errors(at) == []
    said = " ".join(re.sub(r"<[^>]+>", "", _plain(m.value)) for m in at.markdown)
    assert f"Mon Dec 14 · {block}" in said
    assert "Staff: " in said and " working · " in said and " in use · " in said
    assert not [d for d in at.get("dialog")]  # never a pop-up
    _cell(at, WED, _blocks()[0]).click().run()  # a closed cell: its reason, and no Use this time
    said = " ".join(_plain(m.value) for m in at.markdown)
    assert "Mon Dec 14 · " not in said and "Wed Dec 16" in said
    assert not [b for b in at.button if str(b.key or "").startswith("bk_use_")]


def test_a_one_day_range_puts_the_staffing_under_each_block(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path, avail_dates=(MON, MON))
    assert errors(at) == []
    lines = [_plain(m.value) for m in at.markdown if "rb-bk-sub" in m.value and " working · " in m.value]
    assert lines and all(" in use · " in ln and ln.rstrip("</div>").endswith(" free") for ln in lines)
    nums = [[int(n) for n in re.findall(r"(\d+) (?:working|in use|free)", ln)] for ln in lines]
    assert len({w for w, _, _ in nums}) == 1  # one "working" for the day, in every block
    assert any(busy > 0 for _, busy, _ in nums)  # people on other bookings then are counted, not taken as 0
    assert all(w == busy + free for w, busy, free in nums)  # the three numbers add up


def test_a_closed_day_cell_says_why(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path, now=datetime(2026, 12, 21, 7, 0), avail_prog="IC",
               avail_dates=(date(2026, 12, 24), date(2026, 12, 26)), avail_size=8, avail_support="I")
    assert errors(at) == []
    assert set(_grid_words(at, (XMAS,), "IC")[XMAS]) == {"Closed: Christmas Day"}
    _cell(at, XMAS, _blocks("IC")[0]).click().run()
    assert errors(at) == []
    head = [_plain(m.value) for m in at.markdown if "rb-bk-why-head" in m.value]
    assert head and "Closed: Christmas Day" in head[0]
    # Its reason says it once: never "Closed: Christmas Day." again under the same words.
    assert not [m for m in at.markdown if "rb-bk-why'" in m.value and "Christmas Day" in m.value]


def test_a_picked_cell_stays_picked_after_a_visit_to_the_other_tab(monkeypatch, tmp_path):
    """Booking works out only its open tab; coming back to Find a time keeps the cell picked and its reason open
    (in place of the old table's Show filter, test_perf's test_booking_keeps_what_find_a_time_shows_...)."""
    at = _page(monkeypatch, tmp_path)
    block = next(b for b in _blocks() if _plain(_cell(at, MON, b).label).startswith(OPEN))
    _cell(at, MON, block).click().run()
    for tab in (GROUP_TAB, "Find a time"):
        at.session_state["booking_tab"] = tab
        at.run()
    assert errors(at) == []
    assert "_on_" in str(_cell(at, MON, block).key)
    assert [m for m in at.markdown if "rb-bk-why-head" in m.value and block in _plain(m.value)]


def _use_first_open(at: AppTest, d: date = MON) -> str:
    block = next(b for b in _blocks() if _plain(_cell(at, d, b).label).startswith(OPEN))
    _cell(at, d, block).click().run()
    next(b for b in at.button if str(b.key or "").startswith("bk_use_")).click().run()
    return block


# ---------------------------------------------------------------------------
# d. Use this time, Copy for Salesforce
# ---------------------------------------------------------------------------
def test_copy_for_salesforce_says_the_booking_and_names_no_one(monkeypatch, tmp_path, sample_snapshot):
    at = _page(monkeypatch, tmp_path)
    block = _use_first_open(at)
    assert errors(at) == []
    card = next(_plain(m.value) for m in at.markdown if "rb-bk-card" in m.value)
    assert card.startswith("<div class='rb-bk-card'>Archery · Day group · 12 people · Level II · some support · "
                           f"Mon Dec 14, {block}")
    at.button(key="bk_copy").click().run()
    assert errors(at) == []
    text = at.code[0].value
    for words in ("Program: Archery", "Kind of booking: Day group", "Group size: 12 people",
                  "Support level: Level II · some support", "Day: Mon Dec 14, 2026",
                  f"Time: {block}"):
        assert words in text
    staff = {str(n) for n in sample_snapshot.staff["name"] if str(n).strip()}
    assert not [n for n in staff if n in text or n.split()[0] in text.split()]
    assert A.SAVED_NOTHING in [c.value for c in at.caption]


def test_print_for_the_group_is_the_day_time_place_and_group_only(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path)
    block = _use_first_open(at)
    at.button(key="bk_print").click().run()
    assert errors(at) == []
    box = next(h.proto.body for h in at.get("html") if "rb-bk-print" in h.proto.body and "<dl" in h.proto.body)
    text = _plain(box)
    assert "@media print" in text and "Archery" in text and "Monday, December 14, 2026" in text
    assert _plain(ui.keep_together(block)) in text and "12 people" in text
    assert "staff" not in text.split("</style>")[-1].lower() and "Level" not in text  # nothing else
    assert [h for h in at.get("html") if "window.print()" in h.proto.body]  # the browser's Print, once
    at.run()
    assert not [h for h in at.get("html") if "window.print()" in h.proto.body]


# ---------------------------------------------------------------------------
# e. Plan a group day
# ---------------------------------------------------------------------------
def test_plan_a_group_day_opens_build_a_group_schedule_on_that_day(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path)
    _use_first_open(at)
    at.button(key="bk_plan").click().run()
    assert errors(at) == []
    assert at.session_state["booking_tab"] == GROUP_TAB
    assert at.date_input(key="gb_dates").value == (MON, MON)
    needs = at.session_state["gb_needs"]
    assert needs.iloc[0]["Program"] == "Archery" and needs.iloc[0]["When"] == C.DAY_PARTS["morning"]
    assert at.number_input(key="gb_size").value == 12 and at.selectbox(key="gb_support").value == "II"


# ---------------------------------------------------------------------------
# f. Lists on, or a phone: one row per open time
# ---------------------------------------------------------------------------
def test_lists_show_one_row_per_open_time(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path, rb_access=access.Settings(show="lists"))
    assert errors(at) == []
    assert not [b for b in at.button if str(b.key or "").startswith("bkc_")]  # no grid
    rows = [_plain(m.value) for m in at.markdown if "rb-bk-li" in m.value]
    uses = [b for b in at.button if str(b.key or "").startswith("bk_use_")]
    assert rows and len(rows) == len(uses)
    assert all("Open · " in r or "By request" in r for r in rows)
    assert not [r for r in rows if "✓" in r or "?" in r]
    assert any("Mon Dec 14 · " in r for r in rows) and not any("Wed Dec 16" in r for r in rows)
    said = " ".join([*rows, *(_plain(m.value) for m in at.markdown), *(c.value for c in at.caption)])
    assert "Salesforce spots left" not in said and " spots" not in " ".join(rows)  # none known for Archery
    assert [e for e in at.expander if e.label.startswith("Not open (")]


# ---------------------------------------------------------------------------
# g. Nothing is saved
# ---------------------------------------------------------------------------
def test_find_use_copy_and_print_change_nothing_in_the_store(monkeypatch, tmp_path):
    at = _page(monkeypatch, tmp_path)
    before = _store(at).version()
    _use_first_open(at)
    at.button(key="bk_copy").click().run()
    at.button(key="bk_print").click().run()
    assert errors(at) == []
    assert _store(at).version() == before


# ---------------------------------------------------------------------------
# Build a group schedule with lists on: a line an activity, never a table that scrolls sideways
# ---------------------------------------------------------------------------
def test_draft_lines_say_each_activity_in_words():
    placed = pd.DataFrame([
        {**_row(TUE), "program": "Archery", "status": "Request only", "staff_needed": 2, "staff_free": 3,
         "note": "Shares the range."},
        {**_row(MON), "program": "Indoor Climbing", "status": "Open", "staff_needed": 1, "staff_free": 4, "note": ""}])
    assert A.draft_lines(placed) == [
        ("✎ Mon Dec 14 · 9:00–10:15 AM · Indoor Climbing", "Needs 1 staff member · 4 qualified free"),
        ("✎ Tue Dec 15 · 9:00–10:15 AM · Archery · By request", "Needs 2 staff · 3 qualified free · Shares the range.")]


def test_the_group_draft_with_lists_on_is_lines_not_a_table(monkeypatch, tmp_path):
    needs = pd.DataFrame([{"Program": "Indoor Climbing (IC)", "How many": 2, "When": "Any time"}])
    at = _page(monkeypatch, tmp_path, rb_access=access.Settings(show="lists"), booking_tab=GROUP_TAB,
               gb_preset="day-camp-week", gb_needs=needs, gb_dates=(MON, TUE), gb_weekdays=True)
    assert errors(at) == []
    lines = [_plain(m.value) for m in at.markdown if "rb-bk-li" in m.value and "✎ " in m.value]
    assert lines and all("Indoor Climbing" in ln and "qualified free" in ln for ln in lines)
    # No table to scroll sideways or cut its words (the form's own table of what the group needs aside).
    assert not [d for d in at.dataframe if not str(d.key or "").startswith("gb_editor")]
