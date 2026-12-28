"""One best fit on the way from Open needs to Fill this booking (Wave 22a lead).

Open needs names rank_people's first as the best fit; Assign opens Fill this booking with that person picked. Fill,
Details and Home's Fix first (fixes.best_add) used to pass over someone whose adding raised only a check (outside
their weekly hours), so Open needs said "Best fit: Wren G." and Fill put "Best fit" on the third card. A check is said
on the card ("ⓘ Breaks: ... (a check)"), never a reason to move anyone down the one order (owner question 1, Dec 23,
2026: instructors by level first); only a conflict passes someone over.

Invented data only."""
from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from roundup import fixes, needs, planning, skicover
from roundup.views import fill

from .conftest import WED, ev, events, person, resources_df, staff_df


def _week_hours(staff_id: str, start: str, end: str) -> dict:
    """Invented weekly hours on Wednesdays (weekday 2), approved."""
    return {"id": 1, "staff_id": staff_id, "weekday": 2, "start_time": start, "end_time": end,
            "effective_from": "2026-01-01", "effective_to": None, "status": "approved"}


def test_a_check_never_moves_the_best_fit_down_the_one_order():
    """Ash is at work then, so first in the one order, but usually works Wednesday mornings only: adding Ash to the
    2:15 PM group raises a check (outside their weekly hours). Ash stays the best fit, with the check said."""
    staff = staff_df(person("ash", name="Ash Alder"), person("bay", name="Bay Birch"))
    evs = events(
        ev("PB - Test Group", start=f"{WED} 14:15", end=f"{WED} 15:30", notes="NOT STAFFED", event_id="b1"),
        ev("Front desk", start=f"{WED} 13:00", end=f"{WED} 17:00", staff=["ash"], event_type="staff shift",
           event_id="shift", code=""))
    b1 = evs[evs["event_id"] == "b1"].iloc[0].to_dict()
    plans = planning.Plans(availability_patterns=pd.DataFrame([_week_hours("ash", "08:00", "12:00")]))
    ranked = fixes.rank_people(b1, evs, staff, plans)
    assert [p["staff_id"] for p in ranked] == ["ash", "bay"] and ranked[0]["usual"] == needs.USUAL_NO
    fix, new, best = fixes.best_add(b1, evs, staff, resources_df(), plans)
    assert best["staff_id"] == "ash" and not fix.breaks_conflict
    assert not new.empty and set(new["severity"]) == {"check"}  # said beside them, as Fill's card says it


def _gather(monkeypatch, rows: list[dict]) -> list[str]:
    """Fill's picks for invented judged rows, in the one order: the values marked best."""
    monkeypatch.setattr(fill, "_everyone", lambda ctx, evd, need: rows)
    monkeypatch.setattr(fill, "_ordered", lambda ctx, evd, need, everyone, hit: rows)
    monkeypatch.setattr(fill, "_sheet_lesson", lambda ctx, evd: False)
    monkeypatch.setattr(fill, "_judge", lambda ctx, evd, need, found: [dict(c) for c in found])
    monkeypatch.setattr(fixes, "left_out", lambda *a, **k: [])
    monkeypatch.setattr(skicover, "inputs", lambda snap: None)
    ctx = SimpleNamespace(snap=SimpleNamespace(events=None, staff=None), plans=None)
    got = fill._gather(ctx, {"event_id": "b1"}, {"kind": "instructor", "replaces": ""}, "", "")
    return [c["value"] for c in got["picks"] if c["best"]]


def test_fill_marks_the_first_pick_best_unless_it_breaks_a_conflict(monkeypatch):
    rows = [{"value": "ash", "name": "Ash A.", "conflict": False, "breaks": ("Outside the person's weekly hours",)},
            {"value": "bay", "name": "Bay B.", "conflict": False, "breaks": ()},
            {"value": "cy", "name": "Cy C.", "conflict": True, "breaks": ("Double-booked",)}]
    assert _gather(monkeypatch, rows) == ["ash"]  # a check: still the best fit, first, as Open needs says
    rows[0] = {**rows[0], "conflict": True, "breaks": ("Double-booked",)}
    assert _gather(monkeypatch, rows) == ["bay"]  # a conflict: the next in the order
