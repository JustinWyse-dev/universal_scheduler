"""Roundup's own plans laid over the snapshot (pure; no Streamlit, no database).

- `merge()` adds assignments (a person, horse, room, vehicle or equipment on an event) and duties to
  the schedule. Drafts go in too, tagged "draft", so the rules flag a double-booked van or a person in
  two places before anything is published. An assignment with `replaces` takes that person or resource's
  place (a swap); kind "move" gives the event a new time (a fix from Conflicts). Someone who said they
  can't make a shift is taken off it (tagged "declined:<id>"), and an event left with nobody to teach it
  needs someone ("uncovered"). Duties join the schedule first, so a person put on a duty shows on it. A
  volunteer put on an event in Roundup (kind "volunteer": they picked up a spot offered to them) fills one
  of its volunteer spots ("vol-added:<id>"; "vol-listed:<id>" too when the booking's note line names them
  already); they're never added to its staff, so they never show as its instructor or staff, and `on_it` /
  `on_mask` find their own spots for their own pages. Last, every lesson is marked again with who on it is
  on time off (`away.mark`), so every page reads the same "No instructor, on time off". A booking a published
  assignment changed is tagged "changed:<id>" (a move "moved-from:<start/end>" too): `changes_on()` says what
  changed, when and as which role, for the "✎ Changed in Roundup" mark (C.CHANGED_MARK_DAYS).
- Weekly availability: `hours_on()` says when someone works on a day (their approved weekly pattern,
  minus approved time off, plus approved extra days). None means "no pattern on file": nothing is judged.
  `time_off()` and `off_during()`: approved time off (a part day counts only where it overlaps a booking).
- `draft_violations()` picks out the conflicts a draft would cause.

The frames come from `store.Store.rows(...)`; tests build them by hand.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta

import pandas as pd

from . import away, calendars, catalog, people
from . import config as C
from .schema import normalize_events

DRAFT_TAG = "draft"
DUTY_TAG = "duty"
# Someone said in Roundup they can't make it: "declined:<staff id>" (a volunteer: "declined-vol:<id>").
# They are taken off the event; when nobody else is left to teach or work it, it is also "uncovered",
# which needs.needs_of counts as needing someone.
DECLINED_TAG = "declined"
DECLINED_VOL_TAG = "declined-vol"
UNCOVERED_TAG = "uncovered"
# A volunteer put on an event in Roundup: "vol-added:<staff id>" (needs.needs_of counts one spot filled).
VOL_ADDED_TAG = "vol-added"
# That volunteer is named on the booking's own "Interns/Volunteer:" note line too: "vol-listed:<staff id>",
# beside "vol-added". The coordinator copied the pick-up into Outlook, so what the line still asks for
# ("Interns/Volunteer: Wren, 1 needed") was written with them in it: needs.needs_of doesn't take their spot off
# it a second time. My schedule (on_it) and the TV board read "vol-added" alone, as before.
VOL_LISTED_TAG = "vol-listed"
# A volunteer who picked a spot up in Roundup and then said they can't make it: "vol-left:<staff id>". Their
# vol-added tag comes off (the spot is open again); this only says who, so it counts no spot of its own,
# unless the note line names them too ("vol-listed"): then the spot the line had them in opens again.
VOL_LEFT_TAG = "vol-left"
VOLUNTEER = "volunteer"  # the assignment kind for a volunteer who picked up a spot (store.VOLUNTEER)
# A published Roundup plan changed this booking: "changed:<assignment id>" (someone swapped in or added, a van, room,
# horse or equipment put on it, a volunteer who picked up a spot, a new time). A move also says where it came from:
# "moved-from:<start/end>" (span_text), the time before Roundup's first published move. A draft gets neither: it keeps
# the "draft" tag. changes_on() says each change in words.
CHANGED_TAG = "changed"
MOVED_FROM_TAG = "moved-from"
# What a person confirms (a shift, lesson, program, duty or training; not a meeting, time off or a booking).
CONFIRM_TYPES = (*C.PROGRAM_EVENT_TYPES, "training", "duty", *C.SHIFT_LIKE_TYPES, "MOD", "on call")
SOURCE = "roundup"
MOVE = "move"  # an assignment kind: the event at a new time (value "start/end")
KIND_COLUMN = {"staff": "staff", "horse": "equipment", "room": "rooms", "vehicle": "vehicles",
               "equipment": "equipment"}
# Change this booking (views/edit.py) adds two kinds of its own, values of assignments.kind (no new column):
# "<kind>_off" takes a person, room, vehicle, horse or equipment off a booking (value: who or what; nobody takes
# their place), and "volunteers_needed" says how many volunteers it asks for now (value: the number; replaces: how
# many it asked before), written into its "Interns/Volunteer:" note line, which needs.py counts from.
OFF = "_off"
VOLUNTEERS_NEEDED = "volunteers_needed"
EDIT_KINDS = (MOVE, *(f"{k}{OFF}" for k in KIND_COLUMN), VOLUNTEERS_NEEDED)


def off_kind(kind: str) -> str:
    """The kind that takes a `kind` ("staff", "room" ...) off a booking: "staff_off"."""
    return f"{kind}{OFF}"


def taken_off(kind) -> str:
    """The kind a "<kind>_off" assignment takes off ("staff"), or "" for any other kind."""
    kind = str(kind or "")
    base = kind[:-len(OFF)] if kind.endswith(OFF) else ""
    return base if base in KIND_COLUMN else ""


def with_volunteers_needed(notes: str, n: int) -> str:
    """The note lines with the "Interns/Volunteer:" line asking for `n` volunteers: its "N needed" changed, or the
    line added when it has none (n > 0). The rest of the line (who is listed) stays as it is."""
    parts = [p for p in str(notes or "").split(" | ") if p.strip()] if str(notes or "").strip() else []
    for i, part in enumerate(parts):
        head, sep, value = part.partition(":")
        if sep and people._HELPERS_HEAD_RE.match(head.strip()):
            v = value.strip()
            found = people._NEEDED_RE.search(v)
            if found:
                v = (v[:found.start(1)] + str(n) + v[found.end(1):]) if n else \
                    (v[:found.start()] + v[found.end():]).strip(" ,;")
            elif n:
                v = f"{v}, {n} needed" if v else f"{n} volunteer{'s' if n != 1 else ''} needed"
            if v:
                parts[i] = f"{head.strip()}: {v}"
            else:
                del parts[i]
            return " | ".join(parts)
    if n:
        parts.append(f"Interns/Volunteer: {n} volunteer{'s' if n != 1 else ''} needed")
    return " | ".join(parts)
FRAMES = ("assignments", "duties", "availability_patterns", "availability_exceptions", "horses",
          "horse_unavailable", "change_requests", "overrides", "staff_levels", "availability_requests",
          "availability_responses", "reviews", "rule_settings", "confirmations", "shift_offers", "offer_asks",
          "privacy_settings")


@dataclass
class Plans:
    """Everything Roundup keeps that the schedule reads (one frame per store table)."""
    assignments: pd.DataFrame = field(default_factory=pd.DataFrame)
    duties: pd.DataFrame = field(default_factory=pd.DataFrame)
    availability_patterns: pd.DataFrame = field(default_factory=pd.DataFrame)
    availability_exceptions: pd.DataFrame = field(default_factory=pd.DataFrame)
    horses: pd.DataFrame = field(default_factory=pd.DataFrame)
    horse_unavailable: pd.DataFrame = field(default_factory=pd.DataFrame)
    change_requests: pd.DataFrame = field(default_factory=pd.DataFrame)
    overrides: pd.DataFrame = field(default_factory=pd.DataFrame)
    staff_levels: pd.DataFrame = field(default_factory=pd.DataFrame)
    availability_requests: pd.DataFrame = field(default_factory=pd.DataFrame)
    availability_responses: pd.DataFrame = field(default_factory=pd.DataFrame)
    reviews: pd.DataFrame = field(default_factory=pd.DataFrame)         # conflicts reviewed on Conflicts
    rule_settings: pd.DataFrame = field(default_factory=pd.DataFrame)   # rules changed on Conflicts > Rules
    confirmations: pd.DataFrame = field(default_factory=pd.DataFrame)   # shift answers (Home, My schedule)
    shift_offers: pd.DataFrame = field(default_factory=pd.DataFrame)    # open shifts offered to people
    offer_asks: pd.DataFrame = field(default_factory=pd.DataFrame)      # volunteer spots waiting for the team's yes
    privacy_settings: pd.DataFrame = field(default_factory=pd.DataFrame)  # staff names on Home (privacy.py)

    @classmethod
    def from_store(cls, store) -> "Plans":
        return cls(**{name: store.rows(name) for name in FRAMES})

    @property
    def empty(self) -> bool:
        return all(getattr(self, n).empty for n in FRAMES)

    def published_only(self) -> "Plans":
        """Without drafts: what a role that can't publish sees."""
        def pub(df: pd.DataFrame) -> pd.DataFrame:
            return df[df["status"] == "published"] if not df.empty else df
        return replace(self, assignments=pub(self.assignments), duties=pub(self.duties))


def _t(text) -> time | None:
    if text is None or (isinstance(text, float) and pd.isna(text)) or not str(text).strip():
        return None
    return datetime.strptime(str(text).strip()[:5], "%H:%M").time()


def _d(text) -> date:
    return text if isinstance(text, date) else date.fromisoformat(str(text)[:10])


# ---------------------------------------------------------------------------
# Assignments and duties into the schedule
# ---------------------------------------------------------------------------
def duty_events(duties: pd.DataFrame) -> pd.DataFrame:
    """Each duty as an event. A duty with nobody on it says NOT STAFFED, so it shows as a need."""
    if duties is None or duties.empty:
        return pd.DataFrame()
    from .store import DUTY_KINDS
    rows = []
    for d in duties.to_dict("records"):
        day = _d(d["day"])
        staff = [d["staff_id"]] if d.get("staff_id") else []
        tags = [DUTY_TAG] + ([DRAFT_TAG] if d["status"] != "published" else [])
        rows.append({
            "event_id": f"duty-{int(d['id'])}", "source": SOURCE, "source_id": f"duty {int(d['id'])}",
            "title": d["title"] or DUTY_KINDS.get(d["kind"], "Duty"), "department": d.get("department") or "",
            "event_type": "duty", "program": DUTY_KINDS.get(d["kind"], "Duty"),
            "start": datetime.combine(day, _t(d["start_time"])), "end": datetime.combine(day, _t(d["end_time"])),
            "location": d.get("location") or "", "staff": staff,
            "status": "confirmed" if d["status"] == "published" else "draft",
            "notes": "" if staff else "NOT STAFFED: needs someone", "calendar": "Roundup duties", "tags": tags,
        })
    return normalize_events(pd.DataFrame(rows))


def blank(x) -> bool:
    return x is None or (isinstance(x, float) and pd.isna(x)) or not str(x).strip()


def span_text(start, end) -> str:
    """A new time for kind "move": '2026-12-17T13:00/2026-12-17T14:15'."""
    return f"{pd.Timestamp(start):%Y-%m-%dT%H:%M}/{pd.Timestamp(end):%Y-%m-%dT%H:%M}"


def span_of(text) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """(start, end) from span_text, or None when it doesn't read as one."""
    if blank(text):
        return None
    try:
        a, b = str(text).split("/", 1)
        start, end = pd.Timestamp(a), pd.Timestamp(b)
    except (TypeError, ValueError):
        return None
    return (start, end) if end > start else None


def moved_in_source(move, start, end) -> bool:
    """Has the booking's time changed since this move was planned? The move keeps the time it was planned
    from in `replaces`. When the booking's time now (`start`, `end`: the source's, or an earlier move's)
    isn't that any more, someone changed it in Outlook or Salesforce, and Roundup must not overwrite their
    change. A move with no time kept can't be told, so it counts as current."""
    was = span_of(move.get("replaces"))
    if was is None:
        return False
    now = (pd.Timestamp(start).floor("min"), pd.Timestamp(end).floor("min"))
    return now != (was[0].floor("min"), was[1].floor("min"))


def caught_up(move, start, end) -> bool:
    """Does the booking (as its source has it, or as an earlier move left it) already have the time this
    move plans? Then someone carried the move over to Outlook or Salesforce, as Roundup asked: it's done,
    not "left out"."""
    to = span_of(move.get("value"))
    if to is None:
        return False
    now = (pd.Timestamp(start).floor("min"), pd.Timestamp(end).floor("min"))
    return now == (to[0].floor("min"), to[1].floor("min"))


def stale_moves(events: pd.DataFrame, plans: Plans) -> list[dict]:
    """The moves (drafts and published) that `merge` leaves out because the booking's time changed after
    the move was planned, soonest first. `events` is the schedule as the sources have it (not merged).
    Each: {"id", "event_id", "status", "title", "source", "was", "now", "to"} (the spans: planned from,
    the booking's time now, planned to)."""
    a = plans.assignments
    if a is None or a.empty or events.empty:
        return []
    moves = a[(a["kind"] == MOVE) & a["status"].isin(["draft", "published"])]
    if moves.empty:
        return []
    by_id = events.drop_duplicates("event_id").set_index("event_id")
    now: dict[str, tuple] = {}
    out = []
    for m in moves.sort_values("id").to_dict("records"):  # the order merge lays them in
        if m["event_id"] not in by_id.index or span_of(m["value"]) is None:
            continue
        ev = by_id.loc[m["event_id"]]
        cur = now.get(m["event_id"], (pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])))
        if caught_up(m, *cur):  # the source has the new time now: nothing left to do
            now[m["event_id"]] = span_of(m["value"])
            continue
        if moved_in_source(m, *cur):
            out.append({"id": int(m["id"]), "event_id": m["event_id"], "status": m["status"],
                        "title": ev["title"], "source": ev["source"], "was": span_of(m["replaces"]),
                        "now": cur, "to": span_of(m["value"])})
        else:
            now[m["event_id"]] = span_of(m["value"])
    return sorted(out, key=lambda x: x["now"][0])


def merge(events: pd.DataFrame, plans: Plans, staff: pd.DataFrame | None = None) -> pd.DataFrame:
    """The schedule with Roundup's assignments and duties in it. Events changed by a draft carry the
    "draft" tag; `drafts_on(ev)` says what the drafts on an event are. Events a published assignment changed carry
    "changed:<assignment id>" (a published move "moved-from:<start/end>" too); `changes_on` says what changed.

    An assignment with `replaces` takes that person's or resource's place (a swap: the old one comes off
    the event); kind "move" gives the event the new time in `value`, unless the booking's time changed in
    its source after the move was planned (`moved_in_source`): then the source's time stands. Duties go in
    first, so an assignment on a duty shows on it too. A "<kind>_off" assignment takes that person or resource off
    with nobody in their place, and "volunteers_needed" changes how many volunteers its note line asks for
    (Change this booking, views/edit.py).

    A volunteer's assignment (kind "volunteer"; an older "staff" one naming a volunteer reads the same) fills
    one volunteer spot ("vol-added:<id>") and never goes in `staff`: a volunteer is never listed as an
    event's staff or instructor. When the booking's "Interns/Volunteer:" note line names them as well (by
    first name, as people.who reads it), they're also "vol-listed:<id>": the line was written with them in it.

    Last, each lesson is marked again with who on it is on time off (away.mark: the schedule's own time-off
    entries and the time off approved in `plans`); how many its source put on it is kept from before the
    assignments went in, so someone added to cover makes it whole."""
    out = events.copy()
    moved = False
    duties = duty_events(plans.duties)
    if not duties.empty:
        duties = calendars.assign(duties, staff)
        home = duties["department"].map(lambda d: C.DEPARTMENT_CALENDARS.get(d, "staff"))
        duties["cal"] = home
        duties["cals"] = [[h, "staff"] if h != "staff" else ["staff"] for h in home]
        out = pd.concat([out, duties], ignore_index=True)
        moved = True
    out = away.with_booked(out, staff)  # as its source has it, before Roundup's assignments
    if not plans.assignments.empty and not out.empty:
        index = {eid: i for i, eid in enumerate(out["event_id"])}
        vols = (set(staff.loc[staff["role"] == "volunteer", "staff_id"])
                if staff is not None and not staff.empty else set())
        names = dict(zip(staff["staff_id"], staff["name"])) if staff is not None and not staff.empty else {}
        for col in ("staff", "equipment", "rooms", "vehicles", "tags"):
            out[col] = out[col].apply(list)
        for a in plans.assignments.to_dict("records"):
            i = index.get(a["event_id"])
            if i is None or a["status"] not in ("draft", "published"):
                continue
            pos = out.index[i]
            old = "" if blank(a.get("replaces")) else str(a["replaces"])
            was = None  # a move's time before it
            if a["kind"] == MOVE:
                span = span_of(a["value"])
                # The time it has here: the source's, or an earlier move's (moves go in the order made).
                if span is None or moved_in_source(a, out.at[pos, "start"], out.at[pos, "end"]):
                    continue
                was = (out.at[pos, "start"], out.at[pos, "end"])
                out.at[pos, "start"], out.at[pos, "end"] = span
                moved, what = True, str(a["value"])
            elif a["kind"] == VOLUNTEER or (a["kind"] == "staff" and a["value"] in vols):
                # A volunteer fills a volunteer spot; they never staff or teach it.
                tag = f"{VOL_ADDED_TAG}:{a['value']}"
                if tag not in out.at[pos, "tags"]:
                    out.at[pos, "tags"] = [*out.at[pos, "tags"], tag]
                    if people.on_helpers_line(str(out.at[pos, "notes"] or ""), names.get(a["value"], "")):
                        out.at[pos, "tags"] = [*out.at[pos, "tags"], f"{VOL_LISTED_TAG}:{a['value']}"]
                what = str(a["value"])
            elif taken_off(a["kind"]):
                # Taken off (Change this booking): nobody takes their place. Gone already (the source dropped
                # them, or another change did): nothing to do.
                base = taken_off(a["kind"])
                col = KIND_COLUMN[base]
                items = list(out.at[pos, col])
                if a["value"] not in items:
                    continue
                out.at[pos, col] = [x for x in items if x != a["value"]]
                if base == "staff" and pd.notna(out.at[pos, "staff_assigned"]) and out.at[pos, "staff_assigned"] > 0:
                    out.at[pos, "staff_assigned"] = out.at[pos, "staff_assigned"] - 1
                what = str(a["value"])
            elif a["kind"] == VOLUNTEERS_NEEDED:
                try:
                    n = max(0, int(float(str(a["value"]))))
                except (TypeError, ValueError):
                    continue
                notes = out.at[pos, "notes"]
                out.at[pos, "notes"] = with_volunteers_needed("" if blank(notes) else str(notes), n)
                what = str(n)
            else:
                col = KIND_COLUMN.get(a["kind"])
                if col is None:
                    continue
                items = list(out.at[pos, col])
                swapped = bool(old) and old in items
                if swapped:
                    items = [x for x in items if x != old]
                if a["value"] not in items:
                    items.append(a["value"])
                out.at[pos, col] = items
                if a["kind"] == "staff":
                    notes = str(out.at[pos, "notes"])
                    if "NOT STAFFED" in notes:
                        out.at[pos, "notes"] = notes.replace("NOT STAFFED", "Staffed in Roundup", 1)
                    if not swapped and pd.notna(out.at[pos, "staff_assigned"]):
                        out.at[pos, "staff_assigned"] = out.at[pos, "staff_assigned"] + 1
                what = f"{a['value']} instead of {old}" if swapped else str(a["value"])
            if a["status"] == "draft":
                out.at[pos, "tags"] = [*out.at[pos, "tags"], f"{DRAFT_TAG}:{a['kind']}:{what}"]
                if DRAFT_TAG not in out.at[pos, "tags"]:
                    out.at[pos, "tags"] = [*out.at[pos, "tags"], DRAFT_TAG]
            else:  # published: Roundup changed this booking (changes_on says what, when and as which role)
                tags = [*out.at[pos, "tags"], f"{CHANGED_TAG}:{'' if blank(a.get('id')) else int(a['id'])}"]
                if was is not None and not any(str(t).startswith(MOVED_FROM_TAG + ":") for t in tags):
                    tags.append(f"{MOVED_FROM_TAG}:{span_text(*was)}")  # where the first move took it from
                out.at[pos, "tags"] = tags
    out = out.sort_values("start", kind="stable").reset_index(drop=True) if moved else out
    return away.mark(_apply_declines(out, plans, staff), staff, off=_off_test(plans))


def _tags_of(ev) -> list:
    """An event's tags (a dict's or a row's: a list, or an array read back from a file); [] for one with none."""
    tags = ev.get("tags") if hasattr(ev, "get") else ev["tags"]
    if tags is None or isinstance(tags, (str, bytes, float, int)):
        return []
    try:
        return list(tags)
    except TypeError:
        return []


def on_it(ev, staff_id: str) -> bool:
    """Is this person on the event: listed on it, or a volunteer who picked up one of its spots in Roundup."""
    staff = ev.get("staff") if isinstance(ev, dict) else ev["staff"]
    sid = str(staff_id)
    return bool(sid) and (sid in list(staff if isinstance(staff, (list, tuple)) else [])
                          or f"{VOL_ADDED_TAG}:{sid}" in _tags_of(ev))


def on_mask(events: pd.DataFrame, staff_id: str) -> pd.Series:
    """on_it for each event of a frame (a True/False column)."""
    if events.empty:
        return pd.Series(False, index=events.index, dtype=bool)
    sid, tag = str(staff_id), f"{VOL_ADDED_TAG}:{staff_id}"
    listed = events["staff"].apply(lambda s: sid in s).astype(bool)
    added = events["tags"].apply(lambda t: tag in t).astype(bool) if "tags" in events.columns else False
    return (listed | added).astype(bool)


def volunteers_added(ev) -> list[str]:
    """The volunteers who picked up a spot on this event in Roundup and are still on it (ids: never shown), each
    once. Someone listed on the booking as well (invited in Outlook since, say) is on it anyway: they aren't
    counted again, and fill none of the spots it still asks for (needs.needs_of)."""
    staff = ev.get("staff") if isinstance(ev, dict) else ev["staff"]
    listed = {str(s) for s in staff} if isinstance(staff, (list, tuple)) else set()
    added = dict.fromkeys(str(t).split(":", 1)[1] for t in _tags_of(ev) if str(t).startswith(VOL_ADDED_TAG + ":"))
    return [sid for sid in added if sid not in listed]


def volunteers_listed(ev) -> set[str]:
    """The volunteers who picked up a spot here in Roundup whom the booking's "Interns/Volunteer:" note line
    names too ("vol-listed", from merge): what the line still asks for already leaves their spot out."""
    return {str(t).split(":", 1)[1] for t in _tags_of(ev) if str(t).startswith(VOL_LISTED_TAG + ":")}


# ---------------------------------------------------------------------------
# Shift answers: "I'll be there" or "I can't make it"
# ---------------------------------------------------------------------------
def _active_answers(plans: Plans) -> pd.DataFrame:
    c = plans.confirmations
    if c is None or c.empty or "state" not in c.columns:
        return pd.DataFrame(columns=["id", "event_id", "staff_id", "state", "note", "by_role", "status", "created_at"])
    return c[c["status"].fillna("active") == "active"]


def answers(plans: Plans) -> dict[tuple[str, str], dict]:
    """(event_id, staff_id) -> the newest answer still standing (a confirmations row)."""
    found = plans.__dict__.get("_answers")
    if found is None:
        found = {}
        act = _active_answers(plans)
        for r in (act.sort_values("id").to_dict("records") if not act.empty else []):
            found[(str(r["event_id"]), str(r["staff_id"]))] = r
        plans.__dict__["_answers"] = found
    return found


def answer_for(plans: Plans, event_id: str, staff_id: str) -> str:
    """'confirmed', 'declined' or '' (no answer yet)."""
    row = answers(plans).get((str(event_id), str(staff_id)))
    return str(row["state"]) if row else ""


def answers_on(plans: Plans, event_id: str) -> list[dict]:
    """Every answer still standing for one event, oldest first."""
    return sorted((r for (eid, _), r in answers(plans).items() if eid == str(event_id)), key=lambda r: r["id"])


def declines(plans: Plans) -> pd.DataFrame:
    """Every "can't make it" still standing, oldest first."""
    act = _active_answers(plans)
    return act[act["state"] == "declined"].sort_values("id") if not act.empty else act


def declined_by(ev) -> list[str]:
    """Staff ids of the people who said they can't make this event (volunteers too)."""
    tags = ev.get("tags") if isinstance(ev, dict) else ev["tags"]
    return [t.split(":", 1)[1] for t in (tags or [])
            if t.startswith((DECLINED_TAG + ":", DECLINED_VOL_TAG + ":", VOL_LEFT_TAG + ":"))]


def decliners(plans: Plans | None, event_id: str) -> set[str]:
    """Everyone whose answer still standing for this event is "can't make it" (whether or not they're on it)."""
    if plans is None:
        return set()
    return {sid for (eid, sid), r in answers(plans).items() if eid == str(event_id) and r["state"] == "declined"}


def _apply_declines(out: pd.DataFrame, plans: Plans, staff: pd.DataFrame | None) -> pd.DataFrame:
    """Take each person who can't make it off the event. If nobody else is left to teach or work it (a
    volunteer doesn't count), the event is "uncovered": it shows as needing someone everywhere."""
    found = declines(plans)
    if found.empty or out.empty:
        return out
    vols = set(staff.loc[staff["role"] == "volunteer", "staff_id"]) if staff is not None and not staff.empty else set()
    index = {eid: i for i, eid in enumerate(out["event_id"])}
    out = out.copy()
    for col in ("staff", "tags"):
        out[col] = out[col].apply(list)
    for r in found.to_dict("records"):
        i = index.get(str(r["event_id"]))
        sid = str(r["staff_id"])
        if i is None:
            continue
        pos = out.index[i]
        if sid not in out.at[pos, "staff"]:
            added = f"{VOL_ADDED_TAG}:{sid}"
            if added in out.at[pos, "tags"]:
                # A volunteer who picked the spot up in Roundup: the spot is open again.
                out.at[pos, "tags"] = [t for t in out.at[pos, "tags"] if t != added] + [f"{VOL_LEFT_TAG}:{sid}"]
            continue  # not on it (any more): nothing to take off
        out.at[pos, "staff"] = [s for s in out.at[pos, "staff"] if s != sid]
        volunteer = sid in vols
        # Off it altogether: a spot they had also picked up in Roundup ("vol-added") mustn't keep them on it.
        tags = [t for t in out.at[pos, "tags"] if t != f"{VOL_ADDED_TAG}:{sid}"]
        tags.append(f"{DECLINED_VOL_TAG if volunteer else DECLINED_TAG}:{sid}")
        if not volunteer:
            if pd.notna(out.at[pos, "staff_assigned"]):
                out.at[pos, "staff_assigned"] = max(0, out.at[pos, "staff_assigned"] - 1)
            left = [s for s in out.at[pos, "staff"] if s not in vols]
            if not left and out.at[pos, "event_type"] in CONFIRM_TYPES and UNCOVERED_TAG not in tags:
                tags.append(UNCOVERED_TAG)
        out.at[pos, "tags"] = tags
    return out


def is_draft(ev) -> bool:
    return DRAFT_TAG in _tags_of(ev)


def drafts_on(ev) -> list[tuple[str, str]]:
    """[(kind, value)] for each draft assignment on an event; a swap reads "new instead of old", a move
    "start/end"."""
    tags = ev.get("tags") if isinstance(ev, dict) else ev["tags"]
    out = []
    for t in tags:
        if t.startswith(DRAFT_TAG + ":"):
            _, kind, value = t.split(":", 2)
            out.append((kind, value))
    return out


def draft_ids(events: pd.DataFrame) -> set[str]:
    if events.empty:
        return set()
    return set(events.loc[events["tags"].apply(lambda t: DRAFT_TAG in t), "event_id"])


# ---------------------------------------------------------------------------
# What published plans changed: "✎ Changed in Roundup" on the Calendar, Home, My schedule and the boards
# ---------------------------------------------------------------------------
def changed_ids(ev) -> list[int]:
    """The published assignments that changed this booking (its "changed:<id>" tags), in the order laid on."""
    out = []
    for t in _tags_of(ev):
        head, sep, tail = str(t).partition(":")
        if sep and head == CHANGED_TAG and tail.isdigit():
            out.append(int(tail))
    return out


def is_changed(ev) -> bool:
    """Did a published Roundup plan change this booking (whenever it was)? changes_on says when."""
    return any(str(t).startswith(CHANGED_TAG + ":") for t in _tags_of(ev))


def moved_from(ev) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """The time a published move took this booking from (its source's), or None."""
    for t in _tags_of(ev):
        if str(t).startswith(MOVED_FROM_TAG + ":"):
            return span_of(str(t).split(":", 1)[1])
    return None


def _assignment_index(plans: Plans) -> dict[int, dict]:
    """assignment id -> its row, worked out once per Plans (kept in its __dict__, as answers are)."""
    found = plans.__dict__.get("_assignment_index")
    if found is None:
        a = plans.assignments
        found = ({int(r["id"]): r for r in a.to_dict("records") if not blank(r.get("id"))}
                 if a is not None and not a.empty and "id" in a.columns else {})
        plans.__dict__["_assignment_index"] = found
    return found


def applied(ev, plans: Plans | None) -> list[dict]:
    """The published assignments that changed this booking (changed_ids), as rows, in the order laid on."""
    if plans is None:
        return []
    index = _assignment_index(plans)
    return [index[i] for i in dict.fromkeys(changed_ids(ev)) if i in index]


def draft_moves(ev) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """The new times draft moves give this booking ("draft:move:<start/end>" tags), in the order laid on."""
    found = [span_of(str(t).split(":", 2)[2]) for t in _tags_of(ev) if str(t).startswith(f"{DRAFT_TAG}:{MOVE}:")]
    return [s for s in found if s is not None]


def _stamp(text) -> pd.Timestamp | None:
    """A stored time (ISO, on Utah's clock, as store._now writes it) as a plain Timestamp; None when blank."""
    if blank(text):
        return None
    try:
        t = pd.Timestamp(str(text))
    except (TypeError, ValueError):
        return None
    return t.tz_localize(None) if t.tzinfo is not None else t


def when_words(at: pd.Timestamp | None, now=None) -> str:
    """When a change took effect: "10:45 AM" on the day of `now`, else "Mon Dec 21, 4:10 PM"; "" when not known."""
    if at is None:
        return ""
    from .rules import fmt_time
    if now is not None and at.date() == pd.Timestamp(now).date():
        return fmt_time(at)
    return f"{at:%a %b} {at.day}, {fmt_time(at)}"


def change_words(a: dict, names: dict | None = None, volunteers=(), moved: tuple | None = None) -> str:
    """One published assignment in words: "Emery P. in place of Wren G.", "Van 03 added", "Moved from 12:00 PM"
    (the old day too when it was another: "Moved from Mon Dec 21, 12:00 PM"), "A volunteer picked up a spot". A
    person is their first name and initial; a volunteer is never named. `moved`: the booking's time now (start,
    end), for a move."""
    names = names or {}
    kind, value = str(a.get("kind") or ""), str(a.get("value") or "")
    old = "" if blank(a.get("replaces")) else str(a["replaces"])
    if kind == MOVE:
        was = span_of(old)
        if was is None:
            return "Moved in Roundup"
        from .rules import fmt_time
        same_day = moved is not None and pd.Timestamp(moved[0]).date() == was[0].date()
        return f"Moved from {fmt_time(was[0]) if same_day else f'{was[0]:%a %b} {was[0].day}, {fmt_time(was[0])}'}"
    if kind == VOLUNTEER or value in volunteers:
        return "A volunteer picked up a spot"
    if kind == VOLUNTEERS_NEEDED:
        return f"{value} volunteer{'' if value == '1' else 's'} needed now" + (f" (was {old})" if old else "")

    def name(x: str) -> str:
        if x in volunteers:
            return "a volunteer"
        full = names.get(x, x)
        return people.short_name(full) if "staff" in (kind, taken_off(kind)) else str(full)
    if taken_off(kind):
        gone = name(value)
        return f"{gone[:1].upper()}{gone[1:]} taken off"
    new = name(value)
    new = new[:1].upper() + new[1:]
    return f"{new} in place of {name(old)}" if old else f"{new} added"


def changes_on(ev, plans: Plans, names: dict | None = None, now=None, days: float | None = None,
               published: dict | None = None, volunteers=()) -> list[tuple[str, str, str]]:
    """What published Roundup plans changed on this booking, newest first: [(what, when, role)] in words
    ("Emery P. in place of Wren G.", "10:45 AM", "Program manager"). When a change took effect is when it was
    published (`published`: assignment id -> (time, role), from the audit log's "published" lines), else when it
    was saved. With `now`, only the changes of the last `days` (C.CHANGED_MARK_DAYS) and none dated after `now`:
    the mark goes after that. A volunteer is never named (`volunteers`: their ids)."""
    ids = changed_ids(ev)
    if not ids or plans is None:
        return []
    index, published = _assignment_index(plans), published or {}
    days = C.CHANGED_MARK_DAYS if days is None else days
    now = pd.Timestamp(now) if now is not None else None
    found = []
    for aid in dict.fromkeys(ids):
        a = index.get(aid)
        if a is None:
            continue
        at, role = published.get(aid, (None, ""))
        at = _stamp(at)
        if at is None or (now is not None and at > now):
            at, role = _stamp(a.get("created_at")), ""
        role = role or str(a.get("created_by_role") or "")
        if now is not None and (at is None or at > now or now - at > pd.Timedelta(days=days)):
            continue
        moved = (ev.get("start"), ev.get("end")) if isinstance(ev, dict) else (ev["start"], ev["end"])
        found.append((at, change_words(a, names, set(volunteers), moved), when_words(at, now), role))
    found.sort(key=lambda x: x[0] or pd.Timestamp.min, reverse=True)
    return [(what, when, role) for _, what, when, role in found]


def draft_violations(violations: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """Conflicts that involve a draft (they show before anything is published)."""
    ids = draft_ids(events)
    if violations.empty or not ids:
        return violations.iloc[0:0]
    return violations[violations["event_ids"].apply(lambda e: bool(ids & set(e)))]


def caused_by(violations: pd.DataFrame, event_id: str, kind: str = "", value: str = "",
              names: dict | None = None) -> pd.DataFrame:
    """The conflicts one draft brings: on its event and about what it adds (the person, horse, room or
    vehicle), so a conflict the event had anyway isn't pinned on the draft. A duty is new in itself, and a
    move puts the whole booking at a new time: everything on it counts (kind "duty" or "move"), so a move
    that double-books someone never counts as a draft with no conflicts."""
    if violations.empty:
        return violations
    on = violations[violations["event_ids"].apply(lambda e: event_id in e)]
    if kind in ("duty", MOVE) or on.empty:
        return on
    about = {value, (names or {}).get(value, value)}
    return on[on["subject"].isin(about)]


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------
def _approved(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["status"] == "approved"] if not df.empty else df


def has_pattern(plans: Plans, staff_id: str) -> bool:
    p = _approved(plans.availability_patterns)
    return not p.empty and bool((p["staff_id"] == staff_id).any())


def levels(plans: Plans) -> dict[str, str]:
    """staff_id -> instructor level, the latest one set (Assignments, "Instructor levels")."""
    lv = plans.staff_levels
    if lv is None or lv.empty:
        return {}
    lv = lv.sort_values("id") if "id" in lv.columns else lv
    return dict(zip(lv["staff_id"], lv["level"]))


def _blank(x) -> bool:
    return x is None or (isinstance(x, float) and pd.isna(x)) or not str(x).strip()


def _bounded_subs(plans: Plans, staff_id: str | None = None) -> pd.DataFrame:
    """Approved weeks sent for a set period (an availability request's dates): they override the
    person's regular hours on those dates only."""
    r = plans.availability_responses
    if r is None or r.empty:
        return pd.DataFrame(columns=["id", "submission_id", "staff_id", "effective_from", "effective_to"])
    r = r[(r["status"] == "approved") & (r["kind"] == "week") & ~r["effective_to"].apply(_blank)]
    return r[r["staff_id"] == staff_id] if staff_id is not None else r


def period_submission(plans: Plans, staff_id: str, day: date) -> str | None:
    """The submission whose period covers `day` (the latest sent), or None."""
    hits = [(rid, sub) for a, b, rid, sub in _index(plans).bounded.get(staff_id, ()) if a <= day <= b]
    return max(hits)[1] if hits else None


def _sub_col(df: pd.DataFrame) -> pd.Series:
    return df["submission_id"].fillna("").astype(str) if "submission_id" in df.columns else pd.Series("", index=df.index)


def _regular(plans: Plans, pats: pd.DataFrame) -> pd.DataFrame:
    """Weekly hours that aren't part of a week sent for a set period."""
    bounded = set(_bounded_subs(plans)["submission_id"].astype(str))
    return pats[~_sub_col(pats).isin(bounded)] if bounded and not pats.empty else pats


class _AvailIndex:
    """Approved availability as plain dictionaries, built once per Plans: the rules ask hours_on()
    hundreds of times per check, and filtering the frames each time took seconds."""

    def __init__(self, plans: Plans):
        r = plans.availability_responses
        self.bounded: dict[str, list[tuple[date, date, int, str]]] = {}
        if r is not None and not r.empty:
            r = r[(r["status"] == "approved") & (r["kind"] == "week") & ~r["effective_to"].apply(_blank)]
            for row in r.to_dict("records"):
                self.bounded.setdefault(row["staff_id"], []).append(
                    (_d(row["effective_from"]), _d(row["effective_to"]), int(row["id"]), str(row["submission_id"])))
        subs = {sub for rows in self.bounded.values() for *_, sub in rows}
        pats = _approved(plans.availability_patterns)
        self.sub_spans: dict[tuple[str, int], list[tuple[time | None, time | None]]] = {}
        self.regular: dict[str, list[tuple[int, date, date | None, time | None, time | None]]] = {}
        if not pats.empty:
            sub_col = _sub_col(pats)
            for row, sub in zip(pats.to_dict("records"), sub_col):
                span = (_t(row["start_time"]), _t(row["end_time"]))
                if sub in subs:
                    self.sub_spans.setdefault((sub, int(row["weekday"])), []).append(span)
                else:
                    to = None if _blank(row.get("effective_to")) else _d(row["effective_to"])
                    self.regular.setdefault(row["staff_id"], []).append(
                        (int(row["weekday"]), _d(row["effective_from"]), to, *span))
        exc = _approved(plans.availability_exceptions)
        self.exceptions: dict[tuple[str, str], list[tuple[str, time | None, time | None]]] = {}
        if not exc.empty:
            for row in exc.to_dict("records"):
                key = (row["staff_id"], str(row["day"])[:10])
                self.exceptions.setdefault(key, []).append(
                    (row["kind"], _t(row.get("start_time")), _t(row.get("end_time"))))


def _index(plans: Plans) -> _AvailIndex:
    found = plans.__dict__.get("_avail_index")
    if found is None:
        found = _AvailIndex(plans)
        plans.__dict__["_avail_index"] = found
    return found


def hours_on(plans: Plans, staff_id: str, day: date) -> list[tuple[time, time]] | None:
    """When the person works on `day`: [] = not working (a day off, or time off), None = nothing on file.

    A week sent for a set period (an availability request) decides the days it covers; otherwise their
    regular weekly hours do."""
    ix = _index(plans)
    sub = period_submission(plans, staff_id, day)
    if sub is not None:
        spans = list(ix.sub_spans.get((sub, day.weekday()), ()))
    else:
        rows = ix.regular.get(staff_id)
        if not rows:
            return None
        spans = [(a, b) for wd, first, last, a, b in rows
                 if wd == day.weekday() and first <= day and (last is None or day <= last)]
    for kind, start, end in ix.exceptions.get((staff_id, day.isoformat()), ()):
        if kind == "off":
            if start is None:
                return []
            spans = _cut(spans, start, end)
        elif kind == "extra":
            spans.append((start or time(8, 0), end or time(17, 0)))
    return sorted(spans, key=lambda ab: (ab[0] or time(0), ab[1] or time(0)))


def _cut(spans, start: time, end: time):
    out = []
    for a, b in spans:
        if end <= a or start >= b:
            out.append((a, b))
            continue
        if a < start:
            out.append((a, start))
        if end < b:
            out.append((end, b))
    return out


def time_off(plans: Plans, staff_id: str, day: date, start=None, end=None) -> bool:
    """Approved time off on `day`. Given a booking's `start` and `end`, a part day counts only where it overlaps
    them (a whole day off always does); without them, any time off that day counts."""
    for kind, a, b in _index(plans).exceptions.get((staff_id, day.isoformat()), ()):
        if kind != "off":
            continue
        if start is None or end is None or (a is None and b is None):
            return True
        first = pd.Timestamp.combine(day, a or time(0))
        last = pd.Timestamp.combine(day, b) if b is not None else pd.Timestamp(day) + pd.Timedelta(days=1)
        if first < pd.Timestamp(end) and pd.Timestamp(start) < last:
            return True
    return False


def off_on(plans: Plans, day: date) -> set[str]:
    """Who has time off approved in Roundup on `day`, for the whole day or part of it (staff ids)."""
    iso = day.isoformat()
    return {sid for (sid, d), spans in _index(plans).exceptions.items()
            if d == iso and any(kind == "off" for kind, _, _ in spans)}


def off_during(plans: Plans, staff_id: str, start, end) -> bool:
    """Is the person on approved time off at any moment from `start` to `end` (a booking, over one day or
    several)? A whole day off counts on its day; a part day only where it overlaps (away.mark asks this)."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    first = start.date()
    last = (end - pd.Timedelta(microseconds=1)).date() if end > start else first
    found = _index(plans).exceptions
    for i in range(min((last - first).days, 31) + 1):
        day = first + timedelta(days=i)
        if (staff_id, day.isoformat()) in found and time_off(plans, staff_id, day, start, end):
            return True
    return False


def _off_test(plans: Plans):
    """off_during with these plans, for away.mark; None when nobody has time off approved."""
    exc = _approved(plans.availability_exceptions) if plans.availability_exceptions is not None else None
    if exc is None or exc.empty or not (exc["kind"] == "off").any():
        return None
    return lambda staff_id, start, end: off_during(plans, staff_id, start, end)


def available(plans: Plans, staff_id: str, start: pd.Timestamp, end: pd.Timestamp) -> bool | None:
    """True / False against the person's availability; None when they have none on file."""
    spans = hours_on(plans, staff_id, start.date())
    if spans is None:
        return None
    return any(a <= start.time() and end.time() <= b for a, b in spans if a and b)


def pattern_text(plans: Plans, staff_id: str, on: date | None = None) -> dict[int, str]:
    """{weekday: "8:00 AM–4:00 PM"} for the person's approved weekly hours in effect on `on` (default
    today; if they only start later, the first ones that will be)."""
    from .data import mountain_today
    from .rules import fmt_range
    on = on or mountain_today()  # Utah's today, never the server's own date
    pats = _approved(plans.availability_patterns)
    if pats.empty:
        return {}
    sub = period_submission(plans, staff_id, on)
    if sub is not None:
        rows = pats[_sub_col(pats) == sub]
        out: dict[int, str] = {}
        for p in rows.sort_values("start_time").to_dict("records"):
            text = fmt_range(datetime.combine(on, _t(p["start_time"])), datetime.combine(on, _t(p["end_time"])))
            wd = int(p["weekday"])
            out[wd] = f"{out[wd]}, {text}" if wd in out else text
        return out
    pats = _regular(plans, pats)
    mine = pats[pats["staff_id"] == staff_id] if not pats.empty else pats
    if mine.empty:
        return {}
    ended = mine["effective_to"].apply(lambda x: bool(x) and not pd.isna(x) and _d(x) < on).astype(bool)
    mine = mine[~ended]
    if mine.empty:
        return {}
    started = mine[mine["effective_from"].apply(_d) <= on]
    if started.empty and not mine.empty:
        first = min(mine["effective_from"].apply(_d))
        started = mine[mine["effective_from"].apply(_d) == first]
    out: dict[int, str] = {}
    for p in started.sort_values("start_time").to_dict("records"):
        text = fmt_range(datetime.combine(on, _t(p["start_time"])), datetime.combine(on, _t(p["end_time"])))
        wd = int(p["weekday"])
        out[wd] = f"{out[wd]}, {text}" if wd in out else text
    return out


# ---------------------------------------------------------------------------
# Horses
# ---------------------------------------------------------------------------
def horse_out(plans: Plans, horse: str, day: date) -> str:
    """Why a horse can't work on `day` ("" when it can): retired, or an unavailable block."""
    roster = plans.horses
    if not roster.empty:
        r = roster[roster["name"] == horse]
        if not r.empty and r.iloc[0]["status"] == "retired":
            return "Retired"
    blocks = plans.horse_unavailable
    if blocks.empty:
        return ""
    for b in blocks[blocks["horse"] == horse].to_dict("records"):
        if _d(b["first_day"]) <= day <= _d(b["last_day"]):
            return b["reason"]
    return ""


def default_horse_limits() -> tuple[int, int]:
    """Lessons a horse may work in a day and a week (horse_work_limit; Conflicts > Rules can change them)."""
    return (int(catalog.setting("horse_work_limit", "daily", C.HORSE_DAILY_LIMIT)),
            int(catalog.setting("horse_work_limit", "weekly", C.HORSE_WEEKLY_LIMIT)))


def horse_limits(plans: Plans, horse: str) -> tuple[int | None, int | None]:
    """A horse's own limits from the roster, else the rule's."""
    roster = plans.horses
    daily, weekly = default_horse_limits()
    if not roster.empty:
        r = roster[roster["name"] == horse]
        if not r.empty:
            row = r.iloc[0]
            daily = int(row["daily_limit"]) if pd.notna(row["daily_limit"]) else daily
            weekly = int(row["weekly_limit"]) if pd.notna(row["weekly_limit"]) else weekly
    return daily, weekly


def resources_with(resources: pd.DataFrame, merged: pd.DataFrame, plans: Plans) -> pd.DataFrame:
    """The snapshot's resources plus rooms and vehicles that only Roundup assignments name, and horses
    added to the roster in Roundup (so the horse checks know them)."""
    from .data import build_resources
    from .schema import normalize_resources
    extra = build_resources(merged) if not merged.empty else resources.iloc[0:0]
    out = pd.concat([resources, extra[~extra["resource_id"].isin(resources["resource_id"])]], ignore_index=True)
    if not plans.horses.empty:
        known = set(out.loc[out["resource_type"] == "horse", "name"])
        new = [{"resource_id": h, "name": h, "resource_type": "horse", "location": "", "source": SOURCE}
               for h in plans.horses["name"] if h not in known]
        if new:
            out = pd.concat([out, pd.DataFrame(new)], ignore_index=True)
    return normalize_resources(out)


def roster(plans: Plans, resources: pd.DataFrame) -> pd.DataFrame:
    """Every horse: the ones on the session sheet plus any added in Roundup, with status and limits."""
    names = set(resources.loc[resources["resource_type"] == "horse", "name"]) if not resources.empty else set()
    if not plans.horses.empty:
        names |= set(plans.horses["name"])
    rows = []
    for name in sorted(names):
        daily, weekly = horse_limits(plans, name)
        rec = plans.horses[plans.horses["name"] == name] if not plans.horses.empty else pd.DataFrame()
        rows.append({"name": name, "status": rec.iloc[0]["status"] if not rec.empty else "active",
                     "daily_limit": daily, "weekly_limit": weekly,
                     "id": int(rec.iloc[0]["id"]) if not rec.empty else None})
    return pd.DataFrame(rows, columns=["name", "status", "daily_limit", "weekly_limit", "id"])


# ---------------------------------------------------------------------------
# What a new assignment or duty would cause (shown before it is added)
# ---------------------------------------------------------------------------
def _weeks_of(events: pd.DataFrame, day: date, last_day: date | None = None) -> tuple[pd.DataFrame, date, date]:
    from . import rules
    first = rules.week_start(day)
    last = date.fromordinal(rules.week_start(max(day, last_day or day)).toordinal() + 6)
    return events[(events["start"].dt.date <= last) & (events["end"].dt.date >= first)], first, last


class Trial:
    """The rules over the week of `day` (through the week of `last_day`), before and after some draft rows
    go in: what a choice would break, and whether it clears a hit. `before` is worked out once, so several
    choices are quick to compare."""

    def __init__(self, events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, plans: Plans,
                 day: date, last_day: date | None = None):
        from . import rules
        self.staff, self.resources, self.plans = staff, resources, plans
        self.week, first, last = _weeks_of(events, day, last_day)
        self.window = (first.isoformat(), last.isoformat())  # so the weekly hour and days-off rules judge it
        self.before = rules.run_all_checks(self.week, staff, resources, self.window, plans)

    def after(self, rows: list[dict] | None = None, duty: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
        """(the new hits, every hit) with `rows` (assignments) or `duty` in as drafts."""
        from . import rules
        if duty is not None:
            extra = Plans(duties=pd.DataFrame([{"id": -1, "status": DRAFT_TAG, "location": "", "department": "",
                                                "staff_id": "", **duty}]))
        else:
            extra = Plans(assignments=pd.DataFrame([{"id": -1 - i, "status": DRAFT_TAG, "replaces": "", **r}
                                                    for i, r in enumerate(rows or [])]))
        # The time off already approved, so merge marks the week's lessons as they were (away.mark).
        if self.plans is not None:
            extra.availability_exceptions = self.plans.availability_exceptions
        events = merge(self.week, extra, self.staff)
        found = rules.run_all_checks(events, self.staff, resources_with(self.resources, events, self.plans),
                                     self.window, self.plans)
        new = found[~found["key"].isin(set(self.before["key"]))] if not found.empty else found
        return new.reset_index(drop=True), found


def preview(events: pd.DataFrame, staff: pd.DataFrame, resources: pd.DataFrame, plans: Plans, *,
            assignment: dict | None = None, duty: dict | None = None) -> pd.DataFrame:
    """The conflicts and checks that adding `assignment` ({event_id, kind, value}, with `replaces` for a
    swap) or `duty` (a duties row) to the schedule would add. `events` is the schedule with the current
    plans already in it. The rules run over that week only, so it is quick enough to show while someone
    is choosing."""
    from . import rules
    if assignment is not None:
        hit = events[events["event_id"] == assignment["event_id"]]
        if hit.empty:
            return rules.violations_frame([])
        day = hit.iloc[0]["start"].date()
    elif duty is not None:
        day = _d(duty["day"])
    else:
        return rules.violations_frame([])
    trial = Trial(events, staff, resources, plans, day)
    new, _ = trial.after([assignment] if assignment is not None else None, duty)
    return new
