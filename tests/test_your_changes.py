"""Your changes (Assignments' tab for a role that plans, views/changes_view.py on roundup/changes.py) and where a change shows
(ui.where_it_shows): the changes made as this role today or this week, newest first, each opening its booking in
Details, Undo beside an assignment (store.remove through store.RIGHTS, with an audit line), never a volunteer's name
and never a reason; Home's rail counts today's; the line that says a change was made links to where it shows, and a
publish names each change.

Invented people and bookings, or the invented sample, which is never named here. The pages run in sample mode with
data/raw/ pointed at an empty folder, and Utah's clock is pinned, so nothing depends on the real time of day."""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import calendars, data, planning, rules, store, ui
from roundup.store import Store
from roundup.views import assign, changes_view, home

from .conftest import ev, events, person, staff_df
from .test_pages import errors, open_as

PM, STAFF, LEAD, VT = "Program manager", "Staff member", "Leadership", "Volunteer team"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning, inside the sample's dates


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)  # never the real time of day


def fresh() -> Store:
    """An empty in-memory store (no seed)."""
    return Store.open("sample", seed=C.ROOT / "does-not-exist.json")


def crew() -> pd.DataFrame:
    return staff_df(person("ash-ridge", name="Ash Ridge"), person("bay-cedar", name="Bay Cedar"),
                    person("dee-fern", role="volunteer", name="Dee Fern", hourly=False, department="Volunteers"))


def bookings() -> pd.DataFrame:
    return events(
        ev("AR - Morning Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["ash-ridge"],
           event_id="group"),
        ev("TB - Open Lesson", start="2026-12-18 10:00", end="2026-12-18 11:00", event_type="individual lesson",
           staff=[], notes="NOT STAFFED", event_id="open"),
        ev("HR - Helped Group", start="2026-12-17 15:00", end="2026-12-17 16:00", staff=["bay-cedar"], event_id="vol",
           notes="Volunteers: 2 needed"))


def context(db: Store, role: str = PM) -> ui.Context:
    staff = crew()
    plans = planning.Plans.from_store(db)
    if not store.can(role, "publish"):
        plans = plans.published_only()
    merged = calendars.assign(planning.merge(bookings(), plans, staff), staff)
    snap = SimpleNamespace(events=merged, staff=staff, mode="sample", window=(None, None),
                           resources=pd.DataFrame(columns=["resource_id", "name"]))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=ui.View(role=role), default_day=NOW.date(), store=db, plans=plans)


def at_time(monkeypatch, when: datetime) -> None:
    monkeypatch.setattr(data, "mountain_now", lambda: when)


def words(value: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", value)).replace(ui.NBSP, " ").replace("\u2060", "")
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# The list (pure)
# ---------------------------------------------------------------------------
def test_your_changes_are_this_roles_own_newest_first_today_or_this_week(monkeypatch):
    db = fresh()
    at_time(monkeypatch, datetime(2026, 12, 14, 9, 0))  # Monday: this week, not today
    db.add("assignments", PM, "First: a room", event_id="group", kind="room", value="Board Room", status="published",
           created_by_role=PM)
    at_time(monkeypatch, datetime(2026, 12, 13, 16, 0))  # last week's Sunday: neither
    db.add("assignments", PM, "Last week", event_id="group", kind="room", value="MPR2", status="draft",
           created_by_role=PM)
    at_time(monkeypatch, datetime(2026, 12, 16, 6, 0))
    db.add("assignments", PM, "Second: Bay on the open lesson", event_id="open", kind="staff", value="bay-cedar",
           status="published", created_by_role=PM)
    at_time(monkeypatch, datetime(2026, 12, 16, 6, 30))
    db.add("assignments", LEAD, "Leadership's, not this role's", event_id="group", kind="vehicle", value="V12",
           status="published", created_by_role=LEAD)
    at_time(monkeypatch, datetime(2026, 12, 16, 6, 45))
    db.add("assignments", PM, "Third: a van", event_id="group", kind="vehicle", value="V03", status="draft",
           created_by_role=PM)
    at_time(monkeypatch, datetime(2026, 12, 16, 9, 0))
    db.add("assignments", PM, "After the clock", event_id="group", kind="room", value="MPR3", status="draft",
           created_by_role=PM)
    at_time(monkeypatch, NOW)
    ctx = context(db)
    today = changes_view.lines_for(ctx, "Today", NOW)
    assert [r["summary"] for r in today] == ["Third: a van", "Second: Bay on the open lesson"]
    week = changes_view.lines_for(ctx, "This week", NOW)
    assert [r["summary"] for r in week] == ["Third: a van", "Second: Bay on the open lesson", "First: a room"]
    assert [r["event_id"] for r in week] == ["group", "open", "group"]  # each opens its booking
    assert all(changes_view.can_undo(ctx, r, NOW) for r in week)  # a planner's assignments: Undo takes each back
    assert [r["summary"] for r in changes_view.lines_for(context(db, LEAD), "Today", NOW)] == [
        "Leadership's, not this role's"]
    # Home's rail counts today's.
    monkeypatch.setitem(ui.PAGES, "assign", object())
    assert home.changes_today(ctx) == 2 and home.changes_today(context(db, STAFF)) == 0


def test_assign_and_publish_is_one_change_said_once(monkeypatch):
    """"Assign and publish" adds a draft and publishes it in the same click (assign.save_assignment): Your changes
    says it once, "Published: …", with Undo, and Home's rail counts one. A draft published later keeps its line."""
    db = fresh()
    at_time(monkeypatch, NOW - timedelta(seconds=2))
    a = db.add("assignments", PM, "Draft: Bay Cedar on TB - Open Lesson", event_id="open", kind="staff",
               value="bay-cedar", status="draft", created_by_role=PM)
    at_time(monkeypatch, NOW - timedelta(seconds=1))
    db.publish(PM, "assignments", [a], "Published: Bay Cedar on TB - Open Lesson")
    at_time(monkeypatch, NOW)
    ctx = context(db)
    [line] = changes_view.lines_for(ctx, "Today", NOW)
    # The saved words name the booking as Home does (changes.named_summary, Wave 22); the store keeps them as saved.
    assert line["summary"] == "Published: Bay Cedar on Teambuilding · Open Lesson" and line["action"] == "published"
    assert {int(r["record_id"]) for r in line["rows"]} == {a} and changes_view.can_undo(ctx, line, NOW)
    monkeypatch.setitem(ui.PAGES, "assign", object())
    assert home.changes_today(ctx) == 1


def test_a_draft_and_its_later_publish_are_one_line_that_opens_its_booking(monkeypatch):
    db = fresh()
    at_time(monkeypatch, NOW - timedelta(hours=2))
    a = db.add("assignments", PM, "Draft: Bay Cedar on AR - Morning Group", event_id="group", kind="staff",
               value="bay-cedar", replaces="ash-ridge", status="draft", created_by_role=PM)
    at_time(monkeypatch, NOW - timedelta(hours=1))
    db.publish(PM, "assignments", [a], "Published: Bay Cedar on AR - Morning Group")
    at_time(monkeypatch, NOW)
    ctx = context(db)
    [published] = changes_view.lines_for(ctx, "Today", NOW)  # the draft's own line goes: the publish says it
    assert published["action"] == "published" and changes_view.can_undo(ctx, published, NOW)
    assert {int(r["record_id"]) for r in published["rows"]} == {a}
    line = changes_view.line_html(ctx, published, NOW)
    assert ui.open_attr(["group"], "Archery · Morning Group") in line and "class='rb-who rb-yc-kind'" in line
    assert words(line) == "6:00 AM Published: Bay Cedar on Archery · Morning Group See it"
    # Undo takes it back (store.remove through store.RIGHTS), with an audit line of its own; the swap undone puts
    # Ash back by itself.
    row = db.get("assignments", a)
    ui._undo_plan(ctx, row, "AR - Morning Group", "yc-test")
    assert db.get("assignments", a) is None
    log = db.rows("audit_log")
    last = log.iloc[-1]
    assert (last["action"], last["role"], int(last["record_id"])) == ("removed", PM, a)
    assert last["summary"] == "Undone: Ash Ridge is back on AR - Morning Group, in place of Bay Cedar"
    assert context(db).by_id["group"]["staff"] == ["ash-ridge"]
    # The booking gone from Roundup's copy: the line still says what was done, and opens nothing.
    gone = {**published, "event_id": "", "event_ids": []}
    assert "data-rb-open" not in changes_view.line_html(ctx, gone, NOW)
    # A role that doesn't assign gets no Undo.
    b = db.add("assignments", PM, "Again", event_id="group", kind="room", value="Board Room", status="published",
               created_by_role=PM)
    assert not ui._undoable(context(db, STAFF), db.get("assignments", b))


def test_no_volunteer_is_named_and_no_reason_is_kept(monkeypatch):
    db = fresh()
    # The volunteer team offers a spot to a volunteer; a program manager says a staff member can't make a group,
    # with one of the fixed notes (which is never written to the audit log).
    db.offer_shift(VT, "vol", "volunteers", ["dee-fern"], summary="Offered HR - Helped Group to 1 volunteer")
    db.confirm_shift(PM, "", "ash-ridge", "group", store.DECLINED, note=store.ANSWER_NOTES[0],
                     summary="Ash Ridge can't make it: AR - Morning Group")
    shown = " ".join(words(changes_view.line_html(context(db, r), x, NOW))
                     for r in (VT, PM) for x in changes_view.lines_for(context(db, r), "Today", NOW))
    # "HR" is a code Roundup doesn't know: the booking reads "Helped Group" (words.no_code, Wave 22).
    assert "Offered Helped Group to 1 volunteer" in shown and "Ash Ridge can't make it" in shown
    assert "Dee" not in shown and "Fern" not in shown
    assert store.ANSWER_NOTES[0] not in shown and "reason" not in shown.lower()


def test_change_this_booking_is_one_change_said_once_with_one_undo_for_all_of_it(monkeypatch):
    """Change this booking saves its parts in one go (Store.change_booking: a line per part, each with the whole
    change's words). Your changes says it once, Home's rail counts one, and its one Undo takes back every part."""
    db = fresh()
    at_time(monkeypatch, NOW - timedelta(seconds=5))
    ids = db.change_booking(PM, [
        {"event_id": "group", "kind": planning.MOVE, "value": "2026-12-17T10:00/2026-12-17T12:00",
         "replaces": "2026-12-17T09:00/2026-12-17T11:00"},
        {"event_id": "group", "kind": "room", "value": "MPR3"}], "AR - Morning Group: moved; MPR3 added",
        publish=True)
    at_time(monkeypatch, NOW)
    ctx = context(db)
    [line] = changes_view.lines_for(ctx, "Today", NOW)
    assert line["summary"].startswith("Published") and "moved; MPR3 added" in line["summary"]
    assert {int(r["record_id"]) for r in line["rows"]} == set(ids) and line["undo"][0] == "batch"
    monkeypatch.setitem(ui.PAGES, "assign", object())
    assert home.changes_today(ctx) == 1
    changes_view.do_undo(ctx, line, "yc-test")
    assert all(db.get("assignments", i) is None for i in ids)


def test_a_lower_volunteer_count_that_closed_the_teams_offer_has_no_undo(monkeypatch):
    """Lowering a booking's volunteer count closes the volunteer team's offer as filled (views/offer.close_filled):
    the volunteers asked were told "Filled", and Undo couldn't open it again, so the change has no Undo. A raised
    count, or one whose offer is still open, keeps it."""
    db = fresh()
    db.offer_shift(VT, "vol", "volunteers", ["dee-fern"], summary="Offered HR - Helped Group to 1 volunteer")
    [low] = db.change_booking(PM, [{"event_id": "vol", "kind": planning.VOLUNTEERS_NEEDED, "value": "0",
                                    "replaces": "2"}], "HR - Helped Group: 0 volunteers needed", publish=True)
    assert ui._undoable(context(db), db.get("assignments", low))  # the offer still open: Undo
    db.close_filled_offers(PM, "vol", "volunteers")
    ctx = context(db)
    assert not ui._undoable(ctx, db.get("assignments", low))
    assert not changes_view.can_undo(ctx, changes_view.lines_for(ctx, "Today", NOW)[0], NOW)
    [high] = db.change_booking(PM, [{"event_id": "vol", "kind": planning.VOLUNTEERS_NEEDED, "value": "3",
                                     "replaces": "0"}], "HR - Helped Group: 3 volunteers needed", publish=True)
    assert ui._undoable(context(db), db.get("assignments", high))


def test_every_table_a_change_can_be_about_has_its_words():
    """The old Change log said "export_batches"; every store table but the log itself reads as words."""
    assert set(assign.TABLE_WORDS) == set(store.TABLES) - {"audit_log"}
    assert all(w and "_" not in w for w in assign.TABLE_WORDS.values())


# ---------------------------------------------------------------------------
# Where a change shows, and a publish that names each change
# ---------------------------------------------------------------------------
def test_the_line_links_to_where_the_change_shows(monkeypatch):
    for page in ("calendar", "my", "needs", "assign"):
        monkeypatch.setitem(ui.PAGES, page, object())
    db = fresh()
    ctx = context(db)
    links = ui.where_it_shows(ctx, ["group"], ["bay-cedar"])
    assert [(words(label), page, query) for label, page, query, _ in links] == [
        ("See it on the Calendar (Thu Dec 17)", "calendar", {"day": "2026-12-17"}),
        ("Bay C.'s week", "my", {"person": "bay-cedar", "day": "2026-12-17", "span": "week"})]
    assert f"Thu{ui.NBSP}Dec{ui.NBSP}17" in links[0][0]  # a day never split across two lines
    # Still short of people: Open needs too. A volunteer is never a link to their week.
    found = [x[1] for x in ui.where_it_shows(ctx, ["open", "vol"], ["dee-fern"])]
    assert found == ["calendar", "needs"]
    # A draft reaches nobody yet: the Calendar (a planner sees it there, dotted) and the draft to review.
    draft = ui.where_it_shows(ctx, ["group"], ["bay-cedar"], draft=True)
    assert [(x[1], x[2]) for x in draft] == [("calendar", {"day": "2026-12-17"}), ("assign", {"tab": "drafts"})]
    # A role that doesn't plan has no one's week to open.
    assert [x[1] for x in ui.where_it_shows(context(db, STAFF), ["group"], ["bay-cedar"])] == ["calendar"]
    assert ui.where_it_shows(ctx, ["no-such-booking"]) == []


def test_a_publish_names_each_change():
    assert assign.published_words(["Bay C. on AR - Morning Group (Thu Dec 17)"], 1) == \
        "Published: Bay C. on AR - Morning Group (Thu Dec 17)."
    assert assign.published_words(["A", "B"], 2) == "Published: A and B."
    assert assign.published_words(["A", "B", "C", "D", "E"], 5) == "Published 5 drafts: A, B, C and 2 more."
    assert assign.published_words([], 2) == "Published 2 drafts."
    assert assign.published_words(["Ski lesson · G.S."], 1) == "Published: Ski lesson · G.S."  # one period


def test_publishing_drafts_together_lists_each_in_your_changes_with_its_own_undo(monkeypatch):
    """Publish the N drafts publishes each draft with its own words (assign.each_said): Your changes lists each
    booking on a line of its own, and each line's Undo takes back that one, never two lines alike (cp2 #28)."""
    db = fresh()
    at_time(monkeypatch, NOW - timedelta(hours=1))
    a = db.add("assignments", PM, "Draft: Bay Cedar on TB - Open Lesson", event_id="open", kind="staff",
               value="bay-cedar", status="draft", created_by_role=PM)
    b = db.add("assignments", PM, "Draft: Board Room for AR - Morning Group", event_id="group", kind="room",
               value="Board Room", status="draft", created_by_role=PM)
    at_time(monkeypatch, NOW - timedelta(minutes=1))
    pairs = [("assignments", a), ("assignments", b)]
    said = assign.each_said(context(db), pairs)
    assert said[("assignments", a)] != said[("assignments", b)]
    for table, i in pairs:
        db.publish(PM, table, [i], said[(table, i)])
    at_time(monkeypatch, NOW)
    published = [r for r in changes_view.lines_for(context(db), "Today", NOW) if r["action"] == "published"]
    assert len(published) == 2 and all(r["summary"].startswith("Published: ") for r in published)
    assert {("Open Lesson" in r["summary"], int(r["rows"][0]["record_id"])) for r in published} == {(True, a),
                                                                                                  (False, b)}
    assert all(changes_view.can_undo(context(db), r, NOW) for r in published)
    assert any("Morning Group" in r["summary"] for r in published)


def test_a_list_that_spans_days_leads_each_row_with_its_day():
    """A horse's, room's or vehicle's bookings over several days (ui.event_expanders) lead each row with its day, so
    two trips at 8:00 AM on different days can be told apart (cp2 #29); one day's list keeps the time alone. The
    program reads in words, never its code."""
    ctx = context(fresh())
    row = ctx.by_id["group"]
    assert words(ui.expander_label(row, ctx)).startswith("9:00 AM · Archery · Morning Group")
    several = words(ui.expander_label(row, ctx, True))
    assert several.startswith("Thu Dec 17 · 9:00 AM · Archery · Morning Group") and "AR -" not in several


# ---------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------
def _page_store(at) -> Store:
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


def _upcoming() -> dict:
    snap = data.load_snapshot("sample")
    act = rules.active(snap.events)
    act = act[(act["source"] == "outlook") & (act["start"] > pd.Timestamp(NOW)) & ~act["all_day"].astype(bool)
              & act["event_type"].isin(["day group", "session"])]
    return act.sort_values(["start", "event_id"]).iloc[0].to_dict()


def test_your_changes_opens_from_its_address_and_undo_takes_a_change_back(monkeypatch):
    """Assignments > Your changes (views/changes_view.py, key "asg"): Home's rail link (?tab=changes) opens it; each
    line opens its booking; Undo takes the change back (Store.undo, in the audit log) and says so under it."""
    at = open_as(monkeypatch, "assign", PM, {"tab": "changes"})
    assert errors(at) == []
    labels = [t.label for t in at.tabs]
    assert assign.CHANGES in labels and at.session_state["asg_tabs"] == assign.CHANGES
    assert "Change log" not in labels
    db = _page_store(at)
    target = _upcoming()
    a = db.add("assignments", PM, f"Put Board Room on {target['title']}", event_id=target["event_id"], kind="room",
               value="Board Room", status="published", created_by_role=PM)
    line = int(db.rows("audit_log")["id"].max())
    at.run()
    assert errors(at) == []
    shown = ui.title_words(target)  # the line names the booking in words, as Home does (cp3a)
    [row] = [m.value for m in at.markdown if f"Put Board Room on {shown}" in words(m.value) and "rb-yc" in m.value]
    assert "data-rb-open" in row
    at.button(key=f"asg-chv-undo-{line}").click().run()
    assert errors(at) == []
    assert db.get("assignments", a) is None
    last = db.rows("audit_log").iloc[-1]
    assert last["action"] == store.UNDONE and last["role"] == PM
    assert any("Undone: Board Room is off" in words(m.value) for m in at.markdown)
    # A staff member never opens Assignments (it is closed to them), so has no Your changes either.
    at = open_as(monkeypatch, "assign", STAFF)
    assert errors(at) == [] and assign.CHANGES not in [t.label for t in at.tabs]


def test_homes_rail_links_to_your_changes_today_once_there_are_some(monkeypatch):
    at = open_as(monkeypatch, "home", PM)
    assert errors(at) == []
    assert not [p for p in at.get("page_link") if str(p.proto.label).startswith("Your changes today")]
    db = _page_store(at)
    target = _upcoming()
    db.add("assignments", PM, f"Put Board Room on {target['title']}", event_id=target["event_id"], kind="room",
           value="Board Room", status="published", created_by_role=PM)
    at.run()
    assert errors(at) == []
    links = [p.proto for p in at.get("page_link") if str(p.proto.label).startswith("Your changes today")]
    assert [p.label for p in links] == ["Your changes today (1)"]
    assert "changes" in str(links[0])  # Assignments' Your changes (?tab=changes)
    # A staff member has none: Assignments isn't theirs.
    at = open_as(monkeypatch, "home", STAFF)
    assert errors(at) == []
    assert not [p for p in at.get("page_link") if str(p.proto.label).startswith("Your changes today")]
