"""Ski & Snowboard: line the Salesforce bookings up with the ski sheet.

Two sources describe the same lessons:

- Salesforce (through Metabase) knows what is booked. Each offering is one lesson type for one half
  day, with its spots and sign-ups. It never names an instructor.
- The ski sheet knows who teaches. Each lesson row has its instructor, or none yet.

Nothing this hub may read links one booking to one sheet row: that would take participant records,
and the sheet's equipment notes are dropped at import. So the two are matched by day and half day
(AM / PM) and compared as totals: people booked in Salesforce against people in lessons on the sheet.

`build()` makes one row per day and half day. Pages use it to show, on a Salesforce offering, who is
teaching that half day; on the ski board, what is booked; and to flag bookings the sheet doesn't show.

On a day the sheet covers, its lessons and the Salesforce lesson offerings are the same bookings seen
twice. `duplicate_ids()` names the Salesforce copies so Home and Calendar can show each lesson once,
with its instructor (the ski board and the pop-up still use both).

`half_day_staffing()` gives a Salesforce ski lesson offering the staffing of the sheet's lessons that half day
("ready", "none", "unknown"; `half_day_lessons()` keeps the counts and `half_day_table()` works the sheet out
once), so Sales says whether a spot is staffed.
"""
from __future__ import annotations

import re
from datetime import date, time

import pandas as pd

HALVES = ("AM", "PM")
HALF_WORDS = {"AM": "morning", "PM": "afternoon"}
NOON = time(12, 0)
SKI_DEPARTMENT = "Ski & Snowboard"
# Clubs, teams and camps are programs on the sheet, not lessons, so they stay out of the comparison.
GROUP_WORDS_RE = re.compile(r"\b(club|team|camp|clinic|academy|group|social)\b", re.I)
COLUMNS = ["date", "half", "on_sheet", "lessons", "people", "open", "instructors", "lesson_ids",
           "offerings", "capacity", "booked", "spots_left", "over", "waitlisted", "offering_ids", "gap"]


def half_of(start) -> str:
    return "AM" if pd.Timestamp(start).time() < NOON else "PM"


def people_in(title: str) -> int:
    """'Ski lesson · A.B. & C.D.' -> 2. A lesson the sheet names nobody on still counts as one."""
    who = title.split(" · ", 1)[1] if " · " in title else ""
    return max(1, len([p for p in re.split(r"\s*&\s*", who) if p.strip()]))


def is_sheet_lesson(ev) -> bool:
    return ev["source"] == "ski_schedule" and ev["event_type"] == "individual lesson"


def is_lesson_offering(ev) -> bool:
    """A Salesforce offering for ski or snowboard lessons (not a club or team)."""
    return (ev["source"] == "portal" and ev["department"] == SKI_DEPARTMENT
            and not GROUP_WORDS_RE.search(ev["title"]))


def key_for(ev) -> tuple[date, str] | None:
    """The (day, half day) a ski lesson or lesson offering belongs to; None for anything else."""
    if is_sheet_lesson(ev) or is_lesson_offering(ev):
        return pd.Timestamp(ev["start"]).date(), half_of(ev["start"])
    return None


def sheet_days(events: pd.DataFrame) -> set[date]:
    """Days the ski sheet covers (it lists that day's instructors, even with no lessons)."""
    if events.empty:
        return set()
    return set(events.loc[events["source"] == "ski_schedule", "start"].dt.date)


def duplicate_ids(events: pd.DataFrame) -> set[str]:
    """Salesforce ski lesson offerings on days the ski sheet covers.

    The sheet's lessons are those same bookings, each with its instructor, so showing both would count
    every lesson twice and put rows with no instructor beside the ones that have one.
    """
    covered = sheet_days(events)
    if not covered:
        return set()
    offers = events[(events["source"] == "portal") & (events["department"] == SKI_DEPARTMENT)]
    return {ev["event_id"] for ev in offers.to_dict("records")
            if is_lesson_offering(ev) and pd.Timestamp(ev["start"]).date() in covered}


def _num(value) -> float:
    return 0.0 if value is None or pd.isna(value) else float(value)


def build(events: pd.DataFrame, staff: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per day and half day that has ski lessons on the sheet or lesson offerings in Salesforce.

    Sheet side: lessons (not cancelled), people in them, open (no instructor yet), instructors (staff ids).
    Salesforce side: offerings, capacity, booked, spots_left, over (overbooked), waitlisted.
    gap = booked - people where the sheet covers the day (positive: bookings the sheet doesn't show).
    """
    if events.empty:
        return pd.DataFrame(columns=COLUMNS)
    volunteers: set[str] = set()
    if staff is not None and not staff.empty:
        volunteers = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    covered = sheet_days(events)
    ski = events[(events["source"] == "ski_schedule") | (events["department"] == SKI_DEPARTMENT)]
    rows: dict[tuple[date, str], dict] = {}

    def row(key: tuple[date, str]) -> dict:
        return rows.setdefault(key, {
            "date": key[0], "half": key[1], "on_sheet": key[0] in covered, "lessons": 0, "people": 0, "open": 0,
            "instructors": [], "lesson_ids": [], "offerings": 0, "capacity": 0, "booked": 0, "spots_left": 0,
            "over": 0, "waitlisted": 0, "offering_ids": [], "gap": None})

    for ev in ski[ski["status"] != "cancelled"].to_dict("records"):
        key = key_for(ev)
        if key is None:
            continue
        r = row(key)
        if is_sheet_lesson(ev):
            r["lessons"] += 1
            r["people"] += people_in(ev["title"])
            r["lesson_ids"].append(ev["event_id"])
            crew = [s for s in ev["staff"] if s not in volunteers]
            if "NOT STAFFED" in ev["notes"] or not crew:
                r["open"] += 1
            for sid in crew:
                if sid not in r["instructors"]:
                    r["instructors"].append(sid)
        else:
            left = _num(ev["spots_remaining"])
            r["offerings"] += 1
            r["capacity"] += int(_num(ev["capacity"]))
            r["booked"] += int(_num(ev["booked"]))
            r["spots_left"] += int(max(left, 0))
            r["over"] += int(max(-left, 0))
            r["waitlisted"] += int(_num(ev.get("waitlisted")))
            r["offering_ids"].append(ev["event_id"])
    for r in rows.values():
        if r["on_sheet"] and r["offerings"]:
            r["gap"] = r["booked"] - r["people"]
    out = pd.DataFrame(sorted(rows.values(), key=lambda r: (r["date"], HALVES.index(r["half"]))), columns=COLUMNS)
    return out


def lookup(sync: pd.DataFrame) -> dict[tuple[date, str], dict]:
    if sync is None or sync.empty:
        return {}
    return {(r["date"], r["half"]): r for r in sync.to_dict("records")}


def _plural(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else (plural or word + 's')}"


def sheet_text(r: dict) -> str:
    """'10 people in 9 lessons' (people only when it differs from the lesson count)."""
    if not r["lessons"]:
        return "no lessons"
    lessons = _plural(r["lessons"], "lesson")
    return lessons if r["people"] == r["lessons"] else f"{_plural(r['people'], 'person', 'people')} in {lessons}"


def booked_text(r: dict) -> str:
    """'9 booked · 5 spots left · 1 waitlisted' for the Salesforce side of a half day.

    Spots are per lesson type, so one type can be over its limit while another still has room:
    '8 booked · 2 spots left · 1 over the limit in another lesson type'.
    """
    bits = [f"{r['booked']} booked", f"{_plural(r['spots_left'], 'spot')} left" if r["spots_left"] else "full"]
    if r["over"]:
        bits.append(f"{r['over']} over the limit in another lesson type" if r["spots_left"]
                    else f"overbooked by {r['over']}")
    if r["waitlisted"]:
        bits.append(f"{r['waitlisted']} waitlisted")
    return " · ".join(bits)


def compare(r: dict) -> tuple[str, str]:
    """(level, sentence) for one half day: how the sheet lines up with Salesforce.

    level: "alert" bookings the sheet doesn't show, "note" the sheet has more, "ok" they match,
    "none" nothing to compare (the sheet or Salesforce has nothing for this half day).
    """
    if not r["on_sheet"]:
        return "none", "The ski sheet doesn't reach this day yet"
    if not r["offerings"]:
        return "none", "Nothing in Salesforce for this half day"
    gap = 0 if r["gap"] is None or pd.isna(r["gap"]) else int(r["gap"])
    if gap > 0:
        return "alert", f"{gap} booked in Salesforce {'is' if gap == 1 else 'are'} not on the ski sheet"
    if gap < 0:
        return "note", f"The sheet has {-gap} more than Salesforce"
    return "ok", "Matches Salesforce" if r["booked"] else "Nothing booked, nothing on the sheet"


def staffing_text(r: dict) -> str:
    """Who is teaching, from the sheet, for the pop-up on a Salesforce offering."""
    word = HALF_WORDS[r["half"]]
    if not r["on_sheet"]:
        return (f"The ski sheet doesn't reach {r['date']:%A, %b} {r['date'].day} yet. Salesforce doesn't list "
                "instructors, so they show here once the sheet covers this day.")
    if not r["lessons"]:
        return f"No lessons on the ski sheet this {word}."
    lessons = _plural(r["lessons"], "lesson")
    if not r["open"]:
        staffed = "each with an instructor" if r["lessons"] > 1 else "with an instructor"
    elif r["open"] == r["lessons"]:
        staffed = "none with an instructor yet" if r["lessons"] > 1 else "no instructor yet"
    else:
        staffed = f"{r['open']} still {'needs' if r['open'] == 1 else 'need'} an instructor"
    return f"{lessons} on the ski sheet this {word}, {staffed}."


def attention(sync: pd.DataFrame, events: pd.DataFrame) -> list[dict]:
    """Half days where Salesforce has more people booked than the sheet shows lessons for.

    Each is tied to that half day's busiest offering so a click opens something real.
    """
    out = []
    if sync is None or sync.empty:
        return out
    booked = dict(zip(events["event_id"], events["booked"].fillna(0)))
    for r in sync.to_dict("records"):
        level, text = compare(r)
        if level != "alert" or not r["offering_ids"]:
            continue
        top = max(r["offering_ids"], key=lambda eid: booked.get(eid, 0))
        out.append({"event_id": top, "date": r["date"], "title": f"Ski & Snowboard lessons, {r['half']}",
                    "reason": text})
    return out


def half_day_table(events: pd.DataFrame, volunteer_ids=None) -> tuple[dict, frozenset]:
    """The ski sheet's lessons by day and half day, worked out once for a page that asks about many offerings:
    ({(day, "AM" | "PM"): (lessons, lessons with no instructor)}, the days the sheet reaches). A cancelled lesson
    isn't one. A lesson has no instructor when skidays.needs_instructor says so ("none", or "draft": only a draft
    covers it, which isn't on the schedule yet).

    `events`: the merged events (or only their ski sheet rows: nothing else is read). `volunteer_ids`: who is a
    volunteer, for events without their time-off mark (needs_instructor's own rule)."""
    if events is None or events.empty:
        return {}, frozenset()
    sheet = events[events["source"] == "ski_schedule"]
    days = frozenset(sheet["start"].dt.date)
    then = sheet[(sheet["event_type"] == "individual lesson") & (sheet["status"] != "cancelled")]
    if then.empty:
        return {}, days
    from . import skidays  # skidays reads planning and readiness, which never need this module at import
    vols = None if volunteer_ids is None else frozenset(str(v) for v in volunteer_ids)
    counts: dict = {}
    for r in then.to_dict("records"):
        key = (pd.Timestamp(r["start"]).date(), half_of(r["start"]))
        lessons, short = counts.get(key, (0, 0))
        counts[key] = (lessons + 1, short + int(bool(skidays.needs_instructor(r, volunteer_ids=vols))))
    return counts, days


def half_day_lessons(ev, events: pd.DataFrame, volunteer_ids=None, table=None) -> tuple[int, int] | None:
    """(lessons, lessons with no instructor) on the ski sheet in the day and half day of `ev` (a Salesforce ski
    lesson offering, matched as everywhere here: key_for). None when `ev` isn't a ski lesson or lesson offering or
    the sheet doesn't reach that day; (0, 0) when it does but has no lessons then. `table`: half_day_table's answer
    for these events, when a page asks about many offerings (else it is worked out here)."""
    key = key_for(ev)
    if key is None:
        return None
    counts, days = table if table is not None else half_day_table(events, volunteer_ids)
    if key[0] not in days:
        return None
    return counts.get(key, (0, 0))


def half_day_staffing(ev, events: pd.DataFrame, volunteer_ids=None) -> str:
    """A Salesforce ski lesson offering's staffing, from the ski sheet's lessons that half day (Salesforce never lists
    an instructor): "ready" when every sheet lesson then has an instructor, "none" when any has none, "unknown" when
    the sheet has no lessons then or doesn't reach that day. Pure (half_day_lessons)."""
    return staffing_of(half_day_lessons(ev, events, volunteer_ids))


def staffing_of(found: tuple[int, int] | None) -> str:
    """half_day_lessons' answer as half_day_staffing's word, for a page that keeps the counts too."""
    if not found or not found[0]:
        return "unknown"
    return "none" if found[1] else "ready"


def half_day_why(found: tuple[int, int] | None, half: str) -> str:
    """Why a Salesforce ski lesson offering has the status half_day_staffing gives, for Details: "3 lessons on the
    ski sheet this morning, each with an instructor.", "No instructor yet on 1 of 3 lessons on the ski sheet this
    morning."; "" when the sheet has no lessons then or doesn't reach that day (it stays Staffing unknown)."""
    if not found or not found[0]:
        return ""
    lessons, short = found
    word = HALF_WORDS.get(half, "half day")
    if short:
        return (f"No instructor yet on the lesson on the ski sheet this {word}." if lessons == 1 else
                f"No instructor yet on {short} of {lessons} lessons on the ski sheet this {word}.")
    return (f"The lesson on the ski sheet this {word} has an instructor." if lessons == 1 else
            f"{lessons} lessons on the ski sheet this {word}, each with an instructor.")
