"""Group schedules: every activity a group needs, placed in open time blocks at once.

For each program the group needs, this asks the same question Find a time asks
(`rules.find_availability`). It then places the scarcest needs first, so a program with one open
block gets that block before a flexible one takes it. A group is never in two places at once and does
at most `per_day` activities a day, and a program it does more than once goes on different days where
it can. The finished draft is checked again against every rule, next to everything already on the
calendars.

Nothing is booked: the result is a draft to look over, download and share.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Iterable

import pandas as pd

from . import config as C
from . import rules
from .schema import normalize_events

DRAFT_ID = "draft:"
_PART_TEST: dict[str, Callable[[pd.Timestamp], bool]] = {
    "any": lambda t: True,
    "morning": lambda t: t.hour < 12,
    "afternoon": lambda t: 12 <= t.hour < 17,
    "evening": lambda t: t.hour >= 17,
}
PLACED_COLUMNS = ["date", "block", "start", "end", "code", "program", "part", "status", "staff_free",
                  "staff_needed", "note"]
UNPLACED_COLUMNS = ["code", "program", "part", "missing", "reason"]


@dataclass(frozen=True)
class Need:
    code: str
    count: int = 1
    part: str = "any"


def group_days(first: date, last: date, weekdays_only: bool,
               closed: dict[date, tuple[str, str]] | None = None) -> list[date]:
    """The days a group could come from `first` to `last`: weekdays only when asked, and never a closed day
    (`closed`, as rules.closed_days gives it; None means the red days alone). closed_line says why."""
    shut = rules.closed_days(first, last) if closed is None else closed
    days, d = [], first
    while d <= last:
        if (not weekdays_only or d.weekday() in C.WEEKDAYS) and d not in shut:
            days.append(d)
        d += timedelta(days=1)
    return days


def closed_line(closed: dict[date, tuple[str, str]], days: Iterable[date] | None = None) -> str:
    """The closed days in one sentence a kind, the days `days` holds only when given: "Closed: Fri Dec 25 (Christmas
    Day) and Fri Jan 1 (New Year's Day)." and "Lodge full: Sat Feb 13 (a retreat).", or "" when none."""
    keep = None if days is None else set(days)
    by_kind: dict[str, list[str]] = {}
    for d in sorted(closed):
        if keep is None or d in keep:
            kind, name = closed[d]
            by_kind.setdefault(kind, []).append(f"{d:%a %b} {d.day}" + (f" ({name})" if name else ""))
    out = []
    for kind, said in by_kind.items():
        listed = said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]
        out.append(f"{kind}: {listed}.")
    return " ".join(out)


def preset_dates(preset: dict, start: date, lo: date, hi: date) -> tuple[date, date]:
    """Dates a preset covers from `start`: a weekdays-only week starts on a Monday."""
    d = max(start, lo)
    if preset.get("weekdays_only"):
        if preset.get("days", 1) >= 5:
            d += timedelta(days=(7 - d.weekday()) % 7)
        while d.weekday() not in C.WEEKDAYS:
            d += timedelta(days=1)
    days, last = 0, d
    probe = d
    while days < preset.get("days", 1) and probe <= hi:
        if not preset.get("weekdays_only") or probe.weekday() in C.WEEKDAYS:
            days, last = days + 1, probe
        probe += timedelta(days=1)
    return (min(d, hi), min(last, hi))


def needs_from_preset(preset: dict) -> list[Need]:
    return [Need(code, int(count), part) for code, count, part in preset["needs"] if code in C.PROGRAMS]


def _first_sentence(text: str) -> str:
    text = str(text or "").strip()
    return text.split(". ")[0].rstrip(".") + "." if text else ""


def plan_group(availability: Callable[[str], pd.DataFrame], days: list[date], needs: list[Need],
               per_day: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(placed, unplaced). `availability(code)` is `rules.find_availability` for one program over the
    days (Find a time's answer), so both pages always agree."""
    day_set = set(days)
    options: dict[Need, pd.DataFrame] = {}
    blocked: dict[Need, pd.DataFrame] = {}
    for need in needs:
        a = availability(need.code)
        if a.empty:
            options[need] = blocked[need] = a
            continue
        a = a[a["date"].isin(day_set) & a["start"].apply(_PART_TEST.get(need.part, _PART_TEST["any"]))]
        options[need] = a[a["status"].isin(["Open", "Request only"])].sort_values("start")
        blocked[need] = a[a["status"] == "Blocked"]

    items = [need for need in needs for _ in range(max(0, int(need.count)))]
    # Scarcest first: fewest clean open blocks (no note to check) per time it's needed.
    def clean(n: Need) -> int:
        o = options[n]
        if o.empty:
            return 0
        ok = (o["status"] == "Open") & (o["reasons"].fillna("").eq("") | o["reasons"].fillna("").str.startswith("Joins"))
        return int(ok.sum())
    items.sort(key=lambda n: (clean(n) / max(1, n.count), len(options[n]) / max(1, n.count), n.part == "any"))
    taken: list[dict] = []
    missing: Counter = Counter()
    crowded: set[Need] = set()
    for need in items:
        best, best_score = None, None
        for row in options[need].to_dict("records"):
            mine = [t for t in taken if t["date"] == row["date"]]
            if len(mine) >= per_day:
                crowded.add(need)
                continue
            if any(t["start"] < row["end"] and row["start"] < t["end"] for t in mine):
                crowded.add(need)
                continue
            repeat = sum(t["code"] == need.code for t in mine)
            # A block with a note to check (outside the standard days, a tight turnaround) comes after
            # a clean one; joining a Salesforce offering with room is clean.
            noted = bool(row["reasons"]) and not str(row["reasons"]).startswith("Joins")
            score = (row["status"] != "Open", noted, repeat, len(mine), row["start"])
            if best_score is None or score < best_score:
                best, best_score = row, score
        if best is None:
            missing[need] += 1
            continue
        prog = C.PROGRAMS[need.code]
        note = str(best["reasons"] or "")
        taken.append({"date": best["date"], "block": best["block"], "start": best["start"], "end": best["end"],
                      "code": need.code, "program": prog["name"], "part": need.part, "status": best["status"],
                      "staff_free": best["staff_free"], "staff_needed": best["staff_needed"], "note": note})

    unplaced = []
    for need, n in missing.items():
        prog = C.PROGRAMS[need.code]
        if need in crowded and not options[need].empty:
            reason = (f"Every open {prog['name']} block clashes with the group's other activities or the "
                      f"limit of {per_day} a day. Allow more a day, add a day, or choose another time of day.")
        elif not blocked[need].empty:
            reason = _first_sentence(Counter(blocked[need]["reasons"]).most_common(1)[0][0])
        else:
            reason = f"{prog['name']} has no time blocks that fit {C.DAY_PARTS.get(need.part, need.part).lower()}."
        unplaced.append({"code": need.code, "program": prog["name"], "part": need.part, "missing": n,
                         "reason": reason})
    placed = pd.DataFrame(taken, columns=PLACED_COLUMNS).sort_values("start").reset_index(drop=True)
    return placed, pd.DataFrame(unplaced, columns=UNPLACED_COLUMNS)


def draft_events(placed: pd.DataFrame, group_name: str, booking_type: str, size: int) -> pd.DataFrame:
    """The plan as Roundup events with status Draft (dotted on every page), for checks and downloads."""
    rows = []
    for p in placed.to_dict("records"):
        prog = C.PROGRAMS[p["code"]]
        dept = ("Groups & Military" if booking_type == "overnight group"
                else C.PROGRAM_DEPARTMENTS.get(p["code"], C.UNASSIGNED))
        rows.append({
            "event_id": f"{DRAFT_ID}{p['code']}:{p['start']:%Y%m%d%H%M}", "source": "draft",
            "title": f"{p['code']} - {group_name}", "department": dept, "event_type": booking_type,
            "program": prog["name"], "program_code": p["code"], "start": p["start"], "end": p["end"],
            "all_day": False, "buffer_before_min": prog["before"], "buffer_after_min": prog["after"],
            "location": prog["location"], "rooms": [prog["room"]] if prog["room"] else [], "vehicles": [],
            "equipment": [prog["equipment"]] if prog["equipment"] else [], "staff": [],
            "group_name": group_name, "booked": size, "status": "draft", "parse_confidence": "high",
            "notes": p["note"], "calendar": "Draft group schedule",
        })
    return normalize_events(pd.DataFrame(rows)) if rows else normalize_events(pd.DataFrame(columns=["event_id"]))


def check_draft(events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame,
                drafts: pd.DataFrame) -> pd.DataFrame:
    """Every rule over the calendars plus the draft, judged as if it were booked. Only problems that
    involve the draft come back."""
    if drafts.empty:
        return rules.violations_frame([])
    trial = pd.concat([events, drafts.assign(status="confirmed")], ignore_index=True)
    trial["all_day"] = trial["all_day"].astype(bool)
    trial["manager_approved"] = trial["manager_approved"].astype(bool)
    found = rules.run_all_checks(trial, staff, resources)
    if found.empty:
        return found
    mine = found["event_ids"].apply(lambda ids: any(str(i).startswith(DRAFT_ID) for i in ids))
    return found[mine].reset_index(drop=True)
