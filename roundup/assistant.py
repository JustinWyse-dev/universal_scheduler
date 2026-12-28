"""A person's day and week beside a choice, like Outlook's Scheduling Assistant (pure; no Streamlit).

Picking someone for a booking, or moving one, is easier with their day in view: what they're on and when, the
hours they usually work, their time off, what they said they can't make, and whether the time asked for is free.
This module works that out from Roundup's own merged schedule (`ctx.snap.events`: plans and answers laid over the
calendars) and its plans; views/day_panel.py draws it, one person (`person_panel`) or everyone on staff working
that day (`team_panel`).

- `day_rows` gives one Row per staff member: each booking that day as a Block (title, its codes said in words as
  words.title says them, "Archery · Morning Group"; start, end, its calendar's key from config.CALENDARS, its event
  id), their usual hours (planning.hours_on, read past a day or part of one
  they took off: usual_plans), their time off (Outlook's and
  Roundup's, "Time off", never a reason or the entry's own title), what they said they can't make, and, given a
  `proposed` time, whether it clashes. A clash follows the double-booking rule (rules.check_staff_double_booking):
  a shift is the window someone works, so a program inside their shift is fine; two shifts or two programs at once
  are not; one booking seen in two systems, or two entries for one activity, never clash; an optional gathering
  is only invited.
- Volunteers are never a row: `volunteers_working` counts them.
- `hours` fits the day's hours as the Calendar's time grid does (views/calendar_view.fit_hours: the working day,
  stretched to what is on screen). `all_free` asks whether everyone in some rows is free at a time.
- `shifts`, `on_call` and `open_shift` read a Row for the Team day's lanes (views/team_day.py): their shifts, when
  they're on call (all day, or a timed entry), and whether a shift has no lesson, program or training in it.
- `week_line` sums the person's week as My schedule and Staff & hours do ("32 of 41 hours this week · days off
  Sat, Sun"), with the proposed booking added when there is one.

Nothing here writes, and nothing names a volunteer or gives a reason for time off.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, time, timedelta

import pandas as pd

from . import config as C
from . import planning, rules, words

WORK_HOURS = (8, 17)  # always shown, on the Calendar's time grid too (views/calendar_view.WORK_HOURS)
NOT_BOOKINGS = ("time off", "banner", "closure")  # never a block of someone's time
THIS = "This booking"  # what a proposed time is called when it has no title of its own
OFF = "Time off"
ASKED = "Time off asked for"
CANT = "Can't make it"
VOLUNTEER_ROLE = "volunteer"


# ---------------------------------------------------------------------------
# What the panel takes and gives
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Proposed:
    """A time being considered for someone: a booking they'd be added to, one being moved, or a new one."""
    start: pd.Timestamp
    end: pd.Timestamp
    title: str = THIS
    event_id: str = ""     # the booking itself, if it exists: its own block never clashes with it
    event_type: str = ""   # a shift clashes only with another shift (the double-booking rule)

    @property
    def shift(self) -> bool:
        return self.event_type in C.SHIFT_EVENT_TYPES


def proposal(value) -> Proposed | None:
    """`proposed` as the panel takes it: None, a Proposed, a (start, end[, title]) tuple, or a booking (a dict or
    a row with start and end, and its event_id, title and event_type when it has them)."""
    if value is None or isinstance(value, Proposed):
        return value
    if isinstance(value, (tuple, list)):
        start, end, *rest = value
        return Proposed(pd.Timestamp(start), pd.Timestamp(end), str(rest[0]) if rest and rest[0] else THIS)
    get = value.get if hasattr(value, "get") else (lambda k, d=None: getattr(value, k, d))
    named = words.title(value) if hasattr(value, "get") else str(get("title") or "")
    return Proposed(pd.Timestamp(get("start")), pd.Timestamp(get("end")), named or THIS,
                    str(get("event_id") or ""), str(get("event_type") or ""))


@dataclass(frozen=True)
class Block:
    """One booking in someone's day (its times as booked; the panel clips them to the day it shows)."""
    event_id: str
    title: str
    start: pd.Timestamp
    end: pd.Timestamp
    cal: str               # a key of config.CALENDARS ("other" when it has none)
    event_type: str
    draft: bool = False    # laid over the schedule in Roundup and not published yet (planners only see it)
    optional: bool = False  # an optional gathering (rules.is_gathering): never a clash, only "invited"

    @property
    def shift(self) -> bool:
        return self.event_type in C.SHIFT_EVENT_TYPES

    @property
    def when(self) -> str:
        """'9:00 AM–10:30 AM'."""
        return rules.fmt_range(self.start, self.end)


@dataclass(frozen=True)
class Span:
    """Time off on the day shown, clipped to it. Never a reason, never the calendar entry's own title."""
    start: pd.Timestamp
    end: pd.Timestamp
    all_day: bool = False
    asked: bool = False    # asked for in Roundup and not approved yet

    @property
    def words(self) -> str:
        """'Time off', 'Time off asked for', with its hours when it is part of the day."""
        base = ASKED if self.asked else OFF
        return base if self.all_day else f"{base}, {rules.fmt_range(self.start, self.end)}"


@dataclass
class Row:
    """One staff member's day, and how the proposed time sits with it."""
    staff_id: str
    name: str
    role: str
    department: str
    day: date
    blocks: list[Block] = field(default_factory=list)     # timed bookings that day, by start
    all_day: list[Block] = field(default_factory=list)    # all-day entries (on duty, on call), never time off
    usual: list[tuple[time, time]] | None = None          # hours_on past time off: None nothing on file, [] off
    off: list[Span] = field(default_factory=list)         # time off (in Outlook, or approved in Roundup)
    asked: list[Span] = field(default_factory=list)       # time off asked for in Roundup, not approved yet
    cant: list[Block] = field(default_factory=list)       # bookings they said they can't make
    hours: float = 0.0                                    # that day's hours (rules.staff_daily_hours)
    proposed: Proposed | None = None
    clash: list[Block] = field(default_factory=list)      # bookings that rule the proposed time out
    invited: list[Block] = field(default_factory=list)    # optional gatherings then
    off_then: bool = False
    asked_then: bool = False
    outside: bool = False      # the proposed time is outside their usual hours (or they usually don't work then)
    on_shift: bool = False     # the proposed time falls inside one of their shifts
    on_this: bool = False      # already on the proposed booking
    said_no: bool = False      # said they can't make the proposed booking
    recs: dict = field(default_factory=dict, repr=False, compare=False)  # event_id -> the booking (clash checks)

    @property
    def free(self) -> bool:
        """Free for the proposed time: nothing booked then that the double-booking rule counts, no time off."""
        return not (self.clash or self.off_then)

    @property
    def usual_words(self) -> str:
        """'Usually works 9:00 AM–5:00 PM', 'Usually off this day' or 'No usual hours on file'."""
        if self.usual is None:
            return "No usual hours on file"
        spans = [(a, b) for a, b in self.usual if a is not None and b is not None]
        if not spans:
            return "Usually off this day"
        return "Usually works " + ", ".join(rules.fmt_range(a, b) for a, b in spans)

    @property
    def ids(self) -> list[str]:
        """Every booking of theirs that day, all-day entries first (what their name opens)."""
        return list(dict.fromkeys([b.event_id for b in self.all_day] + [b.event_id for b in self.blocks]))


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _on_day(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """Everything that touches the day (ui.on_day)."""
    if events is None or events.empty:
        return events if events is not None else pd.DataFrame()
    start = pd.Timestamp(day)
    return events[(events["start"] < start + pd.Timedelta(days=1)) & (events["end"] > start)]


def _in_range(events: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    """Everything that touches first..last, both included (ui.in_range)."""
    if events is None or events.empty:
        return events if events is not None else pd.DataFrame()
    return events[(events["start"] < pd.Timestamp(last) + pd.Timedelta(days=1)) & (events["end"] > pd.Timestamp(first))]


def _people(staff: pd.DataFrame | None) -> dict[str, dict]:
    if staff is None or staff.empty:
        return {}
    return {str(r["staff_id"]): r for r in staff.to_dict("records")}


def _volunteers(staff: pd.DataFrame | None) -> set[str]:
    if staff is None or staff.empty:
        return set()
    return set(staff.loc[staff["role"] == VOLUNTEER_ROLE, "staff_id"].astype(str))


def _cal(ev) -> str:
    cal = str(ev.get("cal") or "")
    return cal if cal in C.CALENDARS else "other"


def _block(ev) -> Block:
    """A booking as a Block, its title in words (words.title: "AR - Morning Group" reads "Archery · Morning Group",
    a van's trip "Van 12 · School field trip"), as every grid and line that names it says it."""
    return Block(str(ev["event_id"]), words.title(ev), pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"]),
                 _cal(ev), str(ev.get("event_type") or ""), draft=planning.is_draft(ev),
                 optional=rules.is_gathering(ev))


def _declined(ev, plans: planning.Plans | None) -> set[str]:
    """Who said they can't make this booking (offers.decliners, without importing the offers)."""
    return set(planning.declined_by(ev)) | planning.decliners(plans, str(ev["event_id"]))


def _staff_of(ev) -> list[str]:
    staff = ev.get("staff")
    return [str(s) for s in staff] if isinstance(staff, (list, tuple)) else []


def _record(events: pd.DataFrame | None, event_id: str) -> dict | None:
    if not event_id or events is None or events.empty:
        return None
    hit = events[events["event_id"] == event_id]
    return hit.iloc[0].to_dict() if not hit.empty else None


def _clip(start, end, day: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    d0 = pd.Timestamp(day)
    return max(pd.Timestamp(start), d0), min(pd.Timestamp(end), d0 + pd.Timedelta(days=1))


def _overlaps(a0, a1, b0, b1) -> bool:
    return pd.Timestamp(a0) < pd.Timestamp(b1) and pd.Timestamp(b0) < pd.Timestamp(a1)


def _num(hours: float) -> str:
    """32, 32.5: an hour count as a reader says it."""
    return f"{round(float(hours), 1):g}"


def _wd(d: date) -> str:
    return f"{d:%a}"


# ---------------------------------------------------------------------------
# Time off on a day: Outlook's and Roundup's, as "Time off"
# ---------------------------------------------------------------------------
def _outlook_off(day_events: pd.DataFrame, staff_id: str, day: date) -> list[Span]:
    if day_events is None or day_events.empty:
        return []
    off = day_events[(day_events["event_type"] == "time off") & (day_events["status"] != "cancelled")]
    out = []
    for ev in off.to_dict("records"):
        if staff_id not in _staff_of(ev):
            continue
        start, end = _clip(ev["start"], ev["end"], day)
        whole = bool(ev.get("all_day")) or (start <= pd.Timestamp(day) and end >= pd.Timestamp(day) + pd.Timedelta(days=1))
        out.append(Span(start, end, all_day=whole))
    return out


def _roundup_off(plans: planning.Plans | None, staff_id: str, day: date) -> list[Span]:
    """Time off kept in Roundup that day, approved or asked for ("proposed")."""
    exc = plans.availability_exceptions if plans is not None else None
    if exc is None or exc.empty or "kind" not in exc.columns:
        return []
    exc = exc[(exc["staff_id"] == staff_id) & (exc["kind"] == "off") & exc["status"].isin(["approved", "proposed"])
              & (exc["day"].astype(str).str[:10] == day.isoformat())]
    out = []
    d0 = pd.Timestamp(day)
    for r in exc.to_dict("records"):
        a, b = planning._t(r.get("start_time")), planning._t(r.get("end_time"))
        asked = str(r["status"]) != "approved"
        if a is None:
            out.append(Span(d0, d0 + pd.Timedelta(days=1), all_day=True, asked=asked))
        else:
            end = pd.Timestamp.combine(day, b) if b is not None else d0 + pd.Timedelta(days=1)
            out.append(Span(pd.Timestamp.combine(day, a), end, asked=asked))
    return out


def usual_plans(plans: planning.Plans | None) -> planning.Plans | None:
    """The plans without the time off kept in Roundup: the hours someone usually works (planning.hours_on), read past
    a day or part of one they took off, which shows as time off of its own (a day off isn't a day they usually have
    off)."""
    exc = plans.availability_exceptions if plans is not None else None
    if exc is None or exc.empty or "kind" not in exc.columns or not (exc["kind"] == "off").any():
        return plans
    return replace(plans, availability_exceptions=exc[exc["kind"] != "off"])


def time_off(day_events: pd.DataFrame, plans: planning.Plans | None, staff_id: str, day: date) -> list[Span]:
    """The person's time off that day, each span once, whole days first: Outlook's time off entries and the time
    off kept in Roundup (approved, or asked for and marked `asked`). Never a reason."""
    found = _outlook_off(day_events, staff_id, day) + _roundup_off(plans, staff_id, day)
    seen, out = set(), []
    for s in sorted(found, key=lambda s: (not s.all_day, s.asked, s.start, s.end)):
        key = (s.start, s.end, s.asked)
        if key in seen or (s.asked and any(o.all_day and not o.asked for o in out)):
            continue  # asked for on a day already off: nothing more to say
        seen.add(key)
        out.append(s)
    return out


# ---------------------------------------------------------------------------
# A clash with a proposed time
# ---------------------------------------------------------------------------
def _identity(like, events: pd.DataFrame | None = None) -> dict | None:
    """The booking a proposed time is for, as the rules read it (to know its twins and its other entries), or
    None for a new time with no booking behind it."""
    if like is None:
        return None
    if isinstance(like, Proposed):
        rec = _record(events, like.event_id)
        if rec is not None:
            return rec
        return {"event_id": like.event_id, "source": "candidate", "event_type": like.event_type,
                "title": like.title, "program_code": "", "group_name": "", "start": like.start, "end": like.end}
    rec = like.to_dict() if isinstance(like, pd.Series) else dict(like)
    return rec if rec.get("event_id") else None


def _kind(like) -> str:
    """The event_type of what a time is for (a Proposed, or a booking as a dict or row, a new one with no event_id
    too); "" for none."""
    if like is None:
        return ""
    if isinstance(like, Proposed):
        return like.event_type
    get = like.get if hasattr(like, "get") else (lambda k, d=None: getattr(like, k, d))
    return str(get("event_type") or "")


def clashing(row: Row, start, end, like=None) -> list[Block]:
    """The row's bookings that rule out start..end for them, by the double-booking rule: an overlap of two shifts
    or two programs (a program inside their shift is how a shift works). Never the booking `like` itself (a
    Proposed, or the booking as a dict or row), its twin in another system or another entry for the same activity
    (rules.same_booking, same_activity), nor an optional gathering."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    ident = _identity(like)
    shift = _kind(like) in C.SHIFT_EVENT_TYPES
    own = str(ident.get("event_id") or "") if ident else ""
    out = []
    for b in row.blocks:
        if b.optional or (own and b.event_id == own) or not _overlaps(b.start, b.end, start, end) or b.shift != shift:
            continue
        rec = row.recs.get(b.event_id)
        if ident is not None and rec is not None and ident.get("source") != "candidate" and (
                rules.same_booking(ident, rec) or rules.same_activity(ident, rec)):
            continue
        out.append(b)
    return out


def off_during(row: Row, start, end, *, asked: bool = False) -> bool:
    """Is the person on time off (approved, or with asked=True asked for) at any moment from start to end?"""
    spans = row.asked if asked else row.off
    return any(_overlaps(s.start, s.end, start, end) for s in spans)


def all_free(rows: list[Row], start, end, like=None) -> bool:
    """Is everyone in `rows` free from start to end: no clash by the double-booking rule (clashing, `like` being
    the booking the time is for) and no time off then?"""
    return all(not clashing(r, start, end, like) and not off_during(r, start, end) for r in rows)


def busy_count(rows: list[Row], start, end, like=None) -> int:
    """How many of `rows` are busy or on time off from start to end."""
    return sum(1 for r in rows if clashing(r, start, end, like) or off_during(r, start, end))


# ---------------------------------------------------------------------------
# Rows: one staff member each
# ---------------------------------------------------------------------------
def day_rows(events: pd.DataFrame, staff: pd.DataFrame, plans: planning.Plans | None, day: date, staff_ids, *,
             proposed=None) -> list[Row]:
    """One Row per staff member in `staff_ids` (in that order, each once; volunteers left out), for `day`: their
    bookings, usual hours, time off and what they said they can't make, read from the merged schedule (pass
    ctx.snap.events: plans, drafts for those who see them and answers already laid over it). With `proposed`
    (see proposal()), whether that time clashes for them, and why."""
    prop = proposal(proposed)
    people, vols = _people(staff), _volunteers(staff)
    day_all = _on_day(events, day)
    act = day_all[day_all["status"] != "cancelled"] if not day_all.empty else day_all
    recs = act.to_dict("records") if not act.empty else []
    declined = {str(ev["event_id"]): _declined(ev, plans) for ev in recs}
    daily = rules.staff_daily_hours(act) if not act.empty else pd.DataFrame()
    if not daily.empty:
        daily = daily[daily["date"] == day]
    day_hours = dict(zip(daily["staff_id"].astype(str), daily["hours"])) if not daily.empty else {}
    ident = _identity(prop, events) if prop is not None else None
    own = _record(events, prop.event_id) if prop is not None and prop.event_id else None
    usual = usual_plans(plans)
    rows = []
    for sid in dict.fromkeys(str(s) for s in staff_ids if s):
        if sid in vols:
            continue
        person = people.get(sid, {})
        row = Row(sid, str(person.get("name") or ""), str(person.get("role") or ""),
                  str(person.get("department") or ""), day, hours=float(day_hours.get(sid, 0.0)))
        for ev in recs:
            eid = str(ev["event_id"])
            if ev["event_type"] in NOT_BOOKINGS:
                continue
            if sid in declined[eid]:
                row.cant.append(_block(ev))
            elif planning.on_it(ev, sid):
                if ev.get("all_day"):
                    row.all_day.append(_block(ev))
                else:
                    row.blocks.append(_block(ev))
                    row.recs[eid] = ev
        row.blocks.sort(key=lambda b: (b.start, b.end, b.title))
        row.cant.sort(key=lambda b: (b.start, b.title))
        spans = time_off(day_all, plans, sid, day)
        row.off = [s for s in spans if not s.asked]
        row.asked = [s for s in spans if s.asked]
        row.usual = planning.hours_on(usual, sid, day) if usual is not None else None
        if prop is not None:
            _judge(row, prop, ident, own, plans)
        rows.append(row)
    return rows


def _judge(row: Row, prop: Proposed, ident: dict | None, own: dict | None, plans: planning.Plans | None) -> None:
    """How the proposed time sits with this person's day (the Row's proposed, clash and flags)."""
    row.proposed = prop
    like = ident if ident is not None else prop
    row.clash = clashing(row, prop.start, prop.end, like)
    row.invited = [b for b in row.blocks if b.optional and _overlaps(b.start, b.end, prop.start, prop.end)]
    row.off_then = off_during(row, prop.start, prop.end)
    row.asked_then = not row.off_then and off_during(row, prop.start, prop.end, asked=True)
    row.on_shift = not prop.shift and any(b.shift and b.start <= prop.start and prop.end <= b.end for b in row.blocks)
    if own is not None:
        row.on_this = planning.on_it(own, row.staff_id)
        row.said_no = row.staff_id in _declined(own, plans)
    if row.usual is not None:  # as planning.available asks it
        start, end = prop.start.time(), prop.end.time()
        row.outside = not any(a <= start and end <= b for a, b in row.usual if a is not None and b is not None)


STANDING_BY = ("on call", "flex")  # needs.STANDING_BY: the ski sheet's all-day markers of a day standing by


def verdict(row: Row) -> list[tuple[str, str]]:
    """What the panel says beside a person about the proposed time, most important first: (kind, words), kind
    "ok", "busy", "info" or "no". Nothing without a proposed time. Never a reason for time off."""
    if row.proposed is None:
        return []
    out: list[tuple[str, str]] = []
    if row.said_no:
        out.append(("no", "Said they can't make this one"))
    if row.on_this:
        out.append(("ok", "On this booking"))
    if row.off_then:
        out.append(("busy", "On time off then"))
    if row.clash:
        first = row.clash[0]
        more = f" and {len(row.clash) - 1} more" if len(row.clash) > 1 else ""
        out.append(("busy", f"Busy then: {first.title}, {first.when}{more}"))
    standing_by = any(b.event_type in STANDING_BY for b in row.all_day)  # the ski sheet's on call: a working day
    if not (row.said_no or row.on_this or row.off_then or row.clash):
        out.insert(0, ("ok", "Free then, on their shift" if row.on_shift else (
            "Free then, on call" if standing_by else "Free then")))
    if row.asked_then:
        out.append(("info", "Asked for time off then"))
    if row.invited:
        out.append(("info", f"Invited to {row.invited[0].title} then"))
    if row.usual is not None and row.outside and not standing_by:
        spans = [(a, b) for a, b in row.usual if a is not None and b is not None]
        out.append(("info", "Usually off this day" if not spans else "Outside their usual hours"))
    return out


# ---------------------------------------------------------------------------
# Who's working that day (Home's Who's working), volunteers counted
# ---------------------------------------------------------------------------
def _work_on(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """The work that starts this day, one row per person and booking (home._day_work)."""
    day_all = _on_day(rules.active(events) if events is not None and not events.empty else events, day)
    if day_all is None or day_all.empty:
        return pd.DataFrame(columns=["staff_id", "start"])
    work = rules._work(day_all)
    return work[work["start"].dt.date == day] if not work.empty else work


def working(events: pd.DataFrame, staff: pd.DataFrame, day: date) -> list[str]:
    """Everyone on staff working this day (staff ids, as Home's Who's working lists them): by department, then
    name. Never a volunteer."""
    work = _work_on(events, day)
    if work.empty:
        return []
    people, vols = _people(staff), _volunteers(staff)
    ids = [str(s) for s in dict.fromkeys(work["staff_id"]) if str(s) not in vols]

    def key(sid):
        p = people.get(sid, {})
        return str(p.get("department") or ""), str(p.get("name") or sid)
    return sorted(ids, key=key)


def volunteers_working(events: pd.DataFrame, staff: pd.DataFrame, day: date) -> int:
    """How many volunteers have time on the shared calendars this day: counted, never named."""
    work = _work_on(events, day)
    return 0 if work.empty else len(set(work["staff_id"].astype(str)) & _volunteers(staff))


def volunteers_line(n: int) -> str:
    """The one line about volunteers under everyone's day, or "" with none (as on Home and Staff & hours)."""
    return (f"Volunteers aren't listed here. {n} {'has' if n == 1 else 'have'} time on the shared calendars "
            "this day.") if n else ""


# ---------------------------------------------------------------------------
# A person's shifts and on call (the Team day's lanes, views/team_day.py)
# ---------------------------------------------------------------------------
ON_CALL = "on call"
ASSIGNED_TYPES = (*C.PROGRAM_EVENT_TYPES, "training")  # what counts as work handed to someone inside a shift


def shifts(row: Row) -> list[Block]:
    """The person's shifts that day (a staff shift or a GF shift: the window they work), by start."""
    return [b for b in row.blocks if b.shift]


def on_call(row: Row) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """When the person is on call that day, each (start, end) clipped to the day and by start: an all-day "on call"
    entry is the whole day, a timed one its own hours."""
    spans = [_clip(pd.Timestamp(row.day), pd.Timestamp(row.day) + pd.Timedelta(days=1), row.day)
             for b in row.all_day if b.event_type == ON_CALL]
    spans += [_clip(b.start, b.end, row.day) for b in row.blocks if b.event_type == ON_CALL]
    return sorted(s for s in spans if s[1] > s[0])


def open_shift(row: Row) -> bool:
    """Is one of the person's shifts open: no lesson, program or training of theirs (ASSIGNED_TYPES) falls inside it?
    Someone on shift with nothing assigned is free to take a lesson that needs an instructor."""
    work = [b for b in row.blocks if b.event_type in ASSIGNED_TYPES and not b.optional]
    return any(not any(_overlaps(w.start, w.end, s.start, s.end) for w in work) for s in shifts(row))


# ---------------------------------------------------------------------------
# The day's hours on screen
# ---------------------------------------------------------------------------
def fit_hours(records: list[dict], first: date, last: date) -> tuple[int, int]:
    """(first hour, last hour) of a time grid: the working day, stretched to every timed event between first and
    last. The Calendar's time grid uses it too (views/calendar_view.fit_hours): one that runs past midnight
    stretches it only to the hour it starts in and the hour it ends in, where those days are shown."""
    lo, hi = WORK_HOURS
    start0, end0 = pd.Timestamp(first), pd.Timestamp(last) + pd.Timedelta(days=1)
    for ev in records:
        if ev.get("all_day"):
            continue
        start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
        if end <= start0 or start >= end0:
            continue
        if end <= start.normalize() + pd.Timedelta(days=1):  # one day (perhaps up to midnight)
            lo = min(lo, start.hour)
            hi = max(hi, 24 if end.normalize() > start.normalize() else end.hour + (1 if end.minute or end.second else 0))
            continue
        if start >= start0:  # it starts on screen: the hour it starts in
            lo, hi = min(lo, start.hour), max(hi, start.hour + 1)
        if end <= end0:  # it ends on screen: the hour it ends in
            ends = end - pd.Timedelta(microseconds=1)
            lo, hi = min(lo, ends.hour), max(hi, ends.hour + 1)
    return lo, hi


def hours(rows: list[Row], proposed=None) -> tuple[int, int]:
    """(first hour, last hour) to show for these rows' day: the working day, stretched to every booking, time off,
    usual hours and the proposed time, each clipped to the day (a booking into the night shows to midnight)."""
    prop = proposal(proposed)
    if prop is None:
        prop = next((r.proposed for r in rows if r.proposed is not None), None)
    if rows:
        day = rows[0].day
    elif prop is not None:
        day = prop.start.date()
    else:  # nothing on it at all: today in Utah, never the server's own date
        from .data import mountain_today
        day = mountain_today()
    records = []
    for r in rows:
        for b in [*r.blocks, *r.cant]:
            records.append(dict(zip(("start", "end"), _clip(b.start, b.end, day))))
        for s in [*r.off, *r.asked]:
            if not s.all_day:
                records.append({"start": s.start, "end": s.end})
        for a, b in r.usual or ():
            if a is not None and b is not None and b > a:
                records.append({"start": pd.Timestamp.combine(day, a), "end": pd.Timestamp.combine(day, b)})
    if prop is not None:
        records.append(dict(zip(("start", "end"), _clip(prop.start, prop.end, day))))
    records = [r for r in records if r["end"] > r["start"]]
    return fit_hours(records, day, day)


# ---------------------------------------------------------------------------
# Their week: hours and days off, as My schedule and Staff & hours count them
# ---------------------------------------------------------------------------
def _week_frame(events: pd.DataFrame, staff_id: str, day: date) -> tuple[date, pd.DataFrame]:
    week = rules.week_start(day)
    ev = _in_range(events, week, week + timedelta(days=6))
    if ev is None or ev.empty:
        return week, pd.DataFrame() if ev is None else ev
    ev = ev[planning.on_mask(ev, staff_id) & (ev["status"] != "cancelled")]
    if not ev.empty:
        ev = ev[ev["start"].dt.date >= week]  # one that began the Sunday before (overnight) is that week's
    return week, ev


def _daily(frame: pd.DataFrame, staff_id: str) -> pd.DataFrame:
    """rules.staff_daily_hours for one person, a spot they picked up in Roundup included (planning.on_it: it never
    lists them in `staff`)."""
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["staff_id", "date", "hours"])
    frame = frame.assign(staff=[list(s) if staff_id in s else [*s, staff_id] for s in frame["staff"]])
    daily = rules.staff_daily_hours(frame)
    return daily[daily["staff_id"] == staff_id] if not daily.empty else daily


def week_hours(events: pd.DataFrame, staff_id: str, day: date) -> tuple[date, float, int]:
    """(Monday, hours, days working) for the week `day` falls in, Monday to Sunday: every booking the person is on
    that week (rules.staff_daily_hours: merged, setup and takedown time included), a spot they picked up in
    Roundup too. My schedule's "Hours, week of ..." (my_schedule.week_hours) is this."""
    week, frame = _week_frame(events, staff_id, day)
    daily = _daily(frame, staff_id)
    if daily.empty:
        return week, 0.0, 0
    return week, float(daily["hours"].sum()), int(daily["date"].nunique())


@dataclass(frozen=True)
class Week:
    """A person's week, Monday to Sunday."""
    monday: date
    hours: float
    days_off: tuple[date, ...]
    limit: float | None                     # rules.hour_limit: None for salaried staff
    time_off_days: tuple[date, ...] = ()    # days off that are time off (Outlook's or approved in Roundup)
    min_off: int = 0                        # days off the rules ask for (0: the rule doesn't apply)
    with_hours: float | None = None         # with the proposed booking added (None: nothing proposed that week)
    with_days_off: tuple[date, ...] | None = None

    @property
    def over(self) -> bool:
        h = self.hours if self.with_hours is None else self.with_hours
        return self.limit is not None and h > self.limit + 1e-9

    @property
    def short(self) -> bool:
        off = self.days_off if self.with_days_off is None else self.with_days_off
        return bool(self.min_off) and len(off) < self.min_off


def _proposed_row(frame: pd.DataFrame, prop: Proposed, own: dict | None, staff_id: str) -> pd.DataFrame:
    """The person's week with the proposed time as a booking of theirs: a booking being moved leaves its old time."""
    base = {"event_id": prop.event_id or "proposed", "title": prop.title, "start": prop.start, "end": prop.end,
            "all_day": False, "event_type": prop.event_type or "session", "status": "confirmed", "staff": [staff_id],
            "buffer_before_min": 0, "buffer_after_min": 0, "tags": []}
    if own is not None:
        base.update({k: own[k] for k in ("event_type", "buffer_before_min", "buffer_after_min") if k in own})
        base["event_type"] = base["event_type"] or "session"
    rest = frame[frame["event_id"] != base["event_id"]] if not frame.empty else frame
    row = pd.DataFrame([base])
    return row if rest.empty else pd.concat([rest, row], ignore_index=True)


def week_numbers(events: pd.DataFrame, staff: pd.DataFrame, plans: planning.Plans | None, staff_id: str, day: date,
                 *, proposed=None) -> Week:
    """The person's week as numbers (Week): hours as Staff & hours and My schedule count them, the days with no
    work, their weekly limit, and the same with the proposed booking added."""
    week, frame = _week_frame(events, staff_id, day)
    daily = _daily(frame, staff_id)
    days = [week + timedelta(days=i) for i in range(7)]
    worked = set(daily["date"]) if not daily.empty else set()
    person = _people(staff).get(staff_id)
    limit = rules.hour_limit(person) if person is not None else None
    min_off = rules.min_days_off() if person is not None and person.get("role") not in C.NO_DAYS_OFF_RULE_ROLES else 0
    off_days = tuple(d for d in days if d not in worked)
    away = tuple(d for d in off_days if any(not s.asked for s in time_off(_on_day(events, d), plans, staff_id, d)))
    out = Week(week, float(daily["hours"].sum()) if not daily.empty else 0.0, off_days, limit, away, min_off)
    prop = proposal(proposed)
    if prop is None or rules.week_start(prop.start.date()) != week:
        return out
    own = _record(events, prop.event_id) if prop.event_id else None
    if own is not None and planning.on_it(own, staff_id) and pd.Timestamp(own["start"]) == prop.start \
            and pd.Timestamp(own["end"]) == prop.end:
        return out  # already theirs, at that time: nothing changes
    with_daily = _daily(_proposed_row(frame, prop, own, staff_id), staff_id)
    with_hours = float(with_daily["hours"].sum()) if not with_daily.empty else 0.0
    with_off = tuple(d for d in days if d not in (set(with_daily["date"]) if not with_daily.empty else set()))
    if abs(with_hours - out.hours) < 1e-9 and with_off == off_days:
        return out  # inside time they already work (a lesson in their shift): the week doesn't change
    return Week(week, out.hours, off_days, limit, away, min_off, with_hours, with_off)


def _days_off_words(days: tuple[date, ...]) -> str:
    """'days off Sat, Sun', 'day off Sun', 'no days off'."""
    if not days:
        return "no days off"
    return f"{'day' if len(days) == 1 else 'days'} off {', '.join(_wd(d) for d in days)}"


def week_line(events: pd.DataFrame, staff: pd.DataFrame, plans: planning.Plans | None, staff_id: str, day: date, *,
              proposed=None, today: date | None = None) -> str:
    """The person's week in one line: "32 of 41 hours this week · days off Sat, Sun" (salaried staff: "32 hours
    this week"), and with a proposed booking that changes it, "With this booking: 34.5 of 41 hours this week ·
    day off Sun". "Over the limit" and "fewer than 2 days off" say when the rules would flag it. "This week" is
    the week of `day`, or "in the week of Mon Dec 28" when `today` is given and falls in another week."""
    w = week_numbers(events, staff, plans, staff_id, day, proposed=proposed)
    when = ("this week" if today is None or rules.week_start(today) == w.monday
            else f"in the week of {w.monday:%a %b} {w.monday.day}")
    h = w.hours if w.with_hours is None else w.with_hours
    days = w.days_off if w.with_days_off is None else w.with_days_off
    count = f"{_num(h)} of {_num(w.limit)} hours {when}" if w.limit is not None else \
        f"{_num(h)} {'hour' if _num(h) == '1' else 'hours'} {when}"
    parts = [("With this booking: " if w.with_hours is not None else "") + count, _days_off_words(days)]
    if w.over:
        parts.append("over the limit")
    if w.short:
        parts.append(f"fewer than {w.min_off} days off")
    return " · ".join(parts)
