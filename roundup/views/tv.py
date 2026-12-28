"""The TV boards. `?board=ski-tv`: Ski & Snowboard, on the screen upstairs: the ski sheet's lessons only, under a
red band of the days that need an instructor and a quieter line of the days with lessons requested (roundup/tv.py
ski_board). `?board=tv`: every program (or `&programs=equestrian,rec`), for the lobby. "View as: Display (TV
board)": every program, or the ones picked under My programs.

Built for a 1920x1080 screen read from 4-5 m: body text at least 32px, no menus, nothing to click. It
pages through the day on a timer (C.TV_PAGE_SECONDS), C.TV_MAX_PAGES pages at most, the last one's last line
summing up the rest ("This afternoon: 13 more lessons", tv.left_words). Every lesson row is two lines tall
(tv.weight is 1): two instructors, then "+1 more"; four initials, then "+2 more"; a long name a step smaller; words
in place of a dash where nobody is listed (Row.staffing). The ski board groups its lessons by start and meeting
place, a heading and a line each (tv.lineup_pages). Nothing on a row is cut off. The top bar's own clock is hidden
on a board page: the board has its own. With reduce motion on (the app setting,
`&motion=reduce` in the address, or the device's own setting) it steps from page to page instead of
scrolling. It is live and always shows now: today in Utah, on the server's Utah clock (a day in the address,
`?day=`, never moves it), and once today's last lesson is over the next day with lessons, labelled
"Tomorrow" or "Next". The schedule (with Roundup's published plans) reloads every C.TV_REFRESH_SECONDS
without reloading the page, so a change made in Roundup reaches the wall within seconds; "Live · refreshed
4:25:30 PM" under the clock changes at every reload. What changed is marked for a few minutes (tv.track): "Just
updated" on a lesson or shift, a line under the header for a lesson that left the board ("Cancelled", "Moved",
"Off the schedule"), and one in the band for a shift that left it ("Just filled", "Cancelled", "Moved", "No
longer needed"), never by whom. A banner says when the data behind it is older than
C.TV_STALE_MINUTES (real data only). Along the bottom of the every-program board (never the ski board, which
has no volunteer content), "Shifts to pick up": what still needs an instructor,
staff or volunteers in the coming days (roundup/tv.open_shifts, the bookings Open needs lists, and the ski team's
front- and back-of-house shifts still short, counted), and whom to
ask (`how_to_help`): the volunteer team for volunteer spots, a program manager for an instructor or staff.
One a program manager offered in Roundup says "Offered on Home" and leaves the band once someone takes it;
only then does the band say the people asked pick it up on their Home page, with the short address of
Roundup's Home (`home_address`) for anyone walking past to type into a phone.

What may appear (see roundup/tv.py): instructor names, rider initials, head counts and horse names only;
in the shifts band, only what a booking is and what it still needs, counted.

It stays up and says when it can't. A write in Roundup reaches it within C.TV_REFRESH_SECONDS (the plans and
their fingerprint are read as one picture, ui.load_planned). After a code pull it reruns the whole app once, so
it runs the new code (`_follow_new_code`). A refresh that fails keeps the last board on the wall (the log says
only what kind of error it was), and a board that has stopped refreshing says "Not refreshed since 4:25 PM" in
place of "Live" (the clock's script checks every second).
"""
from __future__ import annotations

import html
import ipaddress
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

import streamlit as st

import roundup

from .. import auth, code_reload, data, offers, rules, theme, tv, ui
from .. import config as C

PAGE = "tv"
TITLE = "Ski & Snowboard"
EVERY = "Every program"
COLUMNS = ("Time", "Lesson", "Instructor", "Who", "Where")
_LOG = logging.getLogger(__name__)
# The code this copy of the board was loaded from (roundup/__init__.py): its fragment reruns without app.py, so it
# looks for newer code itself (`_follow_new_code`).
_LOADED = getattr(roundup, "LOADED_STAMP", None)
RELOAD_KEY = "_tv_reload_for"  # the code stamp the board last reran the app for (once per stamp)
NEW_CODE_KEY = "_tv_new_code"  # new code seen on disk at the last refresh, not run yet (its stamp)
# Under the clock on a TV (kiosk) when every visitor has a sample store of their own (C.DEMO_STORE "private"):
# a change made in another browser is in that browser's copy, so it never reaches this board.
PRIVATE_NOTE = ("This copy gives each visitor their own sample, so changes made elsewhere don't reach this "
                "board.")


# ---------------------------------------------------------------------------
# The board as HTML (one block, so the clock and the pages can run in the browser)
# ---------------------------------------------------------------------------
# The status red for a missing instructor (roundup/theme.py, light theme: white text on it), and the
# "needs people" orange as the dark theme draws it (the board is navy).
RED = theme.STATUS_COLORS["light"][theme.NO_INSTRUCTOR]["fill"]
NEEDS_MARK = theme.STATUS_COLORS["dark"][theme.NEEDS]["mark"]
NEEDS_EDGE = theme.STATUS_COLORS["dark"][theme.NEEDS]["border"]
NEEDS_INK = theme.STATUS_COLORS["light"][theme.NEEDS]["text"]
NEEDS_FILL = theme.STATUS_COLORS["light"][theme.NEEDS]["fill"]
NEEDS_LINE = theme.STATUS_COLORS["light"][theme.NEEDS]["border"]
# Whom the "Shifts to pick up" band says to ask (`how_to_help`): the volunteer team finds volunteers, a program
# manager an instructor or staff. Only a shift a program manager offered in Roundup can be picked up there, and
# only by the people asked (roundup/offers.py), so only then does the band send anyone to Home.
ASK = {"volunteers": "the volunteer team", "instructor": "a program manager", "staff": "a program manager"}
# On a shift a program manager offered in Roundup (the people asked see "Pick it up" on Home).
OFFERED = "Offered on Home"
OFFERED_HOW = "Offered on Home: if you were asked, pick it up on your Roundup Home page."
# Under the title on a TV whose address names no program Roundup knows (`?programs=`): it shows every program.
SCOPE_NOTE = "Showing every program: the address names none Roundup knows"


def _e(text) -> str:
    return html.escape(str(text), quote=False)  # text only, never inside an attribute


def _clock(ts) -> str:
    return rules.fmt_time(ts)


def _seconds(ts) -> str:
    """'4:25:30 PM': when the board last reloaded, to the second, so a glance shows it is live."""
    return ts.strftime("%I:%M:%S %p").lstrip("0")


def _program(r: tv.Row) -> str:
    """The program in words, with its calendar color as a dot (never color alone)."""
    if not r.program:
        return ""
    dot = C.CALENDAR_FAMILIES.get(r.family, C.CALENDAR_FAMILIES["other"])["dark"]
    return f"<span class='tv-prog'><i style='background:{dot}' aria-hidden='true'></i>{_e(r.program)}</span>"


UPDATED = "Just updated"
FILLED = "Just filled"
# Why a lesson left the board (the line under the header) or a shift left the band (tv.Gone), in words.
ROW_GONE = {"cancelled": "Cancelled", "moved": "Moved", "removed": "Off the schedule"}
SHIFT_GONE = {"filled": FILLED, "cancelled": "Cancelled", "moved": "Moved", "removed": "No longer needed"}


def _fresh(when: datetime | None, now: datetime | None) -> bool:
    """Seen at this reload (not an earlier one): only then does the row flash, so it flashes once."""
    return when is not None and now is not None and (now - when).total_seconds() < C.TV_REFRESH_SECONDS + 5


def span(r: tv.Row) -> int:
    """How many half-rows of the page the row takes: two, every row (tv.weight is 1), so every row on the wall is
    the same height."""
    return max(2, round(2 * tv.weight(r)))


def _staffing(r: tv.Row) -> str:
    """Where the instructors go when none is listed, in words (tv.Row.staffing): "✕ Needs an instructor" in the red
    of a missing instructor, "? Staffing unknown" with readiness's mark, "School group, own staff" plainly; '' when
    there is nothing to say, so the cell stays blank (never a dash)."""
    if r.needs:
        return (f"<span class='tv-noinst'><span aria-hidden='true'>✕ </span>"
                f"{_e(r.staffing or tv.NEEDS_INSTRUCTOR)}</span>")
    if r.staffing == tv.STAFFING_UNKNOWN:
        return f"<span class='tv-staffing'><span aria-hidden='true'>? </span>{_e(r.staffing)}</span>"
    return f"<span class='tv-staffing'>{_e(r.staffing)}</span>" if r.staffing else ""


def _names(r: tv.Row) -> str:
    """The instructors, two at most then how many more (tv.people_words), each name kept on one line."""
    return ui.keep_together(_e(tv.people_words(r.instructors)))


def _row(r: tv.Row, changed: datetime | None = None, now: datetime | None = None) -> str:
    """`changed`: when the wall saw this lesson change in Roundup (someone assigned, a volunteer picked up a
    spot): it says "Just updated" for a few minutes, and flashes once when it lands."""
    cls = (["tv-row", f"is-{r.state}"] + (["needs"] if r.needs else []) + (["short"] if r.short else [])
           + (["is-upd"] if changed else []) + (["is-fresh"] if _fresh(changed, now) else []))
    tag = {"next": "<span class='tv-tag tv-tag-next'>Starting soon</span>",
           "now": "<span class='tv-tag'>Under way</span>"}.get(r.state, "")
    if changed:
        tag += f"<span class='tv-tag tv-upd'><span aria-hidden='true'>↻ </span>{UPDATED}</span>"
    inst = _names(r) if r.instructors and not r.needs else _staffing(r)
    # Volunteers, horses and what it's still short, on one line under the instructors.
    under = [_e(x) for x in tv.extras(r)]
    if r.short:
        under.append(f"<span class='tv-short'><span aria-hidden='true'>! </span>{_e(r.short)}</span>")
    if under:
        inst += f"<small class='tv-under'>{' · '.join(under)}</small>"
    # Offsite in a box, then the place when there is one more precise than "Offsite" (never "Offsite Offsite").
    place = "" if r.where.strip().lower() in ("", "offsite") else _e(r.where)
    where = (f"<span class='tv-offsite'>Offsite</span>{' ' + place if place else ''}" if r.offsite
             else f"<span class='tv-home'>{_e(r.where)}</span>")
    # The program and the state on a small line above the lesson, so the lesson's name gets the whole line.
    eyebrow = f"<div class='tv-eyebrow'>{_program(r)}{tag}</div>" if (r.program or tag) else ""
    name = f"<div class='tv-name{' tv-long' if tv.long_name(r) else ''}'>{_e(r.lesson)}</div>"
    return (f"<div class='{' '.join(cls)}' role='row' style='grid-row:span {span(r)}'>"
            f"<div class='tv-c tv-time' role='cell'><b>{_e(_clock(r.start))}</b><small>to {_e(_clock(r.end))}</small></div>"
            f"<div class='tv-c tv-lesson' role='cell'>{eyebrow}{name}</div>"
            f"<div class='tv-c tv-inst' role='cell'>{inst}</div>"
            f"<div class='tv-c tv-who' role='cell'>{ui.keep_together(_e(tv.who_words(r.who)))}</div>"
            f"<div class='tv-c tv-where' role='cell'>{where}</div></div>")


def _day_word(board: tv.Board, now: datetime | None) -> str:
    """For tv.left_words: "today", "tomorrow" (the board has moved on to tomorrow), or the day's name."""
    if not board.ahead:
        return "today"
    return "tomorrow" if now is not None and (board.day - now.date()).days == 1 else f"{board.day:%A}"


def _line(r: tv.Row, changed: datetime | None = None, now: datetime | None = None) -> str:
    """A lesson on the ski board's lineup, one line under its group's heading: its section-level type, who teaches
    it (two at most, then how many more) or "✕ Needs an instructor", and the rider's initials. The time and the
    place are the heading's. "Just updated" as on a row."""
    cls = (["tv-row", "tv-line", f"is-{r.state}"] + (["needs"] if r.needs else []) + (["is-upd"] if changed else [])
           + (["is-fresh"] if _fresh(changed, now) else []))
    upd = (f" <span class='tv-tag tv-upd'><span aria-hidden='true'>↻ </span>{UPDATED}</span>" if changed else "")
    inst = _names(r) if r.instructors and not r.needs else _staffing(r)
    return (f"<div class='{' '.join(cls)}' role='row' style='grid-row:span {tv.LINE_UNITS}'>"
            f"<div class='tv-c tv-lesson' role='cell'>{_e(r.lesson)}{upd}</div>"
            f"<div class='tv-c tv-inst' role='cell'>{inst}</div>"
            f"<div class='tv-c tv-who' role='cell'>{ui.keep_together(_e(tv.who_words(r.who)))}</div></div>")


def heading_words(g: tv.Group) -> str:
    """A lineup group's heading in words: '9:00 AM · Canyons', '9:30 AM · McGrath Mountain Center' (the home
    mountain by its name)."""
    return f"{_clock(g.start)} · {g.where}"


def _group(g: tv.Group, seen: dict, now: datetime | None) -> str:
    """A lineup group: its heading ("9:00 AM · Canyons", an Offsite box after a resort, its state: "Under way",
    "Starting soon"), then a line a lesson. Lessons nobody teaches yet are in the No instructor look."""
    tag = {"next": "<span class='tv-tag tv-tag-next'>Starting soon</span>",
           "now": "<span class='tv-tag'>Under way</span>"}.get(g.state, "")
    off = "<span class='tv-offsite'>Offsite</span>" if g.offsite else ""
    place = "" if g.where.strip().lower() in ("", "offsite") else f" · {_e(g.where)}"
    words = f"<b>{_e(_clock(g.start))}</b>{place}"
    cls = ["tv-group", f"is-{g.state}"] + (["needs"] if g.needs else [])
    head = (f"<div class='{' '.join(cls)}' role='row' style='grid-row:span {tv.HEAD_UNITS}'>"
            f"<div class='tv-c' role='rowheader'>{ui.keep_together(words)}{' ' + off if off else ''}"
            f"{' ' + tag if tag else ''}</div></div>")
    return head + "".join(_line(r, seen.get(r.event_id), now) for r in g.rows)


def need_words(r: tv.Row) -> str:
    """One item of the red band: its time and the lesson's name ("9:00 AM Equipment lesson"); whom it is for stays on
    its row below, so the band is one line."""
    return f"{_clock(r.start)} {r.lesson}"


def _needs_band(needs: list[tv.Row]) -> str:
    """The lessons with no instructor, pinned above the list, on one line beside its heading: each one's time and
    name (need_words), as many as fit the line (tv.needs_fit, tv.NEEDS_CHARS), then "+ N more"."""
    if not needs:
        return ""
    shown = needs[:tv.needs_fit([need_words(r) for r in needs])]
    items = "".join(f"<li><b>{_e(_clock(r.start))}</b> {_e(r.lesson)}</li>" for r in shown)
    more = f"<li class='tv-more'>+ {len(needs) - len(shown)} more</li>" if len(needs) > len(shown) else ""
    n = len(needs)
    return (f"<section class='tv-needs' aria-label='No instructor'><h2><span aria-hidden='true'>✕ </span>"
            f"{n} {'lesson has' if n == 1 else 'lessons have'} no instructor</h2><ul>{items}{more}</ul></section>")


DAYS_HEAD = "Days that need an instructor"


def _days_band(days: list, shown: int) -> str:
    """The ski board's red band, on top: "✕ Days that need an instructor" beside one line a day (skidays.line_words),
    the soonest `shown` (C.SKI_TV_RED_LINES at most), and "+ N more days" under the heading (tv.day_parts), so the
    band is no taller than its days. Nothing without a day."""
    if not days:
        return ""
    parts = tv.day_parts(days, shown)
    more = [p for p in parts if p.startswith("+ ")]
    items = "".join(f"<li>{_e(ui.keep_counts(p))}</li>" for p in parts if not p.startswith("+ "))
    tail = f"<p class='tv-more'>{_e(more[0])}</p>" if more else ""
    return (f"<section class='tv-days' aria-label='{DAYS_HEAD}'><h2><span aria-hidden='true'>✕ </span>"
            f"{DAYS_HEAD}</h2><ul>{items}</ul>{tail}</section>")


def _wait_band(waitlist: list) -> str:
    """The ski board's quieter line under the red band: the days with lessons requested in Salesforce ("Sat Dec 19 ·
    6 lessons requested"), the soonest C.SKI_TV_WAITLIST_SHOWN, then "+ N more days" (tv.waitlist_parts). Each day
    stays whole on a line, and no line starts with "·". Nothing without a day."""
    if not waitlist:
        return ""
    parts = "&nbsp;· ".join(f"<span>{_e(p)}</span>" for p in tv.waitlist_parts(waitlist))
    return (f"<section class='tv-wait' aria-label='Days with lessons requested'><b>{_e(tv.WAIT_LABEL)}</b> "
            f"{parts}</section>")


def _when(start, now: datetime | None, part: str = "") -> str:
    """'Today 1:00 PM', 'Tomorrow 9:00 AM', 'Fri Dec 18 9:00 AM'. A ski volunteer shift (`part`, the sheet's "AM",
    "PM" or "Day") says its part of the day instead of a time: 'Tomorrow morning', 'Fri Dec 18, all day'."""
    d = start.date()
    gap = (d - now.date()).days if now is not None else None
    day = "Today" if gap == 0 else "Tomorrow" if gap == 1 else f"{start:%a %b} {start.day}"
    if part:
        words = tv.PART_WORDS.get(part, part)
        return f"{day}, {words}" if part == "Day" else f"{day} {words}"
    return f"{day} {_clock(start)}"


def _when_whole(start, now: datetime | None, part: str = "") -> str:
    """`_when` joined by no-break spaces, so "Today morning" or "Tomorrow 10:00 AM" stays on one line as the band's
    own lines keep it, in the lines that may wrap around it."""
    return _when(start, now, part).replace(" ", ui.NBSP)


def _gone_line(changes: tv.Changes | None, now: datetime | None) -> str:
    """One line under the header for the newest lesson that left the board while the wall was up, and why:
    "Cancelled: 2:00 PM Ski lesson · A.B.", "Moved: 2:00 PM Ski lesson · A.B., now Tomorrow 10:00 AM", "Off the
    schedule: 2:00 PM Climbing · 8 people". Only while it is news (tv.track keeps it C.TV_UPDATED_MINUTES); it
    flashes once when it lands. Never who made the change. Nothing when nothing left."""
    rows = [g for g in (changes.gone if changes else []) if g.row and g.kind in ROW_GONE]
    if not rows:
        return ""
    g = rows[-1]
    who = tv.who_beside(g.what, g.who)
    text = f"{ROW_GONE[g.kind]}: {_clock(g.start)} {g.what}" + (f" · {who}" if who else "")
    if g.kind == "moved" and g.new_start is not None:
        text += f", now {_when_whole(g.new_start, now)}"
    return (f"<p class='tv-gone{' is-fresh' if _fresh(g.at, now) else ''}'><span aria-hidden='true'>↻ </span>"
            f"{ui.keep_together(_e(text))}</p>")


def how_to_help(shifts: list[tv.Shift]) -> list[str]:
    """What the band says about helping with `shifts` (the ones it shows): whom to ask ("Can you help? Ask the
    volunteer team or a program manager."), and, only when one of them was offered in Roundup, that the people
    asked pick it up on their Home page. Nobody else can pick a shift up in Roundup, so it never says so
    otherwise."""
    kinds = {kind for s in shifts for kind, _ in s.needs}
    whom = list(dict.fromkeys(ASK[k] for k in ("volunteers", "instructor", "staff") if k in kinds))
    lines = [f"Can you help? Ask {' or '.join(whom)}."] if whom else []
    return lines + ([OFFERED_HOW] if any(s.offered for s in shifts) else [])


def _picked(shifts: list[tv.Shift], marked: dict) -> list[tv.Shift]:
    """The shifts the band shows: up to two marked "Just updated" (`marked`: event id -> when, newest first), then
    the soonest of the rest, C.TV_SHIFTS_SHOWN in all, in time order. So a change further out than the soonest few
    still shows."""
    cap = max(0, C.TV_SHIFTS_SHOWN)
    hot = sorted((i for i, s in enumerate(shifts) if s.event_id in marked),
                 key=lambda i: (marked[shifts[i].event_id], -i), reverse=True)[:min(2, cap)]
    rest = [i for i in range(len(shifts)) if i not in hot][:cap - len(hot)]
    return [shifts[i] for i in sorted(hot + rest)]


def _gone_shift(g: tv.Gone, now: datetime | None, still: list[tv.Shift] | None = None) -> str:
    """The band's line for the newest shift that left it, and why: "✓ Just filled: Barn chores, Mon Dec 14 7:00 AM",
    "↻ Cancelled: …", "↻ Moved: …, now Mon Dec 21 9:00 AM", "↻ No longer needed: …". Never by whom. It may wrap
    (under the count), never inside a time, a date or its when (ui.keep_together, `_when_whole`). A filled one whose
    twin at the same time is still on the band (`still`: two ski lessons at 9:00 AM) says how many more are needed
    then, so the two lines never read as one booking filled and still needed (cp3a #17)."""
    fresh = " is-fresh" if _fresh(g.at, now) else ""
    said = f"{SHIFT_GONE[g.kind]}: {g.what}, {_when_whole(g.start, now, g.part)}"
    if g.kind == "moved" and g.new_start is not None:
        said += f", now {_when_whole(g.new_start, now)}"
    more = sum(1 for s in still or () if (s.what, s.start, s.part) == (g.what, g.start, g.part))
    if g.kind == "filled" and more:
        said += f" · {more} more still needed"
    said = ui.keep_together(_e(said))
    if g.kind == "filled":
        return f"<p class='tv-filled{fresh}'><span aria-hidden='true'>✓ </span>{said}</p>"
    return f"<p class='tv-left{fresh}'><span aria-hidden='true'>↻ </span>{said}</p>"


def _shifts_band(shifts: list[tv.Shift], now: datetime | None,
                 changes: tv.Changes | None = None, home: str = "") -> str:
    """Bookings in the coming days that still need someone, and the ski team's front- and back-of-house shifts
    still short (tv.ski_shifts), so anyone walking past can offer to help. What it is and what it needs, counted:
    never who it's for, never a volunteer's name. One a program manager offered in Roundup says "Offered on Home",
    never to whom. One that changed or came in the last few minutes says "Just updated" (two of those show
    whatever their day: `_picked`); one that left says why on a line under the count (`_gone_shift`: "Just filled",
    "Cancelled", "Moved", "No longer needed"), never by whom. Under the count, whom to ask (`how_to_help`). `home`:
    Roundup's Home's short address, under the line saying the people asked pick an offered shift up there (a wall
    has nothing to click, so it is there to read and type); with no offered shift shown there is no such line, and
    no address.

    Each shift leads with what it needs, then when and what it is, and takes a second line when it's long, so
    the marks are never cut off at the end of a line."""
    left = [g for g in (changes.gone if changes else []) if not g.row and g.kind in SHIFT_GONE]
    last = left[-1] if left else None
    if not shifts and last is None:
        return ""
    moved = changes.shifts if changes else {}
    shown = _picked(shifts, moved)

    def want(s: tv.Shift, kind: str, words: str) -> str:
        # Red with "✕" when nobody teaches or runs it yet, orange with "!" when it is short, as readiness has it.
        red = tv.uncovered(kind, s.has_instructor)
        return (f"<span class='tv-want{' is-red' if red else ''}'><span aria-hidden='true'>"
                f"{'✕' if red else '!'} </span>{_e(words)}</span>")

    def offered(s: tv.Shift) -> str:
        return f"<span class='tv-offered'>{_e(OFFERED)}</span>" if s.offered else ""

    def updated(s: tv.Shift) -> str:
        return (f"<span class='tv-upd'><span aria-hidden='true'>↻ </span>{UPDATED}</span>"
                if s.event_id in moved else "")

    def marks(s: tv.Shift) -> str:
        return " ".join(x for x in [*(want(s, k, w) for k, w in s.needs), offered(s), updated(s)] if x)

    def cls(s: tv.Shift) -> str:
        # "Offered on Home" and "Just updated" take room of their own: such a shift may take a third line
        # (tv-tagged), so its time and what it is are never cut off after them.
        names = [n for n, on in (("is-fresh", _fresh(moved.get(s.event_id), now)),
                                 ("tv-tagged", bool(offered(s) or updated(s)))) if on]
        return f" class='{' '.join(names)}'" if names else ""

    items = "".join(f"<li{cls(s)}>{marks(s)} <b>{_e(_when(s.start, now, s.part))}</b> {_e(s.what)}</li>"
                    for s in shown)
    days, n = C.TV_SHIFT_DAYS, len(shifts)
    soonest = all(a is b for a, b in zip(shown, shifts))
    count = (f"{n} {'shift' if n == 1 else 'shifts'} in the next {days} {'day' if days == 1 else 'days'}"
             + (f" · {len(shown)} {'soonest ' if soonest else ''}shown" if n > len(shown) else "")
             ) if n else "Every shift is filled"
    done = _gone_shift(last, now, shifts) if last is not None else ""
    how = how_to_help(shown)
    where = f"<p class='tv-addr'>{_e(home)}</p>" if home and OFFERED_HOW in how else ""
    return (f"<section class='tv-shifts' aria-label='Shifts to pick up'><div class='tv-shifts-head'>"
            f"<h2>Shifts to pick up</h2><p>{_e(count)}</p>{done}"
            + "".join(f"<p class='tv-how'>{_e(line)}</p>" for line in how) + f"{where}</div>"
            f"<ul>{items}</ul></section>")


def _people(label: str, names: list[str]) -> str:
    return f"<span><b>{_e(label)}:</b> {_e(', '.join(names))}</span>" if names else ""


def _short_day(d: date) -> str:
    return f"{d:%a %b} {d.day}"


def _empty(board: tv.Board, source: str = "the ski sheet", now: datetime | None = None,
           loaded_to: date | None = None) -> str:
    """Nothing left today: what comes next ("Next: Tomorrow, Sunday, December 13 · 24 lessons from 9:00 AM"),
    or that nothing does within C.TV_LOOK_AHEAD_DAYS.

    `loaded_to` (real data: the last day Roundup's copy of the source covers, data.source_ends): a day past it
    isn't loaded yet, which is never "no lessons" ("The schedule for Mon Feb 1 isn't loaded yet."), and a look
    ahead that runs past it says where the copy stops."""
    if loaded_to is not None and board.day > loaded_to and not board.total:
        head = f"{source[:1].upper()}{source[1:]} for {_short_day(board.day)} isn't loaded yet."
        return f"<div class='tv-empty'><p class='tv-empty-head'>{ui.keep_together(_e(head))}</p></div>"
    if board.total:
        head = "That's all of today's lessons."
    else:
        head = f"No lessons on {source} today."
    if board.next_day:
        d = board.next_day
        tomorrow = "Tomorrow, " if now is not None and (d - now.date()).days == 1 else ""
        first = f" from {_clock(board.next_first)}" if board.next_first is not None else ""
        nxt = f"<p>Next: <b>{tomorrow}{d:%A, %B} {d.day}</b> · {_e(ui.plural(board.next_count, 'lesson'))}{_e(first)}</p>"
    elif loaded_to is not None and loaded_to < (now.date() if now is not None else board.day) + timedelta(
            days=C.TV_LOOK_AHEAD_DAYS):
        said = f"Nothing on {source} through {_short_day(loaded_to)}; later days aren't loaded yet."
        nxt = f"<p>{ui.keep_together(_e(said))}</p>"
    else:
        days = ui.plural(C.TV_LOOK_AHEAD_DAYS, "day")
        nxt = f"<p>{_e(f'Nothing on {source} in the next {days}.')}</p>"
    return f"<div class='tv-empty'><p class='tv-empty-head'>{_e(head)}</p>{nxt}</div>"


def _day_line(board: tv.Board, now: datetime | None) -> str:
    """'Wednesday, December 16', or once today is over 'Tomorrow · Thursday, December 17'."""
    d = board.day
    text = f"{d:%A, %B} {d.day}"
    if board.ahead:
        tomorrow = now is not None and (d - now.date()).days == 1
        text = f"{'Tomorrow' if tomorrow else 'Next'} · {text}"
    return _e(text)


def _epoch_ms(now: datetime) -> int | None:
    """`now` (Utah's wall time) in milliseconds since 1970, for the clock in the browser; None without a time
    zone database (the clock then keeps the screen's own time)."""
    try:
        from zoneinfo import ZoneInfo
        return int(now.replace(tzinfo=ZoneInfo(C.TIMEZONE)).timestamp() * 1000)
    except Exception:  # noqa: BLE001 - no tz database
        return None


def _tally(lessons: int, trainings: int) -> str:
    """'<b>18</b> lessons · <b>4</b> trainings': trainings counted apart, and a zero left out ('<b>0</b> lessons'
    only when there is nothing at all)."""
    parts = ([f"<b>{lessons}</b> {'lesson' if lessons == 1 else 'lessons'}"] if lessons or not trainings else [])
    if trainings:
        parts.append(f"<b>{trainings}</b> {'training' if trainings == 1 else 'trainings'}")
    return " · ".join(parts)


def _over(lessons: int, trainings: int) -> str:
    """"Today's 5 lessons are over · ", "Today's 4 lessons and 1 training are over · " ('' with nothing today)."""
    said = [ui.plural(n, word) for n, word in ((lessons, "lesson"), (trainings, "training")) if n]
    if not said:
        return ""
    return f"Today's {' and '.join(said)} {'is' if lessons + trainings == 1 else 'are'} over · "


def board_html(board: tv.Board, *, as_of: str, reduce: bool = False, sample: bool = False,
               stale_minutes: float | None = None, per_page: int | None = None,
               page_seconds: int | None = None, now: datetime | None = None, title: str = TITLE,
               source: str = "Ski sheet", shifts: list[tv.Shift] | None = None,
               changes: tv.Changes | None = None, last_change: str = "", home: str = "", note: str = "",
               loaded_to: date | None = None, scope: str = "") -> str:
    """The whole board. Pure, so tests can read exactly what goes on the wall (with no `now`, Utah's clock).
    `changes`: what changed in Roundup while the wall was up (tv.track): rows and shifts marked "Just updated", and
    a line under the header for the newest lesson that left the board (`_gone_line`); `last_change`: "Last change in
    Roundup 6:10 PM"; `home`: the short address of Roundup's Home for the shifts band (`home_address`); `note`: a
    small line under the clock (PRIVATE_NOTE), '' for none; `loaded_to`: with real data, the last day Roundup's copy
    of the source covers (`_empty`); `scope`: a small line under the title (SCOPE_NOTE), '' for none.

    The footer counts lessons and trainings apart ("18 lessons · 4 trainings today"), leaving out a zero.

    The board carries when it was built (data-refreshed-ms, on the same clock as data-now-ms) and how often it
    refreshes (data-refresh-seconds): once three refreshes have been missed, the clock's script puts "Not
    refreshed since 4:25 PM" in place of "Live · refreshed …", so a wall that stopped never claims to be live.

    `per_page`: how much a page holds (tv.pages). By default C.TV_ROWS_PER_PAGE, less one for each band above or
    below the lessons (out of date, what just left the board, no instructor, shifts to pick up) and for the note
    under the clock: each takes about a row's height or more, and without it a plain row's two lines had no air
    above or below them.

    The ski board (`board.ski`, tv.ski_board) has two bands of its own in place of the "no instructor" one: the days
    that need an instructor (red, on top) and the days with lessons requested (a quieter line under it). Each takes
    what its lines take (tv.band_units), and a page keeps C.SKI_TV_MIN_ROWS rows for lessons (tv.ski_bands: the waitlist
    line goes first, then the red band shortens a day at a time)."""
    now = now or data.mountain_now()
    stale = ""
    if stale_minutes:
        hours = stale_minutes / 60
        age = (f"{int(stale_minutes)} minutes" if hours < 2 else f"{hours:.0f} hours" if hours < 48
               else f"{hours / 24:.0f} days")
        stale = (f"<div class='tv-stale' role='note'><span aria-hidden='true'>⚠︎ </span>This board may be out of date: "
                 f"the {source.lower()} behind it is {age} old. Changes since then aren't shown.</div>")
    band = _shifts_band(shifts or [], now, changes=changes, home=home)
    gone = _gone_line(changes, now)
    fixed = sum(1 for x in (stale, gone, band, note) if x)
    if board.ski:
        shown, wait_on = tv.ski_bands(board.days, board.waitlist, fixed)
        needs = _days_band(board.days, shown)
        wait = _wait_band(board.waitlist) if wait_on else ""
        # The lineup's lines are short: its bands take what their lines take, to the sixteenth of a row (tv.band_units).
        taken = fixed + (tv.band_units(tv.red_lines(board.days, shown))
                         + (tv.band_units(tv.wait_lines(board.waitlist)) if wait else 0)) / tv.ROW_UNITS
    else:
        needs, wait = _needs_band(board.needs), ""
        taken = fixed + (1 if needs else 0)
    cap = max(1, per_page or (C.TV_ROWS_PER_PAGE - taken))
    seen = changes.rows if changes else {}
    if board.ski:
        # The ski board's lineup: a page is a grid of sixteenths of a row; a group's heading and each one-line lesson
        # take tv.HEAD_UNITS and tv.LINE_UNITS (tv.lineup_pages), so 12 lessons in 4 groups fit one page.
        screens = tv.lineup_pages(board.rows, cap)
        per, rest_span = round(tv.ROW_UNITS * cap), tv.LINE_UNITS
        drawn = ["".join(_group(g, seen, now) for g in screen) for screen in screens]
        head = ""
    else:
        # Every row two lines tall: a page is a grid of half-rows, each row takes two (span), C.TV_MAX_PAGES at most.
        screens = tv.pages(board.rows, cap)
        per, rest_span = 2 * cap, 2
        drawn = ["".join(_row(r, seen.get(r.event_id), now) for r in rows) for rows in screens]
        head = ("<div class='tv-head' role='row'>"
                + "".join(f"<div class='tv-c' role='columnheader'>{c}</div>" for c in COLUMNS) + "</div>")
    n = len(screens)
    # What didn't fit on the last page, summed up on its last line ("This afternoon: 13 more lessons").
    unshown = tv.left_words(tv.rest(board.rows, screens), _day_word(board, now))
    if unshown:
        drawn[-1] += (f"<div class='tv-rest' role='row' style='grid-row:span {rest_span}'>"
                      f"<div class='tv-c' role='cell'>{ui.keep_together(_e(unshown))}</div></div>")
    if board.rows:
        body = "".join(
            f"<section class='tv-page{' tv-lineup' if board.ski else ''}' role='rowgroup' "
            f"aria-label='Page {i + 1} of {n}'>{part}</section>"
            for i, part in enumerate(drawn))
        table = (f"<div class='tv-table' role='table' aria-label=\"Today's lessons\">{head}"
                 f"<div class='tv-viewport'><div class='tv-track'>{body}</div></div></div>")
    else:
        table = _empty(board, "the ski sheet" if source == "Ski sheet" else "the schedule", now, loaded_to)
    sample_pill = "<span class='tv-sample'>Sample data · invented names</span>" if sample else ""
    counted = _tally(board.total - board.trainings, board.trainings)
    if board.ahead:
        left = _over(board.today_done - board.today_trainings, board.today_trainings) + f"{counted} next"
    else:
        left = f"{counted} today" + (f" · {board.done} done" if board.done else "")
    crew = " ".join(x for x in (_people("On call", board.on_call), _people("Flex", board.flex)) if x)
    pager = ("<div class='tv-pager' aria-hidden='true'><span class='tv-pageno'>Page 1 of "
             f"{n}</span>" + "".join(f"<i class='tv-dot{' on' if i == 0 else ''}'></i>" for i in range(n))
             + "</div>") if n > 1 and board.rows else ""
    which = "next lessons" if board.ahead else "today's lessons"
    # Under the clock: when Roundup last changed (a change made in Roundup shows here within seconds), and
    # with real data when Outlook, Salesforce or the sheet were last read. The invented sample schedule has
    # no such time worth showing (its date would only make a live wall look old).
    changed = f"<small class='tv-changed'>{_e(last_change)}</small>" if last_change else ""
    asof = "" if sample else f"<small>{_e(source)} as of {_e(as_of)}</small>"
    aside = f"<small class='tv-note'>{_e(note)}</small>" if note else ""
    scope_line = f"<small class='tv-scope'>{_e(scope)}</small>" if scope else ""
    # "Live · refreshed 4:25:30 PM": the time changes at every reload. Its words are the script's to change.
    live = (f"<small class='tv-live'><i aria-hidden='true'></i>"
            f"<span class='tv-live-words'>Live · refreshed {_e(_seconds(now))}</span></small>")
    # The server's Utah time, so the clock in the browser keeps it even when the screen's own clock is off; the
    # same time again as when this board was built, which the script measures a missed refresh from.
    ms = _epoch_ms(now)
    clock_at = (f' data-now-ms="{ms}" data-refreshed-ms="{ms}" data-refresh-seconds="{int(C.TV_REFRESH_SECONDS)}"'
                if ms is not None else "")
    return f"""<div class="tv-wrap">
<div class="tv" id="rb-tv"{clock_at} data-reduce="{1 if reduce else 0}"
     data-seconds="{int(page_seconds or C.TV_PAGE_SECONDS)}" style="--tv-units:{per}">
  <header class="tv-top">
    <div class="tv-title"><h1>{_e(title)} <span>· {which}</span></h1>
      <p>{_day_line(board, now)} {sample_pill}</p>{scope_line}</div>
    <div class="tv-clockbox"><time id="tv-clock">{_e(_clock(now))}</time>
      {live}
      {changed}{asof}{aside}</div>
  </header>
  {stale}{gone}{needs}{wait}
  {table}
  {band}
  <footer class="tv-foot"><div>{left}</div><div class="tv-crew">{crew}</div>{pager}</footer>
</div></div>
<script>{_SCRIPT}</script>"""


# The clock ticks every second in Utah time, on the server's clock (data-now-ms: the screen's own clock may be
# off), and catches up with it at every refresh; the same board drawn again (a refresh that failed keeps the last
# one up) keeps the clock it had. Once three refreshes are missed (data-refreshed-ms, data-refresh-seconds), the
# board is marked tv-offline and says "Not refreshed since 4:25 PM" in place of "Live · refreshed …". Pages turn
# every few seconds: a smooth scroll, or a plain step when reduce motion is on. Timers from the previous refresh
# are cleared first, so a refresh never leaves two clocks running.
_SCRIPT = """
(function () {
  var W = window, root = document.getElementById('rb-tv');
  (W.__rbTvTimers || []).forEach(clearInterval); W.__rbTvTimers = [];
  if (!root) return;
  var at = Number(root.dataset.nowMs);
  if (at && W.__rbTvAt !== at) { W.__rbTvAt = at; W.__rbTvSkew = at - Date.now(); }
  var skew = at ? W.__rbTvSkew : 0;
  var clock = root.querySelector('#tv-clock'), words = root.querySelector('.tv-live-words');
  var built = Number(root.dataset.refreshedMs), every = 1000 * Number(root.dataset.refreshSeconds || 15);
  var fmt = new Intl.DateTimeFormat('en-US', {timeZone: 'America/Denver', hour: 'numeric', minute: '2-digit'});
  function tick() {
    var t = Date.now() + skew;
    if (clock) clock.textContent = fmt.format(new Date(t));
    if (built && words && t - built > 3 * every && !root.classList.contains('tv-offline')) {
      root.classList.add('tv-offline');
      words.textContent = 'Not refreshed since ' + fmt.format(new Date(built));
    }
  }
  tick(); W.__rbTvTimers.push(setInterval(tick, 1000));
  var track = root.querySelector('.tv-track'), pages = root.querySelectorAll('.tv-page');
  if (!track || pages.length < 2) return;
  var reduce = root.dataset.reduce === '1' || W.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce) root.classList.add('tv-reduce');
  var label = root.querySelector('.tv-pageno'), dots = root.querySelectorAll('.tv-dot');
  function show(n) {
    var i = n % pages.length; W.__rbTvPage = i;
    track.style.transform = 'translateY(' + (-pages[i].offsetTop) + 'px)';
    if (label) label.textContent = 'Page ' + (i + 1) + ' of ' + pages.length;
    dots.forEach(function (d, k) { d.classList.toggle('on', k === i); });
  }
  show(W.__rbTvPage || 0);
  W.__rbTvTimers.push(setInterval(function () { show((W.__rbTvPage || 0) + 1); },
                                  1000 * Number(root.dataset.seconds || 12)));
})();
"""


# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------
def page_css(kiosk: bool) -> str:
    """Hide everything but the board. On the TV (kiosk) that includes the top bar; in the Display role
    the top bar stays, since the sidebar (View as) opens from it. On the TV it also includes Streamlit's own boxes
    (stDialog): with the server out of reach Streamlit puts a "Connection error" box over the middle of the board
    that nobody at a wall can close, while the board itself says "Not refreshed since 4:25 PM" under the clock,
    and the box goes once the board is back. These styles carry ui.CALM: where the top bar stays (the Display
    role), no barn cat runs along it while the board refreshes, only the thin, still line other pages show with
    less motion. Either way the top bar's clock (#rb-brand .rb-now) is hidden: one clock on the screen, the board's."""
    hide = ("header[data-testid='stHeader'], [data-testid='stSidebar'], [data-testid='stSidebarCollapsedControl'], "
            "[data-testid='stExpandSidebarButton'], [data-testid='stDecoration'], [data-testid='stStatusWidget'], "
            "[data-testid='stToolbar'], [data-testid='stDialog'], .rb-skip, ") if kiosk else ""
    top = "0px" if kiosk else "calc(var(--rb-bar, 68px) + 0.5rem)"
    return f"""<style class="{ui.CALM}">
{hide}[data-testid="stTopNavSection"], [data-testid="stNavSectionHeader"] {{ display: none !important; }}
/* One clock: the board's own. The top bar's time and weather (brand.now_html) stay off a board page. */
#rb-brand .rb-now {{ display: none !important; }}
/* A wall doesn't flicker: no "loading" note and no dimming while the board refreshes itself. */
.stApp [data-testid="stSpinner"] {{ display: none !important; }}
.stApp [data-stale="true"], .stApp .stale-element {{ opacity: 1 !important; transition: none !important; }}
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{ background: #00213A !important; }}
/* The board never scrolls, so it takes the scroll bar's room too (the other pages keep it, ui._frame_css). */
[data-testid="stMain"] {{ scrollbar-gutter: auto !important; }}
.block-container, [data-testid="stMainBlockContainer"] {{ padding: {top} 0 0 0 !important; max-width: none !important; }}
[data-testid="stMainBlockContainer"] > div {{ gap: 0 !important; }}
.tv-wrap {{ container-type: inline-size; width: 100%; }}
/* Text scales with the board's own width (cqw) and height (the screen's, less the top bar where it stays): 33px on
   a 1920x1080 TV, and the same proportions under the top bar in "View as: Display". */
.tv {{ --fs: clamp(16px, min(1.75cqw, calc((100vh - {top}) * .031)), 72px); --navy: {C.NAVY}; --deep: #00213A; --ink: #FFFFFF;
  --muted: #C9D6E3; --line: rgba(255,255,255,.22); --accent: {C.ORANGE}; --green: {C.GREEN};
  --red: {RED};
  font-size: var(--fs); color: var(--ink); background: var(--deep); height: calc(100vh - {top});
  display: flex; flex-direction: column; overflow: hidden; font-family: "Source Sans Pro", "Segoe UI", sans-serif;
  line-height: 1.15; cursor: default; user-select: none; }}
.tv * {{ box-sizing: border-box; }}
.tv-top {{ display: flex; justify-content: space-between; align-items: center; background: var(--navy);
  padding: .45em 1em; border-bottom: 4px solid var(--accent); }}
.tv-top h1 {{ font-size: 1.45em; margin: 0; padding: 0; color: #FFFFFF; font-weight: 700; line-height: 1.1; }}
.tv-top h1 span {{ font-weight: 400; color: var(--muted); }}
.tv-top p {{ margin: .1em 0 0; font-size: .8em; color: var(--muted); }}
/* One box that moves to the next line whole, never split in two at a narrow width. */
.tv-sample {{ display: inline-block; margin-left: .8em; padding: .05em .5em; border: 2px solid var(--muted);
  border-radius: .3em; font-size: .8em; color: #FFFFFF; }}
.tv-clockbox {{ text-align: right; }}
.tv-clockbox time {{ display: block; font-size: 1.9em; font-weight: 700; font-variant-numeric: tabular-nums;
  line-height: 1; }}
.tv-clockbox small {{ display: block; font-size: .6em; color: var(--muted); }}
/* "Live · refreshed 4:25:30 PM": the time changes at every reload, and a soft pulse says it is on. */
.tv-clockbox .tv-live {{ color: #FFFFFF; font-variant-numeric: tabular-nums; margin: .15em 0 .05em; }}
.tv-live i {{ display: inline-block; width: .6em; height: .6em; border-radius: 50%; background: #8FC46A;
  margin-right: .4em; vertical-align: .05em; animation: tv-pulse 2.4s ease-in-out infinite; }}
@keyframes tv-pulse {{ 0%, 100% {{ box-shadow: 0 0 0 0 rgba(143,196,106,.7); }}
  60% {{ box-shadow: 0 0 0 .45em rgba(143,196,106,0); }} }}
.tv-reduce .tv-live i {{ animation: none; }}
@media (prefers-reduced-motion: reduce) {{ .tv-live i {{ animation: none; }} }}
/* Stopped refreshing (the script marks it): "Not refreshed since 4:25 PM" in words, navy on white so it reads from
   across the room, and no pulse saying it's on. */
.tv-offline .tv-live i {{ display: none; }}
.tv-offline .tv-clockbox .tv-live {{ display: inline-block; background: #FFFFFF; color: #00213A; font-weight: 700;
  padding: .05em .45em; border-radius: .25em; }}
/* A note under the clock (a copy where each visitor has their own sample) wraps in a column of its own. */
.tv-clockbox .tv-note {{ max-width: 24em; margin: .25em 0 0 auto; white-space: normal; }}
.tv-stale {{ background: #FFFFFF; color: #00213A; font-weight: 700; padding: .3em 1em; font-size: .8em;
  border-left: .45em solid var(--muted); }}  /* old data isn't people short: never the orange */
/* The address named no program Roundup knows: a small line under the day says the board shows every program. */
.tv-top .tv-scope {{ display: block; margin: .15em 0 0; font-size: .6em; color: var(--muted); }}
/* What just left the board ("↻ Cancelled: 2:00 PM Ski lesson · A.B."): one quiet line under the header, white on
   navy with a white edge, in words (never color alone). It wraps rather than run off a narrow board. */
.tv-gone {{ margin: 0; padding: .25em 1em; font-size: .8em; font-weight: 700; line-height: 1.2; color: #FFFFFF;
  background: var(--navy); border-left: .45em solid #FFFFFF; }}
/* No instructor: the one red on the wall (roundup/theme.py), pinned above the list. White on red is 6.5:1. */
/* One line: the heading and its list side by side, never the list under the heading; its items hold tv.NEEDS_CHARS
   (tv.needs_fit), and on a screen narrower than 16:9 they wrap inside the list's own column, each item whole. */
.tv-needs {{ background: var(--red); color: #FFFFFF; padding: .4em 1em .45em; border-left: .45em solid #FFFFFF;
  display: flex; align-items: baseline; gap: 1em; flex-wrap: nowrap; }}
.tv-needs h2 {{ font-size: 1em; margin: 0; padding: 0; color: #FFFFFF; font-weight: 800; white-space: nowrap;
  flex: none; }}
.tv-needs ul {{ display: flex; flex-wrap: wrap; gap: .25em 1.2em; margin: 0; padding: 0; list-style: none; font-size: .85em;
  min-width: 0; flex: 1 1 auto; }}
.tv-needs li {{ white-space: nowrap; }}
.tv-needs li b {{ font-variant-numeric: tabular-nums; }}
/* The ski board's days that need an instructor: the same red, its heading beside one line a day, then "+ N more
   days" (tv.red_lines counts them, tv.DAY_CHARS to a line). Its lines are the board's body size, at least 32 px on
   the TV: what they say is the band. */
.tv-days {{ background: var(--red); color: #FFFFFF; padding: .35em 1em .4em; border-left: .45em solid #FFFFFF;
  display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: .1em 1.2em; align-items: baseline; }}
.tv-days h2 {{ font-size: 1em; margin: 0; padding: 0; color: #FFFFFF; font-weight: 800; white-space: nowrap;
  line-height: 1.15; }}
.tv-days ul {{ margin: 0; padding: 0; list-style: none; font-size: 1em; font-weight: 600; line-height: 1.2;
  grid-column: 2; grid-row: 1 / span 3; }}
/* "+ 8 more days" under the heading, so it takes no line of the band's own. */
.tv-days .tv-more {{ grid-column: 1; grid-row: 2; margin: 0; font-size: 1em; font-weight: 400; line-height: 1.2; }}
/* Under it, quieter: the days with lessons requested, a day never split across two lines. */
.tv-wait {{ background: var(--navy); color: #FFFFFF; padding: .3em 1em; border-left: .45em solid var(--muted);
  font-size: .8em; line-height: 1.2; }}
.tv-wait span {{ white-space: nowrap; }}
/* Shifts to pick up, along the bottom: white so it reads as an ask, a green edge (an offer to help, not an
   alarm); each need says itself in words, red with "✕" for nobody to teach or run it, orange with "!" for
   volunteer spots. */
.tv-shifts {{ background: #FFFFFF; color: #00213A; padding: .4em 1em; border-left: .45em solid var(--green);
  display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: .2em 1.6em; align-items: center; }}
.tv-shifts h2 {{ font-size: .85em; margin: 0; padding: 0; color: #00213A; font-weight: 800; white-space: nowrap; }}
.tv-shifts-head p {{ margin: .1em 0 0; font-size: .6em; color: #3D4450; white-space: nowrap; }}
.tv-shifts-head .tv-how {{ color: #00213A; font-weight: 700; }}
/* Roundup's Home, to type into a phone: navy on white (11:1), a size up from the lines around it. */
.tv-shifts-head .tv-addr {{ color: {C.NAVY}; font-weight: 800; font-size: .72em; letter-spacing: .01em; }}
/* The soonest few, two to a line, so the band stays short and the lessons keep their room. Each leads with what
   it needs, then when and what; a long one takes a second line, so nothing on it is ever cut off. */
.tv-shifts ul {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .25em 1.6em; margin: 0;
  padding: 0; list-style: none; font-size: .74em; }}
.tv-shifts li {{ display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden;
  padding-bottom: .15em; margin-bottom: -.15em; }}
.tv-shifts li.tv-tagged {{ -webkit-line-clamp: 3; }}
.tv-shifts li b {{ font-variant-numeric: tabular-nums; white-space: nowrap; }}
.tv-want {{ display: inline-block; padding: 0 .4em; border-radius: .25em; font-weight: 700; white-space: nowrap;
  font-size: .86em; background: {NEEDS_FILL}; color: {NEEDS_INK}; border: 2px solid {NEEDS_LINE}; }}
.tv-want.is-red {{ background: var(--red); color: #FFFFFF; border-color: var(--red); }}
/* Offered in Roundup: the people asked pick it up on Home. Navy words in a navy box (never color alone; dashed is a
   conflict's alone). */
.tv-offered {{ display: inline-block; padding: 0 .4em; border-radius: .25em; font-weight: 700; white-space: nowrap;
  font-size: .86em; background: #FFFFFF; color: #003C69; border: 2px solid #003C69; }}
/* Changed in Roundup a moment ago: "↻ Just updated" in words (never color alone): navy on the white band,
   white on the navy wall, navy again on a white or pink row. It flashes a green edge once when it lands
   (not with reduce motion); "✓ Just filled" says a shift left the band because someone took it. */
.tv-upd {{ display: inline-block; padding: 0 .4em; border-radius: .25em; font-weight: 800; white-space: nowrap;
  font-size: .86em; background: #00213A; color: #FFFFFF; border: 2px solid #00213A; }}
.tv-eyebrow .tv-upd {{ background: #FFFFFF; color: #00213A; border-color: #FFFFFF; margin-left: 0; }}
.tv-row.is-next .tv-eyebrow .tv-upd, .tv-row.needs .tv-eyebrow .tv-upd {{ background: #00213A; color: #FFFFFF;
  border-color: #00213A; }}
.tv-shifts-head .tv-filled {{ color: #2F4A12; font-weight: 800; font-size: .66em; }}
/* A shift that left the band for another reason ("↻ Cancelled", "↻ Moved", "↻ No longer needed"): navy words. A
   long one wraps under the count rather than widen it and squeeze the shifts beside it. */
.tv-shifts-head .tv-left {{ color: #00213A; font-weight: 800; font-size: .66em; }}
.tv-shifts-head .tv-filled, .tv-shifts-head .tv-left {{ white-space: normal; max-width: 30em; }}
.tv-clockbox .tv-changed {{ color: #FFFFFF; }}
.tv-row.is-fresh, .tv-shifts li.is-fresh, .tv-filled.is-fresh, .tv-left.is-fresh, .tv-gone.is-fresh {{
  animation: tv-flash 2.6s ease-out 1; }}
@keyframes tv-flash {{ 0%, 40% {{ box-shadow: inset 0 0 0 .22em #8FC46A; }}
  100% {{ box-shadow: inset 0 0 0 .22em rgba(143,196,106,0); }} }}
.tv-reduce .is-fresh {{ animation: none !important; }}
@media (prefers-reduced-motion: reduce) {{ .tv .is-fresh {{ animation: none !important; }} }}
.tv-table {{ flex: 1; display: flex; flex-direction: column; min-height: 0; padding: 0 1em; }}
.tv-head, .tv-row {{ display: grid; grid-template-columns: 12% 30% 26% 14% 18%; align-items: center; }}
.tv-head {{ font-size: .62em; text-transform: uppercase; letter-spacing: .08em; color: var(--muted);
  border-bottom: 2px solid var(--line); padding: .55em 0 .35em; }}
.tv-c {{ padding: 0 .4em; min-width: 0; overflow: hidden; text-overflow: ellipsis; }}
/* A cell cuts off what runs past it sideways; a little room above and below its lines keeps the tail of a
   "g" or a "y" whole (the lines are set tighter than the letters are tall). */
.tv-row .tv-c {{ padding-top: .15em; padding-bottom: .15em; }}
.tv-viewport {{ flex: 1; overflow: hidden; position: relative; min-height: 0; }}
.tv-track {{ height: 100%; transition: transform .9s cubic-bezier(.3,.7,.3,1); }}
.tv-reduce .tv-track {{ transition: none; }}
@media (prefers-reduced-motion: reduce) {{ .tv-track {{ transition: none; }} }}
/* A page is a grid of half-rows (each lesson row spans two, span()), or on the ski board's lineup of sixteenths of a
   row (tv.lineup_pages); a row never draws past its own box onto the next. */
.tv-page {{ height: 100%; display: grid; grid-template-rows: repeat(var(--tv-units), minmax(0, 1fr)); }}
/* A plain row is two lines (the program over the lesson, or a time over its end): set a little tighter than
   the board's text, so they keep some air above and below inside the row. */
.tv-row {{ border-bottom: 1px solid var(--line); border-left: .3em solid transparent; overflow: hidden;
  line-height: 1.1; }}
.tv-row small {{ display: block; font-size: .62em; color: var(--muted); margin-top: .1em; }}
.tv-time b {{ font-variant-numeric: tabular-nums; white-space: nowrap; }}
.tv-lesson {{ font-weight: 600; }}
/* The lesson's name; a long one a step smaller (tv.long_name), so every row stays two lines tall. */
.tv-name {{ display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden;
  padding-bottom: .15em; margin-bottom: -.15em; }}
.tv-name.tv-long {{ font-size: .8em; line-height: 1.05; }}
/* Where no instructor is listed, the staffing in words ("School group, own staff", "? Staffing unknown"). */
.tv-staffing {{ color: var(--muted); font-weight: 600; }}
.tv-row.is-next .tv-staffing, .tv-row.needs .tv-staffing {{ color: #3D4450; }}
/* The last page's last line: what didn't fit ("This afternoon: 13 more lessons"), quiet, in words. */
.tv-rest {{ display: flex; align-items: center; border-top: 2px dashed var(--line); color: var(--muted);
  font-size: .8em; font-weight: 700; overflow: hidden; }}
.tv-rest .tv-c {{ overflow: visible; white-space: normal; }}
/* The ski board's lineup, as a ski school's lineup board: a heading per start and meeting place ("9:00 AM ·
   Canyons"), then a line a lesson (its type, who teaches it, the rider's initials). */
.tv-group {{ display: flex; align-items: flex-end; font-size: .72em; font-weight: 800; color: #FFFFFF;
  letter-spacing: .02em; border-bottom: 2px solid var(--muted); overflow: hidden; }}
.tv-group .tv-c {{ padding: 0 .55em .12em; overflow: visible; white-space: normal; line-height: 1.1; }}
.tv-group .tv-tag {{ margin-left: .6em; }}
.tv-group .tv-offsite {{ margin: 0 0 0 .4em; }}
.tv-group.needs {{ background: var(--red); border-bottom-color: var(--red); }}
.tv-row.tv-line {{ grid-template-columns: 34% 44% 22%; font-size: .95em; line-height: 1.1; }}
.tv-row.tv-line .tv-c {{ padding-top: .05em; padding-bottom: .05em; white-space: nowrap; }}
.tv-row.tv-line .tv-lesson {{ font-weight: 600; }}
.tv-row.tv-line .tv-who {{ font-size: 1em; }}
/* Above the lesson: its program (in words, with its calendar's color as a dot) and its state. */
.tv-eyebrow {{ display: flex; align-items: center; gap: .7em; font-size: .6em; line-height: 1.1;
  margin-bottom: .1em; white-space: nowrap; }}
.tv-eyebrow .tv-tag {{ margin-left: 0; font-size: .92em; line-height: 1; padding: .08em .45em; }}
.tv-prog {{ display: inline-flex; align-items: center; gap: .4em; font-weight: 700; letter-spacing: .02em;
  color: var(--muted); }}
.tv-prog i {{ width: .85em; height: .85em; border-radius: 50%; display: inline-block;
  box-shadow: 0 0 0 2px rgba(255,255,255,.55); }}
.tv-row.is-next .tv-prog {{ color: #3D4450; }}
.tv-row.needs .tv-prog {{ color: #5C1F1A; }}
/* Short of volunteers or a horse: the app's "needs people" orange, with "!" and words. */
.tv-row.short:not(.needs) {{ border-left-color: {NEEDS_EDGE}; }}
.tv-row .tv-short {{ color: {NEEDS_MARK}; font-weight: 700; }}
.tv-row.is-next .tv-short, .tv-row.needs .tv-short {{ color: {NEEDS_INK}; }}
.tv-tag {{ display: inline-block; margin-left: .5em; font-size: .55em; font-weight: 700; padding: .12em .45em;
  border: 2px solid currentColor; border-radius: .3em; vertical-align: middle; text-transform: uppercase;
  letter-spacing: .05em; }}
.tv-row.is-next {{ background: #FFFFFF; color: #00213A; border-left-color: var(--green); }}
/* A white or pink row keeps a line under it that shows on it, so two such rows never run together. */
.tv-row.is-next, .tv-row.needs {{ border-bottom-color: rgba(0,33,58,.2); }}
.tv-row.is-next small, .tv-row.is-next .tv-home {{ color: #3D4450; }}
.tv-row.is-now .tv-time b::before {{ content: "● "; color: var(--green); }}
.tv-row.needs {{ border-left-color: var(--red); background: #FDE8E7; color: #3B0A06; }}
.tv-row.needs small, .tv-row.needs .tv-home, .tv-row.needs .tv-prog {{ color: #5C1F1A; }}
.tv-noinst {{ display: inline-block; background: var(--red); color: #FFFFFF; font-weight: 800; padding: .05em .45em;
  border-radius: .25em; white-space: nowrap; }}
.tv-home {{ color: var(--muted); }}
.tv-offsite {{ display: inline-block; font-size: .75em; font-weight: 700; padding: .1em .4em; margin-right: .3em;
  border: 2px solid currentColor; border-radius: .3em; text-transform: uppercase; vertical-align: middle;
  letter-spacing: .05em; }}
/* Who it's for and where, in smaller type: two lines of it fit a plain row (tv.weight counts any more). */
.tv-who, .tv-where {{ font-size: .8em; }}
.tv-where {{ font-weight: 600; }}
.tv-empty {{ flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
  text-align: center; }}
.tv-empty .tv-empty-head {{ font-size: 1.4em; font-weight: 700; margin: 0 0 .4em; }}
/* The board's size, not the app's paragraph size, so "Next: ..." reads from across the room. */
.tv-empty p {{ margin: 0; color: var(--muted); font-size: 1em; }}
.tv-empty p b {{ color: #FFFFFF; }}
.tv-foot {{ display: flex; align-items: center; gap: 1.2em; padding: .35em 1em; background: var(--navy);
  font-size: .72em; color: var(--muted); }}
.tv-foot b {{ color: #FFFFFF; }}
.tv-crew {{ flex: 1; display: flex; gap: 1.2em; flex-wrap: wrap; }}
.tv-pager {{ display: flex; align-items: center; gap: .35em; white-space: nowrap; }}
.tv-pageno {{ margin-right: .3em; }}
.tv-dot {{ width: .55em; height: .55em; border-radius: 50%; border: 2px solid var(--muted); display: inline-block; }}
.tv-dot.on {{ background: #FFFFFF; border-color: #FFFFFF; }}
/* Narrower than a TV (a phone or a small window): every lesson in one list, no paging. */
@container (max-width: 800px) {{
  .tv {{ --fs: 17px; height: auto; overflow: visible; }}
  /* Nothing left to show: the board still fills the screen, as on a TV, so its message has room above and below
     and the line of totals sits at the bottom, not part-way down an empty screen. */
  .tv:has(> .tv-empty) {{ min-height: calc(100vh - {top}); }}
  .tv-empty {{ padding: 3em 1em; }}
  .tv-top {{ flex-wrap: wrap; gap: .4em; }}
  .tv-sample {{ display: block; width: fit-content; margin: .3em 0 0; }}
  .tv-head {{ display: none; }}
  .tv-viewport {{ overflow: visible; }}
  .tv-track {{ transform: none !important; }}
  .tv-page {{ height: auto; display: block; }}
  .tv-row {{ grid-template-columns: 6em 1fr; grid-template-areas: "time lesson" "time inst" "time who" "time where";
    padding: .5em 0; }}
  .tv-name {{ white-space: normal; }}
  .tv-eyebrow {{ flex-wrap: wrap; row-gap: .25em; }}
  .tv-time {{ grid-area: time; align-self: start; }} .tv-lesson {{ grid-area: lesson; }} .tv-inst {{ grid-area: inst; }}
  .tv-who {{ grid-area: who; }} .tv-where {{ grid-area: where; }}
  .tv-who, .tv-where {{ font-size: 1em; }}
  /* The instructors' cell as wide as what it says ("✕ Needs an instructor" stays whole), whom it is for beside it. */
  .tv-row.tv-line {{ grid-template-columns: auto minmax(0, 1fr); column-gap: .8em; grid-template-areas: "lesson lesson"
    "inst who"; padding: .3em 0; }}
  .tv-row.tv-line .tv-c {{ white-space: normal; }}
  .tv-group {{ padding: .6em 0 .1em; }}
  .tv-pager {{ display: none; }}
  .tv-shifts, .tv-shifts ul, .tv-days {{ grid-template-columns: minmax(0, 1fr); }}
  .tv-days h2 {{ white-space: normal; }}
  .tv-days ul, .tv-days .tv-more {{ grid-column: 1; grid-row: auto; }}
  .tv-shifts li, .tv-name {{ display: block; overflow: visible; }}
  .tv-shifts-head p {{ white-space: normal; }}
}}
</style>"""


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _reduce() -> bool:
    return bool(ui.settings().motion) or st.query_params.get("motion") == "reduce"


def board_title(departments: list[str] | None) -> str:
    """'Every program', 'Ski & Snowboard', 'Equestrian and Recreation', or 'Equestrian, Recreation and 2 more'
    (ui.programs_phrase)."""
    if not departments:
        return EVERY
    return ui.programs_phrase(list(departments), limit=2)


@dataclass
class Wall:
    """One refresh of a board (`wall`): what it shows, the picture tv.track keeps for the next refresh, and the
    HTML that goes on the wall. `unmatched`: on the ski board, {day: {campaign title: (offerings, booked)}} for
    today and the day it shows: Salesforce's ski lesson offerings with bookings and no lesson on the sheet
    (tv.unmatched_offerings), never on the wall, only in the log (`note_unmatched`)."""
    board: tv.Board
    shifts: list[tv.Shift]
    changes: tv.Changes
    picture: dict
    html: str
    unmatched: dict = field(default_factory=dict)


def wall(snap, plans, now: datetime, *, ski: bool = False, departments: list[str] | None = None,
         seen: dict | None = None, last_change: str = "", reduce: bool = False, home: str = "",
         note: str = "", store_key=None, scope: str = "") -> Wall:
    """The board at `now` (Utah's wall time) from `snap`, the schedule with Roundup's published plans in it
    (ui.load_planned), and `plans`, for the shifts a program manager offered in Roundup. `ski`: the Ski &
    Snowboard board, the ski sheet's lessons only (tv.ski_board): never the department's other bookings, and no
    "Shifts to pick up" band; otherwise every program, or `departments`, with the ski team's front- and
    back-of-house shifts still short on the band (counted, from snap.ski_volunteers). `seen`: the picture the last
    refresh kept (tv.track), None the first time; `store_key`: which of Roundup's stores the plans came from (a new
    one, the sample started over, is a first look: nothing marked); `last_change`, `home`, `note` and `scope` as
    board_html has them. With real data, a day past where Roundup's copy stops says it isn't loaded yet.

    Pure: it reads `snap` and changes nothing in it (it is the snapshot every page shares, and every frame in it
    comes through as it was), so a test can build exactly what goes on the wall."""
    unmatched: dict = {}
    on_sheet: set[str] | None = None
    if ski:
        board = tv.ski_board(snap.events, snap.staff, now, getattr(snap, "ski_rows", None))
        stamp, source, stale_from = snap.ski_imported_at or snap.refreshed_at, "Ski sheet", snap.ski_imported_at
        shifts: list[tv.Shift] = []
        # Salesforce's lessons the board doesn't show, today and on the day it shows (today's are the ones a missing
        # sheet day leaves out when the board has moved on to the next day with lessons): for the log only.
        for day in dict.fromkeys((now.date(), board.day)):
            found = tv.unmatched_offerings(snap.events, day)
            if found:
                unmatched[day] = found
    else:
        # Only names on the horse roster are shown, as horses (with Roundup's own roster additions in it).
        board = tv.board_for(snap.events, snap.staff, now, list(departments or []) or None,
                             horses=tv.horse_names(snap.resources))
        stamp, source, stale_from = snap.refreshed_at, "Schedule", snap.refreshed_at
        # The board's own rows already say what each still needs ("! Needs 1 more staff", "No instructor"), so the
        # band lists the rest: duties planned in Roundup and the coming days. Shifts a program manager offered in
        # Roundup say so (read from the store, nothing written; never who was asked or who took one). One taken
        # is filled in the plans, so it leaves the band at the next reload.
        vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"]) if not snap.staff.empty else set()
        sheet = getattr(snap, "ski_volunteers", None)  # None when the ski volunteer sheet isn't imported
        shifts = tv.open_shifts(snap.events, now, departments=list(departments or []) or None,
                                skip={r.event_id for r in board.rows}, offered=offers.open_event_ids(plans),
                                volunteer_ids=vols, ski_volunteers=sheet)
        on_sheet = tv.ski_shift_ids(sheet, now)
    picture, changes = tv.track(seen, board, shifts, snap.events, now, hidden_of=tv.folded_in(snap.events),
                                store_key=store_key, on_sheet=on_sheet)
    # Real data stops where its copy does: past it, a day isn't loaded yet (never "no lessons").
    loaded_to = data.source_ends(snap).get("ski" if ski else "outlook") if snap.mode == "real" else None
    page = board_html(board, as_of=ui.fmt_stamp(stamp), reduce=reduce, sample=snap.mode == "sample",
                      stale_minutes=tv.stale(stale_from, now, snap.mode), now=now,
                      title=TITLE if ski else board_title(list(departments or [])), source=source,
                      shifts=shifts, changes=changes, last_change=last_change, home=home, note=note,
                      loaded_to=loaded_to, scope="" if ski else scope)
    return Wall(board, shifts, changes, picture, page, unmatched)


def note_unmatched(unmatched: dict, last=None):
    """Log the ski board's Salesforce lesson offerings with bookings and no lesson on the sheet (Wall.unmatched), one
    line a day: counts by campaign title, never a name, and only when they differ from `last` (what this wall logged
    before), so a wall refreshing every few seconds says it once. A warning, so the server's log keeps it with no
    logging set up (the sheet may be missing that day). Returns what to keep as `last`."""
    mark = tuple((str(day), tuple(sorted(found.items()))) for day, found in sorted(unmatched.items())) or None
    if mark is not None and mark != last:
        for day, found in sorted(unmatched.items()):
            said = "; ".join(f"{title}: {n} {'offering' if n == 1 else 'offerings'}, {booked} booked"
                             for title, (n, booked) in sorted(found.items()))
            _LOG.warning("Ski TV board, %s: Salesforce has ski lessons booked with no lesson on the ski sheet, not "
                         "shown (%s).", day, said)
    return mark


def _follow_new_code() -> None:
    """New code on disk (a pull from GitHub): rerun the whole app once, so app.py loads it (roundup/code_reload.py)
    and the board runs it from then on. A fragment reruns without app.py, so without this a wall left up would keep
    the code, and the shared sample store, it was opened with. The new code must be the same at two refreshes in a
    row first, so a pull still writing its files is never loaded half done (an error on a wall nobody reloads
    would stay up); then once for each new stamp, so code that can't load never sets it going round."""
    if not code_reload.stale(_LOADED):
        return
    mark = hash(code_reload.code_stamp())
    if st.session_state.get(RELOAD_KEY) == mark:
        return
    if st.session_state.get(NEW_CODE_KEY) != mark:  # first seen at this refresh: look again at the next
        st.session_state[NEW_CODE_KEY] = mark
        return
    st.session_state[RELOAD_KEY] = mark
    st.rerun(scope="app")


def _refresh(mode: str, reduce: bool, departments: tuple[str, ...] | None, ski: bool, kiosk: bool,
             scope: str = "") -> str:
    """One refresh: the schedule and Roundup's store read again (one store for both), the picture kept for the
    next refresh (with which store it read: a new one, the sample started over, marks nothing). Returns the board's
    HTML."""
    db = ui.open_store(mode)
    snap, _, _, plans = ui.load_planned(mode, C.DISPLAY_ROLE, db)
    real_now = now = data.mountain_now()
    if snap.mode == "sample":
        # The sample follows today (roundup/sampleshift.py), so this changes nothing unless its world
        # couldn't be written or ROUNDUP_SAMPLE_FOLLOWS_TODAY is off: then the wall shows the day Home shows,
        # at Utah's time of day.
        day = data.app_today(snap.events, snap.mode, snap.window)
        if day != now.date():
            now = datetime.combine(day, now.time())
    # What changed since the wall's last reload (kept for this browser between reloads, and while "View as"
    # is on another role, so a change made there is marked when the wall comes back).
    key = f"_tv_seen:{snap.mode}:{int(ski)}:{TITLE if ski else ','.join(departments or ())}"
    # A TV is a browser of its own: where each visitor has their own sample, nothing changed elsewhere reaches it.
    private = kiosk and snap.mode == "sample" and C.DEMO_STORE == "private"
    shown = wall(snap, plans, now, ski=ski, departments=list(departments or []) or None,
                 seen=st.session_state.get(key), last_change=change_words(db.last_change(), real_now),
                 reduce=reduce, note=PRIVATE_NOTE if private else "", store_key=id(db), scope=scope,
                 home=home_address(_host() if shows_own_address(snap.mode) else "",
                                   st.get_option("server.baseUrlPath") or "", C.TV_HOME_ADDRESS))
    st.session_state[key] = shown.picture
    if ski:
        logged = f"_tv_unmatched:{snap.mode}"
        st.session_state[logged] = note_unmatched(shown.unmatched, st.session_state.get(logged))
    return shown.html


@st.fragment(run_every=C.TV_REFRESH_SECONDS)
def _live_board(mode: str, reduce: bool, departments: tuple[str, ...] | None, ski: bool,
                kiosk: bool = False, scope: str = "") -> None:
    """Reloads the schedule, with Roundup's published plans, every C.TV_REFRESH_SECONDS (only this part
    of the page reruns). Drafts never reach the wall. Always now, on Utah's clock: a day in the address
    (`?day=`, which the app's pages share) never moves the wall to another day.

    It stays up. New code on disk reruns the whole app once first (`_follow_new_code`). A refresh that fails
    draws the last board again, and the log says only what kind of error it was (never its message, which may
    quote the data); its clock's script says "Not refreshed since …" once three refreshes are missed. With no
    board drawn yet, the error shows as it would on any page."""
    _follow_new_code()
    last = f"_tv_last_html:{mode}:{int(ski)}:{','.join(departments or ())}"
    try:
        page = _refresh(mode, reduce, departments, ski, kiosk, scope)
    except Exception as exc:  # noqa: BLE001 - whatever failed, the wall keeps the board it had
        if last not in st.session_state:
            raise
        _LOG.warning("The TV board couldn't refresh (%s), so it shows the last board it drew.", type(exc).__name__)
        page = st.session_state[last]
    else:
        st.session_state[last] = page
    st.html(page, unsafe_allow_javascript=True)


def shows_own_address(mode: str, sign_in: str | None = None) -> bool:
    """Whether the band may give the address the board is open at: with invented data, or with sign-in on
    (roundup/auth.py). A copy with real data and no sign-in must not advertise its address on a lobby
    screen (anyone typing it would get Roundup with no login): there only C.TV_HOME_ADDRESS is shown."""
    return mode == "sample" or (sign_in or auth.auth_mode()) == auth.AZURE


def _local(name: str) -> bool:
    """This computer's own address, or one only the local network has: a phone walking past can't open it."""
    name = name.strip("[]")
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_link_local or ip.is_unspecified


def home_address(host: str, base: str = "", setting: str = "") -> str:
    """The short address of Roundup's Home for the shifts band: 'roundup.example.org/home'. The setting
    (C.TV_HOME_ADDRESS) when there is one; else the address the board itself is open at, plus "/home"
    (app.py's page for Home), after Streamlit's base path `base` when it has one. '' on this computer's
    own address."""
    if setting.strip():
        return re.sub(r"^https?://", "", setting.strip(), flags=re.I).rstrip("/")
    host = str(host or "").strip().lower()
    name = host.split("]")[0] + "]" if host.startswith("[") else host.split(":")[0]
    if not name or _local(name):
        return ""
    path = "/".join(p for p in str(base or "").split("/") if p)
    return f"{host}/{path}/home" if path else f"{host}/home"


def _host() -> str:
    """The address the board was opened at ('' when Streamlit can't say, as in tests)."""
    try:
        return str(st.context.headers.get("host", "") or "")
    except Exception:
        return ""


def change_words(at: str, now: datetime) -> str:
    """'Last change in Roundup 6:10 PM' when something was written in Roundup today (Utah time), else '' (a line
    saying nothing changed is noise on a two-second glance)."""
    try:
        when = datetime.fromisoformat(str(at))
    except ValueError:
        when = None
    if when is None or when.date() != now.date():
        return ""
    return f"Last change in Roundup {_clock(when)}"


def scope_note(asked: str, departments: list[str] | None) -> str:
    """SCOPE_NOTE when the address asks for programs (`?programs=`, `asked`) and none of them is one Roundup knows,
    so the board shows every program; else ''."""
    return SCOPE_NOTE if str(asked or "").strip(" ,") and not departments else ""


def render(mode: str, kiosk: bool, departments: list[str] | None = None, ski: bool = False) -> None:
    """`ski`: the Ski & Snowboard board from the ski sheet. Otherwise every program, or `departments`; on a TV whose
    address names no program Roundup knows, every program, saying so in small type (`scope_note`)."""
    st.html(page_css(kiosk))
    scope = scope_note(st.query_params.get("programs", ""), departments) if kiosk and not ski else ""
    _live_board(mode, _reduce(), tuple(departments) if departments else None, ski, kiosk, scope)

# ---------------------------------------------------------------------------
# Setting up a screen ("View as: Display (TV board)")
# ---------------------------------------------------------------------------
LOBBY_BUTTON, SKI_BUTTON = "Open the lobby board", "Open the ski board"
CHOOSER_TIP = "Open it in the TV's browser and press F11 for full screen."
CHOOSER_KEY = "tv_chooser_programs"


def app_address() -> str:
    """Roundup's own address, with no page and nothing after it ("https://roundup.example.org/"): from
    st.context.url when Streamlit gives it, else the host the page was opened at and Streamlit's base path (the rule
    `home_address` follows, without "/home", http on this computer and https elsewhere). '' when neither is known."""
    path = "/".join(p for p in str(st.get_option("server.baseUrlPath") or "").split("/") if p)
    tail = f"/{path}/" if path else "/"
    try:
        url = str(st.context.url or "")
    except Exception:  # noqa: BLE001 - an older Streamlit, or a test
        url = ""
    parts = urlsplit(url)
    if parts.scheme in ("http", "https") and parts.netloc:
        return f"{parts.scheme}://{parts.netloc}{tail}"
    host = _host().strip()
    if not host:
        return ""
    name = host.split("]")[0] + "]" if host.startswith("[") else host.split(":")[0]
    return f"{'http' if _local(name) else 'https'}://{host}{tail}"  # a link needs its scheme; this computer's is http


def board_addresses(base: str, programs: list[str] | None = None) -> tuple[str, str]:
    """(the lobby board's address, the ski board's): `base` (`app_address`) with ?board=tv, and &programs= for only
    some programs (their address names, ui.PROGRAM_SLUGS), and ?board=ski-tv."""
    lobby = f"{base}?board=tv" + (f"&programs={','.join(programs)}" if programs else "")
    return lobby, f"{base}?board=ski-tv"


def chooser(ctx) -> None:
    """For "View as: Display (TV board)", under View as: buttons that open each board in a tab of its own ("Open the
    lobby board", "Open the ski board"), an optional "Only these programs" for the lobby board, both addresses to
    copy, and how to show it full screen on the TV. Draws into the container it is called in; writes nothing."""
    slugs = [s for s in ui.PROGRAM_SLUGS if C.CALENDARS.get(s, {}).get("group") == "Programs"]
    picked = st.multiselect("Only these programs", slugs, format_func=lambda s: ui.PROGRAM_SLUGS[s],
                            key=CHOOSER_KEY, placeholder="Every program", select_all=False)
    lobby, ski = board_addresses(app_address(), picked)
    st.link_button(LOBBY_BUTTON, lobby, width="stretch")
    st.link_button(SKI_BUTTON, ski, width="stretch")
    st.caption("The lobby board's address:")
    st.code(lobby, language=None, wrap_lines=True)
    st.caption("The ski board's address:")
    st.code(ski, language=None, wrap_lines=True)
    st.caption(CHOOSER_TIP)
