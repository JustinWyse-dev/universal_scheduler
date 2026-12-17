"""The TV boards: today's lessons for a screen people read from across the room.

Two boards, one look. `build()` is the Ski & Snowboard board from the ski sheet (the TV upstairs,
`?board=ski-tv`). `board_for()` is every program on Roundup's schedule, or the ones asked for (the lobby,
`?board=tv`, and "View as: Display"): the same merged schedule every page reads, published Roundup plans
included, so an instructor assigned in Roundup is on the wall at the next refresh. Once the day's last
lesson is over it shows the next day with lessons, so the wall is never blank.

The wall agrees with the rest of Roundup. Each booking shows once, as Home, Calendar and Open needs fold it
(`one_each`: a Salesforce offering and its Outlook or sheet twin are one row, the one that says who teaches).
Each lesson says what it still needs in readiness's words. The "Shifts to pick up" band (`open_shifts`)
lists the bookings Open needs lists, less the ones on the board above it.

Pure (no Streamlit): the builders turn the snapshot into a `Board`, `pages()` splits its rows into screens.
The page that draws it is `views/tv.py`; tests are in `tests/test_tv.py`.

Privacy (the board hangs where anyone can read it): instructor names, rider initials, head counts and horse
names only (a horse is a name on the horse roster, `horse_names`: never other equipment). Never notes,
support needs, contact details or a participant's or organization's name. Volunteers are counted, not
named. A lesson title whose rider part doesn't look like initials is cut down to initials here as well, so a
slip in the sheet can't put a name on the wall.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from importlib import import_module
from importlib.util import find_spec

import pandas as pd

from . import calendars, planning, readiness, skisync
from . import config as C
from . import needs as needs_mod
from .theme import NEEDS, NO_INSTRUCTOR

# One booking, one row: roundup/twins.py pairs a Salesforce offering with its Outlook or sheet event for Home,
# Calendar and Open needs alike, and the wall folds with it too. Until twins.py is merged into this branch,
# one_each() folds the ski sheet's copies and exact Salesforce twins itself.
twins = import_module(".twins", __package__) if find_spec(".twins", __package__) else None

SOURCE = "ski_schedule"
LESSON_TYPES = ("individual lesson", "session", "training")
_INITIALS = re.compile(r"^(?:[A-Z]\.){1,3}(?:\s*&\s*(?:[A-Z]\.){1,3})*$")
_AT = re.compile(r"\bAt ([A-Z][A-Za-z ]+)")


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
    program: str = ""      # the calendar's word for the program: "Ski", "Equestrian", "Rec" (every-program board)
    family: str = ""       # its color family (config.CALENDAR_FAMILIES), for the dot beside the word
    short: str = ""        # what it is still short, in readiness's words: "Needs 1 more staff", "Needs 1 horse"
    horses: list[str] = field(default_factory=list)  # the horses on it: names on the horse roster, nothing else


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


def build(events: pd.DataFrame, staff: pd.DataFrame, day: date, now: datetime) -> Board:
    """Everything the board shows for `day`, with each lesson's state at `now`."""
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
                        where, offsite, needs, state_of(ev["start"], ev["end"], now)))
    on_call = {s for ids in evs.loc[evs["event_type"] == "on call", "staff"] for s in ids}
    flex = {s for ids in evs.loc[evs["event_type"] == "flex", "staff"] for s in ids} - on_call
    left = [r for r in rows if r.state != "done"]
    board = Board(day, left, [r for r in left if r.needs],
                  sorted(names.get(s, s) for s in flex), sorted(names.get(s, s) for s in on_call),
                  done=len(rows) - len(left), total=len(rows))
    if not left:
        later = events[(events["source"] == SOURCE) & (events["start"].dt.date > day)
                       & events["event_type"].isin(LESSON_TYPES) & ~events["all_day"]
                       & (events["status"] != "cancelled")] if not events.empty else events
        if not later.empty:
            board.next_day = later["start"].min().date()
            board.next_count = int((later["start"].dt.date == board.next_day).sum())
    return board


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


def label(ev: dict) -> tuple[str, str]:
    """(what, who) for any program on the wall. Never an organization's or a participant's name: riders
    are initials, groups are a program and a head count. Sheet titles are '<kind> · <initials or a count>';
    Outlook titles are '<CODE> - <the rest>'."""
    title, etype = str(ev.get("title") or ""), ev.get("event_type")
    prog = _program_names(ev.get("program_code"))
    count = _people(_booked(ev))
    if " · " in title:
        kind, _, rest = title.rpartition(" · ")
        return (kind or prog or "Lesson"), (rest if _COUNT_RE.match(rest) else initials(rest))
    rest = title.split(" - ", 1)[1].strip() if " - " in title else ""
    if etype == "individual lesson":
        return (f"{prog} lesson" if prog else "Lesson"), (initials(rest) if rest else "")
    if etype in ("day group", "overnight group"):
        kind = ("school group" if ev.get("source") == "school_district"
                else "overnight group" if etype == "overnight group" else "group")
        return (f"{prog} · {kind}" if prog else kind.capitalize()), (count or "Group")
    if etype == "camp":
        return title.replace(" - ", " · "), count
    if etype == "session" and rest:
        return (f"{prog} · {rest}" if prog else rest), count
    if etype == "training":
        return title, count or "Staff training"
    return title, count


def _offering_twins(events: pd.DataFrame) -> set[str]:
    """Until twins.py is merged in (see `twins` above): Salesforce offerings that Outlook or a sheet already
    has at the very same time for the same program. The other copy says who teaches it, so it stays."""
    work = events[events["event_type"].isin(BOARD_TYPES) & ~events["all_day"].astype(bool)
                  & (events["status"] != "cancelled")]
    offers = work[work["source"] == "portal"]
    others = work[(work["source"] != "portal") & (work["program_code"] != "")]
    if offers.empty or others.empty:
        return set()
    keys = {(r["program_code"], r["start"], r["end"]) for r in others.to_dict("records")}
    return {r["event_id"] for r in offers.to_dict("records") if (r["program_code"], r["start"], r["end"]) in keys}


def one_each(events: pd.DataFrame) -> pd.DataFrame:
    """Each booking once, as Home, Calendar and Open needs show it (twins.fold): a Salesforce offering whose
    Outlook or sheet twin says who teaches it is left out (its head count rides on the twin), and so are the
    Salesforce copies of the ski sheet's lessons. An offering with no twin stays. Pairs are found within the
    frame given, so pass whole days with every program and status in them, as those pages do."""
    if events.empty:
        return events
    if twins is not None:
        return twins.fold(events)
    return events[~events["event_id"].isin(skisync.duplicate_ids(events) | _offering_twins(events))]


def horse_names(resources: pd.DataFrame | None) -> dict[str, str]:
    """The horse roster (resources of type horse) for `board_for`: resource id or name -> the name the wall
    shows. Only these are named on the wall, as horses; any other equipment on a lesson never is."""
    if resources is None or resources.empty:
        return {}
    herd = resources[resources["resource_type"] == "horse"]
    names = herd["name"].astype(str)
    return {**dict(zip(herd["resource_id"].astype(str), names)), **dict(zip(names, names))}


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
    # The whole day is folded first, as Home folds it, so a booking and its Salesforce twin pair up whatever
    # the programs shown.
    evs = one_each(events[events["start"].dt.date == day])
    evs = evs[evs["status"] != "cancelled"]
    if departments:
        evs = evs[evs["department"].isin(departments)]
    work = evs[evs["event_type"].isin(BOARD_TYPES) & ~evs["all_day"].astype(bool)]
    # A Salesforce offering nobody has booked isn't happening.
    booked = pd.to_numeric(work["booked"], errors="coerce").fillna(0)
    work = work[(work["source"] != "portal") | (booked > 0)]
    rows: list[Row] = []
    for ev in work.sort_values(["start", "title"]).to_dict("records"):
        status = readiness.status_of(ev, vols)
        what, who = label(ev)
        if ev["source"] == SOURCE:
            where, offsite = _where(ev)
        else:
            where = readiness.place(ev) or C.PROGRAMS.get(ev["program_code"], {}).get("location", "")
            offsite = where.startswith("Offsite")
            where = where.removeprefix("Offsite · ") if offsite else where
        cal = calendars.home_calendar(ev)
        rows.append(Row(
            ev["event_id"], ev["start"], ev["end"], what, who,
            [names.get(s, s) for s in ev["staff"] if s not in vols], _volunteers(ev, vols),
            where, offsite, status.key == NO_INSTRUCTOR, state_of(ev["start"], ev["end"], now),
            program=calendars.tag(cal), family=C.CALENDARS.get(cal, C.CALENDARS["other"])["family"],
            short=status.label if status.key == NEEDS else "",
            horses=list(dict.fromkeys(herd[str(h)] for h in ev["equipment"] if str(h) in herd))))
    on_call = {s for ids in evs.loc[evs["event_type"] == "on call", "staff"] for s in ids}
    flex = {s for ids in evs.loc[evs["event_type"] == "flex", "staff"] for s in ids} - on_call
    left = [r for r in rows if r.state != "done"]
    return Board(day, left, [r for r in left if r.needs],
                 sorted(names.get(s, s) for s in flex), sorted(names.get(s, s) for s in on_call),
                 done=len(rows) - len(left), total=len(rows))


def board_for(events: pd.DataFrame, staff: pd.DataFrame, now: datetime, departments: list[str] | None = None,
              look_ahead: int = 7, horses: dict[str, str] | None = None) -> Board:
    """Today's board; once today's last lesson is over, the next day with lessons (within `look_ahead`
    days), so the wall always says what comes next. `horses`: the horse roster (`horse_names`)."""
    today = build_day(events, staff, now.date(), now, departments, horses)
    if today.rows:
        return today
    for i in range(1, look_ahead + 1):
        day = now.date() + timedelta(days=i)
        ahead = build_day(events, staff, day, datetime.combine(day, time(0, 0)), departments, horses)
        if ahead.rows:
            ahead.ahead, ahead.today_done = True, today.total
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

    @property
    def urgent(self) -> bool:
        """Nobody to teach or run it yet (red), rather than short of people (orange)."""
        return any(uncovered(kind, self.has_instructor) for kind, _ in self.needs)


def need_words(kind: str, n: int, has_instructor: bool = False) -> str:
    """What a shift still needs, in readiness's words where it has words for it: 'Needs an instructor',
    'Needs staff', 'Needs 2 staff', 'Needs 1 more staff' (someone is on it already), 'Needs 2 horses'.
    Volunteers are spots to fill: '1 volunteer spot', '3 volunteer spots'."""
    if kind == "volunteers":
        return f"{n} volunteer {'spot' if n == 1 else 'spots'}"
    if kind == "horse":
        return f"Needs {n} {'horse' if n == 1 else 'horses'}"
    if kind == "staff" and has_instructor:
        return f"Needs {n} more staff"
    if kind == "staff" and n > 1:
        return f"Needs {n} staff"
    return needs_mod.KINDS[kind]["head"]


def open_shifts(events: pd.DataFrame, now: datetime, days: int | None = None,
                departments: list[str] | None = None, skip=(), offered: set[str] | None = None,
                volunteer_ids=frozenset()) -> list[Shift]:
    """What still needs an instructor, staff or volunteers from `now` through the next `days` days
    (C.TV_SHIFT_DAYS, today included), soonest first: the board's own kinds of booking (lessons, sessions,
    groups, camps, trainings) and duties planned in Roundup with nobody on them. Each booking once, folded as
    Open needs folds it (`one_each`), so the band lists the bookings that page lists. A booking already under
    way, an offering nobody has booked, and the ids in `skip` (the board's own rows say what they need) are
    left out. `offered`: the event ids with an offer still open in Roundup (offers.open_event_ids); those
    shifts are marked `offered`. Once someone picks one up it's filled, so it leaves the list.
    `volunteer_ids`: so a volunteer on a booking isn't taken for someone teaching or running it."""
    offered = {str(e) for e in (offered or ())}
    if events.empty:
        return []
    first, last = now.date(), now.date() + timedelta(days=(days or C.TV_SHIFT_DAYS) - 1)
    # Whole days are folded first, as Open needs folds them, whatever the programs and times shown.
    evs = one_each(events[(events["start"].dt.date >= first) & (events["start"].dt.date <= last)])
    evs = evs[(evs["status"] != "cancelled") & ~evs["all_day"].astype(bool) & evs["event_type"].isin(SHIFT_TYPES)
              & (evs["start"] > pd.Timestamp(now)) & ~evs["event_id"].isin(set(skip))]
    if departments:
        evs = evs[evs["department"].isin(departments)]
    booked = pd.to_numeric(evs["booked"], errors="coerce").fillna(0)
    evs = evs[(evs["source"] != "portal") | (booked > 0)]
    found = needs_mod.open_needs(evs)
    if found.empty:
        return []
    found = found[found["kind"].isin(SHIFT_KINDS)]
    by_id = {ev["event_id"]: ev for ev in evs.to_dict("records")}
    shifts = []
    for eid, grp in found.groupby("event_id", sort=False):
        ev = by_id[eid]
        what = (ev.get("program") or "Duty") if ev["event_type"] == "duty" else label(ev)[0]
        cal = calendars.home_calendar(ev)
        on = readiness.has_instructor(ev, volunteer_ids)
        shifts.append(Shift(eid, ev["start"], ev["end"], what,
                            [(k, need_words(k, int(n), on)) for k, n in zip(grp["kind"], grp["count"])],
                            program=calendars.tag(cal),
                            family=C.CALENDARS.get(cal, C.CALENDARS["other"])["family"],
                            offered=str(eid) in offered, has_instructor=on))
    return sorted(shifts, key=lambda s: (s.start, s.what))


# ---------------------------------------------------------------------------
# What changed while the wall was up, so a change made in Roundup is seen to land
# ---------------------------------------------------------------------------
@dataclass
class Changes:
    """Since the wall's earlier reloads: the lessons and shifts whose people or needs changed (with when the
    wall saw it), and the shifts that were filled (they left the band though the booking is still ahead).
    Each is kept C.TV_UPDATED_MINUTES. Never who made the change or who took a shift."""
    rows: dict = field(default_factory=dict)      # event id -> when the wall saw it change
    shifts: dict = field(default_factory=dict)    # event id -> when the wall saw it change
    filled: list = field(default_factory=list)    # (what, start, when the wall saw it), newest last


def _row_key(r: Row) -> tuple:
    return (tuple(r.instructors), r.volunteers, r.short, r.needs, tuple(r.horses))


def _shift_key(s: Shift) -> tuple:
    return (tuple(s.needs), s.offered)


def track(seen: dict | None, board: Board, shifts: list[Shift], events: pd.DataFrame, now: datetime,
          minutes: int | None = None) -> tuple[dict, Changes]:
    """Compare this reload with the picture `seen` from the reloads before (None the first time). Returns
    the picture to keep for the next reload and the changes still worth showing. A lesson added to the day
    counts as a change; a shift that left the band counts as filled only if its booking is still on the
    schedule, not cancelled and still ahead (one that started or moved onto the board's rows doesn't). Pure."""
    keep = timedelta(minutes=minutes or C.TV_UPDATED_MINUTES)
    seen = seen or {}
    rows = {r.event_id: _row_key(r) for r in board.rows}
    found = {s.event_id: _shift_key(s) for s in shifts}
    about = {**seen.get("about", {}), **{s.event_id: (s.what, s.start) for s in shifts}}
    changed_rows = {k: t for k, t in seen.get("changed_rows", {}).items() if now - t < keep and k in rows}
    changed_shifts = {k: t for k, t in seen.get("changed_shifts", {}).items() if now - t < keep and k in found}
    filled = [f for f in seen.get("filled", []) if now - f[2] < keep]
    if seen:
        same_day = seen.get("day") == board.day
        for eid, key in rows.items():
            old = seen.get("rows", {}).get(eid)
            if (old is not None and old != key) or (old is None and same_day):
                changed_rows[eid] = now
        for eid, key in found.items():
            old = seen.get("shifts", {}).get(eid)
            if old is not None and old != key:
                changed_shifts[eid] = now
        gone = set(seen.get("shifts", {})) - set(found) - set(rows)
        if gone and not events.empty:
            ahead = events[events["event_id"].isin(gone) & (events["status"] != "cancelled")
                           & (events["start"] > pd.Timestamp(now))]
            for eid in ahead["event_id"]:
                what, start = about.get(eid, ("", None))
                if what and start is not None:
                    filled.append((what, start, now))
    filled = filled[-3:]
    picture = {"day": board.day, "rows": rows, "shifts": found,
               "about": {k: v for k, v in about.items() if k in found},
               "changed_rows": changed_rows, "changed_shifts": changed_shifts, "filled": filled}
    return picture, Changes(dict(changed_rows), dict(changed_shifts), list(filled))


def lesson_days(events: pd.DataFrame) -> list[date]:
    if events.empty:
        return []
    ev = events[(events["source"] == SOURCE) & events["event_type"].isin(LESSON_TYPES) & ~events["all_day"]
                & (events["status"] != "cancelled")]
    return sorted(set(ev["start"].dt.date))


def demo_day(events: pd.DataFrame, today: date) -> date:
    """Sample data only: today if the sample ski sheet has lessons then, else its next (or last) lesson day,
    so the demo board is never empty just because the invented season has moved on."""
    days = lesson_days(events)
    if not days or today in days:
        return today
    later = [d for d in days if d >= today]
    return later[0] if later else days[-1]


def pages(rows: list[Row], per_page: int | None = None) -> list[list[Row]]:
    """The rows in screens of `per_page` (at least one screen, even when empty)."""
    per_page = max(1, per_page or C.TV_ROWS_PER_PAGE)
    return [rows[i:i + per_page] for i in range(0, len(rows), per_page)] or [[]]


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
