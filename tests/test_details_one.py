"""One Details, the same every way in, with its history in Roundup (Wave 17, refinement 12): views/details.py draws
one status line, What to do (for the roles that plan), the facts, the notes left over, History in Roundup, one row of
buttons and, for planners, where it comes from. A staff member answers their own booking there. A list of several
bookings leads each row with its day.

Invented data only: pure tests on invented frames, and pages run on the invented sample with data/raw/ pointed at an
empty folder and Utah's clock pinned to 7 AM on Wednesday, December 16, 2026. Bookings are picked by what they are,
never by their invented names or by counts of the whole sample."""
from __future__ import annotations

import dataclasses
import html
import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, planning, readiness, rules, store, ui
from roundup.views import details

from .conftest import ev, events
from .test_pages import RUNNER, errors

TODAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 7, 0)


# ---------------------------------------------------------------------------
# The lead's seam (L4), applied here until ui.py carries it: ui.event_detail's body is details.draw, and the
# Details pop-up's several-bookings list is details.many. After L4 these stand-ins do what ui.py does anyway.
# ---------------------------------------------------------------------------
def one_details(monkeypatch) -> None:
    def event_detail(ev, ctx, key: str = "", fit: bool = False) -> None:
        details.draw(ctx, ev, key=key, page=(st.session_state.get(details.DIALOG) or {}).get("page", ""), fit=fit)

    @st.dialog("Details", width="large", on_dismiss=ui._close_details)
    def details_dialog(ctx, ids, heading):
        if st.session_state.get(ui.ASSIGN) or st.session_state.get(ui.EDIT):
            st.rerun()
        ctx = ui.fresh(ctx)
        ids = ctx.kept_ids(ids)
        evs = ctx.with_sign_ups(ctx.snap.events[ctx.snap.events["event_id"].isin(ids)]).sort_values(["start", "title"])
        if evs.empty:
            st.info("This event isn't in the current snapshot any more.")
            return
        if len(evs) == 1:
            one = evs.iloc[0]
            ui.subsection(ui.title_words(one, ctx))
            ui.event_detail(one, ctx, key="dlg", fit=True)
            return
        ui.subsection(heading or f"{len(evs)} events")
        details.many(ctx, ids, heading=heading, key="dlg")

    monkeypatch.setattr(ui, "event_detail", event_detail)
    monkeypatch.setattr(ui, "_details_dialog", details_dialog)


def pin(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


@pytest.fixture
def page(monkeypatch, tmp_path):
    """A page as a role on the invented sample at 7 AM on Wednesday, December 16, with Details as one part."""
    pin(monkeypatch, tmp_path)
    one_details(monkeypatch)

    def run(role, state=None, url="home"):
        monkeypatch.setenv("ROUNDUP_TEST_PAGE", url)
        at = AppTest.from_file(RUNNER, default_timeout=300)
        at.session_state["view_role"] = role
        for k, v in (state or {}).items():
            at.session_state[k] = v
        at.run()
        assert errors(at) == []
        return at
    return run


@pytest.fixture
def ctx(monkeypatch, tmp_path):
    """The sample's schedule with the seed's plans in it, as a program manager sees it."""
    pin(monkeypatch, tmp_path)
    db = store.Store.open("sample")
    snap, v, a, plans = ui.load_planned("sample", "Program manager", db)
    return ui.Context(snap, v, a, ui.View(role="Program manager"), TODAY, db, plans, db.version())


def opened(*ids: str, url: str = "home") -> dict:
    return {details.DIALOG: {"ids": list(ids), "page": url, "heading": ""}}


def said(at: AppTest) -> str:
    """Everything the Details pop-up says, as written (markdown, captions, buttons, expanders)."""
    [box] = at.get("dialog")
    bits = ([m.value for m in box.markdown] + [c.value for c in box.caption] + [b.label for b in box.button]
            + [i.value for i in box.info] + [x.label for x in box.expander]
            + [p.proto.popover.label for p in box.get("popover")])
    return html.unescape(" ".join(bits)).replace("\u00a0", " ")


def parts(text: str) -> list[str]:
    """The parts drawn, in order (each part's label carries data-part)."""
    return list(dict.fromkeys(re.findall(r"data-part='(\w+)'", text)))


def status_box(text: str) -> str:
    [box] = re.findall(r"<div class='rb-fixbox .*?data-part='status'>.*?</div></div>", text, re.S)
    return box


def declined_lesson(ctx) -> dict:
    """A lesson still to come that nobody teaches because the one on it said they can't make it (the seed's)."""
    for e in sorted(ctx.by_id.values(), key=lambda e: (e["start"], e["title"])):
        if (planning.declined_by(e) and pd.Timestamp(e["start"]) > pd.Timestamp(NOW) and not e["staff"]
                and e["event_type"] != "individual lesson" and ctx.status(e).rule_id == "need_instructor"):
            return e
    raise AssertionError("the seed has no lesson someone said they can't make")


def own_booking(ctx) -> tuple[str, dict]:
    """A staff member's own lesson still to come that they haven't answered, and who they are."""
    vols = set(ctx.snap.staff.loc[ctx.snap.staff["role"] == "volunteer", "staff_id"])
    for e in sorted(ctx.by_id.values(), key=lambda e: (e["start"], e["title"])):
        if (e["event_type"] in ("day group", "individual lesson") and pd.Timestamp(e["start"]) > pd.Timestamp(NOW)
                and len(e["staff"]) == 1 and e["staff"][0] not in vols and not planning.declined_by(e)
                and e["status"] == "confirmed" and planning.answer_for(ctx.plans, e["event_id"], e["staff"][0]) == ""):
            return e["staff"][0], e
    raise AssertionError("the sample has no lesson with one staff member on it")


# a. A lesson someone can't make: the status line says it once, and nothing below says it again.
def test_a_declined_lesson_says_what_it_needs_once(page, ctx):
    e = declined_lesson(ctx)
    text = said(page("Program manager", opened(e["event_id"])))
    box = status_box(text)
    assert "No instructor</span>" in box and "can't make it" in box
    rest = text.replace(box, "")
    planned = re.findall(r"<div class='rb-plans[^']*'>.*?</div>", rest, re.S)  # History: what happened, not the need
    for line in planned:
        rest = rest.replace(line, "")
    for again in ("No instructor", "needs an instructor", "Lesson with no instructor", "NOT STAFFED",
                  "can't make it", readiness.NEED_RULES["need_instructor"]):
        assert again not in rest, again
    assert parts(text)[:2] == ["status", "todo"]


# b. A planner gets What to do with the best fit; a staff member on their own booking gets Confirm and Can't make it.
def test_a_planner_gets_what_to_do_and_a_staff_member_answers_their_own_booking(page, ctx):
    e = declined_lesson(ctx)
    text = said(page("Program manager", opened(e["event_id"])))
    assert details.TODO_WORDS in text and "best fit" in text
    assert "Assign and publish" in text and "Save as a draft" in text
    assert "Other choices (" in text and details.SOURCE_WORDS in text
    sid, mine = own_booking(ctx)
    at = page("Staff member", {**opened(mine["event_id"]), "view_person": sid})
    text = said(at)
    labels = [b.label for b in at.get("dialog")[0].button]
    assert "Confirm" in labels, labels
    assert "Can't make it" in text
    for planner in (details.TODO_WORDS, details.SOURCE_WORDS, "Assign", "Source:", "Who needs to know",
                    "Change this booking", "Mark "):
        assert planner not in text, planner


# c. Notes keep only what isn't said above: no "Staff:" line when Teaching names who is on it.
def test_notes_leave_out_what_the_facts_already_say(ctx):
    df = events(ev("AR - Sample Group", staff=["pat-ember"], start="2026-12-17 09:00", end="2026-12-17 10:00",
                   notes="Staff: Pat | Interns/Volunteer: 2 volunteers needed | Scheduled By: Sample Office | "
                         "Lesson Time: 9:00 AM"))
    row = df.iloc[0]
    fake = ctx
    left = details.notes_left(fake, row, teaching=True, horses=False)
    assert "Staff:" not in left and "volunteers needed" not in left and "Lesson Time" not in left
    assert "Scheduled By: Sample Office" in left
    assert "Staff: Pat" in details.notes_left(fake, row, teaching=False, horses=False)


def test_notes_never_say_staffed_in_roundup_which_history_says(ctx):
    """A booking a published plan staffed: planning.merge turns its "NOT STAFFED: needs an instructor" line into
    "Staffed in Roundup: needs an instructor", which reads like a need still open; ✎ Changed in Roundup and History
    in Roundup say it, so Notes leave it out."""
    df = events(ev("AR - Sample Group", staff=["pat-ember"], start="2026-12-17 09:00", end="2026-12-17 10:00",
                   notes="Staffed in Roundup: needs an instructor | Scheduled By: Sample Office"))
    left = details.notes_left(ctx, df.iloc[0], teaching=True, horses=False)
    assert "Staffed in Roundup" not in left and "needs an instructor" not in left
    assert "Scheduled By: Sample Office" in left


def test_details_notes_never_repeat_teaching(page, ctx):
    for e in sorted(ctx.by_id.values(), key=lambda e: (e["start"], e["title"])):
        if e["staff"] and "Staff:" in str(e.get("notes") or "") and e["event_type"] == "day group":
            break
    else:
        pytest.skip("the sample has no group with a Staff: note")
    text = said(page("Program manager", opened(e["event_id"])))
    assert "Teaching" in text and "Staff:" not in text


# d. History in Roundup: the booking's changes newest first, Undo only beside the ones that may still be undone.
def fake_changes(monkeypatch, eid: str, lines: list[dict], undone: list | None = None) -> list[dict]:
    """roundup/changes.py and views/changes_view.py (Wave 17's changes-undo, built beside this) as stand-ins with their
    shapes: changes.history(log, event_id, role=, by_key=, now=, events_by_id=, own_staff_id=) gives one booking's
    lines newest first, each {"id", "at", "role", "words", "summary", "may_undo", "line"}; changes_view.do_undo(ctx,
    line, where) takes one back. Returns the calls history was asked with."""
    asked: list[dict] = []

    def history(log, event_id, **kw):
        asked.append({"event_id": str(event_id), **kw})
        return [dict(x) for x in lines] if str(event_id) == eid else []

    def do_undo(ctx, line, where):
        (undone if undone is not None else []).append(line)
    monkeypatch.setattr(details, "changes_mod", SimpleNamespace(history=history))
    monkeypatch.setattr(details, "changes_view", SimpleNamespace(read_log=lambda ctx, since=None: pd.DataFrame(),
                                                                 my_key=lambda ctx: "", do_undo=do_undo))
    return asked


def line(i: int, words: str, may: bool, at: str = "2026-12-15 09:10") -> dict:
    return {"id": i, "at": pd.Timestamp(at), "role": words.split(" · ")[1], "words": words,
            "summary": words.split(" · ")[2], "may_undo": may, "line": {"id": i, "undo": ("row", i), "rows": []}}


def test_history_lists_changes_newest_first_with_undo_only_where_it_works(page, ctx, monkeypatch):
    e = declined_lesson(ctx)
    eid = str(e["event_id"])
    undone: list = []
    asked = fake_changes(monkeypatch, eid, [line(902, "Tue 9:10 AM · Program manager · Assigned Indy T.", True),
                                            line(901, "Mon 4:05 PM · Volunteer · Picked up a spot", False,
                                                 "2026-12-14 16:05")], undone)
    items = details.history_items(ctx, e)
    assert [i["id"] for i in items] == [902, 901]
    assert [i["may_undo"] for i in items] == [True, False]
    assert asked[0]["role"] == "Program manager" and "now" in asked[0] and "events_by_id" in asked[0]
    assert items[1]["words"] == "Mon 4:05 PM · A volunteer · Picked up a spot"  # never "Volunteer" as a who
    at = page("Program manager", opened(eid))
    text = said(at)
    assert details.HISTORY_WORDS in text
    assert text.index("Assigned Indy T.") < text.index("A volunteer · Picked up a spot")
    undo = [b for b in at.get("dialog")[0].button if b.label == "Undo"]
    assert [b.key for b in undo] == [ui.wkey("dt-undo", "dlg", eid, 902)]
    undo[0].click().run()
    assert errors(at) == []
    assert [x["id"] for x in undone] == [902]  # the one click's own line, handed to the store's Undo


def test_history_shows_five_then_show_all(page, ctx, monkeypatch):
    e = declined_lesson(ctx)
    eid = str(e["event_id"])
    fake_changes(monkeypatch, eid, [line(900 + i, f"Mon {i}:00 AM · Program manager · Change {i}", False)
                                    for i in range(7, 0, -1)])
    at = page("Program manager", opened(eid))
    text = said(at)
    assert "Change 7" in text and "Change 3" in text and "Change 2" not in text
    [more] = [b for b in at.get("dialog")[0].button if b.label == "Show all 7"]
    more.click().run()
    assert errors(at) == [] and "Change 1" in said(at)


def test_history_draws_no_second_undo_beside_a_done_line_that_has_one(page, ctx, monkeypatch):
    """cp2 #19: one change, one Undo. While a save's done line in the pop-up keeps its Undo (assign.UNDO, as a best
    fit's Assign and publish leaves it), History's line for that same assignment has none; another line keeps its."""
    from roundup.views import assign
    e = declined_lesson(ctx)
    eid = str(e["event_id"])
    just = line(905, "7:00 AM · Program manager · Published: Indy T. on the lesson", True, "2026-12-16 07:00")
    just["line"]["rows"] = [{"table_name": "assignments", "record_id": 77}]
    older = line(904, "Tue 9:10 AM · Program manager · Added time off", True)
    fake_changes(monkeypatch, eid, [just, older])
    where = "somewhere-said"
    at = page("Program manager", {**opened(eid), assign.NOTES: {where: (True, "Assigned: Indy T.")},
                                  assign.UNDO: {where: (77, "Indy T.", "the lesson", {"id": 77})}})
    undo = [b.key for b in at.get("dialog")[0].button if b.label == "Undo"]
    assert undo == [ui.wkey("dt-undo", "dlg", eid, 904)]


def test_history_names_the_booking_in_words_not_its_code(ctx):
    e = next(x for x in ctx.by_id.values() if str(x["title"]).startswith("CY - "))
    h = {"words": f"Tue 9:10 AM · Program manager · Published: Indy T. on {e['title']}"}
    said = details.line_words(ctx, h, e)
    assert "CY - " not in said and said.endswith(ui.title_words(e, ctx))


def test_with_no_store_or_a_log_it_cant_read_details_has_no_history_part(ctx, monkeypatch):
    # Never a broken pop-up: no store (nothing to read), or a store too old or too new for the read.
    assert details.history_items(dataclasses.replace(ctx, store=None), declined_lesson(ctx)) is None

    def unreadable(*a, **k):
        raise ValueError("an invented store this read doesn't know")
    monkeypatch.setattr(details.changes_view, "read_log", unreadable)
    assert details.history_items(ctx, declined_lesson(ctx)) is None


def test_history_reads_the_real_log_once_changes_undo_has_landed(ctx):
    """With roundup/changes.py on the branch (after the lead merges changes-undo): a change saved in Roundup is in
    the booking's History, newest first, with Undo for the role that made it, and none for another role."""
    pytest.importorskip("roundup.changes")
    e = declined_lesson(ctx)
    sid = str(ctx.snap.staff.loc[ctx.snap.staff["role"] != "volunteer", "staff_id"].iloc[0])
    ctx.store.add("assignments", "Program manager", f"Published: {sid} on the lesson", event_id=e["event_id"],
                  kind="staff", value=sid, status="published", created_by_role="Program manager")
    items = details.history_items(ctx, e)
    assert items and items[0]["may_undo"], items[:1]
    other = ui.Context(ctx.snap, ctx.violations, ctx.attention, ui.View(role="Lodge & operations"), TODAY, ctx.store,
                       ctx.plans, ctx.store.version())
    assert not details.history_items(other, e)[0]["may_undo"]


# e. A list of several bookings: each row leads with its day and opens that booking's Details.
def test_each_row_of_a_list_leads_with_its_day(page, ctx):
    day = TODAY.replace(day=17)
    ids = list(rules.active(ui.on_day(ctx.snap.events, day))["event_id"].iloc[:3])
    at = page("Program manager", {details.DIALOG: {"ids": ids, "page": "home", "heading": "Three bookings"}})
    rows = [b for b in at.get("dialog")[0].button if b.help == "Open its details"]
    assert len(rows) == 3
    assert all(details.DAY_RE.match(b.label.replace("\\", "")) for b in rows), [b.label for b in rows]
    rows[0].click().run()
    assert errors(at) == []
    text = said(at)
    assert "data-part='status'" in text and "Back to the 3 bookings" in text


def test_row_words_lead_with_the_day_and_end_with_the_status(ctx):
    e = declined_lesson(ctx)
    words = details.row_words(ctx, e)
    assert details.DAY_RE.match(words), words
    assert "No\u00a0instructor" in words  # a mark and its word on one line
    assert " ·" not in words  # no line starts with "·": the word before it holds on (ui.keep_together)


# g. The same booking draws the same parts whichever page opened it.
def test_the_same_booking_draws_the_same_parts_from_every_page(page, ctx):
    e = declined_lesson(ctx)
    seen = {}
    for url in ("calendar", "needs", "home"):
        text = said(page("Program manager", opened(e["event_id"], url=url), url=url))
        seen[url] = (parts(text), status_box(text))
    assert len({tuple(p) for p, _ in seen.values()}) == 1, seen
    assert len({b for _, b in seen.values()}) == 1
    assert seen["home"][0][:3] == ["status", "todo", "facts"]


# The status line, worked out on its own.
def test_the_status_line_says_the_need_once_and_marks_a_change():
    st_ = readiness.Status(readiness.NEEDS, "Needs 1 volunteer", "1 more volunteer needed", "need_volunteers", 1)
    assert details._says_again(st_)
    hits = pd.DataFrame([{"rule_id": "volunteer_unfilled", "severity": "check", "message": "x", "event_ids": ["b"]},
                         {"rule_id": "room_closed", "severity": "conflict", "message": "y", "event_ids": ["b"]}])
    v, a = details.without_same_need(st_, hits, pd.DataFrame(), volunteers=1)
    assert list(v["rule_id"]) == ["room_closed"]


def test_a_ready_booking_with_a_conflict_never_reads_ready_and_names_its_bookings(ctx):
    """Never Ready beside a conflict: the status line leads with the conflict, in its own (dashed) look, and its
    words name the booking as the heading does ("Pickleball · ...", never "PB - ...")."""
    for e in sorted(ctx.by_id.values(), key=lambda e: (e["start"], e["title"])):
        row = pd.Series(e)
        if e["event_id"] not in ctx.conflict_ids or ctx.status(row).key != readiness.READY:
            continue
        conf = details._open_conflicts(details.conflict_hits(ctx, row, True)[0])
        if conf and ui.title_words(row, ctx) != e["title"] and e["title"] in str(conf[0].get("message")):
            break
    else:
        pytest.skip("the sample has no Ready booking with a conflict about it by its code")
    lines = details.status_words(ctx, row, planner=True, conflicts=conf)
    assert not any("Ready" in x for x in lines), lines
    assert lines[-1].startswith("\u26a0\ufe0e Conflict: ") and e["title"] not in lines[-1]
    drawn = details.status_html(ctx, row, lines)
    assert "rb-fixbox-conflict" in drawn and "rb-st-ready" not in drawn and "rb-st-conflict" in drawn
    shown = details.named_frame(ctx, details.conflict_hits(ctx, row, True)[0])
    assert not any(e["title"] in str(m) for m in shown["message"])
    assert ui.title_words(row, ctx) in " ".join(shown["message"])


def test_the_best_fix_names_its_booking_in_words_and_leaves_the_kept_fix_alone(ctx):
    """What to do's ready-made fix says the booking as the heading does ("Pickleball · ... uses Board Room instead of
    MPR3", never "PB - ..."), in a copy: the fix Conflicts keeps is unchanged."""
    from roundup import fixes
    e = next(x for x in ctx.by_id.values() if str(x["title"]).startswith("PB - "))
    fix = fixes.Fix(label=f"Move {e['title']} to Board Room", changes=f"\u201c{e['title']}\u201d uses Board Room",
                    rows=({"event_id": e["event_id"], "kind": "room", "value": "Board Room", "replaces": "MPR3"},),
                    done=f"Saved: {e['title']} in Board Room")
    named = details.named_fix(ctx, fix, {"event_ids": [e["event_id"]]})
    for said in (named.label, named.changes, named.done):
        assert "PB - " not in said and ui.title_words(pd.Series(e), ctx) in said, said
    assert fix.changes.startswith(f"\u201c{e['title']}") and named.rows == fix.rows


def test_a_fix_that_settled_the_conflict_says_so_where_it_was_done(page, ctx):
    """After a save from What to do: the ready-made fix's line stays where it was done, under the status line drawn
    again, even once the conflict it settled (and the fix's row with it) is gone."""
    from roundup.views import assign
    e = next(x for x in sorted(ctx.by_id.values(), key=lambda e: (e["start"], e["title"]))
             if pd.Timestamp(x["start"]) > pd.Timestamp(NOW) and x["event_type"] == "day group"
             and x["event_id"] not in ctx.conflict_ids and ctx.status(pd.Series(x)).key == readiness.READY)
    state = {**opened(e["event_id"]), assign.NOTES: {details.fix_spot("dlg", e): (True, "Settled: the room moved.")}}
    text = said(page("Program manager", state))
    assert "Settled: the room moved" in text
    assert text.index("data-part='status'") < text.index("Settled: the room moved") < text.index("data-part='facts'")


def test_a_lesson_short_for_time_off_says_it_once():
    """"✕ No instructor · Wren G. is on time off then" says the time off: the time-off conflict isn't listed again
    under What to do (the best fit takes their place); another conflict still is, and without the away mark the
    time-off hit stays."""
    st_ = SimpleNamespace(rule_id="need_instructor")
    v = pd.DataFrame([{"rule_id": details.TIME_OFF_RULE, "severity": "conflict", "key": "a"},
                      {"rule_id": "room_closed", "severity": "conflict", "key": "b"}])
    a = pd.DataFrame(columns=["reason"])
    kept, _ = details.without_same_need(st_, v, a, away=True)
    assert list(kept["key"]) == ["b"]
    assert list(details.without_same_need(st_, v, a, away=False)[0]["key"]) == ["a", "b"]
    assert list(details.without_same_need(SimpleNamespace(rule_id="ready"), v, a, away=True)[0]["key"]) == ["a", "b"]


def test_a_list_row_wraps_after_a_slash_and_the_changed_mark_wraps_between_words(ctx):
    df = events(ev("Camps/Community/Education day", start="2026-12-17 09:00", end="2026-12-17 10:00",
                   event_type="camp", program_code=""))
    said = details.row_words(ctx, df.iloc[0])
    assert "Camps/\u200bCommunity/\u200bEducation" in said and details.DAY_RE.match(said)
    assert "white-space:nowrap" not in re.search(r"\.rb-dt-changed \{[^}]*\}", details.CSS).group(0)
    e = pd.Series(next(x for x in ctx.by_id.values() if ctx.status(pd.Series(x)).key == readiness.READY))
    drawn = details.status_html(ctx, e, [f"{ctx.status(e).chip} · {ui.CHANGED_LABEL}"])
    assert f"\u270e{ui.NBSP}Changed in Roundup" in html.unescape(drawn)


def test_several_details_in_one_run_with_one_hit_on_two_bookings(page):
    """A page that lists several bookings' Details in one run (ui.event_expanders: Staff & hours' week) can show two
    bookings one conflict is about: each one's best fix has its own keys (a shared key stopped the page)."""
    page("Leadership", {"staff_week": date(2026, 12, 7)}, url="staff")


def test_a_fix_just_picked_says_so_above_the_next_conflicts_fix(page, ctx):
    """With a conflict still left after a fix, what the fix did sits where it was picked: above the next best fix."""
    from roundup.views import assign
    for e in sorted(ctx.by_id.values(), key=lambda e: (e["start"], e["title"])):
        row = pd.Series(e)
        if (pd.Timestamp(e["start"]) > pd.Timestamp(NOW) and e["event_id"] in ctx.conflict_ids
                and details._open_conflicts(details.conflict_hits(ctx, row, True)[0])):
            break
    else:
        pytest.skip("the sample has no booking to come with a conflict")
    state = {**opened(e["event_id"]), assign.NOTES: {details.fix_spot("dlg", e): (True, "Settled: the room moved.")}}
    text = said(page("Program manager", state))
    if "What it would break" not in text:
        pytest.skip("its conflict has no ready-made fix")
    assert text.index("Settled: the room moved") < text.index("What it would break")


def test_what_to_do_starts_with_the_fix_since_the_status_line_names_the_conflict(page, ctx):
    """cp3a #37: a booking with one conflict says it once, in the status line; What to do starts with its fix (its
    buttons in words), never with the conflict's words again."""
    for e in sorted(ctx.by_id.values(), key=lambda e: (e["start"], e["title"])):
        row = pd.Series(e)
        if e["event_id"] not in ctx.conflict_ids or e["start"] < pd.Timestamp("2026-12-16 08:00"):
            continue
        v, _ = details.conflict_hits(ctx, row, True)
        conf = details._open_conflicts(v)
        if len(conf) == 1 and len(v) == 1:
            break
    else:
        pytest.skip("the sample has no booking to come with exactly one conflict")
    text = said(page("Program manager", opened(e["event_id"])))
    todo = text.split(details.TODO_WORDS, 1)[1]
    rule = str(conf[0].get("rule") or "")
    assert f"Conflict: {rule}." not in todo.split(details.SOURCE_WORDS)[0], todo[:400]


def test_a_title_led_by_a_teams_words_has_no_participating_row_repeating_it(ctx):
    """"PC ALL - Winter Club gear check" read "Camps · Winter Club gear check" in its heading, then Participating
    "Winter Club gear check" (cp3a #38): what follows a team's or a kind's own words is what it is, never a group
    taking part. A program's group keeps its row."""
    from roundup import words
    df = events(ev("PC ALL - Sample Club gear check", event_type="camp", start="2026-12-17 09:00",
                   end="2026-12-17 10:00", event_id="pc-all", code=""),
                ev("Comp team - Sample Gate Training", event_type="training", start="2026-12-17 11:00",
                   end="2026-12-17 12:00", event_id="comp", code=""),
                ev("AR - Sample Scout Troop", start="2026-12-17 13:00", end="2026-12-17 14:00", event_id="ar"))
    rows = {r["event_id"]: r for _, r in df.iterrows()}
    for eid in ("pc-all", "comp"):
        assert words.leads_with_words(rows[eid])
        assert "Participating" not in dict(details.fact_rows(ctx, rows[eid])), eid
    assert not words.leads_with_words(rows["ar"])
    assert dict(details.fact_rows(ctx, rows["ar"])).get("Participating") == "Sample Scout Troop"
