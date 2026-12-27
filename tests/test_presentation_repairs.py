"""Repairs from the review of Tuesday's presentation path (docs/DEMO_SCRIPT.md): Who's working wraps instead of
cutting its titles; a best fit in Details is put on its booking right there; the Assign form and the Duties tab
say what they did where it was done; a range of times stays on one line; the script says what each screen shows
at every size. Invented data only: pages run on the invented sample, with data/raw/ pointed at an empty folder and
the clock pinned. Bookings and people are found by what they are, never by their invented names."""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, fixes, planning, skicover, store, ui
from roundup.views import assign, fill, home

from .test_pages import errors, open_as, run_page

ROOT = Path(__file__).resolve().parents[1]
PM, LEAD = "Program manager", "Leadership"
TODAY = date(2026, 12, 16)  # a Wednesday in the sample's committed weeks
SAT = date(2026, 12, 12)    # a Saturday with ski flex instructors on call and a full Recreation day


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 7, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    yield
    store.reset_demo_store()  # the shared store every visitor uses: as the next test expects it


@pytest.fixture
def reruns(monkeypatch):
    """Counts st.rerun: a click that saves in its callback is one run of the page."""
    import streamlit as st
    seen = {"rerun": 0}
    real = st.rerun

    def counted(*args, **kwargs):
        seen["rerun"] += 1
        return real(*args, **kwargs)
    monkeypatch.setattr(st, "rerun", counted)
    return seen


def _text(value: str) -> str:
    """Words as read: tags out, no-break spaces and word joiners as plain spaces, runs of space as one."""
    words = html.unescape(re.sub(r"<[^>]+>", " ", value)).replace(ui.NBSP, " ").replace(ui.WJ, "")
    return re.sub(r"\s+", " ", words).strip()


def _planned(role: str = PM) -> ui.Context:
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role), TODAY, db, plans, db.version())


# ---------------------------------------------------------------------------
# Home > Who's working: a list that wraps, never a canvas table cut at its edge
# ---------------------------------------------------------------------------
def test_whos_working_says_every_booking_in_full_with_its_time_and_each_name_opens_the_day():
    t = pd.Timestamp
    rows = [{"name": "Ash Example", "role": "instructor", "department": "Recreation", "first": t("2026-12-12 10:30"),
             "last": t("2026-12-12 18:30"), "hours": 5.25,
             "on": [("10:30 AM", "TB - Sample Charter Academy"), ("12:45 PM", "FTB - Sample Rehab Partners"),
                    ("5:15 PM", "IC - Sample Elementary School")], "ids": ["a", "b", "c"]},
            {"name": "Bo Example", "role": "intern", "department": "Recreation", "first": t("2026-12-12 08:00"),
             "last": t("2026-12-12 09:00"), "hours": 1.0, "on": [("8:00 AM", "Intern Front Desk")], "ids": ["d"]}]
    out = home.working_html(rows, SAT)
    words = _text(out)
    for when, title in rows[0]["on"]:  # every title whole, each on a line with its start time
        assert f"{when} {title}" in words
    assert "10:30 AM– 6:30 PM" in words and "5¼ hours" in words and "1 hour" in words
    assert f"10:30{ui.NBSP}AM–<wbr>6:30{ui.NBSP}PM" in out  # the hours may wrap after their dash, never in a time
    # One department for everyone: nothing says it, since it would say the same thing on every row.
    assert "Department" not in out and "department" not in _text(out).lower()
    # Several: each under its person's role, never a fifth column (extra-large text cut it at the box's edge).
    several = home.working_html([rows[0], {**rows[1], "department": "Adventure"}], SAT)
    assert ">Role and department<" in several and ">Department<" not in several
    assert "data-label='Role and department'" in several and "intern Adventure" in _text(several)
    assert several.count("<th scope='col'>") == 4
    # Each name is a button, and its row too, opening everything that person is on that day.
    buttons = re.findall(r"<button type='button' class='rb-who' data-rb-open=\"([^\"]+)\">([^<]+)</button>", out)
    assert [n for _, n in buttons] == ["Ash Example", "Bo Example"]
    asked = [__import__("json").loads(html.unescape(p)) for p, _ in buttons]
    assert asked[0] == {"ids": ["a", "b", "c"], "heading": "Ash Example · Sat Dec 12"}
    assert out.count("<tr data-rb-open=") == 2
    assert "rb-board-wrap rb-working" in out  # a frame that grows with its rows (ui.py's CSS)


def test_home_draws_whos_working_as_that_list_and_opens_a_persons_day(monkeypatch):
    # Whole center keeps Who's working (one program's Team day shows the same people, so it has none).
    at = open_as(monkeypatch, "home", LEAD, {"day": SAT.isoformat()})
    assert errors(at) == [] and at.session_state["home_view"] == "By program"  # Whole center's first picture
    assert not [d for d in at.dataframe if "Scheduled on" in list(d.value.columns)]  # no canvas table
    [board] = [m.value for m in at.markdown if "rb-working" in m.value]
    assert "Scheduled on" in board and board.count("class='rb-who'") >= 3
    assert home.WORKING_HINT_PLANNER in [c.value for c in at.caption]
    assert home.WORKING_HINT.startswith("Click a person")
    # Time blocks draw their own clickable grid on the same page: one click handler for both, so no clash.
    at.segmented_control(key="home_view").set_value("Time blocks").run()
    assert errors(at) == [] and at.session_state["home_view"] == "Time blocks"
    assert any("rb-overlay" in str(m.value) for m in at.markdown)


def _paths(node, want, path=()):
    """Where in the page's tree the blocks `want` picks sit: each one's path of child positions."""
    for i, child in getattr(node, "children", {}).items():
        if want(child):
            yield path + (i,)
        yield from _paths(child, want, path + (i,))


def test_switching_homes_view_keeps_the_tabs_under_it_in_place(monkeypatch):
    """Leadership's Time blocks to Timeline moved what's under the day up and down (layout shift 0.68 at
    1366x768): each view drew a different number of things, so the tabs under it came at another place in the
    page and were drawn anew. The day is one box now, whatever view is in it, and the box keeps its last height
    until the new view is drawn (ui._theme_marker's hold watches it go stale and come back). The tabs became quiet
    links with their counts (Vehicles & rooms, Team availability): they keep their place the same way."""
    def links_at(view: str) -> tuple:
        at = open_as(monkeypatch, "home", PM, {"day": SAT.isoformat()}, view_depts=["Recreation"], home_view=view)
        assert errors(at) == [] and at.session_state["home_view"] == view
        found = list(_paths(at.main, lambda b: str(getattr(b, "key", "") or "") == "home_under_links"))
        assert len(found) == 1, view
        labels = [str(p.proto.label) for p in at.main.get("page_link")]
        assert any(x.startswith("Vehicles & rooms: ") for x in labels), labels
        assert any(x.startswith("Team availability: ") for x in labels), labels
        return found[0]
    assert len({links_at(view) for view in home.VIEWS}) == 1
    js = ui._theme_marker()
    assert home.DAY_BOX.startswith("rb_hold_") and "[data-stale=\"true\"]" in js
    assert "attributeFilter: ['data-stale']" in js


def test_the_rail_counts_on_call_instructors_only_in_the_programs_on_screen(monkeypatch):
    """A Recreation manager's rail said "On call: 2 ski flex instructors"."""
    def rail(*depts: str) -> str:
        at = open_as(monkeypatch, "home", PM, {"day": SAT.isoformat()}, view_depts=list(depts))
        assert errors(at) == []
        [duty] = [m.value for m in at.markdown if "<dt>Manager</dt>" in m.value]
        return _text(duty)
    assert "On call" not in rail("Recreation")
    assert "On call 2 ski flex instructors" in rail("Ski & Snowboard")


# ---------------------------------------------------------------------------
# Details: the best fit first, put on the booking right there
# ---------------------------------------------------------------------------
def _need_with_a_fit(ctx: ui.Context) -> dict:
    """A booking still to come that needs an instructor or more staff, whose best fit breaks no conflict."""
    ski = skicover.inputs(ctx.snap)
    for ev in ctx.snap.events.sort_values("start").to_dict("records"):
        if ev["start"] < pd.Timestamp(TODAY) or ctx.status(pd.Series(ev)).rule_id not in ("need_instructor",
                                                                                           "need_staff"):
            continue
        if ski is not None and skicover.is_sheet_lesson(ev, ski):
            continue  # a ski sheet lesson's best fit is from its Who could cover lists (tests/test_ski_cover.py)
        got = fixes.best_add(ev, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans)
        if got is not None and not got[0].breaks_conflict and not str(ev["event_id"]).startswith("duty-"):
            return ev
    raise AssertionError("the sample has no booking to come that needs someone free to take it")


def test_best_add_is_the_first_free_person_who_breaks_nothing_with_what_preview_says():
    ctx = _planned()
    ev = _need_with_a_fit(ctx)
    fit, new, person = fixes.best_add(ev, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans)
    free = fixes.free_people(ev, ctx.snap.events, ctx.snap.staff, ctx.plans)
    assert person["staff_id"] in [p["staff_id"] for p in free]
    asg = {"event_id": ev["event_id"], "kind": "staff", "value": person["staff_id"], "replaces": ""}
    said = planning.preview(ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, assignment=asg)
    said = said[~said["severity"].isin(("approved", "cleared"))]
    assert sorted(said["key"]) == sorted(new["key"])  # what it would break, as the Assign form says it
    assert fit.rows == (asg,) and not fit.breaks_conflict
    # Why, in words that are true of the booking: its program's team, else its department, else nothing.
    assert fixes.pool_words(ev) == "on this program's team"  # the sample's need has a staff pool (config)
    assert fixes.pool_words({"program_code": None, "title": "Open the building", "department": "Lodge"}) == "in Lodge"
    assert fixes.pool_words({"program_code": None, "title": "Open the building", "department": C.UNASSIGNED}) == ""


def _away_from(ctx: ui.Context, ev: dict) -> str:
    """Whom the best fit takes the place of: someone on it who is on time off then (fixes.need_of), else ""."""
    need = next((n for n in fill.needs_here(ctx, ev) if n["kind"] in ("instructor", "staff")), None)
    return ctx.staff_name(need["replaces"]) if need is not None and need["replaces"] else ""


def test_details_put_the_best_fit_on_the_booking_in_place_with_undo(monkeypatch, reruns):
    ctx = _planned()
    ev = _need_with_a_fit(ctx)
    away = _away_from(ctx, ev)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()},
                 _rb_dialog={"ids": [ev["event_id"]], "page": "home", "heading": ""})
    assert errors(at) == []
    [box] = at.get("dialog")
    said = _text(" ".join(m.value for m in box.markdown))
    name = re.search(r"How to fix: (.+?) is the best fit: on this program's team and free for the whole block\.",
                     said).group(1)
    assert "breaks no rule Roundup checks" in said and "Free then:" in said
    # Free then is a row per person that wraps (a canvas table cut "Just after" at the pop-up's edge), each with
    # Assign (the Assign pop-up on them, views/fill.py); the first is the best fit.
    assert not box.dataframe
    free = [m.value for m in box.get_by_key(f"rb_free_rows_{ui.wkey('dlg', ev['event_id'])}").markdown]
    assert free and f">{html.escape(name)}" in free[0] and "Best fit" in _text(free[0])
    assert len([b for b in box.button if b.label == "Assign"]) == len(free)
    # The Assign form's buttons: Assign and publish (primary, the publish icon, as every Publish), then a draft.
    [go] = [b for b in box.button if b.label == "Assign and publish"]
    assert (go.proto.type, go.proto.icon) == ("primary", ":material/publish:")
    assert [b.label for b in box.button if b.key and b.key.startswith(go.key.removesuffix("-publish"))] == [
        "Assign and publish", "Save as a draft"]
    # The other ways stay under it: a button worded by each thing the booking needs (the Assign pop-up).
    wanted = [fill.button_words(ctx, n) for n in fill.needs_here(ctx, ev)]
    assert wanted and set(wanted) <= {b.label for b in box.button}
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    go.click().run()
    assert errors(at) == [] and reruns["rerun"] == 0  # saved in its callback: one run
    added = db.rows("assignments").iloc[-1]
    assert len(db.rows("assignments")) == before + 1
    assert (added["event_id"], added["status"], added["kind"]) == (ev["event_id"], store.PUBLISHED, "staff")
    [box] = at.get("dialog")  # still open on the booking, saying what it did, with Undo beside it
    said = _text(" ".join(m.value for m in box.markdown))
    what = name + (f" instead of {away}" if away else "")  # in the place of someone on time off then
    assert f"Assigned: {what} on {assign.full_stop(ev['title'])} It's on" in said and "is the best fit" not in said
    [undo] = [b for b in box.button if b.label == "Undo"]
    assert (undo.proto.type, undo.proto.icon) == ("tertiary", ":material/undo:")
    undo.click().run()
    assert errors(at) == [] and len(db.rows("assignments")) == before
    [box] = at.get("dialog")
    back = f", and {away} is back on it." if away else "."
    assert f"Undone: {name} is off {ev['title']} again{back}" in _text(" ".join(m.value for m in box.markdown))


def test_a_title_that_ends_in_initials_ends_the_sentence_once(monkeypatch):
    """'Assigned: … on Ski lesson · G.S.. It's on Home…' had two periods: a ski or riding lesson's title ends in
    the initials of whom it's for, and so in a period of its own."""
    assert assign.full_stop("Ski lesson · G.S.") == "Ski lesson · G.S."
    assert assign.full_stop("IC - Winter Session 1") == "IC - Winter Session 1."
    said = {}
    ctx = SimpleNamespace(store=SimpleNamespace(get=lambda *a: None, add=lambda *a, **k: 7),
                          view=SimpleNamespace(role=LEAD))
    monkeypatch.setattr(assign, "publish_drafts", lambda *a, **k: 1)
    monkeypatch.setattr(assign, "note", lambda message, where="", ok=True, **_: said.update({where: message}))
    asg = {"event_id": "ski:x", "kind": "staff", "value": "s1"}
    assign.save_assignment(ctx, asg, "Pat on Ski lesson · G.S.", "Pat", "Ski lesson · G.S.", "k", True)
    assign.save_assignment(ctx, asg, "Pat on Ski lesson · G.S.", "Pat", "Ski lesson · G.S.", "d", False)
    assert said["k-said"].startswith("Assigned: Pat on Ski lesson · G.S. It's on Home")
    assert said["d-said"] == "Draft added: Pat on Ski lesson · G.S. Publish it on Assignments → Drafts."
    assert not any(".." in s for s in said.values())


def test_details_name_a_department_the_calendar_chip_does_not():
    """Details led with "Equestrian Equestrian · individual lesson": the chip names the calendar, so a department
    of the same name is left out; one the chip doesn't name stays."""
    from roundup import calendars
    cal = next(k for k in C.CALENDARS if calendars.label(k) == "Equestrian")
    ev = {"department": "Equestrian", "event_type": "individual lesson"}
    assert ui.kind_line(ev, [cal]) == ui.type_label(ev)
    assert ui.kind_line({**ev, "department": "Lodge"}, [cal]) == f"Lodge · {ui.type_label(ev)}"
    assert ui.kind_line({**ev, "department": ""}, [cal]) == ui.type_label(ev)


def test_leadership_assigns_the_best_fit_from_details_and_it_counts_at_once(monkeypatch, reruns):
    """The owner, Dec 21, 2026: Leadership assigns instructors and fixes problems the way a program manager does,
    in every program, and its yes is final. Its Details offer the same best fit with Assign and publish, and one
    click puts the person on the booking, published, under Leadership's name. Its menu has the pages to do it."""
    sections, _ = ui.menu_for(LEAD)
    mine = {k for _, keys in sections for k in keys}
    assert {"conflicts", "needs", "assign", "team"} <= mine
    ctx = _planned(LEAD)
    ev = _need_with_a_fit(ctx)
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()},
                 _rb_dialog={"ids": [ev["event_id"]], "page": "home", "heading": ""})
    assert errors(at) == []
    [box] = at.get("dialog")
    said = _text(" ".join(m.value for m in box.markdown))
    assert "is the best fit" in said and "Who needs to know:" in said
    [go] = [b for b in box.button if b.label == "Assign and publish"]
    assert (go.proto.type, go.proto.icon) == ("primary", ":material/publish:")
    wanted = [fill.button_words(ctx, n) for n in fill.needs_here(ctx, ev)]  # the Assign pop-up, worded by the need
    assert wanted and set(wanted) <= {b.label for b in box.button}
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    go.click().run()
    assert errors(at) == [] and reruns["rerun"] == 0  # saved in its callback: one run
    assert len(db.rows("assignments")) == before + 1
    added = db.rows("assignments").iloc[-1]
    assert (added["event_id"], added["status"], added["created_by_role"]) == (ev["event_id"], store.PUBLISHED, LEAD)
    assert set(db.rows("audit_log").tail(2)["role"]) == {LEAD}  # added, then published, both Leadership's
    [box] = at.get("dialog")
    assert "Assigned: " in _text(" ".join(m.value for m in box.markdown))


def test_a_pop_up_reads_the_store_again_after_a_change_saved_in_it():
    """A pop-up is a fragment: a click in it runs only the pop-up, with the page's last context. ui.fresh reads
    the plans again once the store has changed, and only then."""
    ctx = _planned()
    assert ui.fresh(ctx) is ctx
    ev = _need_with_a_fit(ctx)
    person = fixes.free_people(ev, ctx.snap.events, ctx.snap.staff, ctx.plans)[0]
    ctx.store.add("assignments", PM, "Invented: someone on it", created_by_role=PM, status="published",
                  event_id=ev["event_id"], kind="staff", value=person["staff_id"], replaces="")
    now = ui.fresh(ctx)
    assert now is not ctx and now.version == ctx.store.version()
    assert person["staff_id"] in now.event(ev["event_id"])["staff"]
    assert person["staff_id"] not in ctx.event(ev["event_id"])["staff"]
    assert ui.fresh(now) is now
    # A context not read from the store this way (tests, the TV board) is left as it is.
    assert ui.fresh(ui.Context(ctx.snap, ctx.violations, ctx.attention, ctx.view, TODAY, ctx.store)) is not None


# ---------------------------------------------------------------------------
# The Assign pop-up: one run, and what it did said in the pop-up
# ---------------------------------------------------------------------------
def test_assign_and_publish_says_what_it_did_in_the_pop_up_in_one_run(monkeypatch, reruns):
    ctx = _planned()
    ev = _need_with_a_fit(ctx)
    _, _, person = fixes.best_add(ev, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans)
    at = run_page(monkeypatch, "assign", PM, {"event": ev["event_id"]})
    assert errors(at) == []
    form = f"dlg-{ev['event_id']}"
    at.selectbox(key=f"{form}-who").set_value(person["staff_id"]).run()
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("assignments"))
    go = at.button(key=f"{form}-publish")
    assert (go.proto.type, go.proto.icon) == ("primary", ":material/publish:")
    go.click().run()
    assert errors(at) == [] and reruns["rerun"] == 0
    assert len(db.rows("assignments")) == before + 1 and db.rows("assignments").iloc[-1]["status"] == store.PUBLISHED
    assert at.session_state["_rb_assign"]["event_id"] == ev["event_id"]  # the pop-up stays, saying so
    [box] = at.get("dialog")
    assert any("rb-fill-done" in m.value and "Filled" in m.value for m in box.markdown)  # "✓ Filled · …"
    assert at.selectbox(key=f"{form}-who").value is None  # nothing picked: nothing to add twice
    # Said there only, not at the top of the page behind the pop-up.
    assert sum("rb-done" in m.value for m in at.markdown) == sum("rb-done" in m.value for m in box.markdown) == 1


# ---------------------------------------------------------------------------
# Assignments > Duties: said under the list, where the buttons were; no "Publish 0 drafts"
# ---------------------------------------------------------------------------
def _ctx_for(db) -> SimpleNamespace:
    """A stand-in context: the store, the role, its rights and what Roundup keeps (no bookings: each published draft
    is then said in the plain words, "Published 1 duty")."""
    return SimpleNamespace(store=db, view=SimpleNamespace(role=PM), snap=SimpleNamespace(mode="sample"),
                           can=lambda right: store.can(PM, right), plans=planning.Plans.from_store(db), by_id={},
                           staff_name=lambda staff_id: str(staff_id))


def test_publish_and_remove_on_duties_say_what_they_did_under_the_list(monkeypatch):
    import streamlit as st
    state: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    db = store.Store.open("sample")
    duty = db.add("duties", PM, "Invented duty", title="Invented duty", kind="barn", department="Equestrian",
                  day="2026-12-18", start_time="08:00", end_time="09:00", staff_id="", location="",
                  status="draft", created_by_role=PM)
    assign._publish_duties(_ctx_for(db), [duty], [])
    assert assign.DONE not in state  # not the page's own line at the top, out of view
    ok, said = state[assign.NOTES][assign.DUTIES]
    assert ok and said == "Published 1 draft: everyone in Roundup sees it now."  # a real singular
    assign._remove_duties(_ctx_for(db), [duty])
    assert state[assign.NOTES][assign.DUTIES] == (True, "Removed 1 duty.")
    assign._remove_duties(SimpleNamespace(**{**vars(_ctx_for(db)), "view": SimpleNamespace(role="Volunteer")}),
                          [int(db.rows("duties").iloc[0]["id"])])
    assert state[assign.NOTES][assign.DUTIES][0] is False  # a refusal, in the same place


def test_duties_offer_publish_only_when_a_ticked_duty_has_a_draft(monkeypatch):
    import contextlib

    import streamlit as st
    drawn: list[str] = []
    monkeypatch.setattr(st, "container", lambda **kw: contextlib.nullcontext())
    monkeypatch.setattr(st, "button", lambda label, **kw: drawn.append(label))
    monkeypatch.setattr(ui, "action_button", lambda kind, label, key, spoken="", **kw: drawn.append(label))
    db = store.Store.open("sample")
    published = [int(i) for i in db.rows("duties", status=store.PUBLISHED)["id"]
                 if not assign._duty_changes(db, [int(i)])][:2]
    assign.duty_actions(_ctx_for(db), published)
    assert drawn == ["Open", "Remove 2"]  # nothing to publish: no greyed-out "Publish 0 drafts"
    drawn.clear()
    draft = db.add("duties", PM, "Invented duty", title="Invented duty", kind="barn", department="Equestrian",
                   day="2026-12-18", start_time="08:00", end_time="09:00", staff_id="", location="",
                   status="draft", created_by_role=PM)
    assign.duty_actions(_ctx_for(db), [*published, draft])
    assert drawn == ["Publish 1 draft", "Open", "Remove 3"]


def test_the_duties_tab_says_what_its_buttons_did_inside_the_tab(monkeypatch):
    at = open_as(monkeypatch, "assign", PM, None,
                 **{assign.NOTES: {assign.DUTIES: (True, "Published 1 draft: everyone in Roundup sees it now.")}})
    assert errors(at) == []
    tabs = {t.label: t for t in at.tabs}
    duties = tabs["Duties"]
    assert any("Published 1 draft" in m.value and "rb-done" in m.value for m in duties.markdown)
    assert not any("Published 1 draft" in m.value for t in at.tabs if t.label != "Duties" for m in t.markdown)


# ---------------------------------------------------------------------------
# Words that stay together; short bars that name themselves
# ---------------------------------------------------------------------------
def test_a_board_cell_keeps_each_count_with_its_noun_and_a_name_with_its_number():
    nb = ui.NBSP
    assert ui.keep_counts("Group lesson · 2 riders") == f"Group lesson{nb}· 2{nb}riders"
    assert ui.keep_counts("SH - Winter Session 1") == f"SH - Winter Session{nb}1"
    assert ui.keep_counts("Staffing unknown · 1 volunteer") == f"Staffing unknown{nb}· 1{nb}volunteer"
    for kept in ("12/19 class", "9:30", "AM/PM"):
        assert ui.keep_counts(kept) == kept, kept
    from roundup.views import programs
    cell = programs._cell("Group lesson · 2 riders", "equestrian", small="1 volunteer")
    assert f"2{nb}riders" in html.unescape(cell) and f"1{nb}volunteer" in html.unescape(cell)


def test_a_short_bar_names_itself_in_the_empty_time_after_it():
    """A 15-minute "Open the building" had no label; "Sample Climbing Night" was called "Sample"."""
    assert ui._code({"title": "Sample Climbing Night"}) == "Climbing"
    assert ui._code({"title": "Open the building"}) == "Open"
    assert ui._code({"title": "AR - Sample Group", "program_code": "AR"}) == "AR"
    t = pd.Timestamp
    short = {"cal": "rec", "lane": 0, "s": t("2026-12-16 07:45"), "e": t("2026-12-16 08:00")}
    later = {"cal": "rec", "lane": 0, "s": t("2026-12-16 10:00"), "e": t("2026-12-16 11:00")}
    beside = {"cal": "rec", "lane": 1, "s": t("2026-12-16 08:00"), "e": t("2026-12-16 09:00")}
    items = [short, later, beside]
    assert ui.next_start(items, short, t("2026-12-16 18:00")) == later["s"]  # up to the next bar on its row
    assert ui.next_start(items, later, t("2026-12-16 18:00")) == t("2026-12-16 18:00")  # or the day's end
    # The "Now" line after a bar stops its label there (it would run across the line); in the bar, it doesn't.
    assert ui.next_start(items, short, t("2026-12-16 18:00"), t("2026-12-16 09:40")) == t("2026-12-16 09:40")
    assert ui.next_start(items, later, t("2026-12-16 18:00"), t("2026-12-16 10:30")) == t("2026-12-16 18:00")
    assert "toDate(datum.n)" in Path(ui.__file__).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Conflicts: the kinds on a row of their own, under the bottom line (Wave 16: the Show choices, the dates and the
# rules picker left; the kinds row and the dates' segmented control took their place)
# ---------------------------------------------------------------------------
def test_conflicts_kinds_have_a_row_of_their_own(monkeypatch):
    """Beside the dates and the rules, "Not a problem" wrapped to a second row at 1366 wide and less: the kinds that
    filter now sit on a row of their own, never inside a column."""
    at = run_page(monkeypatch, "conflicts", PM)
    assert errors(at) == []
    assert [p.key for p in at.main.pills] == ["conf_kinds"]
    assert not [p for col in at.columns for p in col.pills]
    assert not [s for s in at.main.segmented_control if s.label == "Show"]


def test_conflicts_draws_its_bottom_line_before_the_kinds_under_it(monkeypatch):
    """Filled in after the filters, the bottom line pushed them and every card down once they were on screen
    (layout shift 0.48 at 1280x720, 0.96 at 1920 for Leadership). The bottom line is drawn first, then the kinds,
    and a change of dates redraws it in place."""
    from roundup.views import conflicts
    order: list[str] = []
    real_bottom, real_kinds = conflicts._bottom, conflicts._kinds_row
    monkeypatch.setattr(conflicts, "_bottom", lambda *a, **k: (order.append("bottom line"), real_bottom(*a, **k))[1])
    monkeypatch.setattr(conflicts, "_kinds_row", lambda *a, **k: (order.append("kinds"), real_kinds(*a, **k))[1])
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == [] and order == ["bottom line", "kinds"]

    def bottom_line() -> str:
        return _text(" ".join(m.value for m in at.markdown if "rb-bluf" in m.value))
    at.segmented_control(key="conf_range").set_value("week").run()
    assert errors(at) == [] and order[-2:] == ["bottom line", "kinds"]
    assert "this week" in bottom_line()


# ---------------------------------------------------------------------------
# The script says what the screens show, at every size
# ---------------------------------------------------------------------------
SCRIPT = (ROOT / "docs" / "DEMO_SCRIPT.md").read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_the_script_says_where_fix_first_is_at_every_size():
    """At 1280x720 with the sidebar open the old rail dropped below the schedule and its tabs: "on the right" sent
    the presenter looking for it. Home, round 2: Fix first sits beside the day (columns side by side from a tablet
    up) and right under the chips on a phone (tests/test_home_round2.py checks that order)."""
    flat = _flat(SCRIPT)
    assert "**Needs attention**" not in flat and "**Fix first**, on the right" not in flat
    assert "**Fix first**, beside the day (on a phone, under the chips)" in flat


def test_the_script_clicks_a_name_in_whos_working_as_the_screen_says():
    flat = _flat(SCRIPT)
    assert "Tick the row of the instructor" not in flat
    assert "Click the name of the instructor who is on three things" in flat
    assert home.WORKING_HINT.startswith("Click a person")


def test_the_script_promises_only_what_every_size_shows():
    flat = _flat(SCRIPT)
    # How many blocks fit depends on the width (beside the rail since Home, round 2): Later shows the rest.
    assert "shows the last two of those lessons" not in flat
    assert "the later blocks are one click away with **Later →**." in flat
    # The chips' Only problems is still picked when By program comes back: Show all first, so every program shows.
    assert "Only what needs attention" not in flat  # the chips replaced that switch
    focus, whole = flat.index("Click **Only problems**"), flat.index("to **By program** again")
    assert "Click **Show all** and switch **Show the day as** to **By program** again" in flat
    assert focus < whole
    # A date typed into the box takes effect when the box loses focus (Streamlit's date input), not on Enter.
    assert "(or the date box)" not in flat and "the date box)." not in flat
    assert "a date typed into the box takes effect once you click away from it" in flat


def test_the_script_shows_the_best_fit_put_on_in_place():
    """The cycling club's Details: the best fit first, Assign and publish right there, Undo beside what it did."""
    flat = _flat(SCRIPT)
    assert "**Details** opens on **How to fix**: the best fit" in flat
    assert "Click **Assign and publish**: they're on the lesson at once" in flat and "**Undo**" in flat
    assert ui.ACTION_WORDS["Assign and publish"] == "publish" and ui.ACTION_WORDS["Undo"] == "undo"


# ---------------------------------------------------------------------------
# The review of these repairs: volunteers counted, an Undo that can put it all back, notes that agree
# ---------------------------------------------------------------------------

def test_whos_working_lists_staff_only_and_counts_volunteers():
    """Who's working never gives a volunteer a row, a name or hours (as Staff & hours): one counted line."""
    ctx = _planned(LEAD)
    rows = home.working_rows(ctx, TODAY)
    vol_names = {ctx.staff_name(s) for s in ctx.volunteer_ids}
    assert rows and vol_names and not {r["name"] for r in rows} & vol_names
    board = home.working_html(rows, TODAY)
    assert not [v for v in vol_names if v in board]
    n = home.volunteers_working(ctx, TODAY)
    assert n > 0  # the sample's volunteer ski instructors teach that Wednesday
    assert home.volunteers_line(n) == f"Volunteers aren't listed here. {n} have time on the shared calendars this day."
    assert home.volunteers_line(1).startswith("Volunteers aren't listed here. 1 has ") and home.volunteers_line(0) == ""


def test_home_counts_volunteers_under_whos_working_and_names_none(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD, {"day": TODAY.isoformat()})
    assert errors(at) == []
    [board] = [m.value for m in at.markdown if "rb-working" in m.value]
    assert "Volunteers aren't listed here. 3 have time" in _text(board) and ">volunteer<" not in board
    assert home.WORKING_HINT_PLANNER in [c.value for c in at.caption]


def test_assign_and_publish_keeps_undo_only_when_it_closed_no_offer(monkeypatch, reruns):
    """Publishing closes the offers it fills (people asked see "Filled"); Undo can't open them again, so after
    such a publish there's no Undo, and the note says who was told."""
    ctx = _planned()
    ev = _need_with_a_fit(ctx)
    at = open_as(monkeypatch, "home", PM, {"day": TODAY.isoformat()},
                 _rb_dialog={"ids": [ev["event_id"]], "page": "home", "heading": ""})
    assert errors(at) == []
    db = at.session_state["_rb_store_sample"]
    free = [s for s in ctx.snap.staff["staff_id"] if s not in ctx.volunteer_ids][:2]
    assert db.offer_shift(PM, ev["event_id"], "instructor", free)
    [box] = at.get("dialog")
    [go] = [b for b in box.button if b.label == "Assign and publish"]
    go.click().run()
    assert errors(at) == [] and reruns["rerun"] == 0
    assert set(db.rows("shift_offers")["status"]) == {store.OFFER_FILLED}
    [box] = at.get("dialog")
    said = _text(" ".join(m.value for m in box.markdown))
    assert "The 2 people asked to pick it up see it's filled." in said
    assert not [b for b in box.button if b.label == "Undo"]


def test_details_notes_leave_out_who_cant_make_it_and_unnamed_volunteers():
    from roundup import people
    roster = people.Roster(names={"pat-example": "Pat Example", "lee-sample": "Lee Sample"},
                           roles={"pat-example": "staff", "lee-sample": "staff"})
    notes = "Lesson Time: 2:15pm – 3:30pm | Staff: Pat, Lee | Interns/Volunteer: Wren, 1 needed"
    plain = {"notes": notes, "tags": []}
    assert people.shown_notes(plain, roster, True) == notes.replace(" | ", " · ")  # as written
    declined = {"notes": notes, "tags": [f"{planning.DECLINED_TAG}:pat-example"]}  # Pat can't make it
    assert "Staff: Lee ·" in people.shown_notes(declined, roster, True)
    assert "Pat" not in people.shown_notes(declined, roster, True)
    both = {"notes": notes, "tags": [f"{planning.DECLINED_TAG}:pat-example", f"{planning.DECLINED_TAG}:lee-sample"]}
    assert "Staff" not in people.shown_notes(both, roster, True)  # a line left with nobody goes
    unnamed = people.shown_notes(plain, roster, False)
    assert "Wren" not in unnamed and "Interns/Volunteer: 1 needed" in unnamed
    only_names = {"notes": "Staff: Pat | Volunteer: Wren", "tags": []}
    assert people.shown_notes(only_names, roster, False) == "Staff: Pat"
    assert people.helpers_line("Volunteer: Wren, 2 needed", False) == "2 needed"
    assert people.helpers_line("Volunteer: Wren, 2 needed", True) == "Wren, 2 needed"


def test_a_duty_put_on_from_details_says_where_to_change_it():
    assert "To change it, use Assignments → Duties." in Path(assign.__file__).read_text(encoding="utf-8")
