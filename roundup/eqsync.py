"""The Equestrian session sheet and the NAC Equestrian Outlook calendar, side by side.

The sheet is the program's working schedule (every private, group and EAL session, horses and
volunteers); the Outlook calendar holds the groups and outside visits, the team's meetings, barn
chores and closures. Groups are on both, so this module:

- `link_instructors()`: the sheet names instructors by first name; when exactly one person on the
  Equestrian calendar has that first name, the sheet's lessons use that person, so one instructor
  isn't counted as two people.
- `merge()`: pairs each Outlook group with the sheet's line for it (same day, a shared name or
  overlapping times). The pair shows once, as the sheet's line with the Outlook link, and a note
  when Outlook has other times. It returns the list of every pair and of what is on one side only
  (Equestrian page, "Does it match?",
  views/match_view.py, with each difference's next step in NEXT_STEP).

Meetings, barn chores, closures and all-day notes on the Outlook calendar aren't lessons and are
left alone.
"""
from __future__ import annotations

import re

import pandas as pd

from . import calendars
from .rules import fmt_range
from .sources import equestrian

SYNC_COLUMNS = ["date", "status", "sheet_title", "sheet_start", "sheet_end", "outlook_title", "outlook_start",
                "outlook_end", "sheet_event_id", "outlook_event_id"]
STATUS_ORDER = ("times differ", "only in Outlook", "only on the sheet", "same")
# "Does it match?" (views/match_view.py): each difference between the sheet and Outlook, and the next step in words.
# Roundup only reads both: the step says what a person changes, and where.
STATUS_WORDS = {"times differ": "Times differ", "only in Outlook": "Only in Outlook",
                "only on the sheet": "Only on the sheet", "same": "Same"}
NEXT_STEP = {"times differ": "change the time on the sheet or in Outlook so they agree",
             "only in Outlook": "add it to the sheet, or take it off the calendar",
             "only on the sheet": "add it to the NAC Equestrian calendar in Outlook"}
_NOT_A_LESSON = re.compile(r"\b(meeting|chores?|huddle|training|closed|holiday|christmas|orientation|"
                           r"inservice|in-service|clinic day|vet|farrier)\b", re.I)
_STOP = {"the", "and", "for", "nac", "eal", "group", "groups", "school", "district", "camp", "day", "riding",
         "lesson", "lessons", "session", "center", "elementary", "middle", "high"}


def _from_sheet(ev) -> bool:
    return ev.get("source") == equestrian.SOURCE


def _on_outlook_calendar(ev) -> bool:
    return ev.get("source") != equestrian.SOURCE and "equestrian" in calendars.outlook_calendars(ev)


def link_instructors(raw: pd.DataFrame) -> pd.DataFrame:
    """Sheet first names -> the one person on the Equestrian calendar with that first name."""
    if raw.empty or "source" not in raw.columns or not (raw["source"] == equestrian.SOURCE).any():
        return raw
    people: dict[str, dict[str, str]] = {}  # first name -> {staff_id: full name}
    for ev in raw.to_dict("records"):
        if not _on_outlook_calendar(ev) and ev.get("department") != "Equestrian":
            continue
        ids = ev.get("staff") if isinstance(ev.get("staff"), list) else []
        names = ev.get("staff_names") if isinstance(ev.get("staff_names"), list) else []
        for sid, name in zip(ids, names):
            parts = str(name or "").split()
            if len(parts) >= 2:
                people.setdefault(parts[0].lower(), {})[sid] = name
    unique = {first: next(iter(found.items())) for first, found in people.items() if len(found) == 1}
    if not unique:
        return raw
    out = raw.copy()
    rows = out["source"] == equestrian.SOURCE
    for i in out.index[rows]:
        names = out.at[i, "staff_names"] if isinstance(out.at[i, "staff_names"], list) else []
        if not names:
            continue
        linked = [unique.get(n.lower()) if len(n.split()) == 1 else None for n in names]
        out.at[i, "staff"] = [m[0] if m else sid for m, sid in zip(linked, out.at[i, "staff"])]
        out.at[i, "staff_names"] = [m[1] if m else n for m, n in zip(linked, names)]
    return out


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", str(text).lower()) if len(w) >= 3 and w not in _STOP}


def _overlap(a, b) -> bool:
    return a["start"] < b["end"] and b["start"] < a["end"]


def _match(outlook_ev: dict, candidates: list[dict]) -> dict | None:
    """The sheet line an Outlook group is: shared name first, then overlapping time."""
    words = _words(outlook_ev["title"])
    named = [c for c in candidates if words & _words(f"{c['group_name']} {c['title']}")]
    if named:
        return min(named, key=lambda c: abs((c["start"] - outlook_ev["start"]).total_seconds()))
    timed = [c for c in candidates if _overlap(c, outlook_ev)]
    return timed[0] if len(timed) == 1 else None


def merge(events: pd.DataFrame, window: tuple[str, str] = ("", "")) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(events with each matched Outlook group folded into its sheet line, the comparison).

    `window` is the days the Outlook snapshot covers: a sheet group outside it isn't "only on the
    sheet", Outlook just wasn't read that far."""
    empty = pd.DataFrame(columns=SYNC_COLUMNS)
    if events.empty or not (events["source"] == equestrian.SOURCE).any():
        return events, empty
    recs = events.to_dict("records")
    sheet_days = {e["start"].date() for e in recs if _from_sheet(e)}
    # Lines that can be on Outlook: groups and EAL sessions (private and group riding lessons aren't).
    sheet = [e for e in recs if _from_sheet(e) and e["event_type"] != "MOD" and {"group", "eal"} & set(e["tags"])]
    outlook = [e for e in recs if _on_outlook_calendar(e) and not e["all_day"]
               and e["start"].date() in sheet_days and not _NOT_A_LESSON.search(str(e["title"]))
               and e["event_type"] not in calendars.STAFF_TYPES]
    used: set[str] = set()
    rows, drop, updates = [], set(), {}
    for o in sorted(outlook, key=lambda e: e["start"]):
        day = o["start"].date()
        cands = [s for s in sheet if s["start"].date() == day and s["event_id"] not in used]
        s = _match(o, cands)
        if s is None:
            rows.append(_row(day, "only in Outlook", None, o))
            continue
        used.add(s["event_id"])
        drop.add(o["event_id"])
        same = s["start"] == o["start"] and s["end"] == o["end"]
        rows.append(_row(day, "same" if same else "times differ", s, o))
        note = s["notes"]
        if not same:
            note = " | ".join(x for x in (f"Outlook has: {fmt_range(o['start'], o['end'])}", note) if x)
        updates[s["event_id"]] = {
            "web_link": o["web_link"] or s["web_link"], "notes": note,
            "calendar": f"{s['calendar']} + {o['calendar']}",
            "staff": list(dict.fromkeys([*s["staff"], *o["staff"]])),
        }
    first = pd.Timestamp(window[0]).date() if window and window[0] else None
    last = pd.Timestamp(window[1]).date() if window and window[1] else None
    for s in sheet:
        day = s["start"].date()
        if (first and day < first) or (last and day > last):
            continue
        if s["event_id"] not in used and s["group_name"]:
            rows.append(_row(s["start"].date(), "only on the sheet", s, None))
    out = events[~events["event_id"].isin(drop)].copy()
    for eid, change in updates.items():
        i = out.index[out["event_id"] == eid][0]
        for col, value in change.items():
            out.at[i, col] = value
    sync = pd.DataFrame(rows, columns=SYNC_COLUMNS) if rows else empty
    if not sync.empty:
        sync["_o"] = sync["status"].map({s: i for i, s in enumerate(STATUS_ORDER)})
        sync = sync.sort_values(["date", "_o", "sheet_start"]).drop(columns="_o").reset_index(drop=True)
    return out.reset_index(drop=True), sync


def _row(day, status: str, s: dict | None, o: dict | None) -> dict:
    return {"date": day, "status": status,
            "sheet_title": s["title"] if s else "", "sheet_start": s["start"] if s else pd.NaT,
            "sheet_end": s["end"] if s else pd.NaT,
            "outlook_title": o["title"] if o else "", "outlook_start": o["start"] if o else pd.NaT,
            "outlook_end": o["end"] if o else pd.NaT,
            "sheet_event_id": s["event_id"] if s else "", "outlook_event_id": o["event_id"] if o else ""}


# ---------------------------------------------------------------------------
# The session sheet against GoMeddo (Equestrian lessons as GoMeddo holds them)
# ---------------------------------------------------------------------------
# GoMeddo colors each lesson by how ready it is. Roundup says the same thing in words with an icon,
# so nothing depends on color alone (and none of them is drawn in Moab Orange). Each mark means what it means
# everywhere in Roundup: "Partly ready" and "Needs work" both need people ("!"), told apart by their words; ◐ is a
# hold's alone.
READINESS = {
    "Ready": ("✓", "green", "Instructor, horse and every volunteer spot are in place."),
    "Partly ready": ("!", "blue", "Instructor and horse are in place; some volunteer spots are open."),
    "Needs work": ("!", "orange", "No instructor or no horse yet."),  # needs people, never a conflict's ⚠︎
    "Open": ("○", "gray", "An open slot with no rider yet."),
    "Unavailable": ("■", "black", "Blocked: the arena or horse can't be booked."),
}
READINESS_ORDER = tuple(READINESS)
GOMEDDO_COLUMNS = ["date", "status", "readiness", "sheet_title", "sheet_start", "sheet_end", "gomeddo_title",
                   "gomeddo_start", "gomeddo_end", "check", "sheet_event_id"]
GOMEDDO_ORDER = ("only on the sheet", "only in GoMeddo", "times differ", "same")
# The sheet against GoMeddo, in "Does it match?": GoMeddo lives in Salesforce, so a change there goes through
# Salesforce's admin. "instructor differs" is a lesson GoMeddo has at the same time with another instructor or none
# (compare_gomeddo's check); "open slot" is an open slot or a blocked time only GoMeddo has, which needs nothing.
GOMEDDO_WORDS = {"times differ": "Times differ", "only in GoMeddo": "Only in GoMeddo",
                 "only on the sheet": "Only on the sheet", "instructor differs": "Instructor differs",
                 "open slot": "Only in GoMeddo", "same": "Same"}
GOMEDDO_NEXT_STEP = {"times differ": "Ask Salesforce's admin",
                     "only in GoMeddo": "add it to the sheet, or ask Salesforce's admin to take it out of GoMeddo",
                     "only on the sheet": "ask Salesforce's admin to add it to GoMeddo",
                     "instructor differs": "Ask Salesforce's admin",
                     "open slot": "nothing to change: an open slot or a blocked time"}
NOT_A_LESSON = ("Open", "Unavailable")  # GoMeddo readiness of a slot that isn't a lesson


def gomeddo_kind(status: str, readiness: str, check: str) -> str:
    """The kind of difference a compare_gomeddo row is ("same" when none): its status, "instructor differs" for a
    lesson at the same time with a check, "open slot" for an open slot or a blocked time only GoMeddo has."""
    if status == "same":
        return "instructor differs" if check else "same"
    if status == "only in GoMeddo" and readiness in NOT_A_LESSON:
        return "open slot"
    return status


def readiness_label(status: str) -> str:
    """'Partly ready' -> '! Partly ready' (an unknown status is shown as GoMeddo spells it)."""
    status = str(status or "").strip()
    if not status:
        return ""
    icon = READINESS.get(status, ("•",))[0]
    return f"{icon} {status}"


def gomeddo_lessons(records: list[dict], lodge_types=()) -> pd.DataFrame:
    """GoMeddo reservations that aren't lodge rooms, local time: title, start, end, readiness, instructor."""
    rows = []
    for r in records or []:
        res = r.get("B25__Resource__r") or {}
        if (res.get("B25__Resource_Type__r") or {}).get("Name") in lodge_types:
            continue
        start, end = r.get("B25__StartLocal__c"), r.get("B25__EndLocal__c")
        if not start or not end:
            continue
        rows.append({"id": r.get("Id", ""), "title": str(r.get("B25__Title__c") or ""),
                     "start": pd.Timestamp(start), "end": pd.Timestamp(end),
                     "readiness": (r.get("B25__Status__r") or {}).get("Name", "") or "",
                     "instructor": (r.get("Instructor__r") or {}).get("Name", "") or ""})
    return pd.DataFrame(rows, columns=["id", "title", "start", "end", "readiness", "instructor"])


def _first(name: str) -> str:
    return str(name).strip().split(" ")[0].lower() if str(name).strip() else ""


def compare_gomeddo(sheet_rows: pd.DataFrame, lessons: pd.DataFrame) -> pd.DataFrame:
    """Each sheet lesson against GoMeddo's lesson on the same day with the same title: the same, times differ,
    or on one side only; with GoMeddo's readiness and a check when GoMeddo names another instructor or none.
    Only days on the sheet are compared (GoMeddo runs further ahead)."""
    if sheet_rows is None or sheet_rows.empty:
        return pd.DataFrame(columns=GOMEDDO_COLUMNS)
    rows = sheet_rows[sheet_rows["kind"] != "mod"].copy()
    rows["day"] = pd.to_datetime(rows["date"]).dt.date
    days = set(rows["day"])
    gm = lessons.copy() if lessons is not None else pd.DataFrame(columns=["id", "title", "start", "end"])
    gm = gm[gm["start"].dt.date.isin(days)] if not gm.empty else gm
    used: set[str] = set()
    out = []
    for r in rows.sort_values(["day", "start"]).to_dict("records"):
        s_start, s_end = pd.Timestamp(f"{r['day']} {r['start']}"), pd.Timestamp(f"{r['day']} {r['end']}")
        same_day = gm[(gm["start"].dt.date == r["day"]) & (gm["title"] == r["title"]) & ~gm["id"].isin(used)] \
            if not gm.empty else gm
        if not same_day.empty:
            same_day = same_day.assign(_gap=(same_day["start"] - s_start).abs()).sort_values("_gap")
        g = same_day.iloc[0].to_dict() if not same_day.empty else None
        sid = equestrian.row_event_id(r)
        if g is None:
            out.append({"date": r["day"], "status": "only on the sheet", "readiness": "", "sheet_title": r["title"],
                        "sheet_start": s_start, "sheet_end": s_end, "gomeddo_title": "", "gomeddo_start": pd.NaT,
                        "gomeddo_end": pd.NaT, "check": "", "sheet_event_id": sid})
            continue
        used.add(g["id"])
        status = "same" if (g["start"], g["end"]) == (s_start, s_end) else "times differ"
        teachers = [t.strip() for t in str(r.get("instructors", "")).split(";") if t.strip()]
        check = ""
        if teachers and not g["instructor"]:
            check = "GoMeddo has no instructor"
        elif g["instructor"] and _first(g["instructor"]) not in {_first(t) for t in teachers}:
            check = f"GoMeddo says {g['instructor']}" if teachers else "The sheet has no instructor"
        out.append({"date": r["day"], "status": status, "readiness": g["readiness"], "sheet_title": r["title"],
                    "sheet_start": s_start, "sheet_end": s_end, "gomeddo_title": g["title"],
                    "gomeddo_start": g["start"], "gomeddo_end": g["end"], "check": check, "sheet_event_id": sid})
    for g in (gm[~gm["id"].isin(used)].to_dict("records") if not gm.empty else []):
        out.append({"date": g["start"].date(), "status": "only in GoMeddo", "readiness": g["readiness"],
                    "sheet_title": "", "sheet_start": pd.NaT, "sheet_end": pd.NaT, "gomeddo_title": g["title"],
                    "gomeddo_start": g["start"], "gomeddo_end": g["end"], "check": "", "sheet_event_id": ""})
    res = pd.DataFrame(out, columns=GOMEDDO_COLUMNS)
    if not res.empty:
        res["_o"] = res["status"].map({s: i for i, s in enumerate(GOMEDDO_ORDER)})
        res["_t"] = res["sheet_start"].fillna(res["gomeddo_start"])
        res = res.sort_values(["date", "_o", "_t"]).drop(columns=["_o", "_t"]).reset_index(drop=True)
    return res
