"""The TV boards: today's lessons for a screen people read from across the room.

Two boards, one look. `ski_board()` is the Ski & Snowboard board (the TV upstairs, `?board=ski-tv`): the ski
sheet's lessons only (skidays.lessons on the merged schedule, so a published Roundup assignment is on it), never
another program, a team, a Salesforce offering or the department's other bookings; the days that need an
instructor in the posted window pinned on top (skidays.day_lines), the days with lessons requested in Salesforce
under them (`waitlist_days`), and today's lessons below, the ones with no instructor first. `board_for()` is every
program on Roundup's schedule, or the ones asked for (the lobby, `?board=tv`, and "View as: Display"): the same
merged schedule every page reads, published Roundup plans included, so an instructor assigned in Roundup is on the
wall at the next refresh. Once the day's last lesson is over either shows the next day with lessons within
C.TV_LOOK_AHEAD_DAYS, labelled "Tomorrow" or "Next", so the wall says what comes next (the ski board from
C.SKI_TV_ROLLOVER_AT too, with C.SKI_TV_ROLLOVER on).

The wall agrees with the rest of Roundup. Each booking shows once (`one_each`, which is twins.fold: a
Salesforce offering and its Outlook or sheet twin are one row, the one that says who teaches). Each lesson
says what it still needs in readiness's words, worked out from the events as loaded: a row that took in a
Salesforce twin shows the more cautious status of the two (twins.cautious), and the band carries the twin's
needs (twins.needs_of), so a staff gap only Salesforce knows about still reaches the wall. The "Shifts to
pick up" band (`open_shifts`) lists the bookings Open needs lists, less the ones on the board above it, and the
ski team's front- and back-of-house shifts still short (`ski_shifts`), counted (the every-program board only).

While the wall is up, `track` compares each refresh with the last: a lesson or shift that changed or is new says
so, and one that left says why (`Gone`: filled, cancelled, moved or off the schedule), never who changed it.

Pure (no Streamlit): the builders turn the snapshot into a `Board`; `pages()` splits the every-program board's rows
into screens of rows of one height (`weight()` is 1: a busy row says it in fewer words, `people_words`, `who_words`),
`lineup_pages()` the ski board's lessons into groups by start and meeting place (`lineup`), each at most
C.TV_MAX_PAGES screens, the last one's last line summing up the rest (`left_words`). The page
that draws it is `views/tv.py`; tests are in `tests/test_tv.py`, the ski board's in `tests/test_ski_tv.py`.

Privacy (the board hangs where anyone can read it): instructor names, rider initials, head counts and horse
names only (a horse is a name on the horse roster, `horse_names`: never other equipment). Never notes,
support needs, contact details or a participant's or organization's name. Volunteers are counted, not
named; the ski board doesn't count them either. A lesson title whose rider part doesn't look like initials is
cut down to initials here as well, so a slip in the sheet can't put a name on the wall. The ski board says no
more about a lesson than its section-level type ("Equipment lesson"): never a discipline, a support need or an
appointment or HandsOn Connect number.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta

import pandas as pd

from . import away, calendars, people, planning, readiness, skidays, skiseason, skisync, twins, words
from . import config as C
from . import needs as needs_mod
from .sources.equestrian import NO_RIDER_NOTE
from .theme import NEEDS, NO_INSTRUCTOR, UNKNOWN

SOURCE = "ski_schedule"
# The Equestrian session sheet's open slot (a lesson with no rider yet, its title "Private lesson · open"): said so on
# the wall, never initials made from "open" (sources/equestrian.py notes it with NO_RIDER_NOTE).
NO_RIDER = "No rider yet"
LESSON_TYPES = ("individual lesson", "session", "training")
_INITIALS = re.compile(r"^(?:[A-Z]\.){1,3}(?:\s*&\s*(?:[A-Z]\.){1,3})*$")
_AT = re.compile(r"\bAt ([A-Z][A-Za-z ]+)")
# Row.staffing: what the wall says where the instructors go when none is listed (never a dash).
NEEDS_INSTRUCTOR = "Needs an instructor"
OWN_STAFF = "School group, own staff"
STAFFING_UNKNOWN = readiness.WORDS[UNKNOWN]  # "Staffing unknown"


@dataclass
class Row:
    event_id: str
    start: pd.Timestamp
    end: pd.Timestamp
    lesson: str            # "Ski lesson", "Team Flyers", "New Hire Ski Training Day 1"
    who: str               # rider initials, "8 people" or ""
    instructors: list[str]
    volunteers: int
    where: str             # the mountain center or a resort
    offsite: bool
    needs: bool            # nobody to teach it yet
    state: str = "later"   # "now", "next" (starting soon), "later" or "done"
    program: str = ""      # the calendar's word for the program: "Ski", "Equestrian", "Recreation" (every program)
    family: str = ""       # its color family (config.CALENDAR_FAMILIES), for the dot beside the word
    short: str = ""        # what it is still short, in readiness's words: "Needs 1 more staff", "Needs 1 horse"
    horses: list[str] = field(default_factory=list)  # the horses on it: names on the horse roster, nothing else
    section: str = ""      # the ski board: the sheet's section-level type, "Ski", "Snowboard", "Equipment" or "Session"
    resort: str = ""       # the ski board: its resort's code (C.SKI_RESORTS, "DV"); "" is the home mountain (never
    #                        shown: the wall says `where`, the resort's name, words.resort)
    # Where the instructors go when none is listed, in words (never a dash): "" (instructors listed, or nothing to
    # say), "Needs an instructor" (`needs`), "School group, own staff" (a school district booking) or "Staffing
    # unknown" (readiness can't tell).
    staffing: str = ""
    training: bool = False  # a staff training: the wall counts trainings apart from lessons (`left_words`)


@dataclass
class Board:
    day: date
    rows: list[Row]                      # still to come or under way, in time order
    needs: list[Row]                     # lessons with no instructor yet (pinned at the top)
    flex: list[str] = field(default_factory=list)      # flex instructors with work today
    on_call: list[str] = field(default_factory=list)   # flex with nothing assigned: free to cover
    done: int = 0                        # lessons already over today
    total: int = 0                       # lessons today
    next_day: date | None = None         # when nothing is left today: the next day with lessons
    next_count: int = 0
    ahead: bool = False                  # today is over: these rows are `day`, the next day with lessons
    today_done: int = 0                  # with `ahead`: how many lessons today had
    next_first: pd.Timestamp | None = None  # with `next_day`: when its first lesson starts
    # The ski board (`ski_board`): its bands in place of the "no instructor" one, and no shifts band.
    ski: bool = False
    days: list = field(default_factory=list)       # skidays.DayLine: the posted window's days that need an instructor
    waitlist: list = field(default_factory=list)   # (day, lessons requested) in the posted window, soonest first
    # The trainings among `total` (and with `ahead`, among `today_done`): the wall counts them apart from lessons.
    trainings: int = 0
    today_trainings: int = 0


def initials(text: str) -> str:
    """'N.H.' stays; anything else becomes initials ('Nora Hale' -> 'N.H.')."""
    text = str(text or "").strip()
    if _INITIALS.match(text):
        return text
    parts = [p for p in re.split(r"\s*&\s*", text) if p.strip()]
    out = ["".join(f"{w[0].upper()}." for w in re.findall(r"[A-Za-z][A-Za-z'\-]*", p)[:3]) for p in parts]
    return " & ".join(o for o in out if o)


def _split(ev: dict) -> tuple[str, str]:
    """(lesson, who) from a sheet event. Individual lessons are '<kind> · <initials>'."""
    title = str(ev["title"])
    if ev["event_type"] == "individual lesson":
        kind, _, rider = title.rpartition(" · ")
        return (kind or "Lesson"), initials(rider or title)
    booked = ev.get("booked")
    who = f"{int(booked)} {'person' if int(booked) == 1 else 'people'}" if pd.notna(booked) and booked else ""
    if ev["event_type"] == "training":
        who = who or "Staff training"
    return title, who


def _where(ev: dict) -> tuple[str, bool]:
    loc = str(ev.get("location") or "")
    resorts = set(C.SKI_RESORTS.values())
    found = _AT.search(str(ev.get("notes") or ""))
    resort = found.group(1).strip() if found else ""
    if resort in resorts:
        return resort, True
    if loc and loc != C.SKI_DEFAULT_LOCATION:
        return (loc if loc in resorts else "Offsite"), True
    return (loc or C.SKI_DEFAULT_LOCATION), False


def state_of(start: pd.Timestamp, end: pd.Timestamp, now: datetime) -> str:
    now = pd.Timestamp(now)
    if end <= now:
        return "done"
    if start <= now:
        return "now"
    if start - now <= timedelta(minutes=C.TV_NEXT_MINUTES):
        return "next"
    return "later"


def _day_events(events: pd.DataFrame, day: date) -> pd.DataFrame:
    if events.empty:
        return events
    ev = events[(events["source"] == SOURCE) & (events["start"].dt.date == day)]
    return ev[ev["status"] != "cancelled"]


def _volunteers(ev, vols) -> int:
    """How many volunteers are on it: the ones listed on the booking and the ones who picked up one of its
    spots in Roundup (those are never in its staff), so a pick-up shows on the wall at the next reload."""
    return len({s for s in ev["staff"] if s in vols} | set(planning.volunteers_added(ev)))


def build(events: pd.DataFrame, staff: pd.DataFrame, day: date, now: datetime, *,
          ski_rows: pd.DataFrame | None = None) -> Board:
    """Everything the board shows for `day`, with each lesson's state at `now`; once none are left, the next
    day with lessons on the sheet within C.TV_LOOK_AHEAD_DAYS.

    `ski_rows` (the snapshot's ski_rows): the ski sheet's lessons only, as the ski board shows them (`ski_day`).
    Without them, the sheet's lessons, sessions and trainings from its events alone."""
    if ski_rows is not None:
        return ski_day(events, staff, day, now, skidays.lessons(events, ski_rows, staff=staff))
    names = dict(zip(staff["staff_id"], staff["name"])) if not staff.empty else {}
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"]) if not staff.empty else set()
    evs = _day_events(events, day)
    work = evs[evs["event_type"].isin(LESSON_TYPES) & ~evs["all_day"]].sort_values(["start", "title"])
    rows: list[Row] = []
    for ev in work.to_dict("records"):
        crew = [s for s in ev["staff"] if s not in vols]
        lesson, who = _split(ev)
        where, offsite = _where(ev)
        needs = ev["event_type"] == "individual lesson" and (not crew or "NOT STAFFED" in str(ev["notes"]))
        rows.append(Row(ev["event_id"], ev["start"], ev["end"], lesson, who,
                        [names.get(s, s) for s in crew], _volunteers(ev, vols),
                        where, offsite, needs, state_of(ev["start"], ev["end"], now),
                        staffing=NEEDS_INSTRUCTOR if needs else "", training=ev["event_type"] == "training"))
    on_call = {s for ids in evs.loc[evs["event_type"] == "on call", "staff"] for s in ids}
    flex = {s for ids in evs.loc[evs["event_type"] == "flex", "staff"] for s in ids} - on_call
    left = [r for r in rows if r.state != "done"]
    board = Board(day, left, [r for r in left if r.needs],
                  sorted(names.get(s, s) for s in flex), sorted(names.get(s, s) for s in on_call),
                  done=len(rows) - len(left), total=len(rows),
                  trainings=int((work["event_type"] == "training").sum()))
    if not left:
        last = day + timedelta(days=C.TV_LOOK_AHEAD_DAYS)
        later = events[(events["source"] == SOURCE) & (events["start"].dt.date > day)
                       & (events["start"].dt.date <= last)
                       & events["event_type"].isin(LESSON_TYPES) & ~events["all_day"]
                       & (events["status"] != "cancelled")] if not events.empty else events
        if not later.empty:
            board.next_first = later["start"].min()
            board.next_day = board.next_first.date()
            board.next_count = int((later["start"].dt.date == board.next_day).sum())
    return board


# ---------------------------------------------------------------------------
# The ski board (?board=ski-tv): the ski sheet's lessons only, under its two bands
# ---------------------------------------------------------------------------
def ski_day(events: pd.DataFrame, staff: pd.DataFrame, day: date, now: datetime, lessons: pd.DataFrame) -> Board:
    """The ski board's `day` from `lessons` (skidays.lessons on the merged schedule: the sheet's lessons on the grid,
    each once), with each lesson's state at `now`. Never a program, a team, a training, a Salesforce offering or
    another of the department's bookings (Nordic, sled hockey, competition coaching).

    A lesson needs an instructor as skidays.needs_instructor has it (W3's time off included; the wall loads
    published plans only, so a draft never covers one), and those lead, in time order, then the rest in time order.
    Each says its section-level type ("Equipment lesson"), the rider's initials, who teaches it (nobody on time off
    then, never a volunteer, and no volunteer count) and where (a resort is offsite). Flex and on-call instructors
    as the sheet has them that day. With nothing left, the next day with lessons within C.TV_LOOK_AHEAD_DAYS."""
    names = dict(zip(staff["staff_id"].astype(str), staff["name"].astype(str))) if not staff.empty else {}
    mine = lessons[lessons["day"] == day] if not lessons.empty else lessons
    by_id: dict[str, dict] = {}
    if not mine.empty and not events.empty:
        wanted = set(mine["event_id"].astype(str))
        by_id = {str(e["event_id"]): e for e in events[events["event_id"].astype(str).isin(wanted)].to_dict("records")}
    rows: list[Row] = []
    for les in mine.to_dict("records"):
        ev = by_id.get(str(les["event_id"]), {})
        needs = str(les.get(skidays.NEED) or "") in (skidays.NONE, skidays.DRAFT)
        off = set(away.who(ev)) | skidays.drafted(ev)  # nobody on time off, and never a draft's person
        section, code = str(les.get("lesson_type") or ""), str(les.get("resort") or "")
        if code:
            where, offsite = words.resort(code), True
        else:
            where, offsite = _where(ev) if ev else (C.SKI_DEFAULT_LOCATION, False)
        lesson = f"{section} lesson" if section else (_split(ev)[0] if ev else "Lesson")
        start, end = pd.Timestamp(les["start"]), pd.Timestamp(les["end"])
        ids = [str(s) for s in les["staff"]] if isinstance(les["staff"], (list, tuple)) else []
        # Each instructor's name as skidays.lessons has it ("instructor", in the order of `staff`): the staff list's,
        # or the sheet's own for an instructor not on it yet, as every other ski screen names them.
        said = str(les.get("instructor") or "").split(", ")
        called = dict(zip(ids, said)) if len(said) == len(ids) else {}
        rows.append(Row(str(les["event_id"]), start, end, lesson, initials(les.get("initials")),
                        [names.get(s) or called.get(s) or "Someone" for s in ids if s not in off], 0, where, offsite,
                        needs, state_of(start, end, now), section=section, resort=code,
                        staffing=NEEDS_INSTRUCTOR if needs else ""))
    rows.sort(key=lambda r: (not r.needs, r.start, r.lesson, r.who, r.event_id))
    evs = _day_events(events, day)
    on_call = {s for ids in evs.loc[evs["event_type"] == "on call", "staff"] for s in ids} if not evs.empty else set()
    flex = ({s for ids in evs.loc[evs["event_type"] == "flex", "staff"] for s in ids} - on_call
            if not evs.empty else set())
    left = [r for r in rows if r.state != "done"]
    board = Board(day, left, [r for r in left if r.needs],
                  sorted(names.get(s, s) for s in flex), sorted(names.get(s, s) for s in on_call),
                  done=len(rows) - len(left), total=len(rows))
    if not left and not lessons.empty:
        later = lessons[(lessons["day"] > day) & (lessons["day"] <= day + timedelta(days=C.TV_LOOK_AHEAD_DAYS))]
        if not later.empty:
            board.next_first = pd.Timestamp(later["start"].min())
            board.next_day = board.next_first.date()
            board.next_count = int((later["day"] == board.next_day).sum())
    return board


def rolled_over(now: datetime) -> bool:
    """With C.SKI_TV_ROLLOVER on, Utah's clock is at or past C.SKI_TV_ROLLOVER_AT: the ski board shows the next day
    with lessons, even while today's last lessons are still under way. Off (the default), never."""
    return bool(C.SKI_TV_ROLLOVER) and now.time() >= C.SKI_TV_ROLLOVER_AT


def ski_board(events: pd.DataFrame, staff: pd.DataFrame, now: datetime, ski_rows: pd.DataFrame | None,
              look_ahead: int | None = None) -> Board:
    """The Ski & Snowboard board at `now` (Utah's wall time) from the ski sheet's rows (the snapshot's ski_rows) and
    the merged schedule (published Roundup plans in it): today's lessons (`ski_day`); once today's last lesson is
    over, or from C.SKI_TV_ROLLOVER_AT with C.SKI_TV_ROLLOVER on (`rolled_over`), the next day with lessons within
    `look_ahead` days (C.TV_LOOK_AHEAD_DAYS), labelled; with none, today as it is (the board's empty words). Never
    the department's other bookings in their place.

    Its bands, whatever day it shows: `days`, one skidays.DayLine per day of the posted window from today
    (skidays.posted_window: never a day past it, whatever the address says) with a lesson still to come or under
    way that needs an instructor; and, with C.SKI_TV_WAITLIST_DAYS on, `waitlist` (`waitlist_days`: its offerings
    not over yet, as for the lessons)."""
    lessons = skidays.lessons(events, ski_rows, staff=staff)
    today = ski_day(events, staff, now.date(), now, lessons)
    board = today
    if not today.rows or rolled_over(now):
        for i in range(1, (C.TV_LOOK_AHEAD_DAYS if look_ahead is None else look_ahead) + 1):
            day = now.date() + timedelta(days=i)
            ahead = ski_day(events, staff, day, datetime.combine(day, time(0, 0)), lessons)
            if ahead.rows:
                # "Today's 9 lessons are over" only when they are: rolled over with some under way, it says nothing.
                ahead.ahead, ahead.today_done = True, (0 if today.rows else today.total)
                board = ahead
                break
    first, last = skidays.posted_window(now.date())
    coming = lessons[lessons["end"] > pd.Timestamp(now)] if not lessons.empty else lessons
    board.ski = True
    board.days = skidays.day_lines(coming, first, last)
    board.waitlist = waitlist_days(events, first, last, now) if C.SKI_TV_WAITLIST_DAYS else []
    return board


def _lesson_offerings(events: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    """Salesforce's ski and snowboard lesson offerings (skisync.is_lesson_offering: never a club or a team) from
    `first` to `last`, not cancelled."""
    if events.empty:
        return events
    offs = events[(events["source"] == "portal") & (events["department"] == skisync.SKI_DEPARTMENT)
                  & (events["status"] != "cancelled")]
    days = offs["start"].dt.date
    offs = offs[(days >= first) & (days <= last)]
    return offs[[skisync.is_lesson_offering(e) for e in offs.to_dict("records")]] if not offs.empty else offs


def waitlist_days(events: pd.DataFrame, first: date, last: date, now: datetime | None = None
                  ) -> list[tuple[date, int]]:
    """(day, lessons requested) for each day from `first` to `last` with any, soonest first: the waitlisted counts on
    Salesforce's ski lesson offerings. An offering counts lessons, not people, so the wall says "lessons requested",
    never how many people wait. With `now`, only the offerings not over by then, as the red band counts lessons."""
    offs = _lesson_offerings(events, first, last)
    if now is not None and not offs.empty:
        offs = offs[offs["end"] > pd.Timestamp(now)]
    if offs.empty or "waitlisted" not in offs.columns:
        return []
    asked = pd.to_numeric(offs["waitlisted"], errors="coerce").fillna(0)
    by_day = asked.groupby(offs["start"].dt.date).sum()
    return [(d, int(n)) for d, n in by_day.items() if n > 0]


def unmatched_offerings(events: pd.DataFrame, day: date) -> dict[str, tuple[int, int]]:
    """Salesforce's ski lesson offerings on `day` with bookings and no lesson on the ski sheet (the sheet doesn't
    cover the day, so none is skisync.duplicate_ids' twin of a sheet lesson): {campaign title: (offerings, booked)}.
    Counts only: the ski board never shows them (it never guesses who teaches them); views/tv.py logs them."""
    offs = _lesson_offerings(events, day, day)
    if offs.empty:
        return {}
    twinned = skisync.duplicate_ids(events)
    booked = pd.to_numeric(offs["booked"], errors="coerce").fillna(0)
    offs = offs.assign(_booked=booked)[(booked > 0) & ~offs["event_id"].isin(twinned)]
    out: dict[str, tuple[int, int]] = {}
    for title, n in zip(offs["title"].astype(str), offs["_booked"]):
        count, total = out.get(title, (0, 0))
        out[title] = (count + 1, total + int(n))
    return dict(sorted(out.items()))


# The ski board's bands, and how much of a page each takes. A band line weighs C.SKI_TV_BAND_LINE_ROWS of a lesson
# row; a band takes max(1, ceil(lines x that)) rows of a page, and the page keeps C.SKI_TV_MIN_ROWS rows for lessons
# where it can (`ski_bands`). Characters to a band's line, from views/tv.py's widths and type sizes, so a long line
# counts as two: the red band's lines (the board's body size, beside its heading) hold 86 on a 16:9 screen and 70 on
# the narrowest board that pages (just over 800 px wide, its type at the 16 px floor: "Tue Dec 29 · 3 lessons need an
# instructor · AM 2, PM 1 · Deer Valley 1" is one line there); the waitlist line, across the board in smaller type,
# holds over 130 (120 counted), broken only between days. A line the count misses only makes the rows a little
# shorter (the page's grid shares out what the bands leave), never cut.
DAY_CHARS, WAIT_CHARS = 70, 120
# The every-program board's red band ("✕ 4 lessons have no instructor" beside its list, views/tv._needs_band) is one
# line: its items (each a time and the lesson's name, "9:00 AM Equipment lesson"), with a gap of three characters each
# and a "+ N more" for the rest, hold NEEDS_CHARS beside the heading on a 16:9 screen (about 90 there, from 1280 to
# 1920 px wide, at its .85em type). needs_fit says how many of them fit.
NEEDS_CHARS, NEEDS_MOST = 80, 4


def needs_fit(words: list[str]) -> int:
    """How many of the band's items (`words`, soonest first) fit its one line (NEEDS_CHARS, at most NEEDS_MOST), with
    "+ N more" for the rest counted in: at least one when there is one."""
    used = 0
    for k, w in enumerate(words[:NEEDS_MOST]):
        rest = len(words) - (k + 1)
        more = len(f"+ {rest} more") + 3 if rest else 0
        if k and used + len(w) + 3 + more > NEEDS_CHARS:
            return k
        used += len(w) + 3
    return min(len(words), NEEDS_MOST)


def more_days(n: int) -> str:
    """'+ 1 more day', '+ 6 more days'."""
    return f"+ {n} more {'day' if n == 1 else 'days'}"


# What the waitlist line says first, so its days read as lessons requested, never as lessons on the sheet.
WAIT_LABEL = "Lessons requested (waitlist):"


def waitlist_words(item: tuple[date, int]) -> str:
    """'Sat Dec 19 · 6 lessons' (after WAIT_LABEL on the line)."""
    day, n = item
    return f"{day:%a %b} {day.day} · {n} {'lesson' if n == 1 else 'lessons'}"


def waitlist_parts(waitlist: list[tuple[date, int]]) -> list[str]:
    """The waitlist line's parts: the soonest C.SKI_TV_WAITLIST_SHOWN days, then '+ N more days'."""
    shown = waitlist[:max(1, C.SKI_TV_WAITLIST_SHOWN)]
    rest = len(waitlist) - len(shown)
    return [waitlist_words(w) for w in shown] + ([more_days(rest)] if rest > 0 else [])


def day_parts(days: list, shown: int) -> list[str]:
    """The red band's lines listing the soonest `shown` of `days` (skidays.line_words), then '+ N more days'."""
    shown = max(1, min(shown, len(days))) if days else 0
    rest = len(days) - shown
    return [skidays.line_words(d) for d in days[:shown]] + ([more_days(rest)] if rest > 0 else [])


def band_rows(lines: int) -> int:
    """How much of a page a band of `lines` lines takes, in lesson rows: max(1, ceil(lines x
    C.SKI_TV_BAND_LINE_ROWS)); none without a line."""
    return max(1, math.ceil(lines * C.SKI_TV_BAND_LINE_ROWS)) if lines > 0 else 0


def band_units(lines: int) -> int:
    """What a band of `lines` lines takes of the ski board's lineup page, in sixteenths of a lesson row (ROW_UNITS):
    lines x C.SKI_TV_BAND_LINE_ROWS of a row, rounded up, so the lineup's short lines get the room a band doesn't use
    (band_rows rounds up to whole rows, for the every-program board's two-line rows)."""
    return math.ceil(lines * C.SKI_TV_BAND_LINE_ROWS * ROW_UNITS) if lines > 0 else 0


def red_lines(days: list, shown: int) -> int:
    """The lines of the red band listing `shown` of `days`: one a day (one too long for a line counts two). '+ N more
    days' sits under the band's heading (views/tv.py), so it takes a line of its own only beside a single day's."""
    shown = max(1, min(shown, len(days))) if days else 0
    lines = sum(max(1, _lines(skidays.line_words(d), DAY_CHARS)) for d in days[:shown])
    return max(lines, 2) if len(days) > shown else lines


def wait_lines(waitlist: list[tuple[date, int]]) -> int:
    """The waitlist line's lines, its label (WAIT_LABEL) included: one, or two if it's long."""
    return _lines(" ".join([WAIT_LABEL, " · ".join(waitlist_parts(waitlist))]), WAIT_CHARS) if waitlist else 0


def ski_bands(days: list, waitlist: list, fixed: int = 0, per_page: int | None = None) -> tuple[int, bool]:
    """(how many of `days` the red band lists, whether the waitlist line shows) on a page of `per_page` rows
    (C.TV_ROWS_PER_PAGE), `fixed` of which already go to the stale banner and the note under the clock: at most
    C.SKI_TV_RED_LINES days, and at least C.SKI_TV_MIN_ROWS rows left for lessons where that can be. The waitlist
    line goes first, then the red band shortens a day at a time, never below one day and its '+ N more days'."""
    total = C.TV_ROWS_PER_PAGE if per_page is None else per_page
    shown = min(len(days), max(1, C.SKI_TV_RED_LINES))
    wait = bool(waitlist)

    def left() -> int:
        return (total - fixed - band_rows(red_lines(days, shown))
                - (band_rows(wait_lines(waitlist)) if wait else 0))

    if wait and left() < C.SKI_TV_MIN_ROWS:
        wait = False
    while shown > 1 and left() < C.SKI_TV_MIN_ROWS:
        shown -= 1
    return shown, wait


# ---------------------------------------------------------------------------
# Every program (the lobby board, ?board=tv, and "View as: Display")
# ---------------------------------------------------------------------------
BOARD_TYPES = (*C.PROGRAM_EVENT_TYPES, "training")
_COUNT_RE = re.compile(r"^\d+ [A-Za-z]+$")


def _program_names(code) -> str:
    names = [C.PROGRAMS[c]["name"] for c in re.split(r"[/,+ ]+", str(code or "")) if c in C.PROGRAMS]
    return " / ".join(dict.fromkeys(names))


def _people(n) -> str:
    try:
        n = int(float(n))
    except (TypeError, ValueError):
        return ""
    return f"{n} {'person' if n == 1 else 'people'}" if n > 0 else ""


_LEADING_NUMBER = re.compile(r"^\s*(\d+)")


def _booked(ev: dict):
    """How many are booked: the booking's own count, else the one carried over from its Salesforce twin
    when the two were folded into one row (twins.fold's 'booked_of', '6 of 8': 6)."""
    n = ev.get("booked")
    if n is not None and not pd.isna(n):
        return n
    found = _LEADING_NUMBER.match(str(ev.get("booked_of") or ""))
    return int(found.group(1)) if found else None


# A code leading a title, before " - ": one to three tokens of capitals, each at most four long and one at most three
# ("PC ALL - Winter Club"). A single word such as "SOAR" stays: it may be a program's own name.
_CODE_LEAD = re.compile(r"^(?P<code>[A-Z][A-Z0-9]{0,3}(?:\s+[A-Z][A-Z0-9]{0,3}){0,2})\s*[-–]\s+(?P<rest>\S.*)$")


def no_code(title: str) -> str:
    """`title` without a code Roundup doesn't know leading it: "PC ALL - Winter Club" -> "Winter Club". A title
    with no such code stays as it is."""
    found = _CODE_LEAD.match(str(title or ""))
    if not found or not any(len(t) <= 3 for t in found.group("code").split()):
        return str(title or "")
    return found.group("rest").strip()


def program_word(cal: str) -> str:
    """The program a calendar is, as a word in full on the wall: "Ski & Snowboard", "Recreation", "Moab Rafting"
    (a program calendar's own name), else its short word ("Groups", "School district"). Never a code."""
    found = C.CALENDARS.get(cal, C.CALENDARS["other"])
    return found["label"] if found.get("group") == "Programs" else calendars.tag(cal)


def label(ev: dict) -> tuple[str, str]:
    """(what, who) for any program on the wall. Never an organization's or a participant's name: riders
    are initials, groups are a program and a head count. Sheet titles are '<kind> · <initials or a count>';
    Outlook titles are '<CODE> - <the rest>'."""
    title, etype = str(ev.get("title") or ""), ev.get("event_type")
    prog = _program_names(ev.get("program_code"))
    count = _people(_booked(ev))
    if " · " in title:
        kind, _, rest = title.rpartition(" · ")
        kind = words.program(kind) or kind  # a sheet's "EAL · S.E.S." reads "Equine Assisted Learning"
        if rest.strip().lower() == "open" or NO_RIDER_NOTE in str(ev.get("notes") or ""):
            return (kind or prog or "Lesson"), NO_RIDER  # the session sheet's open slot, never a rider called "O."
        return (kind or prog or "Lesson"), (rest if _COUNT_RE.match(rest) else initials(rest))
    rest = title.split(" - ", 1)[1].strip() if " - " in title else ""
    if etype == "individual lesson":
        return (f"{prog} lesson" if prog else "Lesson"), (initials(rest) if rest else "")
    if etype in ("day group", "overnight group"):
        kind = ("school group" if ev.get("source") == "school_district"
                else "overnight group" if etype == "overnight group" else "group")
        return (f"{prog} · {kind}" if prog else kind.capitalize()), (count or "Group")
    # "AR - Morning Group" -> "Archery · Morning Group"; a code Roundup doesn't know leading the title is left out
    # ("PC ALL - Winter Club" -> "Winter Club": the program's word above it says whose it is); any other as it is.
    named = no_code(words.title(ev))
    if etype == "camp":
        return named.replace(" - ", " · "), count
    if etype == "session" and rest:
        return (f"{prog} · {rest}" if prog else rest), count
    if etype == "training":
        return named, count or "Staff training"
    return named, count


def who_beside(lesson: str, who: str) -> str:
    """`who` as a line that names the lesson first says it ("2:00 PM Ski lesson · A.B."), or "" when it only says
    again what the lesson's name says ("Group" after "Cycling · group", "Staff training" after "New Hire Ski Training
    Day 1"). Rider initials and head counts always say something more."""
    who = str(who or "").strip()
    if not who or _INITIALS.match(who) or any(ch.isdigit() for ch in who):
        return who
    said = {w for w in re.findall(r"[a-z]+", str(lesson).lower()) if len(w) > 2}
    return "" if any(w in said for w in re.findall(r"[a-z]+", who.lower())) else who


def one_each(events: pd.DataFrame) -> pd.DataFrame:
    """Each booking once (twins.fold): a Salesforce offering whose Outlook or sheet twin says who teaches it is
    left out (its head count rides on the twin), and so are the Salesforce copies of the ski sheet's lessons.
    An offering with no twin stays. Pairs are found within the frame given, so pass whole days with every
    program and status in them."""
    if events.empty:
        return events
    return twins.fold(events)


def _loaded(events: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, list[str]], dict[str, dict]]:
    """(each booking once, {kept id: its hidden Salesforce twins}, {event id: the event as loaded})."""
    raw = {e["event_id"]: e for e in events.to_dict("records")}
    return one_each(events), twins.pairs(events), raw


def _status(eid: str, found: dict[str, list[str]], raw: dict[str, dict], vols) -> readiness.Status:
    """A row's readiness as every page shows it: worked out from the event as loaded (a folded row may carry
    its twin's sign-ups), and the more cautious of its own and its hidden Salesforce twins' (twins.cautious)."""
    own = readiness.status_of(raw[eid], vols)
    if eid not in found:
        return own
    statuses = {eid: own, **{h: readiness.status_of(raw[h], vols) for h in found[eid] if h in raw}}
    return twins.cautious(statuses, eid, found[eid], rows=raw, volunteer_ids=vols) or own


def horse_names(resources: pd.DataFrame | None) -> dict[str, str]:
    """The horse roster (resources of type horse) for `board_for`: resource id or name -> the name the wall
    shows. Only these are named on the wall, as horses; any other equipment on a lesson never is."""
    if resources is None or resources.empty:
        return {}
    herd = resources[resources["resource_type"] == "horse"]
    names = herd["name"].astype(str)
    return {**dict(zip(herd["resource_id"].astype(str), names)), **dict(zip(names, names))}


def staffing(ev: dict, status: readiness.Status, crew: list[str]) -> str:
    """Row.staffing for a booking on the every-program board: '' when someone is listed to teach it, else what is
    known in words: "Needs an instructor" (readiness says so), "School group, own staff" (a school district booking
    brings its own) or "Staffing unknown" (readiness can't tell); '' when there is nothing to say (staffing isn't
    tracked for it), so the cell stays blank rather than show a dash."""
    if status.key == NO_INSTRUCTOR:
        return NEEDS_INSTRUCTOR
    if crew:
        return ""
    if ev.get("source") == "school_district":
        return OWN_STAFF
    return STAFFING_UNKNOWN if status.key == UNKNOWN and status.label else ""


def build_day(events: pd.DataFrame, staff: pd.DataFrame, day: date, now: datetime,
              departments: list[str] | None = None, horses: dict[str, str] | None = None) -> Board:
    """Every program's lessons, sessions, groups, camps and trainings on `day` (or only `departments`),
    each once, with its readiness (the same status every page shows) and its state at `now`. `horses`: the
    horse roster (`horse_names`); without it no horse is named."""
    names = dict(zip(staff["staff_id"], staff["name"])) if not staff.empty else {}
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"]) if not staff.empty else set()
    herd = horses or {}
    if events.empty:
        return Board(day, [], [])
    # The whole day is folded first, so a booking and its Salesforce twin pair up whatever the programs shown.
    evs, found, raw = _loaded(events[events["start"].dt.date == day])
    evs = evs[evs["status"] != "cancelled"]
    if departments:
        evs = evs[evs["department"].isin(departments)]
    work = evs[evs["event_type"].isin(BOARD_TYPES) & ~evs["all_day"].astype(bool)]
    # A Salesforce offering nobody has booked isn't happening.
    booked = pd.to_numeric(work["booked"], errors="coerce").fillna(0)
    work = work[(work["source"] != "portal") | (booked > 0)]
    rows: list[Row] = []
    for ev in work.sort_values(["start", "title"]).to_dict("records"):
        status = _status(ev["event_id"], found, raw, vols)
        what, who = label(ev)
        if ev["source"] == SOURCE:
            where, offsite = _where(ev)
        else:
            where = readiness.place(ev) or C.PROGRAMS.get(ev["program_code"], {}).get("location", "")
            offsite = where.startswith("Offsite")
            # A resort by its name ("Deer Valley"), never its code alone (readiness.place says "Offsite · DV").
            where = words.resort(where.removeprefix("Offsite · ")) if offsite else where
        cal = calendars.home_calendar(ev)
        gone = set(away.who(ev))  # an instructor on time off isn't teaching it (the row says what it needs)
        crew = [names.get(s, s) for s in ev["staff"] if s not in vols and s not in gone]
        rows.append(Row(
            ev["event_id"], ev["start"], ev["end"], what, who, crew, _volunteers(ev, vols),
            where, offsite, status.key == NO_INSTRUCTOR, state_of(ev["start"], ev["end"], now),
            program=program_word(cal), family=C.CALENDARS.get(cal, C.CALENDARS["other"])["family"],
            short=status.label if status.key == NEEDS else "",
            horses=list(dict.fromkeys(herd[str(h)] for h in ev["equipment"] if str(h) in herd)),
            staffing=staffing(ev, status, crew), training=ev["event_type"] == "training"))
    on_call = {s for ids in evs.loc[evs["event_type"] == "on call", "staff"] for s in ids}
    flex = {s for ids in evs.loc[evs["event_type"] == "flex", "staff"] for s in ids} - on_call
    left = [r for r in rows if r.state != "done"]
    return Board(day, left, [r for r in left if r.needs],
                 sorted(names.get(s, s) for s in flex), sorted(names.get(s, s) for s in on_call),
                 done=len(rows) - len(left), total=len(rows), trainings=int((work["event_type"] == "training").sum()))


def board_for(events: pd.DataFrame, staff: pd.DataFrame, now: datetime, departments: list[str] | None = None,
              look_ahead: int | None = None, horses: dict[str, str] | None = None) -> Board:
    """Today's board; once today's last lesson is over, the next day with lessons within `look_ahead` days
    (C.TV_LOOK_AHEAD_DAYS when None), so the wall says what comes next. `horses`: the horse roster
    (`horse_names`)."""
    today = build_day(events, staff, now.date(), now, departments, horses)
    if today.rows:
        return today
    for i in range(1, (C.TV_LOOK_AHEAD_DAYS if look_ahead is None else look_ahead) + 1):
        day = now.date() + timedelta(days=i)
        ahead = build_day(events, staff, day, datetime.combine(day, time(0, 0)), departments, horses)
        if ahead.rows:
            ahead.ahead, ahead.today_done, ahead.today_trainings = True, today.total, today.trainings
            return ahead
    return today


# ---------------------------------------------------------------------------
# Shifts to pick up (a band along the bottom of the board)
# ---------------------------------------------------------------------------
SHIFT_KINDS = ("instructor", "staff", "volunteers")
SHIFT_TYPES = (*BOARD_TYPES, "duty")


def uncovered(kind: str, has_instructor: bool = False) -> bool:
    """Nobody to teach or run it (red, "✕"), as readiness has it: an instructor needed, or staff needed with
    nobody on it yet. Short of staff with someone already on it, or of volunteers, is orange ("!")."""
    return kind == "instructor" or (kind == "staff" and not has_instructor)


@dataclass
class Shift:
    """A booking in the coming days that still needs someone, as the wall may show it: what it is (never
    an organization's or a participant's name) and what it still needs, counted."""
    event_id: str
    start: pd.Timestamp
    end: pd.Timestamp
    what: str                                   # "Adaptive Ski lesson", "Equestrian · group", "Barn chores"
    needs: list[tuple[str, str]]                # (kind, words): ("instructor", "Needs an instructor")
    program: str = ""
    family: str = ""
    # A program manager offered it in Roundup (roundup/offers.py): the people asked pick it up on their
    # Home page. Only that it was offered: never to whom, nor who took it.
    offered: bool = False
    # Someone already teaches or runs it (readiness.has_instructor), so a staff gap is short, not uncovered.
    has_instructor: bool = False
    # A ski front- or back-of-house shift (`ski_shifts`): its part of the day as the sheet says it, "AM", "PM" or
    # "Day" (the wall says "morning", "afternoon" or "all day", never a time). "" for a booking.
    part: str = ""

    @property
    def urgent(self) -> bool:
        """Nobody to teach or run it yet (red), rather than short of people (orange)."""
        return any(uncovered(kind, self.has_instructor) for kind, _ in self.needs)


def need_words(kind: str, n: int, has_instructor: bool = False) -> str:
    """What a shift still needs, in readiness's words: 'Needs an instructor', 'Needs staff', 'Needs 2 staff',
    'Needs 1 more staff' (someone is on it already), 'Needs 1 volunteer', 'Needs 3 volunteers', 'Needs 2 horses':
    the words a lesson's row says it in, so the band and the rows never word one need two ways."""
    if kind == "volunteers":
        return f"Needs {n} {'volunteer' if n == 1 else 'volunteers'}"
    if kind == "horse":
        return f"Needs {n} {'horse' if n == 1 else 'horses'}"
    if kind == "staff" and has_instructor:
        return f"Needs {n} more staff"
    if kind == "staff" and n > 1:
        return f"Needs {n} staff"
    return needs_mod.KINDS[kind]["head"]


def open_shifts(events: pd.DataFrame, now: datetime, days: int | None = None,
                departments: list[str] | None = None, skip=(), offered: set[str] | None = None,
                volunteer_ids=frozenset(), ski_volunteers: pd.DataFrame | None = None) -> list[Shift]:
    """What still needs an instructor, staff or volunteers from `now` through the next `days` days
    (C.TV_SHIFT_DAYS, today included), soonest first: the board's own kinds of booking (lessons, sessions,
    groups, camps, trainings) and duties planned in Roundup with nobody on them. Each booking once
    (`one_each`), with what it and its hidden Salesforce twins still need (twins.needs_of), so the band asks
    for what Open needs lists. A booking already under way, an offering nobody has booked, and the ids in
    `skip` (the board's own rows say what they need) are left out. `offered`: the event ids with an offer
    still open in Roundup (offers.open_event_ids); those shifts are marked `offered`, an offer made on a
    hidden Salesforce twin included. Once someone picks one up it's filled, so it leaves the list.
    `volunteer_ids`: so a volunteer on a booking isn't taken for someone teaching or running it.
    `ski_volunteers` (the snapshot's ski volunteer sheet, None when it isn't imported): the ski team's front- and
    back-of-house shifts still short (`ski_shifts`), when Ski & Snowboard is among the programs shown."""
    offered = {str(e) for e in (offered or ())}
    ski = ski_shifts(ski_volunteers, now, days) if not departments or C.PROGRAM_DEPARTMENTS["SKI"] in departments else []
    if events.empty:
        return ski
    first, last = now.date(), now.date() + timedelta(days=(days or C.TV_SHIFT_DAYS) - 1)
    # Whole days are folded first, whatever the programs and times shown.
    evs, found, raw = _loaded(events[(events["start"].dt.date >= first) & (events["start"].dt.date <= last)])
    evs = evs[(evs["status"] != "cancelled") & ~evs["all_day"].astype(bool) & evs["event_type"].isin(SHIFT_TYPES)
              & (evs["start"] > pd.Timestamp(now)) & ~evs["event_id"].isin(set(skip))]
    if departments:
        evs = evs[evs["department"].isin(departments)]
    booked = pd.to_numeric(evs["booked"], errors="coerce").fillna(0)
    evs = evs[(evs["source"] != "portal") | (booked > 0)]
    shifts = list(ski)
    for ev in evs.to_dict("records"):
        eid = ev["event_id"]
        hidden = found.get(eid, [])
        wants = [(k, n) for k, n, _ in twins.needs_of(raw[eid], [raw[h] for h in hidden if h in raw], volunteer_ids)
                 if k in SHIFT_KINDS]
        if not wants:
            continue
        what = (ev.get("program") or "Duty") if ev["event_type"] == "duty" else label(ev)[0]
        cal = calendars.home_calendar(ev)
        on = readiness.has_instructor(raw[eid], volunteer_ids)
        shifts.append(Shift(eid, ev["start"], ev["end"], what, [(k, need_words(k, int(n), on)) for k, n in wants],
                            program=program_word(cal),
                            family=C.CALENDARS.get(cal, C.CALENDARS["other"])["family"],
                            offered=bool({str(i) for i in (eid, *hidden)} & offered), has_instructor=on))
    return sorted(shifts, key=lambda s: (s.start, s.what))


# The ski team's front- and back-of-house shifts (the ski volunteer sheet) on the band. A sheet row has no event id,
# so the wall gives each one of its own (`ski_shift_id`), the same at every refresh.
SKI_SHIFT = "ski-shift:"
PART_WORDS = {"AM": "morning", "PM": "afternoon", "Day": "all day"}


def _sheet_text(value) -> str:
    return "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value).strip()


def ski_shift_id(day, area, shift, role) -> str:
    """A ski volunteer shift's id on the wall: 'ski-shift:2026-12-12|front of house|PM|Check-in desk'."""
    return f"{SKI_SHIFT}{day}|{_sheet_text(area)}|{_sheet_text(shift)}|{_sheet_text(role)}"


def _ski_days(now: datetime, days: int | None) -> tuple[date, date]:
    return now.date(), now.date() + timedelta(days=(days or C.TV_SHIFT_DAYS) - 1)


def ski_shifts(ski_volunteers: pd.DataFrame | None, now: datetime, days: int | None = None) -> list[Shift]:
    """The ski team's front- and back-of-house shifts still short of volunteers from `now` through the next `days`
    days (C.TV_SHIFT_DAYS): the rows Open needs' Volunteers tab lists for them (needs.volunteer_spots, the ones with
    no event id: skiseason.short, less the shifts already over), one each, the same count. Counted, never named:
    "Ski front of house: Check-in desk", needing "Needs 2 volunteers", on its part of the day. None without the
    sheet (it isn't imported yet)."""
    if ski_volunteers is None:
        return []
    first, last = _ski_days(now, days)
    spots = needs_mod.volunteer_spots(None, ski_volunteers, first, last, now=now)
    if spots.empty:
        return []
    family = C.CALENDARS.get("ski", C.CALENDARS["other"])["family"]
    out = []
    for r in spots[spots["event_id"] == ""].to_dict("records"):
        area = _sheet_text(r["area"]).lower() or "volunteers"
        role = _sheet_text(r["role"]) or "Volunteer"
        out.append(Shift(ski_shift_id(r["date"], r["area"], r["shift"], r["role"]), pd.Timestamp(r["start"]),
                         pd.Timestamp(r["end"]), f"Ski {area}: {role}",
                         [("volunteers", need_words("volunteers", int(r["spots"])))], program=program_word("ski"),
                         family=family, part=_sheet_text(r["shift"])))
    return out


def ski_shift_ids(ski_volunteers: pd.DataFrame | None, now: datetime, days: int | None = None) -> set[str]:
    """Every ski volunteer shift on the sheet over the band's days, short or not (`ski_shift_id`): one that leaves
    the band and is still on the sheet was filled (`track`)."""
    if ski_volunteers is None:
        return set()
    first, last = _ski_days(now, days)
    rows = skiseason.in_range(ski_volunteers, first, last)
    return {ski_shift_id(r["date"], r["area"], r["shift"], r["role"]) for r in rows.to_dict("records")}


# ---------------------------------------------------------------------------
# What changed while the wall was up, so a change made in Roundup is seen to land
# ---------------------------------------------------------------------------
@dataclass
class Gone:
    """A lesson that left the board, or a shift that left the band, while the wall was up, and why: `kind` is
    "filled" (still on, and nobody is needed any more), "cancelled", "moved" (`new_start`: when it is now) or
    "removed" (no longer on the schedule). What it was, whom it was for and when, as the wall said them (`what`:
    "Ski lesson", "Cycling · group"; `who`: "A.B.", "8 people", "" on the band; a ski shift's `part`: "AM", "PM" or
    "Day"). `row`: it left the board's rows, else the band. `at`: when the wall saw it go. Never who made the
    change, who took a shift, or why."""
    kind: str
    what: str
    who: str
    start: pd.Timestamp
    at: datetime
    new_start: pd.Timestamp | None = None
    row: bool = False
    event_id: str = ""
    part: str = ""


# The most a wall keeps of each: lessons that left the board and shifts that left the band (newest kept).
GONE_KEPT = 3


@dataclass
class Changes:
    """Since the wall's earlier reloads: the lessons and shifts that changed or are new (with when the wall saw it),
    and what left the board or the band (`gone`, newest last). Each is kept C.TV_UPDATED_MINUTES. Never who made
    the change or who took a shift."""
    rows: dict = field(default_factory=dict)      # event id -> when the wall saw it change
    shifts: dict = field(default_factory=dict)    # event id -> when the wall saw it change (or come)
    gone: list = field(default_factory=list)      # Gone, newest last

    @property
    def filled(self) -> list:
        """The shifts filled: (what, start, when the wall saw it), newest last."""
        return [(g.what, g.start, g.at) for g in self.gone if g.kind == "filled" and not g.row]


def _row_key(r: Row) -> tuple:
    return (tuple(r.instructors), r.volunteers, r.short, r.needs, tuple(r.horses), r.section, r.resort,
            str(r.start), str(r.end), r.where, r.staffing)


# What a picture `track` keeps is made of. A picture of another kind (kept by a wall left up while Roundup's code was
# updated) is no picture: the reload after the update marks nothing, rather than every row "Just updated". 4: rows
# say programs, resorts and titles in words (roundup/words.py), so their text changed. 5: a row says its staffing in
# words where no instructor is listed (Row.staffing).
PICTURE = 5


def _shift_key(s: Shift) -> tuple:
    return (tuple(s.needs), s.offered, str(s.start), str(s.end), s.what)


def folded_in(events: pd.DataFrame):
    """For `track`: a function giving, of the event ids it is given, the ones twins.fold now leaves out (folded into
    their twin), worked out over those ids' whole days (twins.hidden pairs within the frame it is given)."""
    def hidden(ids) -> set[str]:
        ids = {str(i) for i in ids}
        if events is None or events.empty or not ids:
            return set()
        days = set(events.loc[events["event_id"].astype(str).isin(ids), "start"].dt.date)
        whole = events[events["start"].dt.date.isin(days)] if days else events.iloc[0:0]
        return {str(i) for i in twins.hidden(whole)} & ids
    return hidden


def _events_by_id(events: pd.DataFrame, ids) -> dict[str, dict]:
    ids = {str(i) for i in ids}
    if events is None or events.empty or not ids:
        return {}
    out: dict[str, dict] = {}
    for e in events[events["event_id"].astype(str).isin(ids)].to_dict("records"):
        out.setdefault(str(e["event_id"]), e)
    return out


def _why_gone(ev: dict | None, start) -> tuple[str, pd.Timestamp | None]:
    """Why a booking left the wall, from the event as it is now: not on the schedule ("removed"), "cancelled", or
    at another time ("moved", with when). ("", None) when it says nothing of the kind."""
    if ev is None:
        return "removed", None
    if ev.get("status") == "cancelled":
        return "cancelled", None
    now_at = ev.get("start")
    if now_at is not None and not pd.isna(now_at) and start is not None and pd.Timestamp(now_at) != pd.Timestamp(start):
        return "moved", pd.Timestamp(now_at)
    return "", None


def track(seen: dict | None, board: Board, shifts: list[Shift], events: pd.DataFrame, now: datetime,
          minutes: int | None = None, hidden_of=None, store_key=None,
          on_sheet: set[str] | None = None) -> tuple[dict, Changes]:
    """Compare this reload with the picture `seen` from the reloads before (None the first time). Returns
    the picture to keep for the next reload and the changes still worth showing. Pure.

    - A lesson whose people, needs, time or place changed, or one added to the day, is marked; so is a shift that
      changed, or that is new to the band (someone can't make it, a new duty with nobody on it, a booking that
      newly needs someone).
    - A lesson that left the board says why (`Gone`), when the schedule says: cancelled, moved (to when), or off the
      schedule. One that is over, folded into its Salesforce twin (`hidden_of`: given ids, those twins.fold leaves
      out; `folded_in`) or gone for any other reason says nothing.
    - A shift that left the band says so too: cancelled, moved, no longer on the schedule, or else filled (still
      ahead, nobody needed). One folded into a twin, or that started (and so left the band) says nothing. A ski
      volunteer shift, on the band until it is over, is filled while it is still on the sheet (`on_sheet`,
      `ski_shift_ids`), else off it; once over, or without `on_sheet`, nothing.
    - What a lesson's line says stays while it is news, unless the lesson is back on the board (a moved one may be
      on the band for its new day); what a shift's says, unless the shift is back on the band.

    A first look marks nothing: no picture, one of another kind (PICTURE), another day on the board or on the clock,
    or another store (`store_key`: Roundup's store was started over or reset, so what changed is no news)."""
    keep = timedelta(minutes=minutes or C.TV_UPDATED_MINUTES)
    seen = seen if seen and seen.get("picture") == PICTURE else {}
    rows = {r.event_id: _row_key(r) for r in board.rows}
    found = {s.event_id: _shift_key(s) for s in shifts}
    first = (not seen or seen.get("store") != store_key or seen.get("day") != board.day
             or seen.get("today") != now.date())
    changed_rows: dict = {}
    changed_shifts: dict = {}
    gone: list[Gone] = []
    if not first:
        changed_rows = {k: t for k, t in seen.get("changed_rows", {}).items() if now - t < keep and k in rows}
        changed_shifts = {k: t for k, t in seen.get("changed_shifts", {}).items() if now - t < keep and k in found}
        # Back where it left: what it says of the lesson or shift is no longer news.
        gone = [g for g in seen.get("gone", []) if now - g.at < keep
                and g.event_id not in (rows if g.row else found)]
        old_rows, old_shifts = seen.get("rows", {}), seen.get("shifts", {})
        for eid, key in rows.items():
            if old_rows.get(eid) != key:  # changed, or new to the day
                changed_rows[eid] = now
        for eid, key in found.items():
            if eid in old_shifts:
                if old_shifts[eid] != key:
                    changed_shifts[eid] = now
            elif eid not in old_rows:  # new to the band (one that left the board for it already says why)
                changed_shifts[eid] = now
        left_rows = [e for e in old_rows if e not in rows]
        left_shifts = [e for e in old_shifts if e not in found and e not in rows]
        if left_rows or left_shifts:
            now_ts = pd.Timestamp(now)
            booked = [e for e in [*left_rows, *left_shifts] if not str(e).startswith(SKI_SHIFT)]
            by_id = _events_by_id(events, booked)
            folded = set(hidden_of(booked)) if hidden_of is not None and booked else set()
            about_rows = seen.get("about_rows", {})
            for eid in left_rows:
                what, who, start, end = about_rows.get(eid, ("", "", None, None))
                if not what or start is None or end is None or pd.Timestamp(end) <= now_ts or str(eid) in folded:
                    continue
                kind, new = _why_gone(by_id.get(str(eid)), start)
                if kind:
                    gone.append(Gone(kind, what, who, pd.Timestamp(start), now, new, True, str(eid)))
            about = seen.get("about", {})
            for eid in left_shifts:
                what, start, part, end = about.get(eid, ("", None, "", None))
                if not what or start is None or str(eid) in folded:
                    continue
                if str(eid).startswith(SKI_SHIFT):
                    if end is None or pd.Timestamp(end) <= now_ts or on_sheet is None:
                        continue
                    kind, new = ("filled" if eid in on_sheet else "removed"), None
                else:
                    kind, new = _why_gone(by_id.get(str(eid)), start)
                    if not kind and pd.Timestamp(start) <= now_ts:
                        continue
                    kind = kind or "filled"
                gone.append(Gone(kind, what, "", pd.Timestamp(start), now, new, False, str(eid), part))
    # The newest few of each, oldest first.
    kept = {id(g) for g in [g for g in gone if g.row][-GONE_KEPT:] + [g for g in gone if not g.row][-GONE_KEPT:]}
    gone = [g for g in gone if id(g) in kept]
    picture = {"picture": PICTURE, "store": store_key, "day": board.day, "today": now.date(), "rows": rows,
               "shifts": found, "about": {s.event_id: (s.what, s.start, s.part, s.end) for s in shifts},
               "about_rows": {r.event_id: (r.lesson, r.who, r.start, r.end) for r in board.rows},
               "changed_rows": changed_rows, "changed_shifts": changed_shifts, "gone": gone}
    return picture, Changes(dict(changed_rows), dict(changed_shifts), list(gone))


def extras(r: Row) -> list[str]:
    """The line under a lesson's instructors, in words: '+ 2 volunteers', 'Horses: Biscuit, Clover' (volunteers
    counted, only roster horses named, two at most, then '+1 more', so the line stays short). What it is still short
    (`Row.short`) follows them on the same line, in its own color (views/tv.py)."""
    out = []
    if r.volunteers:
        out.append(f"+ {r.volunteers} volunteer{'s' if r.volunteers != 1 else ''}")
    if r.horses:
        out.append(f"Horse{'s' if len(r.horses) > 1 else ''}: {_first(r.horses, 2, ', ')}")
    return out


def _first(items: list[str], shown: int, sep: str) -> str:
    """The first `shown` of `items` joined by `sep`, then '+2 more' for the rest: never cut, never an ellipsis."""
    if len(items) <= shown:
        return sep.join(items)
    return f"{sep.join(items[:shown])} +{len(items) - shown} more"


def people_words(names: list[str], shown: int = 2) -> str:
    """The instructors on a row, each by first name and last initial ("Arden B."), two at most, then how many more:
    "Arden B., Wren G. +1 more". So they always fit their line on the wall."""
    return _first([people.short_name(n) for n in names], shown, ", ")


def who_words(who: str, shown: int = 4) -> str:
    """Whom a row is for: a head count or initials as they are, past four initials the first four and how many
    more ("A.B. & C.D. & E.F. & G.H. +2 more")."""
    who = str(who or "").strip()
    parts = [p for p in re.split(r"\s*&\s*", who) if p] if _INITIALS.match(who) else [who]
    return _first(parts, shown, " & ") if len(parts) > shown else who


# Every lesson row on the every-program board is the same height, two lines on the wall (the program over the
# lesson's name, the start over the end, the instructors over what is under them), so `weight` is 1 and a page holds
# C.TV_ROWS_PER_PAGE rows, less what the bands take. What makes a row fit its two lines: two instructors at most
# (`people_words`), four initials (`who_words`), two horses (`extras`), and a lesson's name past NAME_CHARS a step
# smaller (views/tv.py: tv-long). Characters to a line, rounded down from views/tv.py's columns and type sizes (the
# name has 30% of the board, the instructors 26%, who 14% and where 18%, the line under the instructors smaller).
NAME_CHARS, PEOPLE_CHARS, EXTRA_CHARS, WHO_CHARS, WHERE_CHARS = 28, 26, 40, 18, 24


def _lines(text: str, per_line: int) -> int:
    return -(-len(text) // per_line) if text else 0


def extras_text(r: Row) -> str:
    """The line under the instructors as one string (what its length is measured by)."""
    return " · ".join([*extras(r), *([f"! {r.short}"] if r.short else [])])


def long_name(r: Row) -> bool:
    """A lesson's name too long for its line at the board's size: the wall sets it a step smaller."""
    return len(r.lesson) > NAME_CHARS


def weight(r: Row) -> float:
    """How much of a page a lesson row takes: 1, every one (every row is two lines tall on the wall)."""
    return 1.0


def pages(rows: list[Row], per_page: int | None = None, max_pages: int | None = None) -> list[list[Row]]:
    """The rows in screens of `per_page` rows each (C.TV_ROWS_PER_PAGE), at most `max_pages` of them
    (C.TV_MAX_PAGES). When the rows need more, the last screen keeps its last line for what is left (`rest`,
    `left_words`: "This afternoon: 13 more lessons"), so the soonest lead and the wall never pages past three. At
    least one screen, even when empty."""
    cap = max(1, int(per_page or C.TV_ROWS_PER_PAGE))
    most = max(1, int(max_pages or C.TV_MAX_PAGES))
    out = [rows[i:i + cap] for i in range(0, len(rows), cap)]
    if len(out) > most:
        out = out[:most]
        out[-1] = out[-1][:cap - 1]
    return out or [[]]


def rest(rows: list, screens: list[list]) -> list:
    """The rows `pages` (or `lineup_pages`) left off the screens: the last ones, in the board's order."""
    shown = {id(r) for screen in screens for item in screen
             for r in (item.rows if isinstance(item, Group) else [item])}
    return [r for r in rows if id(r) not in shown]


# Parts of the day, by when a lesson starts: before noon, to 5 PM, after.
PARTS = (("morning", time(12, 0)), ("afternoon", time(17, 0)), ("evening", time.max))


def part_of_day(start) -> str:
    """'morning', 'afternoon' or 'evening' for a lesson starting at `start`."""
    at = pd.Timestamp(start).time()
    return next(name for name, until in PARTS if at < until or until == time.max)


def left_words(rows_left: list[Row], when: str = "today") -> str:
    """The last line of the last page, for the rows that didn't fit: "This afternoon: 13 more lessons" (all in one
    part of the day), "Later today: 13 more lessons" (several), trainings counted apart ("13 more lessons and 2
    trainings"). `when`: the day the board shows, "today", "tomorrow" ("Tomorrow afternoon", "Later tomorrow") or
    another ("That afternoon", "Later that day"). '' with nothing left."""
    if not rows_left:
        return ""
    trainings = sum(1 for r in rows_left if r.training)
    lessons = len(rows_left) - trainings
    words_for = {"lesson": "lessons", "training": "trainings"}

    def count(n: int, word: str, more: str = "") -> str:
        return f"{n} {more}{word if n == 1 else words_for[word]}"

    if lessons:
        counted = count(lessons, "lesson", "more ") + (f" and {count(trainings, 'training')}" if trainings else "")
    else:
        counted = count(trainings, "training", "more ")
    parts = {part_of_day(r.start) for r in rows_left}
    if len(parts) == 1:
        part = parts.pop()
        lead = {"today": f"This {part}", "tomorrow": f"Tomorrow {part}"}.get(when, f"That {part}")
    else:
        lead = {"today": "Later today", "tomorrow": "Later tomorrow"}.get(when, "Later that day")
    return f"{lead}: {counted}"


# ---------------------------------------------------------------------------
# The ski board's lineup: today's lessons grouped by start and meeting place, as a ski school's lineup board
# ---------------------------------------------------------------------------
@dataclass
class Group:
    """Lessons that start together at one place ("9:00 AM · Canyons"): a heading, then a one-line row each. `needs`:
    lessons nobody teaches yet (their own groups, first, in the No instructor look)."""
    start: pd.Timestamp
    where: str
    offsite: bool
    needs: bool
    rows: list[Row]

    @property
    def state(self) -> str:
        """The soonest state among its lessons: "now" (one is under way), "next", else "later"."""
        states = {r.state for r in self.rows}
        return next((s for s in ("now", "next") if s in states), "later")


# What a lineup's heading and a one-line row take of a page, in sixteenths of a lesson row (the every-program board's
# two-line row): a heading 5 (its type is smaller), a lesson's line 6, so a page of C.TV_ROWS_PER_PAGE rows less both
# bands holds 12 lessons in 4 groups at 1920 x 1080 (92 sixteenths). views/tv.py draws a lineup page as a grid of them.
ROW_UNITS, HEAD_UNITS, LINE_UNITS = 16, 5, 6
HEAD_WEIGHT, LINE_WEIGHT = HEAD_UNITS / ROW_UNITS, LINE_UNITS / ROW_UNITS


def lineup(rows: list[Row]) -> list[Group]:
    """The ski board's rows as a lineup: grouped by when they start and where they meet, those nobody teaches yet
    first (in time order), then the rest in time order, each group's lessons by type and initials. Every row once."""
    order = sorted(rows, key=lambda r: (not r.needs, r.start, r.offsite, r.where, r.lesson, r.who, r.event_id))
    groups: dict[tuple, Group] = {}
    for r in order:
        key = (r.needs, r.start, r.where)
        if key not in groups:
            groups[key] = Group(r.start, r.where, r.offsite, r.needs, [])
        groups[key].rows.append(r)
    return list(groups.values())


def lineup_pages(rows: list[Row], per_page: float | None = None, max_pages: int | None = None) -> list[list[Group]]:
    """The lineup in screens holding `per_page` lesson rows' room each (C.TV_ROWS_PER_PAGE), at most `max_pages`
    (C.TV_MAX_PAGES): each group a heading (HEAD_UNITS) and a line a lesson (LINE_UNITS), never a heading alone at
    the foot of a page; a group that runs onto the next page says its heading again there. When the lineup needs more
    screens than that, the last keeps a line for what is left (`rest`, `left_words`). At least one screen."""
    units = max(HEAD_UNITS + LINE_UNITS, int(round(ROW_UNITS * (per_page or C.TV_ROWS_PER_PAGE))))
    most = max(1, int(max_pages or C.TV_MAX_PAGES))
    out: list[list[Group]] = []
    page: list[Group] = []
    used = 0
    for g in lineup(rows):
        i = 0
        while i < len(g.rows):
            if page and used + HEAD_UNITS + LINE_UNITS > units:
                out.append(page)
                page, used = [], 0
            take = max(1, min(len(g.rows) - i, (units - used - HEAD_UNITS) // LINE_UNITS))
            page.append(replace(g, rows=g.rows[i:i + take]))
            used += HEAD_UNITS + take * LINE_UNITS
            i += take
    if page:
        out.append(page)
    if len(out) > most:
        out = out[:most]
        last = out[-1]
        room = units - LINE_UNITS  # the line that sums up the rest
        used = sum(HEAD_UNITS + LINE_UNITS * len(g.rows) for g in last)
        while last and used > room:
            g = last[-1]
            g.rows = g.rows[:-1]
            used -= LINE_UNITS
            if not g.rows:
                last.pop()
                used -= HEAD_UNITS
    return out or [[]]


def screen_units(screen: list[Group]) -> int:
    """How many sixteenths of a row a lineup screen's headings and lines take."""
    return sum(HEAD_UNITS + LINE_UNITS * len(g.rows) for g in screen)


def stale(imported_at: str, now: datetime, mode: str) -> float | None:
    """Minutes since the ski sheet came in, when that is past the limit (real data only)."""
    if mode != "real" or not imported_at:
        return None
    try:
        ts = pd.Timestamp(imported_at)
    except (TypeError, ValueError):
        return None
    if ts.tzinfo is not None:
        ts = ts.tz_convert(C.TIMEZONE).tz_localize(None)
    age = (pd.Timestamp(now) - ts).total_seconds() / 60
    return age if age > C.TV_STALE_MINUTES else None
