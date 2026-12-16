"""Salesforce bookings against the Adventure Schedule, both ways.

Recreation sells its classes and sessions in Salesforce and staffs them on the Adventure Schedule
Outlook calendar. When the two drift apart, either people are signed up for something nobody has
planned staff for, or staff are planned for something nobody can sign up for. This finds both:

- **In Salesforce, not on the calendar**: an offering for a Recreation program with no Adventure
  Schedule entry for the same program within 30 minutes of its start (rules.same_booking). One with
  sign-ups is the urgent kind: people are coming and no one is staffed.
- **On the calendar, not in Salesforce**: an Adventure Schedule *session* with no Salesforce offering.
  Day groups and individual lessons are booked other ways (group reservations, the lesson request
  form), so they aren't expected in Salesforce and aren't listed.

Only days both sources cover are compared. Read-only: the fix is made in Salesforce or Outlook, and
each row links to its record. Ski lessons are matched separately, by totals (skisync).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

import pandas as pd

from . import config as C
from . import rules

COLUMNS = ["kind", "date", "start", "event_id", "title", "program", "booked", "message", "fix"]
SF_ONLY = "In Salesforce, not on the Adventure Schedule"
CAL_ONLY = "On the Adventure Schedule, not in Salesforce"
CALENDAR = "Adventure Schedule"
CHECKED_TYPES = ("session",)  # calendar entries that should have a Salesforce offering


def _rec_codes(ev) -> list[str]:
    return [c for c in rules.codes_of(ev) if c in C.BLOCK_CAP_CODES]


def salesforce_side(events: pd.DataFrame) -> pd.DataFrame:
    act = rules.active(events)
    sf = act[act["source"] == "portal"]
    return sf[sf.apply(lambda r: bool(_rec_codes(r)), axis=1)] if not sf.empty else sf


def calendar_side(events: pd.DataFrame) -> pd.DataFrame:
    act = rules.active(events)
    cal = act[(act["source"] == "outlook") & act["calendar"].str.contains(CALENDAR, regex=False)
              & ~act["all_day"]]
    return cal[cal.apply(lambda r: bool(_rec_codes(r)), axis=1)] if not cal.empty else cal


def _program_name(ev) -> str:
    codes = _rec_codes(ev)
    return C.PROGRAMS[codes[0]]["name"] if codes else ""


def build(events: pd.DataFrame, window: tuple[date | None, date | None] = (None, None)) -> pd.DataFrame:
    """Every mismatch, earliest first. `window` limits the days compared (both ends included)."""
    sf, cal = salesforce_side(events), calendar_side(events)
    if sf.empty or cal.empty:
        return pd.DataFrame(columns=COLUMNS)
    # Compare only the days both sides cover.
    first = max(sf["start"].min().date(), cal["start"].min().date())
    last = min(sf["start"].max().date(), cal["start"].max().date())
    if window[0]:
        first = max(first, window[0])
    if window[1]:
        last = min(last, window[1])
    by_day: dict[date, list[dict]] = defaultdict(list)
    for ev in cal.to_dict("records"):
        by_day[ev["start"].date()].append(ev)
    sf_by_day: dict[date, list[dict]] = defaultdict(list)
    for ev in sf.to_dict("records"):
        sf_by_day[ev["start"].date()].append(ev)

    rows = []
    for ev in sf.to_dict("records"):
        d = ev["start"].date()
        if not (first <= d <= last) or any(rules.same_booking(ev, c) for c in by_day[d]):
            continue
        booked = int(ev["booked"]) if pd.notna(ev["booked"]) else 0
        who = (f"{booked} signed up and no one is planned to staff it" if booked
               else "No sign-ups yet, and nothing on the calendar")
        rows.append({"kind": SF_ONLY, "date": d, "start": ev["start"], "event_id": ev["event_id"],
                     "title": ev["title"], "program": _program_name(ev), "booked": booked,
                     "message": f"{who}.",
                     "fix": ("Add it to the Adventure Schedule with staff, or cancel the offering in Salesforce."
                             if booked else "Add it to the Adventure Schedule, or close the offering in Salesforce.")})
    for ev in cal.to_dict("records"):
        d = ev["start"].date()
        if ev["event_type"] not in CHECKED_TYPES or not (first <= d <= last):
            continue
        if any(rules.same_booking(ev, s) for s in sf_by_day[d]):
            continue
        rows.append({"kind": CAL_ONLY, "date": d, "start": ev["start"], "event_id": ev["event_id"],
                     "title": ev["title"], "program": _program_name(ev), "booked": None,
                     "message": "Staff are planned, but there's no offering in Salesforce for people to sign up.",
                     "fix": "Create the offering in Salesforce, or take it off the calendar if it isn't running."})
    out = pd.DataFrame(rows, columns=COLUMNS)
    if out.empty:
        return out
    # People signed up with no staff first, then by day.
    out["_rank"] = out.apply(lambda r: 0 if r["kind"] == SF_ONLY and r["booked"] else 1, axis=1)
    return out.sort_values(["_rank", "start"], kind="stable").drop(columns="_rank").reset_index(drop=True)


def summary(found: pd.DataFrame) -> dict[str, int]:
    if found.empty:
        return {"sf_only": 0, "sf_only_booked": 0, "cal_only": 0}
    sf = found[found["kind"] == SF_ONLY]
    return {"sf_only": len(sf), "sf_only_booked": int((sf["booked"].fillna(0) > 0).sum()),
            "cal_only": int((found["kind"] == CAL_ONLY).sum())}
