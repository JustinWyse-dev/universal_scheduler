"""A change made in Roundup is marked where people look (Wave 11, "see your changes"): a published swap or move is
tagged on the booking (planning.merge: "changed:<id>", a move "moved-from:<start/end>" too) and drawn "✎ Changed in
Roundup" on the Calendar's card and in its hover text, on Home's timeline label, on a My schedule row and on a program
board's cell; a draft is only dotted ("✎ Draft"), never marked as changed; the mark goes after C.CHANGED_MARK_DAYS.

Invented people and bookings only. The pages run in sample mode with data/raw/ pointed at an empty folder, and
Utah's clock is pinned, so nothing depends on the real time of day."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import calendars, data, planning, rules, store, ui
from roundup.store import Store
from roundup.views import calendar_view as cv
from roundup.views import programs

from .conftest import ev, events, person, staff_df
from .test_pages import errors, open_as

PM, STAFF, LEAD = "Program manager", "Staff member", "Leadership"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning, inside the sample's dates
OLD = (pd.Timestamp("2026-12-18 12:00"), pd.Timestamp("2026-12-18 12:30"))
NEW = (pd.Timestamp("2026-12-18 13:00"), pd.Timestamp("2026-12-18 13:30"))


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
                    person("cy-dune", name="Cy Dune"),
                    person("dee-fern", role="volunteer", name="Dee Fern", hourly=False, department="Volunteers"))


def bookings() -> pd.DataFrame:
    """A group Ash teaches (swapped to Bay), a lesson Bay teaches (moved an hour later), a group a draft puts Cy on,
    and one a volunteer picked up a spot on."""
    return events(
        ev("AR - Morning Group", start="2026-12-17 09:00", end="2026-12-17 11:00", staff=["ash-ridge"],
           event_id="swap", notes="Staff: Ash"),
        ev("TB - Afternoon Lesson", start="2026-12-18 12:00", end="2026-12-18 12:30", staff=["bay-cedar"],
           event_id="move", notes="Lesson Time: 12:00pm – 12:30pm | Staff: Bay"),
        ev("CY - Draft Group", start="2026-12-17 13:00", end="2026-12-17 14:00", staff=["ash-ridge"], event_id="draft"),
        ev("HR - Helped Group", start="2026-12-17 15:00", end="2026-12-17 16:00", staff=["cy-dune"], event_id="vol",
           notes="Volunteers: 1 needed"))


def plan(db: Store) -> dict[str, int]:
    """A program manager's changes: the swap saved as a draft and then published, the move and the volunteer's spot
    published at once, and a draft only."""
    ids = {"swap": db.add("assignments", PM, "Put Bay Cedar on AR - Morning Group in place of Ash Ridge",
                          event_id="swap", kind="staff", value="bay-cedar", replaces="ash-ridge", status="draft",
                          created_by_role=PM)}
    db.publish(PM, "assignments", [ids["swap"]], "Published Bay Cedar on AR - Morning Group")
    ids["move"] = db.add("assignments", PM, "Moved TB - Afternoon Lesson", event_id="move", kind=planning.MOVE,
                         value=planning.span_text(*NEW), replaces=planning.span_text(*OLD), status="published",
                         created_by_role=PM)
    ids["vol"] = db.add("assignments", PM, "A volunteer picked up a spot", event_id="vol", kind=planning.VOLUNTEER,
                        value="dee-fern", status="published", created_by_role=PM)
    ids["draft"] = db.add("assignments", PM, "Draft: Cy Dune on CY - Draft Group", event_id="draft", kind="staff",
                          value="cy-dune", status="draft", created_by_role=PM)
    return ids


def context(db: Store, role: str = PM) -> ui.Context:
    """The schedule with the store's plans in it, as `role` sees it (drafts only for a role that publishes)."""
    staff = crew()
    plans = planning.Plans.from_store(db)
    if not store.can(role, "publish"):
        plans = plans.published_only()
    merged = calendars.assign(planning.merge(bookings(), plans, staff), staff)
    snap = SimpleNamespace(events=merged, staff=staff, mode="sample", window=(None, None),
                           resources=pd.DataFrame(columns=["resource_id", "name"]))
    return ui.Context(snap=snap, violations=pd.DataFrame(columns=rules.VIOLATION_COLUMNS), attention=pd.DataFrame(),
                      view=ui.View(role=role), default_day=NOW.date(), store=db, plans=plans)


def row(ctx: ui.Context, event_id: str) -> dict:
    return ctx.by_id[event_id]


def words(value: str) -> str:
    """Words as read: tags out, entities undone, no-break spaces as spaces."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", value)).replace(ui.NBSP, " ").replace("\u2060", "")
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# The tags, and what changed in words (pure)
# ---------------------------------------------------------------------------
def test_a_published_swap_and_move_are_tagged_and_a_draft_is_not():
    db = fresh()
    ids = plan(db)
    ctx = context(db)
    swap, move, draft = row(ctx, "swap"), row(ctx, "move"), row(ctx, "draft")
    assert f"{planning.CHANGED_TAG}:{ids['swap']}" in swap["tags"] and swap["staff"] == ["bay-cedar"]
    assert planning.is_changed(swap) and not planning.is_draft(swap)
    assert (move["start"], move["end"]) == NEW and planning.moved_from(move) == OLD
    assert planning.changed_ids(move) == [ids["move"]]
    assert planning.is_draft(draft) and not planning.is_changed(draft)
    # What changed, newest first, when it took effect (the publish, by Utah's clock) and as which role.
    assert ui.changes(ctx, swap) == [("Bay C. in place of Ash R.", "7:00 AM", PM)]
    assert ui.changes(ctx, move) == [("Moved from 12:00 PM", "7:00 AM", PM)]
    assert ui.change_lines(ctx, move) == ["Moved from 12:00 PM · 7:00 AM"]
    assert ui.changes(ctx, draft) == []  # a draft is nobody's schedule yet
    # A volunteer who picked up a spot is never named.
    assert ui.change_lines(ctx, row(ctx, "vol")) == ["A volunteer picked up a spot · 7:00 AM"]
    assert "Dee" not in " ".join(ui.change_lines(ctx, row(ctx, "vol")))


def test_a_draft_on_a_changed_booking_is_a_draft_first():
    db = fresh()
    plan(db)
    db.add("assignments", PM, "Draft: Cy Dune on AR - Morning Group", event_id="swap", kind="staff", value="cy-dune",
           status="draft", created_by_role=PM)
    ctx = context(db)
    assert planning.is_draft(row(ctx, "swap")) and ui.changes(ctx, row(ctx, "swap")) == []
    assert cv.change_mark(row(ctx, "swap"), ctx) == cv.DRAFT
    # A role that doesn't see drafts sees the published change.
    staff = context(db, STAFF)
    assert ui.changes(staff, row(staff, "swap")) == [("Bay C. in place of Ash R.", "7:00 AM", PM)]


def test_the_mark_goes_after_the_set_number_of_days(monkeypatch):
    db = fresh()
    plan(db)
    assert C.CHANGED_MARK_DAYS == 7
    later = NOW + timedelta(days=C.CHANGED_MARK_DAYS) - timedelta(minutes=1)
    monkeypatch.setattr(data, "mountain_now", lambda: later)
    ctx = context(db)
    assert ui.change_lines(ctx, row(ctx, "swap")) == ["Bay C. in place of Ash R. · Wed Dec 16, 7:00 AM"]
    monkeypatch.setattr(data, "mountain_now", lambda: NOW + timedelta(days=C.CHANGED_MARK_DAYS, minutes=1))
    ctx = context(db)
    assert ui.changes(ctx, row(ctx, "swap")) == [] and planning.is_changed(row(ctx, "swap"))
    card = cv._fc_event(row(ctx, "swap"), ctx, False, ui.LIGHT, "Week")
    assert "rb-changed" not in card["classNames"]
    # A change dated after now (the sample's seed plants some ahead of its clock) isn't one yet.
    monkeypatch.setattr(data, "mountain_now", lambda: NOW - timedelta(hours=1))
    ctx = context(db)
    assert ui.changes(ctx, row(ctx, "swap")) == []


def test_a_change_takes_effect_when_it_is_published_not_when_it_was_saved(monkeypatch):
    db = fresh()
    monkeypatch.setattr(data, "mountain_now", lambda: NOW - timedelta(days=10))
    a = db.add("assignments", PM, "Draft", event_id="swap", kind="staff", value="bay-cedar", replaces="ash-ridge",
               status="draft", created_by_role=PM)
    monkeypatch.setattr(data, "mountain_now", lambda: NOW - timedelta(hours=2))
    db.publish(PM, "assignments", [a], "Published")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    ctx = context(db)
    assert ui.changes(ctx, row(ctx, "swap")) == [("Bay C. in place of Ash R.", "5:00 AM", PM)]


# ---------------------------------------------------------------------------
# Where it's drawn
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("view", ["Day", "Work week", "Week", "Month"])
def test_the_calendar_marks_a_changed_card_in_navy_and_a_draft_only_dotted(view):
    db = fresh()
    plan(db)
    ctx = context(db)
    swap = cv._fc_event(row(ctx, "swap"), ctx, False, ui.LIGHT, view)
    assert "rb-changed" in swap["classNames"] and "rb-draft" not in swap["classNames"]
    assert swap["title"].startswith(ui.CHANGED_MARK)  # cp2 #27: first in its own text
    draft = cv._fc_event(row(ctx, "draft"), ctx, False, ui.LIGHT, view)
    assert "rb-draft" in draft["classNames"] and "rb-changed" not in draft["classNames"]
    if view != "Month":  # Month's one short line keeps its icons only; its hover and Details say the rest
        # The flag joins its mark to its word with a no-break space, so "✎" never ends a line alone.
        assert f"\u270e{ui.NBSP}Draft" in draft["title"] and "Changed in Roundup" not in draft["title"]
    # The mark leads the card's own words, in the heading's navy, never orange.
    css = cv._changed_css(ui.LIGHT)
    assert ".fc-timegrid-event.rb-changed .fc-event-title::first-letter" in css and "::after" not in css
    assert f"color: {ui.LIGHT['heading']}" in css and C.ORANGE.lower() not in css.lower()


def test_the_agenda_says_it_in_words_and_the_hover_text_says_what_changed_and_where():
    db = fresh()
    plan(db)
    db.add("assignments", PM, "Room", event_id="move", kind="room", value="Board Room", status="published",
           created_by_role=PM)
    ctx = context(db)
    agenda = cv._fc_event(row(ctx, "move"), ctx, False, ui.LIGHT, "Agenda")["title"]
    assert agenda.endswith(ui.CHANGED_LABEL)
    assert " ·" not in agenda and f"{ui.NBSP}·" in agenda  # no line of the list starts with "·"
    peek = cv.peek_text(row(ctx, "move"), ctx)
    assert "✎ Changed in Roundup: Board Room added · 7:00 AM" in peek
    assert "✎ Changed in Roundup: Moved from 12:00 PM · 7:00 AM" in peek
    # The room put on it shows on the Week card and in its hover text.
    week = cv._fc_event(row(ctx, "move"), ctx, False, ui.LIGHT, "Week")["title"]
    assert "Board Room" in week and "Board Room" in peek.split(ui.CHANGED_LABEL)[0]
    # A draft's hover text never says it changed.
    assert ui.CHANGED_WORDS not in cv.peek_text(row(ctx, "draft"), ctx)


def test_a_grouped_card_counts_the_changed_bookings_in_it():
    """Three or more bookings at the same time on one calendar are one card in Week (cv.blocks): the changed one in it
    is counted in its words, so the mark isn't lost in the group (the chip then picks it out as a card of its own)."""
    db = fresh()
    plan(db)
    ctx = context(db)
    evs = [row(ctx, "swap"), row(ctx, "draft"), row(ctx, "vol")]
    block = {"id": "grp-test", "cal": evs[0].get("cal", "other"), "start": evs[0]["start"], "end": evs[0]["end"],
             "events": evs}
    title = cv._fc_block(block, ctx, False, ui.LIGHT)["title"]
    assert title.endswith("· ✎ 2 changed in Roundup")  # the swap and the spot picked up; never the draft
    plain = {**block, "events": [row(ctx, "draft")]}
    assert "changed in Roundup" not in cv._fc_block(plain, ctx, False, ui.LIGHT)["title"]


def test_the_chip_counts_the_changed_cards_and_picks_only_them():
    db = fresh()
    plan(db)
    ctx = context(db)
    recs = [row(ctx, i) for i in ("swap", "move", "draft", "vol")]
    counts = cv.chip_counts(recs, ctx)
    assert counts[cv.CHANGED] == 3  # the swap, the move and the spot picked up; never the draft
    assert cv.chip_phrase(cv.CHANGED, 3) == "✎ 3 changed in Roundup"
    assert cv.chip_phrase(cv.CHANGED, 1) == "✎ 1 changed in Roundup"
    frame = pd.DataFrame(recs)
    assert list(cv.only(frame, {cv.CHANGED}, ctx)["event_id"]) == ["swap", "move", "vol"]
    assert cv.CHIPS[-1] == cv.CHANGED and cv.CHIP_LOOK[cv.CHANGED] == ("changed", "border", "solid")


def test_homes_timeline_label_leads_with_the_mark_and_its_hover_says_what():
    db = fresh()
    plan(db)
    ctx = context(db)
    bars, _ = ui.timeline_items(ctx.events, date(2026, 12, 17), ctx)
    by_id = {b["ids"][0]: b for b in bars if len(b["ids"]) == 1}
    swap, draft = by_id["swap"], by_id["draft"]
    assert swap["label"].startswith(f"{ui.CHANGED_MARK} ") and all(f.startswith("✎ ") for f in swap["fits"])
    assert swap["short"].startswith("✎ ") and swap["code"] == "AR"  # the bare code stays as it is
    assert swap["tip_more"].startswith("✎ Changed in Roundup: Bay C. in place of Ash R. · 7:00 AM")
    assert not draft["label"].startswith("✎") and ui.CHANGED_WORDS not in draft["tip_more"]


def test_a_counted_timeline_bar_carries_the_mark_of_a_changed_booking_in_it():
    """A busy slot is one counted bar on Home's timeline ("6 lessons", a ski morning): a changed booking in it
    puts the mark before its label and is counted in its hover text, so the mark isn't lost in the count."""
    db = fresh()
    plan(db)
    ctx = context(db)
    evs = []
    for i in ("swap", "draft"):
        e = dict(row(ctx, i))
        e["s"], e["e"] = pd.Timestamp("2026-12-17 09:00"), pd.Timestamp("2026-12-17 10:00")
        evs.append(e)
    bar = ui._cluster("rec", evs, ctx)
    assert bar["label"].startswith(f"{ui.CHANGED_MARK} ") and bar["code"] == "2 bookings"  # words, never "▦ 2"
    assert bar["tip_more"] == "✎ 1 changed in Roundup · Click to list them"
    plain = ui._cluster("rec", [evs[1], {**evs[1], "event_id": "draft2"}], ctx)
    assert not plain["label"].startswith(ui.CHANGED_MARK) and plain["tip_more"] == "Click to list them"
    bare = ui._cluster("rec", evs)["label"]  # no context: no marks at all
    assert not bare.startswith(ui.CHANGED_MARK) and "▦" not in bare


def test_a_lone_bar_between_merged_bars_keeps_the_mark_and_says_what_changed():
    """When even one counted bar per slot needs too many lanes, overlapping bookings merge (ui._merge_overlaps): a
    lone booking between them, or after them, is drawn as its own bar with the session's context, so a change made
    in Roundup keeps its mark and its hover text, as on every other bar."""
    db = fresh()
    plan(db)
    ctx = context(db)

    def at(event_id: str, start: str, end: str, new_id: str | None = None) -> dict:
        e = dict(row(ctx, event_id))
        e["s"], e["e"] = pd.Timestamp(start), pd.Timestamp(end)
        e["event_id"] = new_id or event_id
        return e

    first = [at("draft", "2026-12-17 07:00", "2026-12-17 08:00", "d1"),
             at("draft", "2026-12-17 07:30", "2026-12-17 08:30", "d2")]
    lone = at("swap", "2026-12-17 09:00", "2026-12-17 11:00")
    then = [at("draft", "2026-12-17 12:00", "2026-12-17 13:00", "d3"),
            at("draft", "2026-12-17 12:15", "2026-12-17 13:00", "d4")]
    for evs in (first + [lone] + then, first + [lone]):  # between merged bars, and last
        bars = ui._merge_overlaps("rec", evs, ctx)
        bar = next(b for b in bars if b["ids"] == ["swap"])
        assert bar["label"].startswith(f"{ui.CHANGED_MARK} ") and bar["short"].startswith(f"{ui.CHANGED_MARK} ")
        assert bar["tip_more"].startswith("✎ Changed in Roundup: Bay C. in place of Ash R.")
        assert bar == ui._single("rec", lone, ctx)  # the same bar as when it stands alone
        assert all(len(b["ids"]) == 2 for b in bars if b is not bar)
    plain = next(b for b in ui._merge_overlaps("rec", first + [lone]) if b["ids"] == ["swap"])
    assert not plain["label"].startswith(ui.CHANGED_MARK)  # no context: no marks at all


def test_a_program_board_cell_gets_a_small_mark():
    db = fresh()
    plan(db)
    ctx = context(db)
    cell = programs._cell("AR - Morning Group", ids=["swap"], ctx=ctx)
    assert "rb-changed" in cell and words(cell).endswith(ui.CHANGED_LABEL)
    narrow = programs._cell("AM", ids=["swap"], ctx=ctx, marks_only=True)
    assert words(narrow).startswith("✎ AM") and f'title="{ui.CHANGED_WORDS}"' in narrow
    assert "rb-changed" not in programs._cell("CY", ids=["draft"], ctx=ctx)
    assert "rb-changed" not in programs._cell("CY", ids=["swap"])  # without the session's context: no status at all


def test_a_school_visits_level_never_shows_roundups_own_tags():
    """The school board listed every tag as its Level: a published change put "changed:12" there."""
    src = (C.ROOT / "roundup" / "views" / "programs.py").read_text(encoding="utf-8")
    assert '"Level": visits["tags"].apply(lambda t: ", ".join(t))' not in src


def test_my_schedule_marks_a_row_a_published_change_touched(monkeypatch):
    """A staff member's own row says "✎ Changed in Roundup" once a program manager publishes a change to it; a
    draft never reaches them."""
    at = open_as(monkeypatch, "my", STAFF)
    assert errors(at) == []
    sid = at.session_state["view_person"]
    snap = data.load_snapshot("sample")
    act = rules.active(snap.events)
    mine = act[act["staff"].apply(lambda s: sid in s) & (act["start"] > pd.Timestamp(NOW))
               & ~act["all_day"].astype(bool)].sort_values("start")
    assert len(mine) >= 2
    first, second = mine.iloc[0], mine.iloc[1]
    try:  # the store the page reads: this session's sample copy, or the one shared copy
        db = at.session_state["_rb_store_sample"]
    except KeyError:
        db = ui.open_store("sample")
    db.add("assignments", PM, "Room", event_id=first["event_id"], kind="room", value="Board Room",
           status="published", created_by_role=PM)
    db.add("assignments", PM, "Draft room", event_id=second["event_id"], kind="room", value="Board Room",
           status="draft", created_by_role=PM)
    at.run()
    assert errors(at) == []
    marked = [b.label for b in at.button if ui.CHANGED_LABEL in str(b.label)]
    # The first booking's row (its title reads in words there, my_schedule.own_title: found by its time).
    label = html.unescape(marked[0].replace("\\", "")).replace("\u00a0", " ") if marked else ""
    assert len(marked) == 1 and rules.fmt_time(first["start"]) in label, marked
    assert not [b.label for b in at.button if "✎ Draft" in str(b.label)]
