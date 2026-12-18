"""Instructors short ahead: for each program and half day of the next 14 days, lessons booked against
instructors free then (pure; no Streamlit, no database).

Lessons booked (what's needed) come from Salesforce offerings and the ski and Equestrian session sheets:

- a lesson on the ski sheet or the Equestrian sheet needs one instructor;
- a Salesforce ski lesson offering needs one per booking (one lesson each);
- any other Salesforce offering with someone booked needs the staff it expects (at least one). It may be a
  camp or a team's training, so its words say "instructors needed", never "lessons".

Each lesson is counted once. On a day a sheet covers, its lessons stand in for the same bookings in
Salesforce (`folded_ids`; the ski fold is skisync.duplicate_ids), and only what Salesforce has beyond the
sheet is added, as "booked in Salesforce, not on the sheet yet" (`extra`): for ski, the people booked
beyond the people in the sheet's lessons that half day (skisync.build's gap), one lesson each, on the half
day's offerings (they cover the half day); for Equestrian, the instructors the offerings need beyond the
sheet's lessons (a group lesson takes one instructor however many ride), at the times the sheet doesn't
cover (`_not_on_sheet`: Equestrian offerings have real lesson times). Two offerings sold for one session
(the same Outlook twin, twins.pairs) are one booking, taught by one crew: it needs the most either needs,
and both are listed. What a half day needs is the most at any one moment, so an instructor teaching at
9:00 and again at 10:00 isn't counted twice.

Instructors free: the program's instructors (config.REQUEST_AUDIENCES["instructors"] roles), plus anyone on
one of its lessons that half day, including the Outlook entry that staffs a Salesforce offering
(twins.pairs: Recreation sells a class in Salesforce and staffs it on the Adventure Schedule). At the
busiest moment each one is

- off: time off, in Roundup or on a staff calendar (whatever else they're on);
- teaching: on one of the half day's lessons then (counts as free);
- busy: on something else then (another program's lesson, a meeting, a duty);
- free: on a shift then or flex / on call that day (the sheet says so, whatever is on file), or their
  availability on file covers it (planning.hours_on); with nothing on file, on one of the half day's
  lessons at another time;
- away: their availability on file doesn't cover it;
- unknown: nothing on file. Not counted as free; the page says how many, so they can be asked.

A program with nobody listed comes after the rest (`shortages`). Volunteers are never counted as
instructors here and never named: the forecast carries no names, and `lesson_rows` names instructors only.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, time, timedelta

import pandas as pd

from . import config as C
from . import planning, rules, skisync, twins

DAYS = 14
HALVES = skisync.HALVES  # ("AM", "PM")
EQUESTRIAN = "Equestrian"
SHEETS = {"ski_schedule": "Ski sheet", "equestrian_schedule": "Equestrian sheet", "portal": "Salesforce"}
FROM = {**SHEETS, "outlook": "Outlook"}
NOT_ON_SHEET = "Salesforce, not on the sheet yet"
# Where each program's lessons stop (data.source_times keys), for data.where_data_stops.
SOURCE_KEYS = {skisync.SKI_DEPARTMENT: "ski", EQUESTRIAN: "equestrian"}
INSTRUCTOR_ROLES = tuple(C.REQUEST_AUDIENCES["instructors"])
# Entries that put a person at work, or only head a day: they don't take them away from a lesson.
NOT_BUSY = (*C.SHIFT_LIKE_TYPES, "MOD", "on call", "banner", "time off")
STANDING_BY = ("flex", "on call")  # the ski sheet's instructors free to step in that day
STATES = ("teaching", "free", "off", "busy", "away", "unknown")
COLUMNS = ["date", "half", "department", "needed", "lessons", "peak_start", "peak_end", "lessons_at_peak", "free",
           "teaching", "off", "busy", "away", "unknown", "short", "event_ids", "twins", "extra"]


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
def _sheet_copies(events: pd.DataFrame) -> tuple[set[str], set[str]]:
    """(Salesforce ski lesson offerings on days the ski sheet covers, Salesforce offerings of a program on days
    the Equestrian sheet covers it)."""
    if events.empty:
        return set(), set()
    ski = set(skisync.duplicate_ids(events))
    eq = events[events["source"] == "equestrian_schedule"]
    if eq.empty:
        return ski, set()
    covered = set(zip(eq["department"], eq["start"].dt.date))
    sf = events[events["source"] == "portal"]
    return ski, {eid for eid, dept, day in zip(sf["event_id"], sf["department"], sf["start"].dt.date)
                 if (dept, day) in covered}


def folded_ids(events: pd.DataFrame) -> set[str]:
    """Salesforce copies of lessons a sheet already lists, so each lesson is counted once: ski lesson
    offerings on days the ski sheet covers, and Equestrian offerings on days the Equestrian sheet covers.
    What they hold beyond the sheet comes back as `extra` (lessons())."""
    ski, eq = _sheet_copies(events)
    return ski | eq


def needed(ev) -> int:
    """How many instructors one booking needs (0: not a lesson, or nothing booked, or the count unknown)."""
    src = ev.get("source")
    booked = _num(ev.get("booked"))
    if src == "ski_schedule":
        return 1 if skisync.is_sheet_lesson(ev) else 0
    if src == "equestrian_schedule":
        return 1 if ev.get("event_type") in C.PROGRAM_EVENT_TYPES and booked != 0 else 0
    if src == "portal":
        if booked is None or booked <= 0:
            return 0
        if skisync.is_lesson_offering(ev):
            return int(booked)  # one lesson per booking
        expected = _num(ev.get("staff_expected"))
        return int(expected) if expected and expected > 0 else 1
    return 0


def _is_lesson(ev) -> bool:
    """Each instructor it needs is one lesson: a sheet lesson, or a ski lesson offering (one per booking)."""
    return ev["source"] in ("ski_schedule", "equestrian_schedule") or skisync.is_lesson_offering(ev)


def _span(ev) -> tuple[pd.Timestamp, pd.Timestamp]:
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    return start, (start + pd.Timedelta(minutes=1) if pd.isna(end) or end <= start else end)


def _key(ev, start: pd.Timestamp) -> tuple[str, date, str]:
    return ev["department"] or C.UNASSIGNED, start.date(), skisync.half_of(start)


def _window(events: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    """Events that start from `first` to `last`."""
    day = events["start"].dt.date
    return events[(day >= first) & (day <= last)]


def _item(ev, n: int, staff: list[str], twin: str | None = None, extra: bool = False) -> dict:
    """One booking: ids are the lessons it stands for (two offerings sold for one session are one booking)."""
    start, end = _span(ev)
    return {"event_id": ev["event_id"], "ids": [ev["event_id"]], "start": start, "end": end, "n": n,
            "staff": staff, "twin": twin, "lesson": _is_lesson(ev), "extra": extra}


def _one_per_session(items: list[dict]) -> list[dict]:
    """Offerings sold for one session (the same twin: "Winter Session 1" and "Winter Session 1 (priority)") are
    one booking, taught by the session's one crew: one item that needs the most any of them needs, from the
    first start to the last end, and still lists each offering (ids), so the lesson table shows them all."""
    out: list[dict] = []
    session: dict[str, dict] = {}
    for i in sorted(items, key=lambda i: (i["start"], str(i["event_id"]))):
        one = session.get(i["twin"]) if i["twin"] is not None else None
        if one is None:
            i = {**i, "ids": list(i["ids"]), "staff": list(i["staff"])}
            out.append(i)
            if i["twin"] is not None:
                session[i["twin"]] = i
            continue
        one["n"] = max(one["n"], i["n"])
        one["start"], one["end"] = min(one["start"], i["start"]), max(one["end"], i["end"])
        one["ids"] += [e for e in i["ids"] if e not in one["ids"]]
        one["staff"] += [s for s in i["staff"] if s not in one["staff"]]
        one["lesson"] = one["lesson"] and i["lesson"]
    return out


def _spread(out: dict, offers: list[dict], gap: int, per) -> None:
    """Put `gap` ski lessons booked in Salesforce, not on the sheet yet, on the half day's offerings (soonest
    first, each up to `per(offering)`), so they count at the offerings' times. A ski lesson offering covers
    the half day, so which one takes them doesn't move the busiest moment."""
    for ev in sorted(offers, key=lambda e: (e["start"], str(e["event_id"]))):
        take = min(gap, per(ev))
        if take <= 0:
            continue
        out[_key(ev, pd.Timestamp(ev["start"]))].append(_item(ev, take, [], extra=True))
        gap -= take
        if gap <= 0:
            return


def _not_on_sheet(offers: list[dict], sheet: list[pd.Timestamp]) -> dict[str, int]:
    """Equestrian, one half day: how many instructors each Salesforce offering needs that the session sheet
    doesn't show yet. Each sheet lesson stands for one instructor of the offering nearest it in time that
    still needs one (the nearest pairs first, so a lesson within 30 minutes, rules.same_booking's window, is
    always matched before one further off; of two as near, the earlier offering). What is left is booked in
    Salesforce, not on the sheet yet, at the time it is booked for, never on a booking the sheet already
    lists. Together it is what the offerings need beyond the sheet's lessons."""
    offers = list({ev["event_id"]: ev for ev in offers}.values())  # an id seen twice is one offering
    left = {ev["event_id"]: needed(ev) for ev in offers}
    starts = {ev["event_id"]: pd.Timestamp(ev["start"]) for ev in offers}
    pairs = sorted((abs((starts[eid] - t).total_seconds()), starts[eid], str(eid), n, eid)
                   for n, t in enumerate(sheet) for eid in left)
    matched: set[int] = set()
    for _, _, _, n, eid in pairs:
        if n not in matched and left[eid] > 0:
            left[eid] -= 1
            matched.add(n)
    return left


def lessons(events: pd.DataFrame, first: date, last: date,
            depts: list[str] | None = None) -> dict[tuple[str, date, str], list[dict]]:
    """(program, day, "AM" / "PM") -> the lessons booked then, each with how many instructors it needs (n), who
    is on it (staff, with its Outlook twin's for a Salesforce offering), that twin's id, whether each
    instructor it needs is one lesson, whether it is booked in Salesforce, not on the sheet yet (extra), and
    the lessons it stands for (ids: offerings sold for one session are one booking, `_one_per_session`)."""
    out: dict[tuple[str, date, str], list[dict]] = defaultdict(list)
    if events.empty:
        return out
    win = _window(events, first, last)
    act = rules.timed(rules.active(win))
    act = act[act["source"].isin(list(SHEETS))]
    if depts is not None:
        act = act[act["department"].isin(depts)]
    ski_copies, eq_copies = _sheet_copies(win)
    twin_of = {offer: kept for kept, offers in twins.pairs(win).items() for offer in offers}
    staff_of = dict(zip(win["event_id"], win["staff"]))
    by_id: dict[str, dict] = {}
    eq_sheet: dict[tuple, list[pd.Timestamp]] = defaultdict(list)  # the Equestrian sheet's lessons, per half day
    eq_offers: dict[tuple, list[dict]] = defaultdict(list)
    for ev in act.to_dict("records"):
        by_id[ev["event_id"]] = ev
        if ev["event_id"] in ski_copies:
            continue  # the sheet has these bookings; what it doesn't is skisync.build's gap, below
        if ev["event_id"] in eq_copies:
            eq_offers[_key(ev, pd.Timestamp(ev["start"]))].append(ev)
            continue
        n = needed(ev)
        if n <= 0:
            continue
        if ev["source"] == "equestrian_schedule":
            eq_sheet[_key(ev, pd.Timestamp(ev["start"]))] += [pd.Timestamp(ev["start"])] * n
        crew = list(ev.get("staff") or [])
        twin = twin_of.get(ev["event_id"])
        if twin is not None:  # staffed on Outlook (or a sheet): its instructors teach this booking
            crew += [s for s in staff_of.get(twin) or [] if s not in crew]
        out[_key(ev, pd.Timestamp(ev["start"]))].append(_item(ev, n, crew, twin))
    # Booked in Salesforce, not on the sheet yet.
    if depts is None or skisync.SKI_DEPARTMENT in depts:
        for r in skisync.build(win).to_dict("records"):
            gap = _num(r["gap"])
            if r["on_sheet"] and gap and gap > 0:
                _spread(out, [by_id[i] for i in r["offering_ids"] if i in by_id], int(gap),
                        lambda ev: int(_num(ev.get("booked")) or 0))
    for key, offers in eq_offers.items():
        left = _not_on_sheet(offers, eq_sheet.get(key, []))
        for ev in {e["event_id"]: e for e in offers}.values():
            if left[ev["event_id"]] > 0:
                out[key].append(_item(ev, left[ev["event_id"]], [], extra=True))
    return {key: _one_per_session(items) for key, items in out.items()}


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
    day = a.date()
    then = [e for e in calendar if e["start"] < b and e["end"] > a]
    if any(e["event_type"] == "time off" for e in then):
        return "off"
    for s, e in off.get((staff_id, day.isoformat()), ()):
        if s is None or e is None or (s < b.time() and e > a.time()):
            return "off"
    if any(e["event_id"] in lesson_ids for e in then):
        return "teaching"
    if any(e["event_type"] not in NOT_BUSY and not e["all_day"] for e in then):
        return "busy"
    # The sheet puts them at work then: a shift that covers it, or flex / on call that day.
    if any((e["event_type"] in C.SHIFT_EVENT_TYPES and e["start"] <= a and e["end"] >= b)
           or e["event_type"] in STANDING_BY for e in then):
        return "free"
    spans = planning.hours_on(plans, staff_id, day) if plans is not None else None
    if spans is None:
        # Nothing on file: teaching another of the half day's lessons means they're at work that half day.
        return "free" if any(e["event_id"] in lesson_ids for e in calendar) else "unknown"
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
             days: int = DAYS, depts: list[str] | None = None, now=None) -> pd.DataFrame:
    """One row per program and half day with lessons booked, today and the next `days` - 1 days. With `now`
    (Mountain time), lessons that have ended are left out: a half day under way counts only what is still
    on or ahead, and one whose lessons have all ended drops off.

    needed: instructors at the busiest moment (peak_start to peak_end); lessons_at_peak: each of them is one
    lesson; free: instructors free then (teaching counts); short = needed - free (never below 0). off, busy,
    away, unknown: the program's other instructors and why they aren't counted. lessons: the bookings (two
    offerings sold for one session are one). event_ids: the half day's lessons, soonest first (each of those
    offerings); twins: {offering: the Outlook entry that staffs it}; extra: {offering: lessons booked in
    Salesforce, not on the sheet yet}."""
    last = today + timedelta(days=days - 1)
    booked = lessons(events, today, last, depts)
    if now is not None:
        now = pd.Timestamp(now)
        booked = {k: ahead for k, items in booked.items() if (ahead := [i for i in items if i["end"] > now])}
    volunteers: set[str] = set()
    if staff is not None and not staff.empty:
        volunteers = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    calendars: dict[str, list[dict]] = {}
    off: dict = {}
    if booked:
        live = rules.active(events)
        calendars = _calendars(live[(live["start"] < pd.Timestamp(last) + pd.Timedelta(days=1))
                                    & (live["end"] > pd.Timestamp(today))])
        off = _roundup_off(plans)
    pools: dict[str, list[str]] = {}
    rows = []
    for (dept, day, half), items in booked.items():
        n, a, b = peak(items)
        ids = {e for i in items for e in i["ids"]} | {i["twin"] for i in items if i["twin"]}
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
        running = [i for i in items if i["start"] <= a < i["end"]]
        rows.append({"date": day, "half": half, "department": dept, "needed": n, "lessons": len(items),
                     "peak_start": a, "peak_end": b, "lessons_at_peak": all(i["lesson"] for i in running),
                     "free": free, "teaching": count["teaching"], "off": count["off"], "busy": count["busy"],
                     "away": count["away"], "unknown": count["unknown"], "short": max(n - free, 0),
                     "event_ids": [e for i in order for e in i["ids"]],
                     "twins": {e: i["twin"] for i in order if i["twin"] for e in i["ids"]},
                     "extra": {i["event_id"]: i["n"] for i in order if i["extra"]}})
    out = pd.DataFrame(rows, columns=COLUMNS)
    if out.empty:
        return out
    return (out.assign(_h=out["half"].map(HALVES.index)).sort_values(["date", "_h", "department"])
            .drop(columns="_h").reset_index(drop=True))


def listed(r) -> int:
    """How many of the program's instructors the row counted (0: nobody listed for this program)."""
    return int(r["free"]) + int(r["off"]) + int(r["busy"]) + int(r["away"]) + int(r["unknown"])


def shortages(fc: pd.DataFrame) -> pd.DataFrame:
    """The half days short of instructors, worst first (then soonest). Programs with nobody listed come after
    the rest: their camps and team trainings would otherwise push the real gaps out of view."""
    if fc.empty:
        return fc
    short = fc[fc["short"] > 0]
    nobody = short[["free", "off", "busy", "away", "unknown"]].sum(axis=1) == 0  # listed() for every row
    return (short.assign(_none=nobody, _h=short["half"].map(HALVES.index))
            .sort_values(["_none", "short", "date", "_h", "department"], ascending=[True, False, True, True, True])
            .drop(columns=["_none", "_h"]).reset_index(drop=True))


def source_keys(depts: list[str] | None) -> tuple[str, ...]:
    """The sources a forecast for these programs reads (for data.where_data_stops)."""
    sheets = [key for dept, key in SOURCE_KEYS.items() if depts is None or dept in depts]
    return ("sf:offerings", *sheets)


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
    """'5 lessons at 9:00 AM, 2 instructors free · 1 on time off · 2 with no availability on file'. "Lessons"
    only when each instructor needed then is one lesson; else "instructors needed" (a camp, a team's training)."""
    n = int(r["needed"])
    at = rules.fmt_time(pd.Timestamp(r["peak_start"])) if r["peak_start"] is not None else ""
    need = f"{_plural(n, 'lesson')} at {at}" if r["lessons_at_peak"] else f"{_plural(n, 'instructor')} needed at {at}"
    teaching, free = int(r["teaching"]), int(r["free"])
    if teaching and free > teaching:
        who = f"{_plural(teaching, 'instructor')} teaching, {free - teaching} more free"
    elif teaching:
        who = f"{_plural(teaching, 'instructor')} teaching"
    else:
        who = f"{_plural(free, 'instructor')} free"
    bits = [f"{need}, {who}"]
    for key, words in (("off", "on time off"), ("busy", "on something else then"),
                       ("away", "not working then"), ("unknown", "with no availability on file")):
        if int(r[key]):
            bits.append(f"{r[key]} {words}")
    if not listed(r):
        bits.append("no instructors listed for this program")
    return " · ".join(bits)


def lesson_rows(events: pd.DataFrame, event_ids: list[str], staff: pd.DataFrame, twins: dict | None = None,
                extra: dict | None = None) -> pd.DataFrame:
    """A table of one half day's lessons (its event_id column says which row is which): time, lesson,
    where it's from, and its instructor or that it has none yet. twins and extra are the forecast row's: a
    Salesforce offering shows the instructors of the Outlook entry that staffs it, and one booked beyond the
    sheet says so with how many lessons that is. Volunteers on a lesson are never named."""
    twins, extra = twins or {}, extra or {}
    names: dict[str, str] = {}
    volunteers: set[str] = set()
    if staff is not None and not staff.empty:
        names = dict(zip(staff["staff_id"], staff["name"]))
        volunteers = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    wanted = set(event_ids) | set(twins.values())
    by_id = {e["event_id"]: e for e in events[events["event_id"].isin(wanted)].to_dict("records")}
    rows = []
    for eid in event_ids:
        ev = by_id.get(eid)
        if ev is None:
            continue
        crew_ids = list(ev.get("staff") or [])
        source = FROM.get(ev["source"], ev["source"])
        twin = by_id.get(twins.get(eid))
        if twin is not None:
            crew_ids += [s for s in twin.get("staff") or [] if s not in crew_ids]
            source = f"{source} and {FROM.get(twin['source'], twin['source'])}"
        if eid in extra:
            source, crew_ids = NOT_ON_SHEET, []
        crew = [names.get(s, s) for s in crew_ids if s not in volunteers]
        rows.append({"event_id": eid, "Time": rules.fmt_range(ev["start"], ev["end"]), "Lesson": ev["title"],
                     "From": source, "Instructors needed": extra.get(eid, needed(ev)),
                     "Instructor": ", ".join(crew) if crew else "None yet"})
    return pd.DataFrame(rows, columns=["event_id", "Time", "Lesson", "From", "Instructors needed", "Instructor"])
