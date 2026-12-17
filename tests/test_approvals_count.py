"""One count of what waits for a planner's yes (avail.waiting), the same on Home's To do, Team availability,
Assignments and the page menu; Approve and Decline only for people in My programs; Coverage names the staff
behind each number (volunteers stay counts); the Assign pop-up uses ?event= once.

Invented people and events only. The pages run in sample mode with data/raw/ pointed at an empty folder,
and the clock is pinned, so nothing depends on the real time of day."""
from __future__ import annotations

import html
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import avail, data, people, planning, rules, store, todo, ui
from roundup import config as C
from roundup.store import Store

from .conftest import ev, events, person, staff_df
from .test_pages import RUNNER, errors

PM, STAFF, LEAD, VOL = "Program manager", "Staff member", "Leadership", "Volunteer"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning, inside the sample's dates
TODAY = NOW.date()
MON = date(2027, 1, 4)


def use_sample(monkeypatch, tmp_path) -> None:
    """Sample mode only (data/raw/ is an empty folder), with Utah's clock pinned to NOW."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    use_sample(monkeypatch, tmp_path)


def fresh() -> Store:
    """An empty in-memory store (no seed)."""
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def team() -> pd.DataFrame:
    return staff_df(person("ash-ridge", name="Ash Ridge"), person("bay-cedar", name="Bay Cedar"),
                    person("cy-dune", name="Cy Dune", department="Equestrian"),
                    person("dee-fern", role="volunteer", name="Dee Fern", hourly=False, department="Volunteers"))


def send_things(db: Store) -> None:
    """Ash sends a week (its day off is approved with it); Bay asks for a day off, new weekly hours and an
    extra day one at a time; Cy, in Equestrian, asks for a day off."""
    db.submit_availability(STAFF, "ash-ridge", "ash-ridge", spans=[(0, "08:00", "12:00")],
                           off_days=[date(2027, 1, 11)], effective_from=MON, summary="Mon: mornings")
    db.propose_availability(STAFF, "bay-cedar", "bay-cedar", "Time off", "availability_exceptions",
                            day=date(2027, 1, 12), kind="off")
    db.propose_availability(STAFF, "bay-cedar", "bay-cedar", "Tuesdays", "availability_patterns", weekday=1,
                            start_time="08:00", end_time="12:00", effective_from=MON)
    db.propose_availability(STAFF, "bay-cedar", "bay-cedar", "An extra day", "availability_exceptions",
                            day=date(2027, 1, 16), kind="extra", start_time="08:00", end_time="12:00")
    db.propose_availability(STAFF, "cy-dune", "cy-dune", "Time off", "availability_exceptions",
                            day=date(2027, 1, 13), kind="off")


def week() -> pd.DataFrame:
    return events(ev("AR - Morning Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["ash-ridge"],
                     event_id="rec-group"),
                  ev("HR - Sample Lesson", start="2026-12-18 10:00", end="2026-12-18 11:00", department="Equestrian",
                     event_type="session", staff=["cy-dune"], event_id="eq-lesson"))


def context(db: Store, role: str, programs=(), evs: pd.DataFrame | None = None,
            staff: pd.DataFrame | None = None) -> ui.Context:
    """What Home hands todo.items: the schedule with the store's plans in it, as `role` sees it."""
    staff = team() if staff is None else staff
    plans = planning.Plans.from_store(db)
    if not store.can(role, "publish"):
        plans = plans.published_only()
    merged = planning.merge(week() if evs is None else evs, plans, staff)
    snap = SimpleNamespace(events=merged, staff=staff, mode="sample", window=(None, None))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=ui.View(role=role, departments=list(programs)), default_day=TODAY, store=db, plans=plans)


def approve_item(found: list[todo.Todo]) -> todo.Todo | None:
    return next((t for t in found if t.key == "approve"), None)


# ---------------------------------------------------------------------------
# The count (pure)
# ---------------------------------------------------------------------------
def test_waiting_counts_each_kind_in_my_programs_only():
    db = fresh()
    send_things(db)
    plans, staff = planning.Plans.from_store(db), team()
    rec = avail.waiting(plans, staff, ["Recreation"])
    assert avail.counts(rec) == {"answers": 1, "time_off": 1, "hours": 2, "drafts": 0, "cover": 0, "pickups": 0}
    assert avail.to_approve(rec) == 4
    assert avail.label(rec) == "4 to approve: 1 availability answer, 1 time-off request and 2 changes to hours"
    assert avail.label(rec, "waiting for approval").startswith("4 waiting for approval: 1 availability answer")
    # Another program's manager counts only their own people.
    eq = avail.waiting(plans, staff, ["Equestrian"])
    assert avail.to_approve(eq) == 1 and avail.label(eq) == "1 time-off request to approve"
    assert [row["staff_id"] for _, row in eq["time_off"]] == ["cy-dune"]
    # No program picked, or Leadership (whose programs are every program): everyone's.
    assert ui.View(role=LEAD, departments=["Recreation"]).programs == []
    every = avail.waiting(plans, staff, ui.View(role=LEAD).programs)
    assert avail.counts(every)["time_off"] == 2 and avail.to_approve(every) == 5
    # Someone no longer on the staff list is on no page to approve, so they aren't counted either.
    db.propose_availability(STAFF, "gone-away", "gone-away", "Time off", "availability_exceptions",
                            day=date(2027, 1, 14), kind="off")
    assert avail.to_approve(avail.waiting(planning.Plans.from_store(db), staff, [])) == 5
    # Nothing waiting: no words at all.
    assert avail.label(avail.waiting(planning.Plans.from_store(fresh()), staff, ["Recreation"])) == ""


def test_time_off_is_counted_until_someone_decides():
    db = fresh()
    rid = db.propose_availability(STAFF, "bay-cedar", "bay-cedar", "Time off", "availability_exceptions",
                                  day=date(2027, 1, 12), kind="off")
    found = avail.waiting(planning.Plans.from_store(db), team(), ["Recreation"])
    assert avail.label(found) == "1 time-off request to approve"
    db.decide("availability_exceptions", rid, PM, True, "Approved")
    assert avail.to_approve(avail.waiting(planning.Plans.from_store(db), team(), ["Recreation"])) == 0


def test_a_manager_may_approve_only_their_programs_people():
    staff = team()
    mine = avail.team(staff, ["Recreation"])
    assert mine == {"ash-ridge", "bay-cedar"}
    assert avail.may_approve("bay-cedar", mine) and not avail.may_approve("cy-dune", mine)
    assert avail.team(staff, []) is None and avail.may_approve("cy-dune", None)  # anyone


def test_drafts_and_shifts_to_cover_count_from_today_in_my_programs():
    db, staff = fresh(), team()
    evs = events(
        ev("AR - Tomorrow Group", start="2026-12-17 09:00", end="2026-12-17 11:00",
           staff=["ash-ridge", "dee-fern"], event_id="rec-tomorrow"),
        ev("AR - Yesterday Group", start="2026-12-15 09:00", end="2026-12-15 11:00", staff=["bay-cedar"],
           event_id="rec-past"),
        ev("HR - Sample Lesson", start="2026-12-18 10:00", end="2026-12-18 11:00", department="Equestrian",
           event_type="session", staff=["cy-dune"], event_id="eq-lesson"))
    for eid, kind, value in (("rec-tomorrow", "room", "MPR1"), ("rec-past", "room", "MPR1"),
                             ("eq-lesson", "horse", "Comet")):
        db.add("assignments", PM, f"Draft on {eid}", event_id=eid, kind=kind, value=value, status="draft",
               created_by_role=PM)
    db.confirm_shift(STAFF, "ash-ridge", "ash-ridge", "rec-tomorrow", store.DECLINED)
    db.confirm_shift(STAFF, "cy-dune", "cy-dune", "eq-lesson", store.DECLINED)
    db.confirm_shift(VOL, "dee-fern", "dee-fern", "rec-tomorrow", store.DECLINED)
    db.offer_shift(PM, "rec-tomorrow", "instructor", ["bay-cedar"])

    def found(programs):
        plans = planning.Plans.from_store(db)
        return avail.waiting(plans, staff, programs, events=planning.merge(evs, plans, staff), now=NOW)

    rec = found(["Recreation"])
    assert [r["event_id"] for _, r in rec["drafts"]] == ["rec-tomorrow"]  # not yesterday's, not Equestrian's
    assert [(r["event_id"], r["staff_id"]) for r, _ in rec["cover"]] == [("rec-tomorrow", "ash-ridge")]
    assert rec["pickups"] == []  # an offered shift goes to the first who picks it up: nothing waits
    every = found([])
    assert len(every["drafts"]) == 2 and len(every["cover"]) == 2  # still no volunteer: theirs is the team's
    plans = planning.Plans.from_store(db)
    vols = avail.cover(plans, planning.merge(evs, plans, staff), NOW, volunteer_ids={"dee-fern"}, volunteers=True)
    assert [r["staff_id"] for r, _ in vols] == ["dee-fern"]
    # Someone else put on it: nothing left to cover.
    db.add("assignments", PM, "Bay on tomorrow's group", event_id="rec-tomorrow", kind="staff", value="bay-cedar",
           status="published", created_by_role=PM)
    assert found(["Recreation"])["cover"] == []


def test_to_do_says_the_same_count_and_what_it_counts():
    db = fresh()
    send_things(db)
    item = approve_item(todo.items(context(db, PM, ["Recreation"]), now=NOW))
    assert item is not None and item.count == 4
    assert item.title == "Approve 1 availability answer, 1 time-off request and 2 changes to hours"
    assert (item.page, item.params) == ("team", {"tab": "approve"})
    item = approve_item(todo.items(context(db, PM, ["Equestrian"]), now=NOW))
    assert (item.title, item.count) == ("Approve 1 time-off request", 1)
    # Leadership has no right to approve yet (store.RIGHTS), so nothing to approve on its list ...
    assert approve_item(todo.items(context(db, LEAD), now=NOW)) is None


def test_leadership_would_approve_everyone(monkeypatch):
    """Once Leadership has the right to approve, its count is every program's."""
    monkeypatch.setitem(store.RIGHTS, LEAD, store.RIGHTS[LEAD] | {"approve"})
    db = fresh()
    send_things(db)
    item = approve_item(todo.items(context(db, LEAD), now=NOW))
    assert item is not None and item.count == 5 and item.detail == "Sent in by people in every program"


# ---------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------
def run_as(monkeypatch, page: str, role: str, state: dict | None = None, query: dict | None = None) -> AppTest:
    """Run one page as a "View as" role, with session state set before the first run."""
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = role
    for k, v in (state or {}).items():
        at.session_state[k] = v
    for k, v in (query or {}).items():
        at.query_params[k] = v
    at.run()
    return at


def go(monkeypatch, at: AppTest, page: str) -> AppTest:
    """The same browser session opens another page."""
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at.run()
    return at


def page_store(at: AppTest) -> Store:
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


def menu_label(at: AppTest, title: str) -> str:
    """The page menu's link to a page: its title, with the count after it when there is one."""
    [found] = [x for x in (p.proto.label for p in at.get("page_link")) if x == title or x.startswith(f"{title} (")]
    return found


def inside_and_outside(staff: pd.DataFrame, programs: list[str]) -> tuple[str, str]:
    """A staff member in My programs and one in another program (not volunteers)."""
    work = staff[(staff["role"] != "volunteer") & (staff["department"] != C.UNASSIGNED)].sort_values("staff_id")
    inside = work[work["department"].isin(programs)]
    outside = work[~work["department"].isin(programs) & (work["department"] != "Volunteers")]
    return inside.iloc[0]["staff_id"], outside.iloc[0]["staff_id"]


def ask_time_off(db: Store, staff_id: str, day: date) -> int:
    return db.propose_availability(STAFF, staff_id, staff_id, "Time off", "availability_exceptions", day=day,
                                   kind="off")


def captured_downloads(monkeypatch) -> list:
    """Everything any download button on the page would hand over (st.download_button and a container's)."""
    import streamlit as st
    from streamlit.elements.widgets.button import ButtonMixin
    got: list = []
    original = ButtonMixin.download_button

    def spy(self, label, data, *args, **kwargs):
        got.append((label, data() if callable(data) else data))
        return original(self, label, data, *args, **kwargs)

    monkeypatch.setattr(ButtonMixin, "download_button", spy)
    monkeypatch.setattr(st, "download_button", lambda *a, **k: spy(st._main, *a, **k))
    return got


def test_the_same_number_on_to_do_team_availability_assignments_and_the_menu(monkeypatch):
    at = run_as(monkeypatch, "team", PM)
    assert errors(at) == []
    db, staff = page_store(at), data.load_snapshot("sample").staff
    progs = list(at.session_state[ui.MY_PROGRAMS_KEY])
    assert progs, "a program manager opens on their own programs"
    inside, outside = inside_and_outside(staff, progs)
    ask_time_off(db, inside, date(2026, 12, 28))
    ask_time_off(db, outside, date(2026, 12, 29))  # another program's: not counted here
    at.run()
    assert errors(at) == []
    found = avail.waiting(planning.Plans.from_store(db), staff, progs)
    n = avail.to_approve(found)
    assert found["time_off"] and outside not in {r["staff_id"] for k in avail.APPROVALS for _, r in found[k]}
    # The menu and Team availability's note.
    assert menu_label(at, "Team availability") == f"Team availability ({n})"
    [note] = [m.value for m in at.markdown if "See <em>To approve</em>" in m.value]
    head = avail.label(found, f"to approve in {ui.programs_phrase(progs)}").partition(": ")[0]
    assert f"<strong>{html.escape(head)}</strong>" in note
    # Assignments: the same count, linked to To approve.
    go(monkeypatch, at, "assign")
    assert errors(at) == []
    labels = [p.proto.label for p in at.get("page_link")]
    assert avail.label(found, "waiting for approval") in labels and f"Team availability ({n})" in labels
    # Home's To do.
    snap = data.load_snapshot("sample")
    plans = planning.Plans.from_store(db)
    ctx = ui.Context(snap=SimpleNamespace(events=planning.merge(snap.events, plans, staff), staff=staff,
                                          mode="sample", window=snap.window),
                     violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                     view=ui.View(role=PM, departments=progs), default_day=TODAY, store=db, plans=plans)
    item = approve_item(todo.items(ctx, now=NOW))
    assert item is not None and item.count == n and item.title == f"Approve {avail.phrase(found)}"


def test_a_manager_cannot_approve_anyone_outside_my_programs(monkeypatch):
    at = run_as(monkeypatch, "team", PM, query={"tab": "approve"})
    db, staff = page_store(at), data.load_snapshot("sample").staff
    progs = list(at.session_state[ui.MY_PROGRAMS_KEY])
    _, outside = inside_and_outside(staff, progs)
    ask_time_off(db, outside, date(2026, 12, 29))
    at.run()
    at.selectbox(key="team_dept").set_value("Every program").run()
    assert errors(at) == []
    listed = set(staff.loc[staff["role"] != "volunteer", "staff_id"])
    found = avail.pending(planning.Plans.from_store(db), listed)
    rows = [r for k in avail.APPROVALS for _, r in found[k]]
    mine = avail.team(staff, progs)
    ok = [r for r in rows if r["staff_id"] in mine]
    assert len(ok) < len(rows)
    assert len([b for b in at.button if b.label == "Approve"]) == len(ok)
    assert len([b for b in at.button if b.label == "Decline"]) == len(ok)
    assert len([c for c in at.caption if c.value == "Not in My programs"]) == len(rows) - len(ok)
    why = [m.value for m in at.markdown if "Approve and Decline show only for people in My programs" in m.value]
    assert len(why) == 1 and html.escape(ui.programs_phrase(progs)) in why[0]
    # With every program as My programs, a manager may approve anyone (the store doesn't check programs
    # until there is a sign-in).
    at.session_state[ui.MY_PROGRAMS_KEY] = []
    at.run()
    assert errors(at) == []
    assert len([b for b in at.button if b.label == "Approve"]) == len(rows)
    assert not [m for m in at.markdown if "Approve and Decline show only" in m.value]


def test_coverage_names_staff_and_only_counts_volunteers(monkeypatch):
    at = run_as(monkeypatch, "team", PM)
    db, staff = page_store(at), data.load_snapshot("sample").staff
    progs = list(at.session_state[ui.MY_PROGRAMS_KEY])
    inside, _ = inside_and_outside(staff, progs)
    week = [(wd, "08:00", "20:00") for wd in range(7)]
    db.submit_availability(PM, "", inside, spans=week, off_days=[], effective_from=date(2026, 12, 14))
    vol = staff.loc[staff["role"] == "volunteer"].iloc[0]
    db.submit_availability(VOL, vol["staff_id"], vol["staff_id"], spans=week, off_days=[],
                           effective_from=date(2026, 12, 14))
    at.run()
    assert errors(at) == []
    name = staff.set_index("staff_id").loc[inside, "name"]
    [board] = [m.value for m in at.markdown if "rb-cov" in m.value and "<table" in m.value]
    assert "<div class='rb-sub'>" in board and html.escape(people.short_name(name)) in board
    # The volunteer team sees volunteers: a number in each cell, never a name.
    at = run_as(monkeypatch, "team", "Volunteer team")
    assert errors(at) == []
    [board] = [m.value for m in at.markdown if "rb-cov" in m.value and "<table" in m.value]
    assert "rb-sub" not in board
    for v in staff.loc[staff["role"] == "volunteer"].to_dict("records"):
        for part in [*str(v["name"]).split(), str(v["staff_id"])]:
            assert len(part) < 3 or part not in board


def test_the_assign_pop_up_uses_the_event_in_the_address_once(monkeypatch):
    snap = data.load_snapshot("sample")
    later = snap.events[(snap.events["start"] >= pd.Timestamp(NOW)) & (snap.events["source"] != planning.SOURCE)]
    eid = str(later.sort_values("start").iloc[0]["event_id"])
    at = run_as(monkeypatch, "assign", PM, query={"event": eid})
    assert errors(at) == []
    assert at.session_state["_rb_assign"]["event_id"] == eid
    assert "event" not in at.query_params  # a reload or a later visit won't open it again
    # Closed, then the same link followed again: it opens again.
    at.session_state["_rb_assign"] = None
    at.run()
    assert not at.session_state["_rb_assign"]
    at.query_params["event"] = eid
    at.run()
    assert errors(at) == []
    assert at.session_state["_rb_assign"]["event_id"] == eid and "event" not in at.query_params
