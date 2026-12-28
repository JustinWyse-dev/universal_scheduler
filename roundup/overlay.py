"""The time-block overlay: every program on one day, one row per calendar, one column per time block.

Leadership asked for "the whole picture of the day" and Recreation for "one overlay of every program
in a time block, with no scrolling". Columns are Recreation's time blocks (the shared clock most
programs keep), with "Early" before the first and "Evening" after the last. A program sits in the
block its lesson time starts in (its staff set-up time is left out). A busy calendar (a ski morning)
shows as one counted item per block instead of a long list.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time

import pandas as pd

from . import config as C
from . import needs as needs_mod
from . import readiness, rules, twins

SHOWN_TYPES = (*C.PROGRAM_EVENT_TYPES, "offering", "camp", "training", "meeting")
GROUP_OVER = 3  # more than this many items from one calendar in one block: show a count instead


@dataclass
class Block:
    key: str
    label: str
    start: time | None
    end: time | None


@dataclass
class Item:
    ids: list[str]
    text: str
    small: str = ""
    needs: list[str] = field(default_factory=list)  # e.g. ["needs an instructor"]
    conflict: bool = False
    status: str = "confirmed"
    counted: bool = False  # one item standing for several bookings ("12 lessons")


def blocks() -> list[Block]:
    rec = [b for b in C.BLOCK_SETS["rec"] if b["kind"] != "lunch"]
    out = [Block("early", "Early", None, rec[0]["start"])]
    for i, b in enumerate(rec):
        out.append(Block(f"b{i}", b["label"].replace(" Lunch", ""), b["start"], b["end"]))
    out.append(Block("evening", "Evening", rec[-1]["end"], None))
    return out


def _lesson_start(ev) -> datetime:
    start = ev["start"]
    pad = ev.get("buffer_before_min") or 0
    return (start + pd.Timedelta(minutes=float(pad))).to_pydatetime() if pad else start.to_pydatetime()


def block_of(ev, all_blocks: list[Block]) -> str:
    """The block a booking starts in (its set-up time left out). One that starts between two blocks, over lunch or
    in a gap, goes under the next: a 12:30 PM ski lesson is in 12:45–2:00 PM, never in 10:30–11:45 AM."""
    t = _lesson_start(ev).time()
    timed = [b for b in all_blocks if b.start and b.end]
    if t < timed[0].start:
        return "early"
    for b in timed:
        if t < b.end:
            return b.key
    return "evening"


def _short(ev) -> str:
    """What an item says: its program in words and its group ("Archery · Afternoon Group",
    readiness.programs_said); the code only when Roundup knows no name for it. A title from a sheet, Salesforce or
    GoMeddo already says what it is, unless it starts with its own code (the school district's "TB - Ridge Middle"
    reads "Teambuilding · Ridge Middle", words.title)."""
    code = ev.get("program_code") or ""
    if ev["source"] != "outlook" or not code:
        from . import words
        return words.title(ev) or ev["title"]
    rest = ev.get("group_name") or ev["title"]
    if code and rest.startswith(code):
        rest = rest[len(code):].lstrip(" -–·")
    name = readiness.programs_said(code) or code
    return f"{name} · {rest}" if rest else (name or ev["title"])


def build(events: pd.DataFrame, day: date, conflict_ids: set[str] | None = None) -> dict:
    """{"blocks": [...], "rows": [(calendar key, {block key: [Item]})], "empty": bool}.

    `events` should already carry `cal` (calendars.assign). Each booking shows once, as on every page
    (roundup/twins.py): a Salesforce offering sits on the Adventure Schedule session or sheet line that says
    who teaches it, with its sign-ups ("5 of 8 signed up"; two offerings sold for one session add up), and
    each ski lesson once. Events folded beforehand (ui.Context.fold_ski) show the same.
    """
    conflict_ids = conflict_ids or set()
    all_blocks = blocks()
    act = rules.active(events)
    act = act[(act["start"].dt.date == day) & ~act["all_day"] & act["event_type"].isin(SHOWN_TYPES)]
    found = twins.pairs(act)  # the same pairs as everywhere: a day group beside a session takes nothing of it
    kept = twins.fold(act).sort_values(["start", "title"]).to_dict("records")
    planned = any(e["source"] == "outlook" for e in kept)
    for ev in kept:
        ev["_also"] = list(found.get(ev["event_id"], ()))
        if (ev["source"] == "portal" and set(rules.codes_of(ev)) & set(C.BLOCK_CAP_CODES) and planned):
            ev["_sf_only"] = True  # sold in Salesforce, but nobody planned it on the Adventure Schedule
    cells: dict[str, dict[str, list[dict]]] = {}
    for ev in kept:
        cal = ev.get("cal") or "other"
        cells.setdefault(cal, {}).setdefault(block_of(ev, all_blocks), []).append(ev)
    order = {k: i for i, k in enumerate(C.CALENDARS)}
    rows = []
    for cal in sorted(cells, key=lambda k: order.get(k, 99)):
        row: dict[str, list[Item]] = {}
        for bkey, evs in cells[cal].items():
            row[bkey] = _items(evs, conflict_ids)
        rows.append((cal, row))
    return {"blocks": all_blocks, "rows": rows, "empty": not rows}


def _items(evs: list[dict], conflict_ids: set[str]) -> list[Item]:
    def needs_words(ev):
        words = [needs_mod.KINDS[k]["one"] for k, _, _ in needs_mod.needs_of(ev)]
        return words + (["not on the Adventure Schedule"] if ev.get("_sf_only") else [])

    if len(evs) > GROUP_OVER:
        n_need = sum(1 for e in evs if needs_words(e))
        kinds = sorted({w for e in evs for w in needs_words(e)})
        noun = {"individual lesson": "lessons", "offering": "lessons", "session": "sessions",
                "day group": "groups"}.get(evs[0]["event_type"], "programs")
        small = f"{n_need} {'needs' if n_need == 1 else 'need'} " + " or ".join(
            k.replace("needs ", "") for k in kinds) if n_need else ""
        return [Item(ids=[e["event_id"] for e in evs], text=f"{len(evs)} {noun}", small=small,
                     needs=kinds, conflict=any(e["event_id"] in conflict_ids for e in evs), counted=True)]
    out = []
    for e in evs:
        n_staff = len(e["staff"]) if isinstance(e["staff"], list) else 0
        # Its twins' sign-ups added up (twins.fold), or its own: an offering's, or a twin's carried on beforehand.
        signed = e.get("booked_of") or twins.booked_of(e.get("booked"), e.get("capacity"))
        signed = f"{signed} signed up" if signed else ""
        small = " · ".join(x for x in (f"{n_staff} staff" if n_staff else "", signed) if x)
        out.append(Item(ids=[e["event_id"], *e.get("_also", [])], text=_short(e), small=small, needs=needs_words(e),
                        conflict=bool(conflict_ids & {e["event_id"], *e.get("_also", [])}), status=e["status"]))
    return out
