"""Groups: the Big Picture plan against what's reserved, and lodge turnovers.

- **Plan vs reserved, by group**: each group on the Big Picture against the calendar (a Custom Schedule
  or Adventure Schedule booking) and Salesforce's group estimates, matched by name and dates. Head counts
  are compared; people are never named.
- **Plan vs reserved, by night**: lodge rooms the plan needs each night against Program rooms reserved in
  GoMeddo that night. GoMeddo's lodge stays don't name the group, so nights are compared as totals.
- **Lodge turnovers**: rooms checking out each day (housekeeping turns them in the hours before the 4 PM
  check-in), rooms checking in, and the same-day turns, against the housekeeping capacity in the rules catalog
  (rules.turnover_limit, so the board and the lodge_turnover check always agree).
"""
from __future__ import annotations

import re
from datetime import date, timedelta

import pandas as pd

from . import rules

BOOKED, ESTIMATE, NOT_YET = "Booked", "Salesforce estimate only", "Not booked yet"
MATCHES, MORE_PLANNED, MORE_RESERVED = "Matches", "Plan needs more rooms", "More reserved than planned"
GROUP_COLUMNS = ["group", "first_day", "last_day", "kind", "planned_people", "estimate_people", "status",
                 "people_note", "event_ids"]
NIGHT_COLUMNS = ["night", "planned_groups", "planned_rooms", "reserved_rooms", "status"]
TURN_COLUMNS = ["day", "out", "in", "same_day", "capacity", "over", "event_ids"]
_STOP = {"the", "of", "and", "a", "sample", "demo", "group", "groups", "inc", "llc", "program"}


def _words(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", str(name).lower()) if w not in _STOP and len(w) > 1}


def same_group(a: str, b: str) -> bool:
    """Two spellings of one organization: every word of the shorter name is in the longer one."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    small, big = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    return small <= big


def _num(v) -> int | None:
    try:
        return int(float(v)) if str(v).strip() not in ("", "nan", "None") else None
    except (TypeError, ValueError):
        return None


def _days(first: date, last: date) -> pd.Timestamp:
    return pd.Timestamp(last) + pd.Timedelta(days=1)


def plan_frame(plan: pd.DataFrame) -> pd.DataFrame:
    if plan is None or plan.empty:
        return pd.DataFrame(columns=["first_day", "last_day", "group", "kind", "people", "lodge_rooms"])
    out = plan.copy()
    out["first_day"] = pd.to_datetime(out["first_day"]).dt.date
    out["last_day"] = pd.to_datetime(out["last_day"]).dt.date
    out["people"] = out["people"].map(_num)
    out["lodge_rooms"] = out["lodge_rooms"].map(_num)
    return out


def by_group(plan: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """Each planned group: booked on the calendar, a Salesforce estimate only, or not booked yet."""
    p = plan_frame(plan)
    if p.empty:
        return pd.DataFrame(columns=GROUP_COLUMNS)
    act = rules.active(events)
    groups = act[act["event_type"].isin(("overnight group", "day group", "camp")) | (act["group_name"] != "")]
    rows = []
    for g in p.to_dict("records"):
        lo, hi = pd.Timestamp(g["first_day"]), _days(g["first_day"], g["last_day"])
        near = groups[(groups["start"] < hi) & (groups["end"] > lo)]
        mine = near[near.apply(lambda e: same_group(g["group"], e["group_name"] or e["title"]), axis=1)] \
            if not near.empty else near
        est = mine[mine["status"] == "estimate"]
        booked = mine[mine["status"] != "estimate"]
        est_people = int(est["booked"].dropna().max()) if not est.empty and est["booked"].notna().any() else None
        status = BOOKED if not booked.empty else ESTIMATE if not est.empty else NOT_YET
        note = ""
        if g["people"] is not None and est_people is not None and g["people"] != est_people:
            note = f"Plan says {g['people']}, Salesforce's estimate {est_people}"
        rows.append({"group": g["group"], "first_day": g["first_day"], "last_day": g["last_day"], "kind": g["kind"],
                     "planned_people": g["people"], "estimate_people": est_people, "status": status,
                     "people_note": note, "event_ids": list(dict.fromkeys(mine["event_id"]))})
    return pd.DataFrame(rows, columns=GROUP_COLUMNS)


def lodge_stays(events: pd.DataFrame, program_only: bool = True) -> pd.DataFrame:
    act = rules.active(events)
    stays = act[act["event_type"] == "lodge stay"]
    if program_only and not stays.empty:
        stays = stays[stays["title"].str.contains("Program", case=False) & ~stays["title"].str.contains(
            "Non-Program", case=False)]
    return stays


def by_night(plan: pd.DataFrame, events: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    """Lodge rooms the plan needs each night against Program rooms reserved in GoMeddo."""
    p = plan_frame(plan)
    stays = lodge_stays(events)
    rows = []
    d = first
    while d <= last:
        night = pd.Timestamp(d) + pd.Timedelta(hours=20)
        on = p[(p["first_day"] <= d) & (p["last_day"] > d)] if not p.empty else p
        planned = int(on["lodge_rooms"].fillna(0).sum()) if not on.empty else 0
        reserved = len({r for rs in stays[(stays["start"] <= night) & (stays["end"] > night)]["rooms"] for r in rs}) \
            if not stays.empty else 0
        if planned or reserved:
            status = MATCHES if planned == reserved else MORE_PLANNED if planned > reserved else MORE_RESERVED
            rows.append({"night": d, "planned_groups": list(on["group"]) if not on.empty else [],
                         "planned_rooms": planned, "reserved_rooms": reserved, "status": status})
        d += timedelta(days=1)
    return pd.DataFrame(rows, columns=NIGHT_COLUMNS)


def plan_group(plan: pd.DataFrame, night: date) -> str | None:
    """The one group with lodge rooms on the Big Picture plan on `night` (staying from its first day up to, not
    including, its last, as by_night counts nights), or None when no group or more than one is planned then: a
    lodge reservation never names its group, so only one planned group is a safe match."""
    p = plan_frame(plan)
    if p.empty:
        return None
    night = pd.Timestamp(night).date()
    on = p[(p["first_day"] <= night) & (p["last_day"] > night) & (p["lodge_rooms"].fillna(0) > 0)]
    groups = list(dict.fromkeys(str(g).strip() for g in on["group"] if str(g).strip()))
    return groups[0] if len(groups) == 1 else None


def turnovers(events: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    """Each day's lodge rooms out, in and turning the same day, against housekeeping's capacity: the rooms it turns
    in its window before check-in (rules.turnover_limit, the lodge_turnover rule's own number)."""
    cap = rules.turnover_limit()[0]
    stays = lodge_stays(events, program_only=False)
    rows = []
    d = first
    while d <= last:
        out = stays[stays["end"].dt.date == d] if not stays.empty else stays
        came = stays[stays["start"].dt.date == d] if not stays.empty else stays
        rooms_out = {r for rs in out["rooms"] for r in rs}
        rooms_in = {r for rs in came["rooms"] for r in rs}
        rows.append({"day": d, "out": len(rooms_out), "in": len(rooms_in), "same_day": len(rooms_out & rooms_in),
                     "capacity": cap, "over": len(rooms_out) > cap,
                     "event_ids": list(dict.fromkeys(list(out["event_id"]) + list(came["event_id"])))})
        d += timedelta(days=1)
    return pd.DataFrame(rows, columns=TURN_COLUMNS)
