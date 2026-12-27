"""The TV board live (views/tv.py): what is written in Roundup reaches the wall at its next refresh, and the wall
stays up. The lobby board (?board=tv) runs headless through Streamlit's AppTest on the sample, with Utah's clock
set; its next refresh is the next run (in a browser its fragment reruns every C.TV_REFRESH_SECONDS). What a
manager or a staff member does in another session goes into the store every session shares (C.DEMO_STORE
"shared"), through the same Store calls their pages make. Invented data only."""
from __future__ import annotations

import html
import logging
import re
import sys
from datetime import datetime, timedelta

import pytest

from roundup import config as C
from roundup import data, needs, offers, people, rules, tv, ui
from roundup import store as rstore
from roundup.views import offer as offer_view
from roundup.views import tv as tv_view

from .test_pages import _board, errors, run_page

PM, STAFF = "Program manager", "Staff member"
NOW = datetime(2026, 12, 12, 8, 7)  # a Saturday in the sample's weeks (tests read the sample's own dates)
NOTE = "This copy gives each visitor their own sample, so changes made elsewhere don't reach this board."


@pytest.fixture
def clock(monkeypatch, tmp_path):
    """Sample data only (data/raw/ is an empty folder), one store for every session, and Utah's clock set: the
    board always shows now. Move it on with clock[0]."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(C, "DEMO_STORE", "shared")
    now = [NOW]
    monkeypatch.setattr(data, "mountain_now", lambda: now[0])
    return now


def _wall(monkeypatch, role: str | None = None):
    """The lobby board on its own address, or (with a role) "View as: Display (TV board)"."""
    at = run_page(monkeypatch, "home", role) if role else run_page(monkeypatch, "home", query={"board": "tv"})
    assert errors(at) == []
    return at


def _refresh(at, clock, seconds: float = C.TV_REFRESH_SECONDS) -> str:
    """The board's next refresh, `seconds` on: what it shows then."""
    clock[0] += timedelta(seconds=seconds)
    at.run()
    assert errors(at) == []
    return _board(at)


def _words(part: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", part)).split())


def _rows(board: str) -> list[str]:
    """Each lesson's row on the wall, in words."""
    return [_words(chunk.split("</section>")[0]) for chunk in re.split(r"(?=<div class='tv-row)", board)[1:]]


def _row(board: str, r: tv.Row) -> list[str]:
    """The rows on the wall with this lesson's time, name and whom it is for."""
    return [w for w in _rows(board) if all(x in w for x in (rules.fmt_time(r.start), r.lesson, r.who))]


def _band(board: str) -> str:
    """The "Shifts to pick up" band, as its html."""
    return board.split("<section class='tv-shifts'")[1].split("</section>")[0] if "tv-shifts" in board else ""


def _items(board: str) -> list[str]:
    """Each shift the band lists, in words."""
    return [_words(li) for li in re.findall(r"<li[^>]*>(.*?)</li>", _band(board), flags=re.S)]


def _staff_free(snap, plans, event_id: str) -> list[str]:
    """Who could teach it (Open needs' Who's free; never a volunteer)."""
    ev = snap.events.loc[snap.events["event_id"] == event_id].iloc[0]
    free = needs.who_is_free(snap.events, snap.staff, ev["start"], ev["end"], code=offers.code_of(ev), plans=plans)
    vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"])
    return [s for s in free["staff_id"] if s not in vols]


def test_a_published_assignment_reaches_the_wall_at_its_next_refresh_and_a_draft_never_does(clock, monkeypatch):
    """A program manager in another session puts someone on a lesson the wall shows with no instructor. Saved as
    a draft it never reaches the wall; published, it does at the next refresh: the name, "Just updated", and
    when Roundup last changed. Each refresh opens Roundup's store once."""
    opened: list[str] = []
    open_store = ui.open_store
    monkeypatch.setattr(ui, "open_store", lambda mode: opened.append(mode) or open_store(mode))
    at = _wall(monkeypatch)
    assert opened == ["sample"]
    db = at.session_state["_rb_store_sample"]
    snap, _, _, plans = ui.load_planned("sample", C.DISPLAY_ROLE, db)
    shown = _board(at)
    found = []
    for r in tv.board_for(snap.events, snap.staff, clock[0], horses=tv.horse_names(snap.resources)).rows:
        free = _staff_free(snap, plans, r.event_id) if r.needs and len(_row(shown, r)) == 1 else []
        found += [(r, free[0])] if free else []
    assert found, "no lesson on the wall with no instructor and someone free to teach it"
    target, who = found[0]
    name = snap.staff.set_index("staff_id").loc[who, "name"]
    shown_as = people.short_name(name)  # the wall names an instructor by first name and initial
    [row] = _row(shown, target)
    assert tv.NEEDS_INSTRUCTOR in row and shown_as not in row
    draft = db.add("assignments", PM, f"Draft: {name} on {target.lesson}", event_id=target.event_id,
                   kind="staff", value=who, status="draft", created_by_role=PM)
    shown = _refresh(at, clock)
    [row] = _row(shown, target)
    assert tv.NEEDS_INSTRUCTOR in row and shown_as not in row and "Just updated" not in row  # a draft never reaches it
    clock[0] += timedelta(minutes=2)
    db.publish(PM, "assignments", [draft], "Published")
    published = rules.fmt_time(clock[0])
    assert f"Last change in Roundup {published}" not in shown
    shown = _refresh(at, clock)
    [row] = _row(shown, target)
    assert shown_as in row and tv.NEEDS_INSTRUCTOR not in row and "Just updated" in row
    assert f"Last change in Roundup {published}" in shown
    assert opened == ["sample"] * 3


def test_an_offered_shift_says_so_on_the_wall_and_leaves_the_band_once_taken(clock, monkeypatch):
    """A program manager offers a shift on the band to someone free then: the wall says "Offered on Home", never
    to whom. Picked up, it leaves the band and "Just filled" says so, never by whom."""
    at = _wall(monkeypatch)
    db = at.session_state["_rb_store_sample"]
    snap, _, _, plans = ui.load_planned("sample", C.DISPLAY_ROLE, db)
    shown = _board(at)
    board = tv.board_for(snap.events, snap.staff, clock[0], horses=tv.horse_names(snap.resources))
    vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"])
    shifts = tv.open_shifts(snap.events, clock[0], skip={r.event_id for r in board.rows},
                            offered=offers.open_event_ids(plans), volunteer_ids=vols)
    by_id = snap.events.set_index("event_id", drop=False)

    def says(s: tv.Shift) -> str:
        return f"{tv_view._when(s.start, clock[0])} {s.what}"

    found = []
    for s in shifts[:C.TV_SHIFTS_SHOWN]:
        ev = by_id.loc[s.event_id].to_dict()
        need = offers.offerable(ev)
        if [says(x) for x in shifts].count(says(s)) != 1 or len(need) != 1 or need[0][1] != 1 \
                or need[0][0] not in ("instructor", "staff"):
            continue  # one of a kind on the band, needing one instructor or one more staff
        pool = offers.who_could_take(snap.events, snap.staff, ev, need[0][0], plans)
        found += [(s, need[0][0], p) for p in pool["staff_id"] if p not in vols][:1]
    assert found, "no shift on the band to offer"
    shift, kind, who = found[0]
    name = snap.staff.set_index("staff_id").loc[who, "name"]
    [item] = [w for w in _items(shown) if says(shift) in w]
    assert tv_view.OFFERED not in item
    db.offer_shift(PM, shift.event_id, kind, [who])
    shown = _refresh(at, clock)
    [item] = [w for w in _items(shown) if says(shift) in w]
    assert tv_view.OFFERED in item and name not in _words(_band(shown))
    offer = db.rows("shift_offers").iloc[-1]
    got = db.take_offer(STAFF, who, int(offer["id"]), what=shift.what, who=name,
                        busy=offer_view.still_free(db, "sample"), needed=offer_view.still_needed_now(db, "sample"))
    assert got == rstore.TAKE_OK
    shown = _refresh(at, clock)
    assert not [w for w in _items(shown) if says(shift) in w]  # it left the band
    assert f"Just filled: {shift.what}, {tv_view._when(shift.start, clock[0])}" in _words(_band(shown))
    assert name not in _words(_band(shown))


def test_a_published_move_marks_the_lesson_at_its_new_time(clock, monkeypatch):
    """A program manager moves a lesson the wall shows an hour later (an assignment of kind "move", replacing its
    old time). Saved as a draft it never reaches the wall; published, the wall shows the lesson at its new time at
    the next refresh, marked "Just updated" (the wall compares each lesson's time too), never who moved it."""
    from dataclasses import replace

    import pandas as pd

    from roundup import planning, twins
    at = _wall(monkeypatch)
    db = at.session_state["_rb_store_sample"]
    snap, _, _, _ = ui.load_planned("sample", C.DISPLAY_ROLE, db)
    shown = _board(at)
    hour = pd.Timedelta(hours=1)
    paired = {i for kept, hidden in twins.pairs(snap.events).items() for i in (kept, *hidden)}
    board = tv.board_for(snap.events, snap.staff, clock[0], horses=tv.horse_names(snap.resources))
    found = [r for r in board.rows if r.state == "later" and r.event_id not in paired
             and (r.end + hour).date() == r.start.date() and len(_row(shown, r)) == 1
             and not _row(shown, replace(r, start=r.start + hour))]
    assert found, "no lesson on the wall to move"
    target = found[0]
    ev = snap.events.loc[snap.events["event_id"] == target.event_id].iloc[0]
    move = db.add("assignments", PM, f"Move {target.lesson}", event_id=target.event_id, kind=planning.MOVE,
                  value=planning.span_text(ev["start"] + hour, ev["end"] + hour),
                  replaces=planning.span_text(ev["start"], ev["end"]), status="draft", created_by_role=PM)
    shown = _refresh(at, clock)
    [row] = _row(shown, target)
    assert "Just updated" not in row  # a draft never reaches the wall
    db.publish(PM, "assignments", [move], "Published")
    shown = _refresh(at, clock)
    assert not _row(shown, target)
    [row] = _row(shown, replace(target, start=target.start + hour))
    assert "Just updated" in row
    assert not [role for role in C.VIEW_ROLES if role in row]  # never who moved it


def test_a_tv_whose_address_names_no_program_roundup_knows_says_it_shows_every_program(clock, monkeypatch):
    """?board=tv&programs= with no program Roundup knows shows every program, and says so in small type under the
    title, so nobody takes the board for the programs they asked for."""
    shown = html.unescape(_board(_wall_at(monkeypatch, {"board": "tv", "programs": "nonsense"})))
    assert tv_view.SCOPE_NOTE in shown and "Every program" in shown
    shown = html.unescape(_board(_wall_at(monkeypatch, {"board": "tv", "programs": "equestrian,nonsense"})))
    assert tv_view.SCOPE_NOTE not in shown and "Every program" not in shown
    assert tv_view.SCOPE_NOTE not in html.unescape(_board(_wall(monkeypatch)))


def _wall_at(monkeypatch, query: dict):
    at = run_page(monkeypatch, "home", query=query)
    assert errors(at) == []
    return at


def test_a_refresh_that_fails_keeps_the_last_board_and_logs_only_the_kind_of_error(clock, monkeypatch, caplog):
    """The wall stays up: a refresh that fails draws the last board again (its clock's script then says "Not
    refreshed since …" once three are missed), with no error on the wall, and the log says only what kind of
    error it was, never its message (which may quote the schedule)."""
    at = _wall(monkeypatch)
    before = _board(at)

    def broken(*args, **kwargs):
        raise RuntimeError("Pat Example's lesson at 9:00 AM")

    monkeypatch.setattr(sys.modules["roundup.views.tv"], "wall", broken)
    caplog.set_level(logging.WARNING, logger="roundup.views.tv")
    assert _refresh(at, clock) == before and not at.exception
    assert "RuntimeError" in caplog.text and "Pat Example" not in caplog.text
    # With no board drawn yet there is nothing to keep up: the error shows, as on any page.
    assert run_page(monkeypatch, "home", query={"board": "tv"}).exception


def test_the_tv_says_when_changes_made_elsewhere_cant_reach_it(clock, monkeypatch):
    """Where each visitor has their own sample (C.DEMO_STORE "private"), a TV is a browser of its own: the board
    says changes made elsewhere don't reach it. Not in the Display role ("View as" in the browser where the
    changes are made), and not where every visitor shares one sample."""
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    assert NOTE in html.unescape(_board(_wall(monkeypatch)))
    shown = _board(_wall(monkeypatch, C.DISPLAY_ROLE))
    assert 'id="rb-tv"' in shown and NOTE not in html.unescape(shown)
    monkeypatch.setattr(C, "DEMO_STORE", "shared")
    assert NOTE not in html.unescape(_board(_wall(monkeypatch)))
