"""Who on each booking is away: time off reaches every page.

An instructor can be on time off in Outlook (a "time off" entry on the shared calendars), on the ski sheet
("<name> OFF") or in Roundup (time off approved on My availability or Team availability). Each booking is
marked with it as it loads (`data.load_snapshot`: the sources' time off) and again once Roundup's plans are in
(`planning.merge`: Roundup's approved time off too), so Home, the Calendar, Open needs, the TV board and To do
all read the same mark:

- `away`: who on it is on time off while it runs (staff ids; never a volunteer, never shown). A part day
  counts only where it overlaps the booking.
- `away_left`: how many on it (volunteers left out) aren't away.
- `away_need`: how many its source put on it (volunteers left out), so someone added in Roundup to cover makes
  it whole again instead of leaving it a person short. Salesforce's expected staff decide for an offering.

Only lessons, sessions, groups, camps, offerings and trainings are marked (`MARKED_TYPES`, readiness's staffed
programs), never a cancelled one. The person stays on the booking, so the rules' time-off conflict still shows;
the mark only says what the booking needs (`needs.needs_of`) and its status (`readiness.status_of`): a lesson
whose instructors are all away has no instructor, "on time off". The reason for time off is never read, kept or
shown, and nobody is named: only how many are on time off.

Pure: no Streamlit, no store. Tests: tests/test_away.py.
"""
from __future__ import annotations

from typing import Callable

import pandas as pd

from . import config as C

COLUMNS = ("away", "away_left", "away_need")
MARKED_TYPES = (*C.PROGRAM_EVENT_TYPES, "training")  # readiness.STAFFED_TYPES
TIME_OFF = "time off"  # the event type of a time-off entry (Outlook, the ski sheet)
# Roundup's own approved time off: is this person off at any moment from start to end? (planning.off_during)
Off = Callable[[str, pd.Timestamp, pd.Timestamp], bool]


def _list(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else []


def _count(value) -> int | None:
    """A whole number from the mark, or None when there isn't one (a frame that was never marked)."""
    if value is None or isinstance(value, (list, tuple, dict)):
        return None
    try:
        return None if pd.isna(value) else int(value)
    except (TypeError, ValueError):
        return None


def volunteer_ids(staff: pd.DataFrame | None) -> set[str]:
    if staff is None or staff.empty or "role" not in staff.columns:
        return set()
    return set(staff.loc[staff["role"] == "volunteer", "staff_id"].astype(str))


def _on_it(staff_ids, roles, vols: set[str]) -> list[str]:
    """Everyone on it who isn't a volunteer, in order (readiness.instructors)."""
    roles = _list(roles)
    return [str(sid) for i, sid in enumerate(_list(staff_ids))
            if (roles[i] if i < len(roles) else "") != "volunteer" and str(sid) not in vols]


def marked(event_type, status) -> bool:
    """Is this kind of booking marked: a staffed program (never a shift, meeting, duty or day banner) that is
    happening."""
    return event_type in MARKED_TYPES and status != "cancelled"


# ---------------------------------------------------------------------------
# Marking a frame
# ---------------------------------------------------------------------------
def _column(events: pd.DataFrame, name: str, default=None) -> list:
    return events[name].tolist() if name in events.columns else [default] * len(events)


def with_booked(events: pd.DataFrame, staff: pd.DataFrame | None = None) -> pd.DataFrame:
    """`events` with `away_need` filled in where it is missing: how many are on each booking now (volunteers
    left out). planning.merge calls it before Roundup's assignments go in, so they never count as booked."""
    if events is None or events.empty:
        return events
    vols = volunteer_ids(staff)
    kept = _column(events, "away_need")
    out = events.copy()
    out["away_need"] = [n if (n := _count(k)) is not None else len(_on_it(s, r, vols))
                        for k, s, r in zip(kept, _column(events, "staff"), _column(events, "staff_roles"))]
    return out


def _time_off_spans(events: pd.DataFrame) -> dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]]:
    """staff id -> the spans of their time-off entries in the frame (a cancelled one never counts)."""
    off = events[(events["event_type"] == TIME_OFF) & (events["status"] != "cancelled")]
    spans: dict[str, list[tuple[pd.Timestamp, pd.Timestamp]]] = {}
    for start, end, people in zip(off["start"], off["end"], off["staff"]):
        for sid in _list(people):
            spans.setdefault(str(sid), []).append((start, end))
    return spans


def mark(events: pd.DataFrame, staff: pd.DataFrame | None = None, off: Off | None = None) -> pd.DataFrame:
    """`events` (a copy) with the mark (`COLUMNS`) worked out afresh on every row: who on each lesson is on time
    off while it runs, from the frame's own time-off entries and, given `off`, Roundup's approved time off.
    `away_need` keeps what an earlier mark or `with_booked` found (the source's count); a row without one gets
    how many are on it now. `staff`: the staff list, so volunteers are left out."""
    if events is None:
        return events
    out = events.copy()
    if out.empty:
        for col in COLUMNS:
            out[col] = pd.Series(dtype=object if col == "away" else "int64")
        return out
    vols = volunteer_ids(staff)
    spans = _time_off_spans(out)
    away_col, left_col, need_col = [], [], []
    for etype, status, start, end, people, roles, kept in zip(
            out["event_type"], out["status"], out["start"], out["end"], out["staff"],
            _column(out, "staff_roles"), _column(out, "away_need")):
        on_it = _on_it(people, roles, vols)
        gone = []
        if on_it and marked(etype, status) and pd.notna(start) and pd.notna(end):
            gone = [sid for sid in on_it
                    if any(a < end and start < b for a, b in spans.get(sid, ()))
                    or (off is not None and off(sid, start, end))]
        away_col.append(gone)
        left_col.append(len(on_it) - len(gone))
        n = _count(kept)
        need_col.append(len(on_it) if n is None else n)
    out["away"] = away_col
    out["away_left"] = left_col
    out["away_need"] = need_col
    return out


# ---------------------------------------------------------------------------
# Reading the mark
# ---------------------------------------------------------------------------
def who(ev) -> list[str]:
    """Who on it is on time off while it runs (staff ids, never shown): [] for a booking never marked."""
    return [str(s) for s in _list(ev.get("away"))]


def need_of(ev, on_it: int) -> int:
    """How many instructors or staff it needs, `on_it` being how many are on it now (volunteers left out): what
    Salesforce expects for an offering; otherwise how many its source put on it (never more than are on it now,
    so someone who said in Roundup they can't make it isn't missed twice); `on_it` for a booking never marked."""
    expected = ev.get("staff_expected")
    if ev.get("source") == "portal" and expected is not None and pd.notna(expected):
        return int(expected)
    booked = _count(ev.get("away_need"))
    return on_it if booked is None else min(booked, on_it)


def words(n_away: int, n_all: int) -> str:
    """Plain words, never the reason and never a name: 'The instructor on it is on time off.'"""
    if n_away == n_all:
        if n_all == 1:
            return "The instructor on it is on time off."
        return ("Both instructors" if n_all == 2 else f"All {n_all} instructors") + " on it are on time off."
    return f"{n_away} of the {n_all} instructors on it {'is' if n_away == 1 else 'are'} on time off."


def short_words(n_away: int) -> str:
    """For a card, beside the instructors still on it: '1 instructor on time off' (as overview.py says it)."""
    return f"{n_away} instructor{'s' if n_away != 1 else ''} on time off"


def fold(found: list[tuple[str, int, str]], gone: int, on_it: int, need: int) -> list[tuple[str, int, str]]:
    """`found` (needs.needs_of's needs for the booking as its source has it, in needs.KINDS order) with time off
    in: `gone` of the `on_it` people on it are away, and it needs `need`.

    An instructor or staff need already there says why ("… on time off."), and a staff gap grows by those away.
    Otherwise nobody left is an instructor needed ("The instructor on it is on time off."), and fewer left than
    it needs is staff needed. Nobody away: `found` as it was."""
    if gone <= 0:
        return list(found)
    off, here = words(gone, on_it), on_it - gone
    out, said = [], False
    for kind, n, detail in found:
        if kind in ("instructor", "staff") and not said:
            n, detail, said = (n + gone if kind == "staff" else n), f"{detail}. {off}", True
        out.append((kind, n, detail))
    if said:
        return out
    if not here:
        return [("instructor", max(need, 1), off), *out]
    if need > here:
        return [("staff", need - here, off), *out]
    return out


def needs(ev, found: list[tuple[str, int, str]]) -> list[tuple[str, int, str]]:
    """`fold` with the booking's own mark: what needs.needs_of says once time off is in."""
    gone = who(ev)
    if not gone:
        return list(found)
    left = _count(ev.get("away_left"))
    if left is None:  # a mark without its count: everyone else on it is taken to be teaching
        left = len([s for s in _list(ev.get("staff")) if str(s) not in set(gone)])
    on_it = left + len(gone)
    return fold(found, len(gone), on_it, need_of(ev, on_it))
