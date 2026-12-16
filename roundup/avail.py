"""Availability that instructors and volunteers send in, and who has (pure; no Streamlit, no database).

- A person ticks the parts of each weekday they can work (config.AVAILABILITY_PARTS: morning, afternoon,
  evening) and the dates they can't. `grid_to_spans()` turns the ticks into hours on each weekday;
  `summary()` says it back in plain words ("Mon, Wed: mornings · Sat: all day · 2 dates off").
- A program manager (or the volunteer team) sends a request: "your availability for Jan 4 – Mar 28,
  due Dec 20" to a program's instructors or to every volunteer. `status_table()` says who has sent
  theirs, who is waiting for approval and who hasn't yet; `progress()` counts them.
- `coverage()` counts how many people are free in each part of each day, for the Team availability page.

Volunteers are counted, never named, on any page other than their own (status_table(names=False)).
Time off never has a reason: none is asked for or kept.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd

from . import config as C
from . import planning

PARTS = list(C.AVAILABILITY_PARTS)
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
STATUS_WORDS = {"approved": "Sent", "proposed": "Waiting for approval", "declined": "Declined: ask again",
                "missing": "Not sent yet", "replaced": "Replaced by a newer one"}
STATUS_ORDER = {"missing": 0, "declined": 1, "proposed": 2, "approved": 3, "replaced": 4}


def _t(text: str) -> time:
    return datetime.strptime(text, "%H:%M").time()


def _mid(part: str) -> time:
    a, b = (_t(x) for x in C.AVAILABILITY_PARTS[part])
    m = (a.hour * 60 + a.minute + b.hour * 60 + b.minute) // 2
    return time(m // 60, m % 60)


# ---------------------------------------------------------------------------
# Ticks <-> hours
# ---------------------------------------------------------------------------
def grid_to_spans(grid: dict[int, set[str]]) -> list[tuple[int, str, str]]:
    """{0: {"Morning", "Afternoon"}} -> [(0, "08:00", "17:00")]: parts next to each other become one span."""
    out = []
    for wd in sorted(grid):
        run: list[str] = []
        for part in PARTS + [None]:
            if part is not None and part in grid[wd]:
                run.append(part)
                continue
            if run:
                out.append((wd, C.AVAILABILITY_PARTS[run[0]][0], C.AVAILABILITY_PARTS[run[-1]][1]))
                run = []
    return out


def spans_to_grid(spans: dict[int, list[tuple[time, time]]]) -> dict[int, set[str]]:
    """Hours on each weekday -> the parts they cover (a part counts when its middle is covered)."""
    grid: dict[int, set[str]] = {wd: set() for wd in range(7)}
    for wd, items in spans.items():
        for part in PARTS:
            m = _mid(part)
            if any(a and b and a <= m < b for a, b in items):
                grid[wd].add(part)
    return grid


def week_spans(plans: planning.Plans, staff_id: str, on: date) -> dict[int, list[tuple[time, time]]] | None:
    """The person's hours on each weekday of the week starting `on` (their regular hours, or a week sent
    for a set period that covers those days). None when nothing is on file. Time off isn't applied."""
    out: dict[int, list[tuple[time, time]]] = {}
    known = False
    pats = planning._approved(plans.availability_patterns)
    for i in range(7):
        d = on + timedelta(days=i)
        sub = planning.period_submission(plans, staff_id, d)
        if sub is not None:
            rows = pats[(planning._sub_col(pats) == sub) & (pats["weekday"].astype(int) == d.weekday())]
            known = True
        else:
            reg = planning._regular(plans, pats)
            reg = reg[reg["staff_id"] == staff_id] if not reg.empty else reg
            if reg.empty:
                continue
            known = True
            rows = reg[(reg["weekday"].astype(int) == d.weekday())
                       & (reg["effective_from"].apply(planning._d) <= d)
                       & reg["effective_to"].apply(lambda x: planning._blank(x) or planning._d(x) >= d)]
        out[d.weekday()] = [(planning._t(r["start_time"]), planning._t(r["end_time"])) for r in rows.to_dict("records")]
    return out if known else None


def summary(grid: dict[int, set[str]], off_days: list[date] | tuple = ()) -> str:
    """'Mon, Tue: mornings · Sat: all day · 2 dates off', or 'Not available' when nothing is ticked."""
    groups: dict[tuple[str, ...], list[str]] = {}
    for wd in range(7):
        parts = tuple(p for p in PARTS if p in grid.get(wd, set()))
        if parts:
            groups.setdefault(parts, []).append(WEEKDAYS[wd][:3])
    bits = []
    for parts, days in groups.items():
        words = "all day" if len(parts) == len(PARTS) else " and ".join(p.lower() + "s" for p in parts)
        bits.append(f"{', '.join(days)}: {words}")
    if off_days:
        n = len(off_days)
        bits.append(f"{n} date{'s' if n != 1 else ''} off")
    return " · ".join(bits) or "Not available"


# ---------------------------------------------------------------------------
# Requests and who has answered
# ---------------------------------------------------------------------------
def audience(staff: pd.DataFrame, req: dict) -> pd.DataFrame:
    """The people a request goes to: its audience's roles, in its program (blank = every program)."""
    roles = C.REQUEST_AUDIENCES.get(req["audience"], ())
    people = staff[staff["role"].isin(roles)]
    dept = str(req.get("department") or "").strip()
    if dept and req["audience"] != "volunteers":
        people = people[people["department"] == dept]
    return people.sort_values("name")


def requests_for(plans: planning.Plans, person: dict, today: date) -> list[dict]:
    """Open requests this person should answer (not yet past their last day), soonest due first."""
    reqs = plans.availability_requests
    if reqs is None or reqs.empty:
        return []
    out = []
    for r in reqs[reqs["status"] == "open"].to_dict("records"):
        if person.get("role") not in C.REQUEST_AUDIENCES.get(r["audience"], ()):
            continue
        dept = str(r.get("department") or "").strip()
        if dept and r["audience"] != "volunteers" and person.get("department") != dept:
            continue
        if planning._d(r["last_day"]) < today:
            continue
        out.append(r)
    return sorted(out, key=lambda r: str(r["due_day"]))


def latest_response(plans: planning.Plans, staff_id: str, request_id: int | None = None) -> dict | None:
    r = plans.availability_responses
    if r is None or r.empty:
        return None
    mine = r[r["staff_id"] == staff_id]
    if request_id is not None:
        mine = mine[pd.to_numeric(mine["request_id"], errors="coerce") == int(request_id)]
    return None if mine.empty else mine.sort_values("id").iloc[-1].to_dict()


def status_table(plans: planning.Plans, staff: pd.DataFrame, req: dict, names: bool = True) -> pd.DataFrame:
    """One row per person the request went to: their answer's status and when they sent it.
    names=False (volunteers on a shared page): the person column holds nothing but a number."""
    rows = []
    for n, p in enumerate(audience(staff, req).to_dict("records"), 1):
        resp = latest_response(plans, p["staff_id"], int(req["id"]))
        key = resp["status"] if resp else "missing"
        sent = pd.Timestamp(resp["created_at"]) if resp and resp.get("created_at") else None
        rows.append({"staff_id": p["staff_id"], "Person": p["name"] if names else f"Volunteer {n}",
                     "Role": p["role"], "status": key, "Status": STATUS_WORDS[key],
                     "Sent": f"{sent:%a %b} {sent.day}" if sent is not None else "",
                     "Availability": (resp.get("details") or "") if resp and names else ""})
    out = pd.DataFrame(rows, columns=["staff_id", "Person", "Role", "status", "Status", "Sent", "Availability"])
    if out.empty:
        return out
    return out.assign(_o=out["status"].map(STATUS_ORDER)).sort_values(["_o", "Person"]).drop(columns="_o")


def progress(table: pd.DataFrame) -> dict[str, int]:
    """{"total", "sent", "waiting", "missing"}: sent = approved; declined counts as missing (ask again)."""
    s = table["status"] if not table.empty else pd.Series(dtype=str)
    return {"total": int(len(s)), "sent": int((s == "approved").sum()), "waiting": int((s == "proposed").sum()),
            "missing": int(s.isin(["missing", "declined"]).sum())}


def due_text(req: dict, today: date) -> str:
    due = planning._d(req["due_day"])
    days = (due - today).days
    when = f"{due:%a %b} {due.day}"
    if days < 0:
        return f"was due {when}"
    return "due today" if days == 0 else ("due tomorrow" if days == 1 else f"due {when}")


def period_text(req: dict) -> str:
    a, b = planning._d(req["first_day"]), planning._d(req["last_day"])
    return f"{a:%b} {a.day} – {b:%b} {b.day}"


# ---------------------------------------------------------------------------
# Coverage: how many are free in each part of each day
# ---------------------------------------------------------------------------
def coverage(plans: planning.Plans, staff_ids: list[str], first: date, last: date) -> pd.DataFrame:
    """Rows: day, part, free (available then), off (time off or not available), unknown (nothing on file)."""
    rows = []
    d = first
    while d <= last:
        for part in PARTS:
            m = _mid(part)
            free = off = unknown = 0
            for sid in staff_ids:
                spans = planning.hours_on(plans, sid, d)
                if spans is None:
                    unknown += 1
                elif any(a and b and a <= m < b for a, b in spans):
                    free += 1
                else:
                    off += 1
            rows.append({"day": d, "part": part, "free": free, "off": off, "unknown": unknown})
        d += timedelta(days=1)
    return pd.DataFrame(rows, columns=["day", "part", "free", "off", "unknown"])
