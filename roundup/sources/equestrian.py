"""Equestrian session sheet: the Excel workbook with one tab per week (Google Sheet, downloaded).

Each week tab repeats a block per day:

    Date | Time | Staff | Participant | Horse | Vol. Need | Vol. Time | Volunteers assigned | Notes
    Tuesday            MOD: <name>
    <the date>
    Schooling:  Open <name> ... Close <name>
    P    2:30-3:20  <instructor>  <rider>  <horse>  Leader  2:15-3:30  <volunteer>
                                                    SW      2:15-3:30
    G    5:00-6:20  <instructor>  <rider>  <horse>  ...   (one line per rider in a group lesson)
    GRP / G with an organization: a school or camp group, with "Rotation 1:" / "10:30-11:15" lines
    EAL  12:15-1:15 <instructor>  <organization or person>

Lesson types: P private lesson, G group lesson, GRP group, EAL equine-assisted learning. Times have no
AM/PM: 8-11 are morning, 12 is noon, 1-7 afternoon and evening. The MASTER tab is the template the weeks
are copied from and is skipped.

Data minimization happens here, at import. Kept: date, times, lesson type, instructor first names,
horses, organization names, volunteer roles and how many are filled, and the manager on duty. Never kept:
riders' names (initials only, config.MASK_PARTICIPANT_NAMES; groups are counted), volunteers' names and
numbers, both notes columns (support levels, medical and personal reasons), and anything in the staff
column that isn't a name.

`parse_workbook()` writes the cleaned snapshot rows; `load()` turns the snapshot CSV into events.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from .. import config as C
from .common import clean_subject, staff_id_for
from .outlook import _GROUPISH_RE

SNAPSHOT_COLUMNS = ["date", "start", "end", "kind", "title", "group_name", "instructors", "horses", "riders",
                    "volunteer_roles", "volunteers_filled", "volunteer_start", "volunteer_end", "status",
                    "sheet", "row"]
KINDS = {"P": "private", "G": "group lesson", "GRP": "group", "EAL": "eal"}
KIND_TITLES = {"private": "Private lesson", "group lesson": "Group lesson", "group": "Group", "eal": "EAL"}
SOURCE = "equestrian_schedule"
CALENDAR_LABEL = "Equestrian session sheet"
DEPARTMENT = "Equestrian"
LOCATION = "The Ranch"
ARENA = "Equestrian Center"
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_SPAN_RE = re.compile(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})")
_MOD_RE = re.compile(r"^\s*MOD\s*:\s*(.*)$", re.I | re.S)
_FIRST_NAME_RE = re.compile(r"^[A-Z][a-z]+(?:[-'][A-Za-z]+)?$")
_ACRONYM_RE = re.compile(r"\b[A-Z]{3,}\b")
_COUNTED_ROLE_RE = re.compile(r"(\d+)\s*(Leaders?|SW|Sidewalkers?|Spotters?)\b", re.I)
_HELD_RE = re.compile(r"^\s*(blocked|held|hold)\b", re.I)
NO_RIDER_NOTE = "No rider on the sheet yet, but volunteers are asked for"
ROLE_ORDER = ("Leader", "Sidewalker", "Spotter", "Leader shadow", "Sidewalker shadow", "EAL assist", "Volunteer")


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r"\s+", " ", str(value)).strip()


def clock(hour: int, minute: int) -> time:
    """The sheet's times have no AM/PM: 8-11 are morning, 12 is noon, 1-7 afternoon and evening."""
    if hour == 12 or 8 <= hour <= 11:
        return time(hour, minute)
    return time((hour % 12) + 12, minute)


def span(text) -> tuple[time, time] | None:
    """'2:30-3:20' -> (14:30, 15:20); '11:45-1:30' -> (11:45, 13:30)."""
    m = _SPAN_RE.search(str(text or ""))
    if not m:
        return None
    start, end = clock(int(m[1]), int(m[2])), clock(int(m[3]), int(m[4]))
    return (start, end) if end > start else None


def instructor_names(text) -> list[str]:
    """'Rowan/Sage' -> ['Rowan', 'Sage']. Anything that isn't a first name is dropped: a note after "*"
    or in brackets ('Sage *needs a spotter' -> ['Sage']) and a cell that is only a note."""
    names = []
    lines = [re.sub(r"\(.*?\)", " ", line.split("*", 1)[0]) for line in str(text or "").splitlines()]
    for part in re.split(r"\s*(?:/|,|&|\+|\band\b|\n)\s*", "\n".join(lines)):
        part = part.strip(" .:-?")
        if _FIRST_NAME_RE.match(part) and part.lower() not in ("open", "close", "tbd", "staff", "none") \
                and part not in names:
            names.append(part)
    return names


def _initials(name: str) -> str:
    name = re.sub(r"[\"'“”(].*?[\"'“”)]", " ", name)  # nicknames in quotes or brackets
    return "".join(w[0].upper() + "." for w in name.split() if w[:1].isalpha())


def looks_like_person(text: str) -> bool:
    """Two or three capitalized words and nothing that reads as an organization: a person."""
    if _GROUPISH_RE.search(text) or _ACRONYM_RE.search(text) or re.search(r"\d", text):
        return False
    words = re.sub(r"[\"“”][^\"“”]*[\"“”]", " ", text).split()
    return 1 < len(words) <= 3 and all(w[:1].isupper() and w.replace("-", "").replace("'", "").isalpha()
                                       for w in words)


def org_name(text: str) -> str:
    """'Sample Rehab Partners 6 participants/6 caregivers' -> 'Sample Rehab Partners' (counts and notes dropped)."""
    text = re.split(r"\s\d", " " + text, maxsplit=1)[0] if re.search(r"\s\d", " " + text) else text
    return clean_subject(re.sub(r"\s+", " ", text)).strip(" -–:,/") or ""


def roles_from(text) -> list[str]:
    """'Leader' -> ['Leader']; 'SW Shadow' -> ['Sidewalker shadow']; '3 Leaders, 3 SW' -> 6 roles; '0' -> []."""
    raw = _text(text)
    if not raw or raw in ("0", "0.0"):
        return []
    out = []
    for n, what in _COUNTED_ROLE_RE.findall(raw):
        out += [_role(what)] * int(n)
    if out:
        if re.search(r"eal\s*assist", raw, re.I):
            out.append("EAL assist")
        return out
    return [_role(raw)]


def _role(text: str) -> str:
    low = text.lower().strip(" :")
    if "shadow" in low:
        return "Sidewalker shadow" if low.startswith("sw") or "side" in low else "Leader shadow"
    if "eal" in low and "assist" in low:
        return "EAL assist"
    if low.startswith("leader") or low == "l":
        return "Leader"
    if low.startswith("sw") or "sidewalker" in low:
        return "Sidewalker"
    if "spotter" in low:
        return "Spotter"
    return "Volunteer"


def _filled(text, needed: int) -> int:
    """How many of a line's volunteer slots have someone in them (names are never kept)."""
    raw = _text(text)
    if not raw or needed <= 0:
        return 0
    return min(needed, len([p for p in re.split(r"\s*(?:,|;|/|&|\n)\s*", str(text)) if p.strip()]) or 1)


def _sheet_rows(ws, mask: bool, seen_dates: set) -> list[dict]:
    rows, day, cur, pending_mod = [], None, None, ""
    skip_day = False

    def close():
        nonlocal cur
        if cur is not None:
            rows.append(cur)
        cur = None

    for cells in ws.iter_rows(min_row=1, max_row=ws.max_row):
        v = {c.column_letter: c.value for c in cells if c.value not in (None, "")}
        a = v.get("A")
        b = _text(v.get("B"))
        if isinstance(a, (datetime, date)):
            close()
            day = a.date() if isinstance(a, datetime) else a
            skip_day = day in seen_dates
            seen_dates.add(day)
            mod = _MOD_RE.match(b)
            names = instructor_names(mod.group(1)) if mod else instructor_names(pending_mod)
            if names and not skip_day:
                rows.append({"date": day.isoformat(), "kind": "mod", "title": "MOD: " + names[0],
                             "instructors": names[0], "status": "confirmed", "sheet": ws.title,
                             "row": cells[0].row})
            pending_mod = ""
            continue
        a_txt = _text(a)
        if a_txt.lower() in _WEEKDAYS:
            close()
            day = None  # the date comes on the next line
            mod = _MOD_RE.match(b)
            pending_mod = mod.group(1) if mod else ""
            continue
        if day is None or skip_day:
            continue
        code = a_txt.split(" ")[0].upper() if a_txt else ""
        if code in KINDS:
            close()
            cur = {"date": day.isoformat(), "kind": KINDS[code], "times": [span(b)] if span(b) else [],
                   "rotations": None, "instructors": instructor_names(v.get("C")), "people": [],
                   "horses": [], "roles": [], "filled": 0, "vol_times": [], "sheet": ws.title,
                   "row": cells[0].row}
        elif a_txt or b in ("Open", "Close") or b.startswith("Horses"):
            close()  # Schooling:, Open/Close, a header row, the horses list…
            continue
        if cur is None:
            continue
        if cur is not None and code not in KINDS:
            for n in instructor_names(v.get("C")):
                if n not in cur["instructors"]:
                    cur["instructors"].append(n)
        # Groups list "Rotation 1:" / "10:30-11:15" / "Rotation 2:" / "11:15-12:00" under the group's line.
        if "rotation" in b.lower():
            cur["rotations"] = cur["rotations"] or []
        elif cur["rotations"] is not None and span(b):
            cur["rotations"].append(span(b))
        if "D" in v:
            cur["people"].append(_text(v["D"]))
        if "E" in v:
            horse = _text(v["E"])
            if horse and len(horse) <= 24 and not re.search(r"\d", horse) and horse not in cur["horses"]:
                cur["horses"].append(horse)
        roles = roles_from(v.get("F"))
        if roles:
            cur["roles"] += roles
            cur["filled"] += _filled(v.get("H"), len(roles))
            if span(v.get("G")):
                cur["vol_times"].append(span(v.get("G")))
    close()
    return [_finish(r, mask) for r in rows]


def _finish(r: dict, mask: bool) -> dict:
    """One sheet lesson -> one cleaned snapshot row (names become initials or counts here)."""
    if r["kind"] == "mod":
        return {**{c: "" for c in SNAPSHOT_COLUMNS}, **r}
    times = r["rotations"] if r["rotations"] else r["times"]
    times = [t for t in times if t] or r["vol_times"]
    start = min(t[0] for t in times) if times else None
    end = max(t[1] for t in times) if times else None
    people = [p for p in r["people"] if p]
    kind, group, status = r["kind"], "", "confirmed"
    first = people[0] if people else ""
    if first and _HELD_RE.match(first):
        title, status, people = f"{KIND_TITLES[kind]} time held", "hold", []
    elif kind in ("group", "eal") or (kind == "group lesson" and first and not looks_like_person(first)):
        if first and not (kind == "eal" and looks_like_person(first)):
            group = org_name(first)
            kind = "group" if kind == "group lesson" else kind
            title = (f"EAL · {group}" if kind == "eal" else group) if group else KIND_TITLES[kind]
        elif first:
            title = f"EAL · {_initials(first) if mask else clean_subject(first)}"
        else:
            title = "EAL session" if kind == "eal" else KIND_TITLES[kind]
    elif kind == "private":
        who = (_initials(first) if mask else clean_subject(first)) if first else "open"
        title = f"Private lesson · {who}"
    else:
        n = len(people)
        title = f"Group lesson · {n} rider{'s' if n != 1 else ''}" if n else "Group lesson · open"
    vt = r["vol_times"]
    roles = sorted(r["roles"], key=lambda x: ROLE_ORDER.index(x) if x in ROLE_ORDER else 99)
    return {
        "date": r["date"], "start": start.strftime("%H:%M") if start else "",
        "end": end.strftime("%H:%M") if end else "", "kind": kind, "title": title, "group_name": group,
        "instructors": "; ".join(r["instructors"]), "horses": "; ".join(r["horses"]),
        "riders": len(people) if kind in ("private", "group lesson") or (kind == "eal" and not group) else "",
        "volunteer_roles": "; ".join(roles), "volunteers_filled": r["filled"] if roles else "",
        "volunteer_start": min(t[0] for t in vt).strftime("%H:%M") if vt else "",
        "volunteer_end": max(t[1] for t in vt).strftime("%H:%M") if vt else "",
        "status": status, "sheet": r["sheet"], "row": r["row"],
    }


def parse_workbook(path, mask: bool = True) -> pd.DataFrame:
    """Every week tab (not MASTER) -> cleaned rows. A date that appears on two tabs is read once."""
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    rows, seen = [], set()
    for ws in wb.worksheets:
        if "master" in ws.title.lower() or ws.sheet_state != "visible":
            continue
        rows += _sheet_rows(ws, mask, seen)
    df = pd.DataFrame(rows, columns=SNAPSHOT_COLUMNS)
    return df.sort_values(["date", "start", "row"], kind="stable").reset_index(drop=True) if not df.empty else df


# ---------------------------------------------------------------------------
# Snapshot rows -> events
# ---------------------------------------------------------------------------
def _eid(*parts) -> str:
    return "eq:" + hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


def row_event_id(r: dict) -> str:
    """The event id a cleaned sheet row becomes (the Equestrian page links rows to their events)."""
    day = r.get("date", "")
    if r.get("kind") == "mod":
        return _eid(day, "mod", r.get("instructors", ""))
    return _eid(day, r.get("start"), r.get("kind"), r.get("title"), r.get("sheet"), r.get("row"))


def _ts(day: str, hhmm: str) -> pd.Timestamp | None:
    if not hhmm:
        return None
    return pd.Timestamp(f"{day} {hhmm}")


def role_summary(roles: list[str]) -> str:
    """['Leader', 'Sidewalker', 'Sidewalker'] -> 'Leader, 2 Sidewalkers'."""
    counts: dict[str, int] = {}
    for r in roles:
        counts[r] = counts.get(r, 0) + 1
    return ", ".join(f"{n} {r}s" if n > 1 else r for r, n in counts.items())


def volunteer_text(roles: list[str], filled: int) -> str:
    """'Leader, 2 Sidewalkers (1 of 3 filled)'."""
    return f"{role_summary(roles)} ({filled} of {len(roles)} filled)" if roles else ""


def events_from_rows(df: pd.DataFrame) -> pd.DataFrame:
    events = []
    for r in df.fillna("").astype(str).to_dict("records"):
        day = r.get("date", "")
        if not day:
            continue
        base = {"source": SOURCE, "source_id": f"{r.get('sheet', '')} row {r.get('row', '')}", "web_link": "",
                "department": DEPARTMENT, "program": "Equestrian", "program_code": "", "buffer_before_min": 0,
                "buffer_after_min": 0, "location": LOCATION, "vehicles": [], "group_name": r.get("group_name", ""),
                "status": r.get("status") or "confirmed", "manager_approved": False, "parse_confidence": "high",
                "calendar": CALENDAR_LABEL, "tags": []}
        if r["kind"] == "mod":
            name = r.get("instructors", "")
            events.append({**base, "event_id": row_event_id(r), "title": r["title"], "event_type": "MOD",
                           "program": "", "start": pd.Timestamp(day), "end": pd.Timestamp(day) + pd.Timedelta(days=1),
                           "all_day": True, "rooms": [], "equipment": [], "staff": [staff_id_for(name)],
                           "staff_names": [name], "staff_roles": ["manager"], "notes": "Manager on duty"})
            continue
        start, end = _ts(day, r.get("start", "")), _ts(day, r.get("end", ""))
        teachers = [n for n in r.get("instructors", "").split("; ") if n]
        horses = [h for h in r.get("horses", "").split("; ") if h]
        roles = [x for x in r.get("volunteer_roles", "").split("; ") if x]
        filled = int(float(r["volunteers_filled"])) if r.get("volunteers_filled") else 0
        # Note lines in the app's usual "Head: value | Head: value" form. "Volunteers: 2 needed" is what
        # Calendar and Home read for the volunteer count; the roles line never names anyone.
        notes = []
        if roles:
            when = ""
            if r.get("volunteer_start") and r.get("volunteer_end"):
                from ..rules import fmt_range
                when = " · " + fmt_range(_ts(day, r["volunteer_start"]), _ts(day, r["volunteer_end"]))
            notes.append(f"Volunteer roles: {volunteer_text(roles, filled)}{when}")
            if filled < len(roles):
                notes.append(f"Volunteers: {len(roles) - filled} needed")
        if r["kind"] in ("private", "group lesson") and r.get("riders") in ("0", "") and roles:
            notes.append(NO_RIDER_NOTE)
        if r["kind"] in ("private", "group lesson") and not teachers and r.get("riders") not in ("0", ""):
            notes.insert(0, "NOT STAFFED")  # booked, and nobody to teach it yet
        if horses:
            notes.append("Horse" + ("s" if len(horses) > 1 else "") + ": " + ", ".join(horses))
        kind = r["kind"]
        etype = {"private": "individual lesson", "group lesson": "session", "group": "day group",
                 "eal": "day group" if r.get("group_name") else "individual lesson"}.get(kind, "session")
        riders = r.get("riders", "")
        events.append({**base,
                       "event_id": row_event_id(r),
                       "title": r["title"], "event_type": etype, "start": start, "end": end, "all_day": False,
                       "rooms": [ARENA], "equipment": horses, "staff": [staff_id_for(n) for n in teachers],
                       "staff_names": teachers, "staff_roles": ["instructor"] * len(teachers),
                       "booked": int(float(riders)) if riders not in ("", None) else None,
                       "staff_assigned": len(teachers), "notes": " | ".join(notes),
                       # The lesson type, and whether volunteer spots are still open (eqsync and the
                       # Equestrian page read these).
                       "tags": [kind] + (["volunteers needed"] if roles and filled < len(roles) else [])})
    return pd.DataFrame(events)


def load(folder: Path) -> pd.DataFrame:
    path = Path(folder) / C.EQUESTRIAN_SCHEDULE_FILE
    if not path.exists():
        return pd.DataFrame()
    return events_from_rows(read_rows(folder))


def read_rows(folder: Path) -> pd.DataFrame:
    """The cleaned sheet rows (for the volunteer-shift summary)."""
    path = Path(folder) / C.EQUESTRIAN_SCHEDULE_FILE
    if not path.exists():
        return pd.DataFrame(columns=SNAPSHOT_COLUMNS)
    return pd.read_csv(path, dtype=str, keep_default_na=False)
