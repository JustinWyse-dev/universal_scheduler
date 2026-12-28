"""Groups & holds (Wave 20): holds most urgent first in one wording (roundup/holds.py), two holds on one room or
vehicle a check, the booking order in words, and Group reservations' board on Program schedules
(roundup/views/groups_board.py): Holds · Groups this week · Rooms by night.

Invented bookings for the pure parts; the pages run in sample mode with data/raw/ pointed at an empty folder and the
clock pinned to the sample's own week. Sample groups are never named here."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, time, timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, holds, rules, ui
from roundup.views import groups_board

from .conftest import ev, events, resources_df
from .test_pages import errors, open_as

TODAY = date(2026, 12, 16)
GROUPS, LODGE, LEAD, PM = "Group reservations", "Lodge & operations", "Leadership", "Program manager"


def _day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


def _rows(*found):
    return holds.rows(events(*found), TODAY)


def text(markup: str) -> str:
    markup = re.sub(r'<span class="rb-ms[^>]*>[^<]*</span>', "", markup)
    return html.unescape(re.sub(r"<[^>]+>", " ", markup)).replace(ui.NBSP, " ").replace("\u2060", "")


# ---------------------------------------------------------------------------
# a. The order: soon first, then holds that have stood long, then the rest
# ---------------------------------------------------------------------------
def test_order_puts_the_soonest_first_then_the_longest_standing_then_the_rest():
    found = _rows(
        ev("AR - Recent Group", start=f"{_day(30)} 09:00", end=f"{_day(30)} 10:00", status="hold", event_id="recent",
           notes=f"Date Scheduled: {(TODAY - timedelta(days=2)):%m/%d/%Y}"),
        ev("AR - Old Group", start=f"{_day(40)} 09:00", end=f"{_day(40)} 10:00", status="hold", event_id="old",
           notes=f"Date Scheduled: {(TODAY - timedelta(days=20)):%m/%d/%Y}"),
        ev("AR - Soon Group", start=f"{_day(3)} 09:00", end=f"{_day(3)} 10:00", status="hold", event_id="soon"),
    )
    assert [r["event_id"] for r in holds.order(found)] == ["soon", "old", "recent"]
    assert "soonest first" in holds.ORDER_HELP and "longest first" in holds.ORDER_HELP


# ---------------------------------------------------------------------------
# b, c. The words: how long it has stood, then how soon it starts
# ---------------------------------------------------------------------------
def test_words_say_how_long_it_has_stood_then_how_soon_it_starts():
    [held, asked] = _rows(
        ev("AR - Scout Troop", start=f"{_day(10)} 09:00", end=f"{_day(10)} 10:00", status="hold",
           notes=f"Lesson Time: 9:00am | Date Scheduled: {(TODAY - timedelta(days=12)):%m/%d/%Y}"),
        ev("TB - Therapy Group", start=f"{_day(1)} 09:00", end=f"{_day(1)} 10:00", status="request",
           notes=f"Date Scheduled: {(TODAY - timedelta(days=1)):%b %d, %Y}"),
    )[::-1]
    assert holds.words(held) == "\u25d0 On hold 12 days · starts in 10 days"
    assert holds.words(asked) == "\u29d7 Requested 1 day · starts tomorrow"  # each status its own mark (L3)
    assert held["since_from"] == "scheduled" and held["days_held"] == 12
    # Age unknown; today; a draft; an estimate.
    [plain] = _rows(ev("AR - Scout Troop", start=f"{_day(1)} 09:00", end=f"{_day(1)} 10:00", status="hold"))
    assert holds.words(plain) == "\u25d0 On hold · starts tomorrow"
    [now] = _rows(ev("AR - Scout Troop", start=f"{_day(0)} 15:00", end=f"{_day(0)} 16:00", status="request",
                     notes=f"Date Scheduled: {(TODAY - timedelta(days=3)):%m/%d/%Y}"))
    assert holds.words(now) == "\u29d7 Requested 3 days · starts today"
    [draft] = _rows(ev("AR - Scout Troop", start=f"{_day(5)} 09:00", end=f"{_day(5)} 10:00", status="draft",
                       source="portal"))
    assert holds.words(draft) == "\u270e Draft · starts in 5 days"
    est = holds.rows(events(ev("AR - Scout Troop", start=f"{_day(20)} 00:00", end=f"{_day(21)} 00:00",
                                  all_day=True, status="estimate", source="group_estimates")), TODAY, estimates=True)
    assert [holds.words(r) for r in est] == ["Estimate · starts in 20 days"]
    assert holds.rows(events(ev("AR - X", start=f"{_day(20)} 09:00", end=f"{_day(20)} 10:00", status="estimate")),
                      TODAY) == []  # estimates only when asked


def test_an_age_read_from_the_last_change_says_last_changed():
    [r] = _rows(ev("Lodge Room 202 · Program", start=f"{_day(10)} 00:00", end=f"{_day(12)} 00:00", all_day=True,
                   event_type="lodge stay", source="lodge", status="hold",
                   updated_at=pd.Timestamp(TODAY - timedelta(days=12)) + pd.Timedelta(hours=9)))
    assert r["since_from"] == "changed"
    assert holds.words(r) == "\u25d0 On hold · last changed 12 days ago · starts in 10 days"
    assert "On hold 12 days" not in holds.words(r)


def test_the_window_is_sixty_days_and_roundups_own_duties_are_not_holds():
    found = _rows(
        ev("AR - In", start=f"{_day(59)} 09:00", end=f"{_day(59)} 10:00", status="hold", event_id="in"),
        ev("AR - Out", start=f"{_day(62)} 09:00", end=f"{_day(62)} 10:00", status="hold", event_id="out"),
        ev("AR - Gone", start=f"{_day(-2)} 09:00", end=f"{_day(-2)} 10:00", status="hold", event_id="gone"),
        ev("Front desk", start=f"{_day(2)} 09:00", end=f"{_day(2)} 10:00", status="draft", source="roundup",
           event_type="duty", event_id="duty-1"),
    )
    assert [r["event_id"] for r in found] == ["in"]


# ---------------------------------------------------------------------------
# d. The next step, in words
# ---------------------------------------------------------------------------
def test_the_next_step_says_where_a_person_confirms_or_releases_it():
    assert holds.next_step(ev("AR - X", status="hold")).endswith("on its Outlook calendar")
    assert holds.next_step({"source": "lodge", "status": "hold"}) == "Confirm or release it in Salesforce"
    assert holds.next_step({"source": "portal"}).endswith("in Salesforce")
    assert holds.next_step({"source": "group_estimates"}).endswith("in Salesforce")


def test_a_row_names_the_place_with_vehicles_in_words_and_the_title_named():
    [r] = _rows(ev("V12- School field trip", start=f"{_day(2)} 08:00", end=f"{_day(2)} 12:00", status="request",
                   event_type="vehicle", code="", vehicles=["V12"], rooms=["MPR2"]))
    assert r["place"] == "MPR2 · Van 12" and r["next_step"].endswith("on its Outlook calendar")
    assert r["days_to"] == 2 and r["status"] == "request"
    assert r["title"] == "Van 12 · School field trip"  # the van by name, never "V12- School field trip"


def test_a_lodge_stay_on_hold_reads_as_a_stay_never_its_room_and_type():
    """The row's place names the room; the booking is the stay in words (resday.stay_title), never "Lodge Room 202 –
    Non-Program". Group reservations' Home says the same, with the room."""
    from roundup.views import groups_home
    stay = ev("Lodge Room 202 \u2013 Non-Program", start=f"{_day(3)} 00:00", end=f"{_day(5)} 00:00", all_day=True,
              event_type="lodge stay", source="lodge", status="hold", rooms=["Lodge Room 202"], booked=2, code="")
    [r] = _rows(stay)
    assert r["title"] == "Lodge stay · 2 guests" and r["place"] == "Lodge Room 202"
    [p] = _rows({**stay, "title": "Lodge Room 104 \u2013 Program", "rooms": ["Lodge Room 104"], "booked": 5})
    assert p["title"] == "Program stay · 5 guests"
    day = TODAY + timedelta(days=3)
    assert groups_home.hold_what(stay) == f"Lodge stay · 2 guests · Lodge Room 202 · {day:%a %b} {day.day}"


# ---------------------------------------------------------------------------
# e. Two holds on one place: a check, and the board says so
# ---------------------------------------------------------------------------
def test_two_holds_on_one_room_read_as_a_check_on_the_board():
    one = ev("AR - Scout Troop", start=f"{_day(24)} 10:00", end=f"{_day(24)} 12:00", rooms=["MPR2"], status="hold",
             event_id="one")
    two = ev("TB - Therapy Group", start=f"{_day(24)} 11:00", end=f"{_day(24)} 13:00", rooms=["MPR2"],
             status="request", event_id="two")
    evs = events(one, two)
    hits = rules.check_room_double_booking(evs, resources_df(("MPR2", "MPR2", "room")))
    found = pd.DataFrame([h.__dict__ for h in hits])
    by_id = {e["event_id"]: e for e in evs.to_dict("records")}
    [c] = holds.two_holds(found, by_id, today=TODAY)
    day = TODAY + timedelta(days=24)
    assert c["words"] == f"\u24d8 Check: a hold and a request on MPR2, {day:%a %b} {day.day} · decide which to confirm"
    assert c["event_ids"] == ["one", "two"] and c["place"] == "MPR2"
    page = groups_board.checks_html([c])
    assert page.count("data-rb-open") == 1 and "one" in page and "two" in page and "Details" in page
    # A conflict (a hold against a confirmed booking) is no check; nor is a hit already settled.
    assert holds.two_holds(found.assign(severity="conflict"), by_id) == []
    assert holds.two_holds(found.assign(severity="cleared"), by_id) == []


# ---------------------------------------------------------------------------
# f. The booking order in words
# ---------------------------------------------------------------------------
def test_the_booking_order_is_in_words_with_no_number():
    assert not re.search(r"\d", holds.ORDER_WORDS)
    assert holds.ORDER_WORDS.startswith("Who keeps a time: sessions first, then")
    assert "Priority" not in holds.ORDER_WORDS


def test_the_holds_table_is_one_row_a_hold_with_details_and_no_contact_or_price():
    found = holds.order(_rows(
        ev("AR - Scout Troop", start=f"{_day(3)} 09:00", end=f"{_day(3)} 10:00", status="hold", rooms=["MPR2"],
           event_id="a"),
        ev("Lodge Room 202 · Program", start=f"{_day(9)} 00:00", end=f"{_day(11)} 00:00", all_day=True,
           event_type="lodge stay", source="lodge", status="hold", rooms=["Lodge Room 202"], event_id="b"),
    ))
    page = groups_board.table_html(found)
    words = text(page)
    assert page.count("data-rb-open") == 2 and page.count(">Details</button>") == 2
    assert "On hold · starts in 3 days" in words and "in Salesforce" in words and "on its Outlook calendar" in words
    assert "rb-hd-st" in page and "dashed" not in groups_board.CSS  # striped, never dashed (dashed: a conflict)
    assert "@container rb-hd" in groups_board.CSS  # a card each where the columns don't fit (a phone)
    assert not re.search(r"@|\$|phone|email|price|Priority", words, flags=re.I)


# ---------------------------------------------------------------------------
# g. The board, as Group reservations; Conflicts without its old tab
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_week(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8)))
    monkeypatch.setattr(data, "mountain_today", lambda: C.SAMPLE_ANCHOR_DATE)


def _page(at) -> str:
    return " ".join(str(m.value) for m in at.markdown)


def test_groups_and_holds_opens_on_holds_most_urgent_first(monkeypatch, sample_week):
    """Group reservations' Program schedules opens its own board on Holds (programs.VIEWS["groups"] draws
    groups_board.view: the lead's L1, no stand-in)."""
    at = open_as(monkeypatch, "programs", GROUPS, {"cal": "groups"})
    assert errors(at) == []
    assert [t.label for t in at.tabs] == groups_board.TABS
    page = _page(at)
    assert groups_board.LEAD in html.unescape(page)
    [table] = [str(m.value) for m in at.markdown if "rb-hd-box" in str(m.value)]
    words = text(table)
    assert "\u25d0 On hold" in words and "Details" in words
    assert "Confirm or release it" in words
    assert holds.ORDER_WORDS in html.unescape(page) and "Priority" not in text(page)
    assert not re.search(r"Priority \d|priority \d", text(page))
    # The estimates toggle adds Salesforce's estimates.
    assert at.toggle(key="grp_estimates").label == groups_board.ESTIMATES
    at.toggle(key="grp_estimates").set_value(True).run()
    assert errors(at) == []
    [table] = [str(m.value) for m in at.markdown if "rb-hd-box" in str(m.value)]
    assert "Estimate · starts" in text(table)


def test_groups_this_week_and_rooms_by_night_draw(monkeypatch, sample_week):
    at = open_as(monkeypatch, "programs", GROUPS, {"cal": "groups", "tab": "groups-this-week"})
    assert errors(at) == []
    page = _page(at)
    assert "rb-gh-box" in page and "rb-hd-box" not in page  # only the open tab is drawn
    tables = [str(m.value) for m in at.markdown if "rb-gh-box" in str(m.value)]
    assert tables and all("<th scope='col'>People</th>" in t for t in tables)
    at = open_as(monkeypatch, "programs", GROUPS, {"cal": "groups", "tab": "rooms-by-night"})
    assert errors(at) == []
    assert "rb-gh-box" not in _page(at) and "rb-hd-box" not in _page(at)


def test_the_holds_tab_lays_out_as_cards_on_a_phone(monkeypatch, sample_week):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = open_as(monkeypatch, "programs", GROUPS, {"cal": "groups"})
    assert errors(at) == []
    assert [str(m.value) for m in at.markdown if "rb-hd-box" in str(m.value)]
