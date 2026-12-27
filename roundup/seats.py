"""The volunteer team's coverage board, as rows of seats (pure: pandas only, no Streamlit; it never reads or writes
the store itself). views/team_home.py draws it on the volunteer team's Home, under Urgent spots to offer.

`rows(spots, events, offers, asks, *, now, ...)` turns the volunteer spots short (needs.volunteer_spots: bookings
that ask for volunteers, and the ski team's front- and back-of-house shifts) into one row each:

- when: "Today, morning" (a ski shift's half day), "Today 2:45 PM", "Tomorrow 9:00 AM", "Thu Dec 24 1:00 PM";
- what: the program's name, the booking's title (named, readiness.named_title) and a
  shift's role: "Ski front of house · Check-in desk", "Equestrian · Private lesson J.W.";
- have and need: the volunteers on it and the seats it has in all (have + the spots still open). A booking counts
  as its cards do (readiness.volunteer_counts: the volunteers it lists, and anyone who picked up a spot in Roundup);
  a ski shift, the ski sheet's filled and needed (skiseason);
- state: "open"; "offered" (an offer to volunteers still open on it, store table shift_offers); "asked" (a program
  manager's or Leadership's ask waiting for the volunteer team, store table offer_asks); "filled";
- event_id ('' for a ski shift), start, end, date, area, shift, role and asked_by (the role that asked, or '').

Unfilled first, then soonest. Given `until`, a booking still to come by then that was offered or asked for and is
full now is a row too ("filled"), so the team sees an offer it made come good. Volunteers are counted, never named:
no row carries a name or a staff id. Tests: tests/test_coverage_board.py.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from . import people, planning, readiness, signoffs
from .store import OFFER_OPEN

OPEN, OFFERED, ASKED, FILLED = "open", "offered", "asked", "filled"
STATES = (OPEN, OFFERED, ASKED, FILLED)
KIND = "volunteers"
HALVES = {"AM": "morning", "PM": "afternoon", "Day": "all day"}
SKI = "Ski & Snowboard"


def _named(ev) -> str:
    """A booking's title as Home's pictures name it (readiness.named_title: "Archery · Morning Group")."""
    return str(readiness.named_title(ev))


def day_words(d: date, today: date) -> str:
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    return f"{d:%a %b} {d.day}"


def _time(t: pd.Timestamp) -> str:
    hour = t.hour % 12 or 12
    return f"{hour}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def when_words(row: dict, today: date) -> str:
    """'Today, morning' for a ski shift's half day; 'Today 2:45 PM', 'Tomorrow 9:00 AM', 'Thu Dec 24 1:00 PM'."""
    d = pd.Timestamp(row["date"]).date()
    if not row.get("event_id"):
        return f"{day_words(d, today)}, {HALVES.get(str(row.get('shift') or ''), 'all day')}"
    start = pd.Timestamp(row["start"])
    if start.date() < d:  # a booking that started before the range: its first day in it
        return f"{day_words(d, today)}, all day"
    return f"{day_words(d, today)} {_time(start)}"


def what_words(row: dict, ev=None) -> str:
    """The program's name, the title, and a shift's role, joined by "·" (a title that names its program already
    isn't given the name twice)."""
    program = str(row.get("program") or "")
    if not row.get("event_id"):
        area = str(row.get("area") or "").strip().lower()
        role = str(row.get("role") or "").strip() or "Volunteer"
        head = f"Ski {area}" if area else program
        return f"{head} \u00b7 {role}"
    title = _named(ev) if ev is not None else str(row.get("what") or "")
    if program and not title.lower().startswith(program.lower()):
        return f"{program} \u00b7 {title}"
    return title


def _have(ev, roster) -> int:
    """The volunteers on a booking, as its cards count them (readiness.volunteer_counts)."""
    listed = len(readiness.volunteers_on(people.who(ev, roster))) if roster is not None else 0
    return listed + len(planning.volunteers_added(ev))


def _by_id(events) -> dict:
    if events is None:
        return {}
    if isinstance(events, dict):
        return events
    if events.empty:
        return {}
    return {str(e["event_id"]): e for e in events.to_dict("records")}


def open_offers(offers) -> set[str]:
    """The bookings with an offer to volunteers still open."""
    if offers is None or offers.empty or "status" not in offers.columns:
        return set()
    hit = offers[(offers["status"] == OFFER_OPEN) & (offers["kind"].astype(str) == KIND)]
    return set(hit["event_id"].astype(str))


def waiting_asks(asks, today: date) -> dict[str, str]:
    """The bookings with an ask still waiting for the volunteer team: event id -> the role that asked."""
    if asks is None or asks.empty or "state" not in asks.columns:
        return {}
    out: dict[str, str] = {}
    for r in asks.to_dict("records"):
        if str(r.get("kind") or "") != KIND or not signoffs.asker(r):
            continue
        if signoffs.state(r, today) == signoffs.WAITING:
            out[str(r["event_id"])] = signoffs.asker(r)
    return out


def _ski_counts(ski_volunteers, row: dict) -> tuple[int, int] | None:
    """A ski shift's (filled, needed) from the ski sheet's rows for its day, shift, area and role."""
    if ski_volunteers is None or ski_volunteers.empty:
        return None
    d = pd.Timestamp(row["date"]).date()
    v = ski_volunteers
    hit = v[(v["date"] == d) & (v["shift"] == row.get("shift")) & (v["area"] == row.get("area"))
            & (v["role"].fillna("") == (row.get("role") or ""))]
    if hit.empty:
        return None
    need = int(hit["needed"].sum())
    return min(int(hit["filled"].sum()), need), need


def rows(spots: pd.DataFrame | None, events, offers: pd.DataFrame | None, asks: pd.DataFrame | None, *,
         now, roster=None, ski_volunteers: pd.DataFrame | None = None, until=None,
         today: date | None = None) -> list[dict]:
    """The coverage board's rows (see the module's docstring). `events`: the bookings (a frame, or a dict by id);
    `offers` and `asks`: the store's shift_offers and offer_asks (Plans.shift_offers, Plans.offer_asks); `now`: the
    time on Utah's clock (todo.now_for); `roster`: people.Roster, to count the volunteers a booking lists;
    `ski_volunteers`: the ski sheet's volunteer shifts (snap.ski_volunteers); `until`: the end of the window shown,
    to add the bookings offered or asked for that are full now."""
    now = pd.Timestamp(now)
    today = today or now.date()
    by_id = _by_id(events)
    offered, asked = open_offers(offers), waiting_asks(asks, today)
    out: list[dict] = []
    seen: set[str] = set()
    for r in (spots.to_dict("records") if spots is not None and not spots.empty else []):
        eid = str(r.get("event_id") or "")
        open_ = max(0, int(r.get("spots") or 0))
        ev = by_id.get(eid) if eid else None
        if eid:
            if eid in seen:
                continue
            seen.add(eid)
            have = _have(ev, roster) if ev is not None else 0
            need = have + open_
        else:
            counts = _ski_counts(ski_volunteers, r)
            have, need = counts if counts is not None else (0, open_)
            need = max(need, have + open_)
        state = (FILLED if have >= need else OFFERED if eid in offered else ASKED if eid in asked else OPEN)
        out.append(_row(r, ev, have, need, state, asked.get(eid, ""), today))
    if until is not None:
        until = pd.Timestamp(until)
        for eid in sorted((offered | set(asked) | _offered_ever(offers)) - seen):
            ev = by_id.get(eid)
            if ev is None or ev.get("status") == "cancelled":
                continue
            start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
            if end <= now or start > until:
                continue
            have = _have(ev, roster)
            if not have or readiness.volunteers_needed(ev):
                continue  # still short (it would be a spot), or never had a volunteer: nothing filled to show
            d = max(start.date(), today)
            r = {"date": d, "start": start, "end": end, "what": ev.get("title", ""),
                 "program": ev.get("department", ""), "event_id": eid, "area": "", "shift": "", "role": ""}
            out.append(_row(r, ev, have, have, FILLED, "", today))
    return sorted(out, key=lambda x: (x["state"] == FILLED, x["start"], x["what"]))


def _offered_ever(offers) -> set[str]:
    """Bookings ever offered to volunteers (any state): one taken since is full now."""
    if offers is None or offers.empty or "kind" not in offers.columns:
        return set()
    return set(offers.loc[offers["kind"].astype(str) == KIND, "event_id"].astype(str))


def _row(r: dict, ev, have: int, need: int, state: str, asked_by: str, today: date) -> dict:
    start = pd.Timestamp(r["start"])
    return {"when": when_words(r, today), "what": what_words(r, ev), "program": str(r.get("program") or ""),
            "have": int(have), "need": int(need), "state": state, "event_id": str(r.get("event_id") or ""),
            "start": start, "end": pd.Timestamp(r["end"]), "date": pd.Timestamp(r["date"]).date(),
            "area": str(r.get("area") or ""), "shift": str(r.get("shift") or ""), "role": str(r.get("role") or ""),
            "asked_by": asked_by, "title": str(ev.get("title") if ev is not None else r.get("what") or "")}


def seats_words(have: int, need: int) -> str:
    """'1 of 3' (the seats filled of the seats it has)."""
    return f"{have} of {need}"


def seats_label(have: int, need: int) -> str:
    """What a screen reader says for the seats: '1 of 3 volunteer spots filled'."""
    return f"{have} of {need} volunteer {'spot' if need == 1 else 'spots'} filled"


def open_seats(rows_: list[dict]) -> int:
    """The seats still open across the rows that aren't filled."""
    return sum(max(0, r["need"] - r["have"]) for r in rows_ if r["state"] != FILLED)


# The windows the board shows, in the words its counter says after the number.
WINDOWS = {"12 hours": "in the next 12 hours", "24 hours": "in the next 24 hours", "3 days": "in the next 3 days",
           "This week": "this week"}
DEFAULT_WINDOW = "3 days"


def window_end(window: str, now: datetime) -> pd.Timestamp:
    """When a window ends: 12 or 24 hours from now; the end of the day after tomorrow (3 days, today included);
    the end of Sunday (this week)."""
    now = pd.Timestamp(now)
    if window == "12 hours":
        return now + pd.Timedelta(hours=12)
    if window == "24 hours":
        return now + pd.Timedelta(hours=24)
    today = now.normalize()
    if window == "This week":
        return today + pd.Timedelta(days=7 - today.weekday())
    return today + pd.Timedelta(days=3)


# One scale for how soon a shortage is (N3): the volunteer team's board filters by it; Open needs (Wave 17) and
# Volunteer spots (Wave 20) reuse it.
SOON = ("Today", "Tomorrow", "In 2 to 7 days", "Later")
SOON_FIRST = ("Today", "Tomorrow")  # what the board opens on: urgent first (V3)
BOARD_DAYS = 14                      # the board's whole range, from today (as Open needs' Next 14 days)


def soon_of(start, now) -> str:
    """Which of SOON a start falls in, on the day of `now` (Utah's clock): one already under way is Today."""
    d = pd.Timestamp(start).date()
    today = pd.Timestamp(now).date()
    n = (d - today).days
    return SOON[0] if n <= 0 else SOON[1] if n == 1 else SOON[2] if n <= 7 else SOON[3]


def how_soon(starts, now, weights=None) -> dict:
    """{'Today': n, 'Tomorrow': n, 'In 2 to 7 days': n, 'Later': n} over any list of start times (pure), each counted
    by its weight (`weights`, the same length: here a row's open seats), or 1 each with none. `now`: Utah's clock
    (todo.now_for)."""
    found = {k: 0 for k in SOON}
    starts = list(starts)
    weights = list(weights) if weights is not None else [1] * len(starts)
    for start, w in zip(starts, weights):
        found[soon_of(start, now)] += int(w or 0)
    return found


def how_soon_words(found: dict) -> str:
    """'Today 2 · Tomorrow 2 · In 2 to 7 days 5 · Later 3' (a zero is said too)."""
    return " \u00b7 ".join(f"{k} {int(found.get(k, 0))}" for k in SOON)


def row_soon(row: dict, now) -> str:
    """A board row's place on the scale: its first day in range."""
    return soon_of(row["date"], now)


def open_of(row: dict) -> int:
    """A row's open seats (0 once filled)."""
    return 0 if row["state"] == FILLED else max(0, row["need"] - row["have"])


def range_words(days: int) -> str:
    return "today" if days <= 1 else f"in the next {days} days"


def counter_words(rows_: list[dict], window: str, today: date, today_bookings: int = 0, *,
                  days: int | None = None) -> str:
    """With `days` (the board's whole range): 'Volunteer spots short: ! 23 spots on 8 bookings and 3 ski shifts in the
    next 14 days' (each count saying what it counts, and over which days); with none short, '✓ No volunteer spots
    short in the next 14 days'. Without `days`, the older words for a window (below)."""
    if days is not None:
        n = open_seats(rows_)
        when = range_words(days)
        if not n:
            return f"{readiness.ICONS[readiness.READY]} No volunteer spots short {when}"
        short = [r for r in rows_ if r["state"] != FILLED and r["need"] > r["have"]]
        books = sum(1 for r in short if r.get("event_id"))
        ski = len(short) - books
        where = " and ".join(([f"{books} {'booking' if books == 1 else 'bookings'}"] if books else [])
                             + ([f"{ski} ski {'shift' if ski == 1 else 'shifts'}"] if ski else []))
        return (f"Volunteer spots short: {readiness.ICONS[readiness.NEEDS]} {n} {'spot' if n == 1 else 'spots'} on "
                f"{where} {when}")
    return _window_counter_words(rows_, window, today, today_bookings)


def _window_counter_words(rows_: list[dict], window: str, today: date, today_bookings: int) -> str:
    """The counter: 'Volunteer spots short: ! 28 in the next 3 days, the first today · 4 bookings today still need
    people' (the first spot's day: 'the first tomorrow', 'the first Thu Dec 24'); with none short, '✓ No volunteer
    spots short in the next 3 days'. The bookings today are counted whatever the window."""
    n = open_seats(rows_)
    when = WINDOWS.get(window, WINDOWS[DEFAULT_WINDOW])
    tail = (f" \u00b7 {today_bookings} {'booking today still needs' if today_bookings == 1 else 'bookings today still need'}"
            " people" if today_bookings else "")
    if not n:
        return f"{readiness.ICONS[readiness.READY]} No volunteer spots short {when}" + tail
    first = min(r["date"] for r in rows_ if r["state"] != FILLED and r["need"] > r["have"])
    said = day_words(first, today)
    said = said.lower() if said in ("Today", "Tomorrow") else said
    return f"Volunteer spots short: {readiness.ICONS[readiness.NEEDS]} {n} {when}, the first {said}" + tail
