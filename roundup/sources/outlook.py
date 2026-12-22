"""Outlook shared calendars -> unified events.

Reads data/raw/outlook_events.csv (written by /refresh-data) or the sample
copy. The live version would call Microsoft Graph instead (see
load_live_graph below); nothing else in the app would change.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from .. import config as C
from .common import (clean_location, clean_notes, clean_person_name, clean_subject, combine,
                     is_org_address, json_list, map_location, parse_time_range, parse_wallclock,
                     program_codes_from_names, room_location, staff_id_for)

SNAPSHOT_FILE = "outlook_events.csv"
SNAPSHOT_COLUMNS = ["calendar", "event_id", "subject", "start", "end", "all_day", "location",
                    "attendees", "categories", "show_as", "cancelled", "notes"]

_VEHICLE_RE = re.compile(C.VEHICLE_PATTERN, re.I)
_VEHICLE_IN_TEXT_RE = re.compile(r"\b(TR|B|V)\s?-?(\d{1,3})\b")  # not C: "C1" is too ambiguous in free text
_CANCEL_RE = re.compile(r"^\s*cancell?ed\b[^-–]*[-–]?\s*", re.I)
_HOLD_RE = re.compile(r"^\s*hold\s*[-–:]\s*", re.I)
_REQUEST_RE = re.compile(r"^\s*request(?:ed)?\b\s*[-–:]?\s*", re.I)
_GF_RE = re.compile(r"^\s*GF\s*[-–:]\s*", re.I)
_MOD_RE = re.compile(r"^\s*MOD\s*:\s*", re.I)
_TIME_OFF_RE = re.compile(r"\b(PTO|OOO|out of office|vacation|time off|day off|request off|off|weekend|sick|leave)\b", re.I)
_WFH_RE = re.compile(r"\b(WFH|work(?:ing)? from home|remote)\b", re.I)
_PREP_RE = re.compile(r"\bprep\b", re.I)
_PAREN_RE = re.compile(r"\([^)]*\)")
_SWITCH_NOTE_RE = re.compile(r"\((?:switched|changed)[^)]*\)", re.I)
_GROUPISH_RE = re.compile(
    r"school|district|group|session|center|club|team|program|academy|recovery|transition|health|"
    r"\bva\b|slva|military|camp|family|families|adult|youth|kids|elementary|high|university|college|"
    r"hospital|therapy|foundation|association|church|scouts?|troop|rehab|partners|clinic|outpatient|"
    r"veterans?|retreat|week|league|tour|crew|warriors|wounded|ministr|shelter|residential|society|services",
    re.I,
)
_SHARED_MAILBOXES = C.SHARED_MAILBOXES

# Rooms and shared areas as a subject names them (lower case) -> their one name. A lodge room is matched first, so
# "Lodge Room 104" is that room and never the Lodge; the longest name next, so "The Hub Conference Room" is never
# The Hub. Offsite places aren't rooms anyone closes.
_PLACE_NAMES = {r.lower(): r for rs in C.LOCATIONS.values() for r in rs if r not in C.OFFSITE_LOCATIONS}
_PLACE_NAMES.update({r.lower(): r for r in C.ROOM_MAILBOXES.values()})
_PLACE_NAMES.update({**C.ROOM_ALIASES, "the hub conference room": "Hub Conference Room"})
_LODGE_ROOM = r"(?:lodge\s+)?room\s+(\d{3}[a-z]?)"
_PLACES_RE = re.compile(r"(?<![\w-])(?:" + "|".join([_LODGE_ROOM] + [
    r"\s+".join(map(re.escape, k.split())) for k in sorted(_PLACE_NAMES, key=len, reverse=True)]) + r")(?![\w-])",
    re.I)
# A closure: "CLOSED - MPR2: floor refinishing", "Closure: Board Room", "CLOSED" (the whole center), "MPR2 closed",
# "Board Room is closed", "Rooms closed". Never "Closed captioning training": "closed" opens the subject before a
# dash or colon (or in capitals), or comes right after a place or the word "room".
_CLOSED_HEAD_RE = re.compile(r"^\s*(?:(?i:closed|closure)\s*[-–:]|(?:CLOSED|CLOSURE)\b)")
_PLACE_CLOSED_RE = re.compile(r"(?:" + _PLACES_RE.pattern + r"|\brooms?)\s+(?:(?:is|are)\s+)?closed\b", re.I)


def places_in_text(text: str) -> list[str]:
    """The rooms and shared areas a subject names, each by its one name: "Multi-Purpose Room 2" and "MPR 2" are
    "MPR2", "Room 104" is "Lodge Room 104"."""
    found: list[str] = []
    for m in _PLACES_RE.finditer(text or ""):
        name = (f"Lodge Room {m.group(1).upper()}" if m.group(1)
                else _PLACE_NAMES[" ".join(m.group(0).lower().split())])
        if name not in found:
            found.append(name)
    return found


def is_closure(title: str) -> bool:
    """Does the subject (CANCELLED, HOLD and REQUEST already taken off) say a place, or the center, is closed?"""
    return bool(_CLOSED_HEAD_RE.match(title or "") or _PLACE_CLOSED_RE.search(title or ""))


def ews_id(event_id: str) -> str:
    """The connector hands back the URL-safe form of an Exchange id ("/" written as "-", "+" as "_").
    Outlook on the web only finds the item by its original form."""
    return (event_id or "").replace("-", "/").replace("_", "+")


def web_link_for(event_id: str) -> str:
    """Outlook on the web link, rebuilt from the event id (same shape the connector returns)."""
    if not event_id:
        return ""
    return f"https://outlook.office365.com/owa/?itemid={quote(ews_id(event_id), safe='')}&exvsurl=1&path=/calendar/item"


def _local(address: str) -> str:
    return (address or "").split("@")[0].strip().lower()


def classify_attendees(attendees: list) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """Split attendees into people, rooms and vehicles."""
    people, rooms, vehicles = [], [], []
    for item in attendees:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        name, address = clean_person_name(str(item[0])), str(item[1])
        if not is_org_address(address):
            continue  # partner or guest: not staff, and not kept
        local = _local(address)
        if local in C.ROOM_MAILBOXES:
            rooms.append(C.ROOM_MAILBOXES[local])
        elif _VEHICLE_RE.match(local):
            vehicles.append(local.upper())
        elif local in C.CALENDAR_MAILBOXES or local in _SHARED_MAILBOXES or "room" in local:
            continue
        else:
            people.append((name or local, address.lower()))
    return people, rooms, vehicles


def rooms_from_location(location: str) -> list[str]:
    rooms = []
    known = {r.lower(): r for rs in C.LOCATIONS.values() for r in rs}
    known.update({"the hub conference room": "Hub Conference Room", "board room": "Board Room"})
    for token in re.split(r"[;,]", location or ""):
        t = token.strip()
        if not t:
            continue
        rooms.append(known.get(t.lower(), t))
    return rooms


def vehicles_from_text(text: str) -> list[str]:
    return [f"{kind.upper()}{int(num):02d}" for kind, num in _VEHICLE_IN_TEXT_RE.findall(text or "")]


def _head_codes(subject: str) -> tuple[list[str], str]:
    """'AR/IC - Example Elementary' -> (['AR', 'IC'], 'Example Elementary')."""
    parts = re.split(r"\s+[-–]\s+|\s*[-–]\s+|\s+[-–]\s*", subject, maxsplit=1)
    head = _PAREN_RE.sub(" ", parts[0])  # drop "(switched from CY …)" style notes
    rest = parts[1] if len(parts) > 1 else ""
    codes = []
    for token in re.split(r"[/&,+]|\s+", head):
        t = token.strip()
        # Codes are written in capitals ("AR/IC"); "Ski" in a sentence isn't the SKI code.
        if t.isupper() and t in C.PROGRAMS and t not in codes:
            codes.append(t)
    if not codes:
        return [], subject
    return codes, rest.strip()


def _looks_like_person(text: str) -> bool:
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    if not 1 <= len(words) <= 3 or _GROUPISH_RE.search(text):
        return False
    return all(re.match(r"^[A-Z][a-zA-Z'.-]*$", w) for w in words)


def _named_in(name: str, title: str) -> bool:
    """Does the subject name this person (first name or full name)?"""
    words = [w for w in re.split(r"\s+", (name or "").strip()) if len(w) > 1]
    low = title.lower()
    return bool(words) and any(re.search(rf"\b{re.escape(w.lower())}\b", low) for w in words[:1] + [" ".join(words)])


def _initials(text: str) -> str:
    return "".join(w[0].upper() + "." for w in text.split() if w)


def _status(subject: str, categories: list[str], cancelled: bool) -> tuple[str, str]:
    cats = [c.lower() for c in categories]
    title = subject
    status = "confirmed"
    if _CANCEL_RE.match(title):
        title, status = _CANCEL_RE.sub("", title, count=1), "cancelled"
    if cancelled or "cancelled" in cats or "canceled" in cats:
        status = "cancelled"
    if _HOLD_RE.match(title):
        title = _HOLD_RE.sub("", title, count=1)
        status = "hold" if status != "cancelled" else status
    elif _REQUEST_RE.match(title):
        title = _REQUEST_RE.sub("", title, count=1)
        status = "request" if status != "cancelled" else status
    return status, title.strip(" -–")


def _department(cal: str, codes: list[str], categories: list[str], title: str = "") -> str:
    if cal in ("customschedule",) and codes:
        return "Groups & Military"
    if cal == "camps":
        return "Camps/Community/Education"
    if codes:
        return C.PROGRAM_DEPARTMENTS.get(codes[0], C.UNASSIGNED)
    low = title.lower()
    for keyword, dept in C.SUBJECT_DEPARTMENT_KEYWORDS.items():
        if re.search(rf"\b{re.escape(keyword)}\b", low):
            return dept
    for cat in categories:
        dept = C.CATEGORY_DEPARTMENTS.get(cat.lower())
        if dept:
            return dept
    return C.CALENDAR_DEPARTMENTS.get(cal, C.UNASSIGNED)


def _program_window(start, end, codes, notes):
    """Return (program start, program end, buffer before, buffer after, confidence).

    Calendar events often include staff buffer time, so the program itself is
    read from "Lesson Time" in the notes or inferred from the time blocks.
    """
    rng = parse_time_range(notes)
    if rng:
        p_start, p_end = combine(start, rng[0]), combine(start, rng[1])
        if start <= p_start < p_end <= end:
            return p_start, p_end, int((p_start - start).total_seconds() // 60), \
                int((end - p_end).total_seconds() // 60), "high"
    prog = C.PROGRAMS.get(codes[0]) if codes else None
    if prog:
        blocks = C.BLOCK_SETS[prog["blocks"]]
        starts = {b["start"] for b in blocks}
        ends = {b["end"] for b in blocks}
        inner_s = start + pd.Timedelta(minutes=prog["before"])
        inner_e = end - pd.Timedelta(minutes=prog["after"])
        if inner_s.time() in starts and inner_e.time() in ends and inner_s < inner_e:
            return inner_s, inner_e, prog["before"], prog["after"], "high"
        if start.time() in starts and end.time() in ends:
            return start, end, 0, 0, "high"
    return start, end, 0, 0, "medium"


def parse_row(row: dict, mask_participants: bool = True) -> dict:
    """One snapshot row -> one unified event dict."""
    cal = str(row.get("calendar", "")).strip()
    categories = [str(c) for c in json_list(row.get("categories"))]
    cats = [c.lower() for c in categories]
    attendees = json_list(row.get("attendees"))
    all_day = str(row.get("all_day", "")).lower() in ("true", "1")
    cancelled = str(row.get("cancelled", "")).lower() in ("true", "1")
    start, end = parse_wallclock(row.get("start")), parse_wallclock(row.get("end"))
    subject = clean_subject(str(row.get("subject", "")))
    notes = clean_notes(str(row.get("notes", "") or ""))
    location_raw = clean_location(str(row.get("location", "") or ""))

    status, title = _status(subject, categories, cancelled)
    people, rooms, vehicles = classify_attendees(attendees)
    rooms = list(dict.fromkeys(rooms + rooms_from_location(location_raw)))
    vehicles = list(dict.fromkeys(vehicles + vehicles_from_text(title)))
    codes, rest = _head_codes(title)
    confidence = "high"

    event_type = None
    group_name = ""
    if _MOD_RE.match(title) or "mod" in cats:
        event_type = "MOD"
        title = "MOD: " + _MOD_RE.sub("", title).strip()
    elif _GF_RE.match(title):
        event_type = "GF shift"
        group_name = _GF_RE.sub("", title).strip()
    elif cal == "vehicleschedule" or (vehicles and not codes and not people):
        event_type = "vehicle"
        confidence = "high" if vehicles else "medium"
    elif is_closure(title):
        # The places it names are closed then; one naming none closes the center. Nobody's work, no program.
        event_type = "closure"
        rooms = list(dict.fromkeys(rooms + places_in_text(title)))
        codes, people = [], []
    elif _TIME_OFF_RE.search(title) and not codes:
        event_type = "time off"
    elif _WFH_RE.search(title) and not codes:
        event_type = "staff shift"
        confidence = "medium"
    elif _PREP_RE.search(title):
        event_type = "meeting"
        confidence = "medium"
        codes = []
    elif (all_day and not codes and cal in C.BANNER_CALENDARS and start is not None and end is not None
          and (end - start).days >= C.BANNER_MIN_DAYS):
        # A camp week or intern week spanning the days under it: a container, not an event.
        event_type = "banner"
    elif all_day and "sessions" in cats:
        event_type = "session"
        confidence = "medium"
    elif all_day and not codes and (
            (cal == "customschedule" and end is not None and start is not None and (end - start).days >= 2)
            or any("group" in c for c in cats)):
        event_type = "overnight group"
        group_name = title
        confidence = "medium"
    elif codes:
        remainder = _SWITCH_NOTE_RE.sub("", rest).strip(" -–")
        if "session" in title.lower() or "sessions" in cats:
            event_type = "session"
            group_name = remainder
        elif _looks_like_person(remainder):
            event_type = "individual lesson"
            confidence = "medium"
            if mask_participants and remainder:
                title = title.replace(remainder, _initials(remainder))
                remainder = ""
        elif cal == "customschedule":
            event_type = "overnight group"
            group_name = remainder
        elif cal == "camps":
            event_type = "camp"
            group_name = remainder
        else:
            event_type = "day group"
            group_name = remainder
    elif "training" in cats or "training" in title.lower():
        event_type = "training"
    elif "meeting" in title.lower() or "team info" in cats:
        event_type = "meeting"
    elif cal == "coachinterns" and len(people) > C.COACH_SHIFT_MAX_PEOPLE and not all_day:
        event_type = "meeting"
        confidence = "medium"
    elif (cal == "customschedule" or cal in C.INTERN_CALENDARS) and len(people) >= 1 and not all_day:
        event_type = "staff shift"
        confidence = "medium"
    elif cal == "camps" and not all_day:
        event_type = "camp"
        group_name = title
        confidence = "medium"
    elif rooms and not people:
        event_type = "room booking"
    elif "non-programming" in cats:
        event_type = "meeting"
        confidence = "medium"
    else:
        event_type = "meeting"
        confidence = "unparsed"

    if not codes:
        codes = program_codes_from_names(*categories) if event_type in C.PROGRAM_EVENT_TYPES else []

    b_before = b_after = 0
    if start is not None and end is not None and codes and not all_day and event_type in C.PROGRAM_EVENT_TYPES:
        start, end, b_before, b_after, conf = _program_window(start, end, codes, notes)
        if conf != "high" and confidence == "high":
            confidence = conf

    department = _department(cal, codes, categories, title)
    if department == C.UNASSIGNED and confidence == "high":
        confidence = "medium"

    location = map_location(location_raw) or next((room_location(r) for r in rooms if room_location(r)), "")
    if not location and codes:
        location = C.PROGRAMS[codes[0]]["location"]

    if event_type == "time off":
        # Time off belongs to the person named in the subject ("Rowan OFF"), not to
        # whoever else was invited. Nobody named -> nobody's time is blocked.
        people = [(n, a) for n, a in people if _named_in(n, title)]
        # The reason never shows (sick, appointments, plans): only who is off.
        title = time_off_title(title)
    staff = [staff_id_for(name, addr) for name, addr in people]
    if "not staffed" in cats:
        notes = ("NOT STAFFED | " + notes).strip(" |")

    eid = str(row.get("event_id", ""))
    return {
        "event_id": f"outlook:{cal}:{hashlib.sha1(eid.encode()).hexdigest()[:16]}",
        "source": "outlook",
        "source_id": eid,
        "web_link": web_link_for(eid),
        "title": title or "(no subject)",
        "department": department,
        "event_type": event_type,
        "program": ", ".join(C.PROGRAMS[c]["name"] for c in codes),
        "program_code": "/".join(codes),
        "start": start,
        "end": end,
        "all_day": all_day,
        "buffer_before_min": b_before,
        "buffer_after_min": b_after,
        "location": location,
        "rooms": rooms,
        "vehicles": vehicles,
        "equipment": [C.PROGRAMS[c]["equipment"] for c in codes if C.PROGRAMS[c]["equipment"]],
        "staff": staff,
        "staff_names": [n for n, _ in people],
        "staff_emails": [a for _, a in people],
        "group_name": group_name,
        "capacity": None,
        "booked": None,
        "spots_remaining": None,
        "staff_expected": None,
        "staff_assigned": len(people),
        "status": status,
        "manager_approved": any("approved" in c for c in cats),
        "parse_confidence": confidence,
        "notes": notes,
        "calendar": C.OUTLOOK_CALENDARS.get(cal, cal),
        "tags": categories,
        "updated_at": None,
    }


def load(folder: Path, mask_participants: bool = True) -> pd.DataFrame:
    """Read the Outlook snapshot in `folder` and return unified event rows (not yet normalized)."""
    path = Path(folder) / SNAPSHOT_FILE
    if not path.exists():
        return pd.DataFrame()
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    rows = [parse_row(r, mask_participants) for r in raw.to_dict("records")]
    merged = merge_cross_calendar(rows)
    return mask_names(merged) if mask_participants else merged


_NAME = r"[A-Z][a-z]+"
_NAME_LIST = rf"{_NAME}(?:\s*(?:,|&|\band\b)\s*{_NAME})*"
_PEOPLE = rf"{_NAME}(?:\s+{_NAME})?(?:\s*(?:,|&|\band\b)\s*{_NAME}(?:\s+{_NAME})?)*"


def time_off_title(title: str) -> str:
    """'Rowan OFF - dentist' -> 'Rowan · Time off'. Whatever names the reason is dropped; when the words
    before the time-off word aren't just names, the title is plain 'Time off'."""
    m = _TIME_OFF_RE.search(title or "")
    head = (title[:m.start()] if m else "").strip(" -–—:·,|/")
    return f"{head} · Time off" if head and re.fullmatch(_PEOPLE, head) else "Time off"
_NAME_PATTERNS = (
    re.compile(rf"^(?P<head>.+?\s-\s*)(?P<names>{_NAME_LIST})\s*$"),               # Barn Chores - Ann & Bo
    re.compile(rf"^(?P<head>)(?!Time\s)(?P<names>{_NAME})(?=\s+(?:OFF|Off|off|on Campus|Out of Town)\b|\s+·\s+Time off$)"),  # Ann OFF
    re.compile(rf"^(?P<head>.+?\bwith\s+)(?P<names>{_NAME})\s*$"),                  # Pancakes with Ann
)


def mask_names_in_title(title: str, keep: set[str] = frozenset()) -> str:
    """First names in a COACH-style subject become initials, except those in `keep` (lowercase
    first names of NAC people on the event). Program subjects ("AR - ...", "PC ALL - ...") are left."""
    for pattern in _NAME_PATTERNS:
        m = pattern.search(title or "")
        if not m:
            continue
        head = m.group("head").strip(" -")
        if head and (_head_codes(head)[0] or head.lower().startswith("pc all")):
            return title
        names = re.sub(_NAME, lambda w: w.group(0) if w.group(0).lower() in keep else w.group(0)[0] + ".",
                       m.group("names"))
        start, end = m.span("names")
        return title[:start] + names + title[end:]
    return title


def mask_names(events: pd.DataFrame) -> pd.DataFrame:
    """Mask the supported volunteers' first names on calendars in config.MASK_NAME_CALENDARS.
    Runs after copies merge, so a masked title never stops two copies from merging."""
    if events.empty:
        return events
    labels = {C.OUTLOOK_CALENDARS[k] for k in C.MASK_NAME_CALENDARS if k in C.OUTLOOK_CALENDARS}
    out = events.copy()
    for i, ev in out.iterrows():
        if not labels & {p.strip() for p in str(ev["calendar"]).split(" + ")}:
            continue
        keep = {str(n).split()[0].lower() for n in ev["staff_names"] if str(n).strip()}
        out.at[i, "title"] = mask_names_in_title(ev["title"], keep)
        if ev["group_name"] and ev["group_name"] == ev["title"]:
            out.at[i, "group_name"] = out.at[i, "title"]
    return out


_CAL_ORDER = list(C.OUTLOOK_CALENDARS.values())


def merge_cross_calendar(rows: list[dict]) -> pd.DataFrame:
    """One meeting invited to several shared calendars shows up once per calendar.

    Copies with the same subject, start and end are merged into one event
    (rooms, vehicles and staff combined), so they don't look like conflicts.
    """
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        key = (re.sub(r"\W+", " ", r["title"].lower()).strip(), r["start"], r["end"])
        groups.setdefault(key, []).append(r)
    merged = []
    for copies in groups.values():
        copies.sort(key=lambda r: _CAL_ORDER.index(r["calendar"]) if r["calendar"] in _CAL_ORDER else 99)
        base = dict(copies[0])
        if len(copies) > 1:
            for other in copies[1:]:
                for col in ("rooms", "vehicles", "equipment", "staff", "staff_names", "staff_emails", "tags"):
                    base[col] = list(dict.fromkeys(base[col] + [v for v in other[col] if v not in base[col]]))
                if other["status"] == "cancelled":
                    base["status"] = "cancelled"
            base["calendar"] = " + ".join(dict.fromkeys(r["calendar"] for r in copies))
            base["staff_assigned"] = len(base["staff"])
        merged.append(base)
    return pd.DataFrame(merged)


def load_live_graph(start, end):  # pragma: no cover - placeholder for the Azure version
    """Future: read the same calendars live through Microsoft Graph.

    Use the app registration's delegated or application permission
    Calendars.Read on each shared mailbox in config.OUTLOOK_CALENDARS, call
    /users/{mailbox}/calendarView?startDateTime=…&endDateTime=… with
    Prefer: outlook.timezone="Mountain Standard Time", page with @odata.nextLink,
    and pass each event through parse_row() after the same cleaning that
    roundup.refresh applies. Sign-in would use Entra ID.
    """
    raise NotImplementedError("Live Microsoft Graph access isn't built yet; use /refresh-data snapshots.")
