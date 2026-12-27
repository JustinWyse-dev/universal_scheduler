"""Open shifts offered to people (pure; no Streamlit, nothing written).

A program manager offers an open shift (a lesson or program with no instructor, a duty with nobody on it,
or a volunteer spot still open; the volunteer team can offer volunteer spots too) to the people who could
take it: everyone qualified and free then, or people they pick. Each person asked sees it near the top of
Home's To do with one "Pick it up" button and a confirm step. The first to confirm gets it: they're put
on it with a published assignment, as the Assign page would, so Calendar, Open needs, the TV board and the
manager's Home all show it filled, and everyone else asked sees it as taken.

Who qualifies is the "Who could cover" check (needs.who_is_free: the right program, free then, within the
hours and days-off rules, not on time off). Volunteers are never listed by name to others where the rules
say so (ui.Context.volunteer_names_ok); a volunteer spot can always be offered to every volunteer free then.

Writes go through store.Store: offer_shift, take_offer, pass_offer, withdraw_offer. Picking a shift up
re-checks first that the person is still free then (`clash`) and that it still needs someone; if not,
they're told why. When a need is filled another way, its offers close ("filled", store.close_filled_offers;
views/offer.close_filled finds them).
"""
from __future__ import annotations

import pandas as pd

from . import config as C
from . import needs as needs_mod
from . import planning, rules, skicover
from .store import (OFFER_FILLED, OFFER_GONE, OFFER_KINDS, OFFER_OPEN, OFFER_PASSED, OFFER_TAKEN,
                    OFFER_WITHDRAWN)

# What the person asked reads: "needs an instructor".
NEED_WORDS = {"instructor": "needs an instructor", "staff": "needs someone on it", "volunteers": "needs a volunteer"}
COLUMNS = ["id", "batch", "event_id", "kind", "spots", "staff_id", "status", "offered_by_role", "created_at"]


def is_draft(ev) -> bool:
    """A duty planned in Roundup and not published yet: only planners see it, so it can't be offered."""
    return ev.get("status") == "draft"


def offerable(ev) -> list[tuple[str, int]]:
    """[(kind, how many)] of an event's open needs that can be offered (no horses), staffing first. None for
    a draft: the people asked only see what's published."""
    if is_draft(ev):
        return []
    found = {kind: n for kind, n, _ in needs_mod.needs_of(ev) if kind in OFFER_KINDS}
    return [(k, found[k]) for k in OFFER_KINDS if found.get(k)]


def still_needed(ev, kind: str) -> int:
    """How many more of `kind` the event needs right now (0: filled)."""
    return dict(offerable(ev)).get(kind, 0)


def code_of(ev) -> str:
    """The program code used to find who can teach it ('' = anyone on staff)."""
    return str(ev.get("program_code") or "").split("/")[0]


def decliners(ev, plans: planning.Plans | None = None) -> set[str]:
    """Who said they can't make this shift: they're never offered it again, and never listed in "Who could
    cover" for it (taken off it, they'd otherwise look free then)."""
    return set(planning.declined_by(ev)) | planning.decliners(plans, str(ev["event_id"]))


def declined_all(events, plans: planning.Plans | None = None) -> set[str]:
    """Who said they can't make every one of these bookings (all booked at one time): Open needs' Who's free
    leaves them out for that time, as Who could cover leaves out a booking's own. Someone who said no to only
    some of them could still take another, so they stay."""
    found = [decliners(ev, plans) for ev in events]
    return set.intersection(*found) if found else set()


def free_volunteers(events: pd.DataFrame, staff: pd.DataFrame, start, end, plans: planning.Plans | None = None,
                    skip=()) -> list[str]:
    """Volunteers with nothing else on then and no time off that day, by name (`skip`: never these)."""
    if staff is None or staff.empty:
        return []
    vols = staff[staff["role"] == "volunteer"].sort_values("name")
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    act = rules.active(events) if events is not None and not events.empty else pd.DataFrame(columns=["staff"])
    busy: set[str] = set(skip)
    if not act.empty:
        over = act[(act["start"] < end) & (act["end"] > start) & (act["event_type"] != "banner")]
        busy |= {s for ids in over["staff"] for s in ids}
        busy |= {s for ev in over.to_dict("records") for s in planning.volunteers_added(ev)}
    out = []
    for sid in vols["staff_id"]:
        if sid in busy or (plans is not None and planning.time_off(plans, sid, start.date())):
            continue
        out.append(sid)
    return out


def who_could_take(events: pd.DataFrame, staff: pd.DataFrame, ev, kind: str,
                   plans: planning.Plans | None = None, ski=None) -> pd.DataFrame:
    """The people this shift can be offered to: the "Who could cover" list for staffing (qualified, free,
    within the staff rules), or the volunteers free then. Never someone who said they can't make it.
    Columns staff_id and name, best first. A lesson on the ski sheet, given `ski` (skicover.Inputs): its Who
    could cover lists in their order (skicover.cover_lists: checked off for it, never a volunteer)."""
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    no = decliners(ev, plans)
    if kind == "volunteers":
        ids = free_volunteers(events, staff, start, end, plans, skip=no)
        names = dict(zip(staff["staff_id"], staff["name"]))
        return pd.DataFrame({"staff_id": ids, "name": [names.get(i, i) for i in ids]}, columns=["staff_id", "name"])
    if ski is not None and skicover.is_sheet_lesson(ev, ski):
        on = set(ev.get("staff") or []) | no
        found = [p for p in skicover.people(skicover.cover_lists(skicover.spec_of(ev, ski), events, staff, plans, ski))
                 if p["staff_id"] not in on]
        return pd.DataFrame({"staff_id": [p["staff_id"] for p in found], "name": [p["name"] for p in found]},
                            columns=["staff_id", "name"])
    free = needs_mod.who_is_free(events, staff, start, end, code_of(ev), plans)
    free = free[~free["staff_id"].isin(no)] if not free.empty else free
    return free[["staff_id", "name"]].reset_index(drop=True) if not free.empty else pd.DataFrame(
        columns=["staff_id", "name"])


def _mins(v) -> pd.Timedelta:
    return pd.Timedelta(minutes=int(v) if v is not None and pd.notna(v) else 0)


def _on(ids, staff_id: str) -> bool:
    try:
        return staff_id in list(ids)
    except TypeError:
        return False


def clash(events: pd.DataFrame, plans: planning.Plans | None, staff_id: str, ev) -> str:
    """Why `staff_id` can't take this shift any more, in plain words ('' = still free): time off that day,
    or something else of theirs at the same time (a lesson, a meeting, a shift picked up since it was
    offered). Being on a work shift that covers the time is fine, as in "Who could cover"."""
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    day = pd.Timestamp(start.date())
    if plans is not None and planning.time_off(plans, staff_id, day.date()) \
            and not planning.available(plans, staff_id, start, end):
        return "you have time off that day"
    if events is None or events.empty:
        return ""
    act = rules.active(events)
    mine = act[planning.on_mask(act, staff_id) & (act["event_id"].astype(str) != str(ev["event_id"]))]
    if mine.empty:
        return ""
    off = mine[(mine["event_type"] == "time off") & (mine["start"] < day + pd.Timedelta(days=1)) & (mine["end"] > day)]
    if not off.empty:
        return "you have time off that day"
    pad_s, pad_e = start - _mins(ev.get("buffer_before_min")), end + _mins(ev.get("buffer_after_min"))
    for o in mine.sort_values("start").to_dict("records"):
        if bool(o.get("all_day")) or o["event_type"] in (*C.SHIFT_EVENT_TYPES, "banner"):
            continue
        o_s, o_e = o["start"] - _mins(o.get("buffer_before_min")), o["end"] + _mins(o.get("buffer_after_min"))
        if (pad_s < o["end"] and o["start"] < pad_e) or (start < o_e and o_s < end):
            return f"you're on {o['title']} then ({rules.fmt_range(o['start'], o['end'])})"
    return ""


def rows(plans: planning.Plans) -> pd.DataFrame:
    df = plans.shift_offers
    if df is None or df.empty or "batch" not in df.columns:
        return pd.DataFrame(columns=COLUMNS)
    return df


def for_person(plans: planning.Plans, staff_id: str) -> pd.DataFrame:
    """Offers made to this person that are still open, were taken by someone else, or closed because the
    need was filled another way. Open ones come first, newest first, then the rest newest first: a shift
    offered again shows its new offer, never an older one that has closed (To do keeps the first per shift)."""
    df = rows(plans)
    df = df[(df["staff_id"] == staff_id) & df["status"].isin([OFFER_OPEN, OFFER_GONE, OFFER_FILLED])]
    return df.assign(_closed=df["status"] != OFFER_OPEN).sort_values(
        ["_closed", "id"], ascending=[True, False]).drop(columns="_closed")


def open_event_ids(plans: planning.Plans) -> set[str]:
    """The events with an offer still open (someone asked, nobody has answered yet): the TV board marks
    them "Offered on Home". Event ids only, never who was asked."""
    df = rows(plans)
    return set(df.loc[df["status"] == OFFER_OPEN, "event_id"].astype(str)) if not df.empty else set()


def asked(plans: planning.Plans, event_id: str, kind: str) -> list[str]:
    """Who has an open offer for this shift (asked, no answer yet)."""
    df = rows(plans)
    hit = df[(df["event_id"] == str(event_id)) & (df["kind"] == kind) & (df["status"] == OFFER_OPEN)]
    return list(hit["staff_id"])


def batches(plans: planning.Plans) -> list[dict]:
    """One entry per offer: the shift, who was asked, who took it, who said no thanks, and where it stands
    ("taken", "open", "filled" another way, "withdrawn", "nobody", "part"), newest first."""
    df = rows(plans)
    if df.empty:
        return []
    out = []
    for batch, grp in df.sort_values("id").groupby("batch", sort=False):
        first = grp.iloc[0]
        by = {s: list(grp.loc[grp["status"] == s, "staff_id"]) for s in
              (OFFER_OPEN, OFFER_TAKEN, OFFER_PASSED, OFFER_GONE, OFFER_WITHDRAWN, OFFER_FILLED)}
        spots = int(grp["spots"].max() or 1)
        if len(by[OFFER_TAKEN]) >= spots:
            state = "taken"
        elif by[OFFER_OPEN]:
            state = "open"
        elif by[OFFER_FILLED]:
            state = "filled"
        elif by[OFFER_WITHDRAWN] and not by[OFFER_TAKEN]:
            state = "withdrawn"
        else:
            state = "nobody" if not by[OFFER_TAKEN] else "part"
        out.append({"batch": batch, "event_id": str(first["event_id"]), "kind": first["kind"], "spots": spots,
                    "asked": list(grp["staff_id"]), "open": by[OFFER_OPEN], "taken": by[OFFER_TAKEN],
                    "passed": by[OFFER_PASSED], "state": state, "offered_by_role": first["offered_by_role"],
                    "created_at": str(first["created_at"]), "first_id": int(grp["id"].min())})
    return sorted(out, key=lambda b: b["first_id"], reverse=True)


def status_words(b: dict, name_of) -> str:
    """'Taken by Pat E.', 'Offered to 3 people · waiting · 1 said no thanks', 'Filled another way',
    'Nobody took it: 2 said no thanks'. `name_of(staff_id)` names staff; volunteers are only ever counted
    ('Offered to 6 volunteers', 'Taken by 2 volunteers'), as the volunteer team's own lines say it."""
    asked_n = len(b["asked"])
    n = len(b["taken"])
    took = ([("a volunteer" if n == 1 else f"{n} volunteers")] if n else []) if b["kind"] == "volunteers" \
        else [name_of(s) for s in b["taken"]]
    no = len(b["passed"])
    said = f"{no} said no thanks" if no else ""
    if b["state"] == "taken":
        return "Taken by " + _join(took)
    if b["state"] == "filled":
        return f"Taken by {_join(took)} · the rest filled another way" if took else "Filled another way"
    if b["state"] == "withdrawn":
        return "Withdrawn"
    if b["state"] == "nobody":
        return "Nobody took it" + (f": {said}" if said else "")
    asked = (("volunteer", "volunteers") if b["kind"] == "volunteers" else ("person", "people"))
    bits = [f"Offered to {asked_n} {asked[0] if asked_n == 1 else asked[1]}"]
    if took:
        left = b["spots"] - n
        bits.append(f"taken by {_join(took)}, {left} more {'place' if left == 1 else 'places'} to fill")
    if b["state"] == "open":
        bits.append("waiting")
    return " · ".join([*bits, said] if said else bits)


def _join(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]
