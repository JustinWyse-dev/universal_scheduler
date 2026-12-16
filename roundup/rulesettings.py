"""Rules changed on the Conflicts page (store table `rule_settings`), laid over the rules catalog.

The catalog (`roundup/rules_catalog.toml`) holds NAC's defaults. On Conflicts > Rules the role the
catalog names may turn a rule off, make it count as a conflict or a check, or change its numbers:

- `overrides(plans)`: the newest active row per rule, as the dict `catalog.using(...)` lays over the
  catalog (only what differs from it).
- `FIELDS`: how each setting is edited (a plain label, its unit, the kind of input, sensible bounds).
- `GROUPS`: the catalog's sections, in its order.
- `may_change(role, rule)`: Leadership may change any rule; a program manager, Lodge & operations or
  the volunteer team only the rules whose exceptions they approve.
- `save()` / `reset()`: write through the store (rights checked, every change in the audit log).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, time

import pandas as pd

from . import catalog
from . import config as C
from .store import NOTE_MAX, NotAllowed, can

TABLE = "rule_settings"
LEADERSHIP = "Leadership"
# Rules shown but never changed here: Prepare files enforces export_stale itself.
FIXED = {"export_stale": "Prepare files enforces this one when it makes an import file, so it can't be "
                         "changed here."}
GROUPS: dict[str, tuple[str, ...]] = {
    "Programs and time blocks": ("double_booked_program", "bike_sharing", "program_vs_session", "block_capacity",
                                 "time_blocks", "weekdays_only", "oc_groups_by_request"),
    "People": ("staff_double_booked", "weekly_hours", "days_off", "specialist_hours", "on_time_off",
               "outside_availability", "two_departments", "staffable_capacity"),
    "Rooms, vehicles, horses, equipment": ("vehicle_double_booked", "room_double_booked", "horse_double_booked",
                                           "horse_unavailable", "horse_work_limit", "arena_horse_limit",
                                           "equipment_pool", "lodge_turnover"),
    "Volunteers and files": ("volunteer_unfilled", "export_stale"),
}
SEVERITY_WORDS = {"conflict": "Conflict", "check": "Check"}


@dataclass(frozen=True)
class Field:
    label: str
    kind: str          # int | range | per_season | time | programs | seasons | departments | event_types | fixed
    unit: str = ""     # plural ("hours"); one of them reads singular
    lo: int = 0
    hi: int = 100
    help: str = ""


FIELDS: dict[tuple[str, str], Field] = {
    ("bike_sharing", "codes"): Field("Programs that share the adaptive bikes", "programs"),
    ("block_capacity", "max_per_block"): Field("Most programs in one time block", "per_season", "programs", 1, 20),
    ("weekdays_only", "codes"): Field("Programs that run on weekdays only", "programs",
                                      help="Other programs off their usual days are a check, not a conflict."),
    ("weekly_hours", "hourly_max"): Field("Most hours a week for hourly staff", "int", "hours", 10, 60,
                                          help="A person with a lower limit of their own keeps it."),
    ("days_off", "min_per_week"): Field("Fewest days off a week", "int", "days", 1, 4),
    ("specialist_hours", "range"): Field("Program specialists' hours a week", "range", "hours", 0, 80),
    ("staffable_capacity", "departments"): Field("Programs it checks", "departments"),
    ("staffable_capacity", "event_types"): Field("Kinds of booking it counts", "event_types"),
    ("horse_work_limit", "daily"): Field("Lessons a horse may work in a day", "int", "lessons", 1, 8,
                                         help="A horse with its own limits on the roster keeps them."),
    ("horse_work_limit", "weekly"): Field("Lessons a horse may work in a week", "int", "lessons", 1, 40),
    ("arena_horse_limit", "arena"): Field("Arena", "fixed"),
    ("arena_horse_limit", "limit"): Field("Most horses working in the arena at once", "int", "horses", 1, 20),
    ("arena_horse_limit", "indoor_seasons"): Field("Seasons lessons are counted indoors", "seasons"),
    ("lodge_turnover", "rooms_per_day"): Field("Lodge rooms housekeeping can turn in a day", "int", "rooms", 1, 30),
    ("lodge_turnover", "check_in"): Field("Check-in time", "time"),
    ("volunteer_unfilled", "days_out"): Field("Days ahead to flag a lesson still needing volunteers", "int", "days",
                                              0, 14),
    ("export_stale", "max_age_hours"): Field("Oldest source an import file may use", "fixed", "hours"),
}


# ---------------------------------------------------------------------------
# Choices and plain words
# ---------------------------------------------------------------------------
def choices(kind: str) -> list[str]:
    if kind == "programs":
        return list(C.PROGRAMS)
    if kind == "seasons":
        return [s[0] for s in C.SEASONS]
    if kind == "departments":
        return [d for d in C.DEPARTMENTS if d != C.UNASSIGNED]
    if kind == "event_types":
        return list(C.PROGRAM_EVENT_TYPES)
    return []


def choice_label(kind: str, value: str) -> str:
    if kind == "programs" and value in C.PROGRAMS:
        return f"{C.PROGRAMS[value]['name']} ({value})"
    return str(value)


def field(rule_id: str, key: str) -> Field:
    return FIELDS.get((rule_id, key), Field(key.replace("_", " ").capitalize(), "fixed"))


def _n(value, unit: str) -> str:
    if not unit:
        return str(value)
    one = unit[:-1] if unit.endswith("s") else unit
    return f"{value} {one if value == 1 else unit}"


def _clock(text) -> str:
    try:
        t = datetime.strptime(str(text), "%H:%M").time()
    except ValueError:
        return str(text)
    hour = t.hour % 12 or 12
    return f"{hour}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def value_text(rule_id: str, key: str, value) -> str:
    """'41 hours', '30–40 hours', 'Winter 2, Spring 2, Summer 6, Fall 6', '4:00 PM', 'Cycling (CY), …'."""
    f = field(rule_id, key)
    if f.kind == "int" or (f.kind == "fixed" and isinstance(value, (int, float))):
        return _n(value, f.unit)
    if f.kind == "range" and isinstance(value, (list, tuple)) and len(value) == 2:
        return f"{value[0]}–{value[1]} {f.unit}".strip()
    if f.kind == "per_season" and isinstance(value, dict):
        return ", ".join(f"{s} {value[s]}" for s in choices("seasons") if s in value)
    if f.kind == "time":
        return _clock(value)
    if isinstance(value, (list, tuple)):
        return ", ".join(choice_label(f.kind, x) for x in value) or "none"
    return str(value)


# ---------------------------------------------------------------------------
# Reading the store
# ---------------------------------------------------------------------------
def _json(text) -> dict:
    if text is None or (isinstance(text, float) and pd.isna(text)) or not str(text).strip():
        return {}
    try:
        out = json.loads(str(text))
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def _on(value) -> bool:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return True
    return str(value).strip().lower() not in ("0", "false", "no", "off")


def clean(rule_id: str, key: str, value):
    """The value made safe for the check (bounded, the right shape), or None when it can't be read."""
    r = catalog.rule(rule_id)
    if r is None or key not in r.settings:
        return None
    f, default = field(rule_id, key), r.settings[key]
    try:
        if f.kind == "int":
            return max(f.lo, min(f.hi, int(value)))
        if f.kind == "range":
            lo, hi = sorted(max(f.lo, min(f.hi, int(x))) for x in list(value)[:2])
            return [lo, hi]
        if f.kind == "per_season":
            seasons = choices("seasons")
            return {s: max(f.lo, min(f.hi, int(dict(value).get(s, default.get(s, f.lo))))) for s in seasons}
        if f.kind == "time":
            datetime.strptime(str(value), "%H:%M")
            return str(value)
        if f.kind in ("programs", "seasons", "departments", "event_types"):
            allowed = set(choices(f.kind))
            return [x for x in list(value) if x in allowed]
    except (TypeError, ValueError):
        return None
    return None  # "fixed" settings aren't changed here


def overrides(plans) -> dict:
    """{rule_id: {"enabled", "severity", "settings", "note", "role", "at", "id"}} for every rule changed
    from the catalog: the newest active row per rule. Only what differs from the catalog is kept."""
    rows = getattr(plans, TABLE, None)
    if rows is None or rows.empty or "status" not in rows.columns:
        return {}
    rows = rows[rows["status"] == "active"]
    out: dict[str, dict] = {}
    for row in rows.sort_values("id").to_dict("records"):
        r = catalog.rule(str(row.get("rule_id")))
        if r is None or r.id in FIXED:
            continue
        settings = {}
        for k, v in _json(row.get("settings")).items():
            v = clean(r.id, k, v)
            if v is not None and v != r.settings.get(k):
                settings[k] = v
        sev = str(row.get("severity") or "")
        sev = sev if sev in catalog.SEVERITIES and sev != r.severity else ""
        enabled = _on(row.get("enabled"))
        if enabled and not sev and not settings:
            out.pop(r.id, None)  # the same as NAC's default
            continue
        out[r.id] = {"enabled": enabled, "severity": sev, "settings": settings,
                     "note": "" if pd.isna(row.get("note")) or row.get("note") is None else str(row["note"]),
                     "role": str(row.get("changed_by_role") or ""), "at": str(row.get("created_at") or ""),
                     "id": int(row["id"])}
    return out


def active_rows(db, rule_id: str) -> pd.DataFrame:
    rows = db.rows(TABLE)
    return rows[(rows["rule_id"] == rule_id) & (rows["status"] == "active")] if not rows.empty else rows


# ---------------------------------------------------------------------------
# Who may change what
# ---------------------------------------------------------------------------
def may_change(role: str, rule) -> bool:
    """Leadership: any rule. A program manager, Lodge & operations or the volunteer team: the rules whose
    exceptions they approve (the catalog's exception_approver)."""
    r = catalog.rule(rule) if isinstance(rule, str) else rule
    if r is None or r.id in FIXED or not can(role, "rules"):
        return False
    return role == LEADERSHIP or r.exception_approver == role


def who_may_change(rule) -> str:
    """'Leadership or a program manager' (in words, for the read-only caption)."""
    r = catalog.rule(rule) if isinstance(rule, str) else rule
    if r is None or r.id in FIXED:
        return "Nobody here"
    approver = r.exception_approver
    if not approver or approver == LEADERSHIP:
        return "Leadership"
    named = {"Program manager": "a program manager", "Volunteer team": "the volunteer team"}.get(approver, approver)
    return f"Leadership or {named}"


# ---------------------------------------------------------------------------
# Plain words about a change
# ---------------------------------------------------------------------------
def change_text(rule_id: str, entry: dict) -> str:
    """'Off' / 'Counts as a check' / 'Most hours a week for hourly staff: 38 hours (NAC's default: 41 hours)'."""
    r = catalog.rule(rule_id)
    if r is None:
        return ""
    if not entry.get("enabled", True):
        return "Turned off"
    parts = []
    if entry.get("severity"):
        parts.append(f"Counts as a {entry['severity']}")
    for k, v in (entry.get("settings") or {}).items():
        parts.append(f"{field(rule_id, k).label}: {value_text(rule_id, k, v)} "
                     f"(NAC's default: {value_text(rule_id, k, r.settings.get(k))})")
    return "; ".join(parts)


def when_text(stamp: str) -> str:
    """'Dec 16' from a stored ISO time."""
    try:
        t = datetime.fromisoformat(str(stamp))
    except ValueError:
        return ""
    return f"{t:%b} {t.day}"


# ---------------------------------------------------------------------------
# Writing (through the store: rights checked, audit log)
# ---------------------------------------------------------------------------
def save(db, role: str, rule_id: str, *, enabled: bool = True, severity: str = "", settings: dict | None = None,
         note: str = "") -> int | None:
    """Save a rule as changed: the previous change is marked replaced, the new one is active. A change that
    leaves the rule as the catalog has it puts it back to NAC's default instead. Returns the new row id."""
    r = catalog.rule(rule_id)
    if r is None or not may_change(role, r):
        raise NotAllowed(f"{role} can't change the rule “{r.name if r else rule_id}”")
    changed = {}
    for k, v in (settings or {}).items():
        v = clean(rule_id, k, v)
        if v is not None and v != r.settings.get(k):
            changed[k] = v
    sev = severity if severity in catalog.SEVERITIES and severity != r.severity else ""
    if enabled and not sev and not changed:
        reset(db, role, rule_id)
        return None
    for row in active_rows(db, rule_id).to_dict("records"):
        db.update(TABLE, int(row["id"]), role, f"Rule “{r.name}”: an earlier change replaced", action="replaced",
                  status="replaced")
    entry = {"enabled": enabled, "severity": sev, "settings": changed}
    return db.add(TABLE, role, f"Changed the rule “{r.name}”: {change_text(rule_id, entry)}", rule_id=rule_id,
                  enabled=int(bool(enabled)), severity=sev, settings=json.dumps(changed, sort_keys=True),
                  note=str(note or "").strip()[:NOTE_MAX], changed_by_role=role, status="active")


def reset(db, role: str, rule_id: str) -> int:
    """Back to NAC's default: every active change to the rule is marked reset. Returns how many."""
    r = catalog.rule(rule_id)
    if r is None or not may_change(role, r):
        raise NotAllowed(f"{role} can't change the rule “{r.name if r else rule_id}”")
    n = 0
    for row in active_rows(db, rule_id).to_dict("records"):
        db.update(TABLE, int(row["id"]), role, f"Rule “{r.name}” back to NAC's default", action="reset",
                  status="reset")
        n += 1
    return n


def time_value(text) -> time:
    try:
        return datetime.strptime(str(text), "%H:%M").time()
    except ValueError:
        return time(16, 0)
