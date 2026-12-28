"""Wave 22, people: Team availability opens where the work is (To approve when something waits, else Coverage),
Coverage starts this Monday and counts a request's own people, roles with a capital, approval rows with Decide later
and the person's week, Undo after approving a week sent in, the week on the title rows of Staff & hours and Team
availability with a phone's "Filters (N on)", To do's day-before "haven't confirmed tomorrow" row, the Assign form's
kinds and the drafts' check line.

Invented people and events, or the invented sample, which is never named here: it is searched for what a test
needs. The pages run in sample mode with data/raw/ pointed at an empty folder, and Utah's clock is pinned."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import access, avail, data, planning, store, todo, ui
from roundup import config as C
from roundup.store import NothingToUndo, Store
from roundup.views import assign, assignments
from roundup.views import staff as staff_page
from roundup.views import team_availability as ta

from .conftest import ev, events, person, staff_df
from .test_pages import RUNNER, errors

PM, STAFF, LEAD = "Program manager", "Staff member", "Leadership"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning, inside the sample's dates
TODAY = NOW.date()
MONDAY = TODAY - timedelta(days=TODAY.weekday())


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


def fresh() -> Store:
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def plain(text: str) -> str:
    text = re.sub(r"<span class=['\"]rb-ms[^>]*>[^<]*</span>", "", str(text))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\u00a0", " ").replace("\u2060", "").split())


def run_page(monkeypatch, page: str, role: str, state: dict | None = None, query: dict | None = None) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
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


def blocks(node, out: list | None = None) -> list:
    """Every block inside `node`, depth first (AppTest has no accessor for keyed containers or popovers)."""
    out = [] if out is None else out
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        if hasattr(child, "children"):
            out.append(child)
            blocks(child, out)
    return out


def keyed(node, prefix: str) -> list:
    return [b for b in blocks(node) if str(getattr(b, "key", "") or "").startswith(prefix)]


def popover_labels(node) -> list[str]:
    return [str(b.proto.popover.label) for b in blocks(node) if getattr(b, "type", "") == "popover"]


def labels_in(node) -> list[str]:
    return [str(b.label) for b in node.get("button")]


def waiting_by_program() -> dict[str, int]:
    """{program: how many of the seed's rows wait for a yes there}."""
    staff = data.load_snapshot("sample").staff
    plans = planning.Plans.from_store(Store.open("sample"))
    out = {}
    for dept in sorted(set(staff["department"])):
        if dept in (C.UNASSIGNED, "Volunteers"):
            continue
        out[dept] = avail.to_approve(avail.waiting(plans, staff, [dept]))
    return out


def busy_program(kind: str | None = None) -> str:
    """A program with something waiting in the seed (`kind`: an avail.APPROVALS kind it must hold)."""
    staff = data.load_snapshot("sample").staff
    plans = planning.Plans.from_store(Store.open("sample"))
    for dept, n in waiting_by_program().items():
        if n and (kind is None or avail.waiting(plans, staff, [dept])[kind]):
            return dept
    raise AssertionError("nothing waits in the sample's store seed")


def quiet_program() -> str:
    staff = data.load_snapshot("sample").staff
    work = staff[(staff["role"] != "volunteer")]
    for dept, n in waiting_by_program().items():
        if not n and len(work[work["department"] == dept]) >= 2:
            return dept
    raise AssertionError("no program without anything waiting in the sample")


def board_days(at: AppTest) -> list[str]:
    [board] = [m.value for m in at.markdown if "rb-cov" in m.value and "<table" in m.value]
    return re.findall(r"<th scope='row' class='rb-name'>([^<]+)</th>", board)


def board_counts(at: AppTest) -> list[int]:
    [board] = [m.value for m in at.markdown if "rb-cov" in m.value and "<table" in m.value]
    return [int(x) for x in re.findall(r"<span class='rb-cov-cell [^']+'>(\d+)</span>", board)]


# ---------------------------------------------------------------------------
# (a) The page opens on To approve when something waits, else on Coverage; "See To approve" opens it
# ---------------------------------------------------------------------------
def test_the_opening_tab_is_to_approve_only_when_something_waits():
    labels = ["To approve (2)", "Coverage", "Requests"]
    assert ta.opening_tab(labels, 2) == "To approve (2)"
    assert ta.opening_tab(["To approve", "Coverage", "Requests"], 0) == "Coverage"
    assert ta.opening_tab(["To approve", "Coverage", "Requests"], 0, asked=True) == "To approve"
    assert ta.opening_tab(["Requests", "Coverage"], 0) is None  # the volunteer team: Requests, its first tab


def test_a_program_manager_opens_on_to_approve_with_an_answer_waiting_and_on_coverage_with_none(monkeypatch):
    busy = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [busy_program()]})
    assert errors(busy) == []
    assert str(busy.session_state["team_tabs"]).startswith("To approve (")
    quiet = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [quiet_program()]})
    assert errors(quiet) == []
    assert quiet.session_state["team_tabs"] == "Coverage"
    assert not [b for b in quiet.button if b.key == "team_see_approve"]


def test_see_to_approve_opens_the_tab_from_coverage(monkeypatch):
    at = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [busy_program()], "team_tabs": "Coverage"})
    assert errors(at) == [] and at.session_state["team_tabs"] == "Coverage"
    see = at.button(key="team_see_approve")
    assert see.label == ta.SEE_APPROVE
    see.click().run()
    assert errors(at) == []
    assert str(at.session_state["team_tabs"]).startswith("To approve (")
    assert not [b for b in at.button if b.key == "team_see_approve"]  # never a link to the tab that is open


# ---------------------------------------------------------------------------
# (b), (c), (d) Coverage: this Monday, a request's own people, a grid that grows, a phone's one week
# ---------------------------------------------------------------------------
def ask(db: Store, dept: str, first: date, last: date, title: str = "Sample session availability") -> int:
    return db.add("availability_requests", PM, f"Asked {dept} instructors", title=title, audience="instructors",
                  department=dept, first_day=first, last_day=last, due_day=TODAY + timedelta(days=3), status="open",
                  created_by_role=PM)


def two_programs() -> tuple[str, str]:
    """Two programs with instructors, the first with fewer than both together."""
    staff = data.load_snapshot("sample").staff
    teach = staff[staff["role"] == "instructor"].groupby("department").size().sort_values(ascending=False)
    found = [d for d in teach.index if d not in (C.UNASSIGNED, "Volunteers") and teach[d] >= 2]
    assert len(found) >= 2
    return found[1], found[0]


def test_coverage_starts_on_this_monday_even_with_a_request_for_next_month(monkeypatch):
    one, two = two_programs()
    at = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [one, two], "team_tabs": "Coverage"})
    db = page_store(at)
    first = date(2027, 1, 18)
    rid = ask(db, one, first, first + timedelta(days=13))
    at.run()
    assert errors(at) == []
    assert board_days(at)[0] == f"{MONDAY:%a %b} {MONDAY.day}"  # today on the first screen, never next month
    at.selectbox(key="team_cov_req").set_value(str(rid)).run()
    assert errors(at) == [] and board_days(at)[0] == f"{MONDAY:%a %b} {MONDAY.day}"
    at.toggle(key="team_cov_req_from").set_value(True).run()  # "Start on its first day": only when asked
    assert errors(at) == [] and board_days(at)[0] == f"{first:%a %b} {first.day}"
    assert any("the first day asked for in" in plain(c.value) for c in at.caption)


def test_a_request_picked_counts_its_own_people_not_the_whole_team(monkeypatch):
    one, two = two_programs()
    at = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [one, two], "team_tabs": "Coverage"})
    db = page_store(at)
    staff = data.load_snapshot("sample").staff
    every = staff[staff["department"].isin([one, two]) & (staff["role"] != "volunteer")]
    for sid in every["staff_id"]:  # everyone free every day, so each count is the number counted
        db.submit_availability(PM, "", sid, spans=[(wd, "06:00", "22:00") for wd in range(7)], off_days=[],
                               effective_from=TODAY - timedelta(days=30))
    rid = ask(db, one, TODAY, TODAY + timedelta(days=13))
    asked = len(avail.audience(staff, db.get("availability_requests", rid)))
    assert 0 < asked < len(every)
    at.run()
    assert errors(at) == []
    assert max(board_counts(at)) == len(every)  # Everyone on the team
    choices = at.selectbox(key="team_cov_req")
    assert choices.value == ta.EVERYONE and f"“Sample session availability” · {asked} asked" in choices.options
    choices.set_value(str(rid)).run()
    assert errors(at) == []
    assert max(board_counts(at)) == asked  # "11 asked" counts 11, never the 14 on the team
    assert any(f"How many of the {asked} asked in" in plain(c.value) for c in at.caption)


def test_the_coverage_grid_grows_to_fit_and_a_phone_opens_on_one_week(monkeypatch):
    assert re.search(r"\.rb-board-wrap\.rb-cov\s*\{[^}]*max-height:\s*none[^}]*overflow:\s*visible", ta.CSS)
    at = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [quiet_program()], "team_tabs": "Coverage",
                                                  "rb_access": access.Settings(layout="phone")})
    assert errors(at) == []
    assert at.segmented_control(key="team_cov_days").value == ta.PHONE_SPAN == "1 week"
    computer = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [quiet_program()],
                                                        "team_tabs": "Coverage"})
    assert computer.segmented_control(key="team_cov_days").value == "2 weeks"


# ---------------------------------------------------------------------------
# (e) Roles with a capital
# ---------------------------------------------------------------------------
def test_weekly_hours_and_levels_say_roles_with_a_capital():
    ctx = SimpleNamespace(plans=planning.Plans.from_store(fresh()))
    people = staff_df(person("ash-ridge", role="group facilitator", name="Ash Ridge"),
                      person("bay-cedar", role="program specialist", name="Bay Cedar"))
    grid = assign.weekly_grid(ctx, people, TODAY)
    assert list(grid["Role"]) == ["Group facilitator", "Program specialist"]


# ---------------------------------------------------------------------------
# (f) Each approval row: Approve, Decline, Decide later and the person's week
# ---------------------------------------------------------------------------
def test_each_approval_row_has_decide_later_and_the_persons_week(monkeypatch):
    dept = busy_program()
    at = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [dept]})
    assert errors(at) == [] and str(at.session_state["team_tabs"]).startswith("To approve")
    rows = [m.value for m in at.markdown if "rb-appr-head" in m.value]
    assert rows
    assert all("rb-appr-week" in r and re.search(r"hours? (this week|in the week of)", plain(r)) for r in rows)
    later = [b for b in at.button if b.label == "Decide later"]
    assert len(later) == len(rows)
    n = avail.to_approve(avail.waiting(planning.Plans.from_store(page_store(at)),
                                       data.load_snapshot("sample").staff, [dept]))
    later[0].click().run()
    assert errors(at) == []
    heads = [plain(m.value) for m in at.markdown if "<h3" in m.value]
    assert "Left for later · 1" in heads
    assert len([m for m in at.markdown if "rb-appr-head" in m.value]) == len(rows)  # still listed, still waiting
    assert len([b for b in at.button if b.label == "Decide later"]) == len(rows) - 1
    said = [plain(m.value) for m in at.markdown if "rb-done" in m.value]
    assert any(s.startswith("Left for later: ") and "still waiting" in s for s in said)
    assert str(at.session_state["team_tabs"]) == f"To approve ({n})"  # the count is the same


# ---------------------------------------------------------------------------
# (g) Undo after approving a week sent in
# ---------------------------------------------------------------------------
def _approved_line(db: Store, response_id: int) -> int:
    log = db.rows("audit_log")
    log = log[(log["table_name"] == "availability_responses") & (log["action"] == "approved")
              & (log["record_id"].astype(int) == int(response_id))]
    return int(log.iloc[-1]["id"])


def test_approve_then_undo_puts_the_answer_back_to_waiting_and_takes_back_what_it_wrote():
    db = fresh()
    old = db.submit_availability(PM, "", "pat-ember", spans=[(0, "08:00", "16:00")], off_days=[],
                                 effective_from=date(2026, 11, 2), summary="Usual week")
    [old_pattern] = db.rows("availability_patterns").query("status == 'approved'")["id"].astype(int)
    assert old
    new = db.submit_availability(STAFF, "pat-ember", "pat-ember", spans=[(0, "09:00", "12:00"), (2, "09:00", "12:00")],
                                 off_days=[date(2027, 1, 6)], effective_from=date(2027, 1, 4), summary="Winter week")
    db.decide_submission(new, PM, True, "Approved: Pat E.'s week", team={"pat-ember"})
    pats = db.rows("availability_patterns").set_index("id")
    assert pats.loc[old_pattern, "effective_to"] is not None and str(pats.loc[old_pattern, "effective_to"]) != "None"
    line = _approved_line(db, new)
    assert not store.undo_refusal(db.get("audit_log", line), db.get("availability_responses", new), PM)
    db.undo(PM, line, team={"pat-ember"})
    assert db.get("availability_responses", new)["status"] == "proposed"  # waiting for approval again
    pats = db.rows("availability_patterns").set_index("id")
    assert pats.loc[old_pattern, "status"] == "approved" and pd.isna(pats.loc[old_pattern, "effective_to"])
    assert set(pats.drop(index=old_pattern)["status"]) == {"proposed"}
    assert set(db.rows("availability_exceptions")["status"]) == {"proposed"}
    assert db.rows("audit_log").iloc[-1]["summary"].startswith("Waiting for approval again")


def test_undo_is_refused_after_a_newer_answer_or_for_someone_outside_my_programs():
    db = fresh()
    new = db.submit_availability(STAFF, "pat-ember", "pat-ember", spans=[(1, "09:00", "12:00")], off_days=[],
                                 effective_from=date(2027, 1, 4), request_id=1, summary="Winter week")
    db.decide_submission(new, PM, True, "Approved", team={"pat-ember"})
    line = _approved_line(db, new)
    with pytest.raises(store.NotAllowed):  # a program manager undoes only for My programs' people
        db.undo(PM, line, team={"sky-larch"})
    db.submit_availability(STAFF, "pat-ember", "pat-ember", spans=[(3, "09:00", "12:00")], off_days=[],
                           effective_from=date(2027, 1, 4), request_id=1, summary="Changed my mind")
    assert store.undo_refusal(db.get("audit_log", line), db.get("availability_responses", new), PM) \
        == store.NOTHING_LEFT
    with pytest.raises(NothingToUndo):
        db.undo(PM, line, team={"pat-ember"})
    assert db.get("availability_responses", new)["status"] == "approved"


def test_the_pages_approve_of_a_week_sent_in_has_undo(monkeypatch):
    dept = busy_program("answers")
    at = run_page(monkeypatch, "team", PM, state={ui.MY_PROGRAMS_KEY: [dept]})
    assert errors(at) == []
    db = page_store(at)
    staff = data.load_snapshot("sample").staff
    [(_, row), *_] = avail.waiting(planning.Plans.from_store(db), staff, [dept])["answers"]
    rid = int(row["id"])
    keys = {ui.wkey("team_ok", rid, n) for n in range(40)}
    [ok] = [b for b in at.button if b.key in keys]
    ok.click().run()
    assert errors(at) == [] and db.get("availability_responses", rid)["status"] == "approved"
    [undo] = [b for b in at.button if b.label == "Undo"]
    undo.click().run()
    assert errors(at) == []
    assert db.get("availability_responses", rid)["status"] == "proposed"
    said = [plain(m.value) for m in at.markdown if "rb-done" in m.value]
    assert any(s.startswith("Undone: ") and "waiting for approval again" in s for s in said)


# ---------------------------------------------------------------------------
# (h) To do: who hasn't confirmed tomorrow, from noon, never a volunteer
# ---------------------------------------------------------------------------
def todo_team() -> pd.DataFrame:
    return staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False))


def todo_week() -> pd.DataFrame:
    return events(
        ev("AR - Afternoon Group", start="2026-12-17 12:45", end="2026-12-17 14:00", staff=["pat-ember", "wren-vale"],
           staff_roles=["instructor", "volunteer"], event_id="tomorrow"),
        ev("AR - Sky Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["sky-larch"], event_id="sky"),
        ev("Staff meeting", start="2026-12-17 08:00", end="2026-12-17 08:30", staff=["pat-ember"],
           event_type="meeting", event_id="meeting"),  # a meeting isn't confirmed
        ev("AR - Friday Group", start="2026-12-18 09:00", end="2026-12-18 11:00", staff=["pat-ember"], event_id="fri"))


def todo_context(db: Store, role: str, programs=()) -> ui.Context:
    from roundup import rules
    staff = todo_team()
    plans = planning.Plans.from_store(db)
    merged = planning.merge(todo_week(), plans, staff)
    snap = SimpleNamespace(events=merged, staff=staff, mode="sample", window=(None, None))
    view = ui.View(role=role, staff_id="", staff_name="", departments=list(programs))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=view, default_day=TODAY, store=db, plans=plans)


def test_from_noon_a_planners_to_do_names_who_hasnt_confirmed_tomorrow_never_a_volunteer():
    db = fresh()
    noon = datetime(2026, 12, 16, 12, 30)
    assert not [t for t in todo.items(todo_context(db, PM), now=NOW) if t.key.startswith("unconfirmed-")]
    [row] = [t for t in todo.items(todo_context(db, PM), now=noon) if t.key.startswith("unconfirmed-")]
    assert row.key == "unconfirmed-2026-12-17"
    assert row.title == "2 haven't confirmed tomorrow: Sky L., Pat E."  # soonest first
    assert "Wren" not in row.title + row.detail
    assert row.page == "my" and row.params == {"person": "sky-larch", "day": "2026-12-17"}
    assert "sends nothing" in row.detail and "reason" not in row.detail.lower()
    assert [t.key for t in todo.items(todo_context(db, LEAD), now=noon) if t.key.startswith("unconfirmed-")] \
        == ["unconfirmed-2026-12-17"]
    assert ("unconfirmed-", 3) in todo.KIND_ORDER
    db.confirm_shift(STAFF, "sky-larch", "sky-larch", "sky", store.CONFIRMED)
    [row] = [t for t in todo.items(todo_context(db, PM), now=noon) if t.key.startswith("unconfirmed-")]
    assert row.title == "Pat E. hasn't confirmed tomorrow"
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "tomorrow", store.CONFIRMED)
    assert not [t for t in todo.items(todo_context(db, PM), now=noon) if t.key.startswith("unconfirmed-")]
    # Only My programs' people: with Equestrian picked, nobody here is anyone to follow up.
    assert not todo._unconfirmed(todo_context(db, PM, programs=["Equestrian"]), noon,
                                 avail.team(todo_team(), ["Equestrian"]))


# ---------------------------------------------------------------------------
# (i) The Assign form offers only the kinds a booking uses
# ---------------------------------------------------------------------------
def test_the_assign_form_offers_a_ski_lesson_no_horse_room_or_vehicle():
    snap = data.load_snapshot("sample")
    ctx = SimpleNamespace(plans=planning.Plans.from_store(fresh()), snap=snap)
    ski = ev("Ski lesson", department="Ski & Snowboard", event_type="lesson", staff=["pat-ember"])
    assert assign.kinds_for(ctx, ski) == ["staff"]
    horse = sorted(set(snap.resources.loc[snap.resources["resource_type"] == "horse", "name"]))
    eq = ev("Equestrian lesson", department="Equestrian", event_type="lesson", equipment=horse[:1])
    assert assign.kinds_for(ctx, eq) == ["staff", "horse"]
    trip = ev("Van trip", event_type="vehicle", vehicles=["V12"])
    assert "vehicle" in assign.kinds_for(ctx, trip) and "horse" not in assign.kinds_for(ctx, trip)
    stay = ev("Lodge stay", event_type="lodge stay", rooms=["Lodge Room 101"])
    assert assign.kinds_for(ctx, stay) == ["room"]
    # The kind a need or a conflict asks for is always offered.
    assert assign.kinds_for(ctx, ski, kind="room") == ["staff", "room"]


# ---------------------------------------------------------------------------
# (j) The drafts' check line says whom they are for
# ---------------------------------------------------------------------------
def test_the_check_line_says_for_never_touches(monkeypatch):
    monkeypatch.setattr(assignments, "touches", lambda ctx, items: ["Pat E.", "Sky L."])
    ctx = SimpleNamespace(view=SimpleNamespace(programs=[]))
    line = assignments.check_line(ctx, [{"conflicts": []}, {"conflicts": ["x"]}])
    assert line == "2 drafts · 1 clear · 1 breaks a rule · for Pat E. and Sky L."
    assert "touches" not in line


# ---------------------------------------------------------------------------
# (k) The week on the title row; a phone's filters in "Filters (N on)"; one keyed box per approval row
# ---------------------------------------------------------------------------
def test_the_title_rows_say_the_week():
    assert ta.week_title(TODAY).replace("\u00a0", " ") == "Team availability · Dec 14 – 20"
    assert ta.week_title(date(2026, 12, 30)).replace("\u00a0", " ") == "Team availability · Dec 28 – Jan 3"
    assert staff_page.title_words(MONDAY).replace("\u00a0", " ") == "Staff & hours · Dec 14 – 20"
    assert ta.filters_label(0) == "Filters" and ta.filters_label(2) == "Filters (2 on)"


@pytest.mark.parametrize("page,box", [("team", "team_filters_box"), ("staff", "staff_filters_box")])
def test_on_a_phone_with_extra_large_text_the_filters_are_one_popover(monkeypatch, page, box):
    phone = access.Settings(layout="phone", text="xlarge")
    at = run_page(monkeypatch, page, PM, state={"rb_access": phone, ui.MY_PROGRAMS_KEY: [busy_program()]})
    assert errors(at) == []
    title = [plain(m.value) for m in at.markdown if "<h1" in m.value] or \
        [plain(t.value) for t in at.title]
    assert any("Dec 14" in t and "20" in t for t in title), title
    [found] = [b for b in blocks(at.main) if str(getattr(b, "key", "") or "") == box]
    labels = popover_labels(found)
    assert len(labels) == 1 and re.fullmatch(r"Filters( \(\d+ on\))?", labels[0]), labels


def test_on_a_phone_each_approval_rows_buttons_share_one_keyed_box(monkeypatch):
    phone = access.Settings(layout="phone", text="xlarge")
    at = run_page(monkeypatch, "team", PM, state={"rb_access": phone, ui.MY_PROGRAMS_KEY: [busy_program()]})
    assert errors(at) == [] and str(at.session_state["team_tabs"]).startswith("To approve")
    rows = keyed(at.main, "rb_decide_")
    assert rows
    for row in rows:
        assert labels_in(row) == ["Approve", "Decline", "Decide later"]
    # The note is left out on a phone while To approve is open: the first row is on the first screen.
    assert not [m for m in at.markdown if "rb-note" in m.value and "to approve" in m.value]
