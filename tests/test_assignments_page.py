"""Assignments as Drafts, Your changes and Duties (views/assignments.py): "Drafts (N)" first for a role that publishes
when it has drafts, a check line that counts the clear drafts and the ones that break a rule and names whom they touch,
"Publish the N that are clear" (only those), Undo after a publish, another program's drafts read-only for a program
manager and publishable for Leadership, Needs someone's old addresses sent on to Open needs, and Duties as rows with
Change, Remove (asked once) and Details, no tick boxes.

The pages run in sample mode with data/raw/ pointed at an empty folder and Utah's clock pinned; app.py's Assignments
is views/assignments.py. Bookings are found by what they are (department, time, source), never by counts of the whole sample; the drafts each
test needs are added by the test, after the seed's own drafts are cleared away."""
from __future__ import annotations

import contextlib
import html
import re
from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import calendars, data, planning, rules, store, ui
from roundup import config as C
from roundup.store import Store
from roundup.views import assign, assignments

from .conftest import ev, events, person, staff_df
from .test_pages import RUNNER, errors

PM, LEAD = "Program manager", "Leadership"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning, inside the sample's dates
REC, EQU = "Recreation", "Equestrian"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def run(monkeypatch, role: str, programs: list[str] | None = None, query: dict | None = None) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "assign")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = role
    if programs is not None:
        at.session_state[ui.MY_PROGRAMS_KEY] = programs
    for k, v in (query or {}).items():
        at.query_params[k] = v
    at.run()
    return at


def page_store(at: AppTest) -> Store:
    try:
        return at.session_state["_rb_store_sample"]
    except KeyError:
        return ui.open_store("sample")


def no_drafts(db: Store) -> None:
    """Clear the seed's drafts away, so a test counts only the drafts it adds."""
    for table in ("assignments", "duties"):
        for i in db.rows(table, status="draft")["id"]:
            db.remove(table, int(i), PM, "Cleared for a test")


def later(department: str) -> list[dict]:
    """The sample's timed bookings in this department still to come (not Roundup's own), soonest first."""
    evs = data.load_snapshot("sample").events
    evs = evs[(evs["source"] != planning.SOURCE) & ~evs["all_day"].astype(bool) & (evs["start"] >= pd.Timestamp(NOW))
              & (evs["department"] == department) & (evs["status"] != "cancelled")]
    evs = evs[evs["event_type"].isin(["day group", "session", "individual lesson", "program"])]
    return evs.sort_values(["start", "event_id"]).to_dict("records")


def kit(db: Store, event_id: str, n: int) -> int:
    """A draft that puts invented equipment on a booking: it breaks no rule."""
    return db.add("assignments", PM, f"Invented draft {n}", event_id=event_id, kind="equipment",
                  value=f"Invented kit {n}", status="draft", created_by_role=PM)


def texts(at: AppTest) -> list[str]:
    def plain(v: str) -> str:
        v = html.unescape(re.sub(r"<[^>]+>", " ", v)).replace(ui.NBSP, " ").replace("\u2060", "")
        return re.sub(r"\s+", " ", v).strip()
    return [plain(m.value) for m in at.markdown] + [plain(c.value) for c in at.caption]


def breaking(monkeypatch, event_id: str) -> None:
    """The draft on this booking breaks a rule: planning.caused_by finds a conflict about it (the rest as they are)."""
    real = planning.caused_by

    def caused_by(violations, eid, kind="", value="", names=None):
        if eid == event_id:
            return pd.DataFrame([{**{c: "" for c in rules.VIOLATION_COLUMNS}, "event_ids": [eid], "subject": value,
                                  "severity": "conflict", "message": "Invented clash: on two lessons at once"}])
        return real(violations, eid, kind, value, names)
    monkeypatch.setattr(planning, "caused_by", caused_by)


# ---------------------------------------------------------------------------
# a. The tabs
# ---------------------------------------------------------------------------
def test_a_program_manager_with_three_drafts_lands_on_drafts_then_your_changes_and_duties(monkeypatch):
    at = run(monkeypatch, PM, [REC])
    assert errors(at) == []
    db = page_store(at)
    no_drafts(db)
    for n, booking in enumerate(later(REC)[:3]):
        kit(db, booking["event_id"], n)
    at.run()
    assert errors(at) == []
    labels = [t.label for t in at.tabs]
    assert labels == ["Drafts (3)", "Your changes", "Duties"]  # Recreation: no Horses
    assert "Needs someone" not in labels
    # The drafts tab is the one open: its check line and a Publish on each row.
    assert any("3 drafts in Recreation · 3 clear" in t for t in texts(at))
    assert len([b for b in at.button if b.label == "Publish"]) == 3
    # With the drafts open, no link to them over the tabs: a greyed "3 drafts to publish" said nothing (cp3a #21).
    assert not [pl for pl in at.get("page_link") if "to publish" in pl.proto.label]
    # Another tab open: a quiet link to them, "3 drafts to publish" (a link to ?tab=drafts, as Home's is: a button
    # by hand would read like a decision, tests/test_actions.py).
    at.session_state["asg_tabs"] = "Your changes"
    at.run()
    assert errors(at) == []
    [link] = [pl for pl in at.get("page_link") if "to publish" in pl.proto.label]
    assert link.proto.label == "3 drafts to publish" and link.proto.query_string == "tab=drafts"
    assert not link.proto.disabled
    # No drafts: Drafts goes last, without a number, and Your changes opens first.
    no_drafts(db)
    at = run(monkeypatch, PM, [REC])
    assert [t.label for t in at.tabs] == ["Your changes", "Duties", "Drafts"]
    # ?tab=drafts still opens the drafts (Home's To approve Review and its "1 draft to publish" link).
    at = run(monkeypatch, PM, [REC], {"tab": "drafts"})
    assert errors(at) == []
    assert any("No drafts. Everything planned in Roundup is published." in t for t in texts(at))


# ---------------------------------------------------------------------------
# b. The check line
# ---------------------------------------------------------------------------
def _context(db: Store, programs: list[str]) -> ui.Context:
    staff = staff_df(person("arden-birch", name="Arden Birch"), person("sky-lark", name="Sky Lark"),
                     person("indy-talus", name="Indy Talus"),
                     person("dee-fern", role="volunteer", name="Dee Fern", hourly=False, department="Volunteers"))
    booked = events(
        ev("AR - Sample Charter Academy", start="2026-12-30 10:00", end="2026-12-30 12:00", staff=["indy-talus"],
           event_id="ar", event_type="day group"),
        ev("PB - Sample Pickleball", start="2026-12-31 09:00", end="2026-12-31 10:00", event_id="pb",
           event_type="individual lesson", notes="NOT STAFFED"),
        ev("CL - Sample Climbing", start="2026-12-31 13:00", end="2026-12-31 14:00", event_id="cl"))
    plans = planning.Plans.from_store(db)
    merged = calendars.assign(planning.merge(booked, plans, staff), staff)
    snap = SimpleNamespace(events=merged, staff=staff, mode="sample", window=(None, None),
                           resources=pd.DataFrame(columns=["resource_id", "name"]))
    clash = pd.DataFrame([{**{c: "" for c in rules.VIOLATION_COLUMNS}, "event_ids": ["pb"], "subject": "Sky Lark",
                           "severity": "conflict", "message": "Sky L. would be on two lessons"}])
    return ui.Context(snap=snap, violations=clash, attention=pd.DataFrame(),
                      view=ui.View(role=PM, departments=programs), default_day=NOW.date(), store=db, plans=plans)


def test_what_a_draft_breaks_names_its_bookings_in_words():
    # The rule's message keeps the booking's own title (rules.py: the digest and review fingerprints read it); the
    # line on screen names it as Details does, never "PB - ...".
    ctx = _context(Store.open("sample", seed=C.ROOT / "does-not-exist.json"), [REC])
    found = pd.DataFrame([{**{c: "" for c in rules.VIOLATION_COLUMNS}, "event_ids": ["pb"], "severity": "conflict",
                           "rule": "Invented rule", "message": "Sky L. is on \u201cPB - Sample Pickleball\u201d twice",
                           "recommendation": "Move \u201cPB - Sample Pickleball\u201d."}])
    said = html.unescape(assignments.breaks_html({"problems": found}, ctx)).replace(ui.NBSP, " ")
    assert "Pickleball \u00b7 Sample Pickleball" in said and "PB - " not in said
    lines = html.unescape(assign.problems_html(found, "", ctx)).replace(ui.NBSP, " ")
    assert lines.count("Pickleball \u00b7 Sample Pickleball") == 2 and "PB - " not in lines


def test_the_check_line_counts_the_clear_drafts_and_the_ones_that_break_a_rule_and_names_whom_they_touch():
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    for eid, value, old in (("ar", "arden-birch", "indy-talus"), ("pb", "sky-lark", ""), ("cl", "Invented kit", "")):
        db.add("assignments", PM, "Draft", event_id=eid, kind="staff" if eid != "cl" else "equipment", value=value,
               replaces=old, status="draft", created_by_role=PM)
    db.add("assignments", PM, "Draft", event_id="cl", kind="staff", value="dee-fern", status="draft",
           created_by_role=PM)  # a volunteer: counted as a draft, never named
    ctx = _context(db, [REC])
    items = assign.draft_items(ctx)
    assert assignments.check_line(ctx, items) == (
        "4 drafts in Recreation · 3 clear · 1 breaks a rule · touches Arden B., Indy T. and Sky L.")
    # Each row says the change in words, and what it breaks.
    [swap] = [it for it in items if it["event_id"] == "ar"]
    assert assignments.change_words(ctx, swap).replace(ui.NBSP, " ").replace("\u2060", "") == (
        "Arden B. teaches Archery · Sample Charter Academy, Wed Dec 30, 10:00 AM–12:00 PM, in place of Indy T.")
    [clash] = [it for it in items if it["event_id"] == "pb"]
    assert "⚠︎ Breaks: Sky L. would be on two lessons" in html.unescape(assignments.breaks_html(clash)).replace(
        ui.NBSP, " ")
    assert assignments.breaks_html(swap) == ""
    # A Publish says what it published, by first name and day, and that they'll confirm it on Home.
    two = [swap, clash]
    assert assignments.published_line(ctx, two) == (
        "Published 2: Arden B. on Archery (Wed) and Sky L. on Pickleball (Thu). They’ll see them on Home to confirm.")
    # With no program picked (Leadership's every program) the line has no "in …".
    assert assignments.check_line(_context(db, []), items).startswith("4 drafts · 3 clear")


def test_a_horse_says_it_is_a_horse_and_only_people_are_asked_to_confirm(monkeypatch):
    """'Published 3: … Bramble on Private lesson' never said Bramble is a horse, and 'They’ll see them on Home to
    confirm' asked the horse too (cp3a #56)."""
    from types import SimpleNamespace
    ctx = SimpleNamespace(resource_name=lambda rid: {"h-bramble": "Bramble", "V12": "Van 12"}.get(rid, rid))
    assert assignments._thing(ctx, "horse", "h-bramble") == "Bramble (horse)"
    assert assignments._thing(ctx, "vehicle", "V12") == "Van 12"
    words = {"a": "Arden B. on Archery (Wed)", "h": "Bramble (horse) on Private lesson · C.K. (Thu)"}
    monkeypatch.setattr(assignments, "short_words", lambda ctx, it: words[it["id"]])
    monkeypatch.setattr(assignments, "_puts_people_on", lambda ctx, items: sum(it["id"] == "a" for it in items))
    both = assignments.published_line(ctx, [{"id": "a"}, {"id": "h"}])
    assert both.endswith("The person put on will see it on Home to confirm.") and "They’ll" not in both
    assert assignments.published_line(ctx, [{"id": "h"}]) == "Published: Bramble (horse) on Private lesson · C.K. (Thu)."
    assert assignments.published_line(ctx, [{"id": "a"}]).endswith("They’ll see it on Home to confirm.")


def test_a_volunteers_spot_in_a_draft_is_counted_never_named():
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    db.add("assignments", PM, "Draft", event_id="cl", kind=planning.VOLUNTEER, value="dee-fern", status="draft",
           created_by_role=PM)
    ctx = _context(db, [REC])
    [it] = assign.draft_items(ctx)
    said = [assignments.change_words(ctx, it), assignments.short_words(ctx, it), assignments.check_line(ctx, [it]),
            assignments.published_line(ctx, [it])]
    assert not any("Dee" in s for s in said), said
    assert said[0].replace(ui.NBSP, " ").startswith("A volunteer on ") and "Thu Dec 31" in said[0]
    assert said[1].startswith("A volunteer on ") and said[1].endswith("(Thu)")


# ---------------------------------------------------------------------------
# c. Publish the ones that are clear, and Undo
# ---------------------------------------------------------------------------
def test_publish_the_ones_that_are_clear_publishes_only_those_and_undo_makes_them_drafts_again(monkeypatch):
    at = run(monkeypatch, PM, [REC])
    db = page_store(at)
    no_drafts(db)
    picks = later(REC)[:3]
    ids = [kit(db, b["event_id"], n) for n, b in enumerate(picks)]
    breaking(monkeypatch, picks[2]["event_id"])
    at.run()
    assert errors(at) == []
    assert any("3 drafts in Recreation · 2 clear · 1 breaks a rule" in t for t in texts(at))
    bulk = at.button(key="pub_clean")
    assert bulk.label == "Publish the 2 that are clear"
    assert at.button(key=ui.wkey("pub", "assignments", ids[2])).label == "Publish anyway"
    # Undo puts each row back to a draft itself: Store.undo_batch (Wave 17) would take a draft published within a
    # minute of being made off altogether, and refuses a duty.
    @contextlib.contextmanager
    def batch(self):  # one click's writes share an id (Store.batch, Wave 17's changes-undo)
        yield "invented-batch"
    monkeypatch.setattr(Store, "batch", batch, raising=False)
    monkeypatch.setattr(Store, "undo_batch", lambda *a, **k: pytest.fail("Undo went through undo_batch"),
                        raising=False)
    bulk.click().run()
    assert errors(at) == []
    status = {i: db.get("assignments", i)["status"] for i in ids}
    assert status == {ids[0]: store.PUBLISHED, ids[1]: store.PUBLISHED, ids[2]: store.DRAFT}
    said = [t for t in texts(at) if "Published 2: " in t]
    assert said and "Invented kit 0" in said[0] and "Invented kit 1" in said[0]
    assert [t.label for t in at.tabs][0] == "Drafts (1)"  # still on the drafts, under their new count
    at.button(key="asg_pub_undo").click().run()
    assert errors(at) == []
    assert {i: db.get("assignments", i)["status"] for i in ids} == dict.fromkeys(ids, store.DRAFT)
    assert any("Undone: the 2 are drafts again" in t for t in texts(at))
    undone = list(db.rows("audit_log").sort_values("id")["summary"].tail(2))
    assert all(u.startswith("Undone: back to a draft: Invented kit ") for u in undone), undone
    assert not [b for b in at.button if b.key == "asg_pub_undo"]


def test_review_the_one_with_a_conflict_lists_only_it(monkeypatch):
    at = run(monkeypatch, PM, [REC])
    db = page_store(at)
    no_drafts(db)
    picks = later(REC)[:3]
    ids = [kit(db, b["event_id"], n) for n, b in enumerate(picks)]
    breaking(monkeypatch, picks[0]["event_id"])
    at.run()
    at.button(key="asg_review").click().run()
    assert errors(at) == []
    shown = {b.key for b in at.button if b.label in ("Publish", "Publish anyway")}
    assert shown == {ui.wkey("pub", "assignments", ids[0])}
    at.button(key="asg_review_all").click().run()
    assert len([b for b in at.button if b.label in ("Publish", "Publish anyway")]) == 3


# ---------------------------------------------------------------------------
# d. Another program's drafts
# ---------------------------------------------------------------------------
def test_another_programs_draft_is_read_only_for_a_program_manager_and_publishable_for_leadership(monkeypatch):
    at = run(monkeypatch, PM, [REC])
    db = page_store(at)
    no_drafts(db)
    ours = kit(db, later(REC)[0]["event_id"], 0)
    theirs = kit(db, later(EQU)[0]["event_id"], 1)
    at.run()
    assert errors(at) == []
    assert [t.label for t in at.tabs][0] == "Drafts (1)"
    [box] = [e for e in at.expander if e.label.startswith("Other programs")]
    assert box.label == "Other programs’ drafts (1)"
    assert any(assignments.OTHERS_NOTE in t for t in texts(at))
    keys = {b.key for b in at.button}
    assert ui.wkey("pub", "assignments", ours) in keys and ui.wkey("pub", "assignments", theirs) not in keys
    assert ui.wkey("open", "assignments", theirs) in keys  # Details still opens it
    # Leadership publishes any program's draft, whatever it picked.
    for programs in ([REC], []):
        at = run(monkeypatch, LEAD, programs)
        assert errors(at) == []
        assert ui.wkey("pub", "assignments", theirs) in {b.key for b in at.button}, programs


# ---------------------------------------------------------------------------
# e. Needs someone's old addresses
# ---------------------------------------------------------------------------
def test_the_old_needs_someone_address_opens_open_needs_with_its_ids(monkeypatch):
    went = []
    monkeypatch.setattr(assignments.st, "switch_page",
                        lambda page, query_params=None: went.append((page, query_params)))
    at = run(monkeypatch, PM, [REC], {"tab": "needs", "ids": "a,b"})
    assert errors(at) == []
    assert [q for _, q in went] == [{"ids": "a,b"}]
    assert went[0][0] is ui.PAGES["needs"]
    went.clear()
    run(monkeypatch, PM, [REC], {"tab": "needs"})
    assert [q for _, q in went] == [None]
    went.clear()
    run(monkeypatch, PM, [REC], {"ids": "c"})  # To do's "The N from To do" alone
    assert [q for _, q in went] == [{"ids": "c"}]
    went.clear()
    run(monkeypatch, PM, [REC], {"tab": "drafts"})
    assert went == []


def test_the_old_horses_address_opens_equestrians_horses_on_program_schedules(monkeypatch):
    """Wave 18: Horses left Assignments for Equestrian's own tab (views/horses_view.py); a bookmark still works."""
    went = []
    monkeypatch.setattr(assignments.st, "switch_page",
                        lambda page, query_params=None: went.append((page, query_params)))
    at = run(monkeypatch, PM, [], {"tab": "horses"})
    assert errors(at) == []
    assert went == [(ui.PAGES["programs"], {"cal": "equestrian", "tab": "horses"})]
    went.clear()
    at = run(monkeypatch, LEAD, [])
    assert errors(at) == [] and went == []
    assert "Horses" not in [t.label for t in at.tabs]


# ---------------------------------------------------------------------------
# f. Duties
# ---------------------------------------------------------------------------
def test_duty_rows_have_change_remove_and_details_and_no_tick_boxes(monkeypatch):
    at = run(monkeypatch, PM, [], {"tab": "duties"})
    db = page_store(at)
    day = NOW.date() + timedelta(days=1)
    duty = db.add("duties", PM, "Invented duty", title="Invented barn check", kind="barn", department=EQU,
                  day=day.isoformat(), start_time="07:00", end_time="08:00", staff_id="", location="",
                  status="published", created_by_role=PM)
    at.run()
    assert errors(at) == []
    assert not at.checkbox and not at.dataframe
    keys = {b.key for b in at.button}
    assert {f"asgdu-chg-{duty}", f"asgdu-rm-{duty}", f"asgdu-open-{duty}"} <= keys
    assert {b.label for b in at.button if b.key.startswith(("asgdu-chg-", "asgdu-rm-", "asgdu-open-"))} == {
        "Change", "Remove", "Details"}
    assert "Open" not in {b.label for b in at.button}
    row = next(t for t in texts(at) if t.startswith("Invented barn check"))
    assert "Barn chores" in row and "Needs someone" in row
    # The stepper is a range: This week (today to Sunday) or Next week.
    assert at.segmented_control(key="asg_duty_span").options == ["This week", "Next week"]
    # Remove asks once, then removes it.
    at.button(key=f"asgdu-rm-{duty}").click().run()
    assert any(assignments.REMOVE_ASK in t for t in texts(at))
    # a block of its own (an inline span drew its left rule as a stray mark beside the first line)
    assert any(m.value.startswith("<div class='rb-attn rb-attn-check'>") and assignments.REMOVE_ASK in m.value
               for m in at.markdown)
    assert db.get("duties", duty) is not None
    at.button(key=f"asgdu-yes-{duty}").click().run()
    assert errors(at) == []
    assert db.get("duties", duty) is None
    assert any("Removed: Invented barn check, Thu Dec 17. It’s off the schedule." in t for t in texts(at))


def test_a_managers_duty_is_called_by_its_name_in_words():
    assert assignments.duty_kind("mod") == "Manager on duty"
    assert assignments.duty_kind("barn") == "Barn chores"


def test_next_week_is_monday_to_sunday_after_this_one():
    wed = NOW.date()
    assert assignments.duty_range("This week", wed) == (wed, wed + timedelta(days=4))
    assert assignments.duty_range("Next week", wed) == (wed + timedelta(days=5), wed + timedelta(days=11))


# ---------------------------------------------------------------------------
# Who may plan here (tests/test_pages.py's check, on the new page)
# ---------------------------------------------------------------------------
def test_program_managers_and_leadership_publish_here_and_others_only_look(monkeypatch):
    for role in (PM, LEAD):
        at = run(monkeypatch, role, query={"tab": "drafts"})
        assert errors(at) == []
        assert "Publish" in [b.label for b in at.button] or "Publish anyway" in [b.label for b in at.button], role
        said = " ".join(texts(at))
        assert "can see published plans here but not change them" not in said, role
        # Availability waiting for approval is on Team availability, linked from here.
        [link] = [pl for pl in at.get("page_link") if "waiting for approval" in pl.proto.label]
        # short ("3 waiting for approval"), so the tabs stay on a phone's first screen; the kinds in its hover text
        assert re.fullmatch(r"\d+ waiting for approval", link.proto.label), (role, link.proto.label)
        assert link.proto.help.startswith(link.proto.label.split()[0]), role
    at = run(monkeypatch, "Lodge & operations")
    assert errors(at) == []
    assert any("can see published plans here but not change them" in t for t in texts(at))
    labels = [b.label for b in at.button]
    assert "Approve" not in labels and not any(x.startswith("Publish") for x in labels)
    assert not [t for t in at.tabs if t.label.startswith("Drafts")]  # a role that can't publish has no drafts tab


def test_a_published_duty_with_nobody_on_it_is_named_by_its_title_and_day():
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    duty = db.add("duties", PM, "Draft duty", title="Invented barn check", kind="barn", department=REC,
                  day="2026-12-31", start_time="07:00", end_time="08:00", staff_id="", location="", status="draft",
                  created_by_role=PM)
    ctx = _context(db, [REC])
    plans = planning.Plans.from_store(db)
    merged = planning.merge(ctx.snap.events, plans, ctx.snap.staff)
    ctx = ui.Context(snap=SimpleNamespace(**{**vars(ctx.snap), "events": merged}), violations=ctx.violations,
                     attention=pd.DataFrame(), view=ctx.view, default_day=NOW.date(), store=db, plans=plans)
    [it] = [i for i in assign.draft_items(ctx) if i["table"] == "duties" and int(i["id"]) == duty]
    assert assignments.short_words(ctx, it) == "Invented barn check (Thu)"
    assert assignments.published_line(ctx, [it]) == "Published: Invented barn check (Thu)."
