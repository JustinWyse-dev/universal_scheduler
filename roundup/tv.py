"""The Ski & Snowboard TV board: today's lessons for a screen instructors read from across the room.

Pure (no Streamlit): `build()` turns the snapshot into a `Board`, `pages()` splits its rows into screens.
The page that draws it is `views/tv.py`; tests are in `tests/test_tv.py`.

Privacy (the board hangs where anyone can read it): instructor names and rider initials only. Never notes,
support needs, equipment, contact details or a participant's name. Volunteers are counted, not named.
A lesson title whose rider part doesn't look like initials is cut down to initials here as well, so a
slip in the sheet can't put a name on the wall.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pandas as pd

from . import config as C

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
                        [names.get(s, s) for s in crew], len([s for s in ev["staff"] if s in vols]),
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
