"""Who could cover a ski lesson, and the ski checks that need the people: ski availability, check-offs, the three
Who could cover lists, the must-rules on a lesson (AUD-08 and AUD-09), the preference checks (SKI-PREF-01 to 03)
and the lesson coverage sheet's requests. The facts every ski screen shares, so each says the same thing.

- `Inputs` / `inputs(snap)`: the ski sheet's rows, the check-off sheet and the lesson coverage sheet (None when the
  snapshot has no ski rows: every caller then behaves as before Wave 4).
- `spec_of(ev, ski_rows)`: the lesson a cover is for (day, half, start, end, resort, section, discipline, equipment,
  event_id, booking_key).
- `checked_off(staff_id, discipline, ski)`: True, False, or None when Roundup can't check (no discipline, a
  discipline the catalog's [[ski_checkoff]] tables don't map, no check-offs on file). None is never a pass.
- `available`, `left_out_reason`, `cover_lists`, `people`: Who could cover. `free_counts(ski, day, half, events=,
  staff=, plans=)`: how many instructors are free for a whole half day on its rules, and how many of them are on
  call (the ski Day board's "Morning: 4 instructors free · 2 on call"). The lists start from
  needs.who_is_free over that week's bookings (the staff rules, approved time off and its columns hold), then leave
  out volunteers, anyone skipped, on it or who said they can't make it, anyone not checked off, anyone on an
  approved coverage request that day and half, anyone with another department's booking that day and anyone
  with a lesson already that half. Same resort: on that day's grid, at that resort that day or nowhere else;
  Resort change: on the grid, at another resort that day; Call list: not on that day's grid, nothing else that
  day. Each list goes in the one order (`rank_key`, on needs.rank_key): already at work then, within their usual
  hours, then fewest equipment lessons this week, then fewest lessons this week, then hours and name: never
  seniority or the number of check-offs. Usual hours only order the lists: nobody is left out for them.
- `same_half`, `dv_line`: the other lessons that half-day (facts only) and the Deer Valley call line.
- `must_problems(row, events, staff, ski)`: AUD-08 (not checked off) and AUD-09 (off that day's grid, on time
  off, two lessons in one half-day, approved for a sub), never naming the discipline or a reason for time off;
  `must_staff`, the instructors they are about (whom the Audit's Find someone replaces).
- `preference_checks`, `consistency`, `two_resorts`, `week_counts`, `workload`: the preferences.
- `open_requests`, `short_notice`: the lesson coverage sheet.

Every number and on/off comes from catalog.setting / catalog.state at call time (a change on Conflicts > Rules
applies at once), with config's constant as the default. None of these checks is in rules.CHECKS: Conflicts
counts nothing twice. Volunteers are never listed or named.

Pure: no Streamlit, no store. Tests: tests/test_skicover.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import NamedTuple

import pandas as pd

from . import catalog, needs, planning, rules, skidays
from . import config as C
from . import people as people_mod
from .skischema import COVER_EXTRA
from .sources.common import staff_id_for
from .sources.ski_checkoffs import plain

SOURCE = "ski_schedule"  # the ski sheet's events (sources/ski.py)
SKI_DEPARTMENT = C.PROGRAM_DEPARTMENTS.get("SKI", "Ski & Snowboard")
LISTS = ("same_resort", "resort_change", "call_list")
GRID_KINDS = ("shift", "flex")  # the sheet's rows that put someone on that day's grid
SPEC_KEYS = ("day", "half", "start", "end", "resort", "section", "discipline", "equipment", "event_id",
             "booking_key")
COVER_COLUMNS = [*needs.FREE_COLUMNS, *COVER_EXTRA]

# What Roundup says when it can't check a check-off: (words, the field it needs). Never a pass.
CANT_DISCIPLINE = ("Can't check yet: needs discipline.", "discipline")
CANT_MAPPING = ("Can't check: no mapping.", "mapping")
CANT_CHECKOFFS = ("Can't check yet: needs check-offs.", "check-offs")
# left_out_reason's words: never a discipline, never a reason for time off.
NOT_CHECKED_OFF = "not checked off for this lesson"
ON_TIME_OFF = "on time off"
BOOKED_ELSEWHERE = "booked elsewhere that day"
SUB_WORDS = "Approved for a sub: update the sheet."
DV_WORDS = "Changing this instructor means a call to Deer Valley."
# Someone on the Call list isn't on that day's grid: what to do before they teach it, beside their name on Who could
# cover and in the Assign check's fix for them (views/ski_cover.pick_problems), the same words in both places.
CALL_FIRST = "Call first, then add them to the ski sheet's grid"
NOT_ON_GRID = "isn't on that day's grid."  # AUD-09's words for someone off the day's grid, after their name
HALF_WORDS = {"AM": "morning", "PM": "afternoon"}
UNKNOWN = "unknown"  # a can't-check problem's severity (the neutral Unknown style, ?)


class Problem(NamedTuple):
    rule: str          # the catalog's id ("ski_aud_08", "ski_pref_01")
    label: str         # its label ("AUD-08", "SKI-PREF-01")
    severity: str      # "conflict" or "check" (catalog.state); "unknown" when it can't be checked
    words: str         # in plain words, never a discipline or a reason for time off
    cant_check: bool   # True: Roundup couldn't check it (never a pass)
    needs: str         # what it needs to be checked ("discipline", "mapping", "check-offs"); "" otherwise


class Cover(NamedTuple):
    same_resort: list[dict]
    resort_change: list[dict]
    call_list: list[dict]
    cant_check: str    # "Can't check: no mapping." and the like (the lists are then empty); "" when it could check


@dataclass(frozen=True, eq=False)
class Inputs:
    """The ski sheet's rows (data.Snapshot.ski_rows: skischema.SHEET_COLUMNS plus event_id), the check-off sheet
    (skischema.CHECKOFF_COLUMNS) and the lesson coverage sheet (COVERAGE_COLUMNS); None for a sheet that isn't on
    file. `mapping`: discipline -> check-offs; None means catalog.ski_checkoffs() at call time."""
    ski_rows: pd.DataFrame
    checkoffs: pd.DataFrame | None = None
    coverage: pd.DataFrame | None = None
    mapping: dict | None = None


def _frame(value) -> pd.DataFrame | None:
    return value if isinstance(value, pd.DataFrame) and not value.empty else None


def inputs(snap) -> Inputs | None:
    """The snapshot's ski sheets, or None when it has no ski rows (so every caller behaves as before)."""
    rows = getattr(snap, "ski_rows", None)
    if not isinstance(rows, pd.DataFrame) or rows.empty:
        return None
    return Inputs(rows, _frame(getattr(snap, "ski_checkoffs", None)), _frame(getattr(snap, "ski_coverage", None)))


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _text(value) -> str:
    if value is None or isinstance(value, (list, tuple, dict, set)):
        return ""
    if not isinstance(value, str) and pd.isna(value):
        return ""
    return str(value).strip()


def _dict(row) -> dict:
    return row.to_dict() if isinstance(row, pd.Series) else dict(row or {})


def _day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not _text(value):
        return None
    try:
        return pd.Timestamp(str(value)).date()
    except (TypeError, ValueError):
        return None


def _ts(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize(None) if ts.tzinfo is not None else ts


def _norm(term) -> str:
    """A discipline or check-off as the catalog compares them, the check-off reader's way (sources/ski_checkoffs.plain):
    no case or accents, and punctuation as spaces, so the document's "Bi-Ski" is the catalog's "bi-ski"."""
    return plain(_text(term))


def _ids(value) -> list[str]:
    return [str(s) for s in value] if isinstance(value, (list, tuple)) else []


def _on(rule_id: str) -> bool:
    return bool(catalog.state(rule_id)["enabled"])


def _label(rule_id: str) -> str:
    r = catalog.rule(rule_id)
    if r is not None and r.label:
        return r.label
    found = re.fullmatch(r"ski_(aud|pref)_(\d+)", rule_id)
    return (f"AUD-{found.group(2)}" if found.group(1) == "aud" else f"SKI-PREF-{found.group(2)}") if found \
        else rule_id


def _problem(rule_id: str, words: str) -> Problem:
    return Problem(rule_id, _label(rule_id), catalog.state(rule_id)["severity"], words, False, "")


def _cant_problem(rule_id: str, cant: tuple[str, str]) -> Problem:
    return Problem(rule_id, _label(rule_id), UNKNOWN, cant[0], True, cant[1])


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _is_equipment(lesson_type, section) -> bool:
    return _text(lesson_type) == "Equipment" or _text(section) == "Equipment"


def _week_of(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """The bookings of the week (Monday to Sunday) `day` is in: all who_is_free needs (as fixes._week_of)."""
    week = rules.week_start(day)
    return events[(events["end"].dt.date >= week) & (events["start"].dt.date <= week + timedelta(days=6))]


def _half_of(start: pd.Timestamp) -> str:
    return "AM" if start.hour < 12 else "PM"


# ---------------------------------------------------------------------------
# What Roundup knows about the days (worked out once per frame)
# ---------------------------------------------------------------------------
_CACHE: dict[str, list[tuple[tuple, object]]] = {}
_KEEP = 4


def _cached(name: str, keys: tuple, make):
    """A value made from these very frames (the same objects), kept for the few last ones: a page works the lists
    out for many lessons of one snapshot."""
    kept = _CACHE.setdefault(name, [])
    for found_keys, value in list(kept):
        if len(found_keys) == len(keys) and all(a is b for a, b in zip(found_keys, keys)):
            return value
    value = make()
    _CACHE[name] = [(keys, value), *kept][:_KEEP]
    return value


class _Index(NamedTuple):
    by_id: dict            # event_id -> the event (a dict)
    lessons: pd.DataFrame  # skidays.lessons: the sheet's lessons joined to the (merged) events
    grid: dict             # day -> staff ids on that day's grid (a shift or flex row)
    off: dict              # day -> staff ids with time off that day (the frame's time-off entries)
    off_spans: dict        # staff id -> [(start, end)] of their time off
    busy: dict             # day -> {staff id: {event ids}}: anything else they're on that day (time off aside)
    other: dict            # day -> staff ids with another department's booking that day
    sheet_vols: frozenset  # the sheet's volunteers (staff ids)


def _days_of(start: pd.Timestamp, end: pd.Timestamp) -> list[date]:
    last = (end - pd.Timedelta(microseconds=1)).date() if end > start else start.date()
    return [start.date() + timedelta(days=i) for i in range(min((last - start.date()).days, 31) + 1)]


def _sheet_volunteers(ski_rows: pd.DataFrame | None) -> set[str]:
    if ski_rows is None or ski_rows.empty or "volunteers" not in ski_rows.columns:
        return set()
    return {staff_id_for(n) for text in ski_rows["volunteers"].fillna("").astype(str)
            for n in text.split("; ") if n.strip()}


def _grid(ski_rows: pd.DataFrame | None) -> dict:
    out: dict[date, set[str]] = {}
    if ski_rows is None or ski_rows.empty or "kind" not in ski_rows.columns or "instructor" not in ski_rows.columns:
        return out
    below = ski_rows["below_grid"].astype(str).str.strip() if "below_grid" in ski_rows.columns else ""
    rows = ski_rows[ski_rows["kind"].astype(str).isin(GRID_KINDS) & (below != "1")]
    for day_text, name in zip(rows["date"], rows["instructor"].fillna("").astype(str)):
        day = _day(day_text)
        if day is not None and name.strip():
            out.setdefault(day, set()).add(staff_id_for(name.strip()))
    return out


def _make_index(events: pd.DataFrame, ski_rows: pd.DataFrame | None) -> _Index:
    by_id = {str(e["event_id"]): e for e in events.to_dict("records")}
    off: dict[date, set[str]] = {}
    spans: dict[str, list] = {}
    busy: dict[date, dict[str, set[str]]] = {}
    other: dict[date, set[str]] = {}
    for ev in by_id.values():
        on_it = _ids(ev.get("staff"))
        if not on_it or ev.get("status") == "cancelled" or pd.isna(ev.get("start")) or pd.isna(ev.get("end")):
            continue
        start, end = _ts(ev["start"]), _ts(ev["end"])
        days = _days_of(start, end)
        if ev.get("event_type") == "time off":
            for sid in on_it:
                spans.setdefault(sid, []).append((start, end))
                for d in days:
                    off.setdefault(d, set()).add(sid)
            continue
        dept = _text(ev.get("department"))
        elsewhere = bool(dept) and dept not in (SKI_DEPARTMENT, C.UNASSIGNED)
        for d in days:
            for sid in on_it:
                busy.setdefault(d, {}).setdefault(sid, set()).add(str(ev["event_id"]))
                if elsewhere:
                    other.setdefault(d, set()).add(sid)
    return _Index(by_id, skidays.lessons(events, ski_rows), _grid(ski_rows), off, spans, busy, other,
                  frozenset(_sheet_volunteers(ski_rows)))


def _index(events: pd.DataFrame, ski: Inputs | None) -> _Index:
    rows = ski.ski_rows if ski is not None else None
    return _cached("index", (events, rows), lambda: _make_index(events, rows))


def _roster(staff: pd.DataFrame | None) -> tuple[frozenset, dict]:
    """The staff list's volunteers and names (staff id -> name)."""
    def make():
        if staff is None or staff.empty:
            return frozenset(), {}
        return (frozenset(staff.loc[staff["role"] == "volunteer", "staff_id"].astype(str)),
                dict(zip(staff["staff_id"].astype(str), staff["name"].astype(str))))
    return _cached("roster", (staff,), make)


def _checkoffs_by_person(ski: Inputs) -> dict[str, set[str]]:
    rows = ski.checkoffs

    def make():
        out: dict[str, set[str]] = {}
        if rows is None or rows.empty or "staff_id" not in rows.columns or "checkoff" not in rows.columns:
            return out
        for sid, label in zip(rows["staff_id"].astype(str), rows["checkoff"]):
            if _norm(label):
                out.setdefault(sid.strip(), set()).add(_norm(label))
        return out
    return _cached("checkoffs", (rows,), make)


def _mapping(ski: Inputs) -> dict[str, set[str]]:
    found = ski.mapping if ski.mapping is not None else catalog.ski_checkoffs()
    return {_norm(term): {_norm(c) for c in labels if _norm(c)} for term, labels in found.items() if _norm(term)}


# ---------------------------------------------------------------------------
# The lesson a cover is for
# ---------------------------------------------------------------------------
def is_sheet_lesson(ev, ski=None) -> bool:
    """A lesson the ski sheet's lesson rows make (skidays.LESSON_TYPES, from the ski sheet). With `ski` (Inputs,
    or the sheet's rows) it is also one of the sheet's lesson rows on the grid: a shared program the sheet makes a
    session of isn't one."""
    if ev is None or _text(ev.get("source")) != SOURCE or ev.get("event_type") not in skidays.LESSON_TYPES:
        return False
    if ski is None:
        return True
    rows = ski.ski_rows if isinstance(ski, Inputs) else ski
    if not isinstance(rows, pd.DataFrame) or rows.empty:
        return False
    found = _cached("lesson_ids", (rows,), lambda: set(skidays.lesson_rows(rows)["event_id"].astype(str)))
    return _text(ev.get("event_id")) in found


def _sheet_row(event_id: str, ski_rows: pd.DataFrame | None) -> dict:
    if ski_rows is None or ski_rows.empty or "event_id" not in ski_rows.columns or not event_id:
        return {}
    rows = _cached("rows_by_id", (ski_rows,), lambda: {
        str(r["event_id"]): r for r in skidays.lesson_rows(ski_rows).to_dict("records")})
    return rows.get(event_id, {})


def spec_of(ev, ski_rows) -> dict:
    """The lesson a cover is for, from its (merged) event and its row on the ski sheet: day (a date), half ("AM"
    or "PM"), start and end (Timestamps; the sheet's start time when it has one), resort (a code; "" is the home
    mountain), section, discipline (a generic term; "" when the sheet doesn't say), equipment (True for an
    equipment lesson), event_id and booking_key ("" here: a booking not on the sheet has its own spec)."""
    e = _dict(ev)
    rows = ski_rows.ski_rows if isinstance(ski_rows, Inputs) else ski_rows
    eid = _text(e.get("event_id"))
    row = _sheet_row(eid, rows)
    begins, end = _ts(e["start"]), _ts(e["end"])
    day = begins.date()
    start = skidays.start_of(day, row, begins)
    section = _text(row.get("section"))
    title = _text(e.get("title")) or _text(row.get("title"))
    return {"day": day, "half": _text(row.get("half")) or _half_of(begins), "start": start, "end": max(end, start),
            "resort": skidays.resort_of(row, _text(e.get("notes"))), "section": section,
            "discipline": _text(row.get("discipline")),
            "equipment": _is_equipment(skidays.lesson_type_of(row, title), section), "event_id": eid,
            "booking_key": ""}


# ---------------------------------------------------------------------------
# Check-offs and availability
# ---------------------------------------------------------------------------
def _cant(discipline, ski: Inputs | None) -> tuple[str, str] | None:
    """Why Roundup can't check a check-off for this discipline (words, the field it needs), or None when it can."""
    term = _norm(discipline)
    if not term:
        return CANT_DISCIPLINE
    if ski is None:
        return CANT_CHECKOFFS
    if term not in _mapping(ski):
        return CANT_MAPPING
    if ski.checkoffs is None or ski.checkoffs.empty:
        return CANT_CHECKOFFS
    return None


def checked_off(staff_id, discipline, ski: Inputs | None) -> bool | None:
    """Is this person checked off for a lesson of this discipline: any one of the check-offs the catalog maps it
    to. None when Roundup can't check (no discipline, no mapping, no check-offs on file): never a pass."""
    if _cant(discipline, ski) is not None:
        return None
    wanted = _mapping(ski)[_norm(discipline)]
    return bool(wanted & _checkoffs_by_person(ski).get(str(staff_id), set()))


def _requests(ski: Inputs | None, staff_id: str, day: date, half: str) -> list[dict]:
    """The approved coverage requests of this person that day and half (a full-day request covers both)."""
    rows = ski.coverage if ski is not None else None
    if rows is None or rows.empty or "staff_id" not in rows.columns:
        return []
    found = _cached("approved", (rows,), lambda: [
        r for r in rows.to_dict("records") if _text(r.get("state")).lower() == "approved"])
    return [r for r in found if _text(r.get("staff_id")) == str(staff_id) and _day(r.get("day")) == day
            and _text(r.get("half")) in ("", half)]


def _off_then(idx: _Index, sid: str, spec: dict) -> bool:
    start, end = _ts(spec["start"]), _ts(spec["end"])
    return any(a < end and start < b for a, b in idx.off_spans.get(sid, ()))


def _lessons_then(idx: _Index, sid: str, day: date, half: str) -> pd.DataFrame:
    les = idx.lessons
    if les.empty:
        return les
    return les[(les["day"] == day) & (les["half"] == half) & les["staff"].map(lambda s: sid in s)]


def _why(sid: str, spec: dict, idx: _Index, ski: Inputs | None) -> str:
    """Why the ski rules keep this person off the lesson (ON_TIME_OFF or BOOKED_ELSEWHERE), or "" (check-offs and
    the staff rules aside)."""
    day, half, eid = spec["day"], spec["half"], _text(spec.get("event_id"))
    if sid in idx.off.get(day, set()) or _requests(ski, sid, day, half):
        return ON_TIME_OFF
    then = _lessons_then(idx, sid, day, half)
    if not then.empty and (then["event_id"].astype(str) != eid).any():
        return BOOKED_ELSEWHERE
    if sid in idx.other.get(day, set()):
        return BOOKED_ELSEWHERE
    if sid not in idx.grid.get(day, set()) and idx.busy.get(day, {}).get(sid, set()) - {eid}:
        return BOOKED_ELSEWHERE  # not on the grid, with something else that day
    return ""


def available(staff_id, spec: dict, events: pd.DataFrame, ski: Inputs | None) -> bool:
    """Do the ski rules leave this person free to teach the lesson: no time off that day and no approved coverage
    request that day and half, no other department's booking that day, no other lesson that half, and on that
    day's grid or with nothing else that day? (Check-offs are `checked_off`; the staff rules, who_is_free.)"""
    return _why(str(staff_id), spec, _index(events, ski), ski) == ""


def left_out_reason(staff_id, spec: dict, events: pd.DataFrame, ski: Inputs | None) -> str:
    """Why Who could cover leaves someone out, in words: "not checked off for this lesson", "on time off",
    "booked elsewhere that day", or "" when the ski rules don't (the staff rules may: fixes.left_out says those).
    Never a discipline, never a reason for time off."""
    if checked_off(staff_id, spec.get("discipline", ""), ski) is False:
        return NOT_CHECKED_OFF
    return _why(str(staff_id), spec, _index(events, ski), ski)


# ---------------------------------------------------------------------------
# Who could cover
# ---------------------------------------------------------------------------
def _counts(lessons: pd.DataFrame, first: date, last: date) -> dict[str, tuple[int, int]]:
    """staff id -> (equipment lessons, lessons) from `first` to `last`."""
    if lessons is None or lessons.empty:
        return {}
    days = lessons["day"].map(_day)
    found = lessons[(days >= first) & (days <= last)]
    out: dict[str, list[int]] = {}
    for staff, lesson_type, section in zip(found["staff"], found["lesson_type"], found["section"]):
        equipment = _is_equipment(lesson_type, section)
        for sid in dict.fromkeys(_ids(staff)):
            n = out.setdefault(sid, [0, 0])
            n[0] += int(equipment)
            n[1] += 1
    return {sid: (n[0], n[1]) for sid, n in out.items()}


def week_words(equipment_lessons: int, lessons: int) -> str:
    """'1 equipment lesson · 4 lessons this week', '4 lessons this week' (no equipment lesson: never a "0"), 'no
    lessons this week' (G22: no zero counts on a cover card)."""
    if not lessons and not equipment_lessons:
        return "no lessons this week"
    week = f"{_plural(lessons, 'lesson')} this week"
    return f"{_plural(equipment_lessons, 'equipment lesson')} · {week}" if equipment_lessons else week


def _resorts(idx: _Index, sid: str, day: date, eid: str) -> set[str]:
    """Where this person teaches that day (resort codes, "" for the home mountain), the lesson itself aside."""
    les = idx.lessons
    if les.empty:
        return set()
    mask = (les["day"] == day) & (les["event_id"].astype(str) != eid) & les["staff"].map(lambda s: sid in s)
    return set(les.loc[mask, "resort"].fillna("").astype(str))


def cover_lists(spec: dict, events: pd.DataFrame, staff: pd.DataFrame, plans, ski: Inputs | None, *,
                skip=()) -> Cover:
    """Who could cover the lesson in `spec`: three lists of people (needs.FREE_COLUMNS plus skischema.COVER_EXTRA:
    equipment_lessons, lessons, words, list), or none and why when a check-off can't be checked."""
    cant = _cant(spec.get("discipline", ""), ski)
    if cant is not None:
        return Cover([], [], [], cant[0])
    if staff is None or staff.empty or events is None or events.empty:
        return Cover([], [], [], "")
    idx = _index(events, ski)
    vols, _names = _roster(staff)
    day, eid = spec["day"], _text(spec.get("event_id"))
    ev = idx.by_id.get(eid) if eid else None
    out = {str(s) for s in skip} | set(vols) | set(idx.sheet_vols)
    if ev is not None:
        # Never someone on it already, nor someone who said they can't make it (merge would take them straight off).
        out |= set(_ids(ev.get("staff"))) | set(planning.declined_by(ev)) | planning.decliners(plans, eid)
    pool = rules.staff_pool(staff, "SKI", "day group") if "SKI" in C.STAFF_POOLS else staff
    pool = pool[(pool["role"] != "volunteer") & ~pool["staff_id"].astype(str).isin(out)]
    if pool.empty:
        return Cover([], [], [], "")
    free = needs.who_is_free(_week_of(events, day), pool, _ts(spec["start"]), _ts(spec["end"]), "", plans)
    week = rules.week_start(day)
    counts = _counts(idx.lessons, week, week + timedelta(days=6))
    lists: dict[str, list[dict]] = {name: [] for name in LISTS}
    for p in free.to_dict("records"):
        sid = str(p["staff_id"])
        if checked_off(sid, spec["discipline"], ski) is not True or _why(sid, spec, idx, ski):
            continue
        if sid in idx.grid.get(day, set()):
            which = "resort_change" if _resorts(idx, sid, day, eid) - {_text(spec.get("resort"))} else "same_resort"
        else:
            which = "call_list"
        eq, n = counts.get(sid, (0, 0))
        lists[which].append({**{k: p[k] for k in needs.FREE_COLUMNS}, "equipment_lessons": eq, "lessons": n,
                             "words": week_words(eq, n), "list": which})
    for name in LISTS:
        lists[name].sort(key=rank_key)
    return Cover(lists["same_resort"], lists["resort_change"], lists["call_list"], "")


def free_counts(ski: Inputs | None, day, half: str, *, events: pd.DataFrame, staff: pd.DataFrame | None,
                plans=None) -> tuple[int, int]:
    """(free, on_call) for one half day of the ski sheet ("AM" or "PM", its lesson times C.SKI_HALF_DAYS): how many
    instructors are free for the whole half day on Who could cover's rules (needs.who_is_free over that week with
    Roundup's `plans`, then the ski rules: no time off or approved coverage request then, no other department's
    booking that day, no lesson that half, and on that day's grid or with nothing else that day; check-offs aside,
    since no one lesson is asked about), and how many of them are on call that day. Never a volunteer. (0, 0) with
    no ski sheet or nobody on the staff list."""
    day = _day(day)
    hours = C.SKI_HALF_DAYS.get(half)
    if ski is None or day is None or hours is None or staff is None or staff.empty or events is None or events.empty:
        return 0, 0
    idx = _index(events, ski)
    vols, _names = _roster(staff)
    pool = rules.staff_pool(staff, "SKI", "day group") if "SKI" in C.STAFF_POOLS else staff
    pool = pool[(pool["role"] != "volunteer") & ~pool["staff_id"].astype(str).isin(set(vols) | set(idx.sheet_vols))]
    if pool.empty:
        return 0, 0
    start, end = pd.Timestamp.combine(day, hours[0]), pd.Timestamp.combine(day, hours[1])
    found = needs.who_is_free(_week_of(events, day), pool, start, end, "", plans)
    spec = {"day": day, "half": half, "start": start, "end": end, "event_id": "", "resort": "", "discipline": ""}
    free = [sid for sid in found["staff_id"].astype(str) if not _why(sid, spec, idx, ski)] if not found.empty else []
    act = rules.active(events)
    calls = act[(act["event_type"] == "on call") & (act["start"].dt.date <= day) & (act["end"].dt.date >= day)]
    on_call = {str(s) for ids in calls["staff"] for s in _ids(ids)}
    return len(free), sum(1 for sid in free if sid in on_call)


def rank_key(p: dict) -> tuple:
    """The order inside each Who could cover list: the one order every list of who could do a booking uses
    (needs.rank_key: already at work then, within their usual hours), with the week's ski lessons as the load (the
    fewest equipment lessons, then lessons) before hours this week and name. So someone at work then comes before
    someone not working that day, whatever their lessons."""
    status, usual, *rest = needs.rank_key(p)
    return (status, usual, int(p.get("equipment_lessons") or 0), int(p.get("lessons") or 0), *rest)


def people(cover: Cover) -> list[dict]:
    """The three lists in order: Same resort, Resort change, Call list."""
    return [*cover.same_resort, *cover.resort_change, *cover.call_list]


def same_half(spec: dict, lessons: pd.DataFrame) -> pd.DataFrame:
    """The other lessons that day, half-day, resort and section (skidays.lessons' rows, soonest first, with `time`
    and `words` added): facts only, the time, section, initials and instructor."""
    cols = [*skidays.COLUMNS, "time", "words"]
    if lessons is None or lessons.empty:
        return pd.DataFrame(columns=cols)
    days = lessons["day"].map(_day)
    mask = ((days == spec["day"]) & (lessons["half"] == spec["half"])
            & (lessons["resort"].fillna("").astype(str) == _text(spec.get("resort")))
            & (lessons["section"].fillna("").astype(str) == _text(spec.get("section")))
            & (lessons["event_id"].astype(str) != _text(spec.get("event_id"))))
    found = lessons[mask].sort_values(["start", "event_id"], kind="stable").copy()
    if found.empty:
        return pd.DataFrame(columns=cols)
    found["time"] = found["start"].map(rules.fmt_time)
    found["words"] = [" · ".join(x for x in (t, _text(s), _text(i), _text(who) or "No instructor") if x)
                      for t, s, i, who in zip(found["time"], found["section"], found["initials"],
                                              found["instructor"])]
    return found[cols].reset_index(drop=True)


def dv_line(spec: dict, now) -> str:
    """'Changing this instructor means a call to Deer Valley.' for a Deer Valley lesson that starts within the
    catalog's hours of `now` (Utah's clock) and isn't over; "" otherwise."""
    if _text(spec.get("resort")) != C.SKI_DV_CODE or not _on("ski_dv_change"):
        return ""
    hours = float(catalog.setting("ski_dv_change", "hours", C.SKI_DV_CHANGE_HOURS))
    now, start = _ts(now), _ts(spec["start"])
    end = _ts(spec["end"]) if spec.get("end") is not None else start
    return DV_WORDS if start - pd.Timedelta(hours=hours) <= now < max(end, start + pd.Timedelta(minutes=1)) \
        else ""


# ---------------------------------------------------------------------------
# The must-rules on one lesson: AUD-08 and AUD-09
# ---------------------------------------------------------------------------
def _name(names: dict, sid: str, row: dict) -> str:
    """'Sam R.': the staff list's name, else the sheet's; "Someone" with neither."""
    name = names.get(sid, "")
    sheet = _text(row.get("instructor"))
    if not name and sheet and staff_id_for(sheet) == sid:
        name = sheet
    return people_mod.short_name(name) if name else "Someone"


def must_problems(row, events: pd.DataFrame, staff: pd.DataFrame | None, ski: Inputs | None) -> list[Problem]:
    """What breaks a must-rule on one lesson of the ski sheet (`row`: its row on the sheet, a skidays.lessons row
    or its event; what matters is its event_id), each a Problem: AUD-08, an instructor on it isn't checked off for
    it (or "Can't check …", never a pass); AUD-09, an instructor on it is on time off, off that day's grid, on two
    lessons in one half-day, or approved for a sub the sheet doesn't show yet. Never the discipline, never a reason
    for time off. Nothing for a row below the grid, a cancelled lesson or one with no instructor (AUD-10's)."""
    return [p for _sid, p in _must(row, events, staff, ski)]


def must_staff(row, events: pd.DataFrame, staff: pd.DataFrame | None, ski: Inputs | None,
               rule: str = "") -> list[str]:
    """The instructors on a ski sheet lesson whom must_problems flags (`rule`: only that rule's, "ski_aud_08" or
    "ski_aud_09"), staff ids in the lesson's order, each once: whom Find someone on the Audit replaces. A can't-check
    names nobody."""
    return list(dict.fromkeys(sid for sid, p in _must(row, events, staff, ski)
                              if sid and not p.cant_check and (not rule or p.rule == rule)))


def _must(row, events: pd.DataFrame, staff: pd.DataFrame | None, ski: Inputs | None) -> list[tuple[str, Problem]]:
    """must_problems' Problems, each with the instructor it is about ("" for a can't-check)."""
    r = _dict(row)
    eid = _text(r.get("event_id"))
    if ski is None or events is None or events.empty or not eid or _text(r.get("below_grid")) == "1" \
            or _text(r.get("kind")) not in ("", "lesson"):
        return []
    idx = _index(events, ski)
    ev = idx.by_id.get(eid)
    if ev is None or ev.get("status") == "cancelled" or ev.get("event_type") not in skidays.LESSON_TYPES:
        return []
    vols, names = _roster(staff)
    teach = [s for s in dict.fromkeys(_ids(ev.get("staff"))) if s not in vols and s not in idx.sheet_vols]
    if not teach:
        return []
    spec = spec_of(ev, ski.ski_rows)
    sheet = _sheet_row(eid, ski.ski_rows) or r
    out: list[tuple[str, Problem]] = []
    if _on("ski_aud_08") and _on("ski_checked_off"):
        cant = _cant(spec["discipline"], ski)
        if cant is not None:
            out.append(("", _cant_problem("ski_aud_08", cant)))
        else:
            out += [(sid, _problem("ski_aud_08", f"{_name(names, sid, sheet)} isn't checked off for this lesson."))
                    for sid in teach if checked_off(sid, spec["discipline"], ski) is False]
    if _on("ski_aud_09"):
        day, half = spec["day"], spec["half"]
        away = set(_ids(ev.get("away")))
        for sid in teach:
            who = _name(names, sid, sheet)
            asked = _requests(ski, sid, day, half)
            if _on("ski_available"):
                if sid in away or _off_then(idx, sid, spec) or any(not _text(q.get("sub_staff_id")) for q in asked):
                    out.append((sid, _problem("ski_aud_09", f"{who} is on time off then.")))
                elif sid not in idx.grid.get(day, set()):
                    out.append((sid, _problem("ski_aud_09", f"{who} {NOT_ON_GRID}")))
                if any(_text(q.get("sub_staff_id")) for q in asked):
                    out.append((sid, _problem("ski_aud_09", SUB_WORDS)))
            if _on("ski_one_lesson_per_half"):
                n = len(_lessons_then(idx, sid, day, half))
                if n >= 2:
                    out.append((sid, _problem("ski_aud_09",
                                              f"{who} has {n} lessons that {HALF_WORDS.get(half, half)}.")))
    return out


# ---------------------------------------------------------------------------
# Preferences: SKI-PREF-01 to 03
# ---------------------------------------------------------------------------
def _window(lessons: pd.DataFrame, first, last) -> pd.DataFrame:
    if lessons is None or lessons.empty:
        return pd.DataFrame(columns=skidays.COLUMNS)
    days = lessons["day"].map(_day)
    return lessons[(days >= _day(first)) & (days <= _day(last))]


def _names_of(row: dict) -> dict[str, str]:
    """A lessons row's instructor ids -> their names (skidays.lessons writes them in the same order)."""
    ids, names = _ids(row.get("staff")), [n for n in _text(row.get("instructor")).split(", ") if n]
    return dict(zip(ids, names)) if len(ids) == len(names) else {sid: sid for sid in ids}


def consistency(lessons: pd.DataFrame, first, last) -> pd.DataFrame:
    """SKI-PREF-01: each participant (pkey; lessons without one are skipped, so nothing shows while lesson-by-lesson
    matching is off) with more different instructors from `first` to `last` than the catalog's most. Columns: pkey,
    initials, instructors (how many), lessons (how many), event_ids. Initials and counts only."""
    cols = ["pkey", "initials", "instructors", "lessons", "event_ids"]
    found = _window(lessons, first, last)
    if not _on("ski_pref_01") or found.empty:
        return pd.DataFrame(columns=cols)
    most = int(catalog.setting("ski_pref_01", "max_instructors", C.SKI_MAX_INSTRUCTORS_PER_VISITOR))
    found = found[found["pkey"].fillna("").astype(str).str.strip() != ""]
    rows = []
    for key, group in found.sort_values(["start", "event_id"]).groupby("pkey", sort=False):
        teachers = {sid for staff in group["staff"] for sid in _ids(staff)}
        if len(teachers) > most:
            initials = next((i for i in group["initials"].fillna("").astype(str) if i.strip()), "")
            rows.append({"pkey": str(key), "initials": initials, "instructors": len(teachers),
                         "lessons": len(group), "event_ids": tuple(group["event_id"].astype(str))})
    out = pd.DataFrame(rows, columns=cols)
    return out.sort_values(["instructors", "initials"], ascending=[False, True], kind="stable").reset_index(drop=True)


def two_resorts(lessons: pd.DataFrame, first, last) -> pd.DataFrame:
    """SKI-PREF-02: each instructor teaching at two resorts or more on one day (the home mountain counts as a
    resort), soonest first. Columns: day, staff_id, instructor, resorts (codes, "" for the home mountain), event_ids."""
    cols = ["day", "staff_id", "instructor", "resorts", "event_ids"]
    found = _window(lessons, first, last)
    if not _on("ski_pref_02") or found.empty:
        return pd.DataFrame(columns=cols)
    seen: dict[tuple, dict] = {}
    for r in found.sort_values(["start", "event_id"]).to_dict("records"):
        names = _names_of(r)
        for sid in dict.fromkeys(_ids(r.get("staff"))):
            hit = seen.setdefault((_day(r["day"]), sid), {"name": names.get(sid, sid), "resorts": [], "ids": []})
            if _text(r.get("resort")) not in hit["resorts"]:
                hit["resorts"].append(_text(r.get("resort")))
            hit["ids"].append(str(r["event_id"]))
    rows = [{"day": day, "staff_id": sid, "instructor": h["name"], "resorts": tuple(h["resorts"]),
             "event_ids": tuple(h["ids"])} for (day, sid), h in seen.items() if len(h["resorts"]) >= 2]
    return pd.DataFrame(rows, columns=cols)


def week_counts(lessons: pd.DataFrame, week_start) -> pd.DataFrame:
    """Each instructor's lessons and equipment lessons from `week_start` (a Monday) to its Sunday, staff only (a
    volunteer is never an instructor). Columns: staff_id, instructor, lessons, equipment_lessons; the most
    equipment lessons first."""
    cols = ["staff_id", "instructor", "lessons", "equipment_lessons"]
    first = _day(week_start)
    found = _window(lessons, first, first + timedelta(days=6))
    if found.empty:
        return pd.DataFrame(columns=cols)
    names: dict[str, str] = {}
    for r in found.to_dict("records"):
        for sid, name in _names_of(r).items():
            names.setdefault(sid, name)
    counts = _counts(found, first, first + timedelta(days=6))
    out = pd.DataFrame([{"staff_id": sid, "instructor": names.get(sid, sid), "lessons": n, "equipment_lessons": eq}
                        for sid, (eq, n) in counts.items()], columns=cols)
    return out.sort_values(["equipment_lessons", "lessons", "instructor"], ascending=[False, False, True],
                           kind="stable").reset_index(drop=True)


def workload_threshold() -> int | None:
    """SKI-PREF-03's most equipment lessons a week, as the Rules tab has it now; None (no flag) while it is 0."""
    return int(catalog.setting("ski_pref_03", "weekly_equipment_max", C.SKI_WORKLOAD_THRESHOLD or 0) or 0) or None


_RULES_TAB = object()


def workload(counts: pd.DataFrame, threshold=_RULES_TAB) -> pd.DataFrame:
    """SKI-PREF-03: the rows of week_counts with more equipment lessons than `threshold` (the Rules tab's number
    when left out), with `words`. Nothing is flagged while the threshold is 0 or None, or while the rule is off."""
    if threshold is _RULES_TAB:
        threshold = workload_threshold()
    cols = [*(counts.columns if counts is not None else []), "words"]
    if counts is None or counts.empty or not threshold or int(threshold) <= 0 or not _on("ski_pref_03"):
        return pd.DataFrame(columns=cols)
    most = int(threshold)
    out = counts[counts["equipment_lessons"] > most].copy()
    out["words"] = [f"{_plural(int(n), 'equipment lesson')} this week (at most {most} preferred)."
                    for n in out["equipment_lessons"]]
    return out.reset_index(drop=True)


def _window_words(first: date, last: date) -> str:
    if (last - first).days + 1 == 14:
        return "in the next two weeks"
    return f"from {first:%b} {first.day} to {last:%b} {last.day}"


def preference_checks(event_id, lessons: pd.DataFrame, first, last) -> list[Problem]:
    """The preference checks on one lesson, each a Problem (a check, with no action): SKI-PREF-01 when its
    participant has more instructors from `first` to `last` than the catalog's most ("4 instructors for this
    participant in the next two weeks (at most 3 preferred)."), SKI-PREF-02 when its instructor teaches at two
    resorts that day ("Two resorts that day for this instructor.")."""
    if lessons is None or lessons.empty:
        return []
    hit = lessons[lessons["event_id"].astype(str) == str(event_id)]
    if hit.empty:
        return []
    row = hit.iloc[0].to_dict()
    out: list[Problem] = []
    key = _text(row.get("pkey"))
    if key and _on("ski_pref_01"):
        found = consistency(lessons, first, last)
        found = found[found["pkey"] == key]
        if not found.empty:
            most = int(catalog.setting("ski_pref_01", "max_instructors", C.SKI_MAX_INSTRUCTORS_PER_VISITOR))
            out.append(_problem("ski_pref_01", f"{int(found.iloc[0]['instructors'])} instructors for this participant "
                                               f"{_window_words(_day(first), _day(last))} (at most {most} preferred)."))
    if _on("ski_pref_02") and _ids(row.get("staff")):
        day = _day(row.get("day"))
        found = two_resorts(lessons, day, day)
        if not found.empty and set(found["staff_id"]) & set(_ids(row.get("staff"))):
            out.append(_problem("ski_pref_02", "Two resorts that day for this instructor."))
    return out


# ---------------------------------------------------------------------------
# The lesson coverage sheet
# ---------------------------------------------------------------------------
HALF_ORDER = {"": 0, "AM": 1, "PM": 2}  # a full-day request first


def open_requests(coverage: pd.DataFrame | None, first, last) -> pd.DataFrame:
    """The open requests with no sub from `first` to `last`, soonest first: day (a date), half ("AM", "PM", or ""
    for a full day), resort and section only. Never a name or a reason."""
    cols = ["day", "half", "resort", "section"]
    if coverage is None or coverage.empty or "state" not in coverage.columns:
        return pd.DataFrame(columns=cols)
    first, last = _day(first), _day(last)
    rows = []
    for r in coverage.to_dict("records"):
        day = _day(r.get("day"))
        if _text(r.get("state")).lower() == "open" and not _text(r.get("sub_staff_id")) and day is not None \
                and first <= day <= last:
            rows.append({"day": day, "half": _text(r.get("half")), "resort": _text(r.get("resort")),
                         "section": _text(r.get("section"))})
    out = pd.DataFrame(rows, columns=cols)
    if out.empty:
        return out
    return (out.assign(_h=out["half"].map(lambda h: HALF_ORDER.get(h, 3))).sort_values(["day", "_h"], kind="stable")
            .drop(columns="_h").reset_index(drop=True))


def notice_words(days: int) -> str:
    """'2 weeks', '10 days', '1 day'."""
    return _plural(days // 7, "week") if days and days % 7 == 0 else _plural(days, "day")


def short_notice(coverage: pd.DataFrame | None) -> pd.DataFrame:
    """The requests asked fewer days ahead than the catalog's notice, each with days_ahead and words ("asked 10
    days ahead; the rule is 2 weeks."). Nothing while the rule is off."""
    cols = [*(coverage.columns if coverage is not None else []), "days_ahead", "words"]
    if coverage is None or coverage.empty or not _on("ski_request_notice"):
        return pd.DataFrame(columns=cols)
    notice = int(catalog.setting("ski_request_notice", "days", C.SKI_REQUEST_NOTICE_DAYS))
    rule = notice_words(notice)
    keep, ahead, words = [], [], []
    for i, r in zip(coverage.index, coverage.to_dict("records")):
        day, asked = _day(r.get("day")), _day(r.get("requested_on"))
        if day is None or asked is None or (day - asked).days >= notice:
            continue
        n = (day - asked).days
        said = ("asked on the day" if n == 0 else "asked after the day" if n < 0
                else f"asked {_plural(n, 'day')} ahead")
        keep.append(i)
        ahead.append(n)
        words.append(f"{said}; the rule is {rule}.")
    out = coverage.loc[keep].copy()
    out["days_ahead"] = ahead
    out["words"] = words
    return out[cols].reset_index(drop=True)
