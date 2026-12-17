"""Instructors short ahead: for each program and half day of the next 14 days, lessons booked against
instructors free then (pure; no Streamlit, no database).

Lessons booked (what's needed) come from Salesforce offerings and the ski and Equestrian session sheets:

- a lesson on the ski sheet or the Equestrian sheet needs one instructor;
- a Salesforce ski lesson offering needs one per booking (one lesson each);
- any other Salesforce offering with someone booked needs the staff it expects (at least one).

Each lesson is counted once: on a day a sheet covers, its lessons stand in for the same bookings in
Salesforce (`folded_ids`; the ski fold is skisync.duplicate_ids). What a half day needs is the most at any
one moment, so an instructor teaching at 9:00 and again at 10:00 isn't counted twice.

Instructors free: the program's instructors (config.REQUEST_AUDIENCES["instructors"] roles), plus anyone
already teaching one of its lessons that half day. At the busiest moment each one is

- teaching: on one of the program's lessons that half day (counts as free);
- off: time off, in Roundup or on a staff calendar;
- busy: on something else then (another program's lesson, a meeting, a duty);
- free: their availability on file covers it (planning.hours_on), or they're on a shift then;
- away: their availability on file doesn't cover it;
- unknown: nothing on file. Not counted as free; the page says how many, so they can be asked.

Volunteers are never counted as instructors here and never named: nothing here carries a name at all.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, time, timedelta

import pandas as pd

from . import config as C
from . import planning, rules, skisync

DAYS = 14
HALVES = skisync.HALVES  # ("AM", "PM")
HALF_WORDS = {"AM": "morning", "PM": "afternoon"}
SHEETS = {"ski_schedule": "Ski sheet", "equestrian_schedule": "Equestrian sheet", "portal": "Salesforce"}
INSTRUCTOR_ROLES = tuple(C.REQUEST_AUDIENCES["instructors"])
# Entries that put a person at work, or only head a day: they don't take them away from a lesson.
NOT_BUSY = (*C.SHIFT_LIKE_TYPES, "MOD", "on call", "banner", "time off")
STATES = ("teaching", "free", "off", "busy", "away", "unknown")
COLUMNS = ["date", "half", "department", "needed", "lessons", "peak_start", "peak_end", "free", "teaching",
           "off", "busy", "away", "unknown", "short", "event_ids"]


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _num(value) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(out) else out


# ---------------------------------------------------------------------------
# Lessons booked
# ---------------------------------------------------------------------------
def folded_ids(events: pd.DataFrame) -> set[str]:
    """Salesforce copies of lessons a sheet already lists, so each lesson is counted once: ski lesson
    offerings on days the ski sheet covers, and Equestrian offerings on days the Equestrian sheet covers."""
    if events.empty:
        return set()
    out = set(skisync.duplicate_ids(events))
    eq = events[events["source"] == "equestrian_schedule"]
    if not eq.empty:
        covered = set(zip(eq["department"], eq["start"].dt.date))
        sf = events[events["source"] == "portal"]
        out |= {eid for eid, dept, day in zip(sf["event_id"], sf["department"], sf["start"].dt.date)
                if (dept, day) in covered}
    return out


def needed(ev) -> int:
    """How many instructors one booking needs (0: not a lesson, or nothing booked)."""
    src = ev.get("source")
    booked = _num(ev.get("booked"))
    if src == "ski_schedule":
        return 1 if skisync.is_sheet_lesson(ev) else 0
    if src == "equestrian_schedule":
        return 1 if ev.get("event_type") in C.PROGRAM_EVENT_TYPES and booked != 0 else 0
    if src == "portal":
        if skisync.is_lesson_offering(ev):
            return int(max(booked or 0, 0))  # one lesson per booking
        if booked is not None and booked <= 0:
            return 0
        expected = _num(ev.get("staff_expected"))
        return int(expected) if expected and expected > 0 else 1
    return 0


def lessons(events: pd.DataFrame, first: date, last: date,
            depts: list[str] | None = None) -> dict[tuple[str, date, str], list[dict]]:
    """(program, day, "AM" / "PM") -> the lessons booked then, each with how many instructors it needs."""
    out: dict[tuple[str, date, str], list[dict]] = defaultdict(list)
    if events.empty:
        return out
    act = rules.timed(rules.active(events))
    act = act[(act["start"].dt.date >= first) & (act["start"].dt.date <= last)
              & act["source"].isin(list(SHEETS))]
    if depts is not None:
        act = act[act["department"].isin(depts)]
    folded = folded_ids(events)
    for ev in act.to_dict("records"):
        if ev["event_id"] in folded:
            continue
        n = needed(ev)
        if n <= 0:
            continue
        start = pd.Timestamp(ev["start"])
        end = pd.Timestamp(ev["end"])
        if pd.isna(end) or end <= start:
            end = start + pd.Timedelta(minutes=1)
        out[(ev["department"] or C.UNASSIGNED, start.date(), skisync.half_of(start))].append(
            {"event_id": ev["event_id"], "start": start, "end": end, "n": n, "staff": list(ev.get("staff") or [])})
    return out


def peak(items: list[dict]) -> tuple[int, pd.Timestamp | None, pd.Timestamp | None]:
    """(instructors needed, from, to) at the busiest moment of a half day: the most lessons at once."""
    best: tuple[int, pd.Timestamp | None, pd.Timestamp | None] = (0, None, None)
    for t in sorted({i["start"] for i in items}):
        running = [i for i in items if i["start"] <= t < i["end"]]
        n = sum(i["n"] for i in running)
        if n > best[0]:
            best = (n, t, min(i["end"] for i in running))
    return best


# ---------------------------------------------------------------------------
# Instructors free
# ---------------------------------------------------------------------------
def _calendars(events: pd.DataFrame) -> dict[str, list[dict]]:
    """Each person's own entries (staff calendars and Roundup's plans): what takes their time."""
    out: dict[str, list[dict]] = defaultdict(list)
    if events.empty:
        return out
    cols = ["staff_id", "event_id", "start", "end", "event_type", "all_day"]
    for r in rules.explode_staff(events)[cols].to_dict("records"):
        out[r["staff_id"]].append(r)
    return out


def _roundup_off(plans: planning.Plans | None) -> dict[tuple[str, str], list[tuple[time | None, time | None]]]:
    """(person, day) -> approved time off kept in Roundup (no reason is ever kept)."""
    out: dict[tuple[str, str], list[tuple[time | None, time | None]]] = defaultdict(list)
    exc = plans.availability_exceptions if plans is not None else None
    if exc is None or exc.empty:
        return out
    exc = exc[(exc["status"] == "approved") & (exc["kind"] == "off")]
    for r in exc.to_dict("records"):
        out[(r["staff_id"], str(r["day"])[:10])].append((planning._t(r.get("start_time")),
                                                         planning._t(r.get("end_time"))))
    return out


def state(staff_id: str, a: pd.Timestamp, b: pd.Timestamp, lesson_ids: set[str], calendar: list[dict],
          plans: planning.Plans | None, off: dict) -> str:
    """Where one instructor stands from a to b (the busiest moment): one of STATES."""
    if any(e["event_id"] in lesson_ids for e in calendar):
        return "teaching"
    day = a.date()
    then = [e for e in calendar if e["start"] < b and e["end"] > a]
    if any(e["event_type"] == "time off" for e in then):
        return "off"
    if any((s is None or e is None or (s < b.time() and e > a.time())) for s, e in off.get((staff_id, day.isoformat()), ())):
        return "off"
    if any(e["event_type"] not in NOT_BUSY and not e["all_day"] for e in then):
        return "busy"
    spans = planning.hours_on(plans, staff_id, day) if plans is not None else None
    if spans is None:
        on_shift = any(e["event_type"] in C.SHIFT_EVENT_TYPES and e["start"] <= a and e["end"] >= b for e in then)
        return "free" if on_shift else "unknown"
    if any(s and e and s <= a.time() and b.time() <= e for s, e in spans):
        return "free"
    return "away"


def pool(staff: pd.DataFrame, dept: str) -> list[str]:
    """The program's instructors (never volunteers)."""
    if staff is None or staff.empty:
        return []
    mine = staff[(staff["department"] == dept) & staff["role"].isin(INSTRUCTOR_ROLES)]
    return list(mine["staff_id"])


# ---------------------------------------------------------------------------
# The forecast
# ---------------------------------------------------------------------------
def forecast(events: pd.DataFrame, staff: pd.DataFrame, plans: planning.Plans | None, today: date,
             days: int = DAYS, depts: list[str] | None = None) -> pd.DataFrame:
    """One row per program and half day with lessons booked, today and the next `days` - 1 days.

    needed: instructors at the busiest moment (peak_start to peak_end); free: instructors free then
    (teaching counts); short = needed - free (never below 0). off, busy, away, unknown: the program's
    other instructors and why they aren't counted. event_ids: the half day's lessons, soonest first."""
    last = today + timedelta(days=days - 1)
    booked = lessons(events, today, last, depts)
    volunteers: set[str] = set()
    if staff is not None and not staff.empty:
        volunteers = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    calendars = _calendars(rules.active(events)) if booked else {}
    off = _roundup_off(plans) if booked else {}
    pools: dict[str, list[str]] = {}
    rows = []
    for (dept, day, half), items in booked.items():
        n, a, b = peak(items)
        ids = {i["event_id"] for i in items}
        if dept not in pools:
            pools[dept] = pool(staff, dept)
        people = list(dict.fromkeys([*pools[dept], *(s for i in items for s in i["staff"])]))
        count = dict.fromkeys(STATES, 0)
        for sid in people:
            if sid in volunteers:
                continue
            count[state(sid, a, b, ids, calendars.get(sid, []), plans, off)] += 1
        free = count["teaching"] + count["free"]
        order = sorted(items, key=lambda i: (i["start"], i["event_id"]))
        rows.append({"date": day, "half": half, "department": dept, "needed": n, "lessons": len(items),
                     "peak_start": a, "peak_end": b, "free": free, "teaching": count["teaching"],
                     "off": count["off"], "busy": count["busy"], "away": count["away"],
                     "unknown": count["unknown"], "short": max(n - free, 0),
                     "event_ids": [i["event_id"] for i in order]})
    out = pd.DataFrame(rows, columns=COLUMNS)
    if out.empty:
        return out
    return (out.assign(_h=out["half"].map(HALVES.index)).sort_values(["date", "_h", "department"])
            .drop(columns="_h").reset_index(drop=True))


def shortages(fc: pd.DataFrame) -> pd.DataFrame:
    """The half days short of instructors, worst first (then soonest)."""
    if fc.empty:
        return fc
    short = fc[fc["short"] > 0]
    return (short.assign(_h=short["half"].map(HALVES.index))
            .sort_values(["short", "date", "_h", "department"], ascending=[False, True, True, True])
            .drop(columns="_h").reset_index(drop=True))


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def line(r: dict, program: bool = False) -> str:
    """'Sat AM: 3 instructors short' ('Sat AM · Equestrian: 1 instructor short' with the program)."""
    when = f"{pd.Timestamp(r['date']):%a} {r['half']}"
    if program:
        when += f" · {r['department']}"
    if r["short"] <= 0:
        return f"{when}: enough instructors"
    return f"{when}: {_plural(int(r['short']), 'instructor')} short"


def detail(r: dict) -> str:
    """'5 lessons at 9:00 AM, 2 instructors free · 1 on time off · 2 with no availability on file'."""
    n, lessons_n = int(r["needed"]), int(r["lessons"])
    at = rules.fmt_time(pd.Timestamp(r["peak_start"])) if r["peak_start"] is not None else ""
    need = (f"{_plural(n, 'lesson')} at {at}" if n == lessons_n
            else f"{_plural(n, 'instructor')} needed at {at} ({_plural(lessons_n, 'booking')} this "
                 f"{HALF_WORDS[r['half']]})")
    bits = [f"{need}, {_plural(int(r['free']), 'instructor')} free"]
    for key, words in (("off", "on time off"), ("busy", "on something else then"),
                       ("away", "not working then"), ("unknown", "with no availability on file")):
        if int(r[key]):
            bits.append(f"{r[key]} {words}")
    return " · ".join(bits)


def lesson_rows(events: pd.DataFrame, event_ids: list[str], staff: pd.DataFrame) -> pd.DataFrame:
    """A table of one half day's lessons (its event_id column says which row is which): time, lesson,
    where it's from, and its instructor or that it has none yet. Volunteers on a lesson are never named."""
    names: dict[str, str] = {}
    volunteers: set[str] = set()
    if staff is not None and not staff.empty:
        names = dict(zip(staff["staff_id"], staff["name"]))
        volunteers = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    by_id = {e["event_id"]: e for e in events[events["event_id"].isin(event_ids)].to_dict("records")}
    rows = []
    for eid in event_ids:
        ev = by_id.get(eid)
        if ev is None:
            continue
        crew = [names.get(s, s) for s in ev.get("staff") or [] if s not in volunteers]
        rows.append({"event_id": eid, "Time": rules.fmt_range(ev["start"], ev["end"]), "Lesson": ev["title"],
                     "From": SHEETS.get(ev["source"], ev["source"]), "Instructors needed": needed(ev),
                     "Instructor": ", ".join(crew) if crew else "None yet"})
    return pd.DataFrame(rows, columns=["event_id", "Time", "Lesson", "From", "Instructors needed", "Instructor"])
