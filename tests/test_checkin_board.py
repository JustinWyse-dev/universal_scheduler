"""Front-desk check-in on the ski Day board (roundup/views/checkin_view.py, drawn by programs.ski_day_board).

Invented data only: the committed sample on its own dates (tests/conftest.py turns the moving sample off) with
data/raw/ pointed at an empty folder and Utah's clock pinned to Sat Dec 12, 2026, 9:15 AM. Check-ins go to a
FakeStore (the store's check-in half, check_in and check_ins_on, over the sample's own store), so these tests pass
against the stand-in roundup/checkin.py and against w14-checkin-core's module and store alike.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import checkin
from roundup import config as C
from roundup import data, ui
from roundup import store as rstore
from roundup.views import checkin_view as cv

from .test_pages import errors, run_page

NOW = datetime(2026, 12, 12, 9, 15)  # a Saturday on the sample's ski sheet, 15 minutes after the first lessons
DAY = NOW.date()
COLS = ["id", "day", "program", "lesson_key", "kind", "slot", "state", "at", "by_role", "by_admin", "created_at"]
PM = "Program manager"


class FakeStore:
    """The store's check-in half over any store (or none): check_in answers "same" when the newest state already
    says it, as w14-checkin-core's Store.check_in does."""

    def __init__(self, inner=None):
        self._inner = inner
        self.kept: list[dict] = []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._inner, name)

    def check_ins_on(self, day, program):
        return pd.DataFrame([r for r in self.kept if r["day"] == str(day) and r["program"] == program], columns=COLS)

    def check_in(self, role, *, day, program, kind, lesson_key, slot, state, mine=(), own_department=""):
        # The store's own rights check (Store.check_in): checkin.write leaves it to the store.
        if not rstore.can(role, "check_in") or not checkin.may_check_in(role, program, mine=mine,
                                                                        own_department=own_department):
            raise rstore.NotAllowed(checkin.NOT_ALLOWED)
        now = checkin.marks(self.check_ins_on(day, program))
        key = (kind, lesson_key if kind == checkin.PARTICIPANT else "", str(slot))
        if (key in now) == (state == checkin.IN):
            return "same"
        at = pd.Timestamp(data.mountain_now())
        self.kept.append({"id": len(self.kept) + 1, "day": str(day), "program": program, "lesson_key": key[1],
                          "kind": kind, "slot": str(slot), "state": state, "at": at, "by_role": role, "by_admin": 0,
                          "created_at": at})
        return "done"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


@pytest.fixture
def fake(monkeypatch) -> FakeStore:
    """Every page opens the sample's store through a FakeStore that keeps check-ins."""
    store = FakeStore()
    real = ui.open_store

    def opened(mode):
        store._inner = real(mode)
        return store

    monkeypatch.setattr(ui, "open_store", opened)
    return store


def _plain(text: str) -> str:
    text = re.sub(r"<style.*?</style>|<script.*?</script>"
                  r"|<span class=\"rb-ms[^\"]*\" aria-hidden=\"true\">[^<]*</span>",
                  " ", text, flags=re.S)  # icons are hidden from screen readers: the words say it
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\u00a0", " ").split())


# ---------------------------------------------------------------------------------------------------------------
# A desk built by hand: the chips' words
# ---------------------------------------------------------------------------------------------------------------
LK = "ci:0123456789abcdef"


def _desk(marks=None, *, live=True, now=NOW, initials="N.H.", lesson_type="Ski", **kw) -> cv.Desk:
    lessons = {"les-1": {"start": pd.Timestamp(2026, 12, 12, 9, 0), "initials": initials,
                         "lesson_type": lesson_type}}
    return cv.Desk(ctx=None, day=DAY, live=live, now=pd.Timestamp(now) if now else None, keys={"les-1": LK},
                   lessons=lessons, marks=marks or {}, key=kw.pop("key", ""), page="programs",
                   names={"pat-example": "Pat Example"}, **kw)


def test_a_participant_chip_before_its_lesson_starts():
    chip = _desk(now=datetime(2026, 12, 12, 8, 50)).participant_chips("les-1")
    assert chip.count("<button") == 1 and "type='button'" in chip and "class='rb-ci'" in chip
    assert "aria-label='Check in N.H., 9:00 AM Ski lesson'" in chip
    assert "data-rb-here" not in chip and "aria-pressed" not in chip
    face = re.search(r"<span class='rb-ci-face'>(.*?)</span></span>", chip).group(1)
    assert _plain(face) == "N.H. Check in"
    assert checkin.parse_payload(html.unescape(re.search(r"data-rb-checkin='([^']*)'", chip).group(1))) == {
        "kind": checkin.PARTICIPANT, "lesson_key": LK, "slot": "1", "to": checkin.IN}
    assert "id='rb-ci-day-p-0123456789abcdef-1'" in chip


def test_after_a_lesson_ends_its_chip_says_lesson_over_and_stops_counting():
    """A lesson long over read "Check in · 10 hr 18 min past start" (cp3a #53): once it has ended, "Lesson over" in
    the same grey; the tap still works."""
    desk = _desk(now=datetime(2026, 12, 12, 18, 48))
    desk.lessons["les-1"]["end"] = pd.Timestamp(2026, 12, 12, 11, 30)
    chip = desk.participant_chips("les-1")
    face = _plain(chip.split("rb-ci-ghost")[0])
    assert "Check in · Lesson over" in face and "past start" not in face and "<button" in chip
    assert cv.late_words(pd.Timestamp(2026, 12, 12, 9), datetime(2026, 12, 12, 11, 0),
                         pd.Timestamp(2026, 12, 12, 11, 30)).replace("\u00a0", " ") == "2 hr past start"


def test_after_the_start_it_counts_the_minutes_in_grey_never_red_or_orange():
    chip = _desk().participant_chips("les-1")
    assert "Check in · 15 min past start" in _plain(chip.split("rb-ci-ghost")[0])
    assert "<span class='rb-ci-late'>" in chip and ">schedule<" in chip  # icons.icon("time")
    assert "rb-st-" not in chip and "alert" not in chip
    assert "1 hr 5 min past start" == cv.late_words(pd.Timestamp(2026, 12, 12, 9), NOW + timedelta(minutes=50)
                                                    ).replace("\u00a0", " ")
    assert cv.late_words(pd.Timestamp(2026, 12, 12, 9), datetime(2026, 12, 12, 9, 0, 40)) == ""
    css = cv.css()
    assert "rb-ci-late" in css and "var(--rb-muted)" in css
    assert "#C75B12" not in css.upper() and "orange" not in css.lower() and "--rb-accent" not in css


def test_a_participant_here_says_since_when_and_a_tap_takes_it_back():
    at = pd.Timestamp(2026, 12, 12, 9, 2)
    chip = _desk({(checkin.PARTICIPANT, LK, "1"): at}).participant_chips("les-1")
    assert "data-rb-here='1'" in chip and "aria-pressed" not in chip
    assert "aria-label='N.H. is here since 9:02 AM. Tap to take the check-in back'" in chip
    assert "N.H. ✓ Here 9:02 AM" == _plain(re.search(r"<span class='rb-ci-face'>(.*?)</span></span>", chip).group(1))
    assert "Here 9:02\u00a0AM" in chip  # never split inside the time
    payload = checkin.parse_payload(html.unescape(re.search(r"data-rb-checkin='([^']*)'", chip).group(1)))
    assert payload["to"] == checkin.OUT


def test_a_chip_keeps_its_height_by_reserving_the_other_state():
    """The state it would turn into sits under it, hidden, so a tap never changes the chip's size."""
    before = _desk().participant_chips("les-1")
    assert "rb-ci-ghost" in before and "aria-hidden='true'" in before
    assert "Here 12:59" in _plain(before.split("rb-ci-ghost")[1])
    after = _desk({(checkin.PARTICIPANT, LK, "1"): pd.Timestamp(NOW)}).participant_chips("les-1")
    assert "Check in · 15 min past start" in _plain(after.split("rb-ci-ghost")[1])
    assert ".rb-ci-ghost { visibility:hidden; }" in cv.css()


def test_two_participants_get_a_chip_each_with_its_own_place():
    chips = _desk(initials="A.B. & C.D.").participant_chips("les-1")
    assert chips.count("<button") == 2
    assert "id='rb-ci-day-p-0123456789abcdef-1'" in chips and "id='rb-ci-day-p-0123456789abcdef-2'" in chips
    assert "Check in A.B., 9:00 AM Ski lesson" in chips and "Check in C.D., 9:00 AM Ski lesson" in chips


def test_another_day_has_no_buttons_and_shows_only_who_was_marked():
    kept = _desk({(checkin.PARTICIPANT, LK, "1"): pd.Timestamp(NOW)}, live=False, now=None)
    chip = kept.participant_chips("les-1")
    assert "<button" not in chip and "data-rb-checkin" not in chip and "<span class='rb-ci rb-ci-kept'" in chip
    assert _plain(chip) == "N.H. ✓ Here 9:15 AM"
    assert _desk(live=False, now=None).participant_chips("les-1") == ""
    assert kept.drawn == {}


def test_an_instructor_chip_under_their_name():
    desk = _desk()
    desk.first["pat-example"] = pd.Timestamp(2026, 12, 12, 9, 5)
    chip = desk.instructor_chip("pat-example")
    assert "aria-label='Check in Pat Example'" in chip and "id='rb-ci-day-i-pat-example'" in chip
    assert "Check in · 10 min past start" in _plain(chip.split("rb-ci-ghost")[0])
    desk.marks[(checkin.INSTRUCTOR, "", "pat-example")] = pd.Timestamp(2026, 12, 12, 8, 12)
    here = desk.instructor_chip("pat-example")
    assert "aria-label='Pat Example is here since 8:12 AM. Tap to take the check-in back'" in here
    # Never a volunteer, never someone off all day.
    desk.vols, desk.whole_off = {"vol-1"}, {"off-1"}
    assert desk.instructor_chip("vol-1") == "" and desk.instructor_chip("off-1") == ""


# ---------------------------------------------------------------------------------------------------------------
# Counts, one set of chips per lesson, the filter
# ---------------------------------------------------------------------------------------------------------------
def test_the_bar_counts_instructors_expected_and_participants_on_the_sheet():
    desk = _desk(initials="A.B. & C.D.")
    desk.expected = {"pat-example", "sam-example"}
    assert cv.counts_words(desk) == "Instructors here 0 of 2 · Participants here 0 of 2"
    desk.marks = {(checkin.INSTRUCTOR, "", "pat-example"): pd.Timestamp(NOW),
                  (checkin.INSTRUCTOR, "", "flex-1"): pd.Timestamp(NOW),  # checked in, not expected: counted too
                  (checkin.PARTICIPANT, LK, "2"): pd.Timestamp(NOW)}
    assert desk.counts() == (2, 3, 1, 2)
    assert cv.counts_words(desk) == "Instructors here 2 of 3 · Participants here 1 of 2"
    desk.marks.update({(checkin.INSTRUCTOR, "", "sam-example"): pd.Timestamp(NOW),
                       (checkin.PARTICIPANT, LK, "1"): pd.Timestamp(NOW)})
    assert cv.counts_words(desk) == cv.ALL_HERE == "✓ Everyone is here"


def test_the_counts_come_from_the_store():
    store = FakeStore()
    store.check_in("Leadership", day=DAY, program=checkin.PROGRAM_SKI, kind=checkin.INSTRUCTOR, lesson_key="",
                   slot="pat-example", state=checkin.IN)
    store.check_in("Leadership", day=DAY, program=checkin.PROGRAM_SKI, kind=checkin.PARTICIPANT, lesson_key=LK,
                   slot="1", state=checkin.IN)
    store.check_in("Leadership", day=DAY, program=checkin.PROGRAM_SKI, kind=checkin.PARTICIPANT, lesson_key=LK,
                   slot="1", state=checkin.OUT)  # taken back
    desk = _desk(checkin.read(store, DAY))
    desk.expected = {"pat-example"}
    assert desk.counts() == (1, 1, 0, 1)


def test_each_lesson_has_one_set_of_chips_on_its_first_copy():
    desk = _desk()
    cell = "<button class='rb-cell'>Ski lesson · N.H.</button>" + desk.marker("les-1")
    rows = desk.fill([("✕ No instructor", ["", ""]), ("Flex", None),
                      ("Pat Example", [cell, ""], "", ""), ("Sam Example", ["", cell], "", "")])
    first, second = rows[2][1][0], rows[3][1][1]
    assert first.count("data-rb-checkin") == 1 and "<!--" not in first
    assert "data-rb-checkin" not in second and "Participants here 0 of 1" in second
    assert rows[1] == ("Flex", None)
    ids = re.findall(r"id='([^']+)'", "".join(c for r in rows if r[1] for c in r[1]))
    assert len(ids) == len(set(ids)) == 1


def test_only_who_isnt_here_yet_folds_a_done_lesson_and_drops_a_done_row_but_never_under_the_finger():
    here = {(checkin.PARTICIPANT, LK, "1"): pd.Timestamp(NOW),
            (checkin.INSTRUCTOR, "", "pat-example"): pd.Timestamp(NOW)}
    desk = _desk(here, not_here_only=True)
    desk.row_ids = {"pat-example": ["les-1"]}
    assert desk.lesson_done("les-1") and desk.row_done("pat-example")
    assert desk.folds("les-1") and desk.hides_row("pat-example")
    assert desk.shown == set()
    # A tap just finished them: they stay where they were until the next timed run.
    held = _desk(here, not_here_only=True, held={("lesson", "les-1"), ("row", "pat-example")})
    held.row_ids = {"pat-example": ["les-1"]}
    assert not held.folds("les-1") and not held.hides_row("pat-example")
    assert held.shown == {("lesson", "les-1"), ("row", "pat-example")}
    # With the filter off, nothing is left out.
    off = _desk(here)
    off.row_ids = {"pat-example": ["les-1"]}
    assert not off.folds("les-1") and not off.hides_row("pat-example")


def test_the_desk_expects_who_teaches_or_works_that_day_but_not_who_is_off_or_only_on_call():
    lessons = pd.DataFrame([
        {"event_id": "les-1", "staff": ["pat-example", "vol-1"], "status": "confirmed",
         "start": pd.Timestamp(2026, 12, 12, 9)},
        {"event_id": "les-2", "staff": ["gone-1"], "status": "cancelled", "start": pd.Timestamp(2026, 12, 12, 9)}])
    shifts = pd.DataFrame([{"event_id": "sh-1", "staff": ["sam-example", "off-1"],
                            "start": pd.Timestamp(2026, 12, 12, 8, 30)}])
    desk = _desk()
    desk.rows_from(lessons, shifts, {"off-1": {"AM", "PM"}, "half-1": {"AM"}}, {"vol-1"})
    assert desk.expected == {"pat-example", "sam-example"}
    assert desk.row_ids == {"pat-example": ["les-1"]}
    assert desk.first["pat-example"] == pd.Timestamp(2026, 12, 12, 9)
    assert desk.first["sam-example"] == pd.Timestamp(2026, 12, 12, 8, 30)
    assert desk.whole_off == {"off-1"}


def test_on_the_sample_the_desk_expects_the_days_teachers_and_shifts_never_flex_on_call_off_or_volunteers(
        sample_snapshot):
    """Sat Dec 12 on the sample's ski sheet: seven on shift (six teach too), Rowan teaches, two are off all day, two
    are on call (flex) and three volunteers help on lessons."""
    ctx = SimpleNamespace(snap=sample_snapshot, store=None, view=ui.View(), default_day=DAY)
    work, shifts, off, vols = cv.board_frames(ctx, DAY)
    desk = _desk()
    desk.rows_from(work, shifts, off, vols)
    assert desk.expected == {"alpine-powder", "banks-corduroy", "edge-traverse", "fern-cornice", "glen-glissade",
                             "haven-telemark", "isle-sitzmark", "rowan"}
    assert desk.whole_off == {"dune-gondola", "carver-mogul"}
    assert not desk.expected & vols and {"onyx-rime", "pike-graupel"} <= vols


# ---------------------------------------------------------------------------------------------------------------
# A tap and Undo (the callbacks)
# ---------------------------------------------------------------------------------------------------------------
def _ctx(role="Leadership", programs=(), staff_id="", store=None):
    staff = pd.DataFrame([{"staff_id": "ski-1", "name": "Ski One", "department": checkin.PROGRAM_SKI,
                           "role": "instructor"},
                          {"staff_id": "rec-1", "name": "Rec One", "department": "Recreation", "role": "instructor"}])
    view = ui.View(role=role, departments=list(programs), staff_id=staff_id)
    snap = SimpleNamespace(mode="sample", staff=staff, ski_rows=pd.DataFrame(), events=pd.DataFrame())
    return SimpleNamespace(view=view, snap=snap, store=FakeStore() if store is None else store, default_day=DAY)


def _drawn(state, key=("participant", LK, "1"), who="N.H."):
    state[cv._sk(cv.board_id("programs", ""), "drawn")] = {key: who}


def _line(state):
    return state[cv._sk(cv.board_id("programs", ""), "line")]


def test_a_tap_saves_through_the_store_and_says_what_it_did_with_undo():
    ctx, state = _ctx(), {}
    raw = checkin.payload(checkin.PARTICIPANT, LK, "1", checkin.IN)
    _drawn(state)
    assert cv.tap(ctx, DAY, "programs", "", raw, state) == "done"
    assert len(ctx.store.kept) == 1 and ctx.store.kept[0]["state"] == checkin.IN
    assert _line(state)["text"] == "N.H. checked in, 9:15 AM." and _line(state)["undo"]["to"] == checkin.IN
    assert state[cv._sk("programs-day", "tapped")] is True
    # Undo takes it back.
    cv.undo(ctx, DAY, "programs", "", state)
    assert checkin.read(ctx.store, DAY) == {} and _line(state)["text"] == "Took back N.H.'s check-in."
    assert _line(state)["undo"] is None


def test_a_second_tap_from_another_desk_keeps_the_first_time_and_offers_no_undo():
    ctx, state = _ctx(), {}
    raw = checkin.payload(checkin.PARTICIPANT, LK, "1", checkin.IN)
    _drawn(state)
    cv.tap(ctx, DAY, "programs", "", raw, state)
    assert cv.tap(ctx, DAY, "programs", "", raw, state) == "same"
    assert len(ctx.store.kept) == 1
    assert _line(state) == {"day": DAY.isoformat(), "text": "N.H. was already checked in, 9:15 AM.", "undo": None}
    out = checkin.payload(checkin.PARTICIPANT, LK, "1", checkin.OUT)
    cv.tap(ctx, DAY, "programs", "", out, state)
    assert cv.tap(ctx, DAY, "programs", "", out, state) == "same"
    assert _line(state)["text"] == "N.H.'s check-in was already taken back." and _line(state)["undo"] is None


def test_two_quick_taps_are_both_saved_once_each():
    """The click component sends every tap of the last few seconds, each with its own id, so a second tap sent before
    the board's run starts never leaves only the last; a tap sent again in a later list is saved once."""
    ctx, state = _ctx(), {}
    state[cv._sk("programs-day", "drawn")] = {("participant", LK, "1"): "N.H.",
                                               ("instructor", "", "pat-example"): "Pat Example"}
    a = {"id": "t-1", "p": checkin.payload(checkin.PARTICIPANT, LK, "1", checkin.IN)}
    b = {"id": "t-2", "p": checkin.payload(checkin.INSTRUCTOR, "", "pat-example", checkin.IN)}
    assert cv.taps(ctx, DAY, "programs", "", json.dumps([a, b]), state) == ["done", "done"]
    assert len(checkin.read(ctx.store, DAY)) == 2 and len(ctx.store.kept) == 2
    assert _line(state)["text"] == "Pat Example checked in, 9:15 AM."
    # Sent again with a third: only the third is new.
    c = {"id": "t-3", "p": checkin.payload(checkin.PARTICIPANT, LK, "1", checkin.OUT)}
    assert cv.taps(ctx, DAY, "programs", "", json.dumps([a, b, c]), state) == ["done"]
    assert len(ctx.store.kept) == 3 and len(checkin.read(ctx.store, DAY)) == 1
    assert cv.taps(ctx, DAY, "programs", "", "not a list", state) == []


def test_a_tap_on_a_chip_this_board_never_drew_is_refused():
    ctx, state = _ctx(), {}
    _drawn(state)
    other = checkin.payload(checkin.PARTICIPANT, "ci:ffffffffffffffff", "1", checkin.IN)
    assert cv.tap(ctx, DAY, "programs", "", other, state) == ""
    assert cv.tap(ctx, DAY, "programs", "", "not json", state) == ""
    assert cv.tap(ctx, DAY, "home", "home", checkin.payload(checkin.PARTICIPANT, LK, "1", checkin.IN), state) == ""
    assert ctx.store.kept == [] and cv._sk("programs-day", "line") not in state


def test_a_tap_for_a_day_that_isnt_today_any_more_is_refused():
    ctx, state = _ctx(), {}
    _drawn(state)
    raw = checkin.payload(checkin.PARTICIPANT, LK, "1", checkin.IN)
    assert cv.tap(ctx, DAY - timedelta(days=1), "programs", "", raw, state) == "refused"
    assert ctx.store.kept == [] and _line(state)["text"] == cv.TODAY_ONLY == "Check-in is for today only."


def test_a_role_that_may_not_check_in_is_refused_by_the_write_too():
    ctx, state = _ctx(role="Lodge & operations"), {}
    _drawn(state)
    assert cv.tap(ctx, DAY, "programs", "", checkin.payload(checkin.PARTICIPANT, LK, "1", checkin.IN), state) \
        == "refused"
    assert ctx.store.kept == [] and _line(state)["text"] == checkin.NOT_ALLOWED


def test_who_may_check_in():
    assert cv.allowed(_ctx("Leadership"))
    assert cv.allowed(_ctx(PM)) and cv.allowed(_ctx(PM, [checkin.PROGRAM_SKI, "Recreation"]))
    assert not cv.allowed(_ctx(PM, ["Recreation"]))
    assert cv.allowed(_ctx("Staff member", staff_id="ski-1"))
    assert not cv.allowed(_ctx("Staff member", staff_id="rec-1"))
    for role in ("Volunteer", "Volunteer team", "Lodge & operations", "Group reservations", C.DISPLAY_ROLE):
        assert not cv.allowed(_ctx(role, staff_id="ski-1"))
    no_store = _ctx()
    no_store.store = None
    assert not cv.allowed(no_store)


def test_no_timer_while_another_tab_is_open():
    assert cv._TIMED.get() is True
    with cv.no_timer(True):
        assert cv._TIMED.get() is False
    with cv.no_timer(False):
        assert cv._TIMED.get() is True
    assert cv._TIMED.get() is True


# ---------------------------------------------------------------------------------------------------------------
# The pages
# ---------------------------------------------------------------------------------------------------------------
def _open(monkeypatch, role, query=None, **state):
    from streamlit.testing.v1 import AppTest

    from .test_pages import RUNNER
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", (query or {}).pop("_page", "programs"))
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    for k, v in (query or {}).items():
        at.query_params[k] = v
    if "day" in (query or {}):
        from roundup import ui
        at.session_state[ui.RUNS_KEY] = 1  # a link inside a session: a day gone by opens (tests/test_today.py)
    at.run()
    assert errors(at) == []
    return at


def _ski_day(day: date = DAY, **extra) -> dict:
    return {"cal": "ski", "tab": "day", "day": day.isoformat(), **extra}


def _page(at) -> str:
    return " ".join(m.value for m in at.markdown)


def _texts(at) -> str:
    return _plain(" ".join([m.value for m in at.markdown] + [c.value for c in at.caption]
                           + [b.label for b in at.button] + [t.label for t in at.toggle]))


def test_a_ski_program_manager_checks_people_in_on_the_day_tab(monkeypatch, fake):
    at = _open(monkeypatch, PM, _ski_day(programs="ski"))
    page = _page(at)
    assert "data-rb-checkin" in page and "Instructors here 0 of" in page
    assert at.toggle(key="ski_ci_nothere").label == cv.NOT_HERE
    text = _texts(at)
    assert cv.HINT in text and "Updated 9:15 AM." in text
    assert "**Check in** (today only)" in text  # How to read this board
    # Never a discipline, equipment or support word on the board; participants by initials only.
    low = _plain(page).lower()
    assert "bi-ski" not in low and "mono" not in low and "outrigger" not in low
    # One set of chips per lesson, and every chip id once on the page.
    ids = re.findall(r"id='(rb-ci-[^']+)'", page)
    assert ids and len(ids) == len(set(ids))
    assert "role='status'" not in page and 'role="status"' not in page


@pytest.mark.parametrize("role, query, state", [
    (PM, {"programs": "rec"}, {}),
    ("Staff member", {}, {"view_person": "dakota-alder"}),
    ("Lodge & operations", {}, {}),
    ("Group reservations", {}, {}),
    ("Volunteer team", {}, {}),
    ("Volunteer", {}, {"view_volunteer": "onyx-rime"}),
], ids=["recreation-manager", "recreation-staff", "lodge", "groups", "volunteer-team", "volunteer"])
def test_everyone_else_sees_the_board_as_before(monkeypatch, fake, role, query, state):
    at = _open(monkeypatch, role, _ski_day(**query), **state)
    page = _page(at)
    assert "data-rb-checkin" not in page and "Instructors here" not in page and "rb-ci" not in page
    assert "Check in" not in _texts(at)
    assert not [t for t in at.toggle if t.label == cv.NOT_HERE]


def test_a_program_manager_with_another_program_first_may_not_check_in(monkeypatch, fake):
    """A sample program manager with no programs in the address gets My programs' first (Recreation)."""
    at = _open(monkeypatch, PM, _ski_day())
    assert checkin.PROGRAM_SKI not in at.session_state[ui.MY_PROGRAMS_KEY]
    assert "data-rb-checkin" not in _page(at)


def test_a_ski_staff_member_checks_people_in(monkeypatch, fake):
    at = _open(monkeypatch, "Staff member", _ski_day(), view_person="fern-cornice")
    page = _page(at)
    assert "data-rb-checkin" in page and "Instructors here 0 of" in page


def test_another_day_has_no_check_in(monkeypatch, fake):
    at = _open(monkeypatch, "Leadership", _ski_day(DAY + timedelta(days=1)))
    page = _page(at)
    assert "data-rb-checkin" not in page and "Instructors here" not in page and "rb-ci" not in page


def test_a_check_in_shows_on_the_board_and_yesterday_keeps_it_without_buttons(monkeypatch, fake, sample_snapshot):
    events = sample_snapshot.events
    lesson = events[(events["source"] == "ski_schedule") & (events["start"].dt.date == DAY)
                    & (events["title"] == "Ski lesson · K.A.")].iloc[0]
    lk = checkin.lesson_keys(sample_snapshot.ski_rows)[lesson["event_id"]]
    fake.check_in("Leadership", day=DAY, program=checkin.PROGRAM_SKI, kind=checkin.PARTICIPANT, lesson_key=lk,
                  slot="1", state=checkin.IN)
    fake.check_in("Leadership", day=DAY, program=checkin.PROGRAM_SKI, kind=checkin.INSTRUCTOR, lesson_key="",
                  slot="isle-sitzmark", state=checkin.IN)
    at = _open(monkeypatch, "Leadership", _ski_day())
    page = _page(at)
    assert "K.A. ✓ Here 9:15 AM" in _plain(page)
    assert "Instructors here 1 of" in page and "Participants here 1 of" in page
    # The next day, the day before shows what was kept, with no buttons, bar or timer.
    monkeypatch.setattr(data, "mountain_now", lambda: NOW + timedelta(days=1))
    at = _open(monkeypatch, "Leadership", _ski_day())
    page = _page(at)
    assert "data-rb-checkin" not in page and "<span class='rb-ci rb-ci-kept'" in page
    assert "Checked in that day: 1 instructor, 1 participant." in _texts(at)
    assert not [t for t in at.toggle if t.label == cv.NOT_HERE]


def test_a_check_in_in_roundups_own_store_shows_on_the_board(monkeypatch, sample_snapshot):
    """No FakeStore: Store.check_in and Store.check_ins_on themselves, as the board reads them, and the tap moves
    no Store.version() (nothing cached reads check-ins)."""
    db = rstore.Store.open("sample")
    monkeypatch.setattr(ui, "open_store", lambda mode: db)
    events = sample_snapshot.events
    lesson = events[(events["source"] == "ski_schedule") & (events["start"].dt.date == DAY)
                    & (events["title"] == "Ski lesson · K.A.")].iloc[0]
    lk = checkin.lesson_keys(sample_snapshot.ski_rows)[lesson["event_id"]]
    version = db.version()
    assert checkin.write(db, "Leadership", day=DAY, kind=checkin.PARTICIPANT, lesson_key=lk, slot="1",
                         to=checkin.IN) == rstore.CHECK_IN_DONE
    with pytest.raises(rstore.NotAllowed):
        checkin.write(db, "Lodge & operations", day=DAY, kind=checkin.PARTICIPANT, lesson_key=lk, slot="2",
                      to=checkin.IN)
    at = _open(monkeypatch, "Leadership", _ski_day())
    assert "K.A. ✓ Here 9:15 AM" in _plain(_page(at)) and "Participants here 1 of" in _page(at)
    assert db.version() == version


def test_the_ski_tv_board_never_shows_check_in(monkeypatch, fake, sample_snapshot):
    lk = next(iter(checkin.lesson_keys(sample_snapshot.ski_rows).values()))
    fake.check_in("Leadership", day=DAY, program=checkin.PROGRAM_SKI, kind=checkin.PARTICIPANT, lesson_key=lk,
                  slot="1", state=checkin.IN)
    fake.check_in("Leadership", day=DAY, program=checkin.PROGRAM_SKI, kind=checkin.INSTRUCTOR, lesson_key="",
                  slot="isle-sitzmark", state=checkin.IN)
    for board in ("ski-tv", "tv"):
        at = run_page(monkeypatch, "home", query={"board": board})
        assert errors(at) == []
        wall = _plain(" ".join(e.proto.body for e in at.get("html")) + " ".join(m.value for m in at.markdown))
        assert "Check in" not in wall and "✓ Here" not in wall and "Here 9" not in wall
        assert "data-rb-checkin" not in " ".join(e.proto.body for e in at.get("html"))
