"""Front-desk check-in on the ski Day board (owner, Dec 23, 2026): pure rules, no Streamlit.

The ski front desk marks instructors and participants as they arrive, on Roundup's ski Day board, in place of
highlighting the ski Google Sheet. One tap marks someone here; a second tap takes it back.

Who may check people in (`may_check_in`): Leadership; a program manager with Ski & Snowboard in My programs (or none
picked); a staff member whose staff-list department is Ski & Snowboard (`own_department`, which a volunteer never
has). Never a volunteer, the volunteer team, Lodge & operations, Group reservations or the TV display. There is no
new role: the store checks the same rule (`store.Store.check_in`, right "check_in").

What is kept (store table `check_ins`, Roundup_Check_In__c): the lesson's day, the program, a lesson key
(`lesson_keys`, never the instructor), the kind (an instructor or a participant), the slot (an instructor's staff id,
or a participant's place on the lesson, "1", "2"; never initials or a name), in or out, the time, the role and
whether an admin made it. No name, note or reason. Rows are kept `KEEP_DAYS` (config.CHECKIN_KEEP_DAYS) and then
deleted: they are for the day's work, not an attendance record.

Check-ins never reach the TV boards, an export, the ski sheet or Salesforce, and Roundup never reads a highlight on
the sheet as a check-in (config.SKI_DESK_FILLS reads as no fill, sources/ski.fill_of).

This module must not import roundup.store (the store imports it).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date

import pandas as pd

from . import config as C

PROGRAM_SKI = "Ski & Snowboard"
PROGRAMS = (PROGRAM_SKI,)  # Equestrian may join later; only ski is built
INSTRUCTOR, PARTICIPANT = "instructor", "participant"
KINDS = (INSTRUCTOR, PARTICIPANT)
IN, OUT = "in", "out"
REFRESH_SECONDS = C.CHECKIN_REFRESH_SECONDS
KEEP_DAYS = C.CHECKIN_KEEP_DAYS
NOT_ALLOWED = "Only Ski & Snowboard staff, a program manager for Ski & Snowboard or Leadership can check people in."

_LESSON_KEY = re.compile(r"ci:[0-9a-f]{16}")
_PLACE = re.compile(r"[1-9]")
_SLOT_MAX = 40


def may_check_in(role: str, program: str = PROGRAM_SKI, *, mine=(), own_department: str = "") -> bool:
    """Whether this role may check people in on this program's board. `mine` is My programs (department names; none
    picked means every program), `own_department` the staff-list department of the person viewing (own_department
    below; "" for a volunteer or someone not on the list)."""
    if program not in PROGRAMS:
        return False
    if role == "Leadership":
        return True
    if role == "Program manager":
        picked = [str(m) for m in (mine or ())]
        return not picked or program in picked
    if role == "Staff member":
        return str(own_department or "") == program
    return False


def _day_text(value) -> str:
    try:
        return pd.Timestamp(value).date().isoformat()
    except (ValueError, TypeError):
        return str(value)


def lesson_keys(ski_rows: pd.DataFrame) -> dict[str, str]:
    """event_id -> a lesson key that stays put when the sheet is imported again: "ci:" and a short hash of the day,
    the half, the title and how many distinct events earlier that day (in sheet order) have the same half and title.
    The instructor is never part of it: the sheet's own event ids hash the instructor in, so a swap of instructor
    gives the lesson a new event id but the same key. The title holds the participant's initials, so a key is no
    more private than an event id. One key per event id, from its first row; rows with no event id get none."""
    need = {"date", "half", "title", "event_id"}
    if ski_rows is None or ski_rows.empty or not need <= set(ski_rows.columns):
        return {}
    out: dict[str, str] = {}
    seen: dict[tuple[str, str, str], int] = {}
    for r in ski_rows[["date", "half", "title", "event_id"]].fillna("").to_dict("records"):
        eid = str(r["event_id"] or "").strip()
        if not eid or eid in out:
            continue
        day, half, title = _day_text(r["date"]), str(r["half"]), str(r["title"])
        n = seen.get((day, half, title), 0)
        seen[(day, half, title)] = n + 1
        out[eid] = "ci:" + hashlib.sha1(f"{day}|{half}|{title}|{n}".encode()).hexdigest()[:16]
    return out


def slots(initials) -> list[str]:
    """A lesson's participants by their initials, in order: "A.B. & C.D." -> ["A.B.", "C.D."]. Each one's stored slot
    is its place, str(place) counted from 1; the initials themselves are never stored."""
    if initials is None or (not isinstance(initials, str) and pd.isna(initials)):
        return []
    return [p.strip() for p in str(initials).split("&") if p.strip()]


def marks(rows: pd.DataFrame) -> dict[tuple[str, str, str], pd.Timestamp]:
    """Who is checked in now, from check_ins rows in any order: the newest row (by id) for each (kind, lesson key,
    slot) decides, and those whose newest state is IN map to the time it was marked. Keys are (INSTRUCTOR, "",
    staff_id) and (PARTICIPANT, lesson_key, "1")."""
    if rows is None or rows.empty:
        return {}
    out: dict[tuple[str, str, str], pd.Timestamp] = {}
    for r in rows.sort_values("id").to_dict("records"):
        key = (str(r["kind"]), str(r.get("lesson_key") or ""), str(r["slot"]))
        if str(r["state"]) == IN:
            out[key] = pd.Timestamp(r["at"])
        else:
            out.pop(key, None)
    return out


def read(db, day: date, program: str = PROGRAM_SKI) -> dict:
    """The day's marks for this program from the store (marks above); {} with no store."""
    if db is None:
        return {}
    return marks(db.check_ins_on(day, program))


def write(db, role: str, *, day: date, kind: str, lesson_key: str, slot: str, to: str, program: str = PROGRAM_SKI,
          mine=(), own_department: str = "") -> str:
    """Mark someone in (to=IN) or take it back (to=OUT); the store's answer, store.CHECK_IN_DONE or CHECK_IN_SAME."""
    return db.check_in(role, day=day, program=program, kind=kind, lesson_key=lesson_key, slot=slot, state=to,
                       mine=mine, own_department=own_department)


def payload(kind: str, lesson_key: str, slot: str, to: str) -> str:
    """What a tap carries: compact JSON of what it marks and what it marks it to (parse_payload reads it)."""
    return json.dumps({"k": kind, "l": lesson_key, "s": slot, "to": to}, separators=(",", ":"))


def own_department(staff: pd.DataFrame, staff_id: str) -> str:
    """The staff list's department for this person, the one source of "ski staff"; "" for no id, an id not on the
    list, or a volunteer's row (a volunteer never checks anyone in, whatever their department)."""
    sid = str(staff_id or "").strip()
    if not sid or staff is None or staff.empty or "staff_id" not in staff.columns:
        return ""
    row = staff[staff["staff_id"].astype(str) == sid]
    if row.empty:
        return ""
    r = row.iloc[0]
    if str(r.get("role") or "").strip().casefold() == "volunteer":
        return ""
    dept = r.get("department")
    return "" if dept is None or (not isinstance(dept, str) and pd.isna(dept)) else str(dept)


def parse_payload(raw) -> dict | None:
    """A tap's payload -> {"kind", "lesson_key", "slot", "to"}, or None for anything malformed: not a JSON object,
    an unknown kind or state, an instructor's lesson key not "", a participant's not a lesson key or their slot not
    a place 1 to 9, an instructor's slot empty or over 40 characters."""
    if isinstance(raw, (str, bytes)):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            return None
    if not isinstance(raw, dict):
        return None
    kind, key, slot, to = raw.get("k"), raw.get("l"), raw.get("s"), raw.get("to")
    if not all(isinstance(v, str) for v in (kind, key, slot, to)):
        return None
    if kind not in KINDS or to not in (IN, OUT):
        return None
    if kind == INSTRUCTOR:
        if key != "" or not slot.strip() or len(slot) > _SLOT_MAX:
            return None
    elif not _LESSON_KEY.fullmatch(key) or not _PLACE.fullmatch(slot):
        return None
    return {"kind": kind, "lesson_key": key, "slot": slot, "to": to}
