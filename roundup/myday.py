"""A staff member's working day, in rows (pure: no Streamlit). views/my_day.py draws them on Home.

- day_rows: the day in order: their shift ("On shift 8:30 AM–3:30 PM · Ski & Snowboard shift"), each booking, the
  free gaps between bookings ("Free 11:30 AM–12:30 PM": at least FREE_MINUTES, inside their shift or usual hours) and,
  on today, a "Now, 10:43 AM" row where now falls.
- week_days: Monday to Sunday of the day's week, each day's hours as My schedule and Staff & hours count them
  (assistant._week_frame and assistant._daily: merged, setup and takedown included), whether it's a day off, and
  whether a booking of theirs that day is in a conflict they see.
- changes_for: what changed lately on their bookings ("Wed 3:45 PM · Pickleball: Moved from 12:00 PM."), a cancelled
  one too, soonest first.

Never a reason for time off, never a volunteer's name: the rows carry only the person's own bookings.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from . import assistant, rules
from . import config as C

FREE_MINUTES = 30                       # a gap shorter than this isn't a "Free" row
SHIFT_TYPES = tuple(C.SHIFT_LIKE_TYPES)  # a staff shift: the frame the day's bookings sit in
CHANGES_SHOWN = 5                       # "Changed for you" lists at most this many


# ---------------------------------------------------------------------------
# The day's rows
# ---------------------------------------------------------------------------
def _records(found) -> list[dict]:
    if found is None:
        return []
    if isinstance(found, pd.DataFrame):
        return found.to_dict("records") if not found.empty else []
    return [dict(r) for r in found]


def _timed(ev: dict) -> bool:
    return not bool(ev.get("all_day"))


def _spans(intervals) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Intervals merged where they touch or overlap, in order."""
    out: list[list[pd.Timestamp]] = []
    for a, b in sorted((pd.Timestamp(a), pd.Timestamp(b)) for a, b in intervals if pd.Timestamp(b) > pd.Timestamp(a)):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def free_gaps(bookings, window, minutes: int = FREE_MINUTES) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """The gaps of at least `minutes` between one booking's end and the next one's start (never before the first
    or after the last), inside `window` (the shift or usual hours: [(start, end)]; with none, the bookings' own
    span). Overlapping bookings count as one."""
    busy = _spans((r["start"], r["end"]) for r in bookings)
    if len(busy) < 2:
        return []
    frame = _spans(window) or [(busy[0][0], busy[-1][1])]
    out = []
    for (_, end), (start, _) in zip(busy, busy[1:]):
        for a, b in frame:
            lo, hi = max(end, a), min(start, b)
            if hi - lo >= pd.Timedelta(minutes=minutes):
                out.append((lo, hi))
    return out


def shift_words(ev: dict) -> str:
    """'On shift 8:30 AM–3:30 PM · Ski & Snowboard shift'."""
    return f"On shift {rules.fmt_range(pd.Timestamp(ev['start']), pd.Timestamp(ev['end']))} · {ev['title']}"


def free_words(start, end) -> str:
    """'Free 11:45 AM–12:45 PM'."""
    return f"Free {rules.fmt_range(pd.Timestamp(start), pd.Timestamp(end))}"


def now_words(now) -> str:
    """'Now, 10:43 AM'."""
    return f"Now, {rules.fmt_time(pd.Timestamp(now))}"


def day_rows(bookings, shift_blocks, usual, day: date, now=None, gone=()) -> list[dict]:
    """The person's day in order, each row a dict with 'kind' ('shift', 'booking', 'free' or 'now'), 'start' and
    'end' (a 'now' row's are both now); a shift or booking row carries its 'event', every row its 'words' (a booking's
    is its title).

    `bookings`: what they're on that day that isn't a shift (a DataFrame or dicts; all-day ones first, then by start);
    `shift_blocks`: their shifts that day; `usual`: their usual hours that day ([(time, time)], planning.hours_on),
    the window free gaps are looked for in when they have no shift; `now`: on today, the time now (None on any other
    day); `gone`: the ids of bookings they said they can't make (listed, but they don't fill the day).

    A shift comes before a booking that starts with it; a free row sits at its start; the now row sits after every
    row that started by now (before the first one still to start). No now row on a day with nothing on it."""
    books = _records(bookings)
    shifts = _records(shift_blocks)
    gone = {str(g) for g in gone}
    rows: list[dict] = []
    for ev in shifts:
        rows.append({"kind": "shift", "start": pd.Timestamp(ev["start"]), "end": pd.Timestamp(ev["end"]), "event": ev,
                     "words": shift_words(ev), "_order": (0 if _timed(ev) else -1, 0)})
    for ev in books:
        rows.append({"kind": "booking", "start": pd.Timestamp(ev["start"]), "end": pd.Timestamp(ev["end"]),
                     "event": ev, "words": str(ev.get("title") or ""), "_order": (0 if _timed(ev) else -1, 1)})
    live = [r for r in rows if r["kind"] == "booking" and _timed(r["event"])
            and str(r["event"].get("event_id")) not in gone]
    window = [(r["start"], r["end"]) for r in rows if r["kind"] == "shift" and _timed(r["event"])
              and str(r["event"].get("event_id")) not in gone]
    if not window:
        window = [(datetime.combine(day, a), datetime.combine(day, b)) for a, b in usual or () if a and b]
    for a, b in free_gaps(live, window):
        rows.append({"kind": "free", "start": a, "end": b, "words": free_words(a, b), "_order": (0, 2)})
    # All-day ones first, then by start; at one start a shift, then a booking, then a free row.
    rows.sort(key=lambda r: (r["_order"][0], r["start"] if r["_order"][0] == 0 else pd.Timestamp(day),
                             r["_order"][1], r["words"]))
    for r in rows:
        r.pop("_order", None)
    if now is not None and rows and pd.Timestamp(now).date() == day:
        t = pd.Timestamp(now)
        at = next((n for n, r in enumerate(rows) if r["kind"] != "now" and not _all_day_row(r) and r["start"] > t),
                  len(rows))
        rows.insert(at, {"kind": "now", "start": t, "end": t, "words": now_words(t)})
    return rows


def _all_day_row(r: dict) -> bool:
    ev = r.get("event")
    return ev is not None and not _timed(ev)


# ---------------------------------------------------------------------------
# Confirm the day (owner question 2, the default chosen Dec 23, 2026): a day's bookings as asks
# ---------------------------------------------------------------------------
LESSON_TYPES = (*C.PROGRAM_EVENT_TYPES, "training")  # a "lesson" in the day's words; anything else is a "booking"
ASK_SKIP = ("time off", "banner", "closure")         # never asked about


def _noun(evs: list[dict]) -> str:
    """'3 lessons', '1 booking', '2 lessons and 1 booking'."""
    lessons = sum(1 for e in evs if e.get("event_type") in LESSON_TYPES)
    other = len(evs) - lessons
    parts = ([f"{lessons} {'lesson' if lessons == 1 else 'lessons'}"] if lessons else []) + \
        ([f"{other} {'booking' if other == 1 else 'bookings'}"] if other else [])
    return " and ".join(parts)


def _local_day_groups(events, staff_id: str, day: date) -> list[dict]:
    """day_groups' rule (counts.day_groups is the shared one; this is the same rule until it lands)."""
    found = _records(events)
    mine = []
    for e in found:
        if staff_id and not _on(e, staff_id):
            continue
        if e.get("status") == "cancelled" or e.get("event_type") in ASK_SKIP:
            continue
        if pd.Timestamp(e["start"]).date() != day:
            continue
        mine.append(e)
    mine.sort(key=lambda e: (pd.Timestamp(e["start"]), str(e.get("title") or "")))
    shifts = [e for e in mine if e.get("event_type") in SHIFT_TYPES and _timed(e)]
    taken: set[str] = set()
    out: list[dict] = []
    for sh in shifts:
        a, b = pd.Timestamp(sh["start"]), pd.Timestamp(sh["end"])
        inside = [e for e in mine if e is not sh and str(e["event_id"]) not in taken
                  and e.get("event_type") not in SHIFT_TYPES
                  and a <= pd.Timestamp(e["start"]) and pd.Timestamp(e["end"]) <= b]
        taken |= {str(e["event_id"]) for e in inside} | {str(sh["event_id"])}
        words = f"Your shift {rules.fmt_range(a, b)}" + (f" and the {_noun(inside)} in it" if inside else "")
        out.append({"ids": [str(sh["event_id"])] + [str(e["event_id"]) for e in inside],
                    "lead": str(sh["event_id"]), "words": words, "shift": True, "count": len(inside),
                    "events": [sh] + inside})
    for e in mine:
        if str(e["event_id"]) in taken:
            continue
        when = "all day" if not _timed(e) else rules.fmt_time(pd.Timestamp(e["start"]))
        out.append({"ids": [str(e["event_id"])], "lead": str(e["event_id"]),
                    "words": f"{e.get('title') or 'Booking'}, {when}", "shift": False, "count": 1, "events": [e]})
    out.sort(key=lambda g: pd.Timestamp(g["events"][0]["start"]))
    for g in out:
        g.pop("events", None)
    return out


def _on(e: dict, staff_id: str) -> bool:
    """Whether the person is on this booking (planning.on_it: a spot picked up in Roundup counts)."""
    from . import planning
    try:
        return bool(planning.on_it(e, staff_id))
    except Exception:  # an odd row: not theirs
        return False


def _local_day_words(groups: list[dict], events=None) -> str:
    """day_words' rule: 'your shift and 3 lessons', 'your shift', '2 lessons', 'your 2 shifts and 1 lesson'."""
    shifts = sum(1 for g in groups if g.get("shift"))
    inside = sum(int(g.get("count") or 0) for g in groups if g.get("shift"))
    alone = [g for g in groups if not g.get("shift")]
    parts = []
    if shifts:
        parts.append("your shift" if shifts == 1 else f"your {shifts} shifts")
    n = inside + len(alone)
    if n:
        noun = "lesson" if not alone else "booking"
        if events is not None:
            by_id = {str(e["event_id"]): e for e in _records(events)}
            evs = [by_id[i] for g in groups for i in (g["ids"][1:] if g.get("shift") else g["ids"]) if i in by_id]
            if len(evs) == n:
                parts.append(_noun(evs))
                return " and ".join(parts)
        parts.append(f"{n} {noun if n == 1 else noun + 's'}")
    return " and ".join(parts)


def _counts():
    """roundup/counts.py (the counts package, Wave 16) when it is there, else None."""
    try:
        from . import counts as found
    except ImportError:
        return None
    return found


def day_groups(events, staff_id: str, day: date) -> list[dict]:
    """The person's bookings on `day` as asks: a shift (SHIFT_TYPES) and every booking inside its time are one ask,
    any other booking its own. Each: {'ids': [...], 'lead': the shift's or booking's id, 'words': 'Your shift 8:30
    AM–3:30 PM and the 3 lessons in it'}. counts.day_groups when it is there (the one rule), else the same rule
    here."""
    shared = getattr(_counts(), "day_groups", None)
    return shared(events, staff_id, day) if shared is not None else _local_day_groups(events, staff_id, day)


def day_words(groups: list[dict], events=None) -> str:
    """The done line's words for the day's asks: 'your shift and 3 lessons'. counts.day_words when it is there."""
    shared = getattr(_counts(), "day_words", None)
    return shared(groups) if shared is not None else _local_day_words(groups, events)


# ---------------------------------------------------------------------------
# The week
# ---------------------------------------------------------------------------
QUARTERS = {0: "", 1: "\u00bc", 2: "\u00bd", 3: "\u00be"}  # ¼, ½, ¾: hours in words, never a decimal


def _quarters(h: float) -> str:
    """'7¾', '8', '½', '35¼': the hours to the nearest quarter, never a decimal."""
    q = max(0, int(round(float(h or 0) * 4)))
    whole, part = divmod(q, 4)
    return (str(whole) if whole or not part else "") + QUARTERS[part]


def hours_short(h: float) -> str:
    """'7¾ h', '8 h', '½ h': the week strip's buttons ('Tue 7¾ h'). Never a decimal."""
    return f"{_quarters(h)} h"


def hours_spoken(h: float) -> str:
    """'7¾ hours', '1 hour', '½ hour', '35¾ hours'. Never a decimal."""
    n = _quarters(h)
    return f"{n} {'hour' if n in ('1', QUARTERS[1], QUARTERS[2], QUARTERS[3]) else 'hours'}"


def week_days(events: pd.DataFrame, staff_id: str, day: date, conflict_ids=frozenset()) -> list[dict]:
    """Monday to Sunday of the week `day` falls in: [{'day', 'hours', 'off', 'conflict'}]. The hours are
    assistant.week_hours' (every booking the person is on, merged, with setup and takedown; a spot they picked up in
    Roundup too), so they add up to its total; a day with none is a day off. `conflict`: a booking of theirs that day
    is one of `conflict_ids` (the open conflicts they see)."""
    week, frame = assistant._week_frame(events, staff_id, day)
    daily = assistant._daily(frame, staff_id)
    hours = ({d: float(h) for d, h in daily.groupby("date")["hours"].sum().items()}
             if daily is not None and not daily.empty else {})
    hit = set(str(i) for i in conflict_ids)
    clash: set[date] = set()
    if frame is not None and not frame.empty and hit:
        for e in frame.to_dict("records"):
            if str(e["event_id"]) in hit:
                clash.add(pd.Timestamp(e["start"]).date())
    out = []
    for i in range(7):
        d = week + timedelta(days=i)
        h = hours.get(d, 0.0)
        out.append({"day": d, "hours": h, "off": h <= 0, "conflict": d in clash})
    return out


def week_label(row: dict) -> tuple[str, str]:
    """(the button's words, what a screen reader says): ('Tue 7¾ h', 'Tuesday, 7¾ hours'), ('Mon Off', 'Monday,
    day off'), with ' ⚠︎' and ', conflict' for a day with a conflict."""
    d = row["day"]
    short = f"{d:%a} " + ("Off" if row["off"] else hours_short(row["hours"]))
    spoken = f"{d:%A}, " + ("day off" if row["off"] else hours_spoken(row["hours"]))
    if row["conflict"]:
        short += " \u26a0\ufe0e"
        spoken += ", conflict"
    return short, spoken


def week_total(rows: list[dict]) -> float:
    return float(sum(r["hours"] for r in rows))


# ---------------------------------------------------------------------------
# What changed for them
# ---------------------------------------------------------------------------
def _stop(text: str) -> str:
    text = str(text).rstrip()
    return text if text.endswith((".", "!", "?")) else f"{text}."


def change_words(ev: dict, what: str, title: str = "") -> str:
    """'Wed 3:45 PM · Pickleball: Moved from 12:00 PM.' (one period at the end)."""
    start = pd.Timestamp(ev["start"])
    when = f"{start:%a} " + ("all day" if ev.get("all_day") else rules.fmt_time(start))
    return f"{when} · {title or ev['title']}: {_stop(what)}"


def changes_for(events, changed, first: date, last: date, now=None, title_of=None,
                shown: int = CHANGES_SHOWN) -> list[dict]:
    """What changed on the person's bookings from `first` to `last` (both included), soonest first, at most `shown`:
    [{'event_id', 'start', 'title', 'words'}]. `events` are their bookings (cancelled ones too); `changed(ev)` gives
    what changed on one, newest first (ui.change_lines' words); a cancelled booking is 'Cancelled'. One a change
    doesn't touch, one that has ended (`now`) and time off are left out. `title_of(ev)`: the title in words (the
    named title on Home)."""
    title_of = title_of or (lambda e: str(e["title"]))
    out = []
    for ev in sorted(_records(events), key=lambda e: (pd.Timestamp(e["start"]), str(e["title"]))):
        start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
        if not (first <= start.date() <= last) or ev.get("event_type") == "time off":
            continue
        if now is not None and end <= pd.Timestamp(now):
            continue
        if ev.get("status") == "cancelled":
            what = "Cancelled"
        else:
            found = list(changed(ev) or [])
            if not found:
                continue
            what = str(found[0]).split(" · ")[0]
        title = title_of(ev)
        out.append({"event_id": str(ev["event_id"]), "start": start, "title": title,
                    "words": change_words(ev, what, title)})
        if len(out) >= shown:
            break
    return out


def next_words(ev: dict, today: date, title: str = "") -> str:
    """'Next: Wednesday 8:00 AM, Admin.' ('Tomorrow 8:00 AM', 'Thu Dec 31 8:00 AM' further on)."""
    start = pd.Timestamp(ev["start"])
    d = start.date()
    if (d - today).days == 1:
        when = "Tomorrow"
    elif 0 < (d - today).days < 7:
        when = f"{d:%A}"
    else:
        when = f"{d:%a %b} {d.day}"
    at = "all day" if ev.get("all_day") else rules.fmt_time(start)
    return f"Next: {when} {at}, {_stop(title or ev['title'])}"

