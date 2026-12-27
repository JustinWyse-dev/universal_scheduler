"""The center board's numbers: every program's day, worst first, and the next 14 days by program (pure: no
Streamlit). Home's Whole center draws them (views/center_home.py), for Leadership and a program manager.

- `scoreboard(rows)`: the day's program lines (todo.program_lines, overview.program_lines' rows) worst first: most
  lessons with no instructor, then most needing people, conflicts, staffing unknown, lessons, then the name. The
  counts are left as they are (a zero stays a zero).
- `fourteen(rows_by_day, top=5)`: a table of the days ahead, one column a day and one row a program, for the
  programs with the most problems (✕ no instructor, ! needs people, ⚠︎ conflicts, ? staffing unknown) over the
  days, then "Everything else" summed. Each cell carries its marks with their counts and the ids behind them.
- `ahead_lines(fourteen)`: the days after the first that need help, one line each, for a phone: "Wed Dec 23 ·
  Recreation ⚠︎ 6 · Equestrian ! 3 · 1 more program".
- `card_words(row)`: a phone's card for one program: ("Recreation · 12 lessons", [(key, "✕ 3 need an instructor"),
  ...]).

Volunteers are never named here: the rows hold counts and booking ids only. Tests: tests/test_center.py.
"""
from __future__ import annotations

from datetime import date

from . import overview, readiness
from .theme import NEEDS, NO_INSTRUCTOR, READY, UNKNOWN

CONFLICT_MARK = "\u26a0\ufe0e"  # as on every card and in home.PART_MARKS: text, never the emoji
# The problems a program's day can have, worst first, each with its mark: the order every count is said in.
MARKS = (("no_instructor", readiness.ICONS[NO_INSTRUCTOR]), ("need_people", readiness.ICONS[NEEDS]),
         ("conflicts", CONFLICT_MARK), ("staffing_unknown", readiness.ICONS[UNKNOWN]))
PROBLEMS = tuple(key for key, _ in MARKS)
MARK = {**dict(MARKS), "ready": readiness.ICONS[READY], "lessons": ""}
# The scoreboard's columns after the program's name: (row key, header words, mark).
COLUMNS = (("lessons", "Lessons", ""),
           ("no_instructor", "No instructor", MARK["no_instructor"]),
           ("need_people", "Need people", MARK["need_people"]),
           ("conflicts", "Conflicts", MARK["conflicts"]),
           ("staffing_unknown", "Staffing unknown", MARK["staffing_unknown"]),
           ("ready", "Ready", MARK["ready"]))
OTHERS = "Everything else"
OTHER = "Other"  # the scoreboard's row for a day's conflicts no program's or department's row counts
TOTAL = "Whole center"  # the scoreboard's last row: the chips' counts (a conflict two programs share counts once)
SHARED_NOTE = "A conflict two programs share counts in both their rows."
FOLD_PAST = 5  # the next 14 days: a program with more problems than this folds to one line
NOTHING = "\u00b7"  # a day of the 14 where nothing needs anyone
TOP = 5


def _n(row: dict, key: str) -> int:
    try:
        return int(row.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def worst_key(row: dict) -> tuple:
    """How one program's day sorts, worst first: no instructor, needs people, conflicts, staffing unknown, then the
    busiest, then the name."""
    return (*(-_n(row, k) for k in PROBLEMS), -_n(row, "lessons"), str(row.get("program") or ""))


def scoreboard(rows: list[dict]) -> list[dict]:
    """The day's program lines, worst first (worst_key). The rows themselves are unchanged."""
    return sorted(rows, key=worst_key)


def other_row(rows: list[dict], day_conflicts: list[dict]) -> dict | None:
    """The scoreboard's "Other" row: the day's conflicts (overview.day_conflicts) that no row counts (their bookings
    belong to no program and no department), so the rows and the chips count the same conflicts. None when every
    conflict has a row."""
    counted = {k for r in rows for k in (r.get("conflict_keys") or ())}
    left = [v for v in day_conflicts if v["key"] not in counted]
    if not left:
        return None
    ids = list(dict.fromkeys(str(i) for v in left for i in v["event_ids"]))
    return {"program": OTHER, "lessons": 0, "no_instructor": 0, "need_people": 0, "staffing_unknown": 0, "ready": 0,
            "on_time_off": 0, "conflicts": len(left), "conflict_keys": [v["key"] for v in left],
            "ids": {"conflicts": ids}}


def totals(row: dict) -> dict[str, int]:
    """A row of the next 14 days summed over its days: {kind: n} for each problem kind."""
    out = {k: 0 for k in PROBLEMS}
    for c in row.get("cells") or ():
        for k in PROBLEMS:
            out[k] += int((c.get("counts") or {}).get(k) or 0)
    return out


FOLD_WORDS = {"no_instructor": ("needs an instructor", "need an instructor"), "need_people": ("needs people",
              "need people"), "conflicts": ("conflict", "conflicts"), "staffing_unknown": ("staffing unknown",
              "staffing unknown")}


def folds(f: dict, past: int = FOLD_PAST) -> list[str]:
    """The programs of the next 14 days with more than `past` problems over the days ("Everything else" never)."""
    return [r["program"] for r in f.get("rows") or () if r["program"] != OTHERS and sum(totals(r).values()) > past]


def fold_words(row: dict) -> str:
    """A folded program's line, worst kind first: 'Ski & Snowboard · 24 need an instructor', 'Recreation · 2 need an
    instructor · 6 conflicts' ('· Show' is the button's)."""
    t = totals(row)
    parts = [f"{t[k]} {FOLD_WORDS[k][0] if t[k] == 1 else FOLD_WORDS[k][1]}" for k in PROBLEMS if t[k]]
    return " · ".join([str(row["program"]), *parts])


def problems(row: dict) -> int:
    """How many problems a program's line counts: ✕, !, ⚠︎ and ? together."""
    return sum(_n(row, k) for k in PROBLEMS)


def _ids(row: dict, keys) -> list[str]:
    """The booking ids behind the counts `keys`, each once, in the order the counts are said."""
    found: list[str] = []
    for key in keys:
        for i in (row.get("ids") or {}).get(key, ()):
            if str(i) not in found:
                found.append(str(i))
    return found


def marks_text(marks: list[tuple[str, int]]) -> str:
    """'✕ 3', '⚠︎ 6 ? 2'; each mark keeps its number (a no-break space between them)."""
    return " ".join(f"{m}\u00a0{n}" for m, n in marks)


def _cell(row: dict, day: date) -> dict:
    marks = [(mark, _n(row, key)) for key, mark in MARKS if _n(row, key)]
    keys = [key for key, _ in MARKS if _n(row, key)]
    return {"day": day, "marks": marks, "ids": _ids(row, keys), "text": marks_text(marks) if marks else NOTHING,
            "counts": {key: _n(row, key) for key in PROBLEMS}}


def _summed(rows: list[dict], program: str) -> dict:
    """Several programs' lines for one day as one: each count summed, the ids joined; a conflict two of them share
    counts once."""
    out = {"program": program, "ids": {}}
    for key in ("lessons", "no_instructor", "need_people", "ready", "staffing_unknown", "on_time_off"):
        out[key] = sum(_n(r, key) for r in rows)
    out["conflict_keys"] = list(dict.fromkeys(k for r in rows for k in (r.get("conflict_keys") or ())))
    out["conflicts"] = (len(out["conflict_keys"]) if any(r.get("conflict_keys") for r in rows)
                        else sum(_n(r, "conflicts") for r in rows))
    for r in rows:
        for key, ids in (r.get("ids") or {}).items():
            have = out["ids"].setdefault(key, [])
            have += [i for i in ids if i not in have]
    return out


def fourteen(rows_by_day: dict[date, list[dict]], *, top: int = TOP) -> dict:
    """The days ahead by program, for the center board's "Next 14 days":

    {"days": [day, ...] in order,
     "rows": [{"program": name, "cells": [cell per day]}, ...]: the `top` programs with the most problems over the
             days (most first, then by name), then "Everything else" (every other program, summed) when there is one,
     "by_day": {day: [{"program", "marks", "ids", "counts", "text"}, ...]}: every program with a problem that day,
             the most problems first, then worst_key's order (for ahead_lines)}.

    A cell is {"day", "marks": [(mark, n), ...] in the order ✕, !, ⚠︎, ?, "ids": the ids behind its marks, joined,
    "text": "✕ 3 ⚠︎ 1" or "·" when nothing needs anyone, "counts"}."""
    days = sorted(rows_by_day)
    totals: dict[str, int] = {}
    seen: list[str] = []
    for d in days:
        for r in rows_by_day[d] or ():
            name = str(r.get("program") or "")
            if name and name not in seen:
                seen.append(name)
            totals[name] = totals.get(name, 0) + problems(r)
    named = sorted((p for p in seen if totals.get(p)), key=lambda p: (-totals[p], p))[:top]
    rest = [p for p in seen if p not in named]
    out_rows = []
    for name in named:
        cells = []
        for d in days:
            row = next((r for r in rows_by_day[d] or () if r.get("program") == name), {"program": name})
            cells.append(_cell(row, d))
        out_rows.append({"program": name, "cells": cells})
    if rest:
        out_rows.append({"program": OTHERS, "cells": [
            _cell(_summed([r for r in rows_by_day[d] or () if r.get("program") in rest], OTHERS), d) for d in days]})
    by_day = {}
    for d in days:
        # Most problems first (a day's lines say where help is needed most), then worst_key's order.
        found = sorted((r for r in rows_by_day[d] or () if problems(r)), key=lambda r: (-problems(r), *worst_key(r)))
        by_day[d] = [{"program": r["program"], **_cell(r, d)} for r in found]
    return {"days": days, "rows": out_rows, "by_day": by_day}


SHOWN_ON_A_LINE = 2  # programs named on one of the days ahead; the rest counted


def day_words(d: date) -> str:
    return f"{d:%a %b} {d.day}"


def ahead_lines(f: dict, *, after: date | None = None) -> list[tuple[date, str, list[str]]]:
    """The days after `after` (the first day of `f`: the day shown) that need help, soonest first, one line each:
    (day, "Wed Dec 23 · Recreation ⚠︎ 6 · Equestrian ! 3 · 1 more program", ids). At most two programs are named,
    the most problems first; the rest are counted. A day where nothing needs anyone has no line."""
    days = f.get("days") or []
    if not days:
        return []
    after = days[0] if after is None else after
    out = []
    for d in days:
        if d <= after:
            continue
        found = f["by_day"].get(d) or []
        if not found:
            continue
        parts = [day_words(d)] + [f"{p['program']} {p['text']}" for p in found[:SHOWN_ON_A_LINE]]
        more = len(found) - SHOWN_ON_A_LINE
        if more > 0:
            parts.append(f"{more} more {'program' if more == 1 else 'programs'}")
        ids = list(dict.fromkeys(i for p in found for i in p["ids"]))
        out.append((d, " \u00b7 ".join(parts), ids))
    return out


def card_words(row: dict) -> tuple[str, list[tuple[str, str]]]:
    """One program on a phone's card: its head ("Recreation · 12 lessons", "Adventure · No lessons") and its counts
    as overview.parts says them, each with its mark ("✕ 3 need an instructor", "! 1 needs people", "⚠︎ 2 conflicts",
    "? 1 staffing unknown", "✓ 9 ready", "1 instructor on time off"), each with the key in row["ids"] it opens.
    With nothing wrong, one: ("lessons", "✓ All 6 lessons ready")."""
    n = _n(row, "lessons")
    head = f"{row.get('program', '')} \u00b7 {n} {'lesson' if n == 1 else 'lessons'}" if n else \
        f"{row.get('program', '')} \u00b7 No lessons"
    parts = overview.parts(row)
    if len(parts) == 1 and parts[0][0] == "lessons":
        text = parts[0][1]
        return head, ([("lessons", f"{MARK['ready']} {text}")] if n else [])
    found = []
    for key, text in parts:
        if key == "lessons":
            continue
        mark = MARK.get(key, "")
        found.append((key, f"{mark} {text}" if mark else text))
    return head, found
