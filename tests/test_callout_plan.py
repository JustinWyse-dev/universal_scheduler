"""Someone called out in a few clicks (roundup/views/callout.py, Wave 17): who works today first, one button, the
done line once (its counts the plan's own), the cover plan with each shift's best fit, Assign all best fits in one
review, and one Undo for each click (Store.batch and Store.undo_batch).

The store's batches come from Wave 17's changes-undo package. Until a store has them, the `batches` fixture gives
Store a stand-in with the same names (batch() and undo_batch(role, batch, *, by_key, now)) that takes back the rows
one click added; once the store has its own, the tests use those.

Invented data only: invented people and bookings, and the committed sample (searched for what a test needs, never
named here), with Utah's clock pinned."""
from __future__ import annotations

import contextlib
import re
import uuid
from datetime import date, timedelta

import pandas as pd
import pytest
import streamlit as st

from roundup import config as C
from roundup import data, planning, rules, skicover, store, ui
from roundup.views import callout, home_rail

from .conftest import ev, events, person, staff_df
from .test_callout import THU, FRI, _store, _texts, _their_program, _three_shifts, crew, visit, week
from .test_pages import errors
from .test_todo import NOW, PM, TODAY, fresh
from .test_todo import context as _context_of

RESOURCES = pd.DataFrame(columns=["resource_id", "name", "resource_type", "location"])


def context(db, role, staff_id="", programs=(), evs=None, staff=None) -> ui.Context:
    """test_todo's context, with what Home's best fit reads too (the resources)."""
    ctx = _context_of(db, role, staff_id, programs=programs, evs=evs, staff=staff)
    ctx.snap.resources = RESOURCES
    return ctx


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)
    for k in (home_rail.FIT, callout.PICKS, callout.WHO, callout.REVIEW, callout.ALL_DONE, callout.MARKED, callout.SEEN,
              "_rb_callout_review_rows"):
        st.session_state.pop(k, None)


# ---------------------------------------------------------------------------
# A stand-in for the store's batches, until the store has its own
# ---------------------------------------------------------------------------
UNDOABLE = ("confirmations", "availability_exceptions", "assignments")


@contextlib.contextmanager
def _batch(self):
    """Every row this click adds is one batch (the audit lines written inside it); a batch inside a batch is the
    outer one."""
    open_ = getattr(self, "_w17_open", None)
    if open_:
        yield open_
        return
    bid = uuid.uuid4().hex[:12]
    before = int(self.rows("audit_log")["id"].max() or 0) if not self.rows("audit_log").empty else 0
    self._w17_open = bid
    try:
        yield bid
    finally:
        self._w17_open = None
        log = self.rows("audit_log")
        self.__dict__.setdefault("_w17_batches", {})[bid] = [
            (r["table_name"], int(r["record_id"])) for r in log[log["id"] > before].to_dict("records")
            if r["action"] == "added" and r["table_name"] in UNDOABLE]


def _undo_batch(self, role, batch, *, by_key="", now=None):
    """Take back every row the click added, newest first."""
    rows = self.__dict__.get("_w17_batches", {}).pop(batch, [])
    for table, rid in reversed(rows):
        self.remove(table, rid, role, f"Undone: {table} {rid}", check=False)
    return f"Undone {len(rows)}"


@pytest.fixture
def batches(monkeypatch):
    """The store's own batches, or the stand-in (the store's names and arguments) when it has none yet. Returns a
    function giving the batch id of each audit line of a table, by record id."""
    real = getattr(store.Store, "undo_batch", None) is not None
    if not real:
        monkeypatch.setattr(store.Store, "batch", _batch, raising=False)
        monkeypatch.setattr(store.Store, "undo_batch", _undo_batch, raising=False)

    def batch_of(db: store.Store, table: str) -> dict[int, str]:
        if real:
            log = db.rows("audit_log")
            log = log[(log["table_name"] == table) & (log["action"] == "added")]
            return {int(r["record_id"]): str(r["batch"]) for r in log.to_dict("records")}
        return {rid: b for b, rows in db.__dict__.get("_w17_batches", {}).items() for t, rid in rows if t == table}
    return batch_of


# ---------------------------------------------------------------------------
# a. Who called out: working today first
# ---------------------------------------------------------------------------
def test_the_picker_starts_with_who_works_today_each_with_their_program_and_first_booking():
    today = TODAY.isoformat()
    evs = events(
        ev("AR - Late Group", start=f"{today} 13:00", end=f"{today} 14:00", staff=["sky-larch"], event_id="late"),
        ev("AR - Early Group", start=f"{today} 09:00", end=f"{today} 10:15", staff=["pat-ember"], event_id="early"),
        ev("AR - Second Group", start=f"{today} 10:30", end=f"{today} 11:30", staff=["sky-larch"], event_id="sec"),
        ev("AR - Over Already", start=f"{today} 05:00", end=f"{today} 06:00", staff=["fern-oak"], event_id="over"),
        ev("Time off", start=f"{today} 00:00", end=f"{TODAY + timedelta(days=1)} 00:00", all_day=True,
           staff=["rowan-ash"], event_type="time off", event_id="off"),
        ev("AR - Tomorrow", start=f"{THU} 09:00", end=f"{THU} 10:00", staff=["dale-ridge"], event_id="tmr"),
        ev("AR - Volunteers", start=f"{today} 08:00", end=f"{today} 09:00", staff=["wren-vale"], event_id="vol"),
        ev("AR - Ivy's Group", start=f"{today} 15:00", end=f"{today} 16:00", staff=["ivy-dale"], event_id="ivy"))
    ctx = context(fresh(), PM, programs=["Recreation"], evs=evs, staff=crew())
    ids, labels, working = callout.picker(ctx, TODAY, NOW)
    plain = {k: v.replace("\u00a0", " ") for k, v in labels.items()}
    # Working today first, soonest first, each "Name I. · Program · h:mm AM" (their first booking that isn't over).
    assert working == 3 and ids[:3] == ["pat-ember", "sky-larch", "ivy-dale"]
    assert [plain[s] for s in ids[:3]] == ["Pat E. · Recreation · 9:00 AM", "Sky L. · Recreation · 10:30 AM",
                                           "Ivy D. · Equestrian · 3:00 PM"]
    # Then My programs' staff (Recreation), then everyone else, each "Name I. · Program"; never a volunteer, and
    # neither time off nor a booking already over makes anyone "working".
    rest = ids[3:]
    assert "wren-vale" not in ids and {"fern-oak", "rowan-ash", "dale-ridge"} <= set(rest)
    assert plain["fern-oak"] == "Fern O. · Recreation" and plain["lark-pine"] == "Lark P. · Adventure"
    assert rest.index("lark-pine") > max(rest.index(s) for s in rest if s != "lark-pine")  # Adventure last
    assert callout.WORKING_CAPTION == "Working today first."


def test_the_picker_says_on_call_and_puts_a_whole_day_after_the_timed_ones():
    today = TODAY.isoformat()
    evs = events(ev("Pat E. · on call", start=f"{today} 00:00", end=f"{TODAY + timedelta(days=1)} 00:00",
                    all_day=True, staff=["pat-ember"], event_type="on call", event_id="oc"),
                 ev("AR - Group", start=f"{today} 15:00", end=f"{today} 16:00", staff=["sky-larch"], event_id="g"))
    ctx = context(fresh(), PM, programs=["Recreation"], evs=evs, staff=crew())
    ids, labels, working = callout.picker(ctx, TODAY, NOW)
    assert working == 2 and ids[:2] == ["sky-larch", "pat-ember"]
    assert labels["pat-ember"] == "Pat E. · Recreation · on call"


def test_the_picker_keeps_its_choices_while_someone_is_picked():
    """Marking them out takes them off "working today"; the box's choices stay as they were while they're picked (a
    choice whose words changed under the browser's box would empty it on the next click), and are worked out again
    once nobody is picked."""
    today = TODAY.isoformat()
    evs = events(ev("AR - Early Group", start=f"{today} 09:00", end=f"{today} 10:15", staff=["pat-ember"],
                    event_id="early"))
    db = fresh()
    ctx = context(db, PM, programs=["Recreation"], evs=evs, staff=crew())
    first = callout.picks(ctx, TODAY, NOW)
    assert first[2] == 1 and first[0][0] == "pat-ember"
    st.session_state[callout.WHO] = "pat-ember"
    db.decline_shifts(PM, "", "pat-ember", ["early"])
    ctx = context(db, PM, programs=["Recreation"], evs=evs, staff=crew())
    assert callout.picker(ctx, TODAY, NOW)[2] == 0  # not working any more
    assert callout.picks(ctx, TODAY, NOW) == first  # but the box keeps its choices
    st.session_state[callout.WHO] = None
    assert callout.picks(ctx, TODAY, NOW)[2] == 0


# ---------------------------------------------------------------------------
# b. One button
# ---------------------------------------------------------------------------
def test_the_button_names_the_person_and_counts_the_shifts():
    four = events(*[ev(f"AR - Group {i}", start=f"{THU} {8 + 2 * i:02d}:00", end=f"{THU} {9 + 2 * i:02d}:00",
                       staff=["pat-ember"], event_id=f"g{i}") for i in range(4)])
    ctx = context(fresh(), PM, programs=["Recreation"], evs=four, staff=crew())
    on, _ = callout.shifts(ctx, "pat-ember", [THU], NOW)
    assert len(on) == 4
    assert callout.mark_label(ctx, "pat-ember", len(on)) == "Mark Pat E. out of 4 shifts"
    assert callout.mark_label(ctx, "pat-ember", 1) == "Mark Pat E. out of 1 shift"


# ---------------------------------------------------------------------------
# c and d. The done line once, its counts the plan's; Undo takes the whole click back
# ---------------------------------------------------------------------------
def _plan_rows(at) -> int:
    return sum(1 for m in at.markdown if "rb-plan-head" in m.value)


def test_marking_out_says_it_once_with_the_counts_the_plan_shows_and_undo_puts_it_all_back(
        monkeypatch, sample_snapshot, batches):
    sid, days = _three_shifts(sample_snapshot)
    at = visit(monkeypatch, PM, **{callout.WHO: sid, callout.FROM: days[0], callout.TO: days[1]},
               **_their_program(sample_snapshot, sid))
    assert errors(at) == []
    db = _store(at)
    [mark] = [b for b in at.button if b.key == "callout_mark"]
    n = int(re.search(r"out of (\d+) shifts?", mark.label).group(1))
    answers0, off0 = len(db.rows("confirmations")), len(db.rows("availability_exceptions"))
    at.checkbox(key=callout.OFF).check().run()
    [b for b in at.button if b.key == "callout_mark"][0].click().run()
    assert errors(at) == []
    added = db.rows("availability_exceptions").iloc[off0:]
    assert len(db.rows("confirmations")) - answers0 == n and not added.empty
    said = [m.value for m in at.markdown if "Marked " in m.value]
    assert len(said) == 1  # once, where the button was: nothing else repeats it
    line = said[0].replace("\u00a0", " ")
    need = int(re.search(r"· (\d+) needs? someone", line).group(1)) if "someone" in line else 0
    assert f"out of {n} shift" in line and need == _plan_rows(at)  # the done line counts the plan's own rows
    quiet = " ".join(m.value for m in at.markdown if "rb-plan-quiet" in m.value).replace("\u00a0", " ")
    covered = int(re.search(r"(\d+) still (?:has|have) someone", line).group(1)) if "still" in line else 0
    if covered:
        assert f"{covered} still" in quiet
    assert "Back to To do" not in [p.proto.label for p in at.get("page_link")]
    assert "Back to To do" not in [b.label for b in at.button]
    # Undo: back on every shift, and the time off the same click added is gone.
    [undo] = [b for b in at.button if b.key == "callout_undo"]
    undo.click().run()
    assert errors(at) == []
    active = db.rows("confirmations")
    active = active[(active["staff_id"] == sid) & (active["status"] == "active")]
    assert not (active["state"] == store.DECLINED).any()
    left = db.rows("availability_exceptions")
    assert not set(added["id"]) & set(left["id"])
    words = _texts(at).replace("\u00a0", " ")
    who = ui.name_or_someone(SimpleCtx(sample_snapshot), sid)
    assert f"Undone: {who} is back on {ui.plural(n, 'shift')}." in words
    assert [b for b in at.button if b.key == "callout_mark"]  # the button is back, in the same place


class SimpleCtx:
    """Enough of a context for ui.name_or_someone on the sample's staff list."""

    def __init__(self, snap):
        self._names = dict(zip(snap.staff["staff_id"].astype(str), snap.staff["name"]))

    def staff_name(self, sid):
        return self._names.get(str(sid), str(sid))


class _OlderStore:
    """A store from before Store.batch and Store.undo_batch: every other name passes through to the real one. (The
    store's own writes may open a batch themselves once it has them, so its class is never stripped of them.)"""

    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        if name in ("batch", "undo_batch"):
            raise AttributeError(name)
        return getattr(self._db, name)


def test_without_store_batches_the_writes_still_happen_and_no_undo_is_drawn():
    db = fresh()
    older = _OlderStore(db)
    got, batch = callout.in_one_batch(older, lambda: db.decline_shifts(PM, "", "pat-ember", ["m"]))
    assert got and batch is None
    assert not db.rows("confirmations").empty  # the write happened
    ctx = context(db, PM, programs=["Recreation"], evs=week(), staff=crew())
    ctx.store = older
    assert not callout.can_undo(ctx, batch) and not callout.can_undo(ctx, "a-batch-id")


def test_one_click_is_one_batch_and_its_undo_takes_back_the_shifts_and_the_time_off(batches):
    db = fresh()
    ctx = context(db, PM, programs=["Recreation"], evs=week(), staff=crew())
    st.session_state[callout.OFF] = True
    callout._mark_out(ctx, "pat-ember", ["m", "a", "f"], [THU, FRI])
    found = st.session_state[callout.MARKED]
    assert found["batch"] and found["off"] == 2 and sorted(found["ids"]) == ["a", "f", "m"]
    answers, off = batches(db, "confirmations"), batches(db, "availability_exceptions")
    assert len(answers) == 3 and len(off) == 2 and len(set(answers.values()) | set(off.values())) == 1
    ctx = context(db, PM, programs=["Recreation"], evs=week(), staff=crew())
    plan = callout._frozen_plan(ctx, "pat-ember")
    assert plan["need"] == ["m", "a", "f"] and callout.done_words(plan).startswith(
        "Marked Pat E. out of 3 shifts · 3 need someone · Time off added for 2 days.")
    callout._undo_mark(ctx)
    assert db.rows("availability_exceptions").empty
    left = db.rows("confirmations")
    assert left[left["status"] == "active"].empty
    assert st.session_state[callout.MARKED]["words"] == "Undone: Pat E. is back on 3 shifts."


def test_time_off_for_someone_outside_my_programs_is_asked_for_in_the_batch_and_undo_takes_the_request_back(batches):
    """A program manager marking out someone outside My programs: the time off is a waiting request, never approved at
    once, in the same batch as the answers, and Undo takes the request back with them."""
    db = fresh()
    ctx = context(db, PM, programs=["Equestrian"], evs=week(), staff=crew())
    st.session_state[callout.OFF] = True
    callout._mark_out(ctx, "pat-ember", ["m", "a", "f"], [THU, FRI])
    found = st.session_state[callout.MARKED]
    off = db.rows("availability_exceptions")
    assert len(off) == 2 and set(off["status"]) == {"proposed"} and found["outside"] and found["off"] == 2
    answers, asked = batches(db, "confirmations"), batches(db, "availability_exceptions")
    assert len(set(answers.values()) | set(asked.values())) == 1
    ctx = context(db, PM, programs=["Equestrian"], evs=week(), staff=crew())
    assert "asked for" in callout.done_words(callout._frozen_plan(ctx, "pat-ember")).lower()
    callout._undo_mark(ctx)
    left = db.rows("availability_exceptions")
    assert left.empty or left[left["status"].isin(["proposed", "approved"])].empty


# ---------------------------------------------------------------------------
# e. Assign all best fits
# ---------------------------------------------------------------------------
def test_assign_all_reviews_each_best_fit_saves_one_that_breaks_a_rule_as_a_draft_in_one_batch(batches):
    """Sky (Recreation, My programs) is the best fit for the Thursday and the Friday group, each fine alone, but
    with a 3-hour week the two together go over it: the review says so, and Publish all saves that one as a
    draft, both in one batch."""
    crew_ = staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch", max_hours=3),
                     person("lark-pine", name="Lark Pine", department="Adventure"))
    evs = events(ev("AR - Morning Group", start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"], event_id="m"),
                 ev("AR - Friday Group", start=f"{FRI} 09:00", end=f"{FRI} 11:00", staff=["pat-ember"], event_id="f"))
    db = fresh()
    db.decline_shifts(PM, "", "pat-ember", ["m", "f"])
    ctx = context(db, PM, programs=["Recreation"], evs=evs, staff=crew_)
    assert all(callout.best_fit(ctx, ctx.by_id[e])[2]["staff_id"] == "sky-larch" for e in ("m", "f"))
    rows = callout.review_rows(ctx, ["m", "f"])
    assert [(r["event_id"], r["asg"]["value"]) for r in rows] == [("m", "sky-larch"), ("f", "sky-larch")]
    assert not rows[0]["conflict"] and rows[1]["conflict"]
    # Why each is the one used, in the ranking's words (fixes.why_line), between who and what it breaks.
    assert rows[0]["why"].startswith("Instructor · ") and "of 3 hours this week" in rows[0]["why"]
    assert callout.review_line(rows[0]).replace("\u00a0", " ") == \
        f"Sky L. on Archery, Thu Dec 17, 9:00 AM · {rows[0]['why']} · breaks nothing"
    assert "⚠︎ Breaks: " in callout.review_line(rows[1])
    assert callout.breaks_words(1) == "1 would break a rule: it will be saved as a draft."
    callout._save_all(ctx, "pat-ember", ["m", "f"], True)
    asg = db.rows("assignments")
    assert list(zip(asg["event_id"], asg["status"])) == [("m", store.PUBLISHED), ("f", store.DRAFT)]
    assert len(set(batches(db, "assignments").values())) == 1  # Publish all writes one batch
    done = st.session_state[callout.ALL_DONE]
    assert done["batch"] and done["words"] == ("✓ Assigned 1: Sky L. on Archery (Thu) · 1 saved as a draft: "
                                               "Sky L. on Archery (Fri)")
    # Said once, in Assign all's own line: none of the Assign form's lines is left behind.
    from roundup.views import assign
    assert not [w for w in st.session_state.get(assign.NOTES, {}) if str(w).startswith(callout.ALL_KEY)]
    callout._undo_all(context(db, PM, programs=["Recreation"], evs=evs, staff=crew_))
    assert db.rows("assignments").empty
    assert st.session_state[callout.ALL_DONE]["words"] == "Undone: Sky L. is off those shifts again."


def test_assign_all_never_puts_one_person_on_two_shifts_at_once():
    evs = events(ev("AR - Morning Group", start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"], event_id="m"),
                 ev("AR - Also Morning", start=f"{THU} 10:00", end=f"{THU} 11:30", staff=["pat-ember"], event_id="x"))
    db = fresh()
    db.decline_shifts(PM, "", "pat-ember", ["m", "x"])
    ctx = context(db, PM, programs=["Recreation"], evs=evs, staff=crew())
    rows = callout.review_rows(ctx, ["m", "x"])
    picks = [r["asg"]["value"] for r in rows]
    assert len(picks) == 2 and len(set(picks)) == 2 and not any(r["conflict"] for r in rows)
    assert callout.all_done_words([], rows).startswith("✎ Saved 2 as drafts: ")


# ---------------------------------------------------------------------------
# f. A ski sheet lesson: only people checked off for it
# ---------------------------------------------------------------------------
def test_a_ski_lesson_s_best_fit_is_checked_off_for_it():
    from roundup.sample_data import SKI_SEED
    from .test_rank import _context
    ctx = _context(PM, ("Ski & Snowboard",))
    ski = skicover.inputs(ctx.snap)
    plant = SKI_SEED["callout"]
    [lesson] = [e for e in ctx.by_id.values() if skicover.is_sheet_lesson(e, ski)
                and plant["instructor"] in planning.declined_by(e) and e["start"].date() == TODAY
                and skicover.spec_of(e, ski)["half"] == plant["half"]]
    found = callout.best_fit(ctx, lesson)
    assert found is not None
    spec = skicover.spec_of(lesson, ski)
    assert skicover.checked_off(str(found[2]["staff_id"]), spec["discipline"], ski) is True
    assert callout.plan_of(ctx, [lesson["event_id"]])["need"] == [str(lesson["event_id"])]


# ---------------------------------------------------------------------------
# g. Marks: red only for no instructor
# ---------------------------------------------------------------------------
def test_a_staff_shift_reads_needs_staff_never_the_red_cross():
    staff_mark = callout.mark_html("staff")
    assert "Needs staff" in staff_mark and "✕" not in staff_mark and "rb-st-needs" in staff_mark
    lesson = callout.mark_html("instructor")
    assert "✕" in lesson and "No instructor" in lesson and "rb-st-no_instructor" in lesson
    shift = ev("Front desk shift", start=f"{THU} 08:00", end=f"{THU} 12:00", staff=["pat-ember"],
               event_type="staff shift", code="", event_id="shift")
    db = fresh()
    db.decline_shifts(PM, "", "pat-ember", ["shift"])
    ctx = context(db, PM, programs=["Recreation"], evs=events(shift), staff=crew())
    assert callout.staffing_need(ctx.by_id["shift"]) == "staff"
    assert callout.plan_of(ctx, ["shift"])["need"] == ["shift"]


def test_the_words_of_a_plan_row_and_the_quiet_line():
    db = fresh()
    evs = events(ev("AR - Morning Group", start=f"{THU} 09:00", end=f"{THU} 11:00", staff=["pat-ember"], event_id="m"),
                 ev("CY - Afternoon", start=f"{THU} 14:15", end=f"{THU} 15:30", staff=["pat-ember", "sky-larch"],
                    event_id="a", code="CY"),
                 ev("Planning meeting", start=f"{FRI} 08:00", end=f"{FRI} 08:30", staff=["pat-ember"],
                    event_type="meeting", code="", event_id="meet"))
    db.decline_shifts(PM, "", "pat-ember", ["m", "a", "meet"])
    ctx = context(db, PM, programs=["Recreation"], evs=evs, staff=crew())
    plan = callout.plan_of(ctx, ["meet", "a", "m"])
    assert plan == {"need": ["m"], "covered": ["a"], "spare": ["meet"]}  # soonest first in each
    assert callout.row_title(ctx.by_id["m"]).replace("\u00a0", " ") == "Archery · Morning Group, Thu Dec 17, 9:00 AM"
    lines = [x.replace("\u00a0", " ") for x in callout.quiet_words(ctx, plan["covered"], plan["spare"])]
    assert lines[0].startswith("1 still has someone: ") and lines[0].endswith("(Sky L. is on it)")
    assert lines[1] == "1 needs nobody else: Planning meeting, Fri Dec 18, 8:00 AM"
    need, covered, spare = callout.marked_counts(ctx, ["m", "a", "meet"])
    assert callout.marked_words("Pat E.", need, covered, spare=spare) == (
        "Marked Pat E. out of 3 shifts · 1 needs someone · 1 still has someone · 1 needs nobody else")


def test_where_offering_a_shift_stands():
    db = fresh()
    db.decline_shifts(PM, "", "pat-ember", ["m"])
    ctx = context(db, PM, programs=["Recreation"], evs=week(), staff=crew())
    assert callout.outcome_words(ctx, "m") == ""
    db.offer_shift(PM, "m", "instructor", ["sky-larch", "lark-pine"])
    ctx = context(db, PM, programs=["Recreation"], evs=week(), staff=crew())
    assert callout.outcome_words(ctx, "m") == "Offered · no answer yet"
    offers = db.rows("shift_offers")
    db.pass_offer("Staff member", "sky-larch", int(offers.loc[offers["staff_id"] == "sky-larch", "id"].iloc[0]))
    ctx = context(db, PM, programs=["Recreation"], evs=week(), staff=crew())
    assert callout.outcome_words(ctx, "m") == "Offered · no answer yet · 1 said no"
    db.pass_offer("Staff member", "lark-pine", int(offers.loc[offers["staff_id"] == "lark-pine", "id"].iloc[0]))
    ctx = context(db, PM, programs=["Recreation"], evs=week(), staff=crew())
    assert callout.outcome_words(ctx, "m") == "Said no"


def test_a_link_never_opens_the_page_on_a_day_before_today(monkeypatch):
    seen = {}
    monkeypatch.setattr(st, "query_params", {"person": "pat-ember", "day": (TODAY - timedelta(days=3)).isoformat()})
    monkeypatch.setattr(st, "session_state", seen)
    callout._from_address({"pat-ember": "Pat E."}, TODAY)
    assert seen[callout.WHO] == "pat-ember" and seen[callout.FROM] == TODAY
    assert isinstance(seen[callout.FROM], date)


def test_the_caption_says_how_the_list_is_ordered_not_that_everyone_is_within_their_hours():
    """cp2 #30: rows may read "Outside their weekly hours", so the caption never claims everyone is within them."""
    src = (C.ROOT / "roundup" / "views" / "callout.py").read_text(encoding="utf-8")
    assert "within their hours and days off" not in src
    assert "free for all of it, in the order Roundup picks" in src


def test_rules_kept_for_the_page(sample_snapshot):
    """The writes stay those the page always made: no reason, no note (store.decline_shifts), a volunteer never in the
    picker (people_list's people)."""
    vols = set(sample_snapshot.staff.loc[sample_snapshot.staff["role"] == "volunteer", "staff_id"].astype(str))
    ctx = context(fresh(), PM, programs=["Recreation"], evs=rules.active(sample_snapshot.events),
                  staff=sample_snapshot.staff)
    ids, _, _ = callout.picker(ctx, TODAY, NOW)
    assert ids and not set(ids) & vols
    assert pd.Series(ids).is_unique


def _drawn(node, out: list[str] | None = None) -> list[str]:
    """Every element in the order drawn: a button's key, a markdown's words."""
    out = [] if out is None else out
    kind = getattr(node, "type", None)
    if kind == "button":
        out.append(f"button:{node.key}")
    elif kind == "markdown":
        out.append(str(node.value))
    for child in getattr(node, "children", {}).values():
        _drawn(child, out)
    return out


def test_their_day_has_its_own_heading_above_the_button_and_the_cover_plan_comes_last(
        monkeypatch, sample_snapshot, batches):
    """cp3a #33: their day is drawn under its own heading, before the button and its done line, and the Cover plan
    after them, so the day never reads as part of the plan, before or after they're marked out."""
    sid, days = _three_shifts(sample_snapshot)
    at = visit(monkeypatch, PM, **{callout.WHO: sid, callout.FROM: days[0], callout.TO: days[0]},
               **_their_program(sample_snapshot, sid))
    assert errors(at) == []
    order = _drawn(at.main)
    grid = next(i for i, t in enumerate(order) if "rb-dp-grid" in t)
    assert grid < order.index("button:callout_mark")
    [b for b in at.button if b.key == "callout_mark"][0].click().run()
    assert errors(at) == []
    order = _drawn(at.main)
    grid = next(i for i, t in enumerate(order) if "rb-dp-grid" in t)
    done = next(i for i, t in enumerate(order) if "Marked " in t)
    plan = next((i for i, t in enumerate(order) if ">Cover plan<" in t), len(order))
    assert grid < done < plan
