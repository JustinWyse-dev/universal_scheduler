"""Holds and requests, most urgent first: Group reservations' Holds tab (views/groups_board.py) and its Home's
Holds to follow up (views/groups_home.py) read them from here, so one hold reads one way everywhere.

Pure: no Streamlit. Roundup changes nothing in Salesforce or Outlook: each hold's next step says where a person
confirms or releases it.

    rows(events, today)  -> one dict per booking on hold, requested or a Salesforce draft over the next WINDOW_DAYS
    title(ev), place(ev) -> "Van 12 · School field trip", "Lodge stay · 2 guests"; "MPR2 · Van 12"
    order(rows)          -> most urgent first (ORDER_HELP says how, in one sentence)
    words(row)           -> "◐ On hold 12 days · starts in 10 days"
    next_step(ev)        -> "Confirm or release it in Salesforce"
    two_holds(hits, ...) -> "ⓘ Check: two holds on MPR2, Sat Jan 9 · decide which to confirm"
    ORDER_WORDS          -> the booking order in words (who keeps a time), never a priority number

A hold's age comes from its "Date Scheduled" note line; else from the record's last change, said as "last
changed 12 days ago" (never as if it were the hold's age); else it isn't shown. The sources don't record when a
hold was made, and Roundup never pretends they do.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from . import config as C
from . import people, planning, resday, rules, todo, words as said

HALF = "\u25d0"   # ◐: on hold (with a striped edge where it is drawn), never a color alone; a hold's mark alone
INFO = "\u24d8"   # ⓘ: a check
STATUSES = ("hold", "request", "draft")  # C.PENDING_STATUSES without "estimate" (estimates only when asked)
# TO CONFIRM with Group reservations: how far ahead the list looks, what counts as soon, and how long a hold may
# stand before it comes up the list.
WINDOW_DAYS = 60
SOON_DAYS = todo.HOLD_DAYS   # 14
STOOD_DAYS = 14
WORD = {"hold": "On hold", "request": "Requested", "draft": "Draft", "estimate": "Estimate"}
SALESFORCE_SOURCES = ("portal", "lodge", "group_estimates", "salesforce")
PLACE_RULES = ("room_double_booked", "vehicle_double_booked")
ORDER_HELP = (f"Holds whose booking starts within {SOON_DAYS} days come first, soonest first; then holds that have "
              f"stood {STOOD_DAYS} days or more, longest first; then the rest, soonest first.")


def _order_words() -> str:
    labels = [C.PRIORITY_LABELS[k].lower() for k in sorted(C.PRIORITY_LABELS)]
    first, rest = labels[0], labels[1:]
    tail = ", then ".join(rest)
    return (f"Who keeps a time: {first} first, then {tail}. At the same level, confirmed bookings come before "
            "holds, and holds before requests.")


ORDER_WORDS = _order_words()


def _plural(n: int, one: str) -> str:
    return f"{n} {one}" if n == 1 else f"{n} {one}s"


def _real_time(value) -> pd.Timestamp | None:
    """A real time, or None (NaT, the far-future stand-in rules use for 'no time', or nothing)."""
    if value is None:
        return None
    try:
        ts = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(ts) or ts >= pd.Timestamp("2200-01-01") or ts <= pd.Timestamp("1990-01-01"):
        return None
    return ts


def held_since(ev) -> tuple[date | None, str]:
    """When the hold was made, as far as the sources say: (its "Date Scheduled" note line's date, "scheduled"); else
    (the record's last change, "changed"); else (None, "")."""
    line = people.note_value(str(ev.get("notes") or ""), r"date\s+scheduled")
    if line:
        try:
            got = pd.to_datetime(line.split("|")[0].strip(), errors="coerce")
        except (TypeError, ValueError):
            got = pd.NaT
        got = _real_time(got)
        if got is not None:
            return got.date(), "scheduled"
    changed = _real_time(ev.get("updated_at"))
    if changed is not None:
        return changed.date(), "changed"
    return None, ""


def starts_words(first: date, today: date) -> str:
    """'starts today', 'starts tomorrow', 'starts in 4 days' (counted from today), 'started Mon Dec 14'."""
    n = (first - today).days
    if n < 0:
        return f"started {first:%a %b} {first.day}"
    return "starts today" if n == 0 else "starts tomorrow" if n == 1 else f"starts in {n} days"


def next_step(ev) -> str:
    """Where a person confirms or releases it, in words (Roundup writes nothing there)."""
    source = str(ev.get("source") or "")
    if source == "outlook":
        return "Confirm or release it on its Outlook calendar"
    if source in SALESFORCE_SOURCES:
        return "Confirm or release it in Salesforce"
    if source == "school_district":
        return "Confirm or release it with the school district"
    return "Confirm or release it where it was booked"


def title(ev) -> str:
    """The booking in words: a lodge stay as resday.stay_title says it ("Lodge stay · 2 guests"; the row's place
    names the room), anything else its title with its codes said in words (words.title: "Archery · Morning Group",
    "Van 12 · School field trip"), never "Lodge Room 202 – Non-Program" or "V12- School field trip"."""
    try:
        if str(ev.get("event_type") or "") == "lodge stay":
            return resday.stay_title(ev)
        return str(said.title(ev))
    except Exception:  # noqa: BLE001 - a row the namer can't read keeps its own title
        return str(ev.get("title") or "")


def place(ev) -> str:
    """Its rooms and vehicles, vehicles by name: "MPR2 · Van 12"."""
    rooms = [str(r) for r in (ev.get("rooms") or []) if str(r).strip()]
    vehicles = [said.vehicle(v) or str(v) for v in (ev.get("vehicles") or []) if str(v).strip()]
    return " · ".join(dict.fromkeys(rooms + vehicles))


def rows(events: pd.DataFrame, today: date, *, estimates: bool = False, window: int = WINDOW_DAYS) -> list[dict]:
    """Each booking on hold, requested or a Salesforce draft (and an estimate, when asked) that runs from today to
    today + window. The caller passes each booking once (ctx.fold_ski on ctx.events). Roundup's own duties are never
    holds: a draft duty is published on Assignments."""
    if events is None or events.empty:
        return []
    wanted = (*STATUSES, "estimate") if estimates else STATUSES
    lo, hi = pd.Timestamp(today), pd.Timestamp(today + timedelta(days=window + 1))
    found = events[events["status"].isin(wanted) & (events["end"] > lo) & (events["start"] < hi)]
    if "source" in found:
        found = found[found["source"].astype(str) != planning.SOURCE]
    out = []
    for ev in found.sort_values(["start", "title"]).to_dict("records"):
        start = pd.Timestamp(ev["start"])
        since, since_from = held_since(ev)
        out.append({
            "event_id": ev["event_id"], "title": title(ev),
            "group": str(ev.get("group_name") or "").strip(), "day": start.date(), "start": start,
            "end": pd.Timestamp(ev["end"]), "all_day": bool(ev.get("all_day")),
            "status": str(ev["status"]), "since": since, "since_from": since_from,
            "days_held": (today - since).days if since is not None and since <= today else None,
            "days_to": (start.date() - today).days, "place": place(ev),
            "department": str(ev.get("department") or ""), "source": str(ev.get("source") or ""),
            "next_step": next_step(ev),
        })
        out[-1]["words"] = words(out[-1], today)
    return out


def _urgency(row: dict) -> tuple:
    held = row.get("days_held")
    if row["days_to"] < SOON_DAYS:
        return (0, row["start"], 0)
    if held is not None and held >= STOOD_DAYS:
        return (1, -held, row["start"])
    return (2, row["start"], 0)


def order(found: list[dict]) -> list[dict]:
    """Most urgent first: a booking that starts within SOON_DAYS, soonest first; then holds standing STOOD_DAYS or
    more, longest first; then the rest, soonest first (ORDER_HELP)."""
    return sorted(found, key=_urgency)


def _changed_words(n: int) -> str:
    return "last changed today" if n == 0 else "last changed yesterday" if n == 1 else f"last changed {n} days ago"


def mark(status: str) -> str:
    """A pending booking's own mark (config.STATUSES): ◐ on hold, ⧗ requested, ✎ a draft, ≈ an estimate. Each is
    its status's alone (Wave 22): ◐ is never a request's or a draft's."""
    return C.STATUSES.get(status, C.STATUSES["hold"])["icon"]


def words(row: dict, today: date | None = None) -> str:
    """'◐ On hold 12 days · starts in 10 days', '◐ On hold · starts tomorrow' (age unknown), '⧗ Requested 3 days ·
    starts today', '✎ Draft · starts in 5 days', '◐ On hold · last changed 12 days ago · starts in 10 days' (an age
    read from the last change says so), 'Estimate · starts in 20 days'. Each leads with its status's mark (mark)."""
    status = row.get("status", "hold")
    word = WORD.get(status, "On hold")
    if today is None:
        today = row["day"] - timedelta(days=int(row["days_to"]))
    starts = starts_words(row["day"], today)
    if status == "estimate":
        return f"{word} · {starts}"
    held = row.get("days_held")
    parts = [word]
    if status != "draft" and held is not None:
        if row.get("since_from") == "scheduled":
            parts = [f"{word} since today" if held == 0 else f"{word} {_plural(held, 'day')}"]
        else:
            parts.append(_changed_words(held))
    return f"{mark(status)} " + " · ".join([*parts, starts])


def _kinds(statuses: list[str]) -> str:
    """'two holds', 'two requests', 'a hold and a request'."""
    held = [s for s in statuses if s in ("hold", "request", "draft")]
    if len(set(held)) > 1:
        return "a hold and a request"
    return "two requests" if held and held[0] == "request" else "two holds"


def _as_dicts(hits) -> list[dict]:
    if hits is None:
        return []
    if isinstance(hits, pd.DataFrame):
        return hits.to_dict("records") if not hits.empty else []
    return [h if isinstance(h, dict) else dict(h.__dict__) for h in hits]


def two_holds(hits, events_by_id: dict, *, today: date | None = None) -> list[dict]:
    """From a run's hits: each room or vehicle with two holds or requests at once (rules._resource_hits makes them a
    check, not a conflict), soonest first: {'words': 'ⓘ Check: two holds on MPR2, Sat Jan 9 · decide which to
    confirm', 'event_ids': [...], 'place': 'MPR2', 'day': date, 'key': the hit's key}. One approved or said to be no
    problem (severity approved or cleared) is settled and left out."""
    out = []
    for h in _as_dicts(hits):
        if h.get("rule_id") not in PLACE_RULES or h.get("severity") != "check":
            continue
        day = h.get("date")
        day = pd.Timestamp(day).date() if day is not None else None
        if today is not None and day is not None and day < today:
            continue
        ids = [str(i) for i in (h.get("event_ids") or ())]
        place = str(h.get("subject") or "")
        if h.get("rule_id") == "vehicle_double_booked":
            place = said.vehicle(place) or place
        kinds = _kinds([str((events_by_id.get(i) or {}).get("status") or "") for i in ids])
        when = f"{day:%a %b} {day.day}" if day is not None else ""
        text = f"{INFO} Check: {kinds} on {place}" + (f", {when}" if when else "") + " · decide which to confirm"
        key = h.get("key") or rules.Violation(h["rule_id"], "", day, tuple(ids), place, "").key
        out.append({"words": text, "event_ids": ids, "place": place, "day": day, "key": key})
    return sorted(out, key=lambda x: (x["day"] or date.max, x["place"]))
