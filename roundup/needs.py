"""Open needs: what still needs an instructor, staff, volunteers or a horse, and who could help.

Staff asked to "spot unstaffed programs and offer help" ("sled hockey is still red") and to re-staff
fast when someone calls out. Everything here is worked out from what's already loaded:

- **Needs an instructor**: a ski lesson on the ski sheet with no instructor.
- **Needs staff**: an Outlook entry in the red "Not Staffed" category, or a Salesforce offering with
  fewer staff assigned than expected.
- **Needs volunteers**: a note line asking for people ("Volunteers: 2 needed", "Interns/Volunteer: 1
  more needed"), as on the Equestrian sheet and the Adventure Schedule.
- **Needs a horse**: an Equestrian lesson with more riders than horses assigned.
- **On time off**: a lesson whose instructors are all on time off needs an instructor, and one left with
  fewer than it needs needs staff ("The instructor on it is on time off."; roundup/away.py marks who is
  away as the schedule loads). Never a reason, never who.

Volunteers are counted, never named. Riders are a number.

Also here, so the page (views/needs.py) only draws: the ranges it shows, what it says when nothing is open,
one list of every short volunteer spot (the ski team's front- and back-of-house shifts too), what Who's free
offers to pick and assign to, and the sources each answer reads (for data.where_data_stops' one plain line).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import pandas as pd

from . import away
from . import config as C
from . import people, rules, skiseason

KINDS = {
    "instructor": {"icon": "teach", "one": "needs an instructor", "many": "need an instructor",
                   "head": "Needs an instructor"},
    "staff": {"icon": "staff", "one": "needs staff", "many": "need staff", "head": "Needs staff"},
    "horse": {"icon": "horse", "one": "needs a horse", "many": "need a horse", "head": "Needs a horse"},
    "volunteers": {"icon": "volunteer", "one": "needs volunteers", "many": "need volunteers", "head": "Needs volunteers"},
}
COLUMNS = ["event_id", "date", "start", "end", "kind", "count", "title", "department", "calendar", "detail",
           "program_code"]


def _volunteers_needed(notes: str) -> int:
    helpers = people.note_value(notes or "", people._HELPERS_HEAD_RE)
    found = people._NEEDED_RE.search(helpers)
    return int(found.group(1)) if found else 0


def needs_of(ev, time_off: bool = True) -> list[tuple[str, int, str]]:
    """(kind, how many, plain detail) for one event; [] when it has everything it needs.

    With `time_off` (the default) the instructors on time off are missing too (away.needs reads the event's
    mark): everyone on it away is an instructor needed, fewer left than it needs is staff, and a staffing need
    it had already says so. readiness.status_of asks without, and folds time off in itself."""
    found = _source_needs(ev)
    return away.needs(ev, found) if time_off else found


def _source_needs(ev) -> list[tuple[str, int, str]]:
    """What the event needs as its sources and Roundup's own plans have it, before time off."""
    from .planning import DECLINED_VOL_TAG, UNCOVERED_TAG, VOL_LEFT_TAG, volunteers_added, volunteers_listed
    out = []
    notes = ev.get("notes") or ""
    tags = [str(t) for t in (ev.get("tags") if isinstance(ev.get("tags"), (list, tuple)) else [])]
    if "NOT STAFFED" in notes:
        if ev["source"] == "ski_schedule":
            out.append(("instructor", 1, "No instructor on the ski sheet"))
        elif ev["source"] == "equestrian_schedule":
            out.append(("instructor", 1, "Booked, with no instructor on the session sheet"))
        elif ev["source"] == "roundup":
            draft = "draft" in (ev.get("tags") or [])
            out.append(("staff", 1, "A duty planned in Roundup with nobody on it yet" + (" (draft)" if draft else "")))
        else:
            out.append(("staff", 1, "In the red “Not Staffed” category on the calendar"))
    elif UNCOVERED_TAG in tags:
        # The one person on it said in Roundup they can't make it.
        kind = "instructor" if ev.get("event_type") in C.PROGRAM_EVENT_TYPES else "staff"
        out.append((kind, 1, "The person on it can't make it (said so in Roundup)"))
    elif (ev["source"] == "portal" and pd.notna(ev.get("staff_expected")) and pd.notna(ev.get("staff_assigned"))
          and ev["staff_assigned"] < ev["staff_expected"]):
        short = int(ev["staff_expected"] - ev["staff_assigned"])
        out.append(("staff", short, f"{int(ev['staff_assigned'])} of {int(ev['staff_expected'])} expected staff "
                                    "assigned in Salesforce"))
    # A volunteer who can't make it leaves a spot to fill again; one who picked a spot up in Roundup fills it,
    # once, and only when the booking doesn't list them already: invited on it, or named on its note line,
    # whose "1 needed" was then written with them in it ("vol-listed"). A pick-up the line names who then
    # can't make it opens the spot the line had them in.
    listed = volunteers_listed(ev)
    fills = [sid for sid in volunteers_added(ev) if sid not in listed]
    reopened = sum(t.startswith(DECLINED_VOL_TAG + ":") or (t.startswith(VOL_LEFT_TAG + ":")
                                                            and t.split(":", 1)[1] in listed) for t in tags)
    vols = max(0, _volunteers_needed(notes) + reopened - len(fills))
    if vols:
        out.append(("volunteers", vols, f"{vols} more volunteer{'s' if vols != 1 else ''} needed"))
    if ev["source"] == "equestrian_schedule" and pd.notna(ev.get("booked")):
        riders, horses = int(ev["booked"]), len(ev.get("equipment") or [])
        if riders > horses:
            short = riders - horses
            out.append(("horse", short, f"{riders} rider{'s' if riders != 1 else ''}, "
                                        f"{horses} horse{'s' if horses != 1 else ''} assigned"))
    return out


def open_needs(events: pd.DataFrame, first: date | None = None, last: date | None = None,
               needs_for=None, now=None) -> pd.DataFrame:
    """Every open need in the range (both ends included), soonest first. `needs_for(ev)`: what one booking still
    needs (needs_of when None); pages pass ui.Context.needs_of, which also carries what a hidden Salesforce twin
    still needs onto the row that shows it (twins.needs_of, as the TV board's band does). `now` (Utah's clock,
    todo.now_for): a booking that has ended by then needs nobody any more and is left out, as Fix first leaves it."""
    needs_for = needs_for or needs_of
    act = rules.active(events)
    if first is not None:
        act = act[act["start"].dt.date >= first]
    if last is not None:
        act = act[act["start"].dt.date <= last]
    if now is not None and not act.empty:
        act = act[act["end"] > pd.Timestamp(now)]
    rows = []
    for ev in act.to_dict("records"):
        for kind, n, detail in needs_for(ev):
            rows.append({"event_id": ev["event_id"], "date": ev["start"].date(), "start": ev["start"],
                         "end": ev["end"], "kind": kind, "count": n, "title": ev["title"],
                         "department": ev["department"], "calendar": ev.get("calendar", ""), "detail": detail,
                         "program_code": ev.get("program_code", "")})
    out = pd.DataFrame(rows, columns=COLUMNS)
    order = {k: i for i, k in enumerate(KINDS)}
    if out.empty:
        return out
    return (out.assign(_k=out["kind"].map(order)).sort_values(["start", "_k", "title"], kind="stable")
            .drop(columns="_k").reset_index(drop=True))


def counts(needs: pd.DataFrame) -> dict[str, int]:
    """Events per kind of need (an event short two volunteers counts once)."""
    if needs.empty:
        return {k: 0 for k in KINDS}
    return {k: int(needs.loc[needs["kind"] == k, "event_id"].nunique()) for k in KINDS}


def phrase(kind: str, n: int) -> str:
    """'1 needs an instructor', '3 need volunteers'."""
    k = KINDS[kind]
    return f"{n} {k['one'] if n == 1 else k['many']}"


def focus_line(need: dict) -> str:
    """What the page behind a pop-up opened for one booking says about it, so the page never reads as if
    nothing needed anyone: 'In the pop-up: AR - Sample Group · Thu Dec 17, 9:00 AM–10:15 AM · needs an
    instructor.'"""
    start, end = pd.Timestamp(need["start"]), pd.Timestamp(need["end"])
    kind = need.get("kind") or ""
    words = f" · {KINDS[kind]['one']}" if kind in KINDS else ""
    return f"In the pop-up: {need['title']} · {start:%a %b} {start.day}, {rules.fmt_range(start, end)}{words}."


def booking_focus(ev) -> dict:
    """A booking as focus_line takes it, with what it still needs from a person or a horse (an instructor, staff,
    a horse; nothing when it's covered): the Assign pop-up on Assignments is open for one."""
    kind = next((k for k, _, _ in needs_of(ev) if k in ("instructor", "staff", "horse")), "")
    return {"event_id": ev["event_id"], "title": ev["title"], "start": ev["start"], "end": ev["end"], "kind": kind}


def nothing_open(behind: bool = False, filtered: bool = False) -> str:
    """What 'What needs people' says when nothing is open. Behind a pop-up opened for one booking (named above
    the tabs) it's "nothing else"; with some programs or needs left out (the program picker, the chips) it says only
    what was checked, so "every program has its instructor" is said only when every program and need was."""
    if behind:
        return ("Nothing else is open in this range for the programs and needs picked." if filtered
                else "Nothing else is open in this range.")
    if filtered:
        return "Nothing open in this range for the programs and needs picked."
    return "Nothing open in this range: every program has its instructor, staff, volunteers and horses."


def no_spots(behind_kind: str = "") -> str:
    """What the Volunteers tab says when no spot is short. "Nothing else" only behind the pop-up for a booking's
    own volunteer spots: behind one for an instructor or staff, "else" would say that booking needs volunteers."""
    return "Nothing else needs volunteers then." if behind_kind == "volunteers" else "No volunteer spots to fill then."


# ---------------------------------------------------------------------------
# Ranges (both ends included), from the day picked at the top of Open needs
# ---------------------------------------------------------------------------
RANGES = ("The day", "This week", "Next week", "Next 14 days")


def range_days(span: str, day: date) -> tuple[date, date]:
    """First and last day of a range: "This week" runs from the day to its Sunday, "Next week" is the Monday
    to Sunday after it, "Next 14 days" is the day and the 13 after it, anything else the day alone."""
    if span == "This week":
        return day, day + timedelta(days=6 - day.weekday())
    if span == "Next week":
        monday = day + timedelta(days=7 - day.weekday())
        return monday, monday + timedelta(days=6)
    if span == "Next 14 days":
        return day, day + timedelta(days=13)
    return day, day


# ---------------------------------------------------------------------------
# Every short volunteer spot, once
# ---------------------------------------------------------------------------
SPOT_COLUMNS = ["date", "start", "end", "when", "what", "program", "spots", "event_id", "area", "shift", "role"]
SHIFT_WORDS = {"AM": "AM shift", "PM": "PM shift", "Day": "All day"}


def soon_days() -> int:
    """How many days after today a volunteer spot still to fill counts as soon: Open needs' "12 spots within 3
    days", Home's To do ("Fill 12 volunteer spots within 3 days") and the volunteer_unfilled check all count
    these days, the catalog's days_out (a rule setting), so they say the same number."""
    from . import catalog
    return int(catalog.setting("volunteer_unfilled", "days_out", 3))


def spots_soon(events: pd.DataFrame, ski_volunteers: pd.DataFrame | None, today: date,
               now: datetime | None = None) -> pd.DataFrame:
    """The volunteer spots still to fill from today through soon_days() days after it (volunteer_spots), each
    once: what Home's To do counts, and what Open needs counts "within N days" on a list that starts today."""
    return volunteer_spots(events, ski_volunteers, today, today + timedelta(days=soon_days()), now=now)


def volunteer_spots(events: pd.DataFrame, ski_volunteers: pd.DataFrame | None, first: date,
                    last: date, now: datetime | None = None) -> pd.DataFrame:
    """Every volunteer spot still to fill from first to last (both included), each once, soonest first. Given
    `now`, a booking or ski shift already over is left out: nobody can fill it any more.

    - Bookings that ask for volunteers (needs_of, kind "volunteers"): a note line such as
      "Interns/Volunteer: 2 needed", the Equestrian session sheet's open spots, less any picked up in Roundup.
      A booking that runs over several days counts once, on its first day inside the range, so one that
      started before `first` and is still on is listed too.
    - The Ski & Snowboard team's front- and back-of-house shifts that are short: skiseason.short, the same
      rows the ski page shows. A shift isn't a booking, so it has no event_id; its time is the sheet's own
      word (AM, PM, all day), and start and end are the ski sheet's half days (config.SKI_SHIFT_HALVES), to
      sort by.

    `what` is the booking's title in words (words.title), as every list of them says it. Counts only, never who.
    Pure, so the TV board can use it too.
    """
    rows = []
    on = (events[(events["end"] > pd.Timestamp(first)) & (events["start"].dt.date <= last)]
          if events is not None and not events.empty else None)
    found = open_needs(on) if on is not None and not on.empty else pd.DataFrame(columns=COLUMNS)
    found = found[found["kind"] == "volunteers"]
    # Each booking's title in words (words.title: "EAL · Sample Elementary School" on the session sheet ->
    # "Equine Assisted Learning · Sample Elementary School"), read from its own row.
    rows_of = ({str(e["event_id"]): e for e in on[on["event_id"].astype(str).isin(found["event_id"].astype(str))]
                .to_dict("records")} if not found.empty else {})
    for r in found.to_dict("records"):
        whole = (r["end"] - r["start"]) >= pd.Timedelta(hours=14)
        rows.append({"date": max(r["date"], first), "start": r["start"], "end": r["end"],
                     "when": "All day" if whole else rules.fmt_range(r["start"], r["end"]),
                     "what": _named(rows_of.get(str(r["event_id"])) or r),
                     "program": r["department"], "spots": int(r["count"]), "event_id": str(r["event_id"]),
                     "area": "", "shift": "", "role": ""})
    am, pm = C.SKI_SHIFT_HALVES["AM"], C.SKI_SHIFT_HALVES["PM"]
    for r in skiseason.short(ski_volunteers, first, last).to_dict("records"):
        a, b = {"AM": am, "PM": pm}.get(r["shift"], (am[0], pm[1]))
        role = str(r["role"] or "Volunteer")
        rows.append({"date": r["date"], "start": pd.Timestamp(datetime.combine(r["date"], a)),
                     "end": pd.Timestamp(datetime.combine(r["date"], b)),
                     "when": SHIFT_WORDS.get(r["shift"], f"{r['shift']} shift"),
                     "what": f"{str(r['area']).capitalize()}: {role}", "program": C.PROGRAM_DEPARTMENTS["SKI"],
                     "spots": int(r["short"]), "event_id": "", "area": r["area"], "shift": r["shift"],
                     "role": r["role"]})
    out = pd.DataFrame(rows, columns=SPOT_COLUMNS)
    if not out.empty and now is not None:
        out = out[pd.to_datetime(out["end"]) > pd.Timestamp(now)]
    if out.empty:
        return out
    return out.sort_values(["date", "start"], kind="stable").reset_index(drop=True)


# ---------------------------------------------------------------------------
# The sources each answer reads
# ---------------------------------------------------------------------------
# data.SourceTime keys, for the one plain line that says where a source's data stops (data.where_data_stops,
# the words Program schedules uses). What needs people reads the bookings, both program sheets and the
# volunteer shifts. Who's free reads only what says who is busy when: volunteer shifts never change that.
# Volunteer spots read the bookings that ask for volunteers, the session sheet and the volunteer shifts.
NEEDS_SOURCES = ("outlook", "sf:offerings", "ski", "equestrian", "ski_volunteers", "handson")
FREE_SOURCES = ("outlook", "sf:offerings", "ski", "equestrian")
SPOT_SOURCES = ("outlook", "equestrian", "ski_volunteers", "handson")
# Sources that hold one department's bookings only: where they stop matters only when that department is shown
# (the ski sheet's last day says nothing about Recreation).
ONE_DEPARTMENT_SOURCES = {"ski": C.PROGRAM_DEPARTMENTS["SKI"], "ski_volunteers": C.PROGRAM_DEPARTMENTS["SKI"],
                          "equestrian": C.PROGRAM_DEPARTMENTS["EAL"]}


def sources_for(keys: tuple[str, ...], departments=None) -> tuple[str, ...]:
    """The sources among `keys` that hold bookings of the departments shown (None: every department)."""
    if departments is None:
        return tuple(keys)
    shown = set(departments)
    return tuple(k for k in keys if ONE_DEPARTMENT_SOURCES.get(k) in (None, *shown))


# ---------------------------------------------------------------------------
# Who's free
# ---------------------------------------------------------------------------
FREE_COLUMNS = ["staff_id", "name", "role", "department", "status", "usual", "hours_this_week", "before", "after"]


def _named(ev) -> str:
    """A booking's title with its codes said in words ("FTB - Sample Rehab Partners" -> "Fat Tire Biking · Sample
    Rehab Partners", words.title): the volunteer spots, and the bookings just before and after a free time."""
    from . import words
    return words.title(ev) or str(ev["title"])


AT_WORK = "At work and free"
BETWEEN = "Working that day, free then (adds hours)"  # "that day": the booking may be days away
OFF_SHIFT = "Not working that day (adds hours)"
STATUS_ORDER = {AT_WORK: 0, BETWEEN: 1, OFF_SHIFT: 2}
STANDING_BY = ("on call", "flex")  # the ski sheet's all-day markers of someone standing by to step in that day
# Against the weekly hours kept in Roundup (planning.py); blank when the person has none on file.
USUAL_YES = "Usually works then"
USUAL_NO = "Outside their weekly hours"
USUAL_ORDER = {USUAL_YES: 0, "": 1, USUAL_NO: 2}
ANY_PROGRAM = "Any program"


def _codes_by_department() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for code in C.PROGRAMS:
        out.setdefault(C.PROGRAM_DEPARTMENTS.get(code, C.UNASSIGNED), []).append(code)
    return out


def program_choices(mine: list[str] | None = None) -> tuple[list[str], int]:
    """What Who's free can be asked about, and the one it opens on.

    Each department that runs programs (its programs share one staff pool), then each of its programs when
    it has more than one. A program manager's own programs ("My programs") come first, and the list opens on
    the first of them that runs programs; anyone else's opens on "Any program".
    """
    by_dept = _codes_by_department()
    mine = [d for d in (mine or []) if d in by_dept]
    out = [ANY_PROGRAM]
    for dept in [*mine, *(d for d in by_dept if d not in mine)]:
        out += [dept] + (by_dept[dept] if len(by_dept[dept]) > 1 else [])
    return out, (out.index(mine[0]) if mine else 0)


def program_label(choice: str) -> str:
    """'Archery' for a program (its name in full, never its code), the department's own name for a department."""
    if choice in C.PROGRAMS:
        return str(C.PROGRAMS[choice]["name"])
    return choice if choice in C.DEPARTMENTS else ANY_PROGRAM


def departments_of(choice: str) -> list[str] | None:
    """The department a Who's free choice is about, as a list (sources_for); None for any program."""
    if choice in C.PROGRAMS:
        return [C.PROGRAM_DEPARTMENTS.get(choice, C.UNASSIGNED)]
    return [choice] if choice in C.DEPARTMENTS else None


def pool_code(choice: str) -> str:
    """The program code whose staff pool who_is_free uses: the program itself, a department's first program
    (a department's programs share one pool), or "" (everyone on staff) for any program."""
    if choice in C.PROGRAMS:
        return choice
    return next((c for c in _codes_by_department().get(choice, []) if c in C.STAFF_POOLS), "")


def _team_words(departments) -> str:
    """'the Recreation team', 'the Recreation and Adventure teams'."""
    names = [d for d in dict.fromkeys(departments) if d]
    if not names:
        return ""
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"the {joined} team{'s' if len(names) > 1 else ''}"


def who_words(choice: str) -> str:
    """Whom Who's free and Who could cover list, in words: the staff pool a program or department draws on
    (config.STAFF_POOLS: one pool serves every Recreation and Adventure program), so 'on the Recreation and
    Adventure teams', 'on the Equestrian team'; 'in <department>' for a department with no pool of its own; 'on
    staff' for any program."""
    code = choice if choice in C.PROGRAMS else pool_code(choice)
    if code in C.STAFF_POOLS:
        return f"on {_team_words(C.STAFF_POOLS[code][1])}"
    if choice in C.PROGRAMS:
        dept = C.PROGRAM_DEPARTMENTS.get(choice, "")
        return f"in {dept}" if dept and dept != C.UNASSIGNED else "on staff"
    return f"in {choice}" if choice in C.DEPARTMENTS and choice != C.UNASSIGNED else "on staff"


def time_blocks(choice: str) -> list[dict]:
    """The picked program's own time blocks, lunch left out: a department's are the ones most of its
    programs use, any program's the Recreation blocks."""
    if choice in C.PROGRAMS:
        name = C.PROGRAMS[choice]["blocks"]
    else:
        sets = Counter(C.PROGRAMS[c]["blocks"] for c in _codes_by_department().get(choice, []))
        name = sets.most_common(1)[0][0] if sets else "rec"
    return [b for b in C.BLOCK_SETS[name] if b["kind"] != "lunch"]


BOOKING_COLUMNS = ["event_id", "title", "start", "end", "department", "need"]


def bookings_at(events: pd.DataFrame, start, end, choice: str = "", needs_for=None) -> pd.DataFrame:
    """What someone free from start to end could be assigned to: lessons, programs and Roundup duties that
    overlap that time, in the program or department picked. The ones that still need an instructor or staff
    come first ("need" says so in words), then by start time. `needs_for(ev)`: what one booking still needs
    (needs_of when None; pages pass ui.Context.needs_of, as open_needs takes it)."""
    needs_for = needs_for or needs_of
    if events is None or events.empty:
        return pd.DataFrame(columns=BOOKING_COLUMNS)
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    act = rules.active(events)
    act = act[~act["all_day"].astype(bool) & (act["start"] < end) & (act["end"] > start)
              & (act["event_type"].isin(C.PROGRAM_EVENT_TYPES) | (act["event_type"] == "duty"))]
    if choice in C.PROGRAMS:
        act = act[act["program_code"].astype(str).str.split("/").apply(lambda codes: choice in codes)]
    elif choice in C.DEPARTMENTS:
        act = act[act["department"] == choice]
    rows = []
    for ev in act.to_dict("records"):
        need = next((KINDS[k]["head"] for k, _, _ in needs_for(ev) if k in ("instructor", "staff")), "")
        rows.append({"event_id": ev["event_id"], "title": ev["title"], "start": ev["start"], "end": ev["end"],
                     "department": ev["department"], "need": need})
    out = pd.DataFrame(rows, columns=BOOKING_COLUMNS)
    if out.empty:
        return out
    return (out.assign(_met=out["need"].eq("")).sort_values(["_met", "start", "title"], kind="stable")
            .drop(columns="_met").reset_index(drop=True))


def _pool(staff: pd.DataFrame, code: str = "") -> pd.DataFrame:
    """Staff who can teach the program. Volunteers are never listed by name: the volunteer team finds
    volunteer cover through HandsOn Connect."""
    pool = rules.staff_pool(staff, code, "day group") if code and code in C.STAFF_POOLS else staff
    return pool[pool["role"] != "volunteer"]


def rank_key(p: dict, mine=(), home: str = "") -> tuple:
    """The one order of people who could do something (fixes.rank_people, the ski lists inside each group,
    Who's free): already at work then (it adds no hours), within their usual hours, the fewest hours this week,
    My programs (`mine`), the booking's own department (`home`: of a pool two departments share), then name.
    A person is one of who_is_free's rows (FREE_COLUMNS)."""
    dept = p.get("department")
    return (STATUS_ORDER.get(p.get("status"), len(STATUS_ORDER)), USUAL_ORDER.get(p.get("usual") or "", 1),
            float(p.get("hours_this_week") or 0.0), bool(mine) and dept not in set(mine),
            bool(home) and dept != home, str(p.get("name") or ""))


# Who teaches a lesson best (fit_key; owner question 1, decided Dec 23, 2026): instructors first, then the
# program's other staff, interns last (they assist). Volunteers never reach these lists.
ROLE_TIER = {"instructor": 0, "group facilitator": 1, "program specialist": 1, "manager": 1, "intern": 2}
OTHER_TIER = 1  # any other role: one of the program's other staff
ASSISTS_TIER = ROLE_TIER["intern"]
# Instructor levels (config.INSTRUCTOR_LEVELS), highest first; no level on file comes after every level.
LEVEL_ORDER = {lv: i for i, lv in enumerate(reversed(C.INSTRUCTOR_LEVELS))}
NO_LEVEL = len(LEVEL_ORDER)


def role_tier(role) -> int:
    """0 for an instructor, 2 for an intern (who assists on a lesson), 1 for anyone else on staff."""
    return ROLE_TIER.get(str(role or "").strip().lower(), OTHER_TIER)


def level_order(level) -> int:
    """A level's place, highest first ('Lead' 0 ... 'In training' 4); NO_LEVEL with none on file."""
    return LEVEL_ORDER.get(str(level or "").strip(), NO_LEVEL)


def fit_key(p: dict, *, lesson: bool, mine=(), home: str = "") -> tuple:
    """The one order of people for a booking (fixes.rank_people). For a lesson, whoever is qualified to teach it
    comes first: the role's tier (an instructor, then the program's other staff, then an intern), then the level on
    file, highest first, then rank_key. For anything else (a staff shift, a duty): rank_key alone, unchanged. `p` is
    one of who_is_free's rows, with its 'level' when one is on file."""
    if not lesson:
        return rank_key(p, mine, home)
    return (role_tier(p.get("role")), level_order(p.get("level")), *rank_key(p, mine, home))


def who_is_free(events: pd.DataFrame, staff: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp,
                code: str = "", plans=None, *, buffers: tuple[int, int] = (0, 0), lesson: bool = False,
                levels: dict | None = None) -> pd.DataFrame:
    """Qualified people who could take start–end without breaking a staff rule.

    People already at work (on a shift that covers the time) come first: asking them costs no extra
    hours. Then people who aren't scheduled, if the hours and days-off rules allow it. Each row says
    what the person has just before and just after, so the call is easy to make.

    With Roundup's `plans` (planning.Plans), people on approved time off then are left out (time off for
    part of the day only when it overlaps start to end), and the weekly hours on file say who usually works
    then (they come first within each group).

    `buffers`: the booking's own setup and takedown minutes (buffer_before_min, buffer_after_min), so someone
    whose other booking runs into its setup is not free for it, as the staff double-booking rule sees it
    (fixes.rank_people asks for a booking; a time block has none).

    `lesson`: in the best fit's order (fit_key; owner, Dec 23, 2026), as Open needs' Who's free lists them:
    instructors first, by their level on file (`levels`: staff id -> level, planning.levels), highest first, then the
    program's other staff, interns last; rank_key inside each. Without it, rank_key's order alone.
    """
    if staff is None or staff.empty:
        return pd.DataFrame(columns=FREE_COLUMNS)
    d = start.date()
    act = rules.active(events)
    day = act[(act["start"].dt.date <= d) & (act["end"].dt.date >= d)]
    by_person: dict[str, list[dict]] = defaultdict(list)
    for ev in rules.explode_staff(day).to_dict("records") if not day.empty else []:
        by_person[ev["staff_id"]].append(ev)
    daily = rules.staff_daily_hours(act)
    week = rules.week_start(d)
    hours: dict[str, float] = {}
    days: dict[str, set] = defaultdict(set)
    if not daily.empty:
        wk = daily[daily["date"].apply(rules.week_start) == week]
        hours = wk.groupby("staff_id")["hours"].sum().to_dict()
        for r in wk.to_dict("records"):
            days[r["staff_id"]].add(r["date"])
    cand = {"event_id": rules.CANDIDATE_ID, "source": "candidate", "start": start, "end": end,
            "buffer_before_min": int(buffers[0] or 0), "buffer_after_min": int(buffers[1] or 0),
            "event_type": "day group", "all_day": False, "title": "", "staff": [], "group_name": ""}
    pool = _pool(staff, code)
    free = set(rules.free_staff(cand, by_person, pool, hours, days))
    rows = []
    for p in pool[pool["staff_id"].isin(free)].to_dict("records"):
        usual = ""
        if plans is not None:
            from . import planning
            ok = planning.available(plans, p["staff_id"], start, end)
            # Time off for part of the day leaves them out only when it overlaps start to end.
            if planning.time_off(plans, p["staff_id"], d, start, end) and not ok:
                continue
            usual = USUAL_YES if ok else (USUAL_NO if ok is False else "")
        evs = sorted((e for e in by_person.get(p["staff_id"], []) if not e["all_day"]), key=lambda e: e["start"])
        on_shift = any(e["event_type"] in C.SHIFT_EVENT_TYPES and e["start"] <= start and e["end"] >= end for e in evs)
        # The ski sheet's on call or flex marker (all day) is a working day: they stand by to step in.
        standing_by = any(e["all_day"] and e["event_type"] in STANDING_BY for e in by_person.get(p["staff_id"], []))
        before = [e for e in evs if e["end"] <= start and e["event_type"] not in C.SHIFT_EVENT_TYPES]
        after = [e for e in evs if e["start"] >= end and e["event_type"] not in C.SHIFT_EVENT_TYPES]
        rows.append({"staff_id": p["staff_id"], "name": p["name"], "role": p["role"], "department": p["department"],
                     "status": AT_WORK if on_shift else (BETWEEN if evs or standing_by else OFF_SHIFT),
                     "usual": usual,
                     "hours_this_week": round(hours.get(p["staff_id"], 0.0), 1),
                     "before": (f"{_named(before[-1])} until {rules.fmt_time(before[-1]['end'])}" if before else ""),
                     "after": (f"{_named(after[0])} at {rules.fmt_time(after[0]['start'])}" if after else "")})
    out = pd.DataFrame(rows, columns=FREE_COLUMNS)
    if out.empty:
        return out
    if lesson:  # the best fit's order: who teaches it best first, interns last (fit_key)
        lv = levels or {}
        order = sorted(range(len(rows)), key=lambda i: fit_key(
            {**rows[i], "level": lv.get(str(rows[i]["staff_id"]), "")}, lesson=True))
    else:
        order = sorted(range(len(rows)), key=lambda i: rank_key(rows[i]))  # the one order (rank_key)
    return out.iloc[order].reset_index(drop=True)
