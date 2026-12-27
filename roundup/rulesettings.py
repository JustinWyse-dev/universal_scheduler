"""Rules changed on the Conflicts page (store table `rule_settings`), laid over the rules catalog, and
who may act on a rule and its hits.

The catalog (`roundup/rules_catalog.toml`) holds NAC's defaults. On Conflicts > Rules a rule can be
turned off, made to count as a conflict or a check, or given new numbers:

- `overrides(plans)`: the newest active row per rule, as the dict `catalog.using(...)` lays over the
  catalog (only what differs from it).
- `FIELDS`: how each setting is edited (a plain label, its unit, the kind of input, sensible bounds).
- `GROUPS`: the catalog's sections, in its order.
- Who may do what (narrow on purpose, see "Who may act on what" below): `answers_for`, `may_take_on`
  (I'm on it), `may_clear` / `clear_reasons` (Not a problem), `may_reopen`, `may_approve` and
  `may_change` (the Rules tab); `takes_note` (never a free-text note on a hit about people's time).
- What is yours to decide: `yours` (answers_for on a hit, its programs from `hit_departments`); the rest waits
  on its rule's `decider`. Conflicts' bottom line, the menu's count and To do all count by it.
- `save()` / `reset()` / `review()` / `reopen()` / `approve()` / `withdraw()`: write through the store
  with those checks (and the store's own), every change in the audit log. Pages call these, never the
  store directly, so a button somewhere else can't skip a check.
- `fingerprint()` / `apply_reviews()`: a review keeps a fingerprint of the hit it saw (its bookings, numbers
  and times). When the hit changes, the review no longer applies: the hit is open again, review state
  "changed", and Conflicts says "Changed since it was reviewed".
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta

import pandas as pd

from . import catalog
from . import config as C
from .store import FINE_REASONS, NOTE_MAX, REVIEW_STATES, NotAllowed, can
from .store import columns as store_columns

TABLE = "rule_settings"
LEADERSHIP = "Leadership"
PROGRAM_MANAGER = "Program manager"
# Rules shown but never changed here: Prepare files enforces export_stale itself.
FIXED = {"export_stale": "Prepare files enforces this one when it makes an import file, so it can't be "
                         "changed here."}
GROUPS: dict[str, tuple[str, ...]] = {
    "Programs and time blocks": ("double_booked_program", "bike_sharing", "program_vs_session", "block_capacity",
                                 "time_blocks", "weekdays_only", "oc_groups_by_request"),
    "People": ("staff_double_booked", "weekly_hours", "days_off", "specialist_hours", "on_time_off",
               "outside_availability", "two_departments", "staffable_capacity"),
    "Rooms, vehicles, horses, equipment": ("vehicle_double_booked", "room_double_booked", "room_closed",
                                           "horse_double_booked", "horse_unavailable", "horse_work_limit",
                                           "arena_horse_limit", "equipment_pool", "lodge_turnover"),
    "Volunteers and files": ("volunteer_unfilled", "export_stale"),
    # The ski settings: the Audit, Who could cover and the ski screens read them at call time (skicover, skidays).
    "Ski & Snowboard": ("ski_dv_change", "ski_request_notice", "ski_pref_01", "ski_pref_02", "ski_pref_03"),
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
    ("lodge_turnover", "rooms"): Field("Lodge rooms housekeeping can turn before check-in", "int", "rooms", 1, 200,
                                       help="All the rooms that check out on one day are turned in one window."),
    ("lodge_turnover", "window_hours"): Field("Hours before check-in that housekeeping turns rooms", "int", "hours",
                                              1, 12),
    ("lodge_turnover", "check_in"): Field("Check-in time", "time"),
    ("volunteer_unfilled", "days_out"): Field("Days ahead to flag a lesson still needing volunteers", "int", "days",
                                              0, 14),
    ("export_stale", "max_age_hours"): Field("Oldest source an import file may use", "fixed", "hours"),
    ("ski_dv_change", "hours"): Field("Hours before a Deer Valley lesson when changing its instructor means a call",
                                      "int", "hours", 12, 96),
    ("ski_request_notice", "days"): Field("Days ahead to ask for a lesson to be covered", "int", "days", 1, 30),
    ("ski_pref_01", "max_instructors"): Field("Most instructors for one participant in two weeks", "int",
                                              "instructors", 1, 10),
    ("ski_pref_03", "weekly_equipment_max"): Field("Most equipment lessons for one instructor in a week", "int",
                                                   "lessons", 0, 30, help="0 means no flag."),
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
        if f.kind in LIST_KINDS:
            allowed = set(choices(f.kind))
            return [x for x in dict.fromkeys(list(value)) if x in allowed]
    except (TypeError, ValueError):
        return None
    return None  # "fixed" settings aren't changed here


LIST_KINDS = ("programs", "seasons", "departments", "event_types")


def same(rule_id: str, key: str, value, other) -> bool:
    """Is a setting unchanged? A list of programs, seasons or kinds compares as a set: picking the same ones
    in another order changes nothing."""
    if field(rule_id, key).kind in LIST_KINDS and isinstance(value, (list, tuple)) \
            and isinstance(other, (list, tuple)):
        return set(value) == set(other)
    return value == other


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
            if v is not None and not same(r.id, k, v, r.settings.get(k)):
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
# Who may act on what
# ---------------------------------------------------------------------------
# Narrow on purpose. A decision about a conflict belongs to whoever runs what it is about, and the rules
# catalog already says who that is for each rule (its exception_approver):
#  - a program manager: the program rules, people double-booked or on time off, horses, equipment; and only
#    on its own programs (My programs; every program when none is picked: there is no login in this draft);
#  - Leadership: hours, days off and specialists' hours; and a program manager's rules too, on every program
#    (the owner, Dec 21, 2026: Leadership fixes problems the way a program manager does, and its yes is final);
#  - Lodge & operations: vehicles and rooms (and lodge turnover);
#  - the volunteer team: volunteers still needed. Group reservations runs no rule of its own.
# Leadership may also say any hit is "Not a problem": it answers for the whole schedule. Nobody else clears
# another team's hit, not even as a data slip: a cleared hit stops counting everywhere, the HandsOn Connect
# file's conflict stop included. Any other role that reviews may say "I'm on it" on a check, except on the
# rules about people's time (a person in two places, on time off or outside their hours, their hours, their
# days off, one person in two departments), and those hits take no free-text note: the natural thing to
# type there is a reason for time off, which Roundup never keeps. Reopening follows the same lines: a "Not a
# problem" only by a role that may clear the hit, an "I'm on it" also by a role that may take it on.
PEOPLE_RULES = frozenset({"staff_double_booked", "on_time_off", "weekly_hours", "days_off", "specialist_hours",
                          "outside_availability", "two_departments"})
ROLE_WORDS = {PROGRAM_MANAGER: "a program manager", "Volunteer team": "the volunteer team"}


def _rule(rule):
    return catalog.rule(rule) if isinstance(rule, str) else rule


def rule_departments(rule) -> set[str] | None:
    """The programs (departments) a rule covers; None when it covers every program."""
    r = _rule(rule)
    if r is None or "*" in r.programs:
        return None
    return {C.PROGRAM_DEPARTMENTS.get(code, "") for code in r.programs} - {""}


def answers_for(role: str, rule, departments=(), mine=()) -> bool:
    """Does this role decide this rule's hits? The role the catalog names to approve its exceptions, and a
    program manager only on its own programs: `mine` (My programs; empty = every program) against the
    hit's programs, `departments`. When the hit's programs aren't known, the rule's own programs stand in;
    a rule for every program then belongs to no one program, so only a manager of every program decides.
    Leadership decides a program manager's rules too, on every program (Dec 21, 2026). Changing a rule
    itself stays with the role the catalog names (may_change)."""
    r = _rule(rule)
    if r is None or not role:
        return False
    if role == LEADERSHIP and r.exception_approver == PROGRAM_MANAGER:
        return True
    if r.exception_approver != role:
        return False
    if role == PROGRAM_MANAGER and mine:
        covers = set(departments) if departments else rule_departments(r)
        return bool(covers and covers & set(mine))
    return True


def hit_departments(v, events_by_id: dict, staff: pd.DataFrame | None) -> list[str]:
    """The programs a hit is about: its bookings' departments (soonest booking first), and for a rule about
    people the person's own program too (its manager answers for them). `events_by_id`: event_id -> the event
    as a dict (ui.Context.by_id). Conflicts, the menu's count and To do all ask this (todo.py doesn't import ui)."""
    from . import rules
    ids = v.get("event_ids")
    ids = [] if ids is None or isinstance(ids, (str, float)) else list(ids)
    evs = sorted((events_by_id[i] for i in ids if i in events_by_id), key=lambda e: e["start"])
    depts = [e.get("department") for e in evs]
    if v.get("rule_id") in rules.STAFF_RULES and staff is not None and not staff.empty:
        depts += list(staff.loc[staff["name"] == v.get("subject"), "department"])
    return [d for d in dict.fromkeys(depts) if d and d != C.UNASSIGNED]


def yours(role: str, v, departments=(), mine=()) -> bool:
    """Is this hit the viewer's to decide? Whoever answers for its rule (answers_for): the catalog's exception
    approver, a program manager only on its own programs, and Leadership on a program manager's rules too.
    Conflicts' bottom line, the menu's count and To do count what is yours by this, and the rest is waiting on
    the role that decides it (decider)."""
    return answers_for(role, v.get("rule_id"), departments, mine)


def decider(rule) -> str:
    """The role that decides a rule's hits, as the catalog names it ("Lodge & operations"); "" when it names
    none."""
    r = _rule(rule)
    return r.exception_approver if r is not None else ""


def _about_people(rule) -> bool:
    r = _rule(rule)
    return r is None or r.id in PEOPLE_RULES


def may_take_on(role: str, rule, severity: str, departments=(), mine=()) -> bool:
    """"I'm on it": the role that answers for the rule; for a check, any role that reviews (but a hit about
    people's time only the role that answers for it)."""
    if not can(role, "review"):
        return False
    return answers_for(role, rule, departments, mine) or (severity == "check" and not _about_people(rule))


def may_clear(role: str, rule, severity: str, reason: str = "", departments=(), mine=()) -> bool:
    """"Not a problem", for any reason: only the role that answers for the rule, or Leadership. Another
    role says "I'm on it" (a check) and leaves the clearing to them."""
    return can(role, "review") and (role == LEADERSHIP or answers_for(role, rule, departments, mine))


def takes_note(rule) -> bool:
    """May a review of this rule's hits carry a free-text note? Never on a hit about people's time."""
    return not _about_people(rule)


def clear_reasons(role: str, rule, severity: str, departments=(), mine=()) -> tuple[str, ...]:
    """The reasons this role may give for "Fine as booked" saved as a review, "not a problem" (none: it may not say
    so): store.FINE_REASONS, the three Conflicts offers (owner question 3, Dec 23, 2026)."""
    return tuple(x for x in FINE_REASONS if may_clear(role, rule, severity, x, departments, mine))


def may_reopen(role: str, rule, severity: str, reviewed_by: str = "", departments=(), mine=(),
               state: str = "") -> bool:
    """Reopen a review (`state`: the review's, "in_hand" or "not_a_problem"): whoever could have made it, or
    the role that did. A "Not a problem" only by a role that may clear the hit (Leadership, or the role that
    answers for the rule, on its own programs), never another team. An "I'm on it" also by a role that may
    take it on (any role that reviews, on a check that isn't about people's time). A review keeps only the
    role, and program managers are many (each with their own programs), so for them "the role that did"
    isn't enough: the hit has to be on their programs. A review whose state isn't known counts as "Not a
    problem"."""
    if not can(role, "review"):
        return False
    if role == LEADERSHIP:
        return True
    if state != "in_hand":
        return may_clear(role, rule, severity, "", departments, mine)
    same_role = role == reviewed_by and role != PROGRAM_MANAGER
    return same_role or may_take_on(role, rule, severity, departments, mine)


def may_approve(role: str, rule, departments=(), mine=()) -> bool:
    """Approve (or withdraw) an exception: only the role the catalog names, on what it answers for."""
    return can(role, "overrides") and answers_for(role, rule, departments, mine)


def may_change(role: str, rule, mine=()) -> bool:
    """Change a rule on the Rules tab: the role the catalog names to approve its exceptions. A change
    applies to every program the rule covers, so a program manager changes only a rule whose programs are
    all its own (a rule for every program needs My programs to be every program)."""
    r = _rule(rule)
    if r is None or r.id in FIXED or not can(role, "rules") or r.exception_approver != role:
        return False
    if role == PROGRAM_MANAGER and mine:
        covers = rule_departments(r)
        return covers is not None and covers <= set(mine)
    return True


def who_may_change(rule) -> str:
    """'A program manager for Equestrian' / 'Leadership' (in words, for the read-only caption)."""
    r = _rule(rule)
    if r is None or r.id in FIXED:
        return "Nobody here"
    approver = r.exception_approver or LEADERSHIP
    if approver == PROGRAM_MANAGER:
        covers = rule_departments(r)
        return ("A program manager for every program" if covers is None
                else f"A program manager for {' and '.join(sorted(covers))}")
    return ROLE_WORDS.get(approver, approver)[:1].upper() + ROLE_WORDS.get(approver, approver)[1:]


def change_words(rule) -> str:
    """Who changes a rule, as the Rules tab says it under the rule's sentence: "Program managers change this",
    "Program managers for Equestrian change this", "Leadership changes this", "The volunteer team changes this";
    "" for a rule nobody changes here (FIXED says why)."""
    r = _rule(rule)
    if r is None or r.id in FIXED:
        return ""
    approver = r.exception_approver or LEADERSHIP
    if approver == PROGRAM_MANAGER:
        covers = rule_departments(r)
        return ("Program managers change this" if covers is None
                else f"Program managers for {' and '.join(sorted(covers))} change this")
    words = ROLE_WORDS.get(approver, approver)
    return f"{words[:1].upper()}{words[1:]} changes this"


# ---------------------------------------------------------------------------
# A rule's sentence with its numbers in words (the Rules tab; a box takes a number's place for a role that may
# change it)
# ---------------------------------------------------------------------------
def _and(items: list[str]) -> str:
    items = [x for x in items if x]
    if len(items) < 2:
        return items[0] if items else "none"
    return ", ".join(items[:-1]) + " and " + items[-1]


def setting_words(rule_id: str, key: str, value) -> str:
    """One setting as it reads inside its rule's sentence, its unit left to the sentence: '41', '30 to 40', 'Winter 2,
    Spring 2, Summer 6, Fall 6', '4:00 PM', 'Cycling and Mountain Biking', 'Indoor Arena'."""
    f = field(rule_id, key)
    if f.kind == "range" and isinstance(value, (list, tuple)) and len(value) == 2:
        return f"{value[0]} to {value[1]}"
    if f.kind == "per_season" and isinstance(value, dict):
        return ", ".join(f"{s} {value[s]}" for s in choices("seasons") if s in value)
    if f.kind == "time":
        return _clock(value)
    if isinstance(value, (list, tuple)):
        if f.kind == "programs":
            return _and([C.PROGRAMS[x]["name"] if x in C.PROGRAMS else str(x) for x in value])
        return _and([str(x) for x in value])
    return str(value)


def unit_after(rule_id: str, key: str, value, text: str) -> str:
    """The words after a number in a sentence, with its unit singular for 1 ("fewer than 1 day off", "more than 1
    lesson in a day"): the unit's first appearance within the next three words."""
    f = field(rule_id, key)
    if f.kind != "int" or not f.unit.endswith("s") or value != 1:
        return text
    words = text.split(" ")
    for i, w in enumerate(words[:4]):
        if w == f.unit:
            words[i] = f.unit[:-1]
            break
    return " ".join(words)


def sentence_words(rule_id: str, values: dict | None = None) -> str:
    """The rule's sentence with its numbers in words ("Flag hourly staff booked more than 41 hours in a week."):
    `values` (key -> value) first, else the setting as it runs now. A box's spoken label and the sentence as text."""
    out, before = [], None
    for part in catalog.sentence(rule_id):
        if part.kind == "setting":
            value = (values or {}).get(part.value, catalog.setting(rule_id, part.value))
            out.append(setting_words(rule_id, part.value, value))
            before = (part.value, value)
        else:
            out.append(unit_after(rule_id, *before, part.value) if before else part.value)
            before = None
    return "".join(out)


# ---------------------------------------------------------------------------
# What a new number would do (the Rules tab's preview): that one rule's check over this week, with the number in
# the box and with the saved one
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Preview:
    now: int          # flagged with the rule as saved
    then: int         # flagged with the numbers in the boxes
    one: str          # what one hit is ("person"), and more than one ("people")
    many: str
    when: str = "this week"

    def words(self) -> str:
        """'This would flag 3 more people this week.', '... 2 fewer bookings ...', 'No change this week.'"""
        d = self.then - self.now
        if d == 0:
            return f"No change {self.when}."
        n = abs(d)
        return f"This would flag {n} {'more' if d > 0 else 'fewer'} {self.one if n == 1 else self.many} {self.when}."


# rule id -> (the check in rules.CHECKS that flags it, what it counts: "subject" (each person or horse once),
# "bookings" (each booking once) or "hits", and its words for one and for more than one)
PREVIEW_CHECKS: dict[str, tuple[str, str, str, str]] = {
    "bike_sharing": ("check_bike_sharing", "hits", "overlap", "overlaps"),
    "block_capacity": ("check_block_capacity", "hits", "time block", "time blocks"),
    "weekdays_only": ("check_weekdays_only", "bookings", "booking", "bookings"),
    "weekly_hours": ("check_weekly_hours", "subject", "person", "people"),
    "days_off": ("check_days_off", "subject", "person", "people"),
    "specialist_hours": ("check_specialist_hours", "subject", "program specialist", "program specialists"),
    "staffable_capacity": ("check_staffable_capacity", "bookings", "lesson", "lessons"),
    "horse_work_limit": ("check_horses", "subject", "horse", "horses"),
    "arena_horse_limit": ("check_arena_horse_limit", "bookings", "lesson", "lessons"),
    "lodge_turnover": ("check_lodge_turnover", "hits", "day", "days"),
    "volunteer_unfilled": ("check_volunteer_unfilled", "bookings", "booking", "bookings"),
}
# The ski settings no check in rules.CHECKS reads: what each flags, worked out by skicover's own functions.
PREVIEW_SKI = {"ski_pref_01": ("participant", "participants", "in the next two weeks"),
               "ski_pref_03": ("instructor", "instructors", "this week"),
               "ski_request_notice": ("request", "requests", "this week")}


def _trial(rule_id: str, settings: dict, enabled: bool) -> dict:
    """The rules in effect here with one rule as in its boxes (only what differs from the catalog, as overrides)."""
    r = catalog.rule(rule_id)
    out = dict(catalog.overrides())
    changed = {}
    for k, v in (settings or {}).items():
        v = clean(rule_id, k, v)
        if v is not None and not same(rule_id, k, v, r.settings.get(k)):
            changed[k] = v
    sev = (out.get(rule_id) or {}).get("severity", "")
    if enabled and not changed and not sev:
        out.pop(rule_id, None)
    else:
        out[rule_id] = {"enabled": bool(enabled), "severity": sev, "settings": changed}
    return out


def _count(rule_id: str, found: list, first, last, how: str, starts: dict) -> int:
    """The hits of `rule_id` that touch `first`..`last` (a hit dated then, or with a booking that starts then,
    `starts`: event id -> its day; a weekly hit with no booking of its own, dated on its Monday, when its week is
    this one), counted `how`."""
    from . import rules
    monday = rules.week_start(first)
    kept = []
    for v in found:
        if v.rule_id != rule_id:
            continue
        d = v.date.date() if isinstance(v.date, datetime) else v.date
        if v.event_ids:
            if first <= d <= last or any(first <= starts.get(e, first - timedelta(days=1)) <= last
                                         for e in v.event_ids):
                kept.append(v)
        elif monday <= d <= last and (d >= first or rule_id in rules.WEEKLY_RULES):
            kept.append(v)
    if how == "subject":
        return len({v.subject for v in kept})
    if how == "bookings":
        return len({e for v in kept for e in v.event_ids})
    return len(kept)


def preview(rule_id: str, settings: dict, enabled: bool, *, events: pd.DataFrame, staff: pd.DataFrame,
            resources: pd.DataFrame, plans=None, today=None, ski_rows: pd.DataFrame | None = None,
            coverage: pd.DataFrame | None = None) -> Preview | None:
    """How many this rule flags this week (today to Sunday) with `settings` and `enabled` as in its boxes, against
    the rule as it runs now (catalog.overrides(): the saved change, or NAC's number). Only that one rule's check,
    only over this week's bookings, so it stays quick. None for a rule Roundup can't count ahead (one no check in
    rules.CHECKS or skicover counts, such as the Deer Valley change, which needs the ski sheet's copies)."""
    from . import counts, rules
    if today is None or events is None or catalog.rule(rule_id) is None:
        return None
    first, last = counts.this_week(today)
    if rule_id in PREVIEW_SKI:
        return _preview_ski(rule_id, settings, enabled, events, staff, first, ski_rows, coverage)
    if rule_id not in PREVIEW_CHECKS:
        return None
    name, how, one, many = PREVIEW_CHECKS[rule_id]
    check = next((c for c in rules.CHECKS if c.name == name), None)
    if check is None or (check.plans_only and plans is None):
        return None
    monday = rules.week_start(first)
    if events.empty:
        week = events
    else:
        week = events[(events["end"].dt.date >= monday) & (events["start"].dt.date <= last)]
    starts = dict(zip(week["event_id"], week["start"].dt.date)) if not week.empty else {}

    def flagged(overrides: dict) -> int:
        with catalog.using(overrides):
            if not catalog.state(rule_id)["enabled"]:
                return 0
            given = {"staff": staff, "resources": resources, "plans": plans, "today": first}
            if "summary" in check.reads:
                given["summary"] = rules.staff_week_summary(week, staff, [monday])
            return _count(rule_id, check.live(week, *(given[x] for x in check.reads)), first, last, how, starts)
    return Preview(flagged(catalog.overrides()), flagged(_trial(rule_id, settings, enabled)), one, many)


def _preview_ski(rule_id: str, settings: dict, enabled: bool, events, staff, first, ski_rows, coverage):
    from . import counts, rules, skicover, skidays
    one, many, when = PREVIEW_SKI[rule_id]
    _, last = counts.this_week(first)
    if rule_id == "ski_request_notice":
        if coverage is None or coverage.empty or "day" not in coverage.columns:
            return None
        days = pd.to_datetime(coverage["day"], errors="coerce").dt.date
        found = coverage[(days >= first) & (days <= last)]

        def flagged(overrides: dict) -> int:
            with catalog.using(overrides):
                return len(skicover.short_notice(found))
    else:
        if ski_rows is None or ski_rows.empty:
            return None
        lessons = skidays.lessons(events, ski_rows, staff=staff)

        def flagged(overrides: dict) -> int:
            with catalog.using(overrides):
                if rule_id == "ski_pref_01":
                    return len(skicover.consistency(lessons, first, first + timedelta(days=13)))
                return len(skicover.workload(skicover.week_counts(lessons, rules.week_start(first))))
    return Preview(flagged(catalog.overrides()), flagged(_trial(rule_id, settings, enabled)), one, many, when)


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
         note: str = "", mine=()) -> int | None:
    """Save a rule as changed: the previous change is marked replaced, the new one is active. A change that
    leaves the rule as the catalog has it puts it back to NAC's default instead. Returns the new row id."""
    r = catalog.rule(rule_id)
    if r is None or not may_change(role, r, mine):
        raise NotAllowed(f"{role} can't change the rule “{r.name if r else rule_id}”")
    changed = {}
    for k, v in (settings or {}).items():
        v = clean(rule_id, k, v)
        if v is not None and not same(rule_id, k, v, r.settings.get(k)):
            changed[k] = v
    sev = severity if severity in catalog.SEVERITIES and severity != r.severity else ""
    if enabled and not sev and not changed:
        reset(db, role, rule_id, mine)
        return None
    for row in active_rows(db, rule_id).to_dict("records"):
        db.update(TABLE, int(row["id"]), role, f"Rule “{r.name}”: an earlier change replaced", action="replaced",
                  status="replaced")
    entry = {"enabled": enabled, "severity": sev, "settings": changed}
    return db.add(TABLE, role, f"Changed the rule “{r.name}”: {change_text(rule_id, entry)}", rule_id=rule_id,
                  enabled=int(bool(enabled)), severity=sev, settings=json.dumps(changed, sort_keys=True),
                  note=str(note or "").strip()[:NOTE_MAX], changed_by_role=role, status="active")


def reset(db, role: str, rule_id: str, mine=()) -> int:
    """Back to NAC's default: every active change to the rule is marked reset. Returns how many."""
    r = catalog.rule(rule_id)
    if r is None or not may_change(role, r, mine):
        raise NotAllowed(f"{role} can't change the rule “{r.name if r else rule_id}”")
    n = 0
    for row in active_rows(db, rule_id).to_dict("records"):
        db.update(TABLE, int(row["id"]), role, f"Rule “{r.name}” back to NAC's default", action="reset",
                  status="reset")
        n += 1
    return n


def review(db, role: str, hit: dict, state: str, reason: str = "", note: str = "", departments=(),
           mine=()) -> int:
    """Save a review of one hit ("in_hand": I'm on it; "not_a_problem", with a reason), after the checks
    above. `hit` is a rules row (key, rule_id, rule, severity, date). Returns the new row id."""
    rid, sev = str(hit["rule_id"]), str(hit["severity"])
    ok = (may_take_on(role, rid, sev, departments, mine) if state == "in_hand"
          else state == "not_a_problem" and may_clear(role, rid, sev, reason, departments, mine))
    if not ok:
        what = "take this on" if state == "in_hand" else f"mark “{hit['rule']}” not a problem"
        raise NotAllowed(f"{role} can't {what}" + (f" ({reason})" if reason else ""))
    word = "In hand" if state == "in_hand" else "Not a problem"
    note = str(note or "").strip()[:NOTE_MAX] if takes_note(rid) else ""
    return db.add("reviews", role, f"{word}: {hit['rule']} ({_day(hit)})", **_kept(str(hit["key"]), fingerprint(hit)),
                  rule_id=rid, state=state, reason=reason or "", note=note, reviewed_by_role=role, status="active")


def reopen(db, role: str, hit: dict, severity: str, departments=(), mine=()) -> int:
    """Reopen a hit: its active reviews are marked reopened, only by a role that may reopen every one of
    them (see may_reopen). `severity` is what the hit counts as when it isn't cleared. Returns how many."""
    rid = str(hit["rule_id"])
    rows = [r for r in db.rows("reviews", status="active").to_dict("records")
            if split_key(r.get("violation_key"))[0] == hit["key"]]
    if not all(may_reopen(role, rid, severity, str(r.get("reviewed_by_role") or ""), departments, mine,
                          state=str(r.get("state") or "")) for r in rows):
        raise NotAllowed(f"{role} can't reopen “{hit['rule']}”")
    for r in rows:
        db.update("reviews", int(r["id"]), role, f"Reopened: {hit['rule']} ({_day(hit)})", action="reopened",
                  status="reopened")
    return len(rows)


def approve(db, role: str, hit: dict, departments=(), mine=(), *, reason: str = "") -> int:
    """Approve one conflict as an exception: only the role the catalog names (see may_approve). `reason`: Fine as
    booked's (APPROVE_REASONS), kept with it."""
    if not may_approve(role, hit["rule_id"], departments, mine) or hit["severity"] != "conflict":
        raise NotAllowed(f"{role} can't approve an exception to “{hit['rule']}”")
    why = reason if reason in APPROVE_REASONS else ""
    extra = {"reason": why} if why and "reason" in store_columns("overrides") else {}
    return db.add("overrides", role, f"{'Fine as booked' if why else 'Approved an exception'}: {hit['rule']} "
                                     f"({_day(hit)})" + (f": {why}" if why else ""),
                  violation_key=hit["key"], rule_id=hit["rule_id"], details=str(hit["message"])[:300],
                  approved_by_role=role, status="active", **extra)


# Fine as booked's reasons that approve the hit as an exception, for the role that approves the rule's exceptions
# (it stays listed, under Fine as booked); "The data is wrong", and any reason from a role that may only clear, is a
# review "not a problem" with that reason. Underneath, Roundup records it as it did before (owner question 3).
APPROVE_REASONS = ("Planned this way", "They share it")


def fine_as_booked(db, role: str, hit: dict, reason: str, departments=(), mine=(), note: str = "") -> tuple[str, int]:
    """Fine as booked, with one of store.FINE_REASONS: ("approved", the override's id) where the role approves the
    rule's exceptions and the reason is Planned this way or They share it, else ("cleared", the review's id) as
    review(state="not_a_problem", reason=...). Rights as approve and review."""
    if reason not in FINE_REASONS:
        raise NotAllowed(f"Pick why “{hit['rule']}” is fine as booked")
    if (reason in APPROVE_REASONS and str(hit.get("severity")) == "conflict"
            and may_approve(role, hit["rule_id"], departments, mine)):
        return "approved", approve(db, role, hit, departments, mine, reason=reason)
    return "cleared", review(db, role, hit, "not_a_problem", reason, note, departments, mine)


def withdraw(db, role: str, override_id: int, hit: dict, departments=(), mine=()) -> None:
    """Withdraw an approved exception: only a role that may approve it (see may_approve)."""
    if not may_approve(role, hit["rule_id"], departments, mine):
        raise NotAllowed(f"{role} can't withdraw an exception to “{hit['rule']}”")
    db.update("overrides", int(override_id), role, f"Withdrew the exception: {hit['rule']} ({_day(hit)})",
              action="withdrawn", status="withdrawn")


def _day(hit: dict) -> str:
    return f"{hit['date']:%a %b} {hit['date'].day}"


# ---------------------------------------------------------------------------
# What a review saw: a review of a hit that has changed since no longer applies
# ---------------------------------------------------------------------------
# A hit's key names its rule, day, bookings and subject, but not its numbers: someone's hours can go from
# 43 to 52 in the same week under the same key. So a review also keeps a fingerprint of the hit it saw. The
# store keeps it in reviews.fingerprint; a review saved before that column kept it after the key
# ("<key>|fp=<12 hex>"), and the store moves those into the column when it opens or writes them
# (store._plain_review); split_key() still reads that form. Apply reviews through apply_reviews() (as
# rules.run_all_checks does): rules.apply_reviews on its own matches keys and never sees that a hit changed since.
CHANGED = "changed"   # review_state of a hit whose review saw it otherwise: open again
FP_MARK = "|fp="
_FP = re.compile(r"[0-9a-f]{12}")
# Words that change by themselves as the days pass ("still needs 2 volunteers, in 3 days"): not a change.
_RELATIVE_DAYS = re.compile(r"\b(?:today|tomorrow|in \d+ days?)\b", re.I)


def fingerprint(hit) -> str:
    """A short hash of what a review sees: the hit's rule, bookings, subject and message (its numbers and
    times), leaving out words like "tomorrow" that change on their own."""
    get = hit.get if hasattr(hit, "get") else (lambda k, d=None: getattr(hit, k, d))
    ids = "+".join(sorted(str(i) for i in (get("event_ids") or ())))
    message = " ".join(_RELATIVE_DAYS.sub("", str(get("message") or "")).split())
    text = "|".join((str(get("rule_id") or ""), ids, str(get("subject") or ""), message))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _kept(key: str, fp: str) -> dict:
    """The columns a review's key and fingerprint go in: a `fingerprint` column once the store has one."""
    if "fingerprint" in store_columns("reviews"):
        return {"violation_key": key, "fingerprint": fp}
    return {"violation_key": f"{key}{FP_MARK}{fp}"}


def split_key(stored) -> tuple[str, str]:
    """(the hit's key, the fingerprint kept after it) from a review's violation_key; "" when none was kept
    (a review saved before fingerprints, or a store with a column of its own for them)."""
    text = "" if stored is None or (isinstance(stored, float) and pd.isna(stored)) else str(stored)
    head, mark, tail = text.rpartition(FP_MARK)
    return (head, tail) if mark and _FP.fullmatch(tail) else (text, "")


def apply_reviews(found: pd.DataFrame, reviews: pd.DataFrame | None) -> pd.DataFrame:
    """rules.apply_reviews, except that the newest review of a hit that has changed since it was made (its
    fingerprint differs) no longer applies: the hit counts again, with review_state "changed" and who
    reviewed it and when, so Conflicts can say "Changed since it was reviewed". A review with no fingerprint
    applies as before."""
    from . import rules
    if found.empty or reviews is None or reviews.empty or "violation_key" not in reviews.columns:
        return rules.apply_reviews(found, reviews)
    revs = reviews.copy()
    parts = [split_key(k) for k in revs["violation_key"]]
    revs["violation_key"] = [k for k, _ in parts]
    kept = pd.Series([fp for _, fp in parts], index=revs.index)
    if "fingerprint" in revs.columns:
        own = revs["fingerprint"].fillna("").astype(str)
        kept = own.where(own != "", kept)
    act = revs[revs["status"] == "active"].assign(_fp=kept)
    latest = act.sort_values("id").drop_duplicates("violation_key", keep="last").set_index("violation_key")
    seen = found[found["key"].isin(latest.index)]
    stale = {r["key"] for r in seen.to_dict("records")
             if latest.at[r["key"], "_fp"] and latest.at[r["key"], "_fp"] != fingerprint(r)}
    out = rules.apply_reviews(found, revs[~revs["violation_key"].isin(stale)])
    hit = out["key"].isin(stale) & out["severity"].isin(["conflict", "check"])
    if hit.any():
        out = out.copy()
        keys = out.loc[hit, "key"]
        out.loc[hit, "review_state"] = CHANGED
        out.loc[hit, "review_note"] = keys.map(latest["state"].map(REVIEW_STATES)).fillna("")
        out.loc[hit, "reviewed_by"] = keys.map(latest["reviewed_by_role"]).fillna("")
        out.loc[hit, "reviewed_at"] = keys.map(latest["created_at"]).fillna("").astype(str)
    return out


def time_value(text) -> time:
    try:
        return datetime.strptime(str(text), "%H:%M").time()
    except ValueError:
        return time(16, 0)
