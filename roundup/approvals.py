"""Approvals in context: what a yes does, a suggested answer, and which are clear (pure; no Streamlit, no store).

Team availability's To approve, and Home's To approve, list what waits for a planner's yes (avail.waiting: the
one count the menu, Home and the page show). For each item this module says:

- `effect_of` / `effect`: what approving it leaves uncovered. Time off over a lesson only that person teaches:
  "Leaves Archery · Morning Group, Thu 12:45 PM, without an instructor"; over a shift or a duty: "Leaves Intern
  Support Shift, Thu 2:15 PM, one staff short". Weekly hours or a week sent that the person's bookings wouldn't
  fit: "Leaves …, Tue 9:00 AM, outside their new hours". Then notes that need nobody: "2 others off that day" (in
  the same program), "Fewer hours than their usual week: Tue and Thu afternoons".
- `suggestion`: ("clear", "Fine to approve: nothing else needs them") when nothing is left uncovered, else
  ("cover", "Approve, then find cover").
- `clear_ones`: the items whose suggestion is clear, which "Approve the N that are clear" approves at once.

The bookings a person is on are booked_in's (views/assign.py), read the same way here: whatever they're on in
that time (planning.on_mask), cancelled ones, time off and day banners left out. Whether a lesson would be left
without an instructor is the away mark's own answer (away.py, needs.needs_of) with the person marked away.

Never a reason for time off: none is kept, so none can be said. Volunteers never wait here (avail.asking).
Tests: tests/test_approvals_context.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import pandas as pd

from . import avail, away, needs, planning, rules, words
from . import config as C

# To approve's groups, in the order the page lists them, with their headings ("Time off · 2").
GROUPS = (("answers", "Availability answers"), ("hours", "Hours to approve"), ("time_off", "Time off"))
HEADINGS = dict(GROUPS)
CLEAR, COVER = "clear", "cover"
SUGGESTIONS = {CLEAR: "Fine to approve: nothing else needs them", COVER: "Approve, then find cover"}
LOOK_AHEAD_DAYS = 28  # how far ahead new weekly hours are checked against the person's bookings
DUTY_TYPES = (*C.SHIFT_LIKE_TYPES, "duty")  # working time itself: time off over one leaves it a person short
WEEKDAYS = avail.WEEKDAYS


@dataclass(frozen=True)
class Item:
    """One thing waiting for a yes: its kind (avail.APPROVALS), store table and row."""
    kind: str
    table: str
    row: dict = field(hash=False, compare=False)

    @property
    def id(self) -> tuple[str, int]:
        return self.table, int(self.row["id"])

    @property
    def staff_id(self) -> str:
        return str(self.row.get("staff_id") or "")


@dataclass
class Effect:
    """What a yes does: `uncovered` lines (each a booking left short, in `event_ids`' order) and `notes` that need
    nobody (others off that day, fewer hours)."""
    uncovered: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    event_ids: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        return [*self.uncovered, *self.notes]


# ---------------------------------------------------------------------------
# The items, grouped
# ---------------------------------------------------------------------------
def items(found: dict) -> list[Item]:
    """avail.waiting's approvals as Items, in GROUPS order, each group oldest first (as avail.pending gives it)."""
    return [Item(kind, table, row) for kind, _ in GROUPS for table, row in found.get(kind, ())]


def week_day(item: Item, today: date) -> date:
    """The day whose week an item's row shows (assistant.week_line): its day off, or the day its hours start, never
    one gone by (today then)."""
    r = item.row
    raw = r.get("day") if item.table == "availability_exceptions" else r.get("effective_from")
    try:
        day = planning._d(raw)
    except (TypeError, ValueError):
        return today
    return day if day is not None and day > today else today


def heading(kind: str, n: int) -> str:
    """'Time off · 2', 'Availability answers · 1', 'Hours to approve · 1'."""
    return f"{HEADINGS[kind]} · {n}"


def grouped(found: dict) -> list[tuple[str, str, list[Item]]]:
    """(kind, heading, items) for each group with something in it, in GROUPS order. Their items together are
    avail.to_approve(found)."""
    out = []
    for kind, _ in GROUPS:
        found_kind = [Item(kind, t, r) for t, r in found.get(kind, ())]
        if found_kind:
            out.append((kind, heading(kind, len(found_kind)), found_kind))
    return out


# ---------------------------------------------------------------------------
# What each one is, in words (never a reason)
# ---------------------------------------------------------------------------
def _day(d: date) -> str:
    return f"{d:%a %b} {d.day}"


def _clock(text) -> str:
    t = planning._t(text)
    return rules.fmt_time(t) if t else ""


def _span(row: dict) -> str:
    a, b = _clock(row.get("start_time")), _clock(row.get("end_time"))
    return f"{a}–{b}" if a and b else ""


def _period(row: dict) -> str:
    a = planning._d(row["effective_from"])
    if planning._blank(row.get("effective_to")):
        return f"from {_day(a)}"
    b = planning._d(row["effective_to"])
    return f"{a:%b} {a.day} – {b:%b} {b.day}"


def what(item: Item) -> str:
    """The item in words, with no name: "Time off, Thu Dec 24" (", 1:00 PM–3:00 PM" for part of a day), "An extra
    working day, Sat Jan 16, 8:00 AM–12:00 PM", "Weekly hours: Tuesdays, 8:00 AM–12:00 PM, from Mon Jan 4",
    "Availability, Jan 4 – Feb 7: Mon: mornings". Never a reason (none is kept)."""
    r = item.row
    if item.table == "availability_responses":
        details = str(r.get("details") or "").strip()
        head = "No change to availability" if r.get("kind") == "no_change" else "Availability"
        return f"{head}, {_period(r)}" + (f": {details}" if details and r.get("kind") != "no_change" else "")
    if item.table == "availability_patterns":
        return (f"Weekly hours: {WEEKDAYS[int(r['weekday'])]}s, {_span(r)}, from "
                f"{_day(planning._d(r['effective_from']))}")
    d = planning._d(r["day"])
    span = _span(r)
    head = "Time off" if r.get("kind") == "off" else "An extra working day"
    return f"{head}, {_day(d)}" + (f", {span}" if span else "")


def said(item: Item, who: str) -> str:
    """Whose and which day, for the line that says it was approved: "Sky L.'s time off, Thu Dec 24", "Emery P.'s
    availability, Jan 4 – Feb 7", "Avery C.'s weekly hours: Tuesdays, …". Never a reason."""
    text = what(item)
    if item.table == "availability_responses":
        text = text.split(": ", 1)[0]  # the period, not the hours (they're on the page)
    lead = text[:1].lower() + text[1:]
    if lead.startswith("an extra"):
        lead = lead[3:]
    elif lead.startswith("no change"):
        lead = "answer: " + lead
    return f"{who}'s {lead}"


# ---------------------------------------------------------------------------
# What a yes does
# ---------------------------------------------------------------------------
def _when(ev) -> str:
    start = pd.Timestamp(ev["start"])
    return f"{start:%a} {rules.fmt_time(start)}"


def _title(ev, resources=None) -> str:
    return words.title(ev, resources)


def _booked(events: pd.DataFrame | None, staff_id: str, first: datetime, last: datetime) -> pd.DataFrame:
    """What the person is on from `first` to `last` (booked_in's reading): overlapping it, never cancelled, never
    time off or a day banner; soonest first."""
    if events is None or events.empty or not staff_id:
        return pd.DataFrame(columns=list(events.columns) if events is not None else [])
    ev = events[(events["start"] < pd.Timestamp(last)) & (events["end"] > pd.Timestamp(first))]
    ev = ev[(ev["status"] != "cancelled") & ~ev["event_type"].isin([away.TIME_OFF, "banner"])]
    if ev.empty:
        return ev
    return ev[planning.on_mask(ev, staff_id)].sort_values(["start", "title"])


def _volunteers(staff: pd.DataFrame | None) -> set[str]:
    return away.volunteer_ids(staff)


def _left_short(ev: dict, staff_id: str, vols: set[str]) -> str:
    """What the booking is left needing once this person is away on it: "without an instructor", "one staff
    short" (or "2 staff short"), or "" when someone else still has it covered."""
    sid = str(staff_id)
    etype = ev.get("event_type")
    if away.marked(etype, ev.get("status")):
        on_it = away._on_it(ev.get("staff"), ev.get("staff_roles"), vols)
        gone = away.who(ev)
        if sid not in on_it or sid in gone:
            return ""
        before = needs.needs_of(ev)
        sim = dict(ev)
        sim["away"] = [*gone, sid]
        sim["away_left"] = max(0, len(on_it) - len(set(gone) | {sid}))
        after = needs.needs_of(sim)
        kinds_before = {k for k, _, _ in before}
        if any(k == "instructor" for k, _, _ in after) and "instructor" not in kinds_before:
            return "without an instructor"
        grew = (sum(n for k, n, _ in after if k == "staff") - sum(n for k, n, _ in before if k == "staff"))
        if grew > 0:
            return "one staff short" if grew == 1 else f"{grew} staff short"
        return ""
    if etype in DUTY_TYPES or ev.get("source") == planning.SOURCE:
        if sid not in {str(s) for s in (ev.get("staff") or [])}:
            return ""
        return "one staff short"
    return ""


def _leaves(found: pd.DataFrame, staff_id: str, vols: set[str], resources=None,
            seen: set[str] | None = None) -> list[tuple[str, str]]:
    """(event id, line) for each booking in `found` the person's absence leaves short."""
    out = []
    seen = set() if seen is None else seen
    for ev in found.to_dict("records"):
        eid = str(ev["event_id"])
        if eid in seen:
            continue
        short = _left_short(ev, staff_id, vols)
        if short:
            seen.add(eid)
            out.append((eid, f"Leaves {_title(ev, resources)}, {_when(ev)}, {short}"))
    return out


def _others_off(plans: planning.Plans, events: pd.DataFrame | None, staff: pd.DataFrame | None, staff_id: str,
                day: date) -> int:
    """How many others in the person's program have time off that day: approved in Roundup, or a time-off entry
    on the shared calendars or the ski sheet. Never a volunteer."""
    if staff is None or staff.empty:
        return 0
    me = staff[staff["staff_id"].astype(str) == str(staff_id)]
    if me.empty:
        return 0
    dept = me.iloc[0]["department"]
    team = set(staff.loc[(staff["department"] == dept) & (staff["role"] != "volunteer"), "staff_id"].astype(str))
    team.discard(str(staff_id))
    off: set[str] = set()
    exc = plans.availability_exceptions
    if exc is not None and not exc.empty:
        rows = exc[(exc["status"] == "approved") & (exc["kind"] == "off")
                   & (exc["day"].astype(str).str[:10] == day.isoformat())]
        off |= set(rows["staff_id"].astype(str)) & team
    if events is not None and not events.empty:
        first = pd.Timestamp(day)
        entries = events[(events["event_type"] == away.TIME_OFF) & (events["status"] != "cancelled")
                         & (events["start"] < first + pd.Timedelta(days=1)) & (events["end"] > first)]
        for people in entries["staff"]:
            off |= {str(s) for s in (people or [])} & team
    return len(off)


def _others_line(n: int) -> str:
    return "" if not n else f"{n} {'other' if n == 1 else 'others'} off that day"


def _fewer(before: dict[int, set[str]], after: dict[int, set[str]], days=range(7)) -> str:
    """'Fewer hours than their usual week: Tue and Thu afternoons' (parts on file that the new hours drop), or ''."""
    lost: dict[tuple[str, ...], list[str]] = {}
    for wd in days:
        gone = tuple(p for p in avail.PARTS if p in before.get(wd, set()) and p not in after.get(wd, set()))
        if gone:
            lost.setdefault(gone, []).append(WEEKDAYS[wd][:3])
    if not lost:
        return ""
    bits = []
    for parts, found in lost.items():
        names = " and ".join(found) if len(found) <= 2 else ", ".join(found[:-1]) + " and " + found[-1]
        what_ = "all day" if len(parts) == len(avail.PARTS) else " and ".join(p.lower() + "s" for p in parts)
        bits.append(f"{names} {what_}")
    return "Fewer hours than their usual week: " + "; ".join(bits)


def _grid(spans: list[tuple[int, str, str]]) -> dict[int, set[str]]:
    by_day: dict[int, list[tuple[time, time]]] = {}
    for wd, a, b in spans:
        by_day.setdefault(int(wd), []).append((planning._t(a), planning._t(b)))
    return avail.spans_to_grid(by_day)


def _window(row: dict, today: date | None) -> tuple[date, date]:
    first = planning._d(row["effective_from"])
    if today is not None:
        first = max(first, today)
    last = first + timedelta(days=LOOK_AHEAD_DAYS - 1)
    if not planning._blank(row.get("effective_to")):
        last = min(last, planning._d(row["effective_to"]))
    return first, last


def _outside(events, staff_id: str, spans, days, first: date, last: date, vols: set[str], resources,
             seen: set[str]) -> list[tuple[str, str]]:
    """(event id, line) for each booking the new hours wouldn't hold (avail.outside_hours), not over yet."""
    if last < first or not days:
        return []
    found = avail.outside_hours(events, staff_id, spans, days, (), first, last)
    out = []
    for ev in (found.to_dict("records") if found is not None and not found.empty else []):
        eid = str(ev["event_id"])
        if eid in seen or str(ev.get("event_type")) in ("banner", "meeting"):
            continue
        seen.add(eid)
        out.append((eid, f"Leaves {_title(ev, resources)}, {_when(ev)}, outside their new hours"))
    return out


def effect_of(item: Item, events: pd.DataFrame | None, plans: planning.Plans, staff: pd.DataFrame | None, *,
              today: date | None = None, resources=None) -> Effect:
    """What approving `item` does (Effect). `events`: the schedule as the approver sees it (planning.merge, with its
    away marks); `today`: new hours are checked against the bookings from then on (None: from their first day)."""
    eff = Effect()
    sid, r = item.staff_id, item.row
    vols = _volunteers(staff)
    seen: set[str] = set()

    def add(pairs):
        for eid, line in pairs:
            eff.event_ids.append(eid)
            eff.uncovered.append(line)

    if item.table == "availability_exceptions":
        if r.get("kind") != "off":
            return eff  # an extra working day leaves nothing short
        d = planning._d(r["day"])
        t1, t2 = planning._t(r.get("start_time")), planning._t(r.get("end_time"))
        first = datetime.combine(d, t1) if t1 and t2 else datetime.combine(d, time(0, 0))
        last = datetime.combine(d, t2) if t1 and t2 else datetime.combine(d + timedelta(days=1), time(0, 0))
        if today is None or d >= today:  # a day gone by leaves nothing to cover
            add(_leaves(_booked(events, sid, first, last), sid, vols, resources, seen))
        line = _others_line(_others_off(plans, events, staff, sid, d))
        if line:
            eff.notes.append(line)
        return eff
    if item.table == "availability_patterns":
        wd = int(r["weekday"])
        spans = [(wd, str(r["start_time"])[:5], str(r["end_time"])[:5])]
        on_file = avail.week_spans(plans, sid, planning._d(r["effective_from"]))
        first, last = _window(r, today)
        add(_outside(events, sid, spans, {wd}, first, last, vols, resources, seen))
        if on_file is not None:
            line = _fewer(avail.spans_to_grid(on_file), _grid(spans), days=[wd])
            if line:
                eff.notes.append(line)
        return eff
    # A week sent in (availability_responses): its days off, then the hours.
    if r.get("kind") == "no_change":
        return eff
    sub = str(r.get("submission_id") or "")
    pats = plans.availability_patterns
    mine = pats[planning._sub_col(pats) == sub] if sub and pats is not None and not pats.empty else pd.DataFrame()
    spans = [(int(x["weekday"]), str(x["start_time"])[:5], str(x["end_time"])[:5])
             for x in (mine.to_dict("records") if not mine.empty else [])]
    exc = plans.availability_exceptions
    offs = exc[planning._sub_col(exc) == sub] if sub and exc is not None and not exc.empty else pd.DataFrame()
    off_days = sorted({planning._d(x["day"]) for x in (offs.to_dict("records") if not offs.empty else [])
                       if x.get("kind") == "off"})
    first, last = _window(r, today)
    for d in off_days:
        if today is None or d >= today:  # a day gone by leaves nothing to cover
            add(_leaves(_booked(events, sid, datetime.combine(d, time(0, 0)),
                                datetime.combine(d + timedelta(days=1), time(0, 0))), sid, vols, resources, seen))
    on_file = avail.week_spans(plans, sid, planning._d(r["effective_from"]))
    before = avail.spans_to_grid(on_file) if on_file is not None else None
    after = _grid(spans)
    changed = [wd for wd in range(7) if before is None or before.get(wd, set()) != after.get(wd, set())]
    if before is not None:
        add(_outside(events, sid, spans, set(changed), first, last, vols, resources, seen))
        line = _fewer(before, after)
        if line:
            eff.notes.append(line)
    return eff


def effect(item: Item, events: pd.DataFrame | None, plans: planning.Plans, staff: pd.DataFrame | None, *,
           today: date | None = None, resources=None) -> list[str]:
    """effect_of's lines: what approving leaves uncovered first, then the notes that need nobody."""
    return effect_of(item, events, plans, staff, today=today, resources=resources).lines()


def suggestion(eff) -> tuple[str, str]:
    """(CLEAR, "Fine to approve: nothing else needs them") when a yes leaves nothing uncovered, else (COVER,
    "Approve, then find cover"). `eff`: an Effect (only its uncovered bookings count; a note such as "2 others off
    that day" needs nobody), or a list of lines (any line counts)."""
    short = eff.uncovered if isinstance(eff, Effect) else list(eff or ())
    key = COVER if short else CLEAR
    return key, SUGGESTIONS[key]


def clear_ones(found: list[Item], events: pd.DataFrame | None, plans: planning.Plans, staff: pd.DataFrame | None,
               *, today: date | None = None, effects: dict | None = None) -> list[tuple[str, int]]:
    """The ids (Item.id) of the items whose suggestion is clear, in their order. `effects`: Effects already worked
    out, by Item.id (the page's), so nothing is worked out twice."""
    out = []
    for it in found:
        eff = (effects or {}).get(it.id) or effect_of(it, events, plans, staff, today=today)
        if suggestion(eff)[0] == CLEAR:
            out.append(it.id)
    return out
