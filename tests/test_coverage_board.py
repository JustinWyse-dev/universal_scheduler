"""The volunteer team's coverage board (roundup/seats.py, pure, and views/team_home.py): every volunteer spot short
in the window picked, its seats filled and open, and the next step. Volunteers are counted, never named.

Invented data for the pure parts; the page runs in sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, needs, people, seats, ui
from roundup.views import team_home

from .conftest import ev, events
from .test_pages import errors

NOW = datetime(2026, 12, 16, 7, 0)  # Wed Dec 16, 7:00 AM
TODAY = NOW.date()
ROSTER = people.Roster(names={"wren-vale": "Wren Vale", "sky-larch": "Sky Larch"},
                       roles={"wren-vale": "volunteer", "sky-larch": "instructor"})


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(ui, "PAGES", {})
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)      # never the real time of day
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


def world() -> pd.DataFrame:
    """A lesson Saturday that needs 3 volunteers and has 1 (Wren V.), one tomorrow that needs 1, and a lesson that a
    volunteer picked up in Roundup and is full."""
    return events(
        ev("HR - Sample Lesson", start="2026-12-19 10:00", end="2026-12-19 11:00", event_type="session",
           staff=["sky-larch", "wren-vale"], event_id="lesson", notes="Volunteers: 2 needed"),
        ev("HR - Next Lesson", start="2026-12-17 14:45", end="2026-12-17 15:45", event_type="session",
           staff=["sky-larch"], event_id="next", notes="Volunteers: 1 needed"),
        ev("HR - Full Lesson", start="2026-12-18 09:00", end="2026-12-18 10:00", event_type="session",
           staff=["sky-larch"], event_id="full", tags=["vol-added:wren-vale"]),
    )


def ski() -> pd.DataFrame:
    """The ski team's front-of-house sheet: Thursday's morning check-in desk needs 2 and has 1."""
    return pd.DataFrame([{"date": date(2026, 12, 17), "area": "front of house", "shift": "AM", "role": "Check-in desk",
                          "needed": 2, "filled": 1}])


def spots(evs=None, ski_vols=None, last=TODAY + timedelta(days=6)):
    return needs.volunteer_spots(world() if evs is None else evs, ski_vols, TODAY, last, now=NOW)


def offers(event_id: str, status: str = "open") -> pd.DataFrame:
    return pd.DataFrame([{"id": 1, "batch": "b1", "event_id": event_id, "kind": "volunteers", "spots": 1,
                          "staff_id": "wren-vale", "status": status, "offered_by_role": "Volunteer team",
                          "created_at": "2026-12-16T06:00"}])


def asks(event_id: str, role: str = "Program manager", state: str = "waiting") -> pd.DataFrame:
    return pd.DataFrame([{"id": 1, "event_id": event_id, "kind": "volunteers", "spots": 1, "asked_by_role": role,
                          "state": state, "day": "", "batch": "", "decided_by_role": "", "created_at": ""}])


def by_id(rows: list[dict]) -> dict[str, dict]:
    return {r["event_id"] or r["what"]: r for r in rows}


# ---------------------------------------------------------------------------
# (f) The rows (pure)
# ---------------------------------------------------------------------------
def test_a_booking_needing_3_with_1_on_it_has_one_seat_filled_of_three():
    found = by_id(seats.rows(spots(), world(), None, None, now=NOW, roster=ROSTER))
    lesson = found["lesson"]
    assert (lesson["have"], lesson["need"], lesson["state"]) == (1, 3, seats.OPEN)
    assert lesson["when"] == "Sat Dec 19 10:00 AM"
    assert lesson["what"] == "Recreation \u00b7 HR - Sample Lesson" or lesson["what"].startswith("Recreation \u00b7 ")
    assert found["next"]["when"] == "Tomorrow 2:45 PM" and (found["next"]["have"], found["next"]["need"]) == (0, 1)
    # Never a name or a staff id in a row.
    assert "Wren" not in repr(found) and "wren-vale" not in repr(found)


def test_an_open_offer_reads_offered_and_a_waiting_ask_reads_asked_by_its_role():
    found = by_id(seats.rows(spots(), world(), offers("lesson"), asks("next", "Leadership"), now=NOW, roster=ROSTER))
    assert found["lesson"]["state"] == seats.OFFERED
    assert (found["next"]["state"], found["next"]["asked_by"]) == (seats.ASKED, "Leadership")
    # An offer taken or withdrawn is no open offer; an ask declined is no ask waiting.
    found = by_id(seats.rows(spots(), world(), offers("lesson", "taken"), asks("next", state="declined"), now=NOW,
                             roster=ROSTER))
    assert found["lesson"]["state"] == found["next"]["state"] == seats.OPEN


def test_a_ski_front_of_house_shift_has_no_booking_and_the_ski_sheets_counts():
    found = seats.rows(spots(ski_vols=ski()), world(), None, None, now=NOW, roster=ROSTER, ski_volunteers=ski())
    shift = next(r for r in found if not r["event_id"])
    assert shift["event_id"] == ""
    assert shift["what"] == "Ski front of house \u00b7 Check-in desk"
    assert shift["when"] == "Tomorrow, morning"
    assert (shift["have"], shift["need"], shift["state"]) == (1, 2, seats.OPEN)


def test_unfilled_first_then_soonest_and_an_offer_that_came_good_reads_filled():
    found = seats.rows(spots(), world(), offers("full", "taken"), None, now=NOW, roster=ROSTER,
                       until=pd.Timestamp(TODAY + timedelta(days=7)))
    assert [r["event_id"] for r in found] == ["next", "lesson", "full"]
    full = found[-1]
    assert (full["state"], full["have"], full["need"]) == (seats.FILLED, 1, 1)
    # Without a window's end, only what is short.
    assert [r["event_id"] for r in seats.rows(spots(), world(), offers("full", "taken"), None, now=NOW,
                                              roster=ROSTER)] == ["next", "lesson"]


def test_the_counter_follows_the_window_and_the_first_spot():
    found = seats.rows(spots(), world(), None, None, now=NOW, roster=ROSTER)
    assert seats.open_seats(found) == 3
    words = seats.counter_words(found, "3 days", TODAY, 0)
    assert words == "Volunteer spots short: ! 3 in the next 3 days, the first tomorrow"
    assert seats.counter_words(found, "12 hours", TODAY, 2).endswith(
        "in the next 12 hours, the first tomorrow \u00b7 2 bookings today still need people")
    assert seats.counter_words(found, "This week", TODAY, 1).endswith(
        "this week, the first tomorrow \u00b7 1 booking today still needs people")
    later = [dict(r, date=TODAY + timedelta(days=2)) for r in found]
    assert "the first Fri Dec 18" in seats.counter_words(later, "3 days", TODAY, 0)
    assert seats.counter_words([], "24 hours", TODAY, 0) == "\u2713 No volunteer spots short in the next 24 hours"


def test_each_window_ends_where_it_says():
    assert seats.window_end("12 hours", NOW) == pd.Timestamp("2026-12-16 19:00")
    assert seats.window_end("24 hours", NOW) == pd.Timestamp("2026-12-17 07:00")
    assert seats.window_end("3 days", NOW) == pd.Timestamp("2026-12-19 00:00")   # today, Thursday and Friday
    assert seats.window_end("This week", NOW) == pd.Timestamp("2026-12-21 00:00")  # to the end of Sunday


def test_the_seats_are_boxes_with_words_never_characters():
    out = team_home.seats_html(1, 3)
    assert out.count("rb-seat rb-seat-on") == 1 and out.count("class='rb-seat'") == 2
    assert "aria-label=\"1 of 3 volunteer spots filled\"" in out and ">1 of 3<" in out
    assert not re.search(r"[\u25a0-\u25ff\u2b1b\u2b1c]", out)  # no square characters


# ---------------------------------------------------------------------------
# (g) The board on the volunteer team's Home (sample data)
# ---------------------------------------------------------------------------
SRC = '''
import streamlit as st
from roundup import ui
from roundup.views import team_home
st.session_state.setdefault("view_role", "Volunteer team")
ctx = ui.context()
team_home.top(ctx, ui.current_day(ctx))
'''


def _page() -> AppTest:
    at = AppTest.from_string(SRC, default_timeout=240)
    at.run()
    return at


def _plain(at: AppTest) -> str:
    said = " ".join(re.sub(r"<[^>]+>", " ", m.value) for m in at.markdown).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", said).replace(" ,", ",")


def test_the_board_counts_spots_in_the_next_14_days_and_offer_it_opens_the_pop_up(sample_snapshot, monkeypatch):
    # The sample's soonest spots are all in Urgent spots to offer (whose rows point up there, tests/
    # test_home_align_roles.py); with that list empty every open row offers its own.
    monkeypatch.setattr(team_home, "urgent_ids", lambda ctx, today: set())
    at = _page()
    assert errors(at) == []
    said = _plain(at)
    assert "Volunteer coverage" in said
    assert re.search(r"(Volunteer spots short: ! \d+ spots? on \d+ bookings?( and \d+ ski shifts?)? in the next 14 "
                     r"days|No volunteer spots short in the next 14 days)", said)
    assert team_home.NEVER_NAMED in [c.value for c in at.caption]
    # One filter by how soon, opening on Today and Tomorrow; the old window control is gone.
    assert set(at.session_state[team_home.SOON_KEY]) == set(seats.SOON_FIRST)
    assert not [s for s in at.get("segmented_control") if getattr(s, "key", None) == team_home.WINDOW_KEY]
    assert "Offer a spot" not in " ".join(b.label for b in at.button)
    at.button(key="home_vt_all").click().run()
    assert errors(at) == []
    assert set(at.session_state[team_home.SOON_KEY]) == set(seats.SOON)
    offer = next(b for b in at.button if str(b.key or "").startswith("vt-offer-"))
    offer.click().run()
    assert errors(at) == []
    need = at.session_state[team_home.OFFER]
    assert need["kind"] == "volunteers" and need["event_id"]
    # The pop-up's heading names the booking.
    title = sample_snapshot.events.set_index("event_id").loc[need["event_id"], "title"]
    heads = [re.sub(r"<[^>]+>", "", m.value) for m in at.markdown if "<h3" in m.value]
    assert any(str(title).split(" ")[0] in h for h in heads)
    # Offered there: the row says "Offered" afterwards.
    go = next(b for b in at.button if str(b.key or "").startswith("offer-") and str(b.key).endswith("-go"))
    go.click().run()
    at.session_state[team_home.OFFER] = None  # the pop-up closed
    at.run()
    assert errors(at) == []
    assert "<p class='rb-vt-step'>Offered</p>" in [m.value for m in at.markdown]


def test_no_volunteer_is_named_on_the_board(sample_snapshot):
    at = _page()
    staff = sample_snapshot.staff
    vols = staff[staff["role"] == "volunteer"]["name"].astype(str)
    assert len(vols) > 3
    shown = _plain(at) + " ".join(b.label for b in at.button)
    for name in vols:
        assert name not in shown and people.short_name(name) not in shown, name
