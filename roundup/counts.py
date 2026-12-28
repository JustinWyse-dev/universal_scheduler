"""Counts you can trust: the same thing gets the same count wherever it shows (pure; no Streamlit).

Several pages used to answer the same questions differently. Each answer lives here now:

- `this_week(today)` and `next_week(today)`: what "this week" means everywhere (today to the coming Sunday) and
  what "next week" means (the Monday after to the Sunday after). To do, Conflicts' "This week" and Open needs'
  "This week to Sunday" read them.
- `open_conflicts(...)`: the conflicts Conflicts lists for some dates (approved exceptions and hits marked "Not a
  problem" never count; reviews are already applied by rules.run_all_checks), in some programs (as Conflicts
  matches them, rulesettings.hit_departments) and of some rules. `to_decide=True` leaves out the ones in hand or
  waiting on another system, as Conflicts' bottom line, the menu's count and To do count what is still to decide;
  `yours=(role, programs)` keeps only the ones that role decides (rulesettings.yours). `conflict_words(n, scope)`
  says a count with its scope: "2 conflicts in Recreation", "2 conflicts in your programs", "1 conflict".
- `draft_only(ev)`: a lesson whose only instructor is in a draft. It counts as needing an instructor ("(1 with a
  draft)", as the ski lines say), never as ready.
- `spots_short(spots, day)` and `spots_and_bookings(spots, ...)`: volunteer spots still short, from
  needs.volunteer_spots' frame, which holds the ski team's front- and back-of-house shifts too.
- `duty_needs_staff(ev, status_key, need_kind)`: a duty or shift with nobody on it reads "! Needs N staff"
  (orange), never "✕ No instructor", which is only for what an instructor teaches.
- `day_groups(events, staff_id, day)` and `day_words(groups)`: a person's day as the asks To do and My day make
  ("Confirm Thu Dec 24: your shift and 3 lessons"): a shift and every booking inside its time are one ask, any
  other booking is its own.

Volunteers are only ever counted here, never named. Imports of Roundup's other modules are inside the functions:
readiness reads duty_needs_staff, and todo and myday read the rest.

Tests: tests/test_counts.py.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from . import config as C

# What an instructor teaches: "no instructor" means one of these with nobody to teach it (as todo.TEACH_TYPES).
TEACH_TYPES = (*C.PROGRAM_EVENT_TYPES, "training")
# A staff shift: the frame a person's day sits in (as myday.SHIFT_TYPES reads config).
SHIFT_TYPES = tuple(C.SHIFT_LIKE_TYPES)
# How a person's day says each kind of booking it counts: (one, many).
KIND_WORDS = {**{t: ("lesson", "lessons") for t in C.PROGRAM_EVENT_TYPES},
              "training": ("training", "trainings"), "duty": ("duty", "duties"),
              "MOD": ("manager on duty shift", "manager on duty shifts"),
              "on call": ("on call shift", "on call shifts"), "meeting": ("meeting", "meetings")}
OTHER_WORDS = ("booking", "bookings")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _day(x) -> date:
    return pd.Timestamp(x).date()


# ---------------------------------------------------------------------------
# One "this week"
# ---------------------------------------------------------------------------
def this_week(today: date) -> tuple[date, date]:
    """(today, the coming Sunday): Sunday alone when today is Sunday."""
    today = _day(today)
    return today, today + timedelta(days=6 - today.weekday())


def next_week(today: date) -> tuple[date, date]:
    """(the Monday after this week, the Sunday after it)."""
    monday = this_week(today)[1] + timedelta(days=1)
    return monday, monday + timedelta(days=6)


# ---------------------------------------------------------------------------
# Conflicts
# ---------------------------------------------------------------------------
def _empty_like(violations) -> pd.DataFrame:
    from . import rules
    if violations is not None:
        return violations.iloc[0:0]
    return pd.DataFrame(columns=rules.VIOLATION_COLUMNS)


def open_conflicts(violations: pd.DataFrame | None, events_by_id: dict | None, staff: pd.DataFrame | None, *,
                   first: date, last: date, programs=None, rule_ids=None, to_decide: bool = False,
                   yours: tuple | None = None, skip=frozenset(), whole_week: bool = True) -> pd.DataFrame:
    """The conflicts Conflicts lists for `first` to `last` (both included), as a frame of `violations`' rows.

    - Only conflicts: checks, approved exceptions and hits marked "Not a problem" (rules.QUIET) never count.
      `violations` as rules.run_all_checks returns them (reviews applied), scoped to the role as the page scopes it.
    - Dates: a hit dated in the range. A rule that judges a whole week (rules.WEEKLY_RULES) is dated on its Monday
      and counts while any day of its week is in the range, as Conflicts lists it (`whole_week`). One day's picture
      that sums its days into a week (Home's week strip) passes whole_week=False, so a week's hit counts once, on
      its Monday.
    - `programs`: only hits about one of these departments (rulesettings.hit_departments: its bookings' programs,
      and for a rule about people the person's own program, from `staff`), as Conflicts matches them.
    - `rule_ids`: only these rules (Lodge & operations' strip: ui.LODGE_RULES).
    - `to_decide`: leave out the ones someone said they're on (in hand) and the ones a published move settles once
      another system catches up (fixes.WAITING), as Conflicts' bottom line, the menu and To do count them.
    - `yours`: (role, My programs): only the hits that role decides (rulesettings.yours).
    - `skip`: rule keys dismissed in this browser session."""
    from . import rules, rulesettings
    if violations is None or violations.empty:
        return _empty_like(violations)
    v = violations
    if "severity" in v.columns:
        v = v[(v["severity"] == "conflict")]
    if skip:
        v = v[~v["key"].isin(set(skip))]
    if rule_ids is not None:
        v = v[v["rule_id"].isin(set(rule_ids))]
    if to_decide and "review_state" in v.columns:
        from .fixes import WAITING
        v = v[~v["review_state"].fillna("").isin(["in_hand", WAITING])]
    if v.empty:
        return v
    first, last = _day(first), _day(last)
    days = v["date"].apply(_day)
    reach = days
    if whole_week:
        weekly = v["rule_id"].isin(rules.WEEKLY_RULES)
        reach = days.where(~weekly, days.apply(lambda d: d + timedelta(days=6)))
    v = v[(reach >= first) & (days <= last)]
    if v.empty or (programs is None and yours is None):
        return v
    by_id = events_by_id or {}
    about = [rulesettings.hit_departments(r, by_id, staff) for r in v.to_dict("records")]
    keep = pd.Series(True, index=v.index, dtype=bool)
    if programs is not None:
        wanted = set(programs)
        keep &= pd.Series([bool(wanted & set(d)) for d in about], index=v.index, dtype=bool)
    if yours is not None:
        role, mine = yours
        keep &= pd.Series([rulesettings.yours(role, r, d, mine) for r, d in zip(v.to_dict("records"), about)],
                          index=v.index, dtype=bool)
    return v[keep]


def conflict_words(n: int, scope: str = "", bookings: int = 0) -> str:
    """'2 conflicts in Recreation', '2 conflicts in your programs', '1 conflict' (real plurals). `scope` is a
    program's name, 'your programs', or '' for none. `bookings`: how many bookings they are on, said when it differs
    ("8 conflicts on 6 bookings in Recreation"), so the count reads beside the chips' "6 with a conflict"."""
    said = _plural(int(n), "conflict", "conflicts")
    if bookings and int(bookings) != int(n):
        said += f" on {_plural(int(bookings), 'booking', 'bookings')}"
    return f"{said} in {scope}" if scope else said


# ---------------------------------------------------------------------------
# Lessons whose only instructor is in a draft
# ---------------------------------------------------------------------------
def draft_only(ev, volunteer_ids=None) -> bool:
    """True when every instructor on it comes from a draft (skidays.needs_instructor's 'draft'): it still needs an
    instructor until the draft is published. Only planners' events carry drafts, so a staff member's and the TV
    board's never are. Works for any staffed lesson, not only ski."""
    from . import planning, skidays
    tags = ev.get("tags") if ev is not None else None
    if not isinstance(tags, (list, tuple)) or not any(str(t).startswith(f"{planning.DRAFT_TAG}:staff:")
                                                       for t in tags):
        return False  # no staff draft on it (the quick test: most bookings)
    vols = None if volunteer_ids is None else frozenset(str(v) for v in volunteer_ids)
    return skidays.needs_instructor(ev, volunteer_ids=vols) == skidays.DRAFT


# ---------------------------------------------------------------------------
# Volunteer spots (needs.volunteer_spots' frame: bookings and the ski team's shifts)
# ---------------------------------------------------------------------------
def _spots_on(spots: pd.DataFrame | None, day: date | None = None, programs=None,
              shifts_only: bool = False, now=None) -> pd.DataFrame:
    if spots is None or spots.empty:
        return pd.DataFrame(columns=["date", "program", "spots", "event_id"])
    s = spots
    if day is not None:
        s = s[s["date"].apply(_day) == _day(day)]
    if programs is not None:
        s = s[s["program"].isin(set(programs))]
    if shifts_only:
        s = s[s["event_id"].fillna("").astype(str) == ""]
    if now is not None and "end" in s.columns and not s.empty:  # one already over: nobody can fill it any more
        s = s[pd.to_datetime(s["end"], errors="coerce").fillna(pd.Timestamp.max) > pd.Timestamp(now)]
    return s


def spots_and_bookings(spots: pd.DataFrame | None, day: date | None = None, programs=None,
                       shifts_only: bool = False, now=None) -> tuple[int, int]:
    """(spots still short, rows they are on): each row is a booking that asks for volunteers or a ski team shift
    that is short. On `day` when given, in `programs` when given; `shifts_only`: only the ski team's shifts (rows
    with no event_id); `now`: none already over."""
    s = _spots_on(spots, day, programs, shifts_only, now)
    return int(pd.to_numeric(s["spots"], errors="coerce").fillna(0).sum()), len(s)


def spots_short(spots: pd.DataFrame | None, day: date | None = None, programs=None) -> int:
    """Volunteer spots still short on `day` (every day of the frame when None), in `programs` when given, the ski
    team's front- and back-of-house shifts included."""
    return spots_and_bookings(spots, day, programs)[0]


def shifts_short(spots: pd.DataFrame | None, day: date | None = None, programs=None, now=None) -> int:
    """How many of the ski team's front- and back-of-house shifts are short on `day` (rows with no event_id), none
    already over by `now` when given."""
    return spots_and_bookings(spots, day, programs, shifts_only=True, now=now)[1]


def spots_words(spots: int, bookings: int) -> str:
    """'17 spots on 11 bookings', '3 spots on 1 booking'."""
    return f"{_plural(spots, 'spot', 'spots')} on {_plural(bookings, 'booking', 'bookings')}"


# ---------------------------------------------------------------------------
# A duty or shift with nobody on it
# ---------------------------------------------------------------------------
def duty_needs_staff(ev, status_key: str = "", need_kind: str = "staff") -> bool:
    """True for a booking whose need is "staff" (needs.needs_of's kind, or readiness' "need_staff") and which isn't
    something an instructor teaches (TEACH_TYPES: a duty, a shift, a meeting): with nobody on it, it reads "! Needs N
    staff" (orange), never "✕ No instructor". A lesson, camp, group or training with nobody keeps "No instructor".
    readiness.status_of asks this before it says No instructor for a staff need."""
    from .theme import CANCELLED
    if str(need_kind) not in ("staff", "need_staff"):
        return False
    if status_key == CANCELLED or ev.get("status") == "cancelled":
        return False
    return ev.get("event_type") not in TEACH_TYPES


# ---------------------------------------------------------------------------
# A person's day, as the asks To do and My day make
# ---------------------------------------------------------------------------
def _ids(v) -> list[str]:
    return [str(x) for x in v] if isinstance(v, (list, tuple, set)) else []


def _on(ev, staff_id: str) -> bool:
    from .planning import VOL_ADDED_TAG
    sid = str(staff_id)
    return sid in _ids(ev.get("staff")) or f"{VOL_ADDED_TAG}:{sid}" in _ids(ev.get("tags"))


def day_groups(events: pd.DataFrame | None, staff_id: str, day: date) -> list[dict]:
    """The person's bookings on `day` as asks, soonest first: a shift (SHIFT_TYPES) and every booking inside its
    time (starting at or after it starts and ending by its end) are one ask; any other booking is its own. Each ask
    is {"ids": [event ids, the shift first], "lead": the shift's (or the booking's) event id, "words": what it holds,
    "your shift and 2 lessons"}. Cancelled bookings, time off and banners aren't asked about. `staff_id` empty: every
    booking in `events` (already the person's own)."""
    if events is None or events.empty:
        return []
    day = _day(day)
    rows = [e for e in events.to_dict("records")
            if _day(e["start"]) == day and e.get("status") != "cancelled"
            and e.get("event_type") not in ("time off", "banner") and (not staff_id or _on(e, staff_id))]
    rows.sort(key=lambda e: (pd.Timestamp(e["start"]), e.get("event_type") not in SHIFT_TYPES, str(e["event_id"])))
    shifts = [e for e in rows if e.get("event_type") in SHIFT_TYPES]
    taken: set[str] = set()
    groups: list[tuple[pd.Timestamp, dict, list[dict]]] = []
    for s in shifts:
        a, b = pd.Timestamp(s["start"]), pd.Timestamp(s["end"])
        inside = [e for e in rows if e.get("event_type") not in SHIFT_TYPES and str(e["event_id"]) not in taken
                  and pd.Timestamp(e["start"]) >= a and pd.Timestamp(e["end"]) <= b]
        taken |= {str(e["event_id"]) for e in inside} | {str(s["event_id"])}
        groups.append((a, s, inside))
    for e in rows:
        if str(e["event_id"]) not in taken:
            groups.append((pd.Timestamp(e["start"]), e, []))
    groups.sort(key=lambda g: (g[0], str(g[1]["event_id"])))
    out = []
    for _start, lead, inside in groups:
        g = {"ids": [str(lead["event_id"]), *(str(e["event_id"]) for e in inside)], "lead": str(lead["event_id"]),
             "types": [lead.get("event_type"), *(e.get("event_type") for e in inside)]}
        g["words"] = day_words([g])
        out.append(g)
    return out


def day_words(groups: list[dict]) -> str:
    """What a day's asks hold, in words: 'your shift and 3 lessons', 'your 2 shifts, 1 lesson and 1 duty',
    '2 lessons'. Shifts first, then each other kind in the order it first comes."""
    shifts = 0
    others: dict[tuple[str, str], int] = {}
    for g in groups:
        for t in g.get("types") or []:
            if t in SHIFT_TYPES:
                shifts += 1
            else:
                key = KIND_WORDS.get(t, OTHER_WORDS)
                others[key] = others.get(key, 0) + 1
    bits = ([] if not shifts else ["your shift" if shifts == 1 else f"your {shifts} shifts"])
    bits += [_plural(n, one, many) for (one, many), n in others.items()]
    if not bits:
        return ""
    return bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + " and " + bits[-1]
