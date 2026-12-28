"""Sales: what there is room to sell, what to push, and which groups to call.

Plain pandas, so tests can check it without Streamlit. It reads what the snapshot already holds
(Salesforce offerings and group bookings) and, once /refresh-data pulls them, past group bookings
by organization (sources/metabase.load_group_history). Leads are organizations, never people:
nothing here needs participant records.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from . import config as C
from .sources.metabase import group_stage

# What an open spot's staffing says, worded for selling (the Sales page): the chip kinds of views/chips.py, in the
# order every card says them. ✕ is No instructor only; ! needs people; ✓ ready; ? unknown.
NO_INSTRUCTOR, NEED_PEOPLE, UNKNOWN, READY = "no_instructor", "need_people", "staffing_unknown", "ready"
STAFFING_KINDS = (NO_INSTRUCTOR, NEED_PEOPLE, UNKNOWN, READY)
STAFFING_MARKS = {NO_INSTRUCTOR: "✕", NEED_PEOPLE: "!", UNKNOWN: "?", READY: "✓"}
NO_INSTRUCTOR_YET = "No instructor yet: staff it before you push it"
HALF_WORDS = {"AM": "morning", "PM": "afternoon"}

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
# Plain words in the table (a table cell can hold no icon); the page's key gives each its icon.
PUSH, ON_TRACK, ADD = "Push", "On track", "Add a session"


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def upcoming_offerings(events: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Salesforce offerings that still run and start between start and end."""
    o = events[(events["source"] == "portal") & (events["status"] != "cancelled")]
    o = o[(o["start"] >= start) & (o["start"] < end)].copy()
    o["capacity"], o["booked"] = _num(o["capacity"]), _num(o["booked"])
    o["spots_remaining"] = _num(o["spots_remaining"])
    o["waitlisted"] = _num(o.get("waitlisted", pd.Series(index=o.index, dtype=float))).fillna(0)
    return o.sort_values("start")


def open_spots(offerings: pd.DataFrame) -> pd.DataFrame:
    """The offerings with a spot left, soonest first."""
    return offerings[offerings["spots_remaining"].fillna(0) > 0]


def half_day(ts: pd.Timestamp) -> str:
    return "Morning" if ts.hour < 12 else "Afternoon"


def by_class(offerings: pd.DataFrame) -> pd.DataFrame:
    """One row per class on sale: how full it is over the period and what to do about it.

    Push: less than SALES_PUSH_BELOW full with at least SALES_PUSH_MIN_SPOTS spots left (even if a
    busy day has a waitlist: the room is on the other days). Add a session: anyone waitlisted, or at
    least half its sessions full. Otherwise on track."""
    cols = ["program", "title", "sessions", "spots", "booked", "left", "full", "waitlisted", "fill", "advice",
            "next_open", "event_ids"]
    if offerings.empty:
        return pd.DataFrame(columns=cols)
    o = offerings.assign(cap=offerings["capacity"].fillna(0),
                         took=offerings["booked"].fillna(0).clip(lower=0),
                         room=offerings["spots_remaining"].fillna(0).clip(lower=0),
                         is_full=offerings["spots_remaining"].fillna(0) <= 0,
                         wl=offerings["waitlisted"].fillna(0))
    rows = []
    for (program, title), g in o.groupby(["program", "title"], sort=False):
        spots, booked, left = g["cap"].sum(), g["took"].sum(), g["room"].sum()
        full, waitlisted = int(g["is_full"].sum()), int(g["wl"].sum())
        fill = booked / spots if spots else 0.0
        if fill < C.SALES_PUSH_BELOW and left >= C.SALES_PUSH_MIN_SPOTS:
            advice = PUSH
        elif waitlisted or full * 2 >= len(g):
            advice = ADD
        else:
            advice = ON_TRACK
        open_rows = g[g["room"] > 0]
        rows.append({"program": program or g["department"].iloc[0], "title": title, "sessions": len(g),
                     "spots": int(spots), "booked": int(booked), "left": int(left), "full": full,
                     "waitlisted": waitlisted, "fill": round(fill, 3), "advice": advice,
                     "next_open": open_rows["start"].min() if not open_rows.empty else pd.NaT,
                     "event_ids": list(g["event_id"])})
    out = pd.DataFrame(rows, columns=cols)
    order = {PUSH: 0, ADD: 1, ON_TRACK: 2}
    return (out.assign(_o=out["advice"].map(order), _l=-out["left"])
            .sort_values(["_o", "_l", "fill"]).drop(columns=["_o", "_l"]).reset_index(drop=True))


def room_by_half_day(offerings: pd.DataFrame) -> pd.DataFrame:
    """Spots left by weekday and morning or afternoon: where the room is, week after week."""
    o = open_spots(offerings)
    if o.empty:
        return pd.DataFrame(columns=["Day", "Morning", "Afternoon"])
    t = o.assign(Day=o["start"].dt.day_name(), half=o["start"].apply(half_day),
                 left=o["spots_remaining"].clip(lower=0))
    pivot = t.pivot_table(index="Day", columns="half", values="left", aggfunc="sum", fill_value=0)
    pivot = pivot.reindex([d for d in WEEKDAYS if d in pivot.index])
    for half in ("Morning", "Afternoon"):
        if half not in pivot.columns:
            pivot[half] = 0
    return pivot[["Morning", "Afternoon"]].astype(int).reset_index()


def group_followups(events: pd.DataFrame, start: pd.Timestamp) -> pd.DataFrame:
    """Group bookings ahead whose Salesforce stage still needs something from sales, soonest first."""
    g = events[(events["source"] == "group_estimates") & (events["status"] != "cancelled")
               & (events["start"] >= start.normalize())].copy()
    if g.empty:
        return g.assign(stage=pd.Series(dtype=str), step=pd.Series(dtype=str))
    g["stage"] = g["notes"].map(group_stage)
    g["step"] = g["stage"].str.lower().map(C.SALES_STAGE_STEPS)
    return g[g["step"].notna()].sort_values("start")


def booked_groups(events: pd.DataFrame, start: pd.Timestamp) -> set[str]:
    """Names (lowercase) of groups with anything booked from start on."""
    g = events[(events["group_name"].fillna("") != "") & (events["status"] != "cancelled")
               & (events["start"] >= start.normalize())]
    return {n.strip().lower() for n in g["group_name"]}


def group_leads(history: pd.DataFrame, events: pd.DataFrame, today: date) -> pd.DataFrame:
    """Past groups that haven't booked again, the likeliest first.

    Likeliest: came around this time last year, then came most often, then came most recently.
    Groups are matched by name, so a group booked again under a different name still shows."""
    cols = ["group_name", "last_visit", "visits", "programs", "usual_size", "around_now", "why"]
    if history.empty:
        return pd.DataFrame(columns=cols)
    now = pd.Timestamp(today)
    h = history[(history["date"] < now) & (history["date"] >= now - pd.DateOffset(years=C.SALES_LEAD_YEARS))]
    if h.empty:
        return pd.DataFrame(columns=cols)
    a_year_ago = now - pd.DateOffset(years=1)
    season = (a_year_ago - timedelta(days=14), a_year_ago + timedelta(days=C.SALES_LEAD_SEASON_DAYS))
    again = booked_groups(events, now)
    rows = []
    for name, g in h.groupby("group_name"):
        if name.strip().lower() in again:
            continue
        last = g["date"].max()
        top = g["program"].value_counts().index[:2].tolist()
        size = g["people"].dropna().median() if g["people"].notna().any() else None
        around = bool(((g["date"] >= season[0]) & (g["date"] <= season[1])).any())
        visits = int(g["date"].nunique())
        then = g.loc[(g["date"] >= season[0]) & (g["date"] <= season[1]), "date"]
        why = (f"Same time last year ({_month(then.min())})" if around
               else (f"Came {visits} times" if visits > 1 else f"Came in {_month(last)}"))
        rows.append({"group_name": name, "last_visit": last, "visits": visits, "programs": " · ".join(top),
                     "usual_size": int(round(size)) if size else None, "around_now": around, "why": why})
    out = pd.DataFrame(rows, columns=cols)
    if out.empty:
        return out
    return out.sort_values(["around_now", "visits", "last_visit"], ascending=[False, False, False]).reset_index(drop=True)


def returning(history: pd.DataFrame, events: pd.DataFrame, today: date) -> tuple[int, int]:
    """(past groups that have booked again, past groups) over the lead window."""
    if history.empty:
        return 0, 0
    now = pd.Timestamp(today)
    h = history[(history["date"] < now) & (history["date"] >= now - pd.DateOffset(years=C.SALES_LEAD_YEARS))]
    names = {n.strip().lower() for n in h["group_name"]}
    return len(names & booked_groups(events, now)), len(names)


def _month(ts) -> str:
    return f"{pd.Timestamp(ts):%b %Y}" if pd.notna(ts) else ""


def staffing_words(kind: str, label: str = "") -> str:
    """An open spot's staffing in words (no mark): "No instructor yet: staff it before you push it", "Needs 1 more
    staff" (the status's own label, `label`), "Ready", "Staffing unknown"."""
    if kind == NO_INSTRUCTOR:
        return NO_INSTRUCTOR_YET
    if kind == NEED_PEOPLE:
        return label or "Needs people"
    return "Ready" if kind == READY else "Staffing unknown"


def ski_staffing(found: tuple[int, int] | None, half: str) -> tuple[str, str]:
    """(kind, words) for a Salesforce ski lesson offering, from skisync.half_day_lessons' (lessons, with no
    instructor) on the ski sheet that half day ("AM" / "PM"): "Ready: 3 lessons on the ski sheet this morning, each
    with an instructor"; "No instructor yet on 1 of 3 sheet lessons this morning"; "Staffing unknown: the ski sheet
    doesn't reach this day yet" (None) or "Staffing unknown: no lessons on the ski sheet this morning" (0)."""
    word = HALF_WORDS.get(half, "half day")
    if found is None:
        return UNKNOWN, "Staffing unknown: the ski sheet doesn't reach this day yet"
    lessons, short = found
    if not lessons:
        return UNKNOWN, f"Staffing unknown: no lessons on the ski sheet this {word}"
    if short:
        if lessons == 1:
            return NO_INSTRUCTOR, f"No instructor yet on the sheet lesson this {word}"
        return NO_INSTRUCTOR, f"No instructor yet on {short} of {lessons} sheet lessons this {word}"
    if lessons == 1:
        return READY, f"Ready: 1 lesson on the ski sheet this {word}, with an instructor"
    return READY, f"Ready: {lessons} lessons on the ski sheet this {word}, each with an instructor"
