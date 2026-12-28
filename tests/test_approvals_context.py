"""Approvals in context (roundup/approvals.py, Team availability's To approve): what a yes leaves uncovered, a
suggested answer, "Approve the N that are clear", the done line, the volunteer team's tabs and Coverage's start
and By person.

Invented people and events only. The pages run in sample mode with data/raw/ pointed at an empty folder, and
Utah's clock is pinned, so nothing depends on the real time of day."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import approvals, avail, data, people, planning, ui, words
from roundup import config as C
from roundup.store import Store

from .conftest import ev, events, person, staff_df
from .test_pages import RUNNER, errors

PM, STAFF, LEAD = "Program manager", "Staff member", "Leadership"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning, inside the sample's dates
TODAY = NOW.date()
FAR = date(2027, 3, 1)  # past the sample's bookings: time off then leaves nothing uncovered


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def fresh() -> Store:
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def team() -> pd.DataFrame:
    return staff_df(person("ash-ridge", name="Ash Ridge"), person("bay-cedar", name="Bay Cedar"),
                    person("cy-dune", name="Cy Dune"),
                    person("dee-fern", role="volunteer", name="Dee Fern", hourly=False, department="Volunteers"))


def week() -> pd.DataFrame:
    return events(
        ev("AR - Morning Group", start="2026-12-17 12:45", end="2026-12-17 14:00", staff=["ash-ridge"],
           event_id="alone"),
        ev("AR - Pair Group", start="2026-12-17 09:00", end="2026-12-17 10:00", staff=["ash-ridge", "bay-cedar"],
           event_id="pair"),
        ev("Intern Support Shift", start="2026-12-17 14:15", end="2026-12-17 16:00", staff=["ash-ridge"],
           event_type="staff shift", program_code="", event_id="shift"),
        ev("AR - Helped Group", start="2026-12-18 10:00", end="2026-12-18 11:00", staff=["cy-dune", "dee-fern"],
           staff_roles=["instructor", "volunteer"], event_id="helped"))


def ask_off(db: Store, sid: str, day: date, start: str | None = None, end: str | None = None) -> int:
    return db.propose_availability(STAFF, sid, sid, "Time off", "availability_exceptions", day=day, kind="off",
                                   start_time=start, end_time=end)


def items_of(db: Store, staff: pd.DataFrame, programs=()) -> list[approvals.Item]:
    return approvals.items(avail.waiting(planning.Plans.from_store(db), staff, programs))


def effect(db: Store, it: approvals.Item, evs: pd.DataFrame | None = None, staff=None) -> approvals.Effect:
    staff = team() if staff is None else staff
    plans = planning.Plans.from_store(db)
    return approvals.effect_of(it, planning.merge(week() if evs is None else evs, plans, staff), plans, staff,
                               today=TODAY)


# ---------------------------------------------------------------------------
# a, b: what a yes does and the suggested answer (pure)
# ---------------------------------------------------------------------------
def test_time_off_over_a_lesson_only_they_teach_leaves_it_without_an_instructor():
    db = fresh()
    ask_off(db, "ash-ridge", date(2026, 12, 17))
    [it] = items_of(db, team())
    eff = effect(db, it)
    title = words.title(week().set_index("event_id").loc["alone"].to_dict())
    assert f"Leaves {title}, Thu 12:45 PM, without an instructor" in eff.uncovered
    assert "Leaves Intern Support Shift, Thu 2:15 PM, one staff short" in eff.uncovered
    assert "alone" in eff.event_ids and "shift" in eff.event_ids
    # The group two teach still has Bay: one staff short, never "without an instructor".
    assert not [x for x in eff.uncovered if "Pair Group" in x and "without an instructor" in x]
    assert approvals.what(it) == "Time off, Thu Dec 17"
    assert approvals.said(it, "Ash R.") == "Ash R.'s time off, Thu Dec 17"


def test_time_off_on_a_day_gone_by_leaves_nothing_to_cover():
    db = fresh()
    ask_off(db, "ash-ridge", date(2026, 12, 17))
    [it] = items_of(db, team())
    staff, plans = team(), planning.Plans.from_store(db)
    merged = planning.merge(week(), plans, staff)
    later = approvals.effect_of(it, merged, plans, staff, today=date(2026, 12, 18))
    assert later.uncovered == [] and later.event_ids == []
    assert approvals.suggestion(later)[0] == "clear"


def test_part_of_a_day_counts_only_its_hours_and_a_volunteer_is_never_the_one_left():
    db = fresh()
    ask_off(db, "ash-ridge", date(2026, 12, 17), "08:00", "11:00")  # the pair group only
    ask_off(db, "cy-dune", date(2026, 12, 18))  # a volunteer helps, but no instructor is left
    found = {it.staff_id: it for it in items_of(db, team())}
    morning = effect(db, found["ash-ridge"])
    assert not [x for x in morning.uncovered if "Morning Group" in x or "Intern Support" in x]
    assert approvals.what(found["ash-ridge"]) == "Time off, Thu Dec 17, 8:00 AM–11:00 AM"
    helped = effect(db, found["cy-dune"])
    assert [x for x in helped.uncovered if "Helped Group" in x and "without an instructor" in x]


def test_others_off_that_day_is_a_note_that_needs_nobody():
    db = fresh()
    for sid in ("bay-cedar", "cy-dune"):
        rid = ask_off(db, sid, FAR)
        db.decide("availability_exceptions", rid, PM, True, "Approved")
    ask_off(db, "ash-ridge", FAR)
    [it] = items_of(db, team())
    eff = effect(db, it)
    assert eff.uncovered == [] and eff.notes == ["2 others off that day"]
    assert approvals.suggestion(eff) == ("clear", "Fine to approve: nothing else needs them")


def test_the_suggestion_is_fine_to_approve_or_approve_then_find_cover():
    assert approvals.suggestion([]) == ("clear", "Fine to approve: nothing else needs them")
    assert approvals.suggestion(["Leaves Archery, Thu 12:45 PM, without an instructor"]) == \
        ("cover", "Approve, then find cover")
    assert approvals.suggestion(approvals.Effect()) == ("clear", approvals.SUGGESTIONS["clear"])
    assert approvals.suggestion(approvals.Effect(uncovered=["x"], event_ids=["e"]))[0] == "cover"


def test_a_week_with_fewer_hours_says_which_and_clear_ones_picks_the_easy_ones():
    db = fresh()
    week_ = [(wd, "08:00", "20:00") for wd in range(7)]
    db.submit_availability(PM, "", "bay-cedar", spans=week_, off_days=[], effective_from=date(2026, 12, 14))
    fewer = [(wd, "08:00", "20:00") for wd in (0, 2, 4, 5, 6)] + [(1, "08:00", "12:00"), (3, "08:00", "12:00")]
    db.submit_availability(STAFF, "bay-cedar", "bay-cedar", spans=fewer, off_days=[], effective_from=date(2027, 1, 4),
                           summary="Fewer hours")
    ask_off(db, "ash-ridge", date(2026, 12, 17))  # leaves a lesson uncovered
    ask_off(db, "cy-dune", FAR)  # nothing booked: clear
    found = items_of(db, team())
    plans = planning.Plans.from_store(db)
    merged = planning.merge(week(), plans, team())
    by = {it.staff_id: it for it in found}
    eff = approvals.effect_of(by["bay-cedar"], merged, plans, team(), today=TODAY)
    assert eff.notes == ["Fewer hours than their usual week: Tue and Thu afternoons and evenings"]
    assert eff.uncovered == []
    clear = approvals.clear_ones(found, merged, plans, team(), today=TODAY)
    assert clear == [by["bay-cedar"].id, by["cy-dune"].id]
    # Grouped as the page lists them, and every item is one avail.waiting counts.
    groups = approvals.grouped(avail.waiting(plans, team(), []))
    assert [h for _, h, _ in groups] == ["Availability answers · 1", "Time off · 2"]
    assert sum(len(its) for _, _, its in groups) == avail.to_approve(avail.waiting(plans, team(), []))


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def run_as(monkeypatch, role: str, state: dict | None = None, query: dict | None = None) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "team")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    for k, v in (state or {}).items():
        at.session_state[k] = v
    for k, v in (query or {}).items():
        at.query_params[k] = v
    at.run()
    return at


def page_store(at: AppTest) -> Store:
    return at.session_state["_rb_store_sample"]


def plain(text: str) -> str:
    text = re.sub(r"<span class=['\"]rb-ms[^>]*>[^<]*</span>", "", str(text))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\u00a0", " ").replace("\u2060", "").split())


def quiet_program(staff: pd.DataFrame, db: Store | None = None) -> tuple[str, list[str]]:
    """A program none of the sample's waiting rows belong to (its store seed's), and two of its staff (never
    volunteers)."""
    db = db or Store.open("sample")
    waiting = {r["staff_id"] for k in avail.APPROVALS
               for _, r in avail.pending(planning.Plans.from_store(db))[k]}
    busy = set(staff.loc[staff["staff_id"].isin(waiting), "department"])
    work = staff[(staff["role"] != "volunteer") & (staff["department"] != C.UNASSIGNED)
                 & (staff["department"] != "Volunteers")]
    for dept, grp in work.groupby("department"):
        if dept not in busy and len(grp) >= 2:
            return dept, list(grp.sort_values("staff_id")["staff_id"][:2])
    raise AssertionError("no quiet program in the sample")


def tab_labels(at: AppTest) -> list[str]:
    return [t.label for t in at.tabs]


def test_to_approve_groups_what_waits_and_its_total_is_the_one_count(monkeypatch):
    at = run_as(monkeypatch, PM, query={"tab": "approve"})
    assert errors(at) == []
    db, staff = page_store(at), data.load_snapshot("sample").staff
    progs = list(at.session_state[ui.MY_PROGRAMS_KEY])
    inside = staff[(staff["role"] != "volunteer") & staff["department"].isin(progs)].sort_values("staff_id")
    ask_off(db, inside.iloc[0]["staff_id"], FAR)
    ask_off(db, inside.iloc[-1]["staff_id"], FAR + timedelta(days=1))
    at.run()
    assert errors(at) == []
    found = avail.waiting(planning.Plans.from_store(db), staff, progs)
    n = avail.to_approve(found)
    assert f"To approve ({n})" in tab_labels(at) and tab_labels(at)[1:] == ["Coverage", "Requests"]
    heads = [plain(m.value) for m in at.markdown if "<h3" in m.value]
    for kind, head, its in approvals.grouped(found):
        assert head in heads, (head, heads)
    assert f"Time off · {len(found['time_off'])}" in heads
    rows = [m.value for m in at.markdown if "rb-appr-head" in m.value]
    assert len(rows) == n  # each waiting item once: the menu's number
    # Each says what a yes does and suggests an answer, with the Requested mark.
    for r in rows:
        words_ = plain(r)
        assert "Requested" in words_ and "hourglass_top" in r
        assert ("Fine to approve: nothing else needs them" in words_) != ("Approve, then find cover" in words_)
    assert not [r for r in rows if "reason" in plain(r).lower()]


def test_approve_the_clear_ones_approves_exactly_those(monkeypatch):
    staff = data.load_snapshot("sample").staff
    dept, (a, b) = quiet_program(staff)
    at = run_as(monkeypatch, PM, state={ui.MY_PROGRAMS_KEY: [dept]}, query={"tab": "approve"})
    db = page_store(at)
    one, two = ask_off(db, a, FAR), ask_off(db, b, FAR + timedelta(days=2))
    snap = data.load_snapshot("sample")
    evs = snap.events[(snap.events["start"] > pd.Timestamp(NOW)) & ~snap.events["all_day"].astype(bool)
                      & snap.events["event_type"].isin(C.PROGRAM_EVENT_TYPES)
                      & snap.events["staff"].apply(lambda s: len(s) == 1 and s[0] in (a, b))].sort_values("start")
    short = None
    if not evs.empty:  # a third: over a lesson only they teach, so not clear
        lesson = evs.iloc[0]
        short = ask_off(db, lesson["staff"][0], lesson["start"].date())
    at.run()
    assert errors(at) == []
    bulk = at.button(key="team_ap_clear")
    assert bulk.label == "Approve the 2 that are clear"
    bulk.click().run()
    assert errors(at) == []
    assert [db.get("availability_exceptions", i)["status"] for i in (one, two)] == ["approved", "approved"]
    if short is not None:
        assert db.get("availability_exceptions", short)["status"] == "proposed"
    said = [plain(m.value) for m in at.markdown if "rb-done" in m.value]
    names = [people.short_name(staff.set_index("staff_id").loc[s, "name"]) for s in (a, b)]
    assert said == [f"Approved the 2 that were clear: {names[0]}'s time off, {FAR:%a %b} {FAR.day} and "
                    f"{names[1]}'s time off, {FAR + timedelta(days=2):%a %b} {(FAR + timedelta(days=2)).day}"]
    assert not [x for x in at.button if x.key == "team_ap_clear"]  # nothing clear is left to approve at once


def test_the_done_line_names_whose_and_which_day_never_a_reason_and_undo_takes_it_back(monkeypatch):
    staff = data.load_snapshot("sample").staff
    dept, (a, _) = quiet_program(staff)
    at = run_as(monkeypatch, PM, state={ui.MY_PROGRAMS_KEY: [dept]}, query={"tab": "approve"})
    db = page_store(at)
    rid = ask_off(db, a, FAR)
    at.run()
    assert errors(at) == []
    keys = {ui.wkey("team-pend", "ok", "availability_exceptions", rid, n) for n in range(40)}
    [ok] = [x for x in at.button if x.key in keys]
    ok.click().run()
    assert errors(at) == []
    assert db.get("availability_exceptions", rid)["status"] == "approved"
    name = people.short_name(staff.set_index("staff_id").loc[a, "name"])
    said = [plain(m.value) for m in at.markdown if "rb-done" in m.value]
    assert said == [f"Approved: {name}'s time off, {FAR:%a %b} {FAR.day}"]
    assert not [s for s in said if "reason" in s.lower()]
    assert str(at.session_state["team_tabs"]).startswith("To approve")  # the tab stays open as its count changes
    assert any(str(p.proto.label).replace("\u00a0", " ") == f"{name}'s week" for p in at.get("page_link"))
    [undo] = [x for x in at.button if x.label == "Undo"]
    undo.click().run()
    assert errors(at) == []
    assert db.get("availability_exceptions", rid)["status"] == "proposed"
    assert db.rows("audit_log").iloc[-1]["summary"].startswith("Undone: ")


def test_the_volunteer_team_opens_on_requests_and_has_no_to_approve(monkeypatch):
    at = run_as(monkeypatch, "Volunteer team")
    assert errors(at) == []
    assert tab_labels(at) == ["Requests", "Coverage"]
    assert at.session_state["team_tabs"] == "Requests"
    cards = [plain(m.value) for m in at.markdown if "rb-progress" in m.value]
    assert cards and all(re.search(r"\d+ of \d+ answered", c) for c in cards)
    staff = data.load_snapshot("sample").staff
    for v in staff.loc[staff["role"] == "volunteer"].to_dict("records"):
        assert not [c for c in cards if str(v["name"]) in c]


def test_requests_count_answers_and_volunteers_are_counted_never_named():
    from roundup.views import team_availability as ta
    assert ta.answered_words({"total": 11, "sent": 6, "waiting": 2, "missing": 3}) == "8 of 11 answered"
    assert ta.reminder_words(5) == ("5 volunteers haven't answered yet: the volunteer team reminds them from "
                                    "HandsOn Connect.")
    assert ta.reminder_words(1).startswith("1 volunteer hasn't answered yet")
    to_team = ta.reminder_words(5, team=True)  # the volunteer team sends it: what to do
    assert to_team.startswith("5 volunteers haven't answered yet.")
    assert "send the reminder to every volunteer from HandsOn Connect" in to_team
    assert ta.short_words(0) == "! Nobody free" and ta.short_words(1) == "! Only 1 free"
    assert ta.short_words(3) == "" and "⚠" not in ta.short_words(1)  # a shortage is "!", never a conflict's mark


def test_coverage_starts_on_this_weeks_monday_and_by_person_holds_the_weekly_hours(monkeypatch):
    at = run_as(monkeypatch, PM, state={"team_tabs": "Coverage"})
    db = page_store(at)
    reqs = db.rows("availability_requests")
    for r in reqs[reqs["status"] == "open"].to_dict("records"):  # no open request: nothing moves the start
        db.update("availability_requests", int(r["id"]), PM, "Closed", status="closed")
    progs = list(at.session_state[ui.MY_PROGRAMS_KEY])
    staff = data.load_snapshot("sample").staff
    inside = staff[(staff["role"] != "volunteer") & staff["department"].isin(progs)].sort_values("staff_id")
    db.submit_availability(PM, "", inside.iloc[0]["staff_id"], spans=[(wd, "08:00", "20:00") for wd in range(7)],
                           off_days=[], effective_from=TODAY - timedelta(days=30))
    at.run()
    assert errors(at) == []
    [board] = [m.value for m in at.markdown if "rb-cov" in m.value and "<table" in m.value]
    days = re.findall(r"<th scope='row' class='rb-name'>([^<]+)</th>", board)
    monday = TODAY - timedelta(days=TODAY.weekday())
    assert days[0] == f"{monday:%a %b} {monday.day}" and len(days) == 14
    at.segmented_control(key="team_cov_view").set_value("By person").run()
    assert errors(at) == []
    grids = [m.value for m in at.markdown if "aria-label=\"Weekly hours on file\"" in m.value]
    assert len(grids) == 1 and "<table" in grids[0]  # HTML that wraps, never a canvas that cuts its words
    name = staff.set_index("staff_id").loc[inside.iloc[0]["staff_id"], "name"]
    assert html.escape(ui.keep_together(name)) in grids[0] and "On file" in grids[0]
    assert any(f"of {len(inside)}" in plain(c.value) and "weekly hours on file" in plain(c.value)
               for c in at.caption)


# ---------------------------------------------------------------------------
# Wave 18, L9: Home's To approve says what a yes does, approves the clear ones at once and finds cover in place
# ---------------------------------------------------------------------------
def _alone_on_a_lesson(staff: pd.DataFrame) -> tuple[str, str, str]:
    """(program, staff id, event id): a lesson still to come that only one staff member teaches, in a program none of
    the seed's waiting rows belong to (so its time off is among the first To approve lists), from the sample."""
    seed = planning.Plans.from_store(Store.open("sample"))
    waiting = {r["staff_id"] for k in avail.APPROVALS for _, r in avail.pending(seed)[k]}
    busy = set(staff.loc[staff["staff_id"].isin(waiting), "department"])
    workers = staff[staff["role"] != "volunteer"].set_index("staff_id")
    snap = data.load_snapshot("sample")
    evs = snap.events[(snap.events["start"] > pd.Timestamp(NOW))
                      & (snap.events["start"] < pd.Timestamp(NOW) + pd.Timedelta(days=7))
                      & ~snap.events["all_day"].astype(bool)
                      & snap.events["event_type"].isin(C.PROGRAM_EVENT_TYPES)
                      & (snap.events["status"] != "cancelled")
                      & snap.events["staff"].apply(lambda s: len(s) == 1)].sort_values("start")
    for e in evs.to_dict("records"):
        sid = str(e["staff"][0])
        if sid not in workers.index:
            continue
        dept = str(workers.loc[sid, "department"])
        if dept in C.DEPARTMENTS and dept not in (C.UNASSIGNED, "Volunteers") and dept not in busy:
            return dept, sid, str(e["event_id"])
    raise AssertionError("no lesson only one person teaches in a quiet program in the sample")


def run_home(monkeypatch, role: str, programs: list[str]) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "home")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    at.session_state[ui.MY_PROGRAMS_KEY] = programs
    at.query_params["day"] = TODAY.isoformat()
    at.session_state[ui.RUNS_KEY] = 1
    at.run()
    return at


def test_homes_to_approve_says_what_a_yes_does_and_finds_cover_in_place(monkeypatch):
    staff = data.load_snapshot("sample").staff
    dept, sid, eid = _alone_on_a_lesson(staff)
    others = [s for s in staff.loc[(staff["department"] == dept) & (staff["role"] != "volunteer"), "staff_id"]
              if s != sid]
    at = run_home(monkeypatch, PM, [dept])
    assert errors(at) == []
    db = page_store(at)
    lesson_day = data.load_snapshot("sample").events.set_index("event_id").loc[eid, "start"].date()
    short = ask_off(db, sid, lesson_day)  # over a lesson only they teach: not clear
    clear = [ask_off(db, s, FAR + timedelta(days=i)) for i, s in enumerate(others[:2])]  # far ahead: clear
    at.run()
    assert errors(at) == []
    rows = [plain(m.value) for m in at.markdown if "rb-appr-head" in m.value]
    assert rows and all(("Fine to approve: nothing else needs them" in r) != ("Approve, then find cover" in r)
                        for r in rows)
    assert any("Approve, then find cover" in r and "without an instructor" in r for r in rows)
    assert not [r for r in rows if "reason" in r.lower()]
    n = avail.to_approve(avail.waiting(planning.Plans.from_store(db), staff, [dept]))
    assert any(f"To approve ({n})" in plain(m.value) for m in at.markdown)  # the menu's one count, unchanged
    if len(clear) == 2:
        bulk = at.button(key="home_ap_clear_home")
        assert bulk.label == "Approve the 2 that are clear"
        bulk.click().run()
        assert errors(at) == []
        assert [db.get("availability_exceptions", i)["status"] for i in clear] == ["approved", "approved"]
        assert db.get("availability_exceptions", short)["status"] == "proposed"
    ok = at.button(key=ui.wkey("home_ap_ok", "home", "availability_exceptions", short))
    ok.click().run()
    assert errors(at) == []
    assert db.get("availability_exceptions", short)["status"] == "approved"
    said = [plain(m.value) for m in at.markdown if "rb-done" in m.value]
    assert any(s.startswith("Approved: ") for s in said)
    cover = [b for b in at.button if str(b.label).replace("\u00a0", " ").startswith("Find cover: ")]
    assert cover, "a yes that leaves the lesson short offers Find cover in place"
    cover[0].click().run()
    assert errors(at) == []
    opened = at.session_state["_rb_assign"]["event_id"]  # Fill this booking, over Home
    evs = data.load_snapshot("sample").events.set_index("event_id")
    assert opened == eid or (sid in list(evs.loc[opened, "staff"]) and evs.loc[opened, "start"].date() == lesson_day)
