"""Ready-made fixes for a rule hit, worked out only from what Roundup already holds (Conflicts, "Ways to fix
it"). Pure: no Streamlit, no database.

A fix is one or more draft rows for Roundup's own store, added through the same path as the Assign pop-up:

- **Swap in a person** (staff double-booked, on time off, outside their hours, over their hours, too few
  days off): people free then who can do the program, under their hour and days-off limits, in rank_people's
  one order (the order every list of who could do a booking uses, so each names the same person first). The
  draft takes the person's place (`replaces`).
- **Add a person** (a booking that needs an instructor or more staff): the same list.
- **Another vehicle or room** (double-booked, or a booking in a closed room): one free then, in places' order
  (the rooms the program uses, never a lodge room for a program; a vehicle of the same kind with the seats).
- **Another horse** (double-booked, out, over its limits): one that is free, in work and under its limits.
- **Another time** (too many programs in a block, a program on a day it doesn't run, outside its block,
  two of a one-at-a-time program, a program in its session's block): the nearest free block
  (`rules.find_availability`, the same checks on candidate blocks). Saved as a draft move (kind "move").

`options()` runs the rules over the week with each fix in (planning.Trial), keeps the ones that settle the
hit first, then those that break nothing, and says what each would break. Nothing is written to Outlook
or Salesforce: a fix is a draft until someone publishes it on Assignments.

A lesson on the ski sheet, given `ski` (skicover.Inputs, from skicover.inputs(snapshot)): the people are the ski
sheet's Who could cover (skicover.cover_lists, in the order skicover.people gives: Same resort, Resort change,
Call list), so never anyone not checked off for it and never a volunteer; left_out says why the rest of the ski
team can't (skicover.left_out_reason, then the staff rules). Every other booking, and ski=None, as before.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

import pandas as pd

from . import config as C
from . import needs, planning, rules, rulesettings, skicover, words

LIMIT = 4
SAVED = "Saved as a draft; publish it from Assignments."
# Said in SAVED's place when a role whose yes is the last word (store.AT_ONCE) put the fix in place at once.
PUBLISHED = "Published: it's on Home and the Calendar now."
PERSON_RULES = ("staff_double_booked", "on_time_off", "outside_availability")
HOURS_RULES = ("weekly_hours", "days_off", "specialist_hours")
# A booking in a closed room (room_closed) moves to another room free then; the closure itself never moves, and the
# closed room counts as busy (a closure is an active event with its rooms).
RESOURCE_RULES = {"vehicle_double_booked": ("vehicle", "vehicles"), "room_double_booked": ("room", "rooms"),
                  "room_closed": ("room", "rooms")}
HORSE_RULES = ("horse_double_booked", "horse_unavailable", "horse_work_limit")
TIME_RULES = ("block_capacity", "weekdays_only", "time_blocks", "double_booked_program", "program_vs_session",
              "bike_sharing", "equipment_pool")
NONE_WORDS = {
    "person": "No one who can do this is free then without breaking a staff rule. Ask the pool, or approve "
              "it as an exception.",
    "hours": "No one free can take one of these bookings. Ask the pool, or approve it as an exception.",
    "vehicle": "No other vehicle is free then. Move one trip to another time, or approve it as an exception.",
    "room": "No other room of this kind is free then. Move one booking to another time, or approve it as an "
            "exception.",
    "closed room": "No other room of this kind is free then. Move the booking to a time the room is open, or "
                   "approve it as an exception.",
    "horse": "No other horse is free, in work and under its limits then. Move a lesson, or approve it as an "
             "exception.",
    "time": "No free block nearby. Move it by hand, or approve it as an exception.",
    "other": "Roundup can't settle this one by itself. Say you're on it, or mark it “Not a problem”.",
    "volunteers": "Volunteers are found in HandsOn Connect: ask the volunteer team, or make the file on "
                  "Prepare files.",
    "more hours": "They need more hours, not fewer: give them a program that still needs staff (Open needs).",
}


@dataclass(frozen=True)
class Fix:
    label: str                      # the button: "Swap in Sam Example"
    changes: str                    # what it changes, in one line
    rows: tuple[dict, ...]          # assignments to add as drafts: {event_id, kind, value, replaces}
    done: str                       # said once it's saved
    rank: float = 0.0               # lower first (fewest hours this week, nearest time)
    breaks: tuple[str, ...] = ()    # names of the rules it would trip (options() works them out)
    breaks_conflict: bool = False   # any of those is a conflict, not only a check
    solves: bool = True             # the hit is gone with this change in


# ---------------------------------------------------------------------------
# Small pieces
# ---------------------------------------------------------------------------
def _when(ev) -> str:
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    if ev.get("all_day"):
        return f"{start:%a %b} {start.day}"
    return f"{start:%a %b} {start.day}, {rules.fmt_range(start, end)}"


def _title(ev) -> str:
    """A booking's name in a sentence, its codes in words (words.title: "AR - Morning Group" reads “Archery · Morning
    Group”), whole: a sentence wraps, so a name is never cut short with "…"."""
    return f"“{words.title(ev) or 'the booking'}”"


def _short(ev) -> str:
    """A booking's name on a button ("Swap in Emery P. · Archery · Morning Group"), its codes in words, whole: a
    button's words wrap between words, so its name is never cut short with "…". A van's or bus's trip is named by the
    trip alone ("Move to Van 03 · School field trip", never "Move to Van 03 · Van 12 · School field trip"): its
    vehicle is what the fix changes, and the line under the label names it."""
    named = words.title(ev) or "the booking"
    if str(ev.get("event_type") or "") == "vehicle" and named != str(ev.get("title") or ""):
        return named.partition(" · ")[2] or named
    return named


def _week_hours(evs: list[dict], sid: str) -> float:
    """One person's hours over some events, counted as the weekly hour rule counts them (overlaps once,
    setup and takedown in)."""
    if not evs:
        return 0.0
    df = pd.DataFrame(evs)
    df["staff"] = pd.Series([[sid] for _ in range(len(df))], index=df.index, dtype=object)
    daily = rules.staff_daily_hours(df)
    return float(daily["hours"].sum()) if not daily.empty else 0.0


def _first(name: str) -> str:
    return str(name).split()[0] if str(name).strip() else str(name)


def _h(x: float) -> str:
    x = round(float(x), 1)
    return f"{x:g} h"


def _evs(v, events: pd.DataFrame) -> list[dict]:
    ids = list(v["event_ids"] or ())
    if not ids or events.empty:
        return []
    found = events[events["event_id"].isin(ids)].to_dict("records")
    return sorted(found, key=lambda e: ids.index(e["event_id"]))


def _move_first(evs: list[dict]) -> list[dict]:
    """The booking that gives way first (lower booking priority, then less firm), as recommend_resolution."""
    return sorted(evs, key=rules._keep_order, reverse=True)


def _hours(ev) -> float:
    s, e = rules.padded_window(ev) if "buffer_before_min" in ev else (ev["start"], ev["end"])
    return max(0.0, (pd.Timestamp(e) - pd.Timestamp(s)).total_seconds() / 3600)


def _person(staff: pd.DataFrame, staff_id: str) -> dict | None:
    hit = staff[staff["staff_id"] == staff_id]
    return hit.iloc[0].to_dict() if not hit.empty else None


def person_id(name: str, ev: dict | None, staff: pd.DataFrame) -> str | None:
    """The staff id behind a name on a hit (the one on the event first)."""
    names = dict(zip(staff["staff_id"], staff["name"])) if not staff.empty else {}
    if ev is not None:
        on = [s for s in (ev.get("staff") or []) if names.get(s, s) == name or s == name]
        if on:
            return on[0]
    hit = staff[staff["name"] == name] if not staff.empty else staff
    return str(hit.iloc[0]["staff_id"]) if len(hit) == 1 else None


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------
def _qualified(ev: dict, person: dict | None, staff: pd.DataFrame) -> pd.DataFrame:
    """Who can do the booking: the program's pool (config.STAFF_POOLS), else people in its program or the
    person's own. Volunteers are never listed by name."""
    codes = [c for c in rules.codes_of(ev) if c in C.STAFF_POOLS]
    if codes:
        btype = "overnight group" if ev.get("event_type") == "overnight group" else "day group"
        pool = rules.staff_pool(staff, codes[0], btype)
    else:
        depts = {d for d in (ev.get("department"), (person or {}).get("department")) if d and d != C.UNASSIGNED}
        pool = staff[staff["department"].isin(depts)] if depts else staff
    return pool[pool["role"] != "volunteer"]


def pool_words(ev: dict, person: dict | None = None) -> str:
    """Who _qualified draws from for a booking, in words: "on this program's team" (its staff pool), "in
    Recreation" (its department, or "in Recreation or Equestrian" with the department of `person`, whom the pick
    takes the place of), or "" when it could be anyone on the staff list."""
    if [c for c in rules.codes_of(ev) if c in C.STAFF_POOLS]:
        return "on this program's team"
    depts = [d for d in dict.fromkeys((ev.get("department"), (person or {}).get("department")))
             if d and d != C.UNASSIGNED]
    return f"in {' or '.join(depts)}" if depts else ""


def _ski_spec(ev: dict, ski) -> dict | None:
    """The lesson a ski cover is for (skicover.spec_of) when `ski` (skicover.Inputs) is given and `ev` is one of
    the ski sheet's lessons on its grid; None for every other booking, and without `ski`."""
    if ski is None or ev is None or not skicover.is_sheet_lesson(ev, ski):
        return None
    return skicover.spec_of(ev, ski)


def _ski_people(ev: dict, spec: dict, events: pd.DataFrame, staff: pd.DataFrame, plans, ski) -> list[dict]:
    """A ski sheet lesson's Who could cover, in skicover.people's order (needs.FREE_COLUMNS plus
    skischema.COVER_EXTRA), minus anyone on it or who said they can't make it."""
    found = skicover.people(skicover.cover_lists(spec, events, staff, plans, ski))
    out = set(ev.get("staff") or []) | set(planning.declined_by(ev)) | planning.decliners(plans, str(ev["event_id"]))
    return [p for p in found if p["staff_id"] not in out]


# The first row of every list of who could do a booking, and why (rank_people).
BEST_FIT = "Best fit"
USUAL_WHY = {needs.USUAL_YES: "usually works then", needs.USUAL_NO: "outside their weekly hours"}


# Who a person is and where they are, in words (rank_people's keys; owner question 1, decided Dec 23, 2026: for
# a lesson, instructors by level, then the program's other staff, interns last as "Intern · assists").
STATE_WORDS = {needs.AT_WORK: "Already at work", needs.BETWEEN: "Working that day, free then",
               needs.OFF_SHIFT: "Not working that day"}
ASSISTS = "assists"
TEACH_TYPES = (*C.PROGRAM_EVENT_TYPES, "training")  # bookings an instructor teaches: ranked by fit (needs.fit_key)
# Fill this booking's Help line: how every list of who could do a booking is ordered.
ORDER_WORDS = ("How we pick: qualified first (an instructor for a lesson, by level; for a ski lesson, checked off "
               "for it), free for all of it, already at work, within their usual hours, the fewest hours this week, "
               "My programs, then the booking's own program.")


def teaches(ev) -> bool:
    """Whether an instructor teaches the booking (a lesson, session, offering, group, camp or training), so its
    people are ranked by fit (needs.fit_key): the booking's own type decides, so every list of who could do it, asked
    for an instructor or for staff, names the same person first. A staff shift or a duty: False."""
    return ev is not None and str(ev.get("event_type") or "") in TEACH_TYPES


def role_words(role, level: str = "", *, lesson: bool = False) -> str:
    """'Instructor · Level 3', 'Instructor' (no level on file), 'Group facilitator', 'Program specialist', and on a
    lesson 'Intern · assists' (an intern assists; never a level)."""
    r = str(role or "").strip()
    if not r:
        return ""
    words = r[:1].upper() + r[1:]
    if needs.role_tier(r) == needs.ASSISTS_TIER:
        return f"{words} · {ASSISTS}" if lesson else words
    return f"{words} · {level}" if level else words


def _today() -> date:
    """Utah's today (data.mountain_now), never the server's own date."""
    from . import data
    return data.mountain_now().date()


def _level(levels: dict, sid: str) -> str:
    lv = levels.get(sid, "")
    return str(lv).strip() if lv is not None and not (isinstance(lv, float) and pd.isna(lv)) else ""


def _hours_words(hours: float, limit: float | None, week_of: date | None = None, today: date | None = None) -> str:
    """'22 of 41 hours this week', '1 hour this week', '0 hours this week'. The hours are the booking's week
    (`week_of`, its Monday): a booking in another week than Utah's `today` says so, as the person's day panel does
    (assistant.week_line): '22 of 41 hours in the week of Mon Dec 28'."""
    h = round(float(hours or 0.0), 1)
    when = "this week"
    if week_of is not None and today is not None and rules.week_start(today) != week_of:
        when = f"in the week of {week_of:%a %b} {week_of.day}"
    if limit:
        return f"{h:g} of {float(limit):g} hours {when}"
    return f"{h:g} hour{'' if h == 1 else 's'} {when}"


def why_line(p: dict, limit: float | None = None, *, today: date | None = None) -> str:
    """One person's place in the order, in plain words, led by who they are (rank_people's role_words): 'Instructor
    · Level 3 · at work and free · usually works then · 22 of 41 hours this week' (`limit`: their weekly hour limit,
    rules.hour_limit, else the person's own `limit`). The hours name the booking's week when it isn't Utah's this
    week ('in the week of Mon Dec 28'; `today`: Utah's today, by default data.mountain_now). For one of a ski
    lesson's Who could cover, their week's lessons in place of hours: 'Instructor · not working that day (adds
    hours) · 1 equipment lesson · 4 lessons this week'. Never a reason for time off: someone on it isn't listed."""
    week_of = p.get("week_of")
    if week_of is not None and today is None:
        today = _today()
    if limit is None:
        limit = p.get("limit")
    load = str(p.get("words") or "") if p.get("list") in SKI_LIST_ABOUT else \
        _hours_words(p.get("hours_this_week") or 0.0, limit, week_of, today)
    who = str(p.get("role_words") or "")
    status = str(p.get("status") or "")
    if who and status:
        status = status[:1].lower() + status[1:]
    return " · ".join(x for x in (who, status, USUAL_WHY.get(p.get("usual") or "", ""), load) if x)


def _limits(staff: pd.DataFrame) -> dict[str, float | None]:
    """staff id -> their weekly hour limit (rules.hour_limit), for the people the staff list says it of."""
    if staff is None or staff.empty or "hourly" not in staff.columns or "max_weekly_hours" not in staff.columns:
        return {}
    return {str(p["staff_id"]): rules.hour_limit(p) for p in staff.to_dict("records")}


def _buffers(ev: dict) -> tuple[int, int]:
    """The booking's own setup and takedown minutes (0 when it has none)."""
    def minutes(key: str) -> int:
        x = ev.get(key)
        return int(x) if x is not None and pd.notna(x) else 0
    return minutes("buffer_before_min"), minutes("buffer_after_min")


def rank_people(ev: dict, events: pd.DataFrame, staff: pd.DataFrame, plans, *, need: str = "instructor",
                instead_of: str = "", mine=(), ski=None, today: date | None = None) -> list[dict]:
    """Who could do a booking, in the one order every list of them uses, so each names the same person first:
    Details' best fit (best_add) and its Free then table, Open needs' Who could cover, Someone called out (cover),
    Conflicts' swaps and adds (options, add_options) and the Assign form's Person picker.

    Only people qualified for it (a ski sheet lesson, given `ski`: checked off for it, in its Who could cover
    lists; else the program's staff pool, or its department's people) and free for the whole booking, its setup
    and takedown too, within the hour and days-off rules (needs.who_is_free). Never anyone on it, who said they
    can't make it (planning.declined_by, planning.decliners: offers.decliners without the store) or on time off,
    and never a volunteer. For a booking an instructor teaches (teaches: a lesson, session, offering, group, camp
    or training), whoever is qualified to teach it first (needs.fit_key; owner question 1, Dec 23, 2026):
    instructors, highest level first, then the program's other staff, interns last ("Intern · assists"). Then, and
    for anything else (a staff shift, a duty) alone, needs.rank_key: already at work then, within their usual
    hours, the fewest hours this week, My programs (`mine`), the booking's own department, name. A ski lesson keeps
    its lists' groups (Same resort, Resort change, Call list), each in that order (skicover.cover_lists: its
    qualification is the check-offs). Nobody is dropped for their role: everyone free is listed, in this order.

    Each person is needs.FREE_COLUMNS (plus a ski lesson's skischema.COVER_EXTRA) and `why` (why_line), `rank`
    (their place, from 0), `best` (True for the first: BEST_FIT), and in words and numbers for every list that
    shows them: `level` (planning.levels, "" with none on file), `tier` (needs.role_tier: 0 an instructor, 1 the
    program's other staff, 2 an intern), `role_words` ("Instructor · Level 3", "Intern · assists" on a lesson),
    `assists` (an intern on a lesson), `state` (STATE_WORDS: "Already at work", ...), `hours` (this week's, as a
    number), `limit` (their weekly hour limit, or None) and `week_of` (the Monday of the booking's week, whose
    hours they are). `instead_of`: whom they would take the place of, whose department counts when the booking
    names no program. `need`: what the booking is short of, "instructor" or "staff" (needs.KINDS); both draw on the
    same people, and the booking's own type decides the order (teaches), so every list names the same person
    first. `today`: Utah's today (by default data.mountain_now), for the hours' words."""
    if staff is None or staff.empty or ev is None:
        return []
    spec = _ski_spec(ev, ski)
    lesson = teaches(ev)
    levels = planning.levels(plans) if plans is not None else {}
    start = pd.Timestamp(ev["start"])
    if spec is not None:
        found = _ski_people(ev, spec, events, staff, plans, ski)
    else:
        pool = _qualified(ev, _person(staff, instead_of) if instead_of else None, staff)
        out = set(ev.get("staff") or []) | set(planning.declined_by(ev)) | planning.decliners(plans,
                                                                                               str(ev["event_id"]))
        pool = pool[~pool["staff_id"].isin(list(out))]
        if pool.empty:
            return []
        end = pd.Timestamp(ev["end"])
        free = needs.who_is_free(_week_of(events, start), pool, start, end, "", plans, buffers=_buffers(ev))
        home = str(ev.get("department") or "")
        found = sorted(({**p, "level": _level(levels, str(p["staff_id"]))} for p in free.to_dict("records")),
                       key=lambda p: needs.fit_key(p, lesson=lesson, mine=mine,
                                                   home=home if home != C.UNASSIGNED else ""))
    limits = _limits(staff)
    week_of = rules.week_start(start.date())
    today = today or _today()
    out = []
    for i, p in enumerate(found):
        sid = str(p["staff_id"])
        level = str(p.get("level") or "") or _level(levels, sid)
        tier = needs.role_tier(p.get("role"))
        p = {**p, "level": level, "tier": tier, "role_words": role_words(p.get("role"), level, lesson=lesson),
             "assists": lesson and tier == needs.ASSISTS_TIER, "state": STATE_WORDS.get(p.get("status"), ""),
             "hours": float(p.get("hours_this_week") or 0.0), "limit": limits.get(sid), "week_of": week_of}
        out.append({**p, "why": why_line(p, limits.get(sid), today=today), "rank": float(i), "best": i == 0})
    return out


def free_people(ev: dict, events: pd.DataFrame, staff: pd.DataFrame, plans, *, instead_of: str | None = None,
                n: int = 4, ski=None) -> list[dict]:
    """The first `n` of rank_people: people free for the whole booking who can do it, in the one order."""
    return rank_people(ev, events, staff, plans, instead_of=instead_of or "", ski=ski)[:n]


def _week_of(events: pd.DataFrame, start: pd.Timestamp) -> pd.DataFrame:
    """The bookings of the week `start` is in. Only that week matters to who is free (that day's bookings, the
    week's hours and days off): much quicker than the whole schedule."""
    week = rules.week_start(start.date())
    return events[(events["end"].dt.date >= week) & (events["start"].dt.date <= week + timedelta(days=6))]


# Why someone who could do a booking isn't free for it (left_out), as the Someone called out page says it. Never
# a reason for time off or for not making a shift: only that it is so.
SAID_NO = "said they can't make it"
ON_TIME_OFF = "on time off"


def cover(ev: dict, events: pd.DataFrame, staff: pd.DataFrame, plans, *, mine=(),
          instead_of: str | None = None, ski=None) -> tuple[list[dict], list[tuple[dict, str]]]:
    """Who could cover a booking someone left (the Someone called out page): everyone rank_people finds, in its
    one order, so the same people and the same first one as Details' best fit and Open needs' Who could cover
    (`mine`: the viewer's own programs, which break a tie in it); then everyone else who could do it, each with
    why not (left_out). `instead_of`: who left it, whose program counts when the booking names none. `ski`: as
    free_people."""
    if staff is None or staff.empty:
        return [], []
    free = rank_people(ev, events, staff, plans, instead_of=instead_of or "", mine=mine, ski=ski)
    return free, left_out(ev, events, staff, plans, {p["staff_id"] for p in free}, instead_of=instead_of, ski=ski)


def _ski_pool(staff: pd.DataFrame) -> pd.DataFrame:
    """The people skicover.cover_lists draws a ski lesson's lists from: the ski team's pool, never a volunteer."""
    pool = rules.staff_pool(staff, "SKI", "day group") if "SKI" in C.STAFF_POOLS else staff
    return pool[pool["role"] != "volunteer"]


def qualified_ids(ev: dict, staff: pd.DataFrame, *, instead_of: str = "", ski=None) -> set[str]:
    """Who could do the booking at all, free then or not (the pool rank_people and left_out draw on): the ski team
    for a ski sheet lesson (given `ski`), else the program's staff pool or its department's people (and the
    department of `instead_of`, whom a pick takes the place of). Never a volunteer."""
    if staff is None or staff.empty or ev is None:
        return set()
    pool = _ski_pool(staff) if _ski_spec(ev, ski) is not None else \
        _qualified(ev, _person(staff, instead_of) if instead_of else None, staff)
    return set(pool["staff_id"].astype(str))


def left_out(ev: dict, events: pd.DataFrame, staff: pd.DataFrame, plans, free: set[str],
             instead_of: str | None = None, ski=None) -> list[tuple[dict, str]]:
    """Everyone who could do the booking (its pool, as free_people draws it) but isn't in `free`, by name, each
    with why in plain words: "said they can't make it", "on time off", "already on AR - Sky Group then (9:00
    AM–11:00 AM)", "would go over 41 hours this week", "would have fewer than 2 days off this week". The reasons
    are the checks rules.free_staff runs (rules.why_not), then time off on file as needs.who_is_free reads it, so
    they never disagree with who is free. People already on it aren't listed, and never a volunteer. A ski sheet
    lesson, given `ski`: everyone else on the ski team, with the ski rules' reason (skicover.left_out_reason):
    "not checked off for this lesson" and "on time off" first; "booked elsewhere that day" only when the staff
    rules have nothing more exact to say ("already on Ski lesson · A.G. then …")."""
    spec = _ski_spec(ev, ski)
    pool = _ski_pool(staff) if spec is not None else \
        _qualified(ev, _person(staff, instead_of) if instead_of else None, staff)
    on = set(ev.get("staff") or [])
    rest = [p for p in pool.to_dict("records") if p["staff_id"] not in free and p["staff_id"] not in on]
    if not rest:
        return []
    said_no = set(planning.declined_by(ev)) | planning.decliners(plans, str(ev["event_id"]))
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    by_person, hours, days = rules.staff_week(_week_of(events, start), start.date())
    # The booking as rank_people asks needs.who_is_free about it: its own times, setup and takedown too.
    before, after = _buffers(ev)
    cand = {"event_id": rules.CANDIDATE_ID, "source": "candidate", "start": start, "end": end,
            "buffer_before_min": before, "buffer_after_min": after, "event_type": "day group", "all_day": False,
            "title": "", "staff": [], "group_name": ""}
    out = []
    for p in sorted(rest, key=lambda p: str(p["name"])):
        sid = p["staff_id"]
        code, about = "", None
        if sid in said_no:
            why = SAID_NO
        else:
            ski_why = skicover.left_out_reason(sid, spec, events, ski) if spec is not None else ""
            why = ski_why if ski_why in (skicover.NOT_CHECKED_OFF, skicover.ON_TIME_OFF) else ""
            if not why:
                code, about = rules.why_not(cand, p, by_person.get(sid, []), hours.get(sid, 0.0),
                                            days.get(sid, set()))
                why = _why_words(code, about, ev)
                if not code and plans is not None and planning.time_off(plans, sid, start.date()) \
                        and not planning.available(plans, sid, start, end):
                    why = ON_TIME_OFF
                why = why or ski_why
        if why:
            out.append(({**p, "state": _state_of(why, code, about)}, why))
    return out


# Why someone is left out, in a short word for a list's row (left_out's `state`); the long why stays beside it.
# Never a reason for time off or for not making a shift: only that it is so.
SAID_NO_STATE = "Said they can't make it"
TIME_OFF_STATE = "On time off"
BUSY_STATE = "Busy then"
NOT_CHECKED_STATE = "Not checked off for this lesson"
DAY_OFF_STATE = "Needs a day off"
NOT_ON_TEAM = "Not on this program's team"  # someone outside the booking's pool (the Assign form's Show everyone)


def hours_state(limit) -> str:
    """'Would go over 40 hours' (the person's own weekly limit; '1 hour' for one)."""
    n = float(limit)
    return f"Would go over {n:g} hour{'' if n == 1 else 's'}"


def _state_of(why: str, code: str, about) -> str:
    """left_out's short word for why someone isn't listed, from its long why and rules.why_not's code."""
    if why == SAID_NO:
        return SAID_NO_STATE
    if why in (ON_TIME_OFF, skicover.ON_TIME_OFF):
        return TIME_OFF_STATE
    if why == skicover.NOT_CHECKED_OFF:
        return NOT_CHECKED_STATE
    if code == rules.NOT_FREE_HOURS:
        return hours_state(about)
    if code == rules.NOT_FREE_DAYS_OFF:
        return DAY_OFF_STATE
    return BUSY_STATE  # on another booking then, or booked elsewhere that day (a ski lesson)


def _why_words(code: str, about, ev: dict) -> str:
    """rules.why_not's answer in words ("" for none, or for the booking itself)."""
    if code == rules.NOT_FREE_TIME_OFF:
        return ON_TIME_OFF
    if code == rules.NOT_FREE_BUSY:
        if str(about.get("event_id")) == str(ev["event_id"]):
            return ""
        return f"already on {words.title(about) or 'another booking'} then ({rules.fmt_range(about['start'], about['end'])})"
    if code == rules.NOT_FREE_HOURS:
        return f"would go over {float(about):g} hours this week"
    if code == rules.NOT_FREE_DAYS_OFF:
        return f"would have fewer than {int(about)} day{'' if int(about) == 1 else 's'} off this week"
    return ""


# A ski lesson's Who could cover list, after a person's week ("" for Same resort, the first list).
SKI_LIST_ABOUT = {"same_resort": "", "resort_change": " (resort change)", "call_list": " (call list)"}


def _week_words(p: dict, today: date | None = None) -> str:
    """'this week', or 'in the week of Mon Dec 28' when the booking (the person's `week_of`, rank_people's) isn't
    in Utah's this week (`today`, by default data.mountain_now)."""
    week_of = p.get("week_of")
    if week_of is None:
        return "this week"
    today = today or _today()
    return "this week" if rules.week_start(today) == week_of else f"in the week of {week_of:%a %b} {week_of.day}"


def hours_words(p: dict, *, today: date | None = None) -> str:
    """One of rank_people's people's hours in words, the week named as why_line names it: '22 of 41 hours this
    week', '7 hours in the week of Mon Dec 28' (for a list's own row: Who could cover, the Assign form's picker)."""
    return _hours_words(p.get("hours_this_week") or 0.0, p.get("limit"), p.get("week_of"),
                        (today or _today()) if p.get("week_of") is not None else None)


def _about(p: dict) -> str:
    if p.get("words") and p.get("list") in SKI_LIST_ABOUT:  # one of a ski lesson's Who could cover (skicover)
        return f"{_first(p['name'])} has {p['words']}{SKI_LIST_ABOUT[p['list']]}"
    usual = {needs.USUAL_YES: ", usually works then", needs.USUAL_NO: ", outside their usual hours"}.get(p["usual"], "")
    who = f" ({p['role_words']})" if p.get("role_words") else ""
    return f"{_first(p['name'])}{who} has {_h(p['hours_this_week'])} {_week_words(p)}{usual}"


# "Sam (Instructor · Level 3) has 3.5 h this week, usually works then" (Details' best fit says why with it; the
# week named when it isn't this one, "in the week of Mon Dec 28"); for a ski lesson's people, their week's lessons:
# "Sam has 1 equipment lesson · 4 lessons this week (resort change)".
about = _about
first_name = _first


def _rank(p: dict) -> float:
    """A fix's rank from its person (lower first): their place in rank_people's one order. Without one (a person
    from elsewhere): the fewest hours this week; for a ski lesson's people, their lists' own order (skicover: Same
    resort, Resort change, Call list; fewest equipment lessons, then lessons)."""
    if p.get("rank") is not None:
        return float(p["rank"])
    if p.get("list") in skicover.LISTS:
        return float(skicover.LISTS.index(p["list"]) * 10000 + int(p.get("equipment_lessons") or 0) * 100
                     + int(p.get("lessons") or 0))
    return float(p["hours_this_week"])


def _swap(ev: dict, p: dict, sid: str, who: str, on: bool = False) -> Fix:
    return Fix(f"Swap in {p['name']}" + (f" · {_short(ev)}" if on else ""),
               f"{p['name']} takes {who}'s place on {_title(ev)} ({_when(ev)}). {_about(p)}.",
               ({"event_id": ev["event_id"], "kind": "staff", "value": p["staff_id"], "replaces": sid},),
               f"Swapped in {p['name']} for {who} on {_title(ev)}. {SAVED}", _rank(p))


def _add(ev: dict, p: dict) -> Fix:
    return Fix(f"Add {p['name']}", f"{p['name']} goes on {_title(ev)} ({_when(ev)}). {_about(p)}.",
               ({"event_id": ev["event_id"], "kind": "staff", "value": p["staff_id"], "replaces": ""},),
               f"Added {p['name']} to {_title(ev)}. {SAVED}", _rank(p))


def add_options(ev: dict, events: pd.DataFrame, staff: pd.DataFrame, plans, n: int = LIMIT, *,
                ski=None) -> list[Fix]:
    """"Add <name>" for a booking that still needs an instructor or more staff (`ski`: as free_people)."""
    return [_add(ev, p) for p in free_people(ev, events, staff, plans, n=n, ski=ski)]


def best_add(ev: dict, events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, plans,
             n: int = LIMIT, *, ski=None, mine=(), instead_of: str = "") -> tuple[Fix, pd.DataFrame, dict] | None:
    """The best fit for a booking that still needs an instructor or more staff (Details' How to fix): of the people
    free for the whole booking who can do it, in rank_people's one order (already at work, usually works then, the
    fewest hours this week, `mine`: My programs; never by seniority), the first whose adding breaks no conflict (the
    first of them, but for a rule the staff checks can't see; a check, such as outside their weekly hours, never
    moves anyone down the one order, so Open needs' best fit, rank_people's first, is this one too), else the one
    that breaks the fewest rules. Returns (the fix, what adding them would break: the new hits planning.preview
    gives, the rules over the booking's week with them in, so it is said before anyone presses the button, and the
    person as rank_people has them). None when nobody qualified is free then. A ski sheet lesson, given `ski`: of its
    Who could cover lists, in their order (never anyone not checked off for it). `instead_of`: someone on it the pick
    takes the place of (a swap, `replaces`: the one on time off then, as need_of gives it), so the hit about
    them settles too; "" adds the pick beside whoever is on it."""
    people = rank_people(ev, events, staff, plans, mine=mine, ski=ski, instead_of=instead_of)[:n]
    if not people:
        return None
    trial = planning.Trial(events, staff, resources, plans, pd.Timestamp(ev["start"]).date())
    who = str((_person(staff, instead_of) or {}).get("name") or instead_of) if instead_of else ""
    best = None
    for i, p in enumerate(people):
        f = _swap(ev, p, instead_of, who) if instead_of else _add(ev, p)
        new, _ = trial.after(list(f.rows))
        new = new[~new["severity"].isin(rules.QUIET)].reset_index(drop=True) if not new.empty else new
        conflict = bool(not new.empty and (new["severity"] == "conflict").any())
        if best is None or (conflict, len(new), i) < best[0]:
            best = ((conflict, len(new), i), f, new, p)
        if not conflict:
            break  # the first who breaks no conflict, in the people's own order (a check is said, never skipped)
    (conflict, _, _), f, new, p = best
    return replace(f, breaks=tuple(dict.fromkeys(new["rule"])) if not new.empty else (),
                   breaks_conflict=conflict), new, p


# ---------------------------------------------------------------------------
# What one booking needs: the Assign pop-up's header (views/fill.py), Details' buttons, Conflicts' Fix it
# ---------------------------------------------------------------------------
NEED_KINDS = ("instructor", "staff", "room", "vehicle", "horse", "volunteers")  # the order a planner fills them
# The Assign form's kind for each need (store.ASSIGN_KINDS); volunteers have none: offered, never a person picked.
FORM_KIND = {"instructor": "staff", "staff": "staff", "room": "room", "vehicle": "vehicle", "horse": "horse"}
# The hits a pick settles: a person, a vehicle, a room or a horse in another's place. An hours rule, a days-off
# rule or a time block is settled some other way (Conflicts' Ways to fix it).
PICK_RULES = (*PERSON_RULES, *RESOURCE_RULES, *HORSE_RULES)
# Never filled: time off, a closure (it closes a room; the booking in it moves), a day's banner, a meeting.
NEVER_FILLED = ("time off", rules.CLOSURE, "banner", "meeting")
# Why, in words that never give a reason for time off or for not making a shift: only that it is so.
HIT_WHY = {"staff_double_booked": "{who} is double-booked then.", "on_time_off": "{who} is on time off then.",
           "outside_availability": "{who} isn't working then.", "vehicle_double_booked": "{who} is double-booked then.",
           "room_double_booked": "{who} is double-booked then.", "room_closed": "{who} is closed then.",
           "horse_double_booked": "{who} is double-booked then.", "horse_unavailable": "{who} is out then.",
           "horse_work_limit": "{who} is over its lessons for the day."}


def fix_kind(rule_id: str) -> str:
    """Which kind of pick a hit's fix is (the Assign pop-up's kind, Conflicts' Fix it): "staff", "vehicle", "room",
    "horse", or "" when no pick settles it."""
    if rule_id in rules.STAFF_RULES:
        return "staff"
    if rule_id == "vehicle_double_booked":
        return "vehicle"
    if rule_id in ("room_double_booked", "room_closed"):
        return "room"
    return "horse" if rule_id.startswith("horse_") else ""


def replaces_of(v, ev: dict, kind: str, staff: pd.DataFrame, resources: pd.DataFrame) -> str:
    """The person or resource in a hit, as the booking lists it (the Assign pop-up's "Instead of"), or ""."""
    subject = str(v.get("subject") or "")
    if kind == "staff":
        sid = person_id(subject, ev, staff) if staff is not None else None
        return sid if sid and sid in (ev.get("staff") or []) else ""
    if kind == "horse":
        return subject if subject in (ev.get("equipment") or []) else ""
    column = planning.KIND_COLUMN.get(kind)
    if not column:
        return ""
    lookup = rules.resource_lookup(resources) if resources is not None else {}
    rid = lookup.get(subject, subject)
    return next((t for t in ev.get(column) or [] if lookup.get(t, t) == rid), "")


def _hits_on(hits, event_id: str) -> list[dict]:
    """The conflicts and checks on one booking whose fix is a pick (PICK_RULES), as records."""
    if hits is None:
        return []
    rows = hits.to_dict("records") if isinstance(hits, pd.DataFrame) else [dict(h) for h in hits]
    return [h for h in rows if h.get("severity") in ("conflict", "check") and h.get("rule_id") in PICK_RULES
            and event_id in [str(i) for i in (h.get("event_ids") or ())]]


def _short_name(staff: pd.DataFrame | None, staff_id: str) -> str:
    """'Wren G.' for a staff id ("Someone" for one the staff list doesn't have: never an id)."""
    from .people import short_name
    p = _person(staff, staff_id) if staff is not None and not staff.empty else None
    return short_name(p["name"]) if p is not None and p.get("name") else "Someone"


def why_of(h, kind: str, what: str, staff: pd.DataFrame | None = None) -> str:
    """Why a hit's fix is a pick in `what`'s place, in plain words ("Wren G. is double-booked then.", "Van 12 is
    double-booked then."; a rule with no words of its own, "Wren G.: Over weekly hours."), never a reason."""
    who = _short_name(staff, what) if kind == "staff" else str(h.get("subject") or what)
    words = HIT_WHY.get(str(h.get("rule_id") or ""), "{who}: " + str(h.get("rule") or "").rstrip(".") + ".")
    return words.replace("{who}", who)


def need_of(ev: dict, hits=None, *, staff: pd.DataFrame | None = None,
            resources: pd.DataFrame | None = None) -> list[dict]:
    """What one booking needs, in the order a planner fills it (NEED_KINDS): each {"kind", "count", "replaces",
    "why", "settles"}.

    - kind: "instructor", "staff", "room", "vehicle", "horse" or "volunteers";
    - replaces: whom or what a pick takes the place of (a swap), "" to add one beside them;
    - why: plain words ("Wren G. is on time off then."), never a reason for time off or for not making a shift;
    - settles: the keys of the hits on it a pick in that place would settle;
    - check: True when only a check asks for it (a pick outside someone's usual hours, say): nothing is missing,
      so it is said as a check ("ⓘ Check: …"), never as "No instructor".

    From needs.needs_of with time off in (away.py's mark): someone on it on time off then is a swap, so the
    time-off conflict settles with it; someone who said they can't make it is off it already, so the need is an
    add. Then the booking's own hits (`hits`: rules.run_all_checks' frame or its records) whose fix is a pick: the
    person, room, vehicle or horse in it is replaced. Volunteers are a count only: offered, never a person picked.
    `staff` names people; `resources` matches a room or a vehicle on a hit to the booking's own."""
    from . import away
    ev = dict(ev)
    if ev.get("event_type") in NEVER_FILLED or ev.get("status") == "cancelled":
        return []
    eid = str(ev.get("event_id"))
    on = [str(s) for s in (ev.get("staff") or [])]
    found = _hits_on(hits, eid)
    out: list[dict] = []

    def settles(rule_ids, replaces: str, kind: str) -> list[str]:
        return [h["key"] for h in found if h["rule_id"] in rule_ids and fix_kind(h["rule_id"]) == FORM_KIND[kind]
                and replaces_of(h, ev, FORM_KIND[kind], staff, resources) == replaces]

    gone = [s for s in away.who(ev) if s in on]
    for kind, n, detail in needs.needs_of(ev):
        if kind in ("instructor", "staff"):
            swaps = gone[:n]
            for sid in swaps:
                out.append({"kind": kind, "count": 1, "replaces": sid,
                            "why": f"{_short_name(staff, sid)} is on time off then.",
                            "settles": settles(("on_time_off",), sid, kind)})
            left = n - len(swaps)
            if left > 0:
                tags = [str(t) for t in (ev.get("tags") or [])]
                said = [t.split(":", 1)[1] for t in tags if t.startswith(planning.DECLINED_TAG + ":")]
                if swaps and "time off" in detail:  # said once, by the swap above
                    detail = detail.split(". ")[0]
                words = (f"{' and '.join(dict.fromkeys(_short_name(staff, s) for s in said))} can't make it."
                         if said and planning.UNCOVERED_TAG in tags else
                         detail if detail.endswith(".") else f"{detail}.")
                out.append({"kind": kind, "count": left, "replaces": "", "why": words, "settles": []})
        else:
            out.append({"kind": kind, "count": int(n), "replaces": "",
                        "why": detail if detail.endswith(".") else f"{detail}.", "settles": []})
    # The booking's own hits whose fix is a pick: the one in it is replaced (once each).
    taken = {(FORM_KIND[x["kind"]], x["replaces"]) for x in out if x["kind"] in FORM_KIND and x["replaces"]}
    for h in found:
        form = fix_kind(h["rule_id"])
        what = replaces_of(h, ev, form, staff, resources)
        if not what:
            continue
        if (form, what) in taken:
            for x in out:  # its hit settles with the need already there (time off, said above)
                if x["kind"] in FORM_KIND and FORM_KIND[x["kind"]] == form and x["replaces"] == what \
                        and h["key"] not in x["settles"]:
                    x["settles"].append(h["key"])
            continue
        taken.add((form, what))
        kind = form if form != "staff" else ("instructor" if ev.get("event_type") in C.PROGRAM_EVENT_TYPES
                                             and len(on) == 1 else "staff")
        out.append({"kind": kind, "count": 1, "replaces": what, "why": why_of(h, form, what, staff),
                    "settles": [h["key"]], "check": h.get("severity") == "check"})
    order = {k: i for i, k in enumerate(NEED_KINDS)}
    return sorted(out, key=lambda x: order.get(x["kind"], len(order)))


def _person_fixes(v, evs, events, staff, plans, ski=None) -> list[Fix]:
    work = [e for e in evs if e.get("event_type") != "time off" and not e.get("all_day")]
    out: list[Fix] = []
    for i, ev in enumerate(_move_first(work) if v["rule_id"] == "staff_double_booked" else work):
        sid = person_id(v["subject"], ev, staff)
        if sid is None or sid not in (ev.get("staff") or []):
            continue
        for p in free_people(ev, events, staff, plans, instead_of=sid, n=3 if i == 0 else 2, ski=ski):
            out.append(_swap(ev, p, sid, v["subject"], on=len(work) > 1))
    return out


def _person_week(name: str, week: date, events: pd.DataFrame, staff: pd.DataFrame) -> tuple[str | None, list[dict]]:
    sid = person_id(name, None, staff)
    if sid is None:
        return None, []
    last = week + timedelta(days=6)
    act = rules.active(events)
    mine = act[act["staff"].apply(lambda s: sid in s) & (act["start"].dt.date >= week)
               & (act["start"].dt.date <= last) & ~act["all_day"].astype(bool) & (act["event_type"] != "time off")]
    return sid, mine.to_dict("records")


def _hours_fixes(v, events, staff, plans, ski=None) -> list[Fix]:
    """Over the weekly hours (or a specialist over target): give one booking away. Too few days off: give
    every booking on their lightest day away. (`ski`: as free_people, for the lessons on the ski sheet.)"""
    week = rules.week_start(pd.Timestamp(v["date"]).date())
    sid, mine = _person_week(v["subject"], week, events, staff)
    if sid is None or not mine:
        return []
    who = v["subject"]
    if v["rule_id"] == "days_off":
        by_day: dict[date, list[dict]] = {}
        for ev in mine:
            by_day.setdefault(pd.Timestamp(ev["start"]).date(), []).append(ev)
        out = []
        for d, evs in sorted(by_day.items(), key=lambda kv: (sum(_hours(e) for e in kv[1]), kv[0]))[:3]:
            rows, takers = [], []
            for ev in sorted(evs, key=lambda e: e["start"]):
                pick = free_people(ev, events, staff, plans, instead_of=sid, n=1, ski=ski)
                if not pick:
                    break
                rows.append({"event_id": ev["event_id"], "kind": "staff", "value": pick[0]["staff_id"], "replaces": sid})
                takers.append(pick[0]["name"])
            if len(rows) != len(evs):
                continue
            names = ", ".join(dict.fromkeys(takers))
            day = f"{d:%a %b} {d.day}"
            n = len(rows)
            out.append(Fix(f"Free up {day} for {_first(who)}",
                           f"{names} take{'s' if len(set(takers)) == 1 else ''} {who}'s "
                           f"{n} booking{'' if n == 1 else 's'} on {day}, so {_first(who)} gets that day off.",
                           tuple(rows), f"{_first(who)} has {day} off now ({names} cover{'s' if len(set(takers)) == 1 else ''} it). "
                           f"{SAVED}", sum(_hours(e) for e in evs)))
        return out
    if v["rule_id"] == "specialist_hours" and not _over(v):
        return []  # under target: they need more work, not less
    total = _week_hours(mine, sid)
    limit = rules.hour_limit(_person(staff, sid) or {"hourly": False}) if v["rule_id"] == "weekly_hours" else \
        rules.specialist_range()[1]
    excess = max(0.0, total - (limit or total))
    # What each booking takes off their week (overlaps counted once), then the ones that bring them under
    # first (the smallest of those), then the biggest.
    gain = {e["event_id"]: total - _week_hours([x for x in mine if x["event_id"] != e["event_id"]], sid) for e in mine}
    order = sorted(mine, key=lambda e: (gain[e["event_id"]] < excess,
                                        gain[e["event_id"]] if gain[e["event_id"]] >= excess else -gain[e["event_id"]]))
    out = []
    for ev in order[:3]:
        for p in free_people(ev, events, staff, plans, instead_of=sid, n=1, ski=ski):
            f = _swap(ev, p, sid, who)
            out.append(replace(f, label=f"Give {_short(ev)} to {p['name']}",
                               changes=f"{p['name']} takes {_title(ev)} ({_when(ev)}); {_first(who)} drops to "
                                       f"{_h(total - gain[ev['event_id']])}. {_about(p)}.",
                               rank=abs(gain[ev["event_id"]] - excess)))
    return out


def _over(v) -> bool:
    """A specialist over target (not under it)."""
    return str(v.get("recommendation") or "").startswith("Move")


# ---------------------------------------------------------------------------
# Vehicles, rooms, horses
# ---------------------------------------------------------------------------
def _resource_fixes(v, evs, events, resources) -> list[Fix]:
    """Another room or vehicle free then, in places' one order (places.rank_rooms, rank_vehicles: the rooms this
    program uses most, never a lodge room for a program or a room only meetings use; a vehicle of the same kind with
    the seats, never a trailer in place of one that carries people), so the first offered here is the first Fill this
    booking and Vehicles & rooms offer."""
    from . import places
    kind, col = RESOURCE_RULES[v["rule_id"]]
    types = (("vehicle",) if kind == "vehicle" else rules.CLOSED_PLACE_TYPES if v["rule_id"] == "room_closed"
             else ("room", "lodge room"))
    lookup = rules.resource_lookup(resources[resources["resource_type"].isin(types)])
    every = rules.resource_lookup(resources)  # every place a busy booking may name, for what is free then
    label = str(v["subject"])
    rid = lookup.get(label, label)
    act = rules.active(events)
    pool = set(resources.loc[resources["resource_type"].isin(("vehicle",) if kind == "vehicle" else
                                                             (*places.ROOM_TYPES, places.LODGE)), "resource_id"])
    evs = [e for e in evs if e.get("event_type") != rules.CLOSURE]  # a closure never moves: its booking does
    out = []
    for i, ev in enumerate(_move_first(evs)):
        token = next((t for t in ev[col] if lookup.get(t, t) == rid), None)
        if token is None:
            continue
        on_ev = {every.get(t, t) for t in ev[col]}
        at = act[(act["start"] < ev["end"]) & (act["end"] > ev["start"]) & (act["event_id"] != ev["event_id"])]
        busy = {every.get(t, t) for ts in at[col] for t in ts}
        free = sorted(pool - busy - on_ev)
        ranked = (places.rank_vehicles(ev, resources, free_ids=free, instead=token) if kind == "vehicle" else
                  places.rank_rooms(ev, resources, events, free_ids=free, instead=token))
        if not ranked:
            continue
        kind_word = places.kind_word(label) if kind == "vehicle" else ""
        need = places.head_count(ev)
        for j, r in enumerate(ranked[:2 if i == 0 else 1]):
            seats = ""
            if kind == "vehicle":
                n = r.get("seats")
                other = bool(kind_word) and places.kind_word(r["name"]) != kind_word
                if n:
                    seats = (f" {r['name']} has {n} seats, enough for the {need} booked." if need and n >= need
                             else f" {r['name']} has {n} seats.")
                if other and not (need and n and n >= need):
                    seats += " Check it seats the group."
            out.append(Fix(f"Move to {r['name']}" + (f" · {_short(ev)}" if len(evs) > 1 else ""),
                           f"{_title(ev)} ({_when(ev)}) uses {r['name']} instead of {label}. {r['name']} is free "
                           f"then.{seats}",
                           ({"event_id": ev["event_id"], "kind": kind, "value": r["value"], "replaces": token},),
                           f"{_title(ev)} uses {r['name']} now. {SAVED}", float(i * 10 + j)))
    return out


def _horse_load(events: pd.DataFrame, resources: pd.DataFrame) -> tuple[dict, dict, list[tuple[dict, str]]]:
    rows = rules._horse_rows(events, resources)
    per_day: dict[tuple[str, date], int] = {}
    per_week: dict[tuple[str, date], int] = {}
    for ev, h in rows:
        d = pd.Timestamp(ev["start"]).date()
        per_day[(h, d)] = per_day.get((h, d), 0) + 1
        per_week[(h, rules.week_start(d))] = per_week.get((h, rules.week_start(d)), 0) + 1
    return per_day, per_week, rows


def _horse_fixes(v, evs, events, resources, plans) -> list[Fix]:
    horse = str(v["subject"])
    roster = planning.roster(plans, resources)
    if roster.empty:
        return []
    per_day, per_week, rows = _horse_load(events, resources)
    targets = [e for e in evs if horse in (e.get("equipment") or [])]
    if v["rule_id"] == "horse_work_limit":
        targets = sorted(targets, key=lambda e: e["start"], reverse=True)[:2]  # the latest lessons first
    elif v["rule_id"] == "horse_double_booked":
        targets = _move_first(targets)
    out = []
    for i, ev in enumerate(targets):
        d = pd.Timestamp(ev["start"]).date()
        busy = {h for e, h in rows if e["event_id"] != ev["event_id"] and e["start"] < ev["end"] and e["end"] > ev["start"]}
        picks = []
        for r in roster.to_dict("records"):
            h = r["name"]
            if h == horse or h in (ev.get("equipment") or []) or r["status"] == "retired" or h in busy \
                    or planning.horse_out(plans, h, d):
                continue
            daily, weekly = planning.horse_limits(plans, h)
            today_n, week_n = per_day.get((h, d), 0), per_week.get((h, rules.week_start(d)), 0)
            if (daily and today_n + 1 > daily) or (weekly and week_n + 1 > weekly):
                continue
            picks.append((today_n, week_n, h))
        for today_n, week_n, h in sorted(picks)[:3 if i == 0 else 1]:
            out.append(Fix(f"Use {h}" + (f" · {_short(ev)}" if len(targets) > 1 else ""),
                           f"{h} takes {horse}'s place in {_title(ev)} ({_when(ev)}). {h} has "
                           f"{today_n} other lesson{'' if today_n == 1 else 's'} that day.",
                           ({"event_id": ev["event_id"], "kind": "horse", "value": h, "replaces": horse},),
                           f"{h} is on {_title(ev)} instead of {horse}. {SAVED}", float(today_n * 10 + week_n)))
    return out


# ---------------------------------------------------------------------------
# Another time
# ---------------------------------------------------------------------------
def _time_targets(v, evs) -> list[dict]:
    rid = v["rule_id"]
    if rid == "block_capacity":
        return list(reversed(evs))[:2]  # its events are ranked, the ones to move last
    if rid == "program_vs_session":
        return [e for e in evs if e.get("event_type") != "session"][:1] or evs[-1:]
    if rid in ("double_booked_program", "bike_sharing", "equipment_pool"):
        return _move_first(evs)[:2]
    return evs[:1]


def _time_fixes(v, evs, events, staff, resources, today: date | None, now=None) -> list[Fix]:
    """Moves to the nearest free blocks; given `now`, only blocks that start after it (a block that has started
    is no place to move a booking to)."""
    out = []
    for i, ev in enumerate(_time_targets(v, evs)):
        codes = rules.codes_of(ev)
        if not codes or ev.get("all_day"):
            continue
        d = pd.Timestamp(ev["start"]).date()
        first = max(d - timedelta(days=3), today) if today else d - timedelta(days=3)
        last = d + timedelta(days=7)
        if first > last:
            continue
        size = next((int(x) for x in (ev.get("booked"), ev.get("capacity")) if x is not None and pd.notna(x) and x > 0), 1)
        btype = ev["event_type"] if ev.get("event_type") in C.PROGRAM_EVENT_TYPES else "day group"
        others = events[events["event_id"] != ev["event_id"]]
        found = rules.find_availability(others, staff, resources, first, last, codes[0], size, "I", btype)
        if found.empty:
            continue
        found = found[(found["status"] == "Open") & (found["start"] != pd.Timestamp(ev["start"]))]
        if now is not None:
            found = found[found["start"] > pd.Timestamp(now)]
        if found.empty:
            continue
        start0 = pd.Timestamp(ev["start"])
        # The booking keeps its own length, starting where the block starts: a 1-hour lesson moved into
        # a 3-hour block stays 1 hour (and counts 1 hour toward its staff's week). A block too short for
        # it is no place to move it.
        length = pd.Timestamp(ev["end"]) - start0
        found = found[(found["end"] - found["start"]) >= length]
        if found.empty:
            continue
        found = found.assign(_d=(found["date"].apply(lambda x: abs((x - d).days))),
                             _t=(found["start"].apply(lambda s: abs((s.hour * 60 + s.minute) - (start0.hour * 60 + start0.minute)))))
        for r in found.sort_values(["_d", "_t"]).head(3 if i == 0 else 1).to_dict("records"):
            new = {"start": r["start"], "end": r["start"] + length, "all_day": False}
            out.append(Fix(f"Move to {_when(new)}" + (f" · {_short(ev)}" if len(evs) > 1 else ""),
                           f"{_title(ev)} moves from {_when(ev)} to {_when(new)}, a block with room for it. "
                           "Change it in Outlook or Salesforce too once it's settled.",
                           ({"event_id": ev["event_id"], "kind": planning.MOVE,
                             "value": planning.span_text(new["start"], new["end"]),
                             "replaces": planning.span_text(ev["start"], ev["end"])},),
                           f"{_title(ev)} moves to {_when(new)} in Roundup. {SAVED} The booking itself still "
                           "moves in Outlook or Salesforce.", float(i * 100 + r["_d"] * 10 + r["_t"] / 60)))
    return out


# ---------------------------------------------------------------------------
# All of it
# ---------------------------------------------------------------------------
def none_words(rule_id: str, v=None) -> str:
    if rule_id in PERSON_RULES:
        return NONE_WORDS["person"]
    if rule_id == "specialist_hours" and v is not None and not _over(v):
        return NONE_WORDS["more hours"]
    if rule_id in HOURS_RULES:
        return NONE_WORDS["hours"]
    if rule_id == "room_closed":
        return NONE_WORDS["closed room"]
    if rule_id in RESOURCE_RULES:
        return NONE_WORDS[RESOURCE_RULES[rule_id][0]]
    if rule_id in HORSE_RULES:
        return NONE_WORDS["horse"]
    if rule_id in TIME_RULES:
        return NONE_WORDS["time"]
    if rule_id == "volunteer_unfilled":
        return NONE_WORDS["volunteers"]
    return NONE_WORDS["other"]


def candidates(v, events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, plans,
               today: date | None = None, *, ski=None, now=None) -> list[Fix]:
    """Every fix worth trying for a hit, before the rules judge them (`ski`: as free_people; `now`: as options, and
    a swap, an add, another room or horse only on a booking that hasn't started by then, _to_come)."""
    rid = v["rule_id"]
    evs = _evs(v, events)
    if rid in PERSON_RULES:
        return _to_come(_person_fixes(v, evs, events, staff, plans, ski), events, now)
    if rid in HOURS_RULES:
        return _to_come(_hours_fixes(v, events, staff, plans, ski), events, now)
    if rid in RESOURCE_RULES:
        return _to_come(_resource_fixes(v, evs, events, resources), events, now)
    if rid in HORSE_RULES:
        return _to_come(_horse_fixes(v, evs, events, resources, plans), events, now)
    if rid in TIME_RULES:
        return _time_fixes(v, evs, events, staff, resources, today, now)
    return []


def _to_come(found: list[Fix], events: pd.DataFrame, now) -> list[Fix]:
    """The fixes whose bookings haven't started by `now` (naive, Utah's clock; None keeps them all): a swap or another
    room on a booking that is under way or over changes nothing anyone can still act on (cp3a #15). A move keeps its
    own check (_time_fixes); a Roundup duty's row is kept."""
    if now is None or not found or events.empty:
        return found
    starts = dict(zip(events["event_id"].astype(str), pd.to_datetime(events["start"])))
    cut = pd.Timestamp(now)

    def started(row: dict) -> bool:
        start = starts.get(str(row.get("event_id") or ""))
        return row.get("kind") != planning.MOVE and start is not None and start <= cut

    return [f for f in found if not any(started(r) for r in f.rows)]


def _day_of(row: dict, events: pd.DataFrame) -> date | None:
    if row.get("kind") == planning.MOVE:
        span = planning.span_of(row["value"])
        return span[0].date() if span else None
    hit = events[events["event_id"] == row["event_id"]]
    return pd.Timestamp(hit.iloc[0]["start"]).date() if not hit.empty else None


def judge(v, found: list[Fix], events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame,
          plans) -> list[Fix]:
    """Each fix with what it would break (the rules over its week, with it in) and whether it settles the
    hit; the ones that settle it first, then those that break nothing, then by rank."""
    if not found:
        return []
    days = [d for f in found for r in f.rows for d in [_day_of(r, events)] if d is not None]
    hit_day = pd.Timestamp(v["date"]).date()
    days.append(hit_day)
    trial = planning.Trial(events, staff, resources, plans, min(days), max(days))
    out = []
    for f in found:
        new, after = trial.after(list(f.rows))
        live = after[~after["severity"].isin(rules.QUIET)] if not after.empty else after
        new = new[~new["severity"].isin(rules.QUIET)] if not new.empty else new
        same = new[(new["rule_id"] == v["rule_id"]) & (new["subject"] == v["subject"])] if not new.empty else new
        solves = (live.empty or v["key"] not in set(live["key"])) and same.empty
        other = new.drop(same.index) if not new.empty else new
        names = tuple(dict.fromkeys(other["rule"])) if not other.empty else ()
        out.append(replace(f, breaks=names, solves=bool(solves),
                           breaks_conflict=bool(not other.empty and (other["severity"] == "conflict").any())))
    return sorted(out, key=lambda f: (not f.solves, f.breaks_conflict, len(f.breaks), f.rank))


def options(v, events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, plans,
            limit: int = LIMIT, today: date | None = None, *, ski=None, now=None) -> tuple[list[Fix], str]:
    """(the best few fixes, best first; the words to show when there are none). A fix that doesn't settle
    the hit on its own is offered only when none does. `ski`: as free_people, for the lessons on the ski sheet.
    `now` (naive, Utah's clock): a move goes only to a block that starts after it."""
    if v["severity"] not in ("conflict", "check"):
        return [], ""
    found = judge(v, candidates(v, events, staff, resources, plans, today, ski=ski, now=now), events, staff,
                  resources, plans)
    settles = [f for f in found if f.solves]
    return (settles or found)[:limit], none_words(v["rule_id"], v)


# ---------------------------------------------------------------------------
# A published move the rest of the schedule hasn't caught up with
# ---------------------------------------------------------------------------
# A move fix, once published, gives the booking its new time in Roundup. A copy of the same booking in
# another system (a class's Salesforce offering beside its calendar entry) keeps the old time until someone
# changes it there, so the hit can stay listed with that copy. When that copy at the new time would settle
# the hit, it isn't unsolved: it is waiting for that system, and the card says so ("waiting" counts like
# "In hand"). When it wouldn't (the move helps but doesn't settle it, or the problem isn't the time), the
# hit stays to review.
WAITING = "waiting"
_TWIN_MINUTES = 30  # rules.same_booking: the same booking, seen in two systems, starts within half an hour
# Hits a move never settles, only changes when they show: volunteers still needed (a lesson moved further
# out drops out of the days the check looks at) and a booking that needs a request first.
NOT_ABOUT_TIME = ("volunteer_unfilled", "oc_groups_by_request")


def published_moves(events: pd.DataFrame, plans) -> list[dict]:
    """Published moves the schedule (merged) has at their new time: {"event_id", "title", "source", "codes",
    "was", "to"}."""
    a = getattr(plans, "assignments", None)
    if a is None or a.empty or events.empty or "kind" not in a.columns:
        return []
    moves = a[(a["kind"] == planning.MOVE) & (a["status"] == "published")]
    if moves.empty:
        return []
    by_id = events.drop_duplicates("event_id").set_index("event_id")
    out = []
    for m in moves.sort_values("id").to_dict("records"):
        was, to = planning.span_of(m.get("replaces")), planning.span_of(m.get("value"))
        if was is None or to is None or m["event_id"] not in by_id.index:
            continue
        ev = by_id.loc[m["event_id"]]
        if pd.Timestamp(ev["start"]).floor("min") != to[0].floor("min"):
            continue  # left out (its time changed in its source) or moved again since: nothing waits on it
        out.append({"event_id": m["event_id"], "title": ev["title"], "source": ev["source"],
                    "codes": set(rules.codes_of(ev)), "was": was, "to": to})
    return out


def stale_copies(events: pd.DataFrame, moves: list[dict]) -> dict[str, tuple[dict, dict]]:
    """{event_id: (the copy, its move)} for every booking that is a copy, in another system, of a booking
    Roundup moved (published), still at the time the move was planned from (matched the way
    rules.same_booking matches them). Each move is looked for once, over the whole schedule."""
    out: dict[str, tuple[dict, dict]] = {}
    if not moves or events.empty:
        return out
    starts = events["start"]
    for m in moves:
        near = events[(events["event_id"] != m["event_id"]) & (events["source"] != m["source"])
                      & ((starts - m["was"][0]).abs() <= pd.Timedelta(minutes=_TWIN_MINUTES))
                      & (starts.dt.floor("min") != m["to"][0].floor("min"))]
        for y in near.to_dict("records"):
            if y["event_id"] not in out and m["codes"] & set(rules.codes_of(y)):
                out[y["event_id"]] = (y, m)
    return out


def _copies_in(v, copies: dict[str, tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    """(copy, move) for each of a hit's bookings that is a stale copy."""
    return [copies[i] for i in dict.fromkeys(str(x) for x in (v["event_ids"] or ())) if i in copies]


def waiting_on(v, events: pd.DataFrame, plans, moves: list[dict] | None = None,
               copies: dict[str, tuple[dict, dict]] | None = None) -> dict | None:
    """A published move whose copy, in another system, is one of a hit's bookings and still has the time the
    move was planned from. {"title", "to", "source"} (the moved booking, its new time, and the system still
    showing the old one), or None. It doesn't say whether that copy catching up would settle the hit:
    mark_waiting works that out."""
    if copies is None:
        copies = stale_copies(events, published_moves(events, plans) if moves is None else moves)
    found = _copies_in(v, copies)
    if not found:
        return None
    y, m = found[0]
    return {"title": m["title"], "to": m["to"], "source": y["source"]}


def hits_once_caught_up(pairs: list[tuple[dict, dict]], events: pd.DataFrame, staff: pd.DataFrame,
                        resources: pd.DataFrame, plans, today: date | None = None) -> pd.DataFrame:
    """The hits that still count (not approved or cleared) over the weeks involved, with each copy at its
    booking's new time: the schedule as it will be once the other system has caught up. Reviews apply as
    they do on the page (rulesettings.apply_reviews: one of a hit that has changed since doesn't)."""
    rows, days = [], []
    for i, (y, m) in enumerate(pairs):
        start, end = pd.Timestamp(y["start"]), pd.Timestamp(y["end"])
        rows.append({"id": -1 - i, "event_id": y["event_id"], "kind": planning.MOVE, "status": "published",
                     "value": planning.span_text(*m["to"]), "replaces": planning.span_text(start, end)})
        days += [start.date(), m["to"][0].date()]
    first = rules.week_start(min(days))
    last = rules.week_start(max(days)) + timedelta(days=6)
    week = events[(events["start"].dt.date <= last) & (events["end"].dt.date >= first)]
    moved = planning.merge(week, planning.Plans(assignments=pd.DataFrame(rows)), staff)
    reviews = getattr(plans, "reviews", None)
    found = rules.run_all_checks(moved, staff, planning.resources_with(resources, moved, plans),
                                 (first.isoformat(), last.isoformat()), replace(plans, reviews=pd.DataFrame()),
                                 today)
    found = rulesettings.apply_reviews(found, reviews)
    return found[~found["severity"].isin(rules.QUIET)] if not found.empty else found


def settled(v, after: pd.DataFrame, before: set[str]) -> bool:
    """Is nothing of a hit left in `after` (the hits once something changed)? Not the hit itself, and no new
    hit of its rule on any of its bookings (what is left of it: three programs still in a block that allows
    two, or the copy breaking the same rule at its new time). Hits that were there already (`before`, their
    keys) are others' and don't count."""
    if after.empty:
        return True
    ids = {str(i) for i in (v["event_ids"] or ())}
    same = after[after["rule_id"] == v["rule_id"]]
    return not any(k == v["key"] or (k not in before and ids & {str(i) for i in (e or ())})
                   for k, e in zip(same["key"], same["event_ids"]))


def mark_waiting(found: pd.DataFrame, events: pd.DataFrame, plans, staff: pd.DataFrame, resources: pd.DataFrame,
                 today: date | None = None) -> pd.DataFrame:
    """Open hits (nobody has them in hand) that only wait on a published move: review_state "waiting". One of
    the hit's bookings is a copy still at the old time, and with every such copy at its booking's new time
    nothing of the hit is left (`settled`). A move that helps but doesn't settle it, or a problem that isn't
    about the time (NOT_ABOUT_TIME), leaves it to review. `today` as the rules were run with."""
    if found.empty or "review_state" not in found.columns:
        return found
    copies = stale_copies(events, published_moves(events, plans))
    if not copies:
        return found
    state = found["review_state"].fillna("").astype(str)
    open_ = (found["severity"].isin(["conflict", "check"]) & state.isin(["", rulesettings.CHANGED])
             & ~found["rule_id"].isin(NOT_ABOUT_TIME))
    before, tried, keys = set(found["key"]), {}, set()
    for r in found[open_].to_dict("records"):
        pairs = _copies_in(r, copies)
        if not pairs:
            continue
        ident = tuple(y["event_id"] for y, _ in pairs)
        if ident not in tried:  # the rules run once for each set of copies
            tried[ident] = hits_once_caught_up(pairs, events, staff, resources, plans, today)
        if settled(r, tried[ident], before):
            keys.add(r["key"])
    if not keys:
        return found
    out = found.copy()
    out.loc[out["key"].isin(keys), "review_state"] = WAITING
    return out


def judge_adds(ev: dict, found: list[Fix], events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame,
               plans) -> list[Fix]:
    """"Add <name>" fixes with what each would break (no hit to settle)."""
    if not found:
        return []
    d = pd.Timestamp(ev["start"]).date()
    trial = planning.Trial(events, staff, resources, plans, d)
    out = []
    for f in found:
        new, _ = trial.after(list(f.rows))
        new = new[~new["severity"].isin(rules.QUIET)] if not new.empty else new
        out.append(replace(f, breaks=tuple(dict.fromkeys(new["rule"])) if not new.empty else (),
                           breaks_conflict=bool(not new.empty and (new["severity"] == "conflict").any())))
    return sorted(out, key=lambda f: (f.breaks_conflict, len(f.breaks), f.rank))
