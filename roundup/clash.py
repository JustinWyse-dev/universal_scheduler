"""What a conflict is, drawn: its kind, its lanes and bars, a phone's short list and its headline (pure).

Conflicts lists each hit under one kind (KINDS, kind_of: the first seven by the rule, KIND_OF; a check, a hit
settled as fine and a hit another team decides each under its own) and draws the open one as a clash: one lane
per person, place, program, horse or day, each booking a bar, the bookings that clash marked (views/clash_view.py
draws it). Bookings are named as Home names them (words.title: "Archery · Sample Therapy Group", "Van 12 · School
field trip"), people by first name and initial; a volunteer is never named ("Someone"), time off is only "Time
off". rules.py doesn't change: its messages are in the rule digest and in review fingerprints, so every headline is
said in names here (headline hands rules.headline the hit's bookings with their titles in words) and block_capacity's
is worked out here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pandas as pd

from . import config as C
from . import people, readiness, rules, words

# The kinds Conflicts' row of choices offers, in this order: (key, words).
KINDS = (("people", "People on two bookings"), ("block", "Too many in one time block"),
         ("hours", "Outside the program's hours"), ("places", "Rooms and vehicles"), ("horses", "Horses"),
         ("time", "People's hours and days off"), ("other", "Other rules"), ("checks", "ⓘ Checks"),
         ("fine", "Fine as booked"), ("waiting", "Waiting on others"))
KIND_WORDS = dict(KINDS)
RULE_KINDS = tuple(k for k, _ in KINDS[:7])  # what a rule's own hits are (KIND_OF)

_PEOPLE = {"staff_double_booked", "ski_one_lesson_per_half"}
_BLOCK = {"block_capacity"}
_HOURS = {"time_blocks", "weekdays_only"}
_PLACES = {"vehicle_double_booked", "room_double_booked", "room_closed", "equipment_pool", "bike_sharing",
           "lodge_turnover"}
_HORSES = {"horse_double_booked", "horse_unavailable", "horse_work_limit", "arena_horse_limit"}
_TIME = {"weekly_hours", "days_off", "specialist_hours", "on_time_off", "outside_availability", "two_departments",
         "ski_available", "ski_aud_09"}


def _kind_for(rule_id: str) -> str:
    for kind, ids in (("people", _PEOPLE), ("block", _BLOCK), ("hours", _HOURS), ("places", _PLACES),
                      ("horses", _HORSES), ("time", _TIME)):
        if rule_id in ids:
            return kind
    return "other"


# Every rule Roundup runs, to one of the first seven kinds (a new rule lands in "other" until it's placed).
KIND_OF = {rid: _kind_for(rid) for rid in rules.RULE_NAMES}


def kind_of(hit, yours: bool) -> str:
    """The kind a hit is listed under: a check under Checks whatever its rule; one approved or cleared (rules.QUIET)
    under Fine as booked; one another team decides under Waiting on others; else its rule's kind (KIND_OF)."""
    sev = str(hit.get("severity") or "")
    if sev == "check":
        return "checks"
    if sev in rules.QUIET:
        return "fine"
    if not yours:
        return "waiting"
    rid = str(hit.get("rule_id") or "")
    return KIND_OF.get(rid, _kind_for(rid))


# ---------------------------------------------------------------------------
# The clash
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Lane:
    key: str
    label: str
    kind: str  # person | room | vehicle | block | horse | day | booking


@dataclass(frozen=True)
class Bar:
    lane: str
    start: datetime
    end: datetime
    words: str
    event_id: str
    clashing: bool
    all_day: bool = False


@dataclass
class Clash:
    window: tuple[datetime | None, datetime | None]
    lanes: list[Lane] = field(default_factory=list)
    bars: list[Bar] = field(default_factory=list)
    limit: str = ""
    weekly: bool = False  # one lane per day of a week: the bars are drawn by their time of day


def _ts(x) -> datetime:
    return pd.Timestamp(x).to_pydatetime()


def _events(hit, events_by_id: dict) -> list[dict]:
    ids = hit.get("event_ids")
    ids = [] if ids is None or isinstance(ids, (str, float)) else list(ids)
    found = [events_by_id[i] for i in ids if i in events_by_id]
    return found


def bar_words(ev) -> str:
    """A booking's name on a bar: Home's ("Archery · Sample Therapy Group", a van's trip "Van 12 · School field
    trip"; words.title); time off only "Time off" (never its words), a closure "Closed"."""
    kind = str(ev.get("event_type") or "")
    if kind == "time off":
        return "Time off"
    if kind == rules.CLOSURE:
        return "Closed"
    return words.title(ev) or "Booking"


def person_label(name: str, names: dict) -> str:
    """"Rowan D." for someone on the staff list (`names`: staff id -> name, volunteers left out); "Someone" for
    anyone else, so a volunteer is never named."""
    name = str(name or "").strip()
    if name and name in set(names.values()):
        return people.short_name(name)
    return "Someone" if name else ""


def _staff_id(name: str, names: dict) -> str:
    return next((sid for sid, n in names.items() if n == name), "")


def _bar(lane: str, ev, clashing: bool) -> Bar:
    return Bar(lane, _ts(ev["start"]), _ts(ev["end"]), bar_words(ev), str(ev.get("event_id") or ""), clashing,
               bool(ev.get("all_day")))


def _window(bars: list[Bar]) -> tuple[datetime | None, datetime | None]:
    timed = [b for b in bars if not b.all_day] or bars
    if not timed:
        return None, None
    return min(b.start for b in timed), max(b.end for b in timed)


def _number(pattern: str, text: str) -> int | None:
    found = re.search(pattern, str(text or ""))
    return int(found.group(1)) if found else None


def _block(label: str) -> dict | None:
    for blocks in (C.REC_BLOCKS, *getattr(C, "BLOCK_SETS", {}).values()):
        for b in blocks:
            if b.get("label") == label:
                return b
    return None


def _program_label(ev) -> str:
    return readiness.programs_said(ev.get("program_code")) or str(ev.get("program_code") or "") or bar_words(ev)


def _week_bars(sid: str, monday: date, events_by_id: dict, clashing: bool) -> list[Bar]:
    out = []
    end = monday + timedelta(days=7)
    for ev in events_by_id.values():
        if sid not in set(ev.get("staff") or ()) or ev.get("all_day") or ev.get("status") == "cancelled":
            continue
        if ev.get("event_type") in ("time off", rules.CLOSURE, "banner"):
            continue
        d = pd.Timestamp(ev["start"]).date()
        if monday <= d < end:
            out.append(_bar(d.isoformat(), ev, clashing))
    return sorted(out, key=lambda b: (b.start, b.words))


def clash_of(hit, events_by_id: dict, names: dict, resources=None) -> Clash:
    """The clash a hit is about, as lanes and bars. `events_by_id`: event_id -> the event as a dict (ui.Context.by_id);
    `names`: staff id -> name of the people who may be named (volunteers left out); `resources`: the resources frame
    (resource_id, name) for a place's name, when there is one."""
    rid, subject = str(hit.get("rule_id") or ""), str(hit.get("subject") or "")
    evs = sorted(_events(hit, events_by_id), key=lambda e: (pd.Timestamp(e["start"]), str(e.get("event_id"))))
    keep = _events(hit, events_by_id)  # the hit's own order (block_capacity: keep order)
    message = str(hit.get("message") or "")
    out = Clash((None, None))
    if rid in rules.WEEKLY_RULES:
        d = hit.get("date")
        if d is None:
            return out
        monday = rules.week_start(pd.Timestamp(d).date())
        sid = _staff_id(subject, names)
        lab = person_label(subject, names)
        out.weekly = True
        for i in range(7):
            day = monday + timedelta(days=i)
            out.lanes.append(Lane(day.isoformat(), f"{day:%a %b} {day.day}", "day"))
        out.bars = _week_bars(sid, monday, events_by_id, clashing=rid != "specialist_hours") if sid else []
        if rid == "weekly_hours":
            n = _number(r"limit (\d+(?:\.\d+)?)", message)
            out.limit = f"{lab}: at most {n} hours a week" if n is not None else f"{lab}: over the weekly hours"
        elif rid == "days_off":
            out.limit = f"{lab}: at least {rules.min_days_off()} days off a week"
        else:
            lo, hi = rules.specialist_range()
            out.limit = f"{lab}: {lo}–{hi} hours a week"
        out.window = _window(out.bars)
        return out
    if rid == "block_capacity":
        cap = _number(r"limit is (\d+)", message)
        cap = cap if cap is not None else (rules.max_programs_per_block(pd.Timestamp(hit["date"]).date())
                                           if hit.get("date") is not None else len(keep))
        moving = {str(e.get("event_id")) for e in keep[cap:]}
        for ev in keep:
            lab = _program_label(ev)
            key = f"p:{lab}"
            if key not in {ln.key for ln in out.lanes}:
                out.lanes.append(Lane(key, lab, "block"))
            out.bars.append(_bar(key, ev, str(ev.get("event_id")) in moving))
        out.limit = f"At most {cap} program{'' if cap == 1 else 's'} in this block"
        b = _block(subject)
        day = pd.Timestamp(keep[0]["start"]).date() if keep else None
        if b is not None and day is not None:
            out.window = (datetime.combine(day, b["start"]), datetime.combine(day, b["end"]))
        else:
            out.window = _window(out.bars)
        return out
    if rid in ("vehicle_double_booked", "room_double_booked", "room_closed", "equipment_pool", "bike_sharing"):
        kind = "vehicle" if rid == "vehicle_double_booked" else "room"
        label = _place_name(subject, resources) or subject or "The place"
        if kind == "vehicle" and label == subject:
            label = words.vehicle(subject, resources) or label  # "Bus 05", never "B05"
        out.lanes.append(Lane("place", label, kind))
        out.bars = [_bar("place", ev, True) for ev in evs]
        if rid == "equipment_pool":
            n = _number(r"there (?:are|is) (\d+)", message)
            out.limit = f"{n} on hand" if n is not None else ""
        out.window = _window(out.bars)
        return out
    if rid in ("horse_double_booked", "horse_unavailable", "horse_work_limit", "arena_horse_limit"):
        out.lanes.append(Lane("horse", subject or "The horse", "horse"))
        out.bars = [_bar("horse", ev, True) for ev in evs]
        if rid == "arena_horse_limit":
            n = _number(r"holds (\d+)", message)
            out.limit = f"At most {n} horses at once" if n is not None else ""
        elif rid == "horse_work_limit":
            n = _number(r"(?:limit|at most)\D{0,12}(\d+)", message)
            out.limit = f"At most {n} lessons a day" if n is not None else ""
        out.window = _window(out.bars)
        return out
    if rid in _PEOPLE or rid in ("on_time_off", "outside_availability", "two_departments"):
        label = person_label(subject, names) or "Someone"
        out.lanes.append(Lane("person", label, "person"))
        out.bars = [_bar("person", ev, True) for ev in evs]
        out.window = _window(out.bars)
        return out
    # Anything else: one lane per booking, the rule's subject in words where it names a place or a program.
    for ev in evs:
        key = f"b:{ev.get('event_id')}"
        out.lanes.append(Lane(key, _program_label(ev), "booking"))
        out.bars.append(_bar(key, ev, True))
    out.window = _window(out.bars)
    return out


def _place_name(subject: str, resources) -> str:
    if resources is None or getattr(resources, "empty", True) or not subject:
        return subject
    if "resource_id" in resources.columns and "name" in resources.columns:
        hit = resources[resources["resource_id"] == subject]
        if not hit.empty and str(hit.iloc[0]["name"]).strip():
            return str(hit.iloc[0]["name"])
    return subject


def compact_range(start, end) -> str:
    """"12:45–2:00 PM", "11:00 AM–1:30 PM": one AM or PM when both ends share it."""
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    if (a.hour < 12) == (b.hour < 12):
        return f"{a.hour % 12 or 12}:{a.minute:02d}–{rules.fmt_time(b)}"
    return rules.fmt_range(a, b)


def bar_time(b: Bar) -> str:
    return "All day" if b.all_day else compact_range(b.start, b.end)


def short_list(clash: Clash) -> list[str]:
    """The clash in lines, for a phone: "Rowan D.: Archery 12:45–2:00 PM and Cycling 12:45–2:15 PM", a lane each
    (a week's days with nothing on them left out), then the limit."""
    out = []
    for lane in clash.lanes:
        bars = [b for b in clash.bars if b.lane == lane.key]
        if not bars:
            continue
        out.append(f"{lane.label}: " + " and ".join(f"{b.words} {bar_time(b)}" for b in bars))
    if clash.limit:
        out.append(clash.limit)
    return out


def alt_words(clash: Clash, what: str = "") -> str:
    """One line naming the clash for a screen reader."""
    body = "; ".join(short_list(clash))
    return f"{what}: {body}" if what and body else (what or body)


# ---------------------------------------------------------------------------
# Words for a conflict's row and heading
# ---------------------------------------------------------------------------
# The rules whose subject is a person (rules.headline's "who"): said by first name and initial, a volunteer "Someone".
_PERSON_SUBJECT = _PEOPLE | {"on_time_off", "outside_availability", "two_departments"} | set(rules.WEEKLY_RULES)


def _by_id(events) -> dict:
    if isinstance(events, dict):
        return events
    if events is None or getattr(events, "empty", True):
        return {}
    return {e["event_id"]: e for e in events.to_dict("records")}


def _hit_ids(hit) -> list:
    ids = hit.get("event_ids")
    return [] if ids is None or isinstance(ids, (str, float)) else list(ids)


def staff_names(staff) -> dict:
    """Staff id -> name of the people a clash may name: volunteers are left out, so they're never named (a
    headline says "Someone" for one). The `names` every headline on a page passes (Conflicts, Details, the hover
    text, Fix first, My schedule)."""
    if staff is None or getattr(staff, "empty", True):
        return {}
    keep = staff[staff["role"] != "volunteer"] if "role" in staff.columns else staff
    return dict(zip(keep["staff_id"].astype(str), keep["name"].astype(str)))


def subject_words(rid: str, subject: str, names: dict | None, resources=None) -> str:
    """The hit's subject as a headline says it: a person by first name and initial ("Pat E.", a volunteer "Someone"
    when `names` is given: person_label), a vehicle by its name ("Bus 05": words.vehicle); anything else as it is."""
    if not subject:
        return subject
    if rid in _PERSON_SUBJECT:
        return person_label(subject, names) if names is not None else people.short_name(subject)
    if rid == "vehicle_double_booked":
        return words.vehicle(subject, resources) or subject
    return subject


def named_titles(hit, events, resources=None) -> list[tuple[str, str]]:
    """(raw title, title in words) for each booking of the hit whose words differ ("AR - Morning Group", "Archery ·
    Morning Group"), the longest raw title first, so a sentence never has half a title replaced."""
    by_id = _by_id(events)
    pairs = []
    for i in dict.fromkeys(_hit_ids(hit)):
        e = by_id.get(i)
        if e is None or str(e.get("event_type") or "") == "time off":
            continue
        raw, named = str(e.get("title") or ""), bar_words(e) if e.get("event_type") == rules.CLOSURE else words.title(
            e, resources)
        if raw and named and raw != named:
            pairs.append((raw, named))
    return sorted(pairs, key=lambda p: -len(p[0]))


def name_in(text: str, pairs: list[tuple[str, str]]) -> str:
    """`text` with each booking's raw title said in words (named_titles)."""
    out = str(text or "")
    for raw, named in pairs:
        out = out.replace(raw, named)
    return out


def headline(hit, events=None, *, names: dict | None = None, resources=None) -> str:
    """The one thing to do, every booking named as Home names it (words.title: "Find cover for “Archery · Morning
    Group”: Pat E. has time off then", "Move one of Bus 05's two bookings at 1:30 PM to another vehicle"):
    rules.headline handed the hit's bookings with their titles in words, a person by first name and initial (a
    volunteer "Someone" when `names`, staff id -> name with volunteers left out, is given) and a vehicle by its name;
    and a block over
    its limit, whose booking to move is the last in keep order (rules.check_block_capacity lists them so): never
    "lowest-priority". rules.py's own words stay as they are (the rule digest and review fingerprints read them), and
    the hit itself is never changed."""
    rid = str(hit.get("rule_id") or "")
    by_id = _by_id(events)
    ids = _hit_ids(hit)
    if rid == "block_capacity":
        last = next((by_id[i] for i in reversed(ids) if i in by_id), None)
        title = words.title(last, resources) if last is not None else "the last booking"
        return f"Move “{title}” to another time: it comes last in booking order."
    named = {}
    for i in ids:
        e = by_id.get(i)
        if e is not None:
            e = dict(e)
            if e.get("event_type") not in ("time off", rules.CLOSURE):
                e["title"] = words.title(e, resources) or e.get("title")
            named[i] = e
    said = dict(hit)
    said["subject"] = subject_words(rid, str(hit.get("subject") or ""), names, resources)
    return name_in(rules.headline(said, named if named else events), named_titles(hit, by_id, resources))


def when_words(hit, events_by_id: dict) -> str:
    """When a conflict starts: "Wed 12:45 PM" (the later of the clashing starts, as the headline says it), "Wed
    Dec 9" for a day, "Week of Mon Dec 7" for a rule about a week."""
    d = hit.get("date")
    day = pd.Timestamp(d).date() if d is not None else None
    if str(hit.get("rule_id") or "") in rules.WEEKLY_RULES and day is not None:
        return f"Week of {day:%a %b} {day.day}"
    work = [e for e in _events(hit, events_by_id) if e.get("event_type") not in ("time off", rules.CLOSURE)]
    timed = [e for e in work if not e.get("all_day")]
    if timed:
        at = max(pd.Timestamp(e["start"]) for e in timed)
        return f"{at:%a} {rules.fmt_time(at)}"
    return f"{day:%a %b} {day.day}" if day is not None else ""


def _lessons(evs: list[dict]) -> bool:
    return bool(evs) and all(e.get("event_type") in C.PROGRAM_EVENT_TYPES for e in evs)


def what_words(hit, events_by_id: dict, names: dict, resources=None) -> str:
    """A conflict in a few words, for its row: "Rowan D. on two lessons", "Bus 05 double-booked" (a vehicle by its
    name, words.vehicle), "3 programs in one block", "Tatum S. over weekly hours"."""
    rid, subject = str(hit.get("rule_id") or ""), str(hit.get("subject") or "")
    if rid == "vehicle_double_booked" and subject:
        subject = words.vehicle(subject, resources) or subject
    evs = [e for e in _events(hit, events_by_id) if e.get("event_type") not in ("time off", rules.CLOSURE)]
    who = person_label(subject, names) or "Someone"
    if rid in _PEOPLE:
        return f"{who} on two {'lessons' if _lessons(evs) else 'bookings'}"
    said = {
        "on_time_off": f"{who} on time off", "outside_availability": f"{who} outside their hours",
        "weekly_hours": f"{who} over weekly hours", "days_off": f"{who} short of days off",
        "specialist_hours": f"{who}'s hours this week", "two_departments": f"{who} in two departments",
        "vehicle_double_booked": f"{subject} double-booked", "room_double_booked": f"{subject} double-booked",
        "room_closed": f"Booked in {subject} while it's closed", "horse_double_booked": f"{subject} double-booked",
        "horse_unavailable": f"{subject} not available", "horse_work_limit": f"{subject} over its work limit",
        "arena_horse_limit": f"{subject} over its horse limit",
        "block_capacity": f"{len(_events(hit, events_by_id))} programs in one block",
        "equipment_pool": f"Not enough {subject.lower()}" if subject else "Not enough equipment",
        "volunteer_unfilled": "Volunteers still needed",
    }
    if rid in said and (subject or rid in ("block_capacity", "volunteer_unfilled", "equipment_pool")):
        return said[rid]
    return rules.rule_name(rid) if rid else str(hit.get("rule") or "")
