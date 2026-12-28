"""Lodge & operations' resource day (pure): each room, lodge room and vehicle with something that day as a lane.

`lanes(day_events, resources, day, *, turnovers, hits, now=None)` gives one lane per room, lodge room and vehicle
that has something that day (views/resources._bookings reads which bookings hold which resource, closures marked),
each with its bookings as bars and one line under its name that says what matters about it:

- "⚠︎ Double-booked 1:30–2:00 PM": the overlap of two of its bookings that the double-booking rule flags;
- "Arrives 3:00 PM · 2 nights", "Leaves 11:00 AM", "Turnover 11:00 AM–3:00 PM": a lodge stay arriving, leaving, or
  one leaving and another arriving the same day (groupsplan.lodge_stays; a stay kept by its dates only arrives at
  the catalog's check-in and leaves before housekeeping's window, rules.turnover_limit);
- "Out 9:00 AM–1:00 PM · Ski transport": a vehicle's trip, its times and its title;
- "Closed: floor refinishing": a closure on it, with its own words after the colon in its title ("CLOSED - MPR2:
  floor refinishing"); "Closed" when it gives none.

A lane is a problem when it is double-booked, closed with a booking in it, or turns over on a day with more rooms
out than housekeeping can turn (groupsplan.turnovers' "over"). Lanes with a problem come first, then rooms, lodge
rooms and vehicles, each by name. `free(resources, lanes)` lists every room, lodge room and vehicle with nothing
that day. Nothing here draws or writes; views/lodge_home.py draws it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from . import config as C
from . import groupsplan, readiness, rules

# The kinds of thing a lane is, in the order they come, and their names as Vehicles & rooms says them.
TYPES = ("room", "lodge room", "vehicle")
TYPE_WORDS = {"room": "Room", "lodge room": "Lodge room", "vehicle": "Vehicle"}
DOUBLE = ("room_double_booked", "vehicle_double_booked")
WARN = "\u26a0\ufe0e"
DOUBLE_WORDS = f"{WARN} Double-booked"
CLOSED_WORDS = "Closed"


def closed_words(ev) -> str:
    """'Closed: floor refinishing' (the closure's own words after the colon in its title, 'CLOSED - MPR2: floor
    refinishing'); 'Closed' when it gives none ('Board Room is closed', 'CLOSED - Building maintenance' names no
    room before a colon, so its words after the dash are the reason)."""
    title = str((ev or {}).get("title") or "").strip()
    why = ""
    if ":" in title:
        why = title.split(":", 1)[1].strip()
    elif title.upper().startswith("CLOSED -") or title.upper().startswith("CLOSED –"):
        why = title[8:].strip()
    why = why.rstrip(".")
    rooms = {str(r).strip().lower() for r in ((ev or {}).get("rooms") or [])}
    if why and {p.strip().lower() for p in why.split(",")} <= rooms:
        why = ""  # "Unavailable: MPR2, MPR3" names its rooms, not a reason
    if why and not why[:2].isupper():
        why = why[:1].lower() + why[1:]  # "Closed: building maintenance", but "Closed: HVAC work"
    return f"{CLOSED_WORDS}: {why}" if why else CLOSED_WORDS


def lane_name(rid: str, name: str, kind: str, resources=None) -> str:
    """A lane's name: a vehicle by the name on its side ('Bus 05', never 'B05': words.vehicle), anything else as
    Roundup names it."""
    if kind != "vehicle":
        return name
    from . import words
    said = words.vehicle(rid, resources)
    return said if said and said != rid else name


def _clock(t) -> str:
    """'1:30' without its AM or PM."""
    return f"{t.hour % 12 or 12}:{t.minute:02d}"


def span(start, end) -> str:
    """'1:30–2:00 PM' when both are in the same half of the day, else '11:30 AM–1:00 PM'."""
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    if (a.hour < 12) == (b.hour < 12) and a.date() == b.date():
        return f"{_clock(a)}–{rules.fmt_time(b)}"
    return rules.fmt_range(a, b)


def _within(start, end, day: date) -> str:
    """A span inside one day: '1:30–2:00 PM', 'from 4:00 PM' (to midnight), 'until 10:00 AM' (from midnight), or
    'all day'."""
    d0 = pd.Timestamp(day)
    a, b = max(pd.Timestamp(start), d0), min(pd.Timestamp(end), d0 + pd.Timedelta(days=1))
    if a == d0 and b == d0 + pd.Timedelta(days=1):
        return "all day"
    if b == d0 + pd.Timedelta(days=1):
        return f"from {rules.fmt_time(a)}"
    if a == d0:
        return f"until {rules.fmt_time(b)}"
    return span(a, b)


def named(ev, place: str = "", resources=None) -> str:
    """The booking's title as Home names it (words.title: "Archery · Morning Group"; a code Roundup doesn't know is
    dropped, "PC ALL - Winter Club" -> "Winter Club"), on its vehicle's own lane without the vehicle the lane names
    ("Sample School pickup" on Bus 05's lane, never "B05- Sample School pickup")."""
    from . import words
    said = str(words.title(ev, resources))
    lead = f"{place} · " if place else ""
    return said[len(lead):] if lead and said.startswith(lead) and len(said) > len(lead) else said


def _bar_label(ev: dict, place: str, plan=None, day: date | None = None, resources=None) -> str:
    """A bar's words on its own lane: the booking's named title; a lodge stay in the one stay wording (stay_words:
    "Sample Ski Club · 5 guests", "Guest"), never the room or vehicle the lane already names nor "Non-Program"."""
    if ev.get("event_type") != "lodge stay":
        return named(ev, place, resources)
    return stay_words(ev, plan, stay_night(ev, day) if day is not None else None)


# ---------------------------------------------------------------------------
# One wording for a lodge stay and for a day's turnovers (Lodge's Home and Lodge's boards on Program schedules)
# ---------------------------------------------------------------------------
HOLD = "\u25d0"  # ◐: on hold, never a color alone (a request has its own mark, config.STATUSES' hourglass)
CHECK = "\u24d8"  # ⓘ: a check (the lodge turnover rule is one), never ⚠︎
PLAN_TIP = "Group from the Big Picture plan"
HELD_WORDS = {"hold": "On hold", "request": "Requested"}


def stay_kind(ev) -> str:
    """'program', 'guest' (a Non-Program stay, a resident: someone staying on their own) or '' for a lodge stay,
    from the reservation's type in its title ("Lodge Room 101 – Program") or its tags."""
    e = ev or {}
    words = " ".join([str(e.get("title") or ""), *[str(t) for t in (e.get("tags") or [])]]).lower()
    if "non-program" in words or "non program" in words or "resident" in words:
        return "guest"
    return "program" if "program" in words else ""


def _guests(ev) -> int | None:
    try:
        n = float((ev or {}).get("booked"))
    except (TypeError, ValueError):
        return None
    return int(n) if n == n and n > 0 else None


def stay_night(ev, day: date) -> date:
    """The night a stay covers on or around `day`: that day's night, or its last night on the day it leaves."""
    end = pd.Timestamp((ev or {}).get("end") or day)
    last = (end - pd.Timedelta(seconds=1)).date()
    start = pd.Timestamp((ev or {}).get("start") or day).date()
    return max(start, min(day, last))


def stay_bits(ev, plan=None, night: date | None = None) -> tuple[str, bool, str]:
    """(the stay's words, named from the Big Picture plan?, its hold words or ""). Never a guest's name:
    - a Program stay on a night the plan has exactly one group (groupsplan.plan_group): "Sample Ski Club · 5 guests";
      otherwise "Program stay · 5 guests";
    - a Non-Program stay (or a resident): "Guest" for one, "Guests · 3" for more;
    - on hold or requested: "◐ On hold · " or "⧗ Requested · " before it (each status's own mark)."""
    e = ev or {}
    n = _guests(e)
    kind = stay_kind(e)
    named_from_plan = False
    if kind == "guest":
        words = "Guest" if (n or 1) <= 1 else f"Guests · {n}"
    else:
        start = pd.Timestamp(e.get("start")).date() if e.get("start") is not None else None
        group = groupsplan.plan_group(plan, night or start) if (plan is not None and (night or start)) else None
        named_from_plan = bool(group) and kind == "program"
        head = group if named_from_plan else ("Program stay" if kind == "program" else "Lodge stay")
        words = f"{head} · {_plural(n, 'guest')}" if n else head
    status = str(e.get("status") or "")
    held = HELD_WORDS.get(status, "")
    if held:
        words = f"{C.STATUSES[status]['icon']} {held} · {words}"
    return words, named_from_plan, held


def stay_words(ev, plan=None, night: date | None = None) -> str:
    """A lodge stay in words (stay_bits): "Sample Ski Club · 5 guests", "Program stay · 5 guests", "Guest",
    "Guests · 3", "◐ On hold · Program stay · 2 guests". The one wording Lodge's Home and its boards use."""
    return stay_bits(ev, plan, night)[0]


def stay_title(ev) -> str:
    """A lodge stay named in a list of other bookings (Groups & holds' Holds, whose row says the room and the hold
    beside it): "Lodge stay · 2 guests", "Program stay · 5 guests", "Lodge stay"; never the room nor "Non-Program",
    and never a guest's name."""
    n = _guests(ev)
    head = "Program stay" if stay_kind(ev) == "program" else "Lodge stay"
    return f"{head} · {_plural(n, 'guest')}" if n else head


def turnover_line(row: dict, hours: int | None = None) -> str:
    """One day's turnovers against what housekeeping can turn (a row of groupsplan.turnovers; `hours` its window,
    rules.turnover_limit's): 'Sat Dec 26: 26 rooms turn over · at most 25 in 6 hours'; over the limit, a check:
    'ⓘ Sat Dec 26: 26 rooms turn over · 1 more than housekeeping can turn in 6 hours'; 'Mon Dec 28: no rooms turn
    over'. The one wording on Lodge's Home (This week, Tomorrow) and on Lodge's and Turnovers' boards."""
    d = pd.Timestamp(row["day"]).date()
    out, cap = int(row.get("out") or 0), int(row.get("capacity") or 0)
    hours = hours if hours is not None else rules.turnover_limit()[1]
    head = f"{d:%a %b} {d.day}"
    if not out:
        return f"{head}: no rooms turn over"
    turn = f"{_plural(out, 'room')} {'turns' if out == 1 else 'turn'} over"
    window = _plural(hours, "hour")
    if bool(row.get("over")) or out > cap:
        return f"{CHECK} {head}: {turn} · {out - cap} more than housekeeping can turn in {window}"
    return f"{head}: {turn} · at most {cap} in {window}"


def _midnight(ts) -> bool:
    ts = pd.Timestamp(ts)
    return ts.hour == 0 and ts.minute == 0


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def on_the_day(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """The bookings a resource day shows: everything on the day, and lodge stays leaving that day (a stay kept by
    its dates ends at midnight on the day it leaves, so ui.on_day leaves it out)."""
    if events.empty:
        return events
    lo = pd.Timestamp(day)
    hi = lo + pd.Timedelta(days=1)
    on = (events["start"] < hi) & (events["end"] > lo)
    leaving = (events["event_type"] == "lodge stay") & (events["end"] == lo)
    return events[on | leaving]


def _check_in(day: date) -> pd.Timestamp:
    """The catalog's check-in on `day` (rules.turnover_limit: "4:00 PM")."""
    try:
        t = datetime.strptime(rules.turnover_limit()[2], "%I:%M %p").time()
    except ValueError:
        t = datetime.strptime("4:00 PM", "%I:%M %p").time()
    return pd.Timestamp.combine(day, t)


def _leave_by(day: date) -> pd.Timestamp:
    """When a stay kept by its dates is out: the start of housekeeping's window before check-in."""
    return _check_in(day) - pd.Timedelta(hours=rules.turnover_limit()[1])


def _stay_times(ev: dict, day: date) -> tuple[pd.Timestamp, pd.Timestamp, bool, bool]:
    """(start, end, arrives today, leaves today) of a lodge stay, a stay kept by its dates arriving at check-in and
    leaving before housekeeping's window."""
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    arrives = start.date() == day
    leaves = end.date() == day
    if _midnight(start):
        start = _check_in(start.date())
    if _midnight(end):
        end = _leave_by(end.date())
    return start, end, arrives, leaves


def _nights(ev: dict) -> int:
    return max(1, (pd.Timestamp(ev["end"]).normalize() - pd.Timestamp(ev["start"]).normalize()).days)


def _bookings(events: pd.DataFrame, resources: pd.DataFrame) -> pd.DataFrame:
    """Each resource's bookings (views/resources._bookings: one row per resource and booking, closures marked). Read
    from there so Vehicles & rooms and this day always agree on what holds what."""
    from .views import resources as res_view  # views/resources imports streamlit; kept out of this module's import
    return res_view._bookings(events, resources, list(TYPES))


def lanes(day_events: pd.DataFrame, resources: pd.DataFrame, day: date, *, turnovers: pd.DataFrame | None = None,
          hits: pd.DataFrame | None = None, now=None, status_of=None, plan=None) -> list[dict]:
    """One lane per room, lodge room and vehicle that has something on `day` (module docstring). Each lane:
    name, resource_id, type ("Room", "Lodge room", "Vehicle"), kind (the resource type), bars (event_id, start, end,
    label, status, icon, conflict, closure, over; drawn in their own rows where they overlap), overlaps ((start, end)
    of each double-booked overlap), line (the words under the name, "" when there is nothing to say), parts (the
    line's pieces), problem (True or False). `turnovers`: groupsplan.turnovers for the day (the over-the-limit
    flag); `hits`: the day's resource hits (rules' rows: rule_id, subject, event_ids); `status_of(ev)` gives a
    booking's readiness.Status (the session's ctx.status), else its status is left out; `now` marks bars that have
    ended (`over`); `plan`: the Big Picture plan, so a Program stay is named by its one planned group (stay_words)."""
    if day_events is None or day_events.empty:
        return []
    events = on_the_day(day_events, day)
    if events.empty:
        return []
    book = _bookings(events, resources)
    if book.empty:
        return []
    res = resources.set_index("resource_id")
    by_id = {e["event_id"]: e for e in events.to_dict("records")}
    hits = hits if hits is not None else pd.DataFrame(columns=["rule_id", "subject", "event_ids"])
    over_day = bool(turnovers is not None and not turnovers.empty
                    and turnovers.loc[pd.to_datetime(turnovers["day"]).dt.date == day, "over"].any())
    now_ts = pd.Timestamp(now) if now is not None else None
    out = []
    for rid, grp in book.groupby("resource_id", sort=False):
        kind = str(res.loc[rid, "resource_type"]) if rid in res.index else ""
        if kind not in TYPES:
            continue
        name = lane_name(str(rid), str(res.loc[rid, "name"]), kind, resources)
        ids = list(dict.fromkeys(grp["event_id"]))
        evs = [by_id[i] for i in ids if i in by_id]
        closures = [e for e in evs if e["event_type"] == rules.CLOSURE]
        booked = [e for e in evs if e["event_type"] != rules.CLOSURE]
        bars = []
        for e in evs:
            start, end = pd.Timestamp(e["start"]), pd.Timestamp(e["end"])
            if e["event_type"] == "lodge stay":
                start, end, _, _ = _stay_times(e, day)
            st_ = status_of(e) if status_of is not None and e["event_type"] != rules.CLOSURE else None
            bars.append({"event_id": e["event_id"], "start": start, "end": end,
                         "label": closed_words(e) if e["event_type"] == rules.CLOSURE
                         else _bar_label(e, name, plan, day, resources),
                         "status": st_.key if st_ is not None and st_.applies else "",
                         "words": st_.label if st_ is not None and st_.applies else "",
                         "icon": st_.icon if st_ is not None and st_.applies else "",
                         "problem": bool(st_ is not None and st_.applies and st_.problem),
                         "conflict": False, "closure": e["event_type"] == rules.CLOSURE,
                         "over": bool(now_ts is not None and end <= now_ts)})
        parts: list[str] = []
        problem = False
        overlaps = []
        # Double-booked: the rule's own hits about this resource, both bookings on it today. Two holds on one place
        # are a check (rules._two_holds), never "Double-booked".
        mine = hits[(hits["rule_id"].isin(DOUBLE)) & (hits["subject"] == name)
                    & (hits["severity"] == "conflict" if "severity" in hits else True)] if not hits.empty else hits
        for h in mine.to_dict("records"):
            pair = [b for b in bars if b["event_id"] in set(h["event_ids"])]
            if len(pair) < 2:
                continue
            a0 = max(p["start"] for p in pair)  # a lodge stay's times as its bar shows them (check-in, check-out)
            b0 = min(p["end"] for p in pair)
            lo, hi = max(a0, pd.Timestamp(day)), min(b0, pd.Timestamp(day) + pd.Timedelta(days=1))
            if hi <= lo:
                continue
            overlaps.append((lo, hi))
            for b in bars:
                if b["event_id"] in {p["event_id"] for p in pair}:
                    b["conflict"] = True
        if overlaps:
            problem = True
            first = min(overlaps)
            more = len(overlaps) - 1
            parts.append(f"{DOUBLE_WORDS} {_within(*first, day)}" + (f" and {_plural(more, 'more time')}" if more else ""))
        if closures:
            parts.append(closed_words(closures[0]))
            shut = hits[(hits["rule_id"] == "room_closed") & (hits["subject"] == name)] if not hits.empty else hits
            inside = {i for e_ids in shut["event_ids"] for i in e_ids} - {c["event_id"] for c in closures}
            inside &= set(ids)
            if not shut.empty and inside:
                problem = True
                parts.append(f"{WARN} {_plural(len(inside), 'booking')} while closed")
                for b in bars:
                    if b["event_id"] in inside:
                        b["conflict"] = True
        if kind == "lodge room":
            stays = [e for e in booked if e["event_type"] == "lodge stay"]
            came = [e for e in stays if pd.Timestamp(e["start"]).date() == day]
            gone = [e for e in stays if pd.Timestamp(e["end"]).date() == day]
            if came and gone:
                a = _stay_times(gone[0], day)[1]
                b = _stay_times(came[0], day)[0]
                parts.append(f"Turnover {span(a, b)}" if b > a else "Turnover")
            elif came:
                e = came[0]
                parts.append(f"Arrives {rules.fmt_time(_stay_times(e, day)[0])} · {_plural(_nights(e), 'night')}")
            elif gone:
                parts.append(f"Leaves {rules.fmt_time(_stay_times(gone[0], day)[1])}")
            elif stays:
                last = pd.Timestamp(stays[0]["end"]).date()
                parts.append(f"Staying · leaves {last:%a %b} {last.day}")
            if gone and over_day:
                problem = True
                parts.append(f"{CHECK} Turnover over the limit")  # a check (the lodge turnover rule), never ⚠︎
        elif kind == "vehicle" and booked:
            trips = sorted(booked, key=lambda e: pd.Timestamp(e["start"]))
            t = trips[0]
            said = named(t, name, resources)  # its title, without the vehicle the lane names
            line = f"Out {span(t['start'], t['end'])} · {said}"
            if len(trips) > 1:
                line = f"{_plural(len(trips), 'trip')}, the first out {span(t['start'], t['end'])} · {said}"
            parts.append(line)
        elif kind == "room" and booked and not parts:
            parts.append(_plural(len(booked), "booking"))
        out.append({"name": name, "resource_id": rid, "kind": kind, "type": TYPE_WORDS[kind],
                    "bars": sorted(bars, key=lambda b: (b["start"], b["end"])), "overlaps": overlaps,
                    "parts": parts, "line": " · ".join(parts), "problem": problem})
    order = {k: i for i, k in enumerate(TYPES)}
    return sorted(out, key=lambda ln: (not ln["problem"], order[ln["kind"]], _name_key(ln["name"])))


def _name_key(name: str) -> tuple:
    """Names in the order a person reads them: 'Van 3' before 'Van 12'."""
    import re
    return tuple(int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", str(name)))


def free(resources: pd.DataFrame, lanes_: list[dict]) -> list[str]:
    """Every room, lodge room and vehicle with nothing that day: rooms, then lodge rooms, then vehicles, each by
    name."""
    used = {ln["resource_id"] for ln in lanes_}
    res = resources[resources["resource_type"].isin(TYPES) & ~resources["resource_id"].isin(used)]
    order = {k: i for i, k in enumerate(TYPES)}
    rows = sorted(res.to_dict("records"), key=lambda r: (order[r["resource_type"]], _name_key(r["name"])))
    return [str(r["name"]) for r in rows]


def hours(lanes_: list[dict], day: date) -> tuple[int, int]:
    """(first hour, last hour) of the grid: the working day, stretched to every bar on it, each clipped to the day."""
    from .assistant import fit_hours
    d0 = pd.Timestamp(day)
    # A closure is all day: it never stretches the grid to midnight. Anything else that runs past the day stretches
    # it only to the hour it starts or ends in on the day (fit_hours).
    recs = [{"start": b["start"], "end": b["end"], "all_day": b["closure"]} for ln in lanes_ for b in ln["bars"]]
    return fit_hours([r for r in recs if r["end"] > r["start"]], day, day)


def turnover_rows(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """groupsplan.turnovers for one day (what `lanes` reads for "over the limit")."""
    return groupsplan.turnovers(events, day, day)


def lane_words(lane: dict) -> str:
    """A lane as a screen reader says it: 'MPR3, Room: ⚠︎ Double-booked 1:30–2:00 PM'."""
    return f"{lane['name']}, {lane['type']}" + (f": {lane['line']}" if lane["line"] else "")

