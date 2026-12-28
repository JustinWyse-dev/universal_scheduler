"""One line per program: how its day looks, in words.

"Recreation today: 10 lessons · 7 ready · 3 staffing unknown · 1 instructor on time off · 8 conflicts"

A program manager reads their programs at a glance, without opening a calendar; Leadership reads every
program. The counts are the readiness statuses every page shows (roundup/readiness.py), each booking
once (roundup/twins.py), and the conflicts still open that day. Home shows them under To do
(todo.program_lines picks the programs for the role).

Pure (no Streamlit). Tests: tests/test_overview.py.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from . import away as away_mod
from . import config as C
from . import counts, readiness, rulesettings, twins
from .theme import NEEDS, NO_INSTRUCTOR, READY, UNKNOWN

# Row keys, in the order a line says them: problems first, then the rest.
STATUS_KEYS = {NO_INSTRUCTOR: "no_instructor", NEEDS: "need_people", READY: "ready", UNKNOWN: "staffing_unknown"}
KEYS = ("lessons", *STATUS_KEYS.values(), "on_time_off", "conflicts")
SKIPPED_STATUSES = ("cancelled", "estimate")  # not happening, or not booked yet (group estimates)
# How a line says each count after the number of lessons: (key, one, many).
PART_WORDS = (("no_instructor", "needs an instructor", "need an instructor"),
              ("need_people", "needs people", "need people"),
              ("ready", "ready", "ready"),
              ("staffing_unknown", "staffing unknown", "staffing unknown"),
              ("on_time_off", "instructor on time off", "instructors on time off"),
              ("conflicts", "conflict", "conflicts"))
# A lesson over before it got what it needed (no instructor, or people short) is no longer one to fix: counted here,
# quietly, never under its problem (cp3a: at 6 PM the switcher said "✕ 2 need an instructor" for lessons that ended
# at noon while Fix first said "Nothing to fix today"). `now` in program_lines and week; none given, nothing is over.
ENDED = "ended"
ENDED_FROM = ("no_instructor", "need_people")
ENDED_WORDS = ("ended short-staffed", "ended short-staffed")
# What a count adds in brackets, after its words: (row key it says, the key it follows, one, many). A lesson whose only
# instructor is in a draft still needs one ("2 need an instructor (1 with a draft)", as the ski lines say), and Ski &
# Snowboard's "need people" holds the ski team's short shifts ("3 need people (1 volunteer shift)").
EXTRA_WORDS = (("with_draft", "no_instructor", "with a draft", "with a draft"),
               ("shifts_short", "need_people", "volunteer shift", "volunteer shifts"))


def _on_day(events: pd.DataFrame, day: date) -> pd.DataFrame:
    """Everything that touches `day` (the same test as ui.on_day)."""
    start = pd.Timestamp(day)
    return events[(events["start"] < start + pd.Timedelta(days=1)) & (events["end"] > start)]


def is_lesson(ev) -> bool:
    """A booking that needs staffing and is happening: an offering nobody has booked isn't, and nor is an
    all-day entry (a session's weeks, a ski sheet banner, a multi-day group's container), as on the TV board
    and in the rules (rules.timed). Home's Staffing unknown tile counts by the same test."""
    if ev["event_type"] not in C.PROGRAM_EVENT_TYPES or ev["status"] in SKIPPED_STATUSES:
        return False
    all_day = ev.get("all_day")
    if all_day is not None and not pd.isna(all_day) and bool(all_day):
        return False
    if ev["source"] == twins.SALESFORCE:
        booked = pd.to_numeric(ev.get("booked"), errors="coerce")
        return bool(pd.notna(booked) and booked > 0)
    return True


def _order(programs: list[str]) -> list[str]:
    known = list(C.DEPARTMENTS)
    return sorted(programs, key=lambda p: (known.index(p) if p in known else len(known), p))


def _away_test(away, day: date):
    """`away` as a test of one staff id: a test of (staff_id, day), like planning.time_off with the plans
    filled in, or the staff ids off all day."""
    if away is None:
        return lambda sid: False
    if callable(away):
        return lambda sid: bool(away(sid, day))
    ids = set(away)
    return lambda sid: sid in ids


def program_lines(events: pd.DataFrame, statuses: dict | None, violations: pd.DataFrame | None, day: date,
                  programs: list[str] | None = None, away=None, volunteer_ids=frozenset(),
                  staff: pd.DataFrame | None = None, spots: pd.DataFrame | None = None, now=None) -> list[dict]:
    """One row (a dict) per program for `day`: program, lessons, no_instructor, need_people, ready,
    staffing_unknown, on_time_off, conflicts; ids (the event ids behind each count, to open them); off (the
    instructors on time off, as staff ids); and conflict_keys (the conflicts counted, by rules key).

    - events: as loaded, not folded. Each booking counts once (twins.fold): a row that folded a Salesforce
      twin in takes the more cautious status of the two (twins.cautious), which a folded frame can't tell.
    - lessons: the program's sessions, lessons, groups, camps and booked Salesforce offerings that day.
      Cancelled ones, group estimates and offerings nobody has booked are left out. Each counts under its
      readiness status: `statuses` maps event_id to readiness.Status (as ui.Context.statuses); a lesson it
      doesn't hold is worked out here. A lesson whose only instructor is in a draft (counts.draft_only: only
      planners' events carry drafts) counts under no_instructor, and with_draft counts those (ids["with_draft"]).
    - need_people: for Ski & Snowboard, also the ski team's front- and back-of-house shifts short that day, from
      `spots` (needs.volunteer_spots' frame; counts.shifts_short), counted in shifts_short too. A shift isn't a
      booking, so it has no id in ids["need_people"].
    - on_time_off: instructors on those lessons who are off then (people, not lessons; ids lists their
      lessons). Off means the lesson's away mark (away.py: time off from every source, Roundup's approved
      time off too, as every card reads it), a "time off" entry in `events` at the same time, or `away`: a
      test of (staff_id, day), like planning.time_off with the plans filled in, or the staff ids off all day.
      Volunteers (`volunteer_ids`) aren't instructors.
    - conflicts: conflicts dated `day` about the program (counts.open_conflicts, a week's hit on its Monday),
      matched as Conflicts matches them
      (rulesettings.hit_departments: its bookings' programs, and for a rule about people the person's own
      program, from `staff`, the staff list). `violations` as rules.run_all_checks returns them; pass the
      open ones. Checks, approved exceptions and hits marked "Not a problem" never count. ids["conflicts"]
      lists their events as the rules name them, hidden Salesforce twins included: open the conflicts
      themselves by conflict_keys.

    `programs` are department names, shown in that order. Empty: every program with lessons that day, then every
    other department a conflict that day is about (Lodge, Equipment: "no lessons" and its conflicts), so Whole
    center's lines count each conflict that day that is about a program.

    `now` (Utah's clock, todo.now_for): a lesson that has ended by then with no instructor or short of people counts
    under "ended" (ENDED, ids["ended"]) instead, never as one to fix, as Fix first leaves it out.
    """
    day = pd.Timestamp(day).date()
    have = events is not None and not events.empty
    day_events = _on_day(events, day) if have else None
    hits = day_conflicts(violations, day)
    named = {i for v in hits for i in v["event_ids"]}
    by_id = ({ev["event_id"]: ev for ev in events[events["event_id"].isin(named)].to_dict("records")}
             if named and have else {})
    about = [rulesettings.hit_departments(v, by_id, staff) for v in hits]  # each hit's programs, in order
    statuses = statuses or {}
    if day_events is None or day_events.empty:
        raw, found, lessons, off = {}, {}, [], {}
    else:
        raw = {ev["event_id"]: ev for ev in day_events.to_dict("records")}
        found = twins.pairs(day_events)
        lessons = [ev for ev in twins.fold(day_events).to_dict("records") if is_lesson(ev)]
        off = _time_off(day_events)

    def status(eid: str) -> readiness.Status:
        return statuses.get(eid) or readiness.status_of(raw[eid], volunteer_ids)

    if programs:
        names = list(programs)
    else:
        names = _order(list(dict.fromkeys(ev["department"] for ev in lessons if ev["department"])))
        names += _order([d for d in dict.fromkeys(d for ds in about for d in ds) if d not in names])
    is_away = _away_test(away, day)
    rows = []
    for name in names:
        row = _row(name)
        mine = [ev for ev in lessons if ev["department"] == name]
        people_off: set[str] = set()
        for ev in mine:
            eid = ev["event_id"]
            st = status(eid)
            if eid in found:
                pair = {eid: st, **{h: status(h) for h in found[eid] if h in raw}}
                st = twins.cautious(pair, eid, found[eid], rows=raw, volunteer_ids=volunteer_ids)
            if not st.applies or st.key not in STATUS_KEYS:
                continue
            key = STATUS_KEYS[st.key]
            over = now is not None and pd.Timestamp(ev["end"]) <= pd.Timestamp(now)
            if over and (key in ENDED_FROM or counts.draft_only(raw.get(eid, ev), volunteer_ids)):
                row["lessons"] += 1
                row["ids"]["lessons"].append(eid)
                row[ENDED] += 1
                row["ids"][ENDED].append(eid)
                continue
            if counts.draft_only(raw.get(eid, ev), volunteer_ids):
                # Its only instructor is a draft: it still needs one until it is published (readiness says so too).
                key = "no_instructor"
                row["with_draft"] += 1
                row["ids"]["with_draft"].append(eid)
            row["lessons"] += 1
            row["ids"]["lessons"].append(eid)
            row[key] += 1
            row["ids"][key].append(eid)
            marked = set(away_mod.who(ev))
            gone = {sid for sid in twins.teachers(ev, volunteer_ids)
                    if sid in marked or is_away(sid)
                    or any(a < ev["end"] and ev["start"] < b for a, b in off.get(sid, ()))}
            if gone:
                people_off |= gone
                row["ids"]["on_time_off"].append(eid)
        row["on_time_off"], row["off"] = len(people_off), sorted(people_off)
        if name == SKI and spots is not None:
            row["shifts_short"] = counts.shifts_short(spots, day, [name], now=now)
            row["need_people"] += row["shifts_short"]
        for v, depts in zip(hits, about):
            if name in depts:
                row["conflicts"] += 1
                row["conflict_keys"].append(v["key"])
                row["ids"]["conflicts"] += [i for i in v["event_ids"] if i not in row["ids"]["conflicts"]]
        rows.append(row)
    return rows


SKI = C.PROGRAM_DEPARTMENTS["SKI"]


def _row(program: str) -> dict:
    return {"program": program, **{k: 0 for k in KEYS}, "with_draft": 0, "shifts_short": 0, ENDED: 0,
            "ids": {**{k: [] for k in KEYS}, "with_draft": [], ENDED: []}, "off": [], "conflict_keys": []}


def _time_off(day_events: pd.DataFrame) -> dict[str, list[tuple]]:
    """staff_id -> the spans of their "time off" entries that day."""
    out: dict[str, list[tuple]] = {}
    entries = day_events[(day_events["event_type"] == "time off") & (day_events["status"] != "cancelled")]
    for ev in entries.to_dict("records"):
        for sid in ev["staff"]:
            out.setdefault(sid, []).append((ev["start"], ev["end"]))
    return out


def day_conflicts(violations: pd.DataFrame | None, day: date) -> list[dict]:
    """Each conflict dated `day` (counts.open_conflicts: conflicts only, never an approved exception or a hit marked
    "Not a problem"; a week's hit on its Monday): its key, rule_id, subject and event ids (what hit_departments
    reads). The tile's own count of a day's conflicts is how many keys these have (Whole center's chips, the week
    strip)."""
    if violations is None or violations.empty:
        return []
    day = pd.Timestamp(day).date()
    v = counts.open_conflicts(violations, None, None, first=day, last=day, whole_week=False)
    return [{"key": str(r.get("key", "")), "rule_id": r.get("rule_id"), "subject": r.get("subject"),
             "event_ids": tuple(r["event_ids"])} for r in v.to_dict("records")]


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def parts(row: dict) -> list[tuple[str, str]]:
    """The pieces of a line, each with the key in row["ids"] of the lessons it counts, so a page can make
    each piece open its list: [("lessons", "10 lessons"), ("ready", "7 ready"), ...]. Parts that are zero
    are left out. When nothing is wrong, one piece: ("lessons", "All 6 lessons ready")."""
    n = row["lessons"]
    if n and row["ready"] == n and not row["on_time_off"] and not row["conflicts"] and not row.get("need_people"):
        return [("lessons", {1: "1 lesson ready", 2: "Both lessons ready"}.get(n, f"All {n} lessons ready"))]
    out = [("lessons", _count(n, "lesson", "lessons") if n else "No lessons")]
    out += [(key, _count(row[key], one, many) + extra(row, key)) for key, one, many in PART_WORDS if row[key]]
    if row.get(ENDED):
        out.append((ENDED, ended_words(row)))
    return out


def ended_words(row: dict) -> str:
    """'2 ended short-staffed': the day's lessons that ended with no instructor or short of people (now over, so no
    longer one to fix); '' for none."""
    n = int(row.get(ENDED) or 0)
    return _count(n, *ENDED_WORDS) if n else ""


def extra(row: dict, key: str) -> str:
    """What a count adds in brackets (EXTRA_WORDS): ' (1 with a draft)' after the lessons that need an instructor,
    ' (1 volunteer shift)' after Ski & Snowboard's need people; '' when there is nothing to add. Home's chips add it
    to their words the same way."""
    for found, after, one, many in EXTRA_WORDS:
        n = int(row.get(found) or 0)
        if after == key and n:
            return f" ({_count(n, one, many)})"
    return ""


def body(row: dict) -> str:
    """What a line says about the program, on its own: '10 lessons · 7 ready · 3 staffing unknown', or
    'All 6 lessons ready' when nothing is wrong. Parts that are zero are left out."""
    return " · ".join(text for _, text in parts(row))


def words(row: dict, when: str = "today") -> str:
    """'Recreation today: 10 lessons · 7 ready · 3 staffing unknown · 1 instructor on time off · 8 conflicts'.
    `when` follows the program's name ("today", "tomorrow", "on Fri Dec 18"; "" for none). After the
    colon the line runs on in lower case: 'Recreation today: all 6 lessons ready'."""
    head = f"{row['program']} {when}".strip() if when else row["program"]
    text = body(row)
    return f"{head}: {text[:1].lower()}{text[1:]}"


# ---------------------------------------------------------------------------
# A week, one entry a day (Home's week strip)
# ---------------------------------------------------------------------------
WEEK_KEYS = ("lessons", "no_instructor", "need_people", "ready", "conflicts", "with_draft", "shifts_short")


def week(events: pd.DataFrame, statuses: dict | None, violations: pd.DataFrame | None, first: date, *,
         days: int = 7, programs: list[str] | None = None, volunteer_ids=frozenset(),
         staff: pd.DataFrame | None = None, spots: pd.DataFrame | None = None, now=None) -> list[dict]:
    """One dict per day for `days` days from `first`: {"day", "lessons", "no_instructor", "need_people", "ready",
    "conflicts"}. Each day is program_lines for that day, summed over `programs` (None: every program with lessons
    that day), so its counts are the program lines' own, except that a conflict two programs share counts once
    (as Home's conflicts tile counts it; each of their lines counts it). With no `programs`, conflicts is every
    conflict dated that day (day_conflicts), one about no program too, as Whole center's chips count them. A day
    with nothing on it is all zeros. A lesson whose only instructor is in a draft counts under no_instructor (with_draft
    says how many), and `spots` (needs.volunteer_spots' frame) adds the ski team's short shifts to Ski & Snowboard's
    need_people, as program_lines does."""
    first = pd.Timestamp(first).date()
    out = []
    for i in range(days):
        day = first + pd.Timedelta(days=i)
        rows = program_lines(events, statuses, violations, day, programs, volunteer_ids=volunteer_ids, staff=staff,
                             spots=spots, now=now)
        sums = {k: sum(int(r[k]) for r in rows) for k in WEEK_KEYS}
        keys = {key for r in rows for key in r["conflict_keys"]}
        if not programs:
            keys |= {v["key"] for v in day_conflicts(violations, day)}
        sums["conflicts"] = len(keys)
        out.append({"day": day, **sums})
    return out


# The marks a day of the week strip says its problems with (as on every card), in the order it says them.
WEEK_MARKS = (("no_instructor", readiness.ICONS[NO_INSTRUCTOR], "needs an instructor", "need an instructor"),
              ("need_people", readiness.ICONS[NEEDS], "needs people", "need people"),
              ("conflicts", "\u26a0\ufe0e", "conflict", "conflicts"))


def week_day_words(row: dict) -> tuple[str, str]:
    """What one day of the week strip says, short and spoken: ("Thu 24 · ✕ 1 · ⚠︎ 2", "Thursday 24: 1 needs an
    instructor, 2 conflicts"). With nothing wrong: "Fri 25 · ✓ All ready" when every lesson is ready, else
    "Fri 25 · 3 lessons" (some with staffing unknown); "Sat 26 · No lessons" for a day with none."""
    day = row["day"]
    short, spoken = f"{day:%a} {day.day}", f"{day:%A} {day.day}"
    marks = [(mark, row[key], one if row[key] == 1 else many) for key, mark, one, many in WEEK_MARKS if row[key]]
    if marks:
        return (" · ".join([short, *(f"{mark} {n}" for mark, n, _ in marks)]),
                f"{spoken}: " + ", ".join(f"{n} {words_}" for _, n, words_ in marks))
    n = row["lessons"]
    if not n:
        return f"{short} · No lessons", f"{spoken}: no lessons"
    if row["ready"] == n:
        return f"{short} · {readiness.ICONS[READY]} All ready", f"{spoken}: all ready"
    said = _count(n, "lesson", "lessons")
    return f"{short} · {said}", f"{spoken}: {said}"
