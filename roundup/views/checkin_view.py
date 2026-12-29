"""Front-desk check-in on the ski Day board (Wave 14; owner, Dec 23, 2026).

There is one ski day view: programs.ski_day_board draws the Ski & Snowboard Day tab on Program schedules, the ski
program manager's Home picture and a ski staff member's Front desk on Home. Wherever it is drawn for someone who may
check people in (`allowed`: Leadership, a program manager with Ski & Snowboard in My programs or none picked, a staff
member whose staff-list department is Ski & Snowboard; checkin.may_check_in), it has check-in; for everyone else, and
whenever Roundup has no store, it is drawn exactly as before (`board` calls `draw(None)` and nothing else). Never on
the TV boards (roundup/tv.py and views/tv.py don't call this).

Today, on Utah's clock (ui.today), `board` draws inside a Streamlit fragment that reads the other desks' taps again
every checkin.REFRESH_SECONDS while the Day tab is open (`no_timer` turns the timer off while another tab is). Each
run reads the store as it is now (ui.fresh), then the day's marks (checkin.read), and draws:

- the bar: "Instructors here 6 of 9 · Participants here 11 of 14" ("✓ Everyone is here" once both are whole), the
  "Only who isn't here yet" toggle, one line that always holds its place (the hint before any tap, then what the
  last tap did, with Undo after a tap that changed something), and "Updated 9:42 AM";
- the board (`draw(desk)`): a "Check in" chip under each instructor's name and one per participant (initials only)
  under each lesson, on the lesson's first copy on the board (`Desk.fill`; a later copy says "Participants here 1
  of 2"). A chip says "Check in", "Check in · 12 min past start" after the start (grey, never red or orange) or
  "✓ Here 9:02 AM". Each carries data-rb-checkin, the opposite of what it shows (checkin.payload), so a double tap
  or two desks marking one person send the same intent twice and the store answers "same";
- the click component (`_component`): one document-level listener that sends the last few taps, each with its own
  id, to its board's callback (`taps`, which saves each once, through `tap`), dims the chip (aria-busy) until the
  board redraws or three seconds pass, and puts focus back on a focused chip after each redraw. A tap is one run
  of the fragment: the callback saves it, no st.rerun.

"Only who isn't here yet" leaves out an instructor whose row is done (they are here and so is everyone on their
lessons) and folds a lesson where everyone is here to "✓ All here · N.H."; nothing moves under the finger: what a
tap finishes stays until the next timed run or another control's change (`held`).

Another day: no bar, no toggle, no chips and no timer; a day with kept marks (yesterday) shows each as a plain
"✓ Here 9:02 AM" and counts them in one line; any other day is the board as before.

On Home (`board(home=True)`, the ski program manager's picture, design 3.5) the line rides the bar's own row and
says "Updated 9:42 AM" before any tap, in place of the hint, so it still holds its place and nothing moves under the
finger after a tap; there is no paragraph about the sample, and the board starts right under the bar.

Stored only in Roundup's store, through checkin.read and checkin.write: day, program, a lesson key, kind, slot (a
staff id or a participant's place), in or out, time and role. Never a name, initials, a note or a reason; never a
discipline, equipment or support word, a volunteer or a HandsOn Connect number on screen.
"""
from __future__ import annotations

import contextlib
import contextvars
import html
import json
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass, field
from datetime import date

import pandas as pd
import streamlit as st

from .. import access, calendars, checkin, data, icons, rules, todo, ui
from .. import config as C
from ..store import NotAllowed

PROGRAM = checkin.PROGRAM_SKI
HINT = "Tap a name to check them in. Tap it again to take it back."
TODAY_ONLY = "Check-in is for today only."
NOT_HERE = "Only who isn't here yet"
ALL_HERE = "✓ Everyone is here"

# While False (no_timer), today's board is drawn without the timed refresh: Program schedules' Day tab when another
# tab is open. A context variable: this session's script thread only.
_TIMED = contextvars.ContextVar("rb_checkin_timed", default=True)


@contextlib.contextmanager
def no_timer(on: bool = True):
    """Draw boards inside this block without the timed refresh (when `on`)."""
    token = _TIMED.set(not on)
    try:
        yield
    finally:
        _TIMED.reset(token)


def allowed(ctx) -> bool:
    """May this session's role check people in on the ski board? Never without Roundup's store."""
    if getattr(ctx, "store", None) is None:
        return False
    view = ctx.view
    return checkin.may_check_in(view.role, PROGRAM, mine=view.programs,
                                own_department=checkin.own_department(ctx.snap.staff, view.staff_id))


def board_id(page: str, key: str) -> str:
    return f"{page}-{key or 'day'}"


def _sk(bid: str, what: str) -> str:
    return f"_rb_ci_{what}_{bid}"


def _after(key: str) -> str:
    """As programs._after_ski: what this board's widget keys carry right after their "ski_"."""
    return f"{key}_" if key else ""


def clock(ts) -> str:
    """"9:02 AM", never split across two lines."""
    return ui.keep_together(rules.fmt_time(pd.Timestamp(ts)))


OVER = "Lesson over"          # a lesson's chips once it has ended (cp3a #53): no more minutes counted
OVER_ALL = "Lessons over"     # an instructor's, once their last lesson that day has ended


def late_words(start, now, end=None, over: str = OVER) -> str:
    """"12 min past start", "1 hr 5 min past start"; "" before the start or within its first minute; `over` ("Lesson
    over") once `end` has passed, so a lesson long over never reads "10 hr 18 min past start"."""
    if start is None or now is None or pd.isna(start):
        return ""
    if end is not None and not pd.isna(end) and pd.Timestamp(now) >= pd.Timestamp(end):
        return over
    minutes = int((pd.Timestamp(now) - pd.Timestamp(start)).total_seconds() // 60)
    if minutes < 1:
        return ""
    hours, mins = divmod(minutes, 60)
    if not hours:
        return f"{mins}\u00a0min past start"
    return f"{hours}\u00a0hr {mins}\u00a0min past start" if mins else f"{hours}\u00a0hr past start"


def _e(text) -> str:
    return html.escape(str(text), quote=True)


@dataclass
class Desk:
    """One run of one board's check-in: what it reads, what it drew."""
    ctx: object
    day: date
    live: bool                       # taps allowed: the day is today
    now: pd.Timestamp | None
    keys: dict                       # event_id -> lesson key (checkin.lesson_keys)
    lessons: dict                    # event_id -> {start, initials, lesson_type, title} (the day's sheet lessons)
    marks: dict                      # checkin.read's
    not_here_only: bool = False
    held: set = field(default_factory=set)  # rows ("row", sid) and lessons ("lesson", eid) kept in place
    key: str = ""
    page: str = ""
    names: dict = field(default_factory=dict)  # staff id -> name
    vols: set = field(default_factory=set)
    # Worked out from the board (rows_from) and while drawing:
    row_ids: dict = field(default_factory=dict)   # staff id -> their lessons' event ids
    first: dict = field(default_factory=dict)     # staff id -> their first start that day
    last: dict = field(default_factory=dict)      # staff id -> their last end that day
    expected: set = field(default_factory=set)    # instructors the desk expects (counted in "of N")
    whole_off: set = field(default_factory=set)
    drawn: dict = field(default_factory=dict)     # (kind, lesson key, slot) -> who, for the taps this run allows
    shown: set = field(default_factory=set)
    home: bool = False                            # Home's board: nothing under a name once its lessons are over

    @staticmethod
    def how_to_read() -> str:
        """The board's "How to read this board" item for check-in."""
        kept = "today and yesterday" if checkin.KEEP_DAYS == 2 else f"the last {ui.plural(checkin.KEEP_DAYS, 'day')}"
        return ("- **Check in** (today only): tap Check in under an instructor's name when they arrive, and a "
                "participant's initials under their lesson. Tap again, or Undo, to take it back. Other desks' taps "
                f"show within {ui.plural(checkin.REFRESH_SECONDS, 'second')}. Check-ins are kept for {kept}, then "
                "deleted; nothing goes to the ski sheet or Salesforce.")

    @property
    def board(self) -> str:
        return board_id(self.page, self.key)

    @property
    def prefix(self) -> str:
        return f"rb-ci-{self.key or 'day'}"

    # -- what is known ----------------------------------------------------------------------------------------
    def slots_of(self, eid: str) -> list[tuple[str, str]]:
        """(slot, initials) for each participant on a lesson that takes check-in: [] for anything else."""
        lesson, lk = self.lessons.get(str(eid)), self.keys.get(str(eid))
        if not lesson or not lk:
            return []
        return [(str(i), who) for i, who in enumerate(checkin.slots(lesson.get("initials", "")), start=1)]

    def mark_of(self, kind: str, lesson_key: str, slot: str):
        return self.marks.get((kind, lesson_key if kind == checkin.PARTICIPANT else "", str(slot)))

    def lesson_done(self, eid: str) -> bool:
        lk = self.keys.get(str(eid), "")
        return all(self.mark_of(checkin.PARTICIPANT, lk, s) is not None for s, _ in self.slots_of(eid))

    def row_done(self, sid: str) -> bool:
        return (self.mark_of(checkin.INSTRUCTOR, "", sid) is not None
                and all(self.lesson_done(e) for e in self.row_ids.get(sid, ())))

    def counts(self, instructor_ids=None) -> tuple[int, int, int, int]:
        """(instructors here, instructors, participants here, participants): the instructors the desk expects plus
        anyone else checked in; one participant per place on the day's sheet lessons."""
        ids = set(self.expected if instructor_ids is None else instructor_ids)
        ids |= {slot for (kind, _, slot) in self.marks if kind == checkin.INSTRUCTOR}
        here = sum(self.mark_of(checkin.INSTRUCTOR, "", s) is not None for s in ids)
        people = [(self.keys[e], s) for e in self.lessons for s, _ in self.slots_of(e)]
        p_here = sum(self.mark_of(checkin.PARTICIPANT, lk, s) is not None for lk, s in people)
        return here, len(ids), p_here, len(people)

    def rows_from(self, work: pd.DataFrame, shifts: pd.DataFrame, off_halves: dict, vols: set) -> None:
        """Who the desk expects (anyone teaching, training or on shift that day, not off all day), each row's lessons
        and each person's first start, from the board's own frames (programs._ski_day)."""
        self.vols = set(vols)
        busy: set[str] = set()
        for ev in work.to_dict("records"):
            if ev.get("status") == "cancelled":
                continue
            for sid in ev["staff"]:
                if sid in vols:
                    continue
                busy.add(sid)
                self.row_ids.setdefault(sid, []).append(str(ev["event_id"]))
                start = self.lessons.get(str(ev["event_id"]), {}).get("start", ev["start"])
                if sid not in self.first or start < self.first[sid]:
                    self.first[sid] = start
                end = self.lessons.get(str(ev["event_id"]), {}).get("end", ev.get("end"))
                if end is not None and (sid not in self.last or end > self.last[sid]):
                    self.last[sid] = end
        on_shift: set[str] = set()
        for ev in shifts.to_dict("records"):
            for sid in ev["staff"]:
                if sid in vols:
                    continue
                on_shift.add(sid)
                if sid not in busy and (sid not in self.first or ev["start"] < self.first[sid]):
                    self.first[sid] = ev["start"]
                if sid not in busy and ev.get("end") is not None and (sid not in self.last
                                                                      or ev["end"] > self.last[sid]):
                    self.last[sid] = ev["end"]
        self.whole_off = {s for s, h in off_halves.items() if {"AM", "PM"} <= set(h) and s not in busy}
        self.expected = (busy | on_shift) - self.whole_off

    def all_over(self) -> bool:
        """Every lesson on the day's sheet has ended (by `now`): there is nobody left to check in."""
        if self.now is None or not self.lessons:
            return False
        ends = [x.get("end") for x in self.lessons.values()]
        return all(e is not None and not pd.isna(e) and pd.Timestamp(e) <= self.now for e in ends)

    # -- the filter -------------------------------------------------------------------------------------------
    def hides_row(self, sid: str) -> bool:
        """Left out by "Only who isn't here yet" (a row a tap just finished stays until the next refresh)."""
        hide = self.live and self.not_here_only and ("row", sid) not in self.held and self.row_done(sid)
        if not hide:
            self.shown.add(("row", sid))
        return hide

    def folds(self, eid: str) -> bool:
        """Folded to "✓ All here" by the filter: a lesson that takes check-in and where everyone is here."""
        eid = str(eid)
        fold = (self.live and self.not_here_only and bool(self.slots_of(eid)) and ("lesson", eid) not in self.held
                and self.lesson_done(eid))
        if not fold and self.slots_of(eid):
            self.shown.add(("lesson", eid))
        return fold

    def initials(self, eid: str) -> str:
        return str(self.lessons.get(str(eid), {}).get("initials", ""))

    # -- chips ------------------------------------------------------------------------------------------------
    def _chip(self, *, kind: str, lesson_key: str, slot: str, who: str, el_id: str, top: str = "",
              start=None, what: str = "", end=None) -> str:
        at = self.mark_of(kind, lesson_key, slot)
        here = f"<span class='rb-ci-ok'>✓</span>\u00a0Here {clock(at)}" if at is not None else ""
        top_html = f"<span class='rb-ci-who'>{_e(ui.keep_together(top))}</span>" if top else ""
        if not self.live:
            if at is None:
                return ""
            return (f"<span class='rb-ci rb-ci-kept' data-rb-here='1'><span class='rb-ci-face'>{top_html}"
                    f"<span class='rb-ci-state'>{here}</span></span></span>")
        late = late_words(start, self.now, end, OVER if kind == checkin.PARTICIPANT else OVER_ALL)
        if self.home and at is None and late in (OVER, OVER_ALL):
            return ""  # Home: a lesson over says it once, on the bar ("All lessons over", counts_words), not per name
        check = ("Check\u00a0in" + (f"\u00a0· <span class='rb-ci-late'>{icons.icon('time')}{_e(late)}</span>"
                                     if late else ""))
        if at is None:
            face, ghost = check, "<span class='rb-ci-ok'>✓</span>\u00a0Here 12:59\u00a0PM"
            spoken = f"Check in {who}" + (f", {what}" if what else "")
            to = checkin.IN
        else:
            face, ghost = here, check
            spoken = f"{who} is here since {rules.fmt_time(pd.Timestamp(at))}. Tap to take the check-in back"
            to = checkin.OUT
        self.drawn[(kind, lesson_key if kind == checkin.PARTICIPANT else "", str(slot))] = who
        payload = checkin.payload(kind, lesson_key if kind == checkin.PARTICIPANT else "", str(slot), to)
        return (f"<button type='button' class='rb-ci' id='{_e(el_id)}' data-rb-ci-board='{_e(self.board)}' "
                f"data-rb-checkin='{_e(payload)}' aria-label='{_e(spoken)}'"
                + (" data-rb-here='1'" if at is not None else "") + ">"
                f"<span class='rb-ci-face'>{top_html}<span class='rb-ci-state'>{face}</span></span>"
                f"<span class='rb-ci-face rb-ci-ghost' aria-hidden='true'>{top_html}"
                f"<span class='rb-ci-state'>{ghost}</span></span></button>")

    def participant_chips(self, eid: str) -> str:
        """One chip per participant on a lesson (its initials, then Check in or ✓ Here)."""
        eid, found = str(eid), self.slots_of(eid)
        if not found:
            return ""
        lesson, lk = self.lessons[eid], self.keys[eid]
        start = lesson.get("start")
        kind_words = f"{lesson.get('lesson_type') or 'Ski'} lesson"
        what = f"{rules.fmt_time(pd.Timestamp(start))} {kind_words}" if start is not None and pd.notna(start) else ""
        chips = "".join(self._chip(kind=checkin.PARTICIPANT, lesson_key=lk, slot=s, who=who, top=who, start=start,
                                   what=what, el_id=f"{self.prefix}-p-{lk[3:]}-{s}", end=lesson.get("end"))
                        for s, who in found)
        if not chips:
            return ""
        return f"<div class='rb-ci-row' role='group' aria-label='{_e('Check-in: ' + kind_words)}'>{chips}</div>"

    def participant_summary(self, eid: str) -> str:
        """What a later copy of a lesson on the board says: a quiet count, never a button."""
        found = self.slots_of(eid)
        if not found or not self.live:
            return ""
        lk = self.keys[str(eid)]
        here = sum(self.mark_of(checkin.PARTICIPANT, lk, s) is not None for s, _ in found)
        words = "✓ All here" if here == len(found) else f"Participants here {here} of {len(found)}"
        return f"<span class='rb-ci-sum'>{_e(words)}</span>"

    def instructor_chip(self, sid: str) -> str:
        """Check in under an instructor's name: never a volunteer or someone off all day."""
        if sid in self.vols or sid in self.whole_off:
            return ""
        chip = self._chip(kind=checkin.INSTRUCTOR, lesson_key="", slot=sid, who=self.names.get(sid, sid),
                          start=self.first.get(sid), el_id=f"{self.prefix}-i-{sid}", end=self.last.get(sid))
        return f"<span class='rb-ci-under'>{chip}</span>" if chip else ""

    # -- one set of chips per lesson ----------------------------------------------------------------------------
    @staticmethod
    def marker(eid: str) -> str:
        """Where a lesson's chips go in its cell (fill puts them, or a count, there)."""
        return f"<!--rb-ci:{eid}-->"

    def fill(self, rows: list[tuple]) -> list[tuple]:
        """Each lesson's chips on its first copy in reading order (top row first, AM before PM), a quiet count on
        every later copy."""
        placed: set[str] = set()

        def one(cell):
            if not isinstance(cell, str) or "<!--rb-ci:" not in cell:
                return cell
            out, rest = [], cell
            while "<!--rb-ci:" in rest:
                before, _, after = rest.partition("<!--rb-ci:")
                eid, _, rest = after.partition("-->")
                out.append(before)
                out.append(self.participant_summary(eid) if eid in placed else self.participant_chips(eid))
                placed.add(eid)
            return "".join(out) + rest

        return [(r[0], None if r[1] is None else [one(c) for c in r[1]], *r[2:]) for r in rows]


def board_frames(ctx, day: date) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, set[str]], set[str]]:
    """The board's own frames for a day, as programs._ski_day makes them: (bookings people teach or train on, staff
    shifts, each person's half days off, volunteers). Worked out before the board is drawn, so the bar's counts are
    drawn first and nothing under them moves."""
    from . import programs as board  # it imports this module
    evs = ui.on_day(board._ski_events(ctx, day, day), day)
    if evs.empty:
        return evs, evs, {}, set()
    timed = evs[~evs["all_day"]]
    # Flex and on call aren't expected: they count once they are checked in (Desk.counts).
    shifts = timed[timed["event_type"].isin(C.SHIFT_LIKE_TYPES) & (timed["event_type"] != "flex")]
    work = timed[~timed["event_type"].isin([*C.SHIFT_LIKE_TYPES, *calendars.STAFF_TYPES])]
    off_halves: dict[str, set[str]] = {}
    for ev in evs[evs["event_type"] == "time off"].to_dict("records"):
        for sid in ev["staff"]:
            off_halves.setdefault(sid, set()).update(board._halves(ev))
    return work, shifts, off_halves, board._volunteer_ids(ctx)


def make_desk(ctx, day: date, *, page: str, key: str, lessons: pd.DataFrame, live: bool,
              not_here_only: bool = False, held=(), home: bool = False) -> Desk:
    """The check-in for one board run: the day's sheet lessons (programs.ski_lessons), whom the desk expects
    (board_frames) and the store's marks."""
    on_day = lessons[lessons["day"] == day] if lessons is not None and not lessons.empty else pd.DataFrame()
    found = {str(r["event_id"]): {"start": r["start"], "end": r.get("end"), "initials": r["initials"],
                                  "lesson_type": r["lesson_type"]}
             for r in on_day.to_dict("records") if str(r.get("initials") or "").strip()}
    staff = ctx.snap.staff
    names = dict(zip(staff["staff_id"].astype(str), staff["name"].astype(str))) if not staff.empty else {}
    now = pd.Timestamp(todo.now_for(ctx.snap.mode, ui.today(ctx))) if live else None
    desk = Desk(ctx=ctx, day=day, live=live, now=now, keys=checkin.lesson_keys(ctx.snap.ski_rows), lessons=found,
                marks=checkin.read(ctx.store, day), not_here_only=not_here_only, held=set(held), key=key, page=page,
                names=names, home=home)
    desk.rows_from(*board_frames(ctx, day))
    return desk


ALL_OVER = "All lessons over"  # Home's bar once every lesson that day has ended (Desk.all_over)


def counts_words(desk: Desk) -> str:
    """The bar's counts ("Instructors here 6 of 9 · Participants here 11 of 14"); on Home, once every lesson has
    ended, "All lessons over" after them, said once there in place of a "Lesson over" under every name."""
    words = _counts(desk)
    return f"{words} · {ALL_OVER}" if desk.home and desk.all_over() else words


def _counts(desk: Desk) -> str:
    here, total, p_here, p_total = desk.counts()
    if total and here == total and (not p_total or p_here == p_total):
        return ALL_HERE
    parts = [f"Instructors here {here} of {total}" if total else "",
             f"Participants here {p_here} of {p_total}" if p_total else ""]
    return " · ".join(p for p in parts if p) or "Nobody on the sheet to check in today."


def kept_words(desk: Desk) -> str:
    """Another day with kept marks: "Checked in that day: 7 instructors, 12 participants"."""
    inst = sum(1 for (kind, _, _) in desk.marks if kind == checkin.INSTRUCTOR)
    part = sum(1 for (kind, _, _) in desk.marks if kind == checkin.PARTICIPANT)
    bits = [ui.plural(inst, "instructor") if inst else "", ui.plural(part, "participant") if part else ""]
    return "Checked in that day: " + ", ".join(b for b in bits if b) if any(bits) else ""


# ---------------------------------------------------------------------------------------------------------------
# A tap (the click component's callback) and Undo
# ---------------------------------------------------------------------------------------------------------------
def _said(state: MutableMapping, bid: str, day: date, text: str, undo: dict | None = None) -> None:
    state[_sk(bid, "line")] = {"day": day.isoformat(), "text": text, "undo": undo}


def _write(ctx, day: date, kind: str, lesson_key: str, slot: str, to: str) -> str:
    view = ctx.view
    return checkin.write(ctx.store, view.role, day=day, kind=kind, lesson_key=lesson_key, slot=slot, to=to,
                         program=PROGRAM, mine=view.programs,
                         own_department=checkin.own_department(ctx.snap.staff, view.staff_id))


def _possessive(who: str) -> str:
    return f"{who}'" if who.endswith("s") and " " not in who else f"{who}'s"


def tap(ctx, day: date, page: str, key: str, raw, state: MutableMapping | None = None) -> str:
    """Save one tap (a callback: the fragment's next run draws it). Only a chip this board drew on its last run and
    only for today. Says what it did on the board's one line. Returns "done", "same", "refused" or ""."""
    state = st.session_state if state is None else state
    bid = board_id(page, key)
    got = checkin.parse_payload(raw)
    if got is None:
        return ""
    kind, slot, to = got["kind"], got["slot"], got["to"]
    lk = got["lesson_key"] if kind == checkin.PARTICIPANT else ""
    who = (state.get(_sk(bid, "drawn")) or {}).get((kind, lk, slot))
    if who is None:
        return ""  # not a chip this board drew
    if ui.today(ctx) != day:
        _said(state, bid, day, TODAY_ONLY)
        return "refused"
    try:
        result = _write(ctx, day, kind, lk, slot, to)
    except NotAllowed:
        _said(state, bid, day, checkin.NOT_ALLOWED)
        return "refused"
    except ValueError:
        return ""
    state[_sk(bid, "tapped")] = True  # keep what is shown in place until the next timed run
    at = checkin.read(ctx.store, day).get((kind, lk, slot))
    when = rules.fmt_time(pd.Timestamp(at)) if at is not None else ""
    if result == "same":  # another desk got there first: no Undo, which would take back their mark
        text = (f"{who} was already checked in, {when}." if to == checkin.IN and when else
                f"{_possessive(who)} check-in was already taken back.")
        _said(state, bid, day, text)
        return result
    if to == checkin.IN:
        text = f"{who} checked in, {when}." if when else f"{who} checked in."
    else:
        text = f"Took back {_possessive(who)} check-in."
    _said(state, bid, day, text, {"kind": kind, "lesson_key": lk, "slot": slot, "to": to, "who": who})
    return result


SEEN_KEEP = 200  # tap ids a board remembers, so a tap sent again (in a later list) is saved once


def taps(ctx, day: date, page: str, key: str, raw, state: MutableMapping | None = None) -> list[str]:
    """The click component's value: every tap made in the last few seconds, each with an id of its own
    ('[{"id": "...", "p": <payload>}, ...]'), since two taps sent before the board's run starts would otherwise
    leave only the last. Saves each tap not saved yet, in order (tap); returns what each said."""
    state = st.session_state if state is None else state
    try:
        got = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(got, list):
        return []
    seen_key = _sk(board_id(page, key), "seen")
    seen = list(state.get(seen_key) or [])
    out = []
    for item in got[:50]:
        if not isinstance(item, dict):
            continue
        tid = str(item.get("id", ""))[:40]
        if not tid or tid in seen:
            continue
        seen.append(tid)
        out.append(tap(ctx, day, page, key, item.get("p"), state))
    state[seen_key] = seen[-SEEN_KEEP:]
    return out


def undo(ctx, day: date, page: str, key: str, state: MutableMapping | None = None) -> None:
    """Undo the last tap on this board (a callback): the opposite of what it saved."""
    state = st.session_state if state is None else state
    bid = board_id(page, key)
    last = (state.get(_sk(bid, "line")) or {}).get("undo")
    if not last:
        return
    if ui.today(ctx) != day:
        _said(state, bid, day, TODAY_ONLY)
        return
    back = checkin.OUT if last["to"] == checkin.IN else checkin.IN
    try:
        _write(ctx, day, last["kind"], last["lesson_key"], last["slot"], back)
    except NotAllowed:
        _said(state, bid, day, checkin.NOT_ALLOWED)
        return
    state[_sk(bid, "tapped")] = True
    who = last["who"]
    if back == checkin.OUT:
        _said(state, bid, day, f"Took back {_possessive(who)} check-in.")
    else:
        at = checkin.read(ctx.store, day).get((last["kind"], last["lesson_key"], last["slot"]))
        _said(state, bid, day, f"{who} checked in, {rules.fmt_time(pd.Timestamp(at))}." if at is not None
              else f"{who} checked in.")


# ---------------------------------------------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------------------------------------------
_JS = """
export default function ({ parentElement, setTriggerValue, data }) {
  const doc = parentElement.ownerDocument || document;
  const win = doc.defaultView || window;
  const board = (data && data.board) || '';
  win.__rbCheckIn = win.__rbCheckIn || {};
  win.__rbCheckIn[board] = setTriggerValue;
  win.__rbCiPending = win.__rbCiPending || {};
  if (!win.__rbCheckInClick) {
    let n = 0;
    const kept = { id: null };
    const chipOf = function (e) {
      return e.target && e.target.closest ? e.target.closest('[data-rb-checkin]') : null;
    };
    win.__rbCheckInClick = function (e) {
      const el = chipOf(e);
      if (!el) return;
      const send = win.__rbCheckIn[el.getAttribute('data-rb-ci-board') || ''];
      if (!send) return;
      e.preventDefault();
      if (el.getAttribute('aria-busy') === 'true') return;
      el.setAttribute('aria-busy', 'true');
      if (el.id) kept.id = el.id;
      setTimeout(function () { if (el.isConnected) el.removeAttribute('aria-busy'); }, 3000);
      // Every tap of the last ten seconds goes with each send, each with its own id (the board saves an id once),
      // so two quick taps never leave only the last.
      const b = el.getAttribute('data-rb-ci-board') || '';
      const now = Date.now();
      const list = (win.__rbCiPending[b] || []).filter(function (x) { return now - x.t < 10000; });
      n += 1;
      list.push({ id: now.toString(36) + '-' + n, p: el.getAttribute('data-rb-checkin'), t: now });
      win.__rbCiPending[b] = list;
      send('tap', JSON.stringify(list.map(function (x) { return { id: x.id, p: x.p }; })));
    };
    doc.addEventListener('click', win.__rbCheckInClick);
    doc.addEventListener('focusin', function (e) {
      const el = chipOf(e);
      kept.id = el && el.id ? el.id : null;
    });
    doc.addEventListener('pointerdown', function (e) { if (!chipOf(e)) kept.id = null; }, true);
    new MutationObserver(function () {
      if (!kept.id) return;
      const now = doc.activeElement;
      if (now && now !== doc.body && now.isConnected) return;
      const el = doc.getElementById(kept.id);
      if (el) el.focus({ preventScroll: true });
    }).observe(doc.body, { childList: true, subtree: true });
  }
  return function () { if (win.__rbCheckIn[board] === setTriggerValue) delete win.__rbCheckIn[board]; };
}
"""
try:
    _component = st.components.v2.component("rb_checkin_clicks", js=_JS)
except Exception:  # noqa: BLE001 - an older Streamlit, or no runtime (some tests): the board still shows
    _component = None


def css() -> str:
    """The chips' look: the card's colours with a Ready-green edge once here, grey minutes past the start (never red
    or orange), as tall as a button, never changing height on a tap (the other state is reserved underneath)."""
    tall = f"max(2.5rem, {access.TARGET_PX}px)" if ui.settings().targets else "2.5rem"
    return f"""<style class="{ui.CALM}">
.rb-ci-row {{ display:flex; flex-wrap:wrap; gap:.3rem; margin:.25rem 0 .35rem 0; }}
.rb-ci-under {{ display:block; margin-top:.25rem; font-weight:400; }}
.rb-ci {{ display:inline-grid; grid-template-areas:"face"; align-items:center; justify-items:start;
  min-height:{tall}; max-width:100%; padding:.2rem .55rem; border:1px solid var(--rb-border); border-radius:6px;
  background:var(--rb-card); color:var(--rb-link); font:inherit; font-size:.8rem; font-weight:600; line-height:1.25;
  text-align:left; white-space:normal; cursor:pointer; transition:none; }}
span.rb-ci {{ cursor:default; color:var(--rb-ink); }}
.rb-ci:hover {{ background:var(--rb-surface); }}
span.rb-ci:hover {{ background:var(--rb-card); }}
.rb-ci:focus-visible {{ outline:3px solid var(--rb-heading); outline-offset:2px; }}
.rb-ci[data-rb-here] {{ border-left:4px solid var(--st-ready-border); color:var(--rb-ink); }}
.rb-ci[aria-busy="true"] {{ opacity:.6; }}
.rb-ci-face {{ grid-area:face; display:flex; flex-direction:column; gap:.05rem; }}
.rb-ci-ghost {{ visibility:hidden; }}
.rb-ci-who {{ font-weight:700; color:var(--rb-ink); }}
.rb-ci-state {{ font-weight:600; }}
.rb-ci-ok {{ color:var(--st-ready-mark); font-weight:700; }}
.rb-ci-late {{ color:var(--rb-muted); font-weight:400; }}
.rb-ci-late .rb-ms {{ font-size:1em; vertical-align:-.15em; margin-right:.15rem; }}
.rb-ci-sum {{ display:block; margin:.15rem 0 .3rem 0; font-size:.78rem; color:var(--rb-muted); }}
.rb-ci-counts {{ margin:0; font-weight:700; color:var(--rb-ink); }}
.rb-ci-said {{ margin:0; color:var(--rb-ink); }}
.rb-ci-said.rb-ci-idle {{ color:var(--rb-muted); font-size:.88rem; }}
[class*="ci_line"] {{ min-height:2.5rem; }}
@media (max-width: 640px) {{ [class*="home_ci_bar"] [class*="ci_line"] {{ min-height:0; }} }}
</style>"""


def _line(ctx, day: date, page: str, key: str, idle: str = HINT) -> None:
    """The board's one line: `idle` before any tap (the hint; Home's "Updated 9:42 AM"), then what the last tap did
    (with Undo after a tap that changed something). It always holds its place."""
    bid, after = board_id(page, key), _after(key)
    got = st.session_state.get(_sk(bid, "line")) or {}
    text, last = (got.get("text"), got.get("undo")) if got.get("day") == day.isoformat() else (None, None)
    with st.container(key=f"ski_{after}ci_line", horizontal=True, gap="small", vertical_alignment="center"):
        quiet = " rb-ci-idle" if not text and idle != HINT else ""  # Home's "Updated 9:42 AM", quiet
        st.markdown(f"<p class='rb-ci-said{quiet}'>{_e(ui.keep_together(text or idle))}</p>",
                    unsafe_allow_html=True)
        if last:
            ui.action_button("undo", "Undo", key=f"ski_{after}ci_undo", spoken=f"Undo: {last['who']}",
                             on_click=undo, args=(ctx, day, page, key))


def _today(ctx, day: date, page: str, key: str, draw: Callable, lessons: Callable, home: bool = False) -> None:
    """Today's board with check-in: one fragment run (see the module's docstring). `home`: board's."""
    ctx = ui.fresh(ctx)
    now_day = ui.today(ctx)
    if now_day != day and getattr(ctx.snap, "mode", "") == "real":
        # A desk left up overnight opens on the new day (the sample starts over each night instead).
        ui.set_day(now_day)
        st.rerun(scope="app")
    state = st.session_state
    bid, after = board_id(page, key), _after(key)
    held = set(state.get(_sk(bid, "shown")) or ()) if state.pop(_sk(bid, "tapped"), False) else set()
    st.html(css())
    not_here = bool(state.get(f"ski_{after}ci_nothere", False))
    desk = make_desk(ctx, day, page=page, key=key, lessons=lessons(ctx), live=True, not_here_only=not_here,
                     held=held, home=home)
    updated = f"Updated {rules.fmt_time(pd.Timestamp(data.mountain_now()))}"
    # Home's bar holds its line too, so where it wraps (a phone) its rows sit a small gap apart.
    with st.container(key=f"ski_{after}ci_bar", horizontal=True, gap="small" if home else "medium",
                      vertical_alignment="center"):
        st.markdown(f"<p class='rb-ci-counts'>{_e(ui.keep_together(counts_words(desk)))}</p>",
                    unsafe_allow_html=True)
        st.toggle(NOT_HERE, key=f"ski_{after}ci_nothere",
                  help="Leaves out instructors who are here with everyone on their lessons, and folds lessons where "
                       "everyone is here.")
        if home:  # Home's one line rides the bar's row ("Updated 9:42 AM", then what a tap did), so the board rises
            _line(ctx, day, page, key, idle=f"{updated}.")
    if not home:
        _line(ctx, day, page, key)
        stamp = f"{updated}."
        if ctx.snap.mode == "sample":
            from . import assign  # it imports pages that import this one
            stamp += " " + assign.mode_note(ctx)
        st.caption(stamp)
    draw(desk)
    state[_sk(bid, "drawn")] = dict(desk.drawn)
    state[_sk(bid, "shown")] = set(desk.shown)
    if _component is not None:
        comp = f"ski_{after}ci_clicks"
        try:
            _component(key=comp, data={"board": bid},
                       on_tap_change=lambda: taps(ctx, day, page, key,
                                                  getattr(st.session_state.get(comp), "tap", None)))
        except Exception:  # noqa: BLE001 - no browser (tests)
            pass


_timed = st.fragment(run_every=checkin.REFRESH_SECONDS)(_today)
_still = st.fragment(_today)


def board(ctx, day: date, *, page: str, key: str, draw: Callable, lessons: Callable, home: bool = False) -> None:
    """Draw the ski board for `day` with check-in where this role may check people in: `draw(desk)` draws the board
    (programs._ski_day), `lessons(ctx)` gives the sheet's lessons (programs.ski_lessons). Anyone else, a day the
    sheet doesn't cover and a day with nothing kept get `draw(None)`, the board as before. `home`: Home's picture,
    one bar above the board (the module's docstring)."""
    if not allowed(ctx) or day not in ctx.ski_sheet_days:
        draw(None)
        return
    if day != ui.today(ctx):
        desk = make_desk(ctx, day, page=page, key=key, lessons=lessons(ctx), live=False)
        if not desk.marks:
            draw(None)
            return
        st.html(css())
        st.caption(kept_words(desk) + ". " + TODAY_ONLY)
        draw(desk)
        return
    (_timed if _TIMED.get() else _still)(ctx, day, page, key, draw, lessons, home=home)
