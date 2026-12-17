"""One line per program: how its day looks, in words.

"Recreation today: 10 lessons · 7 ready · 3 staffing unknown · 1 instructor on time off · 8 conflicts"

A program manager reads their programs at a glance, without opening a calendar; Leadership reads every
program. The counts are the readiness statuses every page shows (roundup/readiness.py), each booking
once (roundup/twins.py), and the conflicts still open that day.

Pure (no Streamlit). Tests: tests/test_overview.py.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from . import config as C
from . import readiness, twins
from .theme import NEEDS, NO_INSTRUCTOR, READY, UNKNOWN

# Row keys, in the order a line says them: problems first, then the rest.
STATUS_KEYS = {NO_INSTRUCTOR: "no_instructor", NEEDS: "need_people", READY: "ready", UNKNOWN: "staffing_unknown"}
KEYS = ("lessons", *STATUS_KEYS.values(), "on_time_off", "conflicts")
SKIPPED_STATUSES = ("cancelled", "estimate")  # not happening, or not booked yet (group estimates)


def _on_day(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """Everything that touches `day` (the same test as ui.on_day)."""
    start = pd.Timestamp(day)
    return events[(events["start"] < start + pd.Timedelta(days=1)) & (events["end"] > start)]


def _teachers(ev, volunteer_ids) -> list[str]:
    """The people on it who aren't volunteers (the same test as readiness.has_instructor)."""
    staff = ev.get("staff") if isinstance(ev.get("staff"), (list, tuple)) else []
    roles = ev.get("staff_roles") if isinstance(ev.get("staff_roles"), (list, tuple)) else []
    return [sid for i, sid in enumerate(staff)
            if (roles[i] if i < len(roles) else "") != "volunteer" and sid not in volunteer_ids]


def _is_lesson(ev) -> bool:
    """A booking that needs staffing and is happening: an offering nobody has booked isn't."""
    if ev["event_type"] not in C.PROGRAM_EVENT_TYPES or ev["status"] in SKIPPED_STATUSES:
        return False
    if ev["source"] == twins.SALESFORCE:
        booked = pd.to_numeric(ev.get("booked"), errors="coerce")
        return bool(pd.notna(booked) and booked > 0)
    return True


def _order(programs: list[str]) -> list[str]:
    known = list(C.DEPARTMENTS)
    return sorted(programs, key=lambda p: (known.index(p) if p in known else len(known), p))


def program_lines(events: pd.DataFrame, statuses: dict, violations: pd.DataFrame | None, day: date,
                  programs: list[str] | None = None, away=None, volunteer_ids=frozenset()) -> list[dict]:
    """One row (a dict) per program for `day`: program, lessons, no_instructor, need_people, ready,
    staffing_unknown, on_time_off, conflicts, and ids (the event ids behind each count, to open them).

    - lessons: the program's sessions, lessons, groups, camps and booked Salesforce offerings that day,
      each booking once (twins.fold). Cancelled ones, group estimates and offerings nobody has booked are
      left out. Each counts under its readiness status: `statuses` maps event_id to readiness.Status (as
      ui.Context.statuses); a row that folded a twin in takes twins.cautious.
    - on_time_off: instructors on those lessons who are off then (people, not lessons). Off means a
      "time off" entry in `events` at the same time, or a staff id in `away` (off all day, such as
      Roundup's approved time off). Volunteers (`volunteer_ids`) aren't instructors.
    - conflicts: conflicts dated `day` that touch any of the program's events (`violations` as
      rules.run_all_checks returns them; pass the open ones). Checks, approved exceptions and hits marked
      "Not a problem" never count.

    `programs` are department names, shown in that order. Empty: every program with lessons that day.
    """
    day_events = _on_day(events, day) if events is not None and not events.empty else None
    if day_events is None or day_events.empty:
        return [_row(p) for p in (programs or [])]
    statuses = statuses or {}
    raw = {ev["event_id"]: ev for ev in day_events.to_dict("records")}

    def status(ev) -> readiness.Status:
        return statuses.get(ev["event_id"]) or readiness.status_of(ev, volunteer_ids)

    found = twins.pairs(day_events)
    lessons = [ev for ev in twins.fold(day_events).to_dict("records") if _is_lesson(ev)]
    names = list(programs) if programs else _order(list(dict.fromkeys(ev["department"] for ev in lessons
                                                                       if ev["department"])))
    off = _time_off(day_events, away)
    hits = _conflicts(violations, day)
    rows = []
    for name in names:
        row = _row(name)
        mine = [ev for ev in lessons if ev["department"] == name]
        people_off: set[str] = set()
        for ev in mine:
            eid = ev["event_id"]
            st = status(ev)
            if eid in found:
                pair = {eid: st, **{h: status(raw[h]) for h in found[eid] if h in raw}}
                st = twins.cautious(pair, eid, found[eid])
            if not st.applies or st.key not in STATUS_KEYS:
                continue
            row["lessons"] += 1
            row["ids"]["lessons"].append(eid)
            row[STATUS_KEYS[st.key]] += 1
            row["ids"][STATUS_KEYS[st.key]].append(eid)
            gone = {sid for sid in _teachers(ev, volunteer_ids)
                    if any(a < ev["end"] and ev["start"] < b for a, b in off.get(sid, ()))}
            if gone:
                people_off |= gone
                row["ids"]["on_time_off"].append(eid)
        row["on_time_off"] = len(people_off)
        ours = set(day_events.loc[day_events["department"] == name, "event_id"])
        for ids in hits:
            if ours & set(ids):
                row["conflicts"] += 1
                row["ids"]["conflicts"] += [i for i in ids if i not in row["ids"]["conflicts"]]
        rows.append(row)
    return rows


def _row(program: str) -> dict:
    return {"program": program, **{k: 0 for k in KEYS}, "ids": {k: [] for k in KEYS}}


def _time_off(day_events: pd.DataFrame, away) -> dict[str, list[tuple]]:
    """staff_id -> the spans they're off that day: "time off" entries, and all day for anyone in `away`."""
    out: dict[str, list[tuple]] = {}
    entries = day_events[(day_events["event_type"] == "time off") & (day_events["status"] != "cancelled")]
    for ev in entries.to_dict("records"):
        for sid in ev["staff"]:
            out.setdefault(sid, []).append((ev["start"], ev["end"]))
    whole_day = (pd.Timestamp.min, pd.Timestamp.max)
    for sid in (away or ()):
        out.setdefault(sid, []).append(whole_day)
    return out


def _conflicts(violations: pd.DataFrame | None, day: date) -> list[tuple]:
    """The event ids of each conflict dated `day`."""
    if violations is None or violations.empty:
        return []
    v = violations[violations["severity"] == "conflict"] if "severity" in violations.columns else violations
    return [tuple(r["event_ids"]) for r in v.to_dict("records") if pd.Timestamp(r["date"]).date() == day]


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def body(row: dict) -> str:
    """What a line says about the program, on its own: '10 lessons · 7 ready · 3 staffing unknown', or
    'All 6 lessons ready' when nothing is wrong. Parts that are zero are left out."""
    n = row["lessons"]
    calm = n and row["ready"] == n and not row["on_time_off"] and not row["conflicts"]
    if calm:
        return "1 lesson ready" if n == 1 else f"All {n} lessons ready"
    parts = [_count(n, "lesson", "lessons") if n else "No lessons"]
    parts += [_count(row["no_instructor"], "needs an instructor", "need an instructor")] if row["no_instructor"] else []
    parts += [_count(row["need_people"], "needs people", "need people")] if row["need_people"] else []
    parts += [f"{row['ready']} ready"] if row["ready"] else []
    parts += [f"{row['staffing_unknown']} staffing unknown"] if row["staffing_unknown"] else []
    parts += [_count(row["on_time_off"], "instructor on time off", "instructors on time off")] if row["on_time_off"] else []
    parts += [_count(row["conflicts"], "conflict", "conflicts")] if row["conflicts"] else []
    return " · ".join(parts)


def words(row: dict, when: str = "today") -> str:
    """'Recreation today: 10 lessons · 7 ready · 3 staffing unknown · 1 instructor on time off · 8 conflicts'.
    `when` follows the program's name ("today", "tomorrow", "on Fri Dec 18"; "" for none). After the
    colon the line runs on in lower case: 'Recreation today: all 6 lessons ready'."""
    head = f"{row['program']} {when}".strip() if when else row["program"]
    text = body(row)
    return f"{head}: {text[:1].lower()}{text[1:]}"
