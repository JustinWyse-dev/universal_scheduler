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
  (Equestrian page, "Sheet and Outlook").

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
