"""STAND-IN for w14-checkin-core's roundup/checkin.py (front-desk check-in, Wave 14). The lead keeps core's file.

It implements only the contract the ski Day board (views/checkin_view.py) is built against, so the board can be
built and tested before core lands:

- who may check people in (`may_check_in`, `own_department`);
- a stable key per sheet lesson (`lesson_keys`) and its participants' places (`slots`);
- reading a day's marks (`read`, `marks`) and writing a tap (`write`), through the store's `check_ins_on` and
  `check_in` when it has them, else a list kept in this module (this stand-in only);
- the tap's payload on the page (`payload`, `parse_payload`).

Stored per tap: day, program, lesson key, kind, slot (a staff id or a participant's place, never initials), in or
out, time and role. No name, note or reason.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date

import pandas as pd

PROGRAM_SKI = "Ski & Snowboard"
PROGRAMS = (PROGRAM_SKI,)
INSTRUCTOR = "instructor"
PARTICIPANT = "participant"
KINDS = (INSTRUCTOR, PARTICIPANT)
IN = "in"
OUT = "out"
STATES = (IN, OUT)
REFRESH_SECONDS = 30  # TO CONFIRM
KEEP_DAYS = 2         # TO CONFIRM
NOT_ALLOWED = "Only Ski & Snowboard staff, a Ski & Snowboard program manager and Leadership check people in."
COLUMNS = ["id", "day", "program", "lesson_key", "kind", "slot", "state", "at", "by_role", "by_admin", "created_at"]


def may_check_in(role: str, program: str = PROGRAM_SKI, *, mine=(), own_department: str = "") -> bool:
    """Leadership; a program manager with `program` in My programs (or none picked); a staff member whose own
    department is `program`."""
    if program not in PROGRAMS:
        return False
    if role == "Leadership":
        return True
    if role == "Program manager":
        return not list(mine) or program in list(mine)
    if role == "Staff member":
        return bool(own_department) and own_department == program
    return False


def own_department(staff: pd.DataFrame | None, staff_id: str) -> str:
    """The staff list's department for this person: "" for none, an unknown id or a volunteer's row."""
    if staff is None or staff.empty or not staff_id:
        return ""
    found = staff[staff["staff_id"].astype(str) == str(staff_id)]
    if found.empty:
        return ""
    row = found.iloc[0]
    if str(row.get("role", "")) == "volunteer":
        return ""
    value = row.get("department", "")
    return "" if pd.isna(value) else str(value)


def lesson_keys(ski_rows: pd.DataFrame | None) -> dict[str, str]:
    """event_id -> "ci:" + 16 hex: a short hash of day, half, title and its place among same-titled lessons that
    half day. Never the instructor, so a re-import with another instructor keeps the key."""
    if ski_rows is None or ski_rows.empty or "event_id" not in ski_rows.columns:
        return {}
    rows = ski_rows
    if "kind" in rows.columns:
        rows = rows[rows["kind"].astype(str) == "lesson"]
    if "below_grid" in rows.columns:
        rows = rows[rows["below_grid"].fillna("").astype(str).str.strip() != "1"]
    rows = rows[rows["event_id"].fillna("").astype(str).str.strip() != ""].drop_duplicates("event_id")
    out: dict[str, str] = {}
    seen: dict[tuple, int] = {}
    for r in rows.to_dict("records"):
        base = (str(r.get("date", "")), str(r.get("half", "")), str(r.get("title", "")))
        place = seen.get(base, 0) + 1
        seen[base] = place
        digest = hashlib.sha256("|".join([*base, str(place)]).encode("utf-8")).hexdigest()[:16]
        out[str(r["event_id"])] = f"ci:{digest}"
    return out


def slots(initials: str) -> list[str]:
    """"A.B. & C.D." -> ["A.B.", "C.D."]: each participant's place on a lesson (stored as str(place), from 1)."""
    parts = re.split(r"\s*(?:&|,|/|\band\b)\s*", str(initials or "").strip())
    return [p for p in (x.strip() for x in parts) if p]


def marks(rows: pd.DataFrame | None) -> dict[tuple[str, str, str], pd.Timestamp]:
    """(kind, lesson_key, slot) -> when, for those whose newest state is in. An instructor's key is
    (INSTRUCTOR, "", staff_id); a participant's (PARTICIPANT, lesson_key, "1")."""
    if rows is None or len(rows) == 0:
        return {}
    df = pd.DataFrame(rows).sort_values(["at", "id"] if "id" in rows else ["at"], kind="stable")
    newest: dict[tuple, tuple[str, pd.Timestamp]] = {}
    for r in df.to_dict("records"):
        lk = "" if r["kind"] == INSTRUCTOR else str(r["lesson_key"])
        newest[(str(r["kind"]), lk, str(r["slot"]))] = (str(r["state"]), pd.Timestamp(r["at"]))
    return {k: at for k, (state, at) in newest.items() if state == IN}


_ROWS: list[dict] = []  # this stand-in's own store, when the store has no check-in table yet


def _now() -> pd.Timestamp:
    from .data import mountain_now
    return pd.Timestamp(mountain_now()).floor("s")


def read(db, day: date, program: str = PROGRAM_SKI) -> dict[tuple[str, str, str], pd.Timestamp]:
    if db is None:
        return {}
    if hasattr(db, "check_ins_on"):
        return marks(db.check_ins_on(day, program))
    return marks(pd.DataFrame([r for r in _ROWS if r["day"] == str(day) and r["program"] == program],
                              columns=COLUMNS))


def write(db, role: str, *, day: date, kind: str, lesson_key: str, slot: str, to: str,
          program: str = PROGRAM_SKI, mine=(), own_department: str = "") -> str:
    """Save one tap: "done", or "same" when the newest state already says `to` (another desk, or a double tap)."""
    from .store import NotAllowed
    if kind not in KINDS or to not in STATES or not str(slot):
        raise ValueError("Not a check-in.")
    if not may_check_in(role, program, mine=mine, own_department=own_department):
        raise NotAllowed(NOT_ALLOWED)
    lesson_key = "" if kind == INSTRUCTOR else str(lesson_key)
    if hasattr(db, "check_in"):
        return db.check_in(role, day=day, program=program, kind=kind, lesson_key=lesson_key, slot=str(slot),
                           state=to, mine=mine, own_department=own_department)
    now = read(db, day, program)
    if ((kind, lesson_key, str(slot)) in now) == (to == IN):
        return "same"
    _ROWS.append({"id": len(_ROWS) + 1, "day": str(day), "program": program, "lesson_key": lesson_key, "kind": kind,
                  "slot": str(slot), "state": to, "at": _now(), "by_role": role, "by_admin": 0,
                  "created_at": _now()})
    return "done"


def payload(kind: str, lesson_key: str, slot: str, to: str) -> str:
    return json.dumps({"kind": kind, "lesson_key": lesson_key, "slot": str(slot), "to": to}, separators=(",", ":"))


def parse_payload(raw) -> dict | None:
    try:
        got = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(got, dict):
        return None
    out = {k: str(got.get(k, ""))[:80] for k in ("kind", "lesson_key", "slot", "to")}
    if out["kind"] not in KINDS or out["to"] not in STATES or not out["slot"]:
        return None
    return out
