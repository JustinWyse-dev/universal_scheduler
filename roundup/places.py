"""Which rooms and vehicles fit a booking, in order, and whether one is free, in a sentence (pure).

Vehicles & rooms (views/resources.py), Fill this booking (views/fill.py) and Conflicts' ready-made fixes
(fixes._resource_fixes) offer another room or vehicle in this one order, so the first one named is the same
everywhere:

- rank_rooms: rooms free for the whole booking, the ones this program used most first ("Archery used it 6 times in
  December"), then rooms at the booking's own location ("Also at The Ranch"), then the rest by name. A lodge room is
  only for a lodge stay ("Lodge room"), and a room only meetings use (the Board Room: meetings_only, read from the
  data) is never offered for a program ("Used for meetings only"); left_out_rooms says so for Fill's Left out.
- rank_vehicles: the same kind first ("12 seats · same kind"), then those with the seats the booking needs, then by
  name; never a trailer in place of a vehicle that carries people.
- free_sentence: "Van 03 is free Thu 9:00–11:00 AM; the other 12-seat van is busy then." A closure counts as busy,
  with its reason ("closed for floor refinishing", rules.closure_reason).

SEATS are placeholders by the words of C.VEHICLE_KINDS, TO CONFIRM with Lodge & operations: no source lists a
vehicle's seats. Nothing here reads a file, draws or writes.
"""
from __future__ import annotations

import re
from datetime import date

import pandas as pd

from . import rules

# Seats by the first word of a vehicle's name (C.VEHICLE_KINDS' words). TO CONFIRM with Lodge & operations: no source
# lists a vehicle's seats, so these are placeholders. A trailer carries no one.
SEATS = {"Van": 12, "Bus": 24, "Suburban": 7, "Car": 4, "Trailer": 0}
TRAILER = "Trailer"
ROOM_TYPES = ("room", "area")          # the places a program or a meeting may move to
LODGE = "lodge room"
LODGE_STAY = "lodge stay"
MEETING = "meeting"
LEFT_LODGE = "Lodge room"
LEFT_MEETINGS = "Used for meetings only"
LEFT_NOT_LODGE = "Not a lodge room"
LEFT_BUSY = "Booked then"
LEFT_TRAILER = "A trailer carries no one"
ANY = "Any "


# ---------------------------------------------------------------------------
# Small pieces
# ---------------------------------------------------------------------------
def kind_word(name) -> str:
    """'Van' of 'Van 03': a vehicle's kind, the first word of its name ("" for a name of one word)."""
    parts = str(name or "").split()
    return parts[0] if len(parts) > 1 else ""


def seats(name) -> int | None:
    """A vehicle's seats from its name's first word (SEATS), None when Roundup doesn't know them."""
    return SEATS.get(kind_word(name))


def _name_key(name) -> tuple:
    """Names in the order a person reads them: 'Van 3' before 'Van 12'."""
    return tuple(int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", str(name)))


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _rows(resources: pd.DataFrame, types) -> list[dict]:
    if resources is None or resources.empty:
        return []
    return resources[resources["resource_type"].isin(list(types))].to_dict("records")


def _blank(x) -> bool:
    return x is None or (isinstance(x, float) and pd.isna(x)) or str(x).strip() == ""


def head_count(ev) -> int | None:
    """How many people a booking carries, when it says: its booked count, else its capacity."""
    for col in ("booked", "capacity"):
        x = (ev or {}).get(col)
        try:
            n = int(float(x))
        except (TypeError, ValueError):
            continue
        if n > 0:
            return n
    return None


def _codes(ev) -> list[str]:
    try:
        return rules.codes_of(ev)
    except (KeyError, TypeError):
        return []


def program_words(code: str) -> str:
    """The program a code names, in words ("Archery"), "" for one Roundup doesn't know."""
    from . import words
    try:
        return str(words.program(code) or "")
    except Exception:  # noqa: BLE001 - an unknown code reads as nothing, never a code alone
        return ""


def _on(ev, lookup: dict) -> list[str]:
    return rules.event_resource_ids(ev, lookup)


# ---------------------------------------------------------------------------
# Rooms
# ---------------------------------------------------------------------------
def meetings_only(resources: pd.DataFrame, events: pd.DataFrame) -> set[str]:
    """The rooms whose bookings in the snapshot are all meetings (event_type 'meeting'), such as the Board Room: never
    offered for a program. Closures don't count; a room nobody booked is not one."""
    rooms = _rows(resources, ("room",))
    if not rooms or events is None or events.empty:
        return set()
    lookup = rules.resource_lookup(pd.DataFrame(rooms))
    kinds: dict[str, set[str]] = {}
    for ev in rules.active(events).to_dict("records"):
        if ev.get("event_type") == rules.CLOSURE:
            continue
        for rid in _on(ev, lookup):
            kinds.setdefault(rid, set()).add(str(ev.get("event_type") or ""))
    return {rid for rid, seen in kinds.items() if seen == {MEETING}}


def _uses(ev, resources: pd.DataFrame, events: pd.DataFrame) -> dict[str, int]:
    """How many times this booking's program (its program code; a meeting: meetings) used each room in the booking's
    month, the booking itself left out."""
    if events is None or events.empty:
        return {}
    codes = set(_codes(ev))
    meeting = ev.get("event_type") == MEETING
    if not codes and not meeting:
        return {}
    start = pd.Timestamp(ev["start"])
    lookup = rules.resource_lookup(resources)
    act = rules.active(events)
    act = act[(act["start"].dt.year == start.year) & (act["start"].dt.month == start.month)]
    out: dict[str, int] = {}
    for e in act.to_dict("records"):
        if str(e.get("event_id")) == str(ev.get("event_id")) or e.get("event_type") == rules.CLOSURE:
            continue
        same = (meeting and e.get("event_type") == MEETING) or (codes and codes & set(_codes(e)))
        if not same:
            continue
        for rid in _on(e, lookup):
            out[rid] = out.get(rid, 0) + 1
    return out


def _uses_words(ev, n: int, today: date | None) -> str:
    """'Archery used it 6 times this month' ('in December' when the booking is in another month than today)."""
    start = pd.Timestamp(ev["start"])
    when = ("this month" if today is not None and (today.year, today.month) == (start.year, start.month)
            else f"in {start:%B}")
    who = ("Meetings" if ev.get("event_type") == MEETING
           else " and ".join(dict.fromkeys(w for w in (program_words(c) for c in _codes(ev)) if w)) or "This program")
    return f"{who} used it {_plural(n, 'time')} {when}"


def _home(ev, resources: pd.DataFrame, instead: str = "") -> str:
    """Where the booking is now: the location of the room it is in (the one it moves from, `instead`, first)."""
    lookup = rules.resource_lookup(resources)
    ids = [lookup.get(instead, instead)] if instead else []
    ids += _on(ev, lookup)
    loc = dict(zip(resources["resource_id"], resources["location"])) if "location" in resources else {}
    for rid in ids:
        where = loc.get(rid)
        if not _blank(where):
            return str(where)
    return ""


def _rooms(ev, resources: pd.DataFrame, events: pd.DataFrame, free_ids, instead: str = "",
           today: date | None = None) -> tuple[list[dict], list[dict]]:
    """(rooms that fit, best first; rooms left out, each with why)."""
    ev = dict(ev)
    stay = ev.get("event_type") == LODGE_STAY
    program = bool(_codes(ev)) or ev.get("event_type") not in (MEETING, LODGE_STAY, None, "")
    lookup = rules.resource_lookup(resources)
    on = set(_on(ev, lookup)) | ({lookup.get(instead, instead)} if instead else set())
    free = {str(x) for x in (free_ids or ())}
    free |= {lookup.get(x, x) for x in list(free)}
    meetings = meetings_only(resources, events) if program and not stay else set()
    uses = _uses(ev, resources, events)
    home = _home(ev, resources, instead)
    types = dict(zip(resources["resource_id"].astype(str), resources["resource_type"].astype(str)))
    was = next((types.get(lookup.get(x, x)) for x in ([instead] if instead else []) + sorted(on) if types.get(
        lookup.get(x, x)) in ROOM_TYPES), "")
    kept, left = [], []
    for r in _rows(resources, (*ROOM_TYPES, LODGE)):
        rid, name = str(r["resource_id"]), str(r["name"])
        if rid in on:
            continue
        base = {"value": rid, "name": name, "type": str(r["resource_type"])}
        if stay and r["resource_type"] != LODGE:
            left.append({**base, "why": LEFT_NOT_LODGE})
            continue
        if not stay and r["resource_type"] == LODGE:
            left.append({**base, "why": LEFT_LODGE})
            continue
        if rid in meetings:
            left.append({**base, "why": LEFT_MEETINGS})
            continue
        if rid not in free:
            left.append({**base, "why": LEFT_BUSY})
            continue
        n = uses.get(rid, 0)
        here = bool(home) and str(r.get("location") or "") == home
        why = [_uses_words(ev, n, today)] if n else []
        if here:
            why.append(f"Also at {home}")
        kept.append({**base, "why": " · ".join(why) or "Free then", "uses": n, "here": here,
                     "same": bool(was) and r["resource_type"] == was})
    kept.sort(key=lambda c: (-c["uses"], not c["same"], not c["here"], _name_key(c["name"])))
    left.sort(key=lambda c: (c["why"] == LEFT_BUSY, _name_key(c["name"])))
    return kept, left


def rank_rooms(ev, resources: pd.DataFrame, events: pd.DataFrame, *, free_ids, instead: str = "",
               today: date | None = None) -> list[dict]:
    """Rooms free for the whole booking (`free_ids`, from the caller's own check), best first: the rooms this program
    used most in the booking's month, then rooms of the kind it is in (a room before a shared area), then rooms at the
    booking's location, then the rest by name. Each: value (the
    resource id), name, type and why ("Archery used it 6 times in December · Also at The Ranch"). `instead`: the room
    it moves from. Never a lodge room for anything but a lodge stay, nor a room only meetings use for a program."""
    return _rooms(ev, resources, events, free_ids, instead, today)[0]


def left_out_rooms(ev, resources: pd.DataFrame, events: pd.DataFrame, *, free_ids, instead: str = "",
                   today: date | None = None) -> list[dict]:
    """The rooms rank_rooms leaves out, each with why: "Lodge room", "Used for meetings only", "Not a lodge room"
    (for a lodge stay) or "Booked then"."""
    return _rooms(ev, resources, events, free_ids, instead, today)[1]


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------
def _vehicles(ev, resources: pd.DataFrame, free_ids, seats_needed: int | None = None,
              instead: str = "") -> tuple[list[dict], list[dict]]:
    ev = dict(ev)
    lookup = rules.resource_lookup(resources)
    names = dict(zip(resources["resource_id"].astype(str), resources["name"].astype(str))) \
        if resources is not None and not resources.empty else {}
    on = set(_on(ev, lookup))
    gone = lookup.get(instead, instead) if instead else ""
    if gone:
        on.add(gone)
    # The kind it is (the one it moves from, else the first one on the trip that carries people).
    movers = [kind_word(names.get(rid, rid)) for rid in ([gone] if gone else []) + sorted(on)]
    want = next((w for w in movers if w), "")
    trailer_ok = want == TRAILER
    need = seats_needed if seats_needed is not None else head_count(ev)
    free = {str(x) for x in (free_ids or ())}
    free |= {lookup.get(x, x) for x in list(free)}
    kept, left = [], []
    for r in _rows(resources, ("vehicle",)):
        rid, name = str(r["resource_id"]), str(r["name"])
        if rid in on:
            continue
        word = kind_word(name)
        base = {"value": rid, "name": name, "type": "vehicle"}
        if (word == TRAILER) != trailer_ok and (word == TRAILER or want == TRAILER):
            left.append({**base, "why": LEFT_TRAILER if word == TRAILER else "Not a trailer"})
            continue
        if rid not in free:
            left.append({**base, "why": LEFT_BUSY})
            continue
        n = seats(name)
        same = bool(want) and word == want
        enough = need is None or n is None or n >= need
        why = [f"{n} seats" if n else ""]
        if same:
            why.append("same kind")
        if need is not None and n is not None and n < need:
            why.append(f"seats fewer than the {need} booked")
        kept.append({**base, "why": " · ".join(w for w in why if w) or "Free then", "seats": n, "same": same,
                     "enough": enough})
    kept.sort(key=lambda c: (not c["same"], not c["enough"], _name_key(c["name"])))
    left.sort(key=lambda c: (c["why"] == LEFT_BUSY, _name_key(c["name"])))
    return kept, left


def rank_vehicles(ev, resources: pd.DataFrame, *, free_ids, seats_needed: int | None = None,
                  instead: str = "") -> list[dict]:
    """Vehicles free for the whole trip (`free_ids`), best first: the same kind as the one it replaces (`instead`) or
    the one on the trip, then those with the seats (`seats_needed`, else the booking's head count when it has one),
    then by name. Never a trailer in place of a vehicle that carries people. Each: value, name, type, seats and why
    ("12 seats · same kind")."""
    return _vehicles(ev, resources, free_ids, seats_needed, instead)[0]


def left_out_vehicles(ev, resources: pd.DataFrame, *, free_ids, seats_needed: int | None = None,
                      instead: str = "") -> list[dict]:
    """The vehicles rank_vehicles leaves out, each with why ("Booked then", "A trailer carries no one")."""
    return _vehicles(ev, resources, free_ids, seats_needed, instead)[1]


# ---------------------------------------------------------------------------
# Is it free?
# ---------------------------------------------------------------------------
def _clock(t) -> str:
    return f"{t.hour % 12 or 12}:{t.minute:02d}"


def span_words(start, end) -> str:
    """'Thu 9:00–11:00 AM' ('Thu 11:30 AM–1:00 PM' across noon)."""
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    if (a.hour < 12) == (b.hour < 12):
        return f"{a:%a} {_clock(a)}–{rules.fmt_time(b)}"
    return f"{a:%a} {rules.fmt_time(a)}–{rules.fmt_time(b)}"


def vehicle_kinds(resources: pd.DataFrame) -> list[tuple[str, int]]:
    """(kind, seats) of every kind of vehicle that carries people, by seats then kind: [("Van", 12), ("Bus", 24)]."""
    found = {}
    for r in _rows(resources, ("vehicle",)):
        word = kind_word(r["name"])
        n = SEATS.get(word)
        if word and n:
            found[word] = n
    return sorted(found.items(), key=lambda kv: (kv[1], kv[0]))


def kind_target(word: str, n: int) -> str:
    return f"{ANY}{n}-seat {word.lower()}"


def place_target(location: str) -> str:
    return f"{ANY}room at {location}"


def targets(resources: pd.DataFrame, rooms_first: bool = False) -> list[str]:
    """What "Is it free?" can ask about, in words: each kind of vehicle ("Any 12-seat van"), the rooms at each place
    ("Any room at The Ranch"), then each vehicle and room by name. `rooms_first`: rooms before vehicles."""
    kinds = [kind_target(w, n) for w, n in vehicle_kinds(resources)]
    rooms = _rows(resources, ROOM_TYPES)
    places = list(dict.fromkeys(str(r["location"]) for r in rooms if not _blank(r.get("location"))))
    vehicles = sorted((str(r["name"]) for r in _rows(resources, ("vehicle",))
                       if kind_word(r["name"]) != TRAILER), key=_name_key)
    names = sorted((str(r["name"]) for r in rooms), key=_name_key)
    van_part, room_part = kinds + vehicles, [place_target(p) for p in places] + names
    return room_part + van_part if rooms_first else van_part + room_part


def _members(target: str, resources: pd.DataFrame) -> tuple[list[dict], str, str]:
    """(the resources a target names, what one of them is called ('12-seat van', 'room'), the kind of target:
    'one', 'kind' or 'place')."""
    t = str(target)
    for w, n in vehicle_kinds(resources):
        if t == kind_target(w, n):
            rows = [r for r in _rows(resources, ("vehicle",)) if kind_word(r["name"]) == w]
            return rows, f"{n}-seat {w.lower()}", "kind"
    rooms = _rows(resources, ROOM_TYPES)
    for r in rooms:
        if not _blank(r.get("location")) and t == place_target(str(r["location"])):
            return [x for x in rooms if str(x.get("location") or "") == str(r["location"])], "room", "place"
    for r in _rows(resources, (*ROOM_TYPES, LODGE, "vehicle")):
        if t in (str(r["name"]), str(r["resource_id"])):
            return [r], _noun(r), "one"
    return [], "", "one"


def _noun(r: dict) -> str:
    if r["resource_type"] == "vehicle":
        word, n = kind_word(r["name"]), seats(r["name"])
        return f"{n}-seat {word.lower()}" if word and n else (word.lower() or "vehicle")
    return "lodge room" if r["resource_type"] == LODGE else "room"


def _peers(r: dict, resources: pd.DataFrame) -> list[dict]:
    """The others like it: vehicles of its kind, rooms of its type (rooms and shared areas) at its place."""
    if r["resource_type"] == "vehicle":
        word = kind_word(r["name"])
        return [x for x in _rows(resources, ("vehicle",)) if kind_word(x["name"]) == word and x["resource_id"] !=
                r["resource_id"]] if word else []
    types = (LODGE,) if r["resource_type"] == LODGE else ROOM_TYPES
    return [x for x in _rows(resources, types) if x["resource_id"] != r["resource_id"]
            and str(x.get("location") or "") == str(r.get("location") or "")]


def busy(r: dict, start, end, events: pd.DataFrame, resources: pd.DataFrame) -> dict | None:
    """What holds one room or vehicle at some time between `start` and `end`, the first to start: {"event", "closed"
    (a closure), "reason" (rules.closure_reason)}; None when it is free the whole time."""
    if events is None or events.empty:
        return None
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    act = rules.active(events)
    act = act[(act["start"] < b) & (act["end"] > a)]
    if act.empty:
        return None
    lookup = rules.resource_lookup(resources)
    found = [e for e in act.sort_values("start").to_dict("records") if str(r["resource_id"]) in _on(e, lookup)]
    if not found:
        return None
    shut = [e for e in found if e.get("event_type") == rules.CLOSURE]
    e = shut[0] if shut else found[0]
    return {"event": e, "closed": bool(shut), "reason": rules.closure_reason(e, str(r["name"])) if shut else ""}


def _busy_words(r: dict, hold: dict, start, end, resources=None) -> str:
    """'MPR2 is booked Thu 9:00–10:15 AM (Archery · Sample Charter Academy)', 'MPR2 is closed for floor refinishing
    then'."""
    from . import words
    name = str(r["name"])
    e = hold["event"]
    if hold["closed"]:
        why = str(hold["reason"] or "").strip()
        if why and not why.lower().startswith("for "):
            why = f"for {why}"
        return f"{name} is closed {why} then" if why else f"{name} is closed then"
    a, b = max(pd.Timestamp(e["start"]), pd.Timestamp(start).normalize()), pd.Timestamp(e["end"])
    same_day = pd.Timestamp(e["start"]).date() == pd.Timestamp(e["end"]).date() == pd.Timestamp(start).date()
    title = words.title(e, resources) or str(e.get("title") or "")
    when = span_words(a, b) if same_day and not e.get("all_day") else "then"
    return f"{name} is booked {when} ({title})"


def _join(names: list[str]) -> str:
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def _others_line(r: dict, start, end, events, resources, noun: str) -> str:
    """After a free one: 'the other 12-seat van is busy then' / 'is free too'; with several, how many are free."""
    peers = _peers(r, resources)
    if not peers:
        return ""
    free = [p for p in peers if busy(p, start, end, events, resources) is None]
    if len(peers) == 1:
        return f"the other {noun} is {'free too' if free else 'busy then'}"
    if not free:
        return f"the other {_plural(len(peers), noun)} are busy then"
    names = sorted((str(p["name"]) for p in free), key=_name_key)
    if len(names) > 2:
        return f"{names[0]}, {names[1]} and {_plural(len(names) - 2, 'more')} are free too"
    return f"{_join(names)} {'is' if len(names) == 1 else 'are'} free too"


def _instead(r: dict, start, end, events, resources) -> str:
    """After a busy one: the first other one like it that is free ('MPR3 is free then'), else that none is."""
    peers = sorted(_peers(r, resources), key=lambda p: _name_key(p["name"]))
    free = [p for p in peers if busy(p, start, end, events, resources) is None]
    if free:
        return f"{free[0]['name']} is free then"
    if not peers:
        return ""
    noun = _noun(r)
    return f"no other {noun} is free then"


def _other_vehicles(word: str, start, end, events, resources) -> str:
    """When every vehicle of a kind is busy: the other vehicles that carry people and are free ('Bus 05 is free')."""
    rows = [x for x in _rows(resources, ("vehicle",)) if kind_word(x["name"]) not in (word, TRAILER, "")]
    free = sorted((str(x["name"]) for x in rows if busy(x, start, end, events, resources) is None), key=_name_key)
    if not free:
        return "no other vehicle is free then"
    return f"{_join(free)} {'is' if len(free) == 1 else 'are'} free"


def _sentence(*parts: str) -> str:
    text = "; ".join(p for p in parts if p)
    return (text[:1].upper() + text[1:] + ".") if text else ""


def free_sentence(target: str, start, end, events: pd.DataFrame, resources: pd.DataFrame) -> str:
    """'Is it free?' answered in one sentence. `target`: a name ('Van 03') or a kind and size ('Any 12-seat van',
    'Any room at The Ranch').

    - 'Van 03 is free Thu 9:00–11:00 AM; the other 12-seat van is busy then.'
    - 'MPR2 is booked Thu 9:00–10:15 AM (Archery · Sample Charter Academy); MPR3 is free then.'
    - 'Both 12-seat vans are busy then; Bus 05 is free.'
    A closure counts as busy, with its reason ('MPR2 is closed for floor refinishing then')."""
    rows, noun, how = _members(target, resources)
    when = span_words(start, end)
    if not rows:
        return f"Roundup doesn't know {target}."
    holds = {str(r["resource_id"]): busy(r, start, end, events, resources) for r in rows}
    if how == "one":
        r = rows[0]
        hold = holds[str(r["resource_id"])]
        if hold is None:
            return _sentence(f"{r['name']} is free {when}", _others_line(r, start, end, events, resources, noun))
        return _sentence(_busy_words(r, hold, start, end, resources), _instead(r, start, end, events, resources))
    free = sorted((str(r["name"]) for r in rows if holds[str(r["resource_id"])] is None), key=_name_key)
    taken = sorted((r for r in rows if holds[str(r["resource_id"])] is not None), key=lambda r: _name_key(r["name"]))
    if not free:
        if len(rows) == 1:
            lead = _busy_words(taken[0], holds[str(taken[0]["resource_id"])], start, end, resources)
        else:
            lead = f"{'Both' if len(rows) == 2 else f'All {len(rows)}'} {noun}s are busy then"
        if how == "kind":
            word = kind_word(rows[0]["name"])
            return _sentence(lead, _other_vehicles(word, start, end, events, resources))
        return _sentence(lead)
    head = f"{_join(free)} {'is' if len(free) == 1 else 'are'} free {when}"
    if not taken:
        return _sentence(head if len(rows) == 1 else f"{'Both' if len(rows) == 2 else f'All {len(rows)}'} "
                                                     f"{noun}s are free {when}: {_join(free)}")
    busy_names = [str(r["name"]) for r in taken]
    tail = f"{_join(busy_names)} {'is' if len(busy_names) == 1 else 'are'} " + (
        "closed then" if all(holds[str(r['resource_id'])]["closed"] for r in taken) else "busy then")
    return _sentence(head, tail)
