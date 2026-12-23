"""Availability that instructors and volunteers send in, and who has (pure; no Streamlit, no database).

- A person ticks the parts of each weekday they can work (config.AVAILABILITY_PARTS: morning, afternoon,
  evening) and the dates they can't. `grid_to_spans()` turns the ticks into hours on each weekday;
  `summary()` says it back in plain words ("Mon, Wed: mornings · Sat: all day · 2 dates off").
- A program manager (or the volunteer team) sends a request: "your availability for Jan 4 – Mar 28,
  due Dec 20" to a program's instructors or to every volunteer. `status_table()` says who has sent
  theirs, who is waiting for approval and who hasn't yet; `progress()` counts them.
- `coverage()` counts how many people are free in each part of each day, for the Team availability page,
  and says who they are.
- `waiting()` counts what is waiting for a planner's yes, by kind, in their programs: the one count
  Home's To do, Team availability, Assignments and the page menu all show (`to_approve()`, `label()`).

Volunteers are counted, never named, on any page other than their own (status_table(names=False)), and
nothing of theirs waits for approval: a volunteer's availability is an offer (store.SELF_APPROVED).
Time off never has a reason: none is asked for or kept.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd

from . import config as C
from . import needs, planning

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
# What a person sends: the hours on file stay exact on every day they didn't change
# ---------------------------------------------------------------------------
def _clock(hhmm: str) -> str:
    """"10:30" -> "10:30 AM" (as rules.fmt_time writes a time)."""
    t = _t(hhmm)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def as_list(spans: dict[int, list[tuple[time, time]]] | None) -> list[tuple[int, str, str]]:
    """week_spans' hours as the store takes them, [(weekday, "HH:MM", "HH:MM")], each day's in order. A span
    missing a start or an end is left out (nothing can be judged against it)."""
    return [(int(wd), f"{a:%H:%M}", f"{b:%H:%M}") for wd in sorted(spans or {})
            for a, b in sorted(x for x in spans[wd] if x[0] is not None and x[1] is not None)]


def changed_days(before: dict[int, set[str]], after: dict[int, set[str]]) -> list[int]:
    """The weekdays whose ticks differ between the grid as it was filled in from what's on file and as sent."""
    return [wd for wd in range(7) if set(before.get(wd, ())) != set(after.get(wd, ()))]


def merge_spans(on_file: dict[int, list[tuple[time, time]]] | None, before: dict[int, set[str]],
                after: dict[int, set[str]]) -> list[tuple[int, str, str]]:
    """The week to send. A day whose ticks weren't changed keeps its hours on file exactly: the grid shows them
    rounded to parts (10:30 AM–6:30 PM ticks only Afternoon), so sending the ticks back would change hours
    nobody touched. A changed day becomes its ticks (grid_to_spans for that day only)."""
    kept = dict.fromkeys(range(7), ())
    for wd, a, b in as_list(on_file):
        kept[wd] = (*kept[wd], (wd, a, b))
    changed = set(changed_days(before, after))
    out: list[tuple[int, str, str]] = []
    for wd in range(7):
        out.extend(grid_to_spans({wd: set(after.get(wd, ()))}) if wd in changed else kept[wd])
    return out


def day_hours(spans: list[tuple[int, str, str]]) -> list[str]:
    """One line per weekday with hours: "Wed 10:30 AM–6:30 PM" (several spans: "Mon 8:00 AM–12:00 PM, 5:00 PM–
    8:00 PM"). The day and its first time are joined by a no-break space."""
    days: dict[int, list[str]] = {}
    for wd, a, b in spans:
        days.setdefault(int(wd), []).append(f"{_clock(a)}–{_clock(b)}")
    return [f"{WEEKDAYS[wd][:3]}\u00a0{', '.join(days[wd])}" for wd in sorted(days)]


def week_summary(spans: list[tuple[int, str, str]], off_days: list[date] | tuple = ()) -> str:
    """summary() for the hours themselves: a day whose hours are exactly some parts says them ("mornings and
    afternoons"); any other day says its hours ("10:30 AM–6:30 PM"). Days that say the same are grouped. 'Not
    available' when there are no hours and no dates off."""
    days: dict[int, list[tuple[str, str]]] = {}
    for wd, a, b in spans:
        days.setdefault(int(wd), []).append((a, b))
    groups: dict[str, list[str]] = {}
    for wd in sorted(days):
        items = sorted(days[wd])
        parts = [p for p in PARTS if any(a <= C.AVAILABILITY_PARTS[p][0] and C.AVAILABILITY_PARTS[p][1] <= b
                                         for a, b in items)]
        exact = parts and [(a, b) for _, a, b in grid_to_spans({wd: set(parts)})] == items
        words = (("all day" if len(parts) == len(PARTS) else " and ".join(p.lower() + "s" for p in parts))
                 if exact else ", ".join(f"{_clock(a)}–{_clock(b)}" for a, b in items))
        groups.setdefault(words, []).append(WEEKDAYS[wd][:3])
    bits = [f"{', '.join(found)}: {words}" for words, found in groups.items()]
    if off_days:
        n = len(off_days)
        bits.append(f"{n} date{'s' if n != 1 else ''} off")
    return " · ".join(bits) or "Not available"


def outside_hours(events: pd.DataFrame, staff_id: str, spans: list[tuple[int, str, str]], days,
                  off_days, first: date, last: date) -> pd.DataFrame:
    """What the person is booked on from `first` to `last` (both included) that the availability being sent
    wouldn't cover: on a date they say they can't make, anything timed; on a weekday whose hours change (`days`),
    a booking the new hours don't hold, as the weekly-hours check (rules.check_availability) would flag it once
    they count. Shifts are the working time itself, so only a date off flags one. Nothing cancelled, nothing
    all-day. Soonest first."""
    cols = list(events.columns) if events is not None else []
    if events is None or events.empty:
        return pd.DataFrame(columns=cols)
    off = set(off_days or ())
    days = set(days or ())
    if not (off or days):
        return events.iloc[0:0]
    ev = events[(events["start"] >= pd.Timestamp(first)) & (events["start"] < pd.Timestamp(last) + pd.Timedelta(days=1))]
    if ev.empty:
        return ev
    ev = ev[planning.on_mask(ev, staff_id) & (ev["status"] != "cancelled") & ~ev["all_day"].astype(bool)
            & (ev["event_type"] != "time off")]
    hours: dict[int, list[tuple[time, time]]] = {}
    for wd, a, b in spans:
        hours.setdefault(int(wd), []).append((_t(a), _t(b)))
    keep = []
    for idx, e in zip(ev.index, ev.to_dict("records")):
        start, end = pd.Timestamp(e["start"]), pd.Timestamp(e["end"])
        if start.date() in off:
            keep.append(idx)
        elif start.weekday() in days and e["event_type"] not in C.SHIFT_LIKE_TYPES and not any(
                a <= start.time() and end.time() <= b for a, b in hours.get(start.weekday(), ())):
            keep.append(idx)
    return ev.loc[keep].sort_values(["start", "title"])


def with_regular_week(plans: planning.Plans, staff_ids, on: date) -> list[str]:
    """Who of `staff_ids` (in that order) has regular weekly hours on file that haven't ended by `on`: approved,
    and not a week sent for a set period (an answer to a request covers only its dates)."""
    pats = planning._approved(plans.availability_patterns)
    if pats.empty:
        return []
    reg = planning._regular(plans, pats)
    if reg.empty:
        return []
    live = reg[reg["effective_to"].apply(lambda x: planning._blank(x) or planning._d(x) >= on).astype(bool)]
    have = set(live["staff_id"].astype(str))
    return [s for s in staff_ids if str(s) in have]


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
    """"Jan 11 – Feb 7". A month and its day stay on one line (a no-break space), so a narrow row never ends
    on "Feb" with the 7 alone under it."""
    a, b = planning._d(req["first_day"]), planning._d(req["last_day"])
    return f"{a:%b}\u00a0{a.day} – {b:%b}\u00a0{b.day}"


# ---------------------------------------------------------------------------
# What waits for a planner's yes: one count for To do, Team availability, Assignments and the menu
# ---------------------------------------------------------------------------
APPROVALS = ("answers", "time_off", "hours")  # approved or declined on Team availability > To approve
KINDS = (*APPROVALS, "drafts", "cover", "pickups")
NOUNS = {"answers": ("availability answer", "availability answers"),
         "time_off": ("time-off request", "time-off requests"),
         "hours": ("change to hours", "changes to hours"),
         "drafts": ("draft to publish", "drafts to publish"),
         "cover": ("shift to cover", "shifts to cover"),
         "pickups": ("shift pickup", "shift pickups")}


def _plural(n: int, kind: str) -> str:
    one, many = NOUNS[kind]
    return f"{n} {one if n == 1 else many}"


def team(staff: pd.DataFrame, programs=()) -> set[str] | None:
    """The people in these programs (by their department), or None for everyone when no program is picked.

    It is also who a planner may approve: a program manager approves their own programs' people; with no
    programs picked (or as Leadership, whose programs are every program) anyone."""
    progs = [p for p in (programs or ()) if p]
    if not progs:
        return None
    return set(staff.loc[staff["department"].isin(progs), "staff_id"]) if not staff.empty else set()


def may_approve(staff_id: str, people: set[str] | None) -> bool:
    """Is this person one of `people` (team(); None: anyone)?"""
    return people is None or str(staff_id) in people


def asking(staff: pd.DataFrame, programs=()) -> set[str]:
    """Whose availability can wait for a planner's yes: the staff in these programs, or everyone on the staff
    list when none are picked. Never a volunteer: theirs needs nobody's yes (store.SELF_APPROVED), so To approve
    lists staff only. Someone no longer on the staff list is on no page to approve, so isn't counted either."""
    workers = staff[staff["role"] != "volunteer"] if not staff.empty else staff
    found = team(workers, programs)
    if found is None:
        found = set(workers["staff_id"]) if not workers.empty else set()
    return found


def scope(events: pd.DataFrame, staff: pd.DataFrame, programs=()) -> pd.DataFrame:
    """A program manager's events: in their programs, or with one of their people on it (the same rule as
    ui.View.scope). Every event when no program is picked."""
    people = team(staff, programs)
    if people is None or events is None or events.empty:
        return events
    return events[events["department"].isin(list(programs))
                  | events["staff"].apply(lambda s: bool(people & set(s))).astype(bool)]


def _lone(df: pd.DataFrame | None) -> pd.DataFrame:
    """Proposed rows asked for one at a time (a row that came with a sent week is approved with the week)."""
    if df is None or df.empty:
        return pd.DataFrame()
    df = df[df["status"] == "proposed"]
    if "submission_id" in df.columns:
        df = df[df["submission_id"].fillna("").astype(str) == ""]
    return df


def pending(plans: planning.Plans, staff_ids: set[str] | None = None) -> dict[str, list[tuple[str, dict]]]:
    """Availability waiting for approval, by kind, each as (store table, row), oldest first: "answers"
    (weeks sent in, availability_responses), "time_off" (a day off asked for on its own) and "hours"
    (weekly hours, or an extra working day, asked for on its own). Only `staff_ids`' (None: everyone's)."""
    out: dict[str, list[tuple[str, dict]]] = {k: [] for k in APPROVALS}
    r = plans.availability_responses
    if r is not None and not r.empty:
        r = r[r["status"] == "proposed"]
        if staff_ids is not None:
            r = r[r["staff_id"].isin(staff_ids)]
        out["answers"] = [("availability_responses", x) for x in r.sort_values("id").to_dict("records")]
    for table in ("availability_patterns", "availability_exceptions"):
        df = _lone(getattr(plans, table))
        if staff_ids is not None and not df.empty:
            df = df[df["staff_id"].isin(staff_ids)]
        for x in (df.sort_values("id").to_dict("records") if not df.empty else []):
            off = table == "availability_exceptions" and x.get("kind") == "off"
            out["time_off" if off else "hours"].append((table, x))
    return out


def one_at_a_time(found: dict) -> list[tuple[str, dict]]:
    """The hours and time off asked for one at a time, as the store lists them: weekly hours first, then
    days (time off and extra days), oldest first."""
    rows = [*found.get("hours", []), *found.get("time_off", [])]
    return sorted(rows, key=lambda x: (x[0] != "availability_patterns", int(x[1]["id"])))


def drafts(plans: planning.Plans, events: pd.DataFrame, today: date | None = None,
           stale=()) -> list[tuple[str, dict]]:
    """Drafts to publish on these events (assignments and duties), from `today` on (None: any day), soonest
    first, each as (store table, row with the event's "event_id" and "start"). A move left out because the
    booking's time changed in its source (an id in `stale`, planning.stale_moves) isn't one."""
    if events is None or events.empty:
        return []
    starts = dict(zip(events["event_id"], events["start"]))
    stale = {int(x) for x in stale}
    out = []
    a = plans.assignments
    if a is not None and not a.empty:
        for r in a[a["status"] == "draft"].sort_values("id").to_dict("records"):
            if r["event_id"] in starts and int(r["id"]) not in stale:
                out.append(("assignments", {**r, "start": starts[r["event_id"]]}))
    d = plans.duties
    if d is not None and not d.empty:
        for r in d[d["status"] == "draft"].sort_values("id").to_dict("records"):
            eid = f"duty-{int(r['id'])}"
            if eid in starts:
                out.append(("duties", {**r, "event_id": eid, "start": starts[eid]}))
    if today is not None:
        out = [x for x in out if pd.Timestamp(x[1]["start"]).date() >= today]
    return sorted(out, key=lambda x: pd.Timestamp(x[1]["start"]))


COVER_NEEDS = ("instructor", "staff")  # what a staff member's "can't make it" can leave a booking needing


def cover(plans: planning.Plans, events: pd.DataFrame, now: datetime, *, volunteer_ids=frozenset(),
          volunteers: bool = False, event_ids: set[str] | None = None,
          staff_ids: set[str] | None = None) -> list[tuple[dict, dict]]:
    """Shifts someone said they can't make ("Can't make it") that haven't started and that nobody else has
    been put on since (an assignment, or on a Roundup duty its own row naming someone else now): (the answer,
    the event) pairs, oldest answer first. `events` is the whole schedule, with the plans in it (planning.merge).

    A staff member's answer is there only while the booking still needs an instructor or staff (COVER_NEEDS, as
    needs.needs_of reads the merged booking): one with others still on it (a group two teach) needs nobody, and
    one covered since needs nobody whenever the store stamped the cover, even before the answer (a clock that was
    ahead). A draft cover counts where the schedule holds drafts, as a planner's does.

    A planner's are the ones on their events (`event_ids`) or about their people (`staff_ids`); None:
    every one. `volunteers` gives the volunteer team's instead: a volunteer who can't make it (never named)."""
    found = planning.declines(plans)
    if found.empty or events is None or events.empty:
        return []
    asked = set(found["event_id"].astype(str))
    by_id = {e["event_id"]: e for e in events[events["event_id"].isin(asked)].to_dict("records")}
    vols = set(volunteer_ids)
    a = plans.assignments
    out = []
    for r in found.to_dict("records"):
        eid, sid = str(r["event_id"]), str(r["staff_id"])
        ev = by_id.get(eid)
        if ev is None or pd.Timestamp(ev["start"]) < pd.Timestamp(now) or (sid in vols) != volunteers:
            continue
        mine = (event_ids is None or eid in event_ids) or (staff_ids is None or sid in staff_ids)
        if not volunteers and not mine:
            continue
        if not volunteers and not any(kind in COVER_NEEDS for kind, _, _ in needs.needs_of(ev)):
            continue
        if a is not None and not a.empty:
            later = a[(a["event_id"] == eid) & (a["kind"] == "staff") & (a["value"] != sid)
                      & a["status"].isin(["draft", "published"])
                      & (a["created_at"].astype(str) >= str(r.get("created_at") or ""))]
            if not later.empty:
                continue
        if _duty_restaffed(plans, eid, sid):
            continue
        out.append((r, ev))
    return out


def _duty_restaffed(plans: planning.Plans, event_id: str, staff_id: str) -> bool:
    """A Roundup duty whose own row named this person names someone else now: that someone was put on the duty
    itself in their place (an offer picked up, or a change published on Assignments), the way a duty gets a new
    person. Someone added beside the duty's person by an assignment was never the one its row names, so their
    "can't make it" still waits for a planner."""
    d = plans.duties
    if not str(event_id).startswith("duty-") or d is None or d.empty:
        return False
    row = d[d["id"].astype(str) == str(event_id)[5:]]
    if row.empty or planning.blank(row.iloc[0]["staff_id"]) or str(row.iloc[0]["staff_id"]) == str(staff_id):
        return False
    a = plans.assignments
    beside = (a is not None and not a.empty
              and bool(((a["event_id"] == event_id) & (a["kind"] == "staff") & (a["value"] == staff_id)
                        & a["status"].isin(["draft", "published"])).any()))
    return not beside


def waiting(plans: planning.Plans, staff: pd.DataFrame, programs=(), *, events: pd.DataFrame | None = None,
            now: datetime | None = None, stale=(), volunteer_ids=None) -> dict[str, list]:
    """Everything waiting for a planner's yes, by kind (KINDS), in `programs` (their people and their
    events; every program when none are given, as for Leadership):

    - "answers", "time_off", "hours": availability sent in and waiting for approval (pending()), staff's only
      (asking(): a volunteer's needs no approval). Their sum, to_approve(), is the number on To do, Team
      availability, Assignments and the page menu, and the rows To approve lists for the same programs.
    - "drafts": drafts to publish from `now`'s day on; "cover": shifts someone can't make that need
      someone else. Both need the merged schedule (`events`) and `now`; without them they're empty.
    - "pickups": always empty. A shift offered to people goes to the first who picks it up
      (store.take_offer), so a pickup never waits for a planner.

    What a role may do about them (approve, publish) is the caller's business: store.RIGHTS."""
    people = team(staff, programs)
    found: dict[str, list] = {k: [] for k in KINDS}
    found.update(pending(plans, asking(staff, programs)))
    if events is not None and now is not None and not events.empty:
        mine = scope(events, staff, programs)
        found["drafts"] = drafts(plans, mine, now.date() if isinstance(now, datetime) else now, stale)
        vols = (set(staff.loc[staff["role"] == "volunteer", "staff_id"]) if volunteer_ids is None and not staff.empty
                else set(volunteer_ids or ()))
        found["cover"] = cover(plans, events, now, volunteer_ids=vols, staff_ids=people,
                               event_ids=None if people is None else set(mine["event_id"]))
    return found


_MEMO = "_rb_waiting"  # on the context: {(now, programs): (plans, snap, found)}


def waiting_for(ctx, now: datetime | None = None) -> dict[str, list]:
    """waiting() for the current "View as" role (a ui.Context): their programs (ctx.view.programs: a
    program manager's My programs, every program for anyone else) and the schedule as they see it.
    Without `now` only the approvals are worked out (enough for the menu's number).

    Worked out once per context and `now`: the menu's number, Home's tile, its rail and To do share it. It
    is kept on the context object with the plans and snapshot it read, and worked out again if either is
    replaced (never for an object that can't hold it)."""
    memo = getattr(ctx, "__dict__", None)
    key = (now, tuple(ctx.view.programs or ()))
    kept = memo.get(_MEMO, {}).get(key) if memo is not None else None
    if kept is not None and kept[0] is ctx.plans and kept[1] is ctx.snap:
        return {k: list(v) for k, v in kept[2].items()}
    found = _waiting_for(ctx, now)
    if memo is not None:
        memo.setdefault(_MEMO, {})[key] = (ctx.plans, ctx.snap, found)
    return {k: list(v) for k, v in found.items()}


def _waiting_for(ctx, now: datetime | None) -> dict[str, list]:
    plans, staff = ctx.plans, ctx.snap.staff
    if now is None:
        return waiting(plans, staff, ctx.view.programs)
    a = plans.assignments
    moves = a is not None and not a.empty and bool((a["kind"] == planning.MOVE).any())
    stale = {m["id"] for m in getattr(ctx, "stale_moves", [])} if moves else set()
    return waiting(plans, staff, ctx.view.programs, events=ctx.snap.events, now=now, stale=stale,
                   volunteer_ids=getattr(ctx, "volunteer_ids", None))


def counts(found: dict) -> dict[str, int]:
    return {k: len(found.get(k, ())) for k in KINDS}


def to_approve(found: dict) -> int:
    """Availability answers, time off and hours waiting for approval: the number To do, Team availability,
    Assignments and the page menu show."""
    return sum(len(found.get(k, ())) for k in APPROVALS)


def phrase(found: dict, kinds=APPROVALS) -> str:
    """'1 availability answer, 2 time-off requests and 1 change to hours' (only the kinds there are)."""
    bits = [_plural(len(found[k]), k) for k in kinds if found.get(k)]
    if len(bits) < 2:
        return "".join(bits)
    return ", ".join(bits[:-1]) + " and " + bits[-1]


def label(found: dict, tail: str = "to approve") -> str:
    """'1 availability answer to approve', or for several kinds the total first: '3 to approve: 1
    availability answer, 1 time-off request and 1 change to hours'. '' when nothing is waiting."""
    n = to_approve(found)
    if not n:
        return ""
    if sum(1 for k in APPROVALS if found.get(k)) == 1:
        return f"{phrase(found)} {tail}"
    return f"{n} {tail}: {phrase(found)}"


# ---------------------------------------------------------------------------
# Coverage: how many are free in each part of each day
# ---------------------------------------------------------------------------
def coverage(plans: planning.Plans, staff_ids: list[str], first: date, last: date) -> pd.DataFrame:
    """Rows: day, part, free (available then), off (time off or not available), unknown (nothing on file),
    and who: free_ids and unknown_ids (staff ids, in the order given; a page names them only for staff)."""
    rows = []
    d = first
    while d <= last:
        for part in PARTS:
            m = _mid(part)
            free: list[str] = []
            unknown: list[str] = []
            off = 0
            for sid in staff_ids:
                spans = planning.hours_on(plans, sid, d)
                if spans is None:
                    unknown.append(sid)
                elif any(a and b and a <= m < b for a, b in spans):
                    free.append(sid)
                else:
                    off += 1
            rows.append({"day": d, "part": part, "free": len(free), "off": off, "unknown": len(unknown),
                         "free_ids": free, "unknown_ids": unknown})
        d += timedelta(days=1)
    return pd.DataFrame(rows, columns=["day", "part", "free", "off", "unknown", "free_ids", "unknown_ids"])
