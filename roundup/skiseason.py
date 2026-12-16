"""Ski & Snowboard beyond one day: the season week by week, and the volunteer and CE sheets in numbers.

Pure (no Streamlit); the tabs that show these are in `views/programs.py` (`view_ski`). Counts only:
the volunteer and CE sheets never bring a name in (`sources/ski_extra.py`).
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from . import config as C

AREAS = ("front of house", "back of house")
SHIFT_ORDER = {"AM": 0, "Day": 1, "PM": 2}
WEEK_COLUMNS = ["week", "booked", "spots_left", "lessons", "people", "open", "gap", "sheet_days",
                "vol_needed", "vol_filled", "ce"]


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def season_weeks(sync: pd.DataFrame, vols: pd.DataFrame | None = None, ce: pd.DataFrame | None = None,
                 season: tuple[date, date] = C.SKI_SEASON) -> pd.DataFrame:
    """One row per week of the season (Monday first): Salesforce bookings, the ski sheet's lessons, lessons
    that need an instructor, bookings the sheet doesn't show (gap), volunteer spots and CE trainings."""
    first, last = monday(season[0]), season[1]
    weeks = []
    d = first
    while d <= last:
        weeks.append(d)
        d += timedelta(days=7)
    out = pd.DataFrame({"week": weeks})
    for col in WEEK_COLUMNS[1:]:
        out[col] = 0
    if out.empty:
        return out[WEEK_COLUMNS]
    idx = {w: i for i, w in enumerate(weeks)}

    def add(day, col: str, n) -> None:
        i = idx.get(monday(day))
        if i is not None and n is not None and not pd.isna(n):
            out.at[i, col] += int(n)

    if sync is not None and not sync.empty:
        for r in sync.to_dict("records"):
            add(r["date"], "booked", r["booked"])
            add(r["date"], "spots_left", r["spots_left"])
            if r["on_sheet"]:
                add(r["date"], "lessons", r["lessons"])
                add(r["date"], "people", r["people"])
                add(r["date"], "open", r["open"])
            if r["gap"] is not None and not pd.isna(r["gap"]) and r["gap"] > 0:
                add(r["date"], "gap", r["gap"])
        for day in {r["date"] for r in sync.to_dict("records") if r["on_sheet"]}:
            add(day, "sheet_days", 1)
    if vols is not None and not vols.empty:
        for r in vols.to_dict("records"):
            add(r["date"], "vol_needed", r["needed"])
            add(r["date"], "vol_filled", min(r["filled"], r["needed"]))
    if ce is not None and not ce.empty:
        for day in ce["date"]:
            add(day, "ce", 1)
    return out[WEEK_COLUMNS]


# ---------------------------------------------------------------------------
# Volunteer shifts (counts)
# ---------------------------------------------------------------------------
def in_range(vols: pd.DataFrame | None, first: date, last: date) -> pd.DataFrame:
    if vols is None or vols.empty:
        return pd.DataFrame(columns=["date", "area", "shift", "role", "needed", "filled"])
    return vols[(vols["date"] >= first) & (vols["date"] <= last)]


def totals(vols: pd.DataFrame | None, first: date, last: date) -> dict[str, tuple[int, int]]:
    """{area: (spots filled, spots needed)} between two days; filled never counts past needed."""
    v = in_range(vols, first, last)
    out = {}
    for area in AREAS:
        a = v[v["area"] == area]
        out[area] = (int(a[["filled", "needed"]].min(axis=1).sum()) if not a.empty else 0, int(a["needed"].sum()))
    return out


def short(vols: pd.DataFrame | None, first: date, last: date) -> pd.DataFrame:
    """Shifts with fewer volunteers than they need, soonest first, with how many short."""
    v = in_range(vols, first, last)
    v = v.assign(short=(v["needed"] - v["filled"]).clip(lower=0))
    v = v[v["short"] > 0]
    return v.sort_values(["date", "shift", "area", "role"], key=lambda s: s.map(SHIFT_ORDER) if s.name == "shift"
                         else s).reset_index(drop=True)


def week_grid(vols: pd.DataFrame | None, days: list[date], area: str) -> list[tuple[str, dict[date, tuple[int, int]]]]:
    """Rows for one area's board: ("Role · shift", {day: (filled, needed)}), in a steady order."""
    v = in_range(vols, days[0], days[-1])
    v = v[v["area"] == area]
    rows: dict[str, dict[date, tuple[int, int]]] = {}
    order: dict[str, tuple] = {}
    for r in v.to_dict("records"):
        label = f"{r['role'] or 'Volunteer'} · {r['shift']}"
        order.setdefault(label, (r["role"], SHIFT_ORDER.get(r["shift"], 9)))
        f, n = rows.setdefault(label, {}).get(r["date"], (0, 0))
        rows[label][r["date"]] = (f + int(r["filled"]), n + int(r["needed"]))
    return [(k, rows[k]) for k in sorted(rows, key=order.get)]


def by_month(vols: pd.DataFrame | None, area: str) -> pd.DataFrame:
    """Season by month for one area: shifts, spots needed, filled and short."""
    if vols is None or vols.empty:
        return pd.DataFrame(columns=["month", "shifts", "needed", "filled", "short"])
    v = vols[vols["area"] == area]
    if v.empty:
        return pd.DataFrame(columns=["month", "shifts", "needed", "filled", "short"])
    v = v.assign(month=pd.to_datetime(v["date"]).dt.to_period("M").dt.to_timestamp().dt.date,
                 capped=v[["filled", "needed"]].min(axis=1))
    out = v.groupby("month", as_index=False).agg(shifts=("role", "size"), needed=("needed", "sum"),
                                                 filled=("capped", "sum"))
    out["short"] = out["needed"] - out["filled"]
    return out


# ---------------------------------------------------------------------------
# CE trainings
# ---------------------------------------------------------------------------
def ce_split(ce: pd.DataFrame | None, today: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(coming up, already held), each with spots left where the sheet gives a capacity."""
    if ce is None or ce.empty:
        empty = pd.DataFrame(columns=[*(ce.columns if ce is not None else []), "left"])
        return empty, empty
    ce = ce.assign(left=(ce["capacity"] - ce["signed_up"]))
    return (ce[ce["date"] >= today].reset_index(drop=True),
            ce[ce["date"] < today].sort_values("date", ascending=False).reset_index(drop=True))
