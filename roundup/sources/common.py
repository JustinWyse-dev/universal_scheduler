"""Text cleaning and small parsers shared by every source.

The cleaning here is the second line of data minimization: /refresh-data
already drops sensitive lines while pulling, and these functions run again
when the snapshot is built and when it is loaded.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, time

import pandas as pd

from .. import config as C

PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")
EMAIL_RE = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.I)
MEETING_RE = re.compile(
    r"\b(?:meeting\s*id|passcode|password|pin|conference\s*id)\b\s*[:#]?\s*"
    r"(?:(?!passcode|password|pin\b|conference\s*id|meeting\s*id)[\w-]+\s?){1,6}", re.I)
BRACKET_NAMES_RE = re.compile(r"\s*\[[^\]]*\]")
TEAMS_RE = re.compile(r"microsoft teams|zoom|google meet|webex", re.I)

# Only these note lines survive (see /refresh-data).
NOTE_KEYS = ("lesson time", "program time", "staff", "interns/volunteer", "scheduled by", "date scheduled")


def strip_contact(text: str) -> str:
    """Remove phone numbers, email addresses, URLs and meeting IDs/passcodes."""
    if not text:
        return ""
    text = URL_RE.sub("", text)
    text = EMAIL_RE.sub("", text)
    text = MEETING_RE.sub("", text)
    text = PHONE_RE.sub("", text)
    return re.sub(r"\s{2,}", " ", text).strip(" -:|")


def clean_subject(text: str) -> str:
    """Subject cleanup: contact details and bracketed participant name lists go."""
    text = BRACKET_NAMES_RE.sub("", text or "")
    return strip_contact(text).replace("&amp;", "&").strip()


def clean_notes(text: str, max_len: int = 200) -> str:
    """Keep only whitelisted note lines, then strip contact details."""
    if not text:
        return ""
    keep = []
    for part in re.split(r"\s*\|\s*|\r?\n", text):
        p = part.strip()
        if p.lower().startswith(NOTE_KEYS):
            p = strip_contact(p)
            if p and not p.endswith(":"):
                keep.append(p)
    return " | ".join(keep)[:max_len]


def clean_location(text: str) -> str:
    if not text or TEAMS_RE.search(text) or URL_RE.search(text):
        return ""
    return strip_contact(text)


def clean_person_name(text: str) -> str:
    return strip_contact(EMAIL_RE.sub("", text or "")).strip(" <>()")


def is_org_address(address: str) -> bool:
    """True for NAC mailboxes (staff, rooms, vehicles); False for partners and guests."""
    domain = (address or "").strip().lower().rpartition("@")[2]
    return domain in C.STAFF_DOMAINS


def staff_id_for(name: str, email: str = "") -> str:
    """Stable id from a display name, so one person with two mailboxes merges."""
    base = name.strip().lower() if name and name.strip() else email.split("@")[0].lower()
    base = re.sub(r"[^a-z0-9]+", "-", base.replace("'", ""))
    return base.strip("-")


def json_list(value) -> list:
    if isinstance(value, list):
        return value
    if value is None or (isinstance(value, float) and pd.isna(value)) or value == "":
        return []
    try:
        out = json.loads(value)
        return out if isinstance(out, list) else []
    except (TypeError, ValueError):
        return []


def parse_wallclock(value) -> pd.Timestamp | None:
    """'2026-12-07T10:15:00.0000000' -> Timestamp (naive, America/Denver wall clock)."""
    if value is None or value == "" or (isinstance(value, float) and pd.isna(value)):
        return None
    s = str(value).strip().rstrip("Z")
    s = re.sub(r"(\.\d{6})\d+$", r"\1", s)
    try:
        return pd.Timestamp(s)
    except ValueError:
        return None


_TIME_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m?\.?", re.I)


def parse_clock(text: str) -> time | None:
    """'10:30am' -> time(10, 30)."""
    m = _TIME_RE.search(text or "")
    if not m:
        return None
    hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3).lower()
    if hour == 12:
        hour = 0
    if ampm == "p":
        hour += 12
    return time(hour, minute)


def parse_time_range(text: str) -> tuple[time, time] | None:
    """'Lesson Time: 10:30am – 11:45am' -> (10:30, 11:45)."""
    m = re.search(r"(?:lesson|program)\s*time\s*:?\s*(.+?)(?:\||$)", text or "", re.I)
    if not m:
        return None
    parts = re.split(r"\s*(?:–|—|-|to|â€“)\s*", m.group(1).strip(), maxsplit=1)
    if len(parts) != 2:
        return None
    start, end = parse_clock(parts[0]), parse_clock(parts[1])
    if start is None or end is None:
        return None
    # "10:30 – 11:45am": borrow am/pm from the end time when the start lacks it.
    if not re.search(r"[ap]\.?m", parts[0], re.I) and start.hour < 12 <= end.hour and start.hour + 12 < 24 \
            and time(start.hour + 12, start.minute) < end:
        start = time(start.hour + 12, start.minute)
    return start, end


def map_location(text: str) -> str:
    """Raw location text -> NAC location (The Ranch, McGrath Mountain Center, Moab, Offsite)."""
    low = (text or "").lower()
    for key, loc in C.LOCATION_MAP.items():
        if key in low:
            return loc
    for loc, rooms in C.LOCATIONS.items():
        if any(r.lower() in low for r in rooms):
            return loc
    return ""


def room_name(room: str) -> str:
    """One name per room: "Multi-Purpose Room 2" and "MPR 2" become "MPR2" (config.ROOM_ALIASES)."""
    return C.ROOM_ALIASES.get(" ".join(str(room).lower().split()), str(room).strip())


def room_location(room: str) -> str:
    for loc, rooms in C.LOCATIONS.items():
        if room in rooms:
            return loc
    return ""


def program_codes_from_names(*texts: str) -> list[str]:
    """Program names (categories, Portal program/class, group product) -> codes."""
    found: list[str] = []
    for text in texts:
        low = (text or "").lower()
        for name in sorted(C.PROGRAM_NAME_CODES, key=len, reverse=True):
            if name in low:
                code = C.PROGRAM_NAME_CODES[name]
                if code not in found:
                    found.append(code)
                low = low.replace(name, " ")
    return found


def to_float(value) -> float | None:
    try:
        f = float(value)
        return None if pd.isna(f) else f
    except (TypeError, ValueError):
        return None


def combine(d, t: time) -> pd.Timestamp:
    return pd.Timestamp(datetime.combine(pd.Timestamp(d).date(), t))
