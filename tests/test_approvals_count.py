"""One count of what waits for a planner's yes (avail.waiting), the same on Home's To do and approvals tile,
Team availability, Assignments and the page menu; Approve and Decline only for people in My programs;
Coverage names the staff behind each number (volunteers stay counts); the Assign pop-up uses ?event= once.

Invented people and events only. The pages run in sample mode with data/raw/ pointed at an empty folder,
and the clock is pinned, so nothing depends on the real time of day."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import access, avail, data, people, planning, rules, store, todo, ui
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


def test_a_draft_cover_clears_a_shift_to_cover_where_the_schedule_holds_drafts(monkeypatch):
    """Ash's "can't make it" was stamped a week ahead (a clock that was ahead); today a manager's draft puts Bay on
    the group, so the draft's stamp is the older one. Where the schedule holds drafts (a planner's: a program
    manager's or Leadership's, the only roles asked to find someone), the group has someone and nothing waits to be
    covered; where it holds only what's published, it still needs someone until the draft is published."""
    db, staff = fresh(), team()
    evs = events(ev("AR - Tomorrow Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["ash-ridge"],
                    event_id="rec-tomorrow"))
    monkeypatch.setattr(data, "mountain_now", lambda: NOW + timedelta(days=7))
    db.confirm_shift(STAFF, "ash-ridge", "ash-ridge", "rec-tomorrow", store.DECLINED)
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    db.add("assignments", PM, "Draft: Bay on tomorrow's group", event_id="rec-tomorrow", kind="staff",
           value="bay-cedar", status="draft", created_by_role=PM)
    plans = planning.Plans.from_store(db)
    published = plans.published_only()
    assert avail.cover(plans, planning.merge(evs, plans, staff), NOW) == []
    left = avail.cover(published, planning.merge(evs, published, staff), NOW)
    assert [(r["event_id"], r["staff_id"]) for r, _ in left] == [("rec-tomorrow", "ash-ridge")]
    # The count a planner's pages show says the same.
    for role, programs in ((PM, ["Recreation"]), (LEAD, [])):
        found = avail.waiting_for(context(db, role, programs, evs=evs), NOW)
        assert found["cover"] == [] and avail.counts(found)["cover"] == 0, role


def test_to_do_says_the_same_count_and_what_it_counts():
    db = fresh()
    send_things(db)
    item = approve_item(todo.items(context(db, PM, ["Recreation"]), now=NOW))
    assert item is not None and item.count == 4
    assert item.title == "Approve 1 availability answer, 1 time-off request and 2 changes to hours"
    assert (item.page, item.params) == ("team", {"tab": "approve"})
    item = approve_item(todo.items(context(db, PM, ["Equestrian"]), now=NOW))
    assert (item.title, item.count) == ("Approve 1 time-off request", 1)


def test_leadership_approves_everyone_and_its_yes_is_final():
    """The owner, Dec 21, 2026: Leadership approves as a program manager does, for every program, and nothing it
    approves goes anywhere else. Its count is every program's, and one Approve settles it."""
    assert store.can(LEAD, "approve")
    db = fresh()
    send_things(db)
    item = approve_item(todo.items(context(db, LEAD), now=NOW))
    assert item is not None and item.count == 5 and item.detail == "Sent in by people in every program"
    assert (item.page, item.params, item.label) == ("team", {"tab": "approve"}, "Review and approve")
    ctx = context(db, LEAD)
    assert avail.to_approve(avail.waiting_for(ctx)) == 5  # Team availability's note and Home's Waiting line
    # One Approve, and it counts at once: nothing waits for anyone after Leadership.
    [(table, row)] = avail.waiting_for(ctx)["time_off"][:1]
    db.decide(table, int(row["id"]), LEAD, True, "Approved: invented time off")
    assert db.get(table, int(row["id"]))["status"] == "approved"
    assert avail.to_approve(avail.waiting_for(context(db, LEAD))) == 4
    assert db.rows("audit_log").iloc[-1]["role"] == LEAD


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
    # The menu says no count (Wave 23, docs/DECISIONS.md 82b); Team availability's note does.
    assert menu_label(at, "Team availability") == "Team availability"
    # The note above the tabs (its "See To approve" is a button, drawn while another tab is open: Wave 22 opens the
    # page on To approve when something waits).
    [note] = [m.value for m in at.markdown if "rb-note" in m.value and "to approve" in m.value]
    head = avail.label(found, f"to approve in {ui.programs_phrase(progs)}").partition(": ")[0]
    assert f"<strong>{html.escape(head)}</strong>" in note
    # Assignments: the same count, linked to To approve.
    go(monkeypatch, at, "assign")
    assert errors(at) == []
    links = {p.proto.label: p.proto.help for p in at.get("page_link")}
    # Short, so the tabs stay on a phone's first screen; the kinds are in its hover text.
    assert links.get(f"{n} waiting for approval") == avail.label(found, "waiting for approval")
    assert "Team availability" in links and not [x for x in links if x.startswith("Team availability (")]
    # Home (Wave 23): Needs you today's last row, "Waiting for your yes: 1 time off · ...", says what waits by kind,
    # and its approvals add up to the same number; Review opens Team availability's To approve.
    go(monkeypatch, at, "home")
    assert errors(at) == []
    [line] = [" ".join(re.sub(r"<[^>]+>", " ", m.value).replace(ui.NBSP, " ").split()) for m in at.markdown
              if "rb-ff-wait" in m.value and "<p" in m.value]
    assert "Waiting for your yes:" in line
    line = line[line.index("Waiting for your yes:"):]  # (after its icon's name)
    assert f"{len(found['time_off'])} time off" in line
    said = re.findall(r"(\d+) (?:time off|availability|changes? to hours)", line)
    assert sum(int(x) for x in said) == n
    assert at.button(key="home_appr_review").label == "Review"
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
    at = run_as(monkeypatch, "team", PM, state={"team_tabs": "Coverage"})  # only the open tab is drawn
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
    # The names stay on a phone (RESPONSIVE_CSS hides .rb-sub there), and so does which part of the day each
    # number is (the head row is hidden there: each cell says its part).
    who = re.search(r"<div class='([^']+)'[^>]*>[^<]*" + re.escape(html.escape(people.short_name(name))), board)
    assert who, "the staff member's short name is under a number"
    assert hidden_on_phones("rb-sub") and not [c for c in who.group(1).split() if hidden_on_phones(c)]
    assert all(f"data-label='{part}'" in board for part in avail.PARTS)
    # The volunteer team sees volunteers: a number in each cell, never a name.
    at = run_as(monkeypatch, "team", "Volunteer team", state={"team_tabs": "Coverage"})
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


# ---------------------------------------------------------------------------
# Volunteers wait for nobody's yes and are never named; "Publish the N drafts" stays in My programs;
# Coverage keeps its names on a phone and says who isn't counted in real plurals
# ---------------------------------------------------------------------------
def hidden_on_phones(cls: str) -> bool:
    """Does access.RESPONSIVE_CSS hide an element of this class on a phone (a rule whose subject it is)?"""
    css = re.sub(r":has\([^)]*\)", "", access.RESPONSIVE_CSS)
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if re.search(r"display:\s*none", body):
            for sel in selectors.split(","):
                subject = (sel.split() or [""])[-1]
                if re.fullmatch(rf"\.{re.escape(cls)}(:[\w-]+)*", subject):
                    return True
    return False


def first_volunteer(staff: pd.DataFrame) -> dict:
    return staff.loc[staff["role"] == "volunteer"].sort_values("staff_id").iloc[0].to_dict()


def name_parts(rows) -> set[str]:
    """Each part of these people's names, and their ids (3 letters or more), to look for on a page."""
    return {p for r in rows for p in [*re.split(r"[\s.\-]+", str(r["name"])), str(r["staff_id"])] if len(p) >= 3}


def named(text: str, parts: set[str]) -> list[str]:
    """The parts that appear in the text as words of their own."""
    return sorted(p for p in parts if re.search(rf"(?<![\w-]){re.escape(p)}(?![\w-])", text, flags=re.I))


def main_text(at: AppTest) -> str:
    """What the page shows or says aloud, the sidebar aside (spoken button names are in the main area's markdown).
    A script's words are neither: the top bar's weather words ("rain") are no one's name."""
    m = at.main
    return " ".join([x.value for x in m.markdown] + [x.value for x in m.caption] + [x.label for x in m.button]
                    + [x.value for x in m.info]
                    + [re.sub(r"(?is)<script\b.*?</script>", " ", str(x.proto)) for x in m.get("html")])


def test_a_volunteer_is_never_counted_as_waiting_and_an_empty_staff_list_counts_nothing():
    """A volunteer's availability needs nobody's yes (store.SELF_APPROVED), so a row of theirs left waiting from
    before never counts: To approve lists staff only. Nobody on the staff list: nothing to count either."""
    db = fresh()
    send_things(db)
    db.add("availability_exceptions", PM, "Time off", staff_id="dee-fern", day=date(2027, 1, 12), kind="off",
           status="proposed", proposed_by_role=VOL)
    plans, staff = planning.Plans.from_store(db), team()
    assert avail.to_approve(avail.waiting(plans, staff, [])) == 5  # everyone's but the volunteer's
    assert avail.to_approve(avail.waiting(plans, staff, ["Volunteers"])) == 0
    assert avail.to_approve(avail.waiting(plans, staff.iloc[0:0], [])) == 0


def test_a_volunteers_own_time_off_is_saved_at_once():
    """Like the weeks a volunteer sends (store.submit_availability), a day off they ask for on My schedule needs
    nobody's yes. A staff member's still waits for a program manager, and nobody asks for someone else."""
    db = fresh()
    vol = db.propose_availability(VOL, "dee-fern", "dee-fern", "Time off", "availability_exceptions",
                                  day=date(2027, 1, 12), kind="off")
    worker = db.propose_availability(STAFF, "bay-cedar", "bay-cedar", "Time off", "availability_exceptions",
                                     day=date(2027, 1, 12), kind="off")
    assert db.get("availability_exceptions", vol)["status"] == "approved"
    assert db.get("availability_exceptions", worker)["status"] == "proposed"
    with pytest.raises(store.NotAllowed):
        db.propose_availability(VOL, "dee-fern", "bay-cedar", "Time off", "availability_exceptions",
                                day=date(2027, 1, 12), kind="off")
    # Weekly hours saved at once take over as an approved change does: the earlier ones end the day before.
    first = db.propose_availability(VOL, "dee-fern", "dee-fern", "Mondays", "availability_patterns", weekday=0,
                                    start_time="08:00", end_time="12:00", effective_from=MON)
    later = db.propose_availability(VOL, "dee-fern", "dee-fern", "Mondays", "availability_patterns", weekday=0,
                                    start_time="13:00", end_time="17:00", effective_from=MON + timedelta(days=14))
    assert [db.get("availability_patterns", i)["status"] for i in (first, later)] == ["approved", "approved"]
    assert str(db.get("availability_patterns", first)["effective_to"])[:10] == str(MON + timedelta(days=13))
    with pytest.raises(store.NotAllowed):  # a staff member's own still needs a program manager's yes
        db.decide("availability_exceptions", worker, STAFF, True, "Approved")


def test_the_number_is_the_rows_to_approve_lists_and_a_volunteers_time_off_waits_for_nobody(monkeypatch):
    """The menu's number is the rows To approve lists for the same programs (Who: Staff, the default). A
    volunteer's own day off counts at once: it never sits in a list nobody opens."""
    staff = data.load_snapshot("sample").staff
    vol = first_volunteer(staff)
    progs = [vol["department"]]  # a manager of the volunteers' own program
    workers = staff[(staff["role"] != "volunteer") & (staff["department"] == vol["department"])]
    worker = workers.sort_values("staff_id").iloc[0]["staff_id"]
    at = run_as(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: progs}, query={"tab": "approve"})
    db = page_store(at)
    rid = db.propose_availability(VOL, vol["staff_id"], vol["staff_id"], "Time off", "availability_exceptions",
                                  day=date(2026, 12, 30), kind="off")
    ask_time_off(db, worker, date(2026, 12, 30))
    at.run()
    assert errors(at) == []
    assert db.get("availability_exceptions", rid)["status"] == "approved"
    n = avail.to_approve(avail.waiting(planning.Plans.from_store(db), staff, progs))
    assert n == len([b for b in at.button if b.label == "Approve"]) == 1
    assert menu_label(at, "Team availability") == "Team availability"  # the menu has no counts (Wave 23)


def test_to_approve_never_names_a_volunteer(monkeypatch):
    """Volunteers' availability needs no approval: To approve says so, and lists none, so nothing there names
    one (not even a row left waiting from before), on screen or in a button's spoken name."""
    staff = data.load_snapshot("sample").staff
    vol = first_volunteer(staff)
    at = run_as(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [], "team_who": "Volunteers"},
                query={"tab": "approve"})
    db = page_store(at)
    db.add("availability_exceptions", PM, "Time off", staff_id=vol["staff_id"], day=date(2026, 12, 30), kind="off",
           status="proposed", proposed_by_role=VOL)
    at.run()
    assert errors(at) == []
    shown = main_text(at)
    assert "need no approval" in shown
    assert named(shown, name_parts(staff.loc[staff["role"] == "volunteer"].to_dict("records"))) == []
    assert not [b for b in at.button if b.label in ("Approve", "Decline")]


def test_a_volunteers_time_off_on_my_schedule_is_added_and_the_change_log_never_names_them(monkeypatch):
    staff = data.load_snapshot("sample").staff
    vol = first_volunteer(staff)
    at = run_as(monkeypatch, "my", VOL, state={"view_volunteer": vol["staff_id"]})
    assert errors(at) == []
    db = page_store(at)
    assert [e.label for e in at.expander if "time off" in e.label.lower()] == ["Add time off"]
    add = at.button(key="my-o-save")
    assert add.label == "Add time off"
    add.click().run()
    assert errors(at) == []
    mine = db.rows("availability_exceptions", staff_id=vol["staff_id"])
    assert list(mine["status"]) == ["approved"] and list(mine["kind"]) == ["off"]
    line = db.rows("audit_log").iloc[-1]["summary"]
    assert "a volunteer" in line.lower() and named(line, name_parts([vol])) == []
    assert "program manager will approve" not in main_text(at)


def test_publish_all_publishes_only_the_drafts_the_note_counts(monkeypatch):
    """"Publish the N drafts with no conflicts" covers what the note above it counts (My programs, from today
    on) and says where. Drafts in another program, or on a day already past, keep their own Publish button."""
    at = run_as(monkeypatch, "assign", PM, state={ui.MY_PROGRAMS_KEY: ["Recreation"]}, query={"tab": "drafts"})
    db = page_store(at)
    evs = data.load_snapshot("sample").events
    evs = evs[(evs["source"] != planning.SOURCE) & ~evs["all_day"].astype(bool)].sort_values("start")
    later, before = evs[evs["start"] >= pd.Timestamp(NOW)], evs[evs["start"] < pd.Timestamp(TODAY)]
    picks = {"mine": later[later["department"] == "Recreation"].iloc[0],
             "another program": later[later["department"] == "Equestrian"].iloc[0],
             "past": before[before["department"] == "Recreation"].iloc[-1]}
    ids = {k: db.add("assignments", PM, "Invented draft", event_id=e["event_id"], kind="equipment",
                     value="Invented kit", status="draft", created_by_role=PM) for k, e in picks.items()}
    at.run()
    assert errors(at) == []
    bulk = at.button(key="pub_clean")
    assert bulk.label == "Publish the 1 that is clear"  # the check line above it says where and how many

    def drafts() -> set[tuple[str, int]]:
        return {(t, int(i)) for t in ("assignments", "duties") for i in db.rows(t, status="draft")["id"]}

    waiting = drafts()
    bulk.click().run()
    assert errors(at) == []
    assert waiting - drafts() == {("assignments", ids["mine"])}  # the seed's Equestrian draft stays one too


def test_coverage_says_who_isnt_counted_in_real_plurals():
    """Nothing on file at all, or only for some of the days shown: each said apart, with real plurals."""
    from roundup.views import team_availability as ta
    db = fresh()
    db.submit_availability(PM, "", "bay-cedar", spans=[(wd, "08:00", "17:00") for wd in range(7)], off_days=[],
                           effective_from=MON, effective_to=MON + timedelta(days=1))
    ids = ["ash-ridge", "bay-cedar", "cy-dune"]
    cov = avail.coverage(planning.Plans.from_store(db), ids, MON, MON + timedelta(days=3))
    short = {"ash-ridge": "Ash R.", "bay-cedar": "Bay C.", "cy-dune": "Cy D."}
    assert ta.not_on_file(cov, ids, short) == (
        "2 people have nothing on file and aren't counted: Ash R., Cy D. 1 person has nothing on file for some of "
        "these days and isn't counted on those: Bay C.")
    one = avail.coverage(planning.Plans.from_store(db), ["ash-ridge"], MON, MON)
    assert ta.not_on_file(one, ["ash-ridge"], {}) == "1 person has nothing on file and isn't counted."
    assert ta.not_on_file(avail.coverage(planning.Plans.from_store(db), ["bay-cedar"], MON, MON), ["bay-cedar"],
                          short) == ""

def test_a_time_off_request_says_what_the_person_is_on_that_day_never_why(monkeypatch):
    """Approving time off: each request waiting for a yes says what it would leave ("On: AR - Morning Group, Thu Dec
    17, 9:00 AM–11:00 AM"), so the approver knows it needs cover; in its hours for part of a day, and never a
    reason (none is kept)."""
    from roundup.views import assign
    db = fresh()
    ask_time_off(db, "ash-ridge", date(2026, 12, 17))
    db.propose_availability(STAFF, "ash-ridge", "ash-ridge", "Part day", "availability_exceptions",
                            day=date(2026, 12, 18), kind="off", start_time="13:00", end_time="15:00")
    db.propose_availability(STAFF, "cy-dune", "cy-dune", "Part day", "availability_exceptions",
                            day=date(2026, 12, 18), kind="off", start_time="09:30", end_time="10:30")
    db.propose_availability(STAFF, "bay-cedar", "bay-cedar", "Tuesdays", "availability_patterns", weekday=1,
                            start_time="08:00", end_time="12:00", effective_from=MON)
    ctx = context(db, PM)
    said = {(r["staff_id"], t, str(r.get("day") or "")[:10]): assign.on_lines(ctx, r, t)
            for t, r in assign._pending(ctx)}
    assert said == {
        ("ash-ridge", "availability_exceptions", "2026-12-17"): ["On: AR - Morning Group, Thu Dec 17, 9:00 AM–11:00 AM"],
        ("ash-ridge", "availability_exceptions", "2026-12-18"): [],  # nothing booked in those hours
        ("cy-dune", "availability_exceptions", "2026-12-18"): ["On: HR - Sample Lesson, Fri Dec 18, 10:00 AM–11:00 AM"],
        ("bay-cedar", "availability_patterns", ""): []}  # weekly hours: no day to be on anything
    # Team availability's To approve says what a yes leaves under the request (approvals.effect: a lesson only they
    # teach is left without an instructor), with its Approve and Decline.
    from roundup import words
    at = run_as(monkeypatch, "team", PM, query={"tab": "approve"})
    assert errors(at) == []
    sample = page_store(at)
    snap = data.load_snapshot("sample")
    progs = set(at.session_state[ui.MY_PROGRAMS_KEY])
    team_ids = set(snap.staff.loc[(snap.staff["role"] != "volunteer") & snap.staff["department"].isin(progs),
                                  "staff_id"])
    evs = rules.active(snap.events)
    alone = evs[(evs["start"] > pd.Timestamp(NOW)) & ~evs["all_day"].astype(bool)
                & evs["event_type"].isin(C.PROGRAM_EVENT_TYPES) & (evs["source"] == "outlook")
                & evs["staff"].apply(lambda s: len(s) == 1 and s[0] in team_ids)].sort_values(["start", "event_id"])
    first = alone.iloc[0]
    ask_time_off(sample, first["staff"][0], first["start"].date())
    at.run()
    assert errors(at) == []
    shown = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.value)).replace("\u00a0", " "))
             for m in at.markdown if "rb-fix" in m.value]
    title = words.title(first, snap.resources)
    assert any(f"Leaves {title}, " in s and "without an instructor" in s for s in shown), shown
    assert not [s for s in shown if "reason" in s.lower()]


def test_approving_time_off_offers_find_cover_for_what_it_leaves_short(monkeypatch):
    """After Approve, the line that says so offers Find cover for each booking the time off leaves with no
    instructor (Fill this booking over the page, views/fill.py), and the person's week; Decline says no more than
    that."""
    at = run_as(monkeypatch, "team", PM, query={"tab": "approve"})
    assert errors(at) == []
    sample = page_store(at)
    snap = data.load_snapshot("sample")
    progs = set(at.session_state[ui.MY_PROGRAMS_KEY])
    team_ids = set(snap.staff.loc[(snap.staff["role"] != "volunteer") & snap.staff["department"].isin(progs),
                                  "staff_id"])
    evs = rules.active(snap.events)
    alone = evs[(evs["start"] > pd.Timestamp(NOW)) & ~evs["all_day"].astype(bool)
                & evs["event_type"].isin(C.PROGRAM_EVENT_TYPES) & (evs["source"] == "outlook")
                & evs["staff"].apply(lambda s: len(s) == 1 and s[0] in team_ids)].sort_values(["start", "event_id"])
    lesson = alone.iloc[0]
    who = lesson["staff"][0]
    rid = ask_time_off(sample, who, lesson["start"].date())
    at.run()
    keys = {ui.wkey("team-pend", "ok", "availability_exceptions", rid, n) for n in range(80)}
    [ok] = [b for b in at.button if b.key in keys]
    ok.click().run()
    assert errors(at) == []
    assert sample.get("availability_exceptions", rid)["status"] == "approved"
    cover = [b for b in at.button if str(b.label).replace("\u00a0", " ").startswith("Find cover: ")]
    assert cover, [b.label for b in at.button]
    assert any(str(p.proto.label).endswith("'s week") for p in at.get("page_link"))
    cover[0].click().run()
    assert errors(at) == []
    assert at.session_state["_rb_assign"]["event_id"] == str(lesson["event_id"])  # Fill this booking, on it
    at.session_state["_rb_assign"] = None
    rid2 = ask_time_off(sample, who, lesson["start"].date() + timedelta(days=1))
    at.run()
    keys = {ui.wkey("team-pend", "no", "availability_exceptions", rid2, n) for n in range(80)}
    [no] = [b for b in at.button if b.key in keys]
    no.click().run()
    assert errors(at) == []
    assert not [b for b in at.button if str(b.label).startswith("Find cover")]
