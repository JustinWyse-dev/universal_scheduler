"""Open needs and Assignments show my programs; time off takes a date range; "now" is Utah's clock in sample
mode too (roundup/views/needs.py, roundup/views/assign.py).

- Open needs > Volunteers opens on My programs, and offers only My programs' spots (every program's for the
  volunteer team).
- Who's free, to a role that doesn't plan, names people only: never a colleague's hours, level or other bookings.
- Assignments: the Duties tab lists My programs' duties and says how many others it leaves out; the duty form
  opens on the program's usual kind of duty; the Horses tab is there only with Equestrian in My programs.
- Time off runs From one day To another: one row per day, no reason, the bookings it touches named first.
- Who's free opens on the next time block to start on Utah's clock, in sample mode too.

Invented data only: the committed sample, on its own dates, with the clock pinned."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, needs, planning, rules, ui
from roundup.views import assign
from roundup.views import needs as page

from .test_pages import RUNNER, errors

NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning inside the sample's weeks
TODAY = NOW.date()
PM, VT, STAFF, LEAD = "Program manager", "Volunteer team", "Staff member", "Leadership"
EQU, REC, SKI = "Equestrian", "Recreation", "Ski & Snowboard"


@pytest.fixture
def run(monkeypatch, tmp_path):
    """A page as a "View as" role, on the invented sample (data/raw/ pointed at an empty folder), at NOW."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)

    def go(role, page_="needs", state=None, query=None):
        monkeypatch.setenv("ROUNDUP_TEST_PAGE", page_)
        at = AppTest.from_file(RUNNER, default_timeout=120)
        at.session_state["view_role"] = role
        for k, v in (state or {}).items():
            at.session_state[k] = v
        for k, v in (query or {}).items():
            at.query_params[k] = v
        at.run()
        assert errors(at) == []
        return at
    return go


def _tab(at, label: str):
    return next(t for t in at.tabs if t.label == label)


def _text(node) -> str:
    return " ".join([m.value for m in node.markdown] + [c.value for c in node.caption]
                    + [i.value for i in node.info])


def _store(at):
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


def _department(sample_snapshot, event_id: str) -> str:
    return str(sample_snapshot.events.set_index("event_id").loc[event_id, "department"])


def _spot_table(at) -> pd.DataFrame:
    """The Volunteers tab's list (Wave 20: one list as seats), a row per booking (its name is a button that opens
    Details, "Equestrian · Private lesson · D.T.") or ski shift (words), with its program."""
    tab = _tab(at, "Volunteers")
    rows = []
    for b in tab.button:
        if str(b.key or "").startswith("vt-see-"):
            what = str(b.label).replace("\u00a0", " ").replace("\u2060", "").replace("\\", "")
            rows.append({"What": what, "Program": what.split(" \u00b7 ")[0]})
    for m in tab.markdown:
        if "rb-vt-what" in m.value:
            words = html.unescape(re.sub(r"<[^>]+>", "", m.value)).replace("\u00a0", " ").replace("\u2060", "")
            rows.append({"What": words, "Program": SKI})
    return pd.DataFrame(rows, columns=["What", "Program"])


EVERY_ROW = {"needs_vol_soon": ["Today", "Tomorrow", "In 2 to 7 days", "Later"]}  # How soon: every row
STEPS = ("needs-vol-ask-", "needs-vol-offer-", "needs-vol-up-")  # a row's own next step (needs._vol_step)


# ---------------------------------------------------------------------------
# Open needs > Volunteers
# ---------------------------------------------------------------------------
def test_a_recreation_managers_volunteers_tab_shows_recreation_and_offers_nothing_else(run, sample_snapshot):
    """The audit: a Recreation-only manager's Volunteers tab listed only Equestrian spots and offered to post
    them. The sample's spots in the next two weeks are Equestrian and Ski & Snowboard."""
    at = run(PM, state={ui.MY_PROGRAMS_KEY: [REC], **EVERY_ROW})
    tab = _tab(at, "Volunteers")
    assert at.selectbox(key="needs_vol_dept").value == REC
    assert _spot_table(at).empty
    assert html.escape("No volunteer spots to fill in Recreation then.") in _text(tab)
    assert not [b for b in tab.button if str(b.key or "").startswith(STEPS)]  # nothing of anyone else's to offer
    assert "HandsOn Connect file for the Equestrian session sheet" not in " ".join(
        str(p.proto.label) for p in at.get("page_link"))
    # Every program: the other programs' spots are listed, still never offered from here.
    at.selectbox(key="needs_vol_dept").set_value("All programs").run()
    assert errors(at) == []
    table = _spot_table(at)
    assert set(table["Program"]) == {EQU, SKI}
    assert not [b for b in _tab(at, "Volunteers").button if str(b.key or "").startswith(STEPS)]
    assert "Spots in My programs (Recreation) can be asked for here; the volunteer team decides on the rest." in _text(
        _tab(at, "Volunteers"))


def test_an_equestrian_manager_offers_only_equestrian_spots_and_the_volunteer_team_every_one(run, sample_snapshot):
    at = run(PM, state={ui.MY_PROGRAMS_KEY: [EQU], **EVERY_ROW})
    table = _spot_table(at)
    assert not table.empty and set(table["Program"]) == {EQU}  # no ski front- or back-of-house shift
    # Each Equestrian booking's own row asks the volunteer team (Wave 20: no picker; one button a row).
    asks = [b for b in _tab(at, "Volunteers").button if str(b.key or "").startswith("needs-vol-ask-")]
    assert asks and len(asks) <= len(table) and {b.label for b in asks} == {"Ask the volunteer team"}
    assert "Ski shifts come from" not in _text(_tab(at, "Volunteers"))  # no ski shift is listed
    # The volunteer team (no programs of its own) sees and offers every program's spots.
    at = run(VT, state=EVERY_ROW)
    assert at.selectbox(key="needs_vol_dept").value == "All programs"
    table = _spot_table(at)
    assert set(table["Program"]) == {EQU, SKI}
    tab = _tab(at, "Volunteers")
    steps = [b for b in tab.button if str(b.key or "").startswith(("needs-vol-offer-", "needs-vol-up-"))]
    urgent = _text(tab).count("See Urgent spots to offer")
    assert 0 < len(steps) + urgent <= int((table["Program"] == EQU).sum())  # a ski shift is never offered here
    assert "Ski shifts come from" in _text(tab)


def test_a_spot_on_the_session_sheet_is_named_in_words(sample_snapshot):
    """The session sheet's "EAL · Sample Elementary School" reads "Equine Assisted Learning · Sample Elementary
    School" on Open needs' Volunteers tab, its picker and the offer it makes (needs.volunteer_spots names each
    title)."""
    d = date(2026, 12, 8)
    spots = needs.volunteer_spots(sample_snapshot.events, None, d, d)
    assert "Equine Assisted Learning · Sample Elementary School" in set(spots["what"])
    assert not spots["what"].str.startswith("EAL").any()


@pytest.mark.parametrize("layout", ["auto", "phone"])
def test_each_spot_asks_the_volunteer_team_on_its_own_row_in_words(run, layout):
    """Wave 20: the "Offer a spot" picker is gone (Wave 17 had made it a day, then a booking, since a select box cut
    "Private lesson · D.W. · Wed Dec 30, 3:00 PM–3:50 PM" off at 375 px): each short spot is a row (a card on a
    phone) with its own next step, and Leadership asks the volunteer team from the row. Titles are in words, never a
    code."""
    from roundup import access
    at = run(LEAD, state={ui.ACCESS_KEY: access.Settings(layout=layout), **EVERY_ROW})
    assert not [s for s in at.selectbox if s.key in ("needs_vol_day", "needs_vol_pick")]
    assert not [r for r in at.radio if str(r.key or "").startswith("needs_vol_one_")]
    table = _spot_table(at)
    assert not table.empty
    assert not table["What"].str.match(r"^[A-Z]{2,4}(/[A-Z]{2,4})* [·-] ").any(), list(table["What"])
    asks = [b for b in _tab(at, "Volunteers").button if str(b.key or "").startswith("needs-vol-ask-")]
    assert asks and {b.label for b in asks} == {"Ask the volunteer team"}
    asks[0].click().run()
    assert errors(at) == []


# ---------------------------------------------------------------------------
# Who's free, to a role that doesn't plan
# ---------------------------------------------------------------------------
def _rows(node) -> list[str]:
    return [m.value for m in node.markdown if "rb-todo-title" in m.value]


def _names(node) -> set[str]:
    return {html.unescape(re.sub(r"<[^>]+>", "", t)).split(" · ")[0] for v in _rows(node)
            for t in re.findall(r"<div class='rb-todo-title'>(.*?)</div>", v)}


def test_whos_free_names_people_only_for_a_staff_member_and_tells_them_when_theyre_free(run, sample_snapshot):
    at = run(STAFF)
    tab = _tab(at, "Who's free")
    rows = _rows(tab)
    assert rows, "the sample has people free at 9:00 AM on Dec 16"
    shown = " ".join(rows) + _text(tab)
    for word in ("h this week", "Before:", "After:", "Usually", "Ask them first"):
        assert word not in shown, word
    assert all(("Already at work" in r) != ("Free then" in r) for r in rows)
    staff = sample_snapshot.staff[sample_snapshot.staff["role"] != "volunteer"]
    ids = dict(zip(staff["name"], staff["staff_id"]))
    free = {ids[n] for n in _names(tab)}
    # Viewing as someone on the list, they're told first; as someone who isn't, they aren't.
    for sid, told in ((sorted(free)[0], True), (sorted(set(staff["staff_id"]) - free)[0], False)):
        at.session_state["view_person"] = sid
        at.run()
        assert errors(at) == []
        assert (html.escape(page.FREE_ME) in _text(_tab(at, "Who's free"))) is told, sid
    # A program manager still gets the whole row, with an Assign button beside it.
    at = run(PM)
    assert "h this week" in " ".join(_rows(_tab(at, "Who's free")))


def test_a_person_row_for_a_role_that_doesnt_plan_says_nothing_but_the_name():
    p = {"staff_id": "pat-ember", "name": "Pat Ember", "role": "instructor", "department": REC,
         "hours_this_week": 12.5, "usual": "Usually Mon–Fri", "status": needs.BETWEEN,
         "before": "AR - Invented Class until 9:45 AM", "after": "IC - Invented Climb from 1:15 PM"}
    full = page.person_html(p, {"pat-ember": "Level 2"})
    brief = page.person_html(p, {"pat-ember": "Level 2"}, brief=True)
    assert "12.5 h this week" in full and "Level 2" in full
    assert "Pat Ember" in brief and "Free then" in brief
    for word in ("h this week", "Level 2", "Invented", "Usually", "Instructor"):
        assert word not in brief, word
    assert "Already at work" in page.person_html({**p, "status": needs.AT_WORK}, None, brief=True)


# ---------------------------------------------------------------------------
# Assignments for one program
# ---------------------------------------------------------------------------
def _duties_this_week(at) -> pd.DataFrame:
    """The store's duties from today to Sunday: Assignments > Duties' This week (counts.this_week)."""
    from roundup import counts
    d = _store(at).rows("duties")
    day = d["day"].astype(str).str[:10]
    first, last = counts.this_week(TODAY)
    return d[(day >= first.isoformat()) & (day <= last.isoformat())]


def _duty_rows(tab) -> set[int]:
    """The duties a Duties tab lists: each row has its own Details button (asgdu-open-<id>)."""
    return {int(b.key.removeprefix("asgdu-open-")) for b in tab.button if (b.key or "").startswith("asgdu-open-")}


def test_assignments_follows_my_programs_duties_kind_and_horses(run):
    at = run(PM, "assign", state={ui.MY_PROGRAMS_KEY: [REC]}, query={"tab": "duties"})
    labels = [t.label for t in at.tabs]
    # Needs someone is Open needs' now, and Horses Equestrian's own tab on Program schedules (Wave 18)
    assert "Horses" not in labels and "Needs someone" not in labels
    assert {"Your changes", "Duties"} <= set(labels) and any(x.startswith("Drafts") for x in labels)
    duties, week = _tab(at, "Duties"), _duties_this_week(at)
    ours = set(week.loc[week["department"] == REC, "id"].astype(int))
    assert ours and _duty_rows(duties) == ours
    other = int((week["department"] != REC).sum())
    assert other, "the sample plans Equestrian duties this week"
    verb = "isn't" if other == 1 else "aren't"
    assert f"{ui.plural(other, 'duty', 'duties')} in other programs {verb} shown" in _text(duties)
    assert at.selectbox(key="duty_kind").value == "opening"  # Recreation opens the building
    # Equestrian in My programs: barn chores first (its horses are on Program schedules > Equestrian > Horses).
    at = run(PM, "assign", state={ui.MY_PROGRAMS_KEY: [EQU]}, query={"tab": "duties"})
    assert "Horses" not in [t.label for t in at.tabs]
    assert at.selectbox(key="duty_kind").value == "barn"
    week = _duties_this_week(at)
    assert _duty_rows(_tab(at, "Duties")) == set(week.loc[week["department"] == EQU, "id"].astype(int))
    # Every program (none picked, or Leadership): every duty.
    at = run(PM, "assign", state={ui.MY_PROGRAMS_KEY: []}, query={"tab": "duties"})
    assert "Horses" not in [t.label for t in at.tabs]
    assert "in other programs" not in _text(_tab(at, "Duties"))
    assert _duty_rows(_tab(at, "Duties")) == set(_duties_this_week(at)["id"].astype(int))
    at = run(LEAD, "assign")
    assert "Horses" not in [t.label for t in at.tabs]


def test_the_duty_kind_follows_the_program_the_form_opens_on():
    assert assign.DUTY_KIND_FOR == {EQU: "barn", REC: "opening", "Adventure": "opening"}
    assert all(k in assign.DUTY_KINDS for k in assign.DUTY_KIND_FOR.values()) and "other" in assign.DUTY_KINDS


# ---------------------------------------------------------------------------
# Time off over a range
# ---------------------------------------------------------------------------
def _busy_staff(snapshot, first: date, last: date) -> str:
    """A staff member (not a volunteer) on a booking every one of these days."""
    act = rules.active(ui.in_range(snapshot.events, first, last))
    act = act[~act["event_type"].isin(["time off", "banner"])]
    staff = snapshot.staff[snapshot.staff["role"] != "volunteer"]
    for sid in staff.sort_values("name")["staff_id"]:
        mine = act[planning.on_mask(act, sid)]
        if not mine.empty and set(mine["start"].dt.date) >= {first, last}:
            return sid
    pytest.fail("No staff member in the sample is on bookings across these days")


def _plain(text: str) -> str:
    """HTML as read: entities, no-break spaces and word joiners as plain text."""
    return html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\u00a0", " ").replace("\u2060", "")


def _in_order(node, out=None) -> list:
    """Every element under `node`, in the order drawn."""
    out = [] if out is None else out
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        out.append(child)
        _in_order(child, out)
    return out


def test_time_off_over_three_days_asks_for_each_day_and_names_the_bookings_first(run, sample_snapshot):
    first = TODAY + timedelta(days=1)
    last = first + timedelta(days=2)
    sid = _busy_staff(sample_snapshot, first, last)
    at = run(STAFF, "my", state={"view_person": sid})
    db = _store(at)
    before = set(db.rows("availability_exceptions")["id"])
    at.date_input(key="my-o-day").set_value(first).run()
    at.date_input(key="my-o-until").set_value(last).run()
    assert errors(at) == []
    nodes = _in_order(at.main)
    [box] = [i for i, n in enumerate(nodes) if getattr(n, "type", "") == "markdown" and "rb-cover" in n.value]
    [button] = [i for i, n in enumerate(nodes) if getattr(n, "key", "") == "my-o-save"]
    assert box < button  # named before the button
    said = _plain(nodes[box].value)
    assert re.search(r"You're on \d+ bookings? in these days; a program manager will need to find cover\.", said)
    assert nodes[button].label == "Ask for time off"
    nodes[button].click().run()
    assert errors(at) == []
    rows = db.rows("availability_exceptions")
    new = rows[~rows["id"].isin(before)].sort_values("day")
    assert list(new["day"].astype(str).str[:10]) == [(first + timedelta(days=i)).isoformat() for i in range(3)]
    assert set(new["kind"]) == {"off"} and set(new["status"]) == {"proposed"} and set(new["staff_id"]) == {sid}
    assert new["start_time"].isna().all()  # all day, and no reason anywhere: the table has no column for one
    assert not {"note", "reason"} & set(rows.columns)
    assert "Asked for 3 days: your program manager will approve or decline each day." in _text(at.main)


def test_to_opens_on_from_and_a_span_is_never_longer_than_a_month():
    d = date(2026, 12, 17)
    assert assign._days(d, d) == [d]
    assert assign._days(d, d - timedelta(days=3)) == [d]  # To before From: From alone
    assert len(assign._days(d, d + timedelta(days=90))) == assign.TIME_OFF_DAYS == 31
    assert assign.time_off_done(True, 1) == "Time off added."
    assert assign.time_off_done(True, 4) == "Time off added for 4 days."
    assert assign.time_off_done(False, 1) == "Asked: your program manager will approve or decline it."


def test_the_bookings_named_are_only_the_persons_and_only_in_the_hours_off():
    """booked_in: what they're on (cancelled ones, time off and banners left out), and with hours given, only
    what overlaps them on each day."""
    from .conftest import events
    t = "2026-12-17"
    df = events(
        {"title": "AR - Morning", "start": f"{t} 09:00", "end": f"{t} 10:15", "staff": ["s-kit"], "event_id": "am"},
        {"title": "AR - Afternoon", "start": f"{t} 13:00", "end": f"{t} 14:00", "staff": ["s-kit"], "event_id": "pm"},
        {"title": "AR - Gone", "start": f"{t} 11:00", "end": f"{t} 12:00", "staff": ["s-kit"], "event_id": "x",
         "status": "cancelled"},
        {"title": "Away", "start": f"{t} 00:00", "end": f"{t} 23:59", "staff": ["s-kit"], "event_id": "off",
         "event_type": "time off"},
        {"title": "AR - Someone else", "start": f"{t} 09:00", "end": f"{t} 10:00", "staff": ["s-ash"], "event_id": "o"})
    ctx = SimpleNamespace(snap=SimpleNamespace(events=df), volunteer_ids=set(), view=SimpleNamespace(staff_id="s-kit"))
    day = [date(2026, 12, 17)]
    assert list(assign.booked_in(ctx, "s-kit", day)["event_id"]) == ["am", "pm"]
    assert list(assign.booked_in(ctx, "s-kit", day, time(8, 0), time(12, 0))["event_id"]) == ["am"]
    words = _plain(assign.cover_html(ctx, "s-kit", assign.booked_in(ctx, "s-kit", day), day, False))
    assert "You're on 2 bookings that day; a program manager will need to find cover." in words
    assert "AR - Morning" in words and "AR - Afternoon" in words
    assert assign.cover_html(ctx, "s-kit", df.iloc[0:0], day, False) == ""
    # Each time whole, a break allowed only after the range's dash (My schedule's side column is narrow), and no
    # line starts with "·".
    nb = ui.NBSP
    line = assign._booking_line({"start": pd.Timestamp(f"{t} 08:30"), "end": pd.Timestamp(f"{t} 15:30"),
                                 "title": "Ski & Snowboard shift · supervisor", "all_day": False})
    assert line == (f"Thu{nb}Dec{nb}17, 8:30{nb}AM–<wbr>3:30{nb}PM{nb}· Ski &amp; Snowboard shift{nb}· supervisor")
    assert ", all day" in assign._booking_line({"start": pd.Timestamp(t), "end": pd.Timestamp(f"{t} 23:59"),
                                                 "title": "Camp", "all_day": True})
    # The program in words, never its code (Someone called out's later days, cp3a #33).
    coded = assign._booking_line({"start": pd.Timestamp(f"{t} 09:00"), "end": pd.Timestamp(f"{t} 10:00"),
                                  "title": "IC - Sample Adult Day Program", "program_code": "IC", "all_day": False})
    assert coded.endswith(f"{nb}· Indoor Climbing{nb}· Sample Adult Day Program") and "IC - " not in coded


# ---------------------------------------------------------------------------
# Who's free opens on the next block to start, on Utah's clock in sample mode too
# ---------------------------------------------------------------------------
def test_whos_free_opens_on_the_next_block_by_utahs_clock_in_sample_mode(monkeypatch):
    wed = date(2026, 12, 9)
    ctx = SimpleNamespace(snap=SimpleNamespace(mode="sample"), default_day=wed)
    blocks = needs.time_blocks(REC)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 9, 11, 0))
    first_after = next(b["start"] for b in blocks if b["kind"] == "program" and b["start"] >= time(11, 0))
    assert page._default_time(ctx, wed, blocks) == first_after == time(12, 45)
    assert page._default_time(ctx, wed + timedelta(days=1), blocks) == blocks[0]["start"]  # another day
    # The sample showing a day other than today (following it is off): from the start of its day.
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2027, 3, 1, 11, 0))
    assert page._default_time(ctx, wed, blocks) == blocks[0]["start"]
