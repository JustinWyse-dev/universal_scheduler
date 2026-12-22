"""SLC School District standing schedule (data/raw/school_district.csv).

One row per school visit or room closure, typed in from the district's term
schedule (see README for the columns). School names are organizations, not
people; there are no participant details in this file.

Columns: date, start, end, school, level, programs, status, rooms, note
- programs: NAC codes as the schedule writes them, e.g. "IC/TB" or "NS/SSH"
  (aliases such as SSH are mapped in config.PROGRAM_CODE_ALIASES)
- rooms: rooms the visit uses, or the rooms a closure takes away ("MPR2; MPR3")
- a row with no school and no programs is a room closure: event_type "closure" ("Unavailable: MPR2, MPR3"), so the
  rooms it names are closed then (rule room_closed), never one side of a double-booking
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from .. import config as C
from ..schema import split_list
from .common import clean_subject, parse_clock, room_name

COLUMNS = ["date", "start", "end", "school", "level", "programs", "status", "rooms", "note"]


def codes_for(text: str) -> list[str]:
    codes = []
    for token in str(text or "").replace("&", "/").replace(",", "/").split("/"):
        code = token.strip().upper()
        code = C.PROGRAM_CODE_ALIASES.get(code, code)
        if code in C.PROGRAMS and code not in codes:
            codes.append(code)
    return codes


def _eid(*parts) -> str:
    return "school:" + hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


def events_from_rows(df: pd.DataFrame) -> pd.DataFrame:
    """One event per row. A visit's id comes from what it is (date, start, school, programs), counting only the
    same rows above it, never from where the row sits in the file: adding or removing another row never moves a
    plan to a different visit. Its source_id still names the row, for a person to find it."""
    events = []
    seen: dict[tuple, int] = {}
    for i, r in enumerate(df.fillna("").astype(str).to_dict("records")):
        day = pd.to_datetime(r.get("date"), errors="coerce")
        if pd.isna(day):
            continue
        st, et = parse_clock(r.get("start", "")), parse_clock(r.get("end", ""))
        all_day = st is None or et is None
        start = day.normalize() + (pd.Timedelta(hours=st.hour, minutes=st.minute) if st else pd.Timedelta(0))
        end = day.normalize() + (pd.Timedelta(hours=et.hour, minutes=et.minute) if et else pd.Timedelta(days=1))
        school = clean_subject(r.get("school", ""))
        programs = r.get("programs", "").strip()
        rooms = [room_name(x) for x in split_list(r.get("rooms", ""))]
        note = clean_subject(r.get("note", ""))
        closure = not school and not programs
        codes = codes_for(programs)
        if closure:
            title = "Unavailable: " + (", ".join(rooms) if rooms else "rooms")
            event_type = "closure"
        else:
            title = f"{programs} - {school}" if programs else school
            event_type = "day group"
        status = (r.get("status") or "confirmed").strip().lower()
        same = (r.get("date"), r.get("start"), school, programs)
        seen[same] = seen.get(same, -1) + 1  # how many rows just like this one came before it
        events.append({
            "event_id": _eid(*same, seen[same]),
            "source": "school_district", "source_id": f"{C.SCHOOL_DISTRICT_FILE} row {i + 2}", "web_link": "",
            "title": title, "department": "Camps/Community/Education", "event_type": event_type,
            "program": ", ".join(C.PROGRAMS[c]["name"] for c in codes), "program_code": "/".join(codes),
            "start": start, "end": end, "all_day": all_day, "buffer_before_min": 0, "buffer_after_min": 0,
            "location": "The Ranch", "rooms": rooms, "vehicles": [], "equipment": [], "staff": [],
            "group_name": school or "", "status": status if status in C.STATUSES else "confirmed",
            "manager_approved": False, "parse_confidence": "high", "notes": note,
            "calendar": C.SCHOOL_DISTRICT_LABEL, "tags": [r.get("level", "")] if r.get("level") else [],
        })
    return pd.DataFrame(events)


def load(folder: Path) -> pd.DataFrame:
    path = Path(folder) / C.SCHOOL_DISTRICT_FILE
    if not path.exists():
        return pd.DataFrame()
    return events_from_rows(pd.read_csv(path, dtype=str, keep_default_na=False))
