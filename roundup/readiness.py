"""One readiness status per event, the same on every page (Calendar, Home, the needs strip, the program
boards and the TV board).

The highest status wins:

1. **No instructor** (red): a lesson or program with nobody to teach it (`needs.needs_of`: the ski or
   Equestrian sheet has no instructor, the Outlook "Not Staffed" category, a Roundup duty with nobody on
   it, or fewer staff than Salesforce expects).
2. **Needs people** (orange): volunteers still needed ("Needs 2 vols"), or a horse short.
3. **Ready** (green, quiet): only when the data proves it: an instructor is on it and nothing is missing.
4. **Staffing unknown** (neutral): the source can't tell us the staffing (a Salesforce ski offering, a
   group estimate, an Outlook program with nobody invited).

**Cancelled** events need nothing, so they are grey and struck through whatever they lack.
Events that aren't staffed programs (shifts, time off, vehicles, rooms, lodge stays, meetings) get
`applies=False`: no staffing chip at all.

Conflicts (rules.py) are separate: a badge on a card of any status.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from . import config as C
from . import needs as needs_mod
from . import people
from .theme import CANCELLED, KEYS, NEEDS, NO_INSTRUCTOR, READY, UNKNOWN

ICONS = {NO_INSTRUCTOR: "✕", NEEDS: "!", READY: "✓", UNKNOWN: "?", CANCELLED: "–"}
WORDS = {NO_INSTRUCTOR: "No instructor", NEEDS: "Needs people", READY: "Ready", UNKNOWN: "Staffing unknown",
         CANCELLED: "Cancelled"}
RANK = {k: i for i, k in enumerate(KEYS)}  # problems first when sorting
# Rule ids for needs (conflicts have theirs in rules.py), with the plain words the detail panel shows.
NEED_RULES = {
    "need_instructor": "A lesson or program needs an instructor",
    "need_staff": "A program has fewer staff than it needs",
    "need_volunteers": "A lesson or program still needs volunteers",
    "need_horse": "An Equestrian lesson has more riders than horses",
}
STAFFED_TYPES = (*C.PROGRAM_EVENT_TYPES, "training")
_RESORT_AT_RE = re.compile(r"\bAt (" + "|".join(re.escape(v) for v in C.SKI_RESORTS.values()) + r")\b")
RESORT_CODES = {v: k for k, v in C.SKI_RESORTS.items()}


@dataclass(frozen=True)
class Status:
    key: str
    label: str           # "No instructor", "Needs 2 vols", "Ready", "Staffing unknown", "Cancelled"
    detail: str = ""     # why, in plain words
    rule_id: str = ""    # need_instructor, need_volunteers… ("" for ready, unknown and cancelled)
    count: int = 0       # how many are missing
    applies: bool = True  # False: not a staffed program, so no chip is shown

    @property
    def icon(self) -> str:
        return ICONS[self.key]

    @property
    def problem(self) -> bool:
        return self.key in (NO_INSTRUCTOR, NEEDS)

    @property
    def chip(self) -> str:
        """'✕ No instructor', '! Needs 2 vols', '✓ Ready' (icon and words: never color alone)."""
        return f"{self.icon} {self.label}" if self.applies else ""


def _roles(ev) -> list[str]:
    roles = ev.get("staff_roles")
    return list(roles) if isinstance(roles, (list, tuple)) else []


def has_instructor(ev, volunteer_ids=frozenset()) -> bool:
    """Someone who isn't a volunteer is on it (an instructor, staff member or lead)."""
    staff = ev.get("staff") if isinstance(ev.get("staff"), (list, tuple)) else []
    roles = _roles(ev)
    for i, sid in enumerate(staff):
        role = roles[i] if i < len(roles) else ""
        if role != "volunteer" and sid not in volunteer_ids:
            return True
    return False


def applies(ev) -> bool:
    """Staffing matters for lessons, sessions, groups, camps, offerings and trainings, not for shifts,
    time off, vehicles, rooms, lodge stays, meetings or day banners."""
    return ev.get("event_type") in STAFFED_TYPES and not (ev.get("all_day") and ev.get("event_type") == "banner")


def status_of(ev, volunteer_ids=frozenset()) -> Status:
    """The one status for an event (a dict or a row). See the module docstring for the order."""
    if ev.get("status") == "cancelled":
        return Status(CANCELLED, WORDS[CANCELLED], "Cancelled: it needs nothing.", applies=applies(ev))
    found = {kind: (n, detail) for kind, n, detail in needs_mod.needs_of(ev)}
    for kind in ("instructor", "staff"):
        if kind in found:
            n, detail = found[kind]
            if kind == "staff" and has_instructor(ev, volunteer_ids):
                # Someone is teaching; it is short, not uncovered: orange, like a volunteer gap.
                return Status(NEEDS, f"Needs {n} more staff", detail, "need_staff", n)
            return Status(NO_INSTRUCTOR, "No instructor", detail, f"need_{kind}", n)
    if "volunteers" in found:
        n, detail = found["volunteers"]
        return Status(NEEDS, f"Needs {n} vol{'s' if n != 1 else ''}", detail, "need_volunteers", n)
    if "horse" in found:
        n, detail = found["horse"]
        return Status(NEEDS, f"Needs {n} horse{'s' if n != 1 else ''}", detail, "need_horse", n)
    if not applies(ev):
        return Status(UNKNOWN, "", "Staffing isn't tracked for this kind of event.", applies=False)
    if has_instructor(ev, volunteer_ids):
        return Status(READY, WORDS[READY], "An instructor is on it and nothing is missing.")
    if ev.get("source") == "portal" and ev.get("program_code") == "SKI":
        why = "Salesforce never lists ski instructors: the ski sheet says who teaches."
    elif ev.get("source") == "metabase":
        why = "A group estimate: no staff are assigned yet."
    else:
        why = "Nobody is listed on it, and the source doesn't say whether it needs someone."
    return Status(UNKNOWN, WORDS[UNKNOWN], why)


def statuses(events: pd.DataFrame, volunteer_ids=frozenset()) -> dict[str, Status]:
    """event_id -> Status for a frame of events."""
    if events is None or events.empty:
        return {}
    return {ev["event_id"]: status_of(ev, volunteer_ids) for ev in events.to_dict("records")}


def counts(st_by_id: dict[str, Status]) -> dict[str, int]:
    out = {k: 0 for k in KEYS}
    for s in st_by_id.values():
        if s.applies:
            out[s.key] += 1
    return out


# ---------------------------------------------------------------------------
# What a card says, in the order the program managers asked for:
# time · program · status · instructor · participants · volunteers · place
# ---------------------------------------------------------------------------
def place(ev) -> str:
    """The location, with the ski resorts marked: 'Offsite · DV'."""
    found = _RESORT_AT_RE.search(str(ev.get("notes") or ""))
    if found:
        return f"Offsite · {RESORT_CODES[found.group(1)]}"
    return str(ev.get("location") or "")


def program_and_people(ev, w: dict[str, list[str]]) -> tuple[str, list[str]]:
    """The title without the participants it already names, and the participants (initials or a head
    count) to show after the instructor."""
    title = str(ev.get("title") or "")
    part = [p for p in (w.get("part") or []) if p]
    shown = []
    for p in part:
        if p in title and people._INITIALS_RE.fullmatch(p):
            title = re.sub(r"\s*[·\-–]\s*" + re.escape(p), "", title).strip() or title
            shown.append(p)
        elif p not in title:
            shown.append(p)
    return title, shown


def volunteer_bits(w: dict[str, list[str]], st: Status, names: bool) -> str:
    """'Vols 1/3', 'Vols 2', or with names 'Vols 2/3: Sam R., Lee K.' (Day, Agenda and details only)."""
    listed = [v for v in (w.get("vol") or []) if not v.endswith("needed")]
    need = st.count if st.rule_id == "need_volunteers" else 0
    if not listed and not need:
        return ""
    text = f"Vols {len(listed)}/{len(listed) + need}" if need else f"Vols {len(listed)}"
    if names and listed:
        text += ": " + ", ".join(people.short_name(v) for v in listed[:4]) + (" …" if len(listed) > 4 else "")
    return text


def card_bits(ev, w: dict[str, list[str]], st: Status, *, vol_names: bool = False, when: str = "",
              teach_limit: int = 2) -> list[str]:
    """The pieces of a card, in order. `when` is the time text ('' when the calendar shows its own)."""
    title, part = program_and_people(ev, w)
    teach = [t for t in (w.get("teach") or []) if t]
    bits = [when] if when else []
    bits.append(title)
    if st.applies:
        # Nobody teaching: the red status and the empty instructor slot say it once, loudly.
        bits.append(f"{st.icon} NO INSTRUCTOR" if st.key == NO_INSTRUCTOR and not teach else st.chip)
    if teach:
        bits.append(", ".join(teach[:teach_limit]) + (f" +{len(teach) - teach_limit}" if len(teach) > teach_limit else ""))
    if part:
        bits.append(", ".join(part[:3]))
    vols = volunteer_bits(w, st, vol_names)
    if vols:
        bits.append(vols)
    where = place(ev)
    if where:
        bits.append(where)
    return [b for b in bits if b]
