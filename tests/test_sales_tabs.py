"""Sales' tabs, each role's own first, and every open spot's staffing (roundup/views/sales.py, roundup/sales.py,
skisync.half_day_staffing). Invented rows and the committed sample only."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, readiness, sales, skisync
from roundup.views import sales as sales_view
from tests.conftest import ev, events
from tests.test_pages import RUNNER, errors

WED = "2026-12-09"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")  # never real data
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def _open(monkeypatch, role: str, at_time: str = "2026-12-09 08:00", **state) -> AppTest:
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.fromisoformat(at_time))
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "sales")
    at = AppTest.from_file(RUNNER, default_timeout=240)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def _plain(text: str) -> str:
    """HTML as the words a person reads: tags out, entities and no-break spaces as plain spaces."""
    words = html.unescape(re.sub(r"<[^>]+>", " ", str(text))).replace("\u00a0", " ").replace("\u2060", "")
    return re.sub(r"\s+", " ", words).strip()


def _boards(at: AppTest, label: str) -> list[str]:
    return [m.value for m in at.markdown if f'aria-label="{label}"' in m.value]


def _cells(board: str, column: str) -> list[str]:
    return [_plain(c) for c in re.findall(rf"<td data-label='{column}'>(.*?)</td>", board, flags=re.S)]


# a. and b. ------------------------------------------------------------------------------------------------------
def test_the_tabs_come_in_order_with_their_counts(monkeypatch):
    at = _open(monkeypatch, "Leadership")
    assert errors(at) == []
    labels = [t.label for t in at.tabs]
    assert [sales_view.tab_name(t) for t in labels] == ["Follow-ups", "Open spots", "Invite back",
                                                        "Open times for groups"]
    assert labels[0].startswith("Follow-ups (") and labels[1].startswith("Open spots (")
    assert labels[1].endswith(" spots)") and labels[2].startswith("Invite back (")
    assert labels[3] == "Open times for groups"


@pytest.mark.parametrize("role,first", [("Group reservations", "Follow-ups"), ("Leadership", "Open spots")])
def test_each_role_opens_on_its_own_tab(monkeypatch, role, first):
    at = _open(monkeypatch, role)
    assert errors(at) == []
    assert sales_view.tab_name(at.session_state[sales_view.TAB_KEY]) == first
    if first == "Follow-ups":
        assert _boards(at, "Groups to follow up") and not _boards(at, "Open spots")
    else:
        assert _boards(at, "Open spots") and not _boards(at, "Groups to follow up")


def test_tab_names_lose_only_their_counts():
    assert sales_view.tab_name("Open spots (141 spots)") == "Open spots"
    assert sales_view.tab_name("Follow-ups (8)") == "Follow-ups"
    assert sales_view.tab_name("Open times for groups") == "Open times for groups"
    assert sales_view.tab_name("Something else") == ""
    assert sales_view.tab_labels(8, 1, None) == {"Follow-ups": "Follow-ups (8)", "Open spots": "Open spots (1 spot)",
                                                "Invite back": "Invite back",
                                                "Open times for groups": "Open times for groups"}


# c. --------------------------------------------------------------------------------------------------------------
class _Ctx:
    """The little of ui.Context staffing() reads: twins, rows by id and the session's status."""

    def __init__(self, rows: list[dict], twin_of: dict[str, str]):
        self.by_id = {r["event_id"]: r for r in rows}
        self.twin_of = twin_of

    def kept_ids(self, ids):
        return list(dict.fromkeys(self.twin_of.get(i, i) for i in ids))

    def status(self, row):
        return readiness.status_of(row)


def test_an_open_spot_with_nobody_teaching_says_staff_it_before_you_push_it():
    offering = ev("AR - Sample Archery Class", event_id="sf-1", source="portal", event_type="offering",
                  capacity=8, booked=2, spots_remaining=6)
    twin = ev("AR - Sample Archery Class", event_id="ol-1", notes="NOT STAFFED", event_type="session")
    rows = events(offering, twin).to_dict("records")
    ctx = _Ctx(rows, {"sf-1": "ol-1"})
    kind, words = sales_view.staffing(ctx, rows[0], events(offering).iloc[0:0])
    assert kind == sales.NO_INSTRUCTOR
    assert _plain(sales_view.staffing_html(kind, words)) == "✕ No instructor yet: staff it before you push it"
    staffed = events(offering, {**twin, "notes": "", "staff": ["pat"]}).to_dict("records")
    assert sales_view.staffing(_Ctx(staffed, {"sf-1": "ol-1"}), staffed[0], events(offering).iloc[0:0]) == \
        (sales.READY, "Ready")


def test_staffing_words_for_selling():
    assert sales.staffing_words(sales.NEED_PEOPLE, "Needs 1 more staff") == "Needs 1 more staff"
    assert sales.staffing_words(sales.UNKNOWN) == "Staffing unknown"
    assert sales.ski_staffing((3, 0), "AM") == (sales.READY, "Ready: 3 lessons on the ski sheet this morning, "
                                                             "each with an instructor")
    assert sales.ski_staffing((3, 1), "AM") == (sales.NO_INSTRUCTOR,
                                                "No instructor yet on 1 of 3 sheet lessons this morning")
    assert sales.ski_staffing(None, "PM")[0] == sales.UNKNOWN
    assert sales.ski_staffing((0, 0), "PM") == (sales.UNKNOWN,
                                                "Staffing unknown: no lessons on the ski sheet this afternoon")


# d. --------------------------------------------------------------------------------------------------------------
def _ski_offering(clock: str = "09:00") -> dict:
    return ev("Ski & Snowboard Single Lesson", event_id=f"sf-ski-{clock}", start=f"{WED} {clock}",
              end=f"{WED} 11:00", source="portal", department="Ski & Snowboard", event_type="offering",
              program_code="SKI", capacity=4, booked=2, spots_remaining=2)


def _lesson(who: str, clock: str, staff: list[str], notes: str = "") -> dict:
    return ev(f"Ski lesson · {who}", start=f"{WED} {clock}", end=f"{WED} 11:30", source="ski_schedule",
              department="Ski & Snowboard", event_type="individual lesson", program_code="", staff=staff,
              notes=notes)


def test_half_day_staffing_reads_the_ski_sheets_lessons_that_half_day():
    offering = _ski_offering()
    staffed = [_lesson("A.B.", "09:00", ["pat"]), _lesson("C.D.", "10:00", ["sam"])]
    afternoon_gap = _lesson("E.F.", "13:00", [], "NOT STAFFED")
    ready = events(offering, *staffed, afternoon_gap)
    row = ready.iloc[0].to_dict()
    assert skisync.half_day_staffing(row, ready) == "ready"  # the afternoon's gap is another half day
    assert skisync.half_day_lessons(row, ready) == (2, 0)

    short = events(offering, staffed[0], _lesson("C.D.", "10:00", [], "NOT STAFFED"))
    assert skisync.half_day_staffing(short.iloc[0].to_dict(), short) == "none"
    assert skisync.half_day_lessons(short.iloc[0].to_dict(), short) == (2, 1)

    nothing_then = events(offering, afternoon_gap)  # the sheet reaches the day, with no lessons that morning
    assert skisync.half_day_staffing(nothing_then.iloc[0].to_dict(), nothing_then) == "unknown"
    alone = events(offering)  # the sheet doesn't reach the day
    assert skisync.half_day_staffing(alone.iloc[0].to_dict(), alone) == "unknown"
    assert skisync.half_day_lessons(alone.iloc[0].to_dict(), alone) is None


def test_a_ski_offering_on_the_page_agrees_with_the_ski_sheet(monkeypatch):
    """Every Salesforce ski lesson offering on the board says what the page's own ski sheet lessons that half day say
    (its merged schedule, Roundup's plans in), in the counts skisync works out, whatever lessons the sample plants."""
    sheets = []
    real = skisync.half_day_table

    def spy(events, *args, **kwargs):
        sheets.append(events)
        return real(events, *args, **kwargs)

    monkeypatch.setattr(skisync, "half_day_table", spy)
    at = _open(monkeypatch, "Leadership", **{sales_view.MORE_KEY: 500})  # every open spot on the board
    assert errors(at) == []
    [board] = _boards(at, "Open spots")
    [sheet] = sheets  # worked out once for the page
    assert set(sheet["source"]) == {"ski_schedule"}
    by_id = {e["event_id"]: e for e in data.load_snapshot("sample").events.to_dict("records")}
    seen = 0
    for row in re.findall(r"<tr>(.*?)</tr>", board, flags=re.S)[1:]:
        [payload] = re.findall(r'data-rb-open="([^"]+)"', row)
        [eid] = json.loads(html.unescape(payload))["ids"]
        offer = by_id[eid]
        if not skisync.is_lesson_offering(offer):
            continue
        seen += 1
        found = skisync.half_day_lessons(offer, sheet)
        kind, words = sales.ski_staffing(found, skisync.key_for(offer)[1])
        assert _cells(row, "Staffing") == [f"{sales.STAFFING_MARKS[kind]} {words}"]
        assert kind == {"ready": sales.READY, "none": sales.NO_INSTRUCTOR,
                        "unknown": sales.UNKNOWN}[skisync.half_day_staffing(offer, sheet)]
    assert seen  # the sample sells ski lessons in the next 14 days


def test_a_salesforce_ski_offering_has_the_ski_sheets_status_on_every_page():
    """ui.Context gives a Salesforce ski lesson offering the ski sheet's status that half day (Salesforce never lists
    a ski instructor), so Details, the Calendar's ski sign-ups and Sales agree: never "? Staffing unknown" above "2
    lessons on the ski sheet this morning, each with an instructor". A day the sheet doesn't reach stays unknown, and
    nothing offers to put an instructor on the offering itself (no rule id)."""
    from types import SimpleNamespace

    from roundup import ui
    from tests.conftest import person, staff_df
    morning = _ski_offering("09:00")
    afternoon = {**_ski_offering("13:00"), "end": f"{WED} 15:00"}
    thursday = {**_ski_offering("09:00"), "event_id": "sf-ski-thu", "start": "2026-12-10 09:00",
                "end": "2026-12-10 11:00"}
    rows = events(morning, afternoon, thursday, _lesson("A.B.", "09:00", ["pat"]), _lesson("C.D.", "10:00", ["sam"]),
                  {**_lesson("E.F.", "13:00", [], "NOT STAFFED"), "end": f"{WED} 14:00"})
    snap = SimpleNamespace(events=rows, staff=staff_df(person("pat"), person("sam")),
                           resources=pd.DataFrame(columns=["resource_id", "name", "resource_type"]))
    ctx = ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(role="Leadership"), datetime(2026, 12, 9).date())
    by_id = {r["event_id"]: r for r in rows.to_dict("records")}
    st_am, st_pm, st_thu = (ctx.status(by_id[i]) for i in ("sf-ski-09:00", "sf-ski-13:00", "sf-ski-thu"))
    assert (st_am.key, st_am.detail) == (readiness.READY, "2 lessons on the ski sheet this morning, each with an "
                                                          "instructor.")
    assert (st_pm.key, st_pm.rule_id) == (readiness.NO_INSTRUCTOR, "")
    assert st_pm.detail == "No instructor yet on the lesson on the ski sheet this afternoon."
    assert st_thu.key == readiness.UNKNOWN  # the sheet doesn't reach Thursday
    sheet = rows[rows["source"] == "ski_schedule"]
    kinds = {readiness.READY: sales.READY, readiness.NO_INSTRUCTOR: sales.NO_INSTRUCTOR,
             readiness.UNKNOWN: sales.UNKNOWN}
    for eid, status in (("sf-ski-09:00", st_am), ("sf-ski-13:00", st_pm), ("sf-ski-thu", st_thu)):
        assert sales_view.staffing(ctx, by_id[eid], sheet, ctx.ski_half_days)[0] == kinds[status.key], eid


def test_half_day_table_counts_each_half_day_once():
    offering = _ski_offering()
    rows = events(offering, _lesson("A.B.", "09:00", ["pat"]), _lesson("C.D.", "10:00", [], "NOT STAFFED"),
                  _lesson("E.F.", "13:00", ["sam"]), {**_lesson("G.H.", "13:30", []), "status": "cancelled"})
    counts, days = skisync.half_day_table(rows)
    wed = datetime.fromisoformat(WED).date()
    assert counts == {(wed, "AM"): (2, 1), (wed, "PM"): (1, 0)}  # a cancelled lesson isn't one
    assert days == {wed}
    assert skisync.half_day_table(rows.iloc[0:0]) == ({}, frozenset())


# e. --------------------------------------------------------------------------------------------------------------
def test_a_count_that_changes_keeps_the_open_tab(monkeypatch):
    at = _open(monkeypatch, "Group reservations")
    labels = {sales_view.tab_name(t.label): t.label for t in at.tabs}
    at.session_state[sales_view.TAB_KEY] = labels["Open spots"]  # a click on Open spots
    at.run()
    assert _boards(at, "Open spots")
    before = at.session_state[sales_view.TAB_KEY]
    at.button_group(key="sales_days").set_value(28).run()  # a longer look ahead: more spots
    assert errors(at) == []
    after = at.session_state[sales_view.TAB_KEY]
    assert after != before and after.startswith("Open spots (")
    assert _boards(at, "Open spots") and not _boards(at, "Groups to follow up")


# f. --------------------------------------------------------------------------------------------------------------
def test_open_times_for_groups_say_not_open_and_support_in_words(monkeypatch):
    at = _open(monkeypatch, "Group reservations", **{sales_view.TAB_KEY: "Open times for groups"})
    assert errors(at) == []
    support = at.selectbox(key="sales_gt_support")
    assert "Level II · some support" in support.options and support.value == "II"
    # Booking's own grid (availability.grid_html): each cell's look by its class, its words in plain words. ✕ means
    # No instructor only, so a block that can't take the group says why with no mark, never ✕ or "Blocked".
    cells = _grid_cells(at)
    assert cells and not [w for _, w in cells if w.startswith(("✖", "✕", "✔")) or "Blocked" in w]
    # Wave 22: an open cell leads with icons.py's "available", a by-request one with "waiting", never ✓ or ?.
    assert all(w.startswith("event_available Open") for tone, w in cells if tone == "open")
    assert all(w == "hourglass_top By request" for tone, w in cells if tone == "ask")
    assert all(w and not w.startswith(("✓", "?", "event_available", "hourglass_top")) for tone, w in cells if tone in ("no", "shut"))
    assert [w for tone, w in cells if tone == "open"]
    assert not [c for c in at.caption if "✓" in c.value or "? by request" in c.value]
    # The count over the grid is its own open cells.
    n_open = sum(tone == "open" for tone, _ in cells)
    assert [c for c in at.caption if c.value.startswith(f"{n_open} open block")]


def _grid_cells(at: AppTest) -> list[tuple[str, str]]:
    """Open times for groups' grid as (look, words) per cell with a row: look is availability.tone's ("open", "ask",
    "no", "shut")."""
    [grid] = [m.value for m in at.markdown if "aria-label='Open times for groups'" in m.value]
    return [(tone, _plain(words)) for tone, words in
            re.findall(r"<td data-label='[^']*' class='rb-bk-([a-z]+)'>(.*?)</td>", grid, flags=re.S)
            if tone != "none"]


def _grid_blocks(at: AppTest) -> list[str]:
    """Open times for groups' grid's time block headings, left to right."""
    [grid] = [m.value for m in at.markdown if "aria-label='Open times for groups'" in m.value]
    return [_plain(h) for h in re.findall(r"<th scope='col'>(.*?)</th>", grid, flags=re.S)][1:]  # after "Day"


def _minutes(block: str) -> int:
    """'2:15–3:30 PM', '9:00–10:15 AM', '11:30–12:45 PM' or '11:00 AM–1:00 PM' -> minutes after midnight of its
    start."""
    start, end = (s.strip() for s in block.split("–"))
    marker = start[-2:] if start.endswith(("AM", "PM")) else None
    hour, minute = (int(x) for x in start.removesuffix(marker or "").strip().split(":"))
    end_hour = int(end.split(":")[0])
    if marker is None:  # the end's AM or PM, unless the block runs into noon
        marker = "PM" if hour == 12 or (end.endswith("PM") and end_hour != 12 and hour <= end_hour) else "AM"
    return ((hour % 12) + 12 * (marker == "PM")) * 60 + minute


def test_open_times_for_groups_list_the_blocks_in_the_order_of_the_day(monkeypatch):
    """In the afternoon today's morning blocks have started and are left out, so the first day lists only the
    afternoon's: the columns still run morning to evening."""
    at = _open(monkeypatch, "Group reservations", at_time="2026-12-09 13:00",
               **{sales_view.TAB_KEY: "Open times for groups"})
    assert errors(at) == []
    blocks = _grid_blocks(at)
    assert len(blocks) > 1
    assert blocks == sorted(blocks, key=_minutes)
    [grid] = [m.value for m in at.markdown if "aria-label='Open times for groups'" in m.value]
    today = re.search(r"<tbody><tr>(.*?)</tr>", grid, flags=re.S).group(1)
    assert _plain(today.split("</th>")[0]).endswith("Wed Dec 9")
    assert "class='rb-bk-none'></td>" in today  # this morning's blocks have started: empty, never offered


def test_open_times_for_groups_draw_bookings_grid_once_it_has_one(monkeypatch):
    """Booking's grid_html (rows, *, key, size, booking_type, code) is the one picture: Sales asks it with the
    program, group size and kind picked, and Booking's own words for blocks the rules keep closed (blocked: "Block
    full"), and draws no grid of its own beside it."""
    from roundup.views import availability
    asked = []

    def grid_html(rows, *, key, size=None, booking_type="day group", code=None, closed=None, blocked=None):
        asked.append((key, size, booking_type, code, len(rows)))
        assert isinstance(blocked, dict)
        return '<table aria-label="Booking grid stand-in"><tr><td>x</td></tr></table>'

    monkeypatch.setattr(availability, "grid_html", grid_html, raising=False)
    at = _open(monkeypatch, "Group reservations", **{sales_view.TAB_KEY: "Open times for groups"})
    assert errors(at) == []
    [(key, size, kind, code, n)] = asked
    assert (key, size, kind, code) == ("Open times for groups", 10, sales_view.GROUP_KIND, "IC") and n
    assert _boards(at, "Booking grid stand-in")
    assert not [d for d in at.dataframe if "Day" in d.value.columns]


# g. --------------------------------------------------------------------------------------------------------------
def test_open_spots_are_rows_that_wrap_never_a_canvas_table(monkeypatch):
    at = _open(monkeypatch, "Leadership")
    assert errors(at) == []
    assert not [d for d in at.dataframe if {"When", "Spots left"} & set(d.value.columns)]
    [board] = _boards(at, "Open spots")
    assert "data-rb-open" in board  # each row's name opens Details
    staffing = _cells(board, "Staffing")
    assert staffing and all(s[:1] in "✕!✓?" for s in staffing)
    assert all(re.fullmatch(r"\d+ of \d+ left", s) for s in _cells(board, "Spots left"))
    assert len(re.findall(r"<tr>", board)) - 1 <= sales_view.PAGE_ROWS


def test_the_last_minute_chip_shows_only_the_next_days(monkeypatch):
    at = _open(monkeypatch, "Leadership")
    at.button_group(key=sales_view.SOON_KEY).set_value([sales_view.SOON]).run()
    assert errors(at) == []
    [board] = _boards(at, "Open spots")
    when = _cells(board, "When")
    assert when and all(w.endswith("Last-minute") for w in when)
    assert not [w for w in when if w.startswith(("Sat Dec 12", "Sun Dec 13"))]


def test_a_staffing_chip_shows_only_that_kind(monkeypatch):
    at = _open(monkeypatch, "Leadership")
    at.button_group(key=sales_view.PICK_KEY).set_value([sales.NO_INSTRUCTOR]).run()
    assert errors(at) == []
    [board] = _boards(at, "Open spots")
    assert {s[:1] for s in _cells(board, "Staffing")} == {"✕"}
    assert [b for b in at.button if b.label == "Show all"]


# Phone ----------------------------------------------------------------------------------------------------------
def test_on_a_phone_the_choices_fold_away_and_say_how_they_stand(monkeypatch):
    from roundup import ui
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = _open(monkeypatch, "Leadership")
    assert errors(at) == []
    # Wave 22: one "Filters (N on)" pop-over, as on Booking and Vehicles & rooms, in place of the folded box.
    assert _popovers(at.main) == ["Help", "Filters"]  # Help beside the title, then the one Filters
    assert not [e for e in at.expander if e.label.startswith("Look ahead")]
    at.toggle(key="sales_teams").set_value(True).run()
    assert errors(at) == []
    assert _popovers(at.main) == ["Help", "Filters (1 on)"]
    assert sales_view.filters_label(sales_view.filters_on(28, True)) == "Filters (2 on)"


def _popovers(node) -> list[str]:
    """The labels of the pop-overs under a node (a block of type "popover")."""
    own = [node.proto.popover.label] if getattr(node, "type", None) == "popover" else []
    return own + [t for child in getattr(node, "children", {}).values() for t in _popovers(child)]
