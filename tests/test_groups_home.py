"""Group reservations' Home: the groups day (views/groups_home.py), and home.render sending each role to its Home.

Invented bookings for the rows; the pages run in sample mode with data/raw/ pointed at an empty folder and the clock
pinned. Sample groups are never named here."""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, ui
from roundup.views import groups_home, home

from .conftest import ev, events, staff_df, person
from .test_pages import errors, h1s, helps, open_as
from .test_todo import NOW, TODAY, context, fresh

GROUPS = "Group reservations"
DAY = date(2026, 12, 16)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _ctx(*rows):
    return context(fresh(), GROUPS, evs=events(*rows), staff=staff_df(person("pat-ember")))


# ---------------------------------------------------------------------------
# The rows (invented)
# ---------------------------------------------------------------------------
def test_one_row_per_group_with_its_people_plan_rooms_and_status():
    d = DAY.isoformat()
    ctx = _ctx(
        ev("IC - Scout Troop", start=f"{d} 10:30", end=f"{d} 11:45", rooms=["The Hub"], booked=12, event_id="ic"),
        ev("TB - Scout Troop", start=f"{d} 12:45", end=f"{d} 14:00", rooms=["Hub Conference Room"], event_id="tb"),
        ev("AR - Therapy Group", start=f"{d} 12:45", end=f"{d} 14:00", rooms=["MPR2"], status="hold",
           event_id="ar"),
        ev("TB - Adult Day Program", start=f"{d} 00:00", end="2026-12-17 00:00", all_day=True, status="estimate",
           booked=30, event_type="day group", event_id="est"),
    )
    rows = {r["name"]: r for r in groups_home.group_rows(ctx, DAY)}
    troop = rows["Scout Troop"]
    assert troop["ids"] == ["ic", "tb"] and troop["people"] == "12" and troop["status"] == "confirmed"
    assert [t for t, _ in troop["today"]] == ["10:30 AM", "12:45 PM"]
    assert troop["rooms"] == ["The Hub", "Hub Conference Room"]
    assert rows["Therapy Group"]["status"] == "hold"
    assert rows["Adult Day Program"]["people"] == "about 30" and rows["Adult Day Program"]["status"] == "estimate"
    page = groups_home.table_html(list(rows.values()), DAY, DAY)
    assert "rb-gh-ok'>Confirmed</span>" in page and "\u2713" not in page  # one mark per meaning: no check here
    assert "rb-gh-held" in page and "On hold" in page and "starts today" in page and "Follow up" in page
    assert page.count("data-rb-open") == 3 + 2  # each name, and Follow up on the two not confirmed
    # Never a contact or a price.
    assert not re.search(r"@|\$|phone|email|price", page, flags=re.I)
    # The plan column says "Today" only on today; on another day it names the day shown (cp3a #7, in the words
    # groups_home.columns gives Groups & holds' week too: "Tomorrow", else the weekday).
    assert "<th scope='col'>Today</th>" in page and "data-label='Today'" in page
    later = groups_home.table_html(list(rows.values()), DAY, DAY - timedelta(days=2))
    day = f"{DAY:%a}"
    assert ">Today<" not in later and f"<th scope='col'>{day}</th>" in later and f"data-label='{day}'" in later


def test_the_count_line_and_the_holds_words():
    d = DAY.isoformat()
    ctx = _ctx(
        ev("IC - Scout Troop", start=f"{d} 10:30", end=f"{d} 11:45", event_id="ic"),
        ev("FTB - Scout Troop", start="2026-12-21 12:45", end="2026-12-21 14:00", status="hold", event_id="h1"),
        ev("NS - Transition Program", start="2026-12-17 09:00", end="2026-12-17 10:15", status="request",
           event_id="h2"),
    )
    held = groups_home.holds(ctx, DAY)
    parts = groups_home.count_parts(ctx, DAY, groups_home.group_rows(ctx, DAY), held)
    assert [p["words"] for p in parts] == ["1 group", "2 holds to follow up, the first tomorrow"]
    assert parts[1]["ids"] == ["h2", "h1"]  # soonest first
    # One hold, one wording (holds.words, as Groups & holds' Holds tab says it): how long it has stood (unknown
    # here: no Date Scheduled line and no last change), then how soon it starts; whose and when on its own line.
    assert groups_home.hold_words(held.iloc[1], DAY) == "\u25d0 On hold · starts in 5 days"
    assert groups_home.hold_what(held.iloc[1]) == "Scout Troop · Mon Dec 21, 12:45 PM"
    assert groups_home.hold_row(held.iloc[1], DAY)["next_step"] == "Confirm or release it on its Outlook calendar"
    assert groups_home.starts_words(DAY, DAY) == "starts today"


def test_home_holds_take_holds_order_and_words_with_the_age_from_date_scheduled():
    """Home's Holds to follow up keeps To do's window (todo.on_hold) and takes holds.order: within the 14 days every
    hold is soon, so soonest first; a hold's age comes from its Date Scheduled line."""
    ctx = _ctx(
        ev("FTB - Scout Troop", start="2026-12-26 12:45", end="2026-12-26 14:00", status="hold", event_id="late",
           notes="Date Scheduled: 11/16/2026"),
        ev("NS - Transition Program", start="2026-12-18 09:00", end="2026-12-18 10:15", status="hold", event_id="soon",
           notes="Staff: Rowan | Date Scheduled: 12/14/2026"),
        ev("AR - Far Group", start="2027-01-20 09:00", end="2027-01-20 10:15", status="hold", event_id="far"),
    )
    held = groups_home.holds(ctx, DAY)
    assert list(held["event_id"]) == ["soon", "late"]  # the one 35 days out is past To do's window
    assert groups_home.hold_words(held.iloc[0], DAY) == "\u25d0 On hold 2 days · starts in 2 days"
    assert groups_home.hold_words(held.iloc[1], DAY) == "\u25d0 On hold 30 days · starts in 10 days"
    # The groups table on the hold's own day says the same words.
    rows = groups_home.group_rows(ctx, date(2026, 12, 26))
    page = groups_home.table_html(rows, date(2026, 12, 26), DAY)
    plain = html.unescape(page).replace(ui.NBSP, " ").replace("\u2060", "")
    assert "On hold 30 days · starts in 10 days" in plain


def test_the_third_column_names_the_day_shown():
    assert groups_home.columns(DAY, DAY)[2] == "Today"
    assert groups_home.columns(date(2026, 12, 17), DAY)[2] == "Tomorrow"
    assert groups_home.columns(date(2026, 12, 19), DAY)[2] == "Sat"
    page = groups_home.table_html([], date(2026, 12, 19), DAY)
    assert "<th scope='col'>Sat</th>" in page and ">Today<" not in page


def test_a_lodge_stay_takes_the_group_and_head_count_from_the_plans_wording(monkeypatch):
    """Lodge's one wording (programs.stay_words, the lodge-boards package): where the Big Picture plan names one group
    that night, the stay is that group's, with its guests; a stay it can't name stays out of the groups."""
    from roundup.views import programs
    d = DAY.isoformat()
    stay = ev("Lodge Room 202 · Program", start=f"{d} 00:00", end="2026-12-18 00:00", all_day=True,
              event_type="lodge stay", rooms=["Lodge Room 202"], source="lodge", department="Lodge", event_id="stay",
              code="")
    other = ev("Lodge Room 203 · Non-Program", start=f"{d} 00:00", end="2026-12-17 00:00", all_day=True,
               event_type="lodge stay", rooms=["Lodge Room 203"], source="lodge", department="Lodge",
               event_id="guest", code="")
    troop = ev("IC - Ski Club", start=f"{d} 10:30", end=f"{d} 11:45", event_id="ic")
    words = {"stay": "Ski Club · 5 guests", "guest": "Guest"}
    monkeypatch.setattr(programs, "stay_words", lambda s, plan: words[s["event_id"]], raising=False)
    rows = {r["name"]: r for r in groups_home.group_rows(_ctx(troop, stay, other), DAY)}
    assert set(rows) == {"Ski Club"}
    assert rows["Ski Club"]["stay"] == "Lodge · 1 room · 2 nights · 5 guests"
    # A group at the lodge with nothing else booked that day gets its own row, named from the plan.
    rows = {r["name"]: r for r in groups_home.group_rows(_ctx(stay, other), DAY)}
    assert set(rows) == {"Ski Club"} and rows["Ski Club"]["people"] == "5"
    assert rows["Ski Club"]["today"] == [("All day", "Lodge stay")]
    # Without the wording (before lodge-boards lands) a stay names a group only by its own title, as before.
    monkeypatch.delattr(programs, "stay_words", raising=False)
    assert groups_home.group_rows(_ctx(stay, other), DAY) == []


# ---------------------------------------------------------------------------
# (c) The page, as Group reservations
# ---------------------------------------------------------------------------
def test_group_reservations_home_is_the_groups_day(monkeypatch):
    at = open_as(monkeypatch, "home", GROUPS, {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert len(h1s(at)) == 1 and helps(at) == 1
    assert any("Groups today:" in str(m.value) for m in at.markdown)
    counts = [b for b in at.button if str(b.key or "").startswith(groups_home.COUNT_KEY)]
    said = " ".join(b.label.replace(ui.NBSP, " ") for b in counts)
    assert re.search(r"\d+ groups? · \d+ holds? to follow up", said), said
    [table] = [str(m.value) for m in at.markdown if "rb-gh" in str(m.value) and "<table" in str(m.value)]
    assert "rb-gh-ok'>Confirmed</span>" in table and "\u2713</span>Confirmed" not in table  # the sample's confirmed
    assert "Holds to follow up" in " ".join(str(m.value) for m in at.markdown)
    assert "Open times for groups" in [str(p.proto.label) for p in at.get("page_link")]
    assert not [b for b in at.button if str(b.key or "").startswith("rb_kpi_")]
    page = " ".join(str(m.value) for m in at.markdown)
    assert not re.search(r"\$\d|price|email|phone number", page, flags=re.I)


def test_an_on_hold_group_is_striped_with_follow_up(monkeypatch, sample_snapshot):
    """The sample's first hold coming up: on its day the group's status is striped, with Follow up."""
    held = groups_home.todo.on_hold(sample_snapshot.events, TODAY)
    groups = held[held["event_type"].isin(C.GROUP_EVENT_TYPES)]
    if groups.empty:
        pytest.skip("No group on hold in the sample's next two weeks")
    day = pd.Timestamp(groups.iloc[0]["start"]).date()
    at = open_as(monkeypatch, "home", GROUPS, {"day": day.isoformat()})
    assert errors(at) == []
    [table] = [str(m.value) for m in at.markdown if "rb-gh" in str(m.value) and "<table" in str(m.value)]
    assert "rb-gh-held" in table and ("On hold" in table or "Requested" in table) and "Follow up" in table
    follow = [b for b in at.button if str(b.key or "").startswith("groups-hold-")]
    assert follow
    follow[0].click().run()
    assert errors(at) == [] and at.session_state["_rb_dialog"]["ids"]


# ---------------------------------------------------------------------------
# (d) home.render sends each role to its Home; (e) the volunteer team's frame
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role, where", [
    ("Staff member", "my_day"), ("Volunteer", "volunteer_day"), ("Program manager", "manager_home"),
    ("Leadership", "manager_home"), ("Lodge & operations", "lodge_home"), ("Group reservations", "groups_home"),
    ("Volunteer team", "team_frame")])
def test_home_sends_each_role_to_its_own_home(monkeypatch, role, where):
    from roundup.views import groups_home as g, lodge_home, manager_home, my_day, volunteer_day
    seen: list[str] = []
    for name, mod in (("my_day", my_day), ("volunteer_day", volunteer_day), ("manager_home", manager_home),
                      ("lodge_home", lodge_home), ("groups_home", g)):
        monkeypatch.setattr(mod, "render", lambda ctx, n=name: seen.append(n))
    monkeypatch.setattr(home, "_team_frame", lambda ctx: seen.append("team_frame"))
    ctx = context(fresh(), role, evs=events(ev()), staff=staff_df(person("pat-ember")))
    home.render(ctx)
    assert seen == [where]


def test_the_volunteer_teams_home_is_its_urgent_spots_and_coverage_board_and_nothing_else(monkeypatch):
    """Wave 23: the title row, Urgent spots to offer and the coverage board (team_home.top), then only "Changed since
    you looked (N)", folded, when something changed: no To do, On duty or Availability (Team availability and Open
    needs have them)."""
    from roundup.views import team_home
    order: list[str] = []
    monkeypatch.setattr(team_home, "_draw", lambda ctx, day: order.append("urgent"))
    at = open_as(monkeypatch, "home", "Volunteer team", {"day": TODAY.isoformat()})
    assert errors(at) == []
    assert order == ["urgent"]
    assert len(h1s(at)) == 1 and helps(at) == 1
    assert not [b for b in at.button if str(b.key or "").startswith("rb_kpi_")]  # no tiles
    page = " ".join(str(m.value) for m in at.main.markdown)
    for gone in (">To do<", "On duty", "Shifts you offered", ">Availability<"):
        assert gone not in page, gone
    assert all(e.label.startswith("Changed since you looked (") for e in at.main.expander)


def test_the_groups_table_turns_to_cards_where_five_columns_do_not_fit():
    """A tablet with extra-large text: the table sits in its own container and becomes a card per group when it is
    narrower than five columns need, never a table cut off at its side (no cell forced wider than it needs)."""
    assert "container:rb-gh / inline-size" in groups_home.CSS and "@container rb-gh (max-width: 40rem)" in groups_home.CSS
    assert "min-width" not in groups_home.CSS
    html_ = groups_home.table_html([], TODAY, TODAY)
    assert html_.startswith("<div class='rb-gh-box'><div class='rb-board-wrap rb-gh'") and html_.endswith("</div></div>")
