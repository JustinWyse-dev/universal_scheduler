"""One booking, one row: a Salesforce offering and its Outlook or sheet twin, shown once.

Salesforce knows who signed up; Outlook and the program sheets know who teaches. The same booking is
often in both:

- Recreation sells a session in Salesforce (an offering, with its sign-ups) and staffs it on the
  Adventure Schedule (an Outlook session, with its staff). They are one booking when `rules.same_booking`
  says so: the same program within 30 minutes of the start (overlay.build and reconcile.py use the same
  test). Only a session or a camp can be an offering's twin: day groups and individual lessons are booked
  other ways (reconcile.py). Ski & Snowboard and Equestrian each have one code for the whole department
  (`WHOLE_DEPARTMENT_CODES`: SKI, EAL), so there the titles must name the same program too
  (`rules.same_activity`): a social club isn't the ski lesson beside it.
- Ski & Snowboard lessons: on a day the ski sheet covers, the sheet's lessons are the Salesforce lesson
  offerings seen again (`skisync.duplicate_ids`), so those offerings are hidden too. They are no one
  lesson's twin, though: the two are matched by day and half day and compared as totals, never booking by
  booking, so no Salesforce sign-ups or status move onto a lesson (the totals are `Snapshot.ski_sync`).

The Outlook or sheet row stays: it says who teaches. Its Salesforce twin is hidden, and the twin's
sign-ups ride on the row that stays (`booked_of`, "6 of 8"); so does its status, when it is the more
cautious one (`cautious`). Instructors are never added to a Salesforce row's staff (CLAUDE.md). An
offering with no twin stays as it is.

Pure (no Streamlit). Tests: tests/test_twins.py.
"""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from . import needs as needs_mod
from . import readiness, rules, skisync
from .theme import CANCELLED, NEEDS, NO_INSTRUCTOR, READY

SALESFORCE = "portal"
PARTNER_TYPES = ("session", "camp")  # what an offering is on the calendar or a sheet
WHOLE_DEPARTMENT_CODES = ("SKI", "EAL")  # one code for a whole department: the time alone can't pair its programs
SIGN_UPS = ("booked", "capacity", "spots_remaining", "waitlisted")
# What _is_twin and _closeness read (rules.same_booking and rules.same_activity included).
MATCHED_ON = ("event_id", "source", "event_type", "status", "program_code", "start", "end", "title", "group_name")


def _cancelled(ev) -> bool:
    return ev.get("status") == "cancelled"


def _is_twin(offer, other) -> bool:
    """Whether an Outlook or sheet entry is the same booking as a Salesforce offering. A cancelled
    offering and a live entry are not folded: the difference is worth seeing."""
    if other["source"] == SALESFORCE or other["event_type"] not in PARTNER_TYPES:
        return False
    if _cancelled(offer) != _cancelled(other) or not rules.same_booking(offer, other):
        return False
    shared = set(rules.codes_of(offer)) & set(rules.codes_of(other))
    return rules.same_activity(offer, other) if shared <= set(WHOLE_DEPARTMENT_CODES) else True


def _closeness(offer, other) -> tuple:
    """Closest start, then closest end, then the title with the most words in common."""
    shared = rules._words(offer["title"]) & rules._words(other["title"])
    return (abs((other["start"] - offer["start"]).total_seconds()),
            abs((other["end"] - offer["end"]).total_seconds()), -len(shared), str(other["event_id"]))


def pairs(events: pd.DataFrame) -> dict[str, list[str]]:
    """{kept_id: [hidden_ids]}: each Salesforce offering under the Outlook or sheet row for the same booking.

    An offering takes its closest twin; of twins equally close in time, one no other offering has taken
    yet (two offerings sold for one session share it, rather than move to another session up to 30
    minutes away). An offering with no twin isn't listed, and no id is both kept and hidden. Each pair
    is one booking, so the kept row may carry its twins' sign-ups (fold) and status (cautious). The ski
    lesson offerings on a day the sheet covers aren't listed: hidden() leaves them out all the same, but
    they match the sheet only as half-day totals, so they lend no lesson their numbers or status.
    """
    if events is None or events.empty:
        return {}
    return _found(events)[0]


def _found(events: pd.DataFrame) -> tuple[dict[str, list[str]], set[str]]:
    """(pairs, the Salesforce ski lesson offerings on days the ski sheet covers), the latter looked up once."""
    ski = skisync.duplicate_ids(events)
    out: dict[str, list[str]] = {}
    others: dict = defaultdict(list)
    sold: dict = {}  # each offering once (an id seen twice is one offering)
    maybe = (events["source"] == SALESFORCE) | events["event_type"].isin(PARTNER_TYPES)
    for r in events.loc[maybe, [c for c in MATCHED_ON if c in events.columns]].to_dict("records"):
        if r["source"] != SALESFORCE:
            others[r["start"].date()].append(r)
        elif r["event_id"] not in ski:
            sold[r["event_id"]] = r
    offers = sorted(sold.values(), key=lambda r: (r["start"], str(r["event_id"])))  # earliest first
    taken: set[str] = set()
    for offer in offers:
        found = sorted((o for o in others[offer["start"].date()] if _is_twin(offer, o)),
                       key=lambda o: _closeness(offer, o))
        if not found:
            continue
        when = _closeness(offer, found[0])[:2]  # the closest start and end
        tied = (o for o in found if _closeness(offer, o)[:2] == when)
        kept = next((o for o in tied if o["event_id"] not in taken), found[0])["event_id"]
        taken.add(kept)
        out.setdefault(kept, []).append(offer["event_id"])
    return out, ski


def hidden(events: pd.DataFrame, found: dict[str, list[str]] | None = None) -> set[str]:
    """Every row fold() leaves out: the offerings in pairs(), and every Salesforce ski lesson offering on a
    day the ski sheet covers (skisync.duplicate_ids; one whose half day has no lesson on the sheet is
    flagged by skisync.attention)."""
    if events is None or events.empty:
        return set()
    found, ski = _found(events) if found is None else (found, skisync.duplicate_ids(events))
    return {i for ids in found.values() for i in ids} | ski


def booked_of(booked, capacity) -> str:
    """'6 of 8' (blank when either number is unknown)."""
    if booked is None or capacity is None or pd.isna(booked) or pd.isna(capacity) or not capacity:
        return ""
    return f"{int(booked)} of {int(capacity)}"


def fold(events: pd.DataFrame) -> pd.DataFrame:
    """The events with each booking once: Salesforce twins left out, their sign-ups carried onto the row
    that stays.

    `booked_of` says the sign-ups in words ("6 of 8"): a kept row's twins added up, an offering with no
    twin its own, every other row blank. A kept row with no numbers of its own also takes the twins'
    booked, capacity, spots_remaining and waitlisted, so its card and details say who signed up. Ski
    lessons take nothing (Salesforce and the sheet agree only as half-day totals). Pairs are found within
    the frame given, so fold a whole day or more, not a page's narrowed list. Folding twice changes nothing.
    It is for what people see: comparing the two systems (skisync.build, reconcile.build) needs both rows.
    """
    if events is None:
        return events
    if events.empty:
        return events.copy() if "booked_of" in events.columns else events.assign(booked_of="")
    found, ski = _found(events)
    sold = [i for ids in found.values() for i in ids]
    out = events[~events["event_id"].isin([*sold, *ski]).to_numpy()].copy()
    texts = out["booked_of"] if "booked_of" in out.columns else [""] * len(out)
    out["booked_of"] = [booked_of(b, c) if src == SALESFORCE else ("" if pd.isna(text) else str(text))
                        for src, b, c, text in zip(out["source"], out["booked"], out["capacity"], texts)]
    if not found:
        return out
    # Each twin's numbers once (an id seen twice is one offering).
    nums = {r["event_id"]: r for r in events.loc[events["event_id"].isin(sold), ["event_id", *SIGN_UPS]]
            .to_dict("records")}
    # Rows are written by position: a frame put together from two others may repeat index labels.
    at = {eid: i for i, eid in enumerate(out["event_id"])}
    col = {c: out.columns.get_loc(c) for c in ("booked_of", *SIGN_UPS)}
    for kept, ids in found.items():
        if kept not in at:
            continue
        i, sums = at[kept], {c: _total(nums[h][c] for h in ids) for c in SIGN_UPS}
        out.iat[i, col["booked_of"]] = booked_of(sums["booked"], sums["capacity"])
        if pd.isna(out.iat[i, col["booked"]]) and pd.isna(out.iat[i, col["capacity"]]):
            for c in SIGN_UPS:
                out.iat[i, col[c]] = sums[c]
    return out


def _total(values) -> float:
    """The sum of the numbers that are known; unknown (NaN) when none is."""
    known = [v for v in values if pd.notna(v)]
    return float(sum(known)) if known else float("nan")


def carried(found: dict[str, list[str]], rows: dict) -> dict[str, dict]:
    """kept_id -> its hidden twins' sign-ups added up (SIGN_UPS, as fold() carries them), from `rows`
    (event_id -> the event as loaded). Worked out once for a whole snapshot (ui.Context), so a page can fold a
    narrowed list the way the whole day folds (`fold_onto`)."""
    out = {}
    for kept, ids in found.items():
        theirs = [rows[i] for i in dict.fromkeys(ids) if i in rows]  # an id seen twice is one offering
        if theirs:
            out[kept] = {c: _total(t.get(c) for t in theirs) for c in SIGN_UPS}
    return out


def fold_onto(events: pd.DataFrame, leave_out, carry: dict[str, dict]) -> pd.DataFrame:
    """fold() with the pairs worked out once beforehand: `events` without the rows in `leave_out` (hidden()),
    each row that stays with its twins' sign-ups (`carried`) when it has none of its own. A frame with none of
    those rows is given back as it is; folding twice changes nothing."""
    if events is None or events.empty:
        return events
    out = events[~events["event_id"].isin(leave_out).to_numpy()] if leave_out else events
    hit = out["event_id"].isin(carry).to_numpy() if carry else None
    if hit is None or not hit.any() or not set(SIGN_UPS) <= set(out.columns):
        return out
    out = out.copy()
    # By position: a frame put together from two others may repeat index labels.
    col = {c: out.columns.get_loc(c) for c in SIGN_UPS}
    ids = out["event_id"].to_numpy()
    for i in hit.nonzero()[0]:
        if pd.isna(out.iat[i, col["booked"]]) and pd.isna(out.iat[i, col["capacity"]]):
            for c, j in col.items():
                out.iat[i, j] = carry[ids[i]][c]
    return out


def teachers(ev, volunteer_ids=frozenset()) -> list[str]:
    """The people on an event who aren't volunteers (the same test as readiness.has_instructor)."""
    staff = ev.get("staff") if isinstance(ev.get("staff"), (list, tuple)) else []
    roles = ev.get("staff_roles") if isinstance(ev.get("staff_roles"), (list, tuple)) else []
    return [sid for i, sid in enumerate(staff)
            if (roles[i] if i < len(roles) else "") != "volunteer" and sid not in volunteer_ids]


def staff_short(twin, teaching: int) -> int | None:
    """How many more staff a Salesforce twin needs once the people teaching on the row that stays count:
    the staff it expects, less the larger of the staff it has assigned and those teaching (Salesforce never
    names its staff, so they may be the same people). None when it doesn't say how many it expects."""
    expected, assigned = twin.get("staff_expected"), twin.get("staff_assigned")
    if expected is None or pd.isna(expected):
        return None
    assigned = 0 if assigned is None or pd.isna(assigned) else assigned
    return max(0, int(expected - max(assigned, teaching)))


# Of two needs of one color, the one readiness.status_of checks first wins (then the larger shortfall).
_RULE_ORDER = {"need_instructor": 0, "need_staff": 1, "need_volunteers": 2, "need_horse": 3}


def _taught(st, twin, teaching: int, own_short: int, volunteer_ids) -> readiness.Status | None:
    """A Salesforce twin's status with the row that stays counted. Salesforce never lists who teaches, so a
    twin short of staff reads "No instructor"; with someone teaching on the row that stays, the booking is
    short, not uncovered ("Needs 1 more staff", as readiness.py says for one row), and when those teaching
    make up the staff Salesforce expects, the twin needs no staff at all."""
    if st is None or not teaching or st.key != NO_INSTRUCTOR or st.rule_id != "need_staff":
        return st
    n = staff_short(twin, teaching) if twin is not None else None
    n = max(st.count if n is None else n, own_short)
    if n > 0:
        detail = st.detail if n == st.count else f"{st.detail}; {teaching} teaching on the schedule"
        return readiness.Status(NEEDS, f"Needs {n} more staff", detail, "need_staff", n)
    return readiness.status_of({**twin, "staff_assigned": twin["staff_expected"]}, volunteer_ids)


def cautious(statuses: dict, kept_id: str, hidden_ids=(), rows: dict | None = None,
             volunteer_ids=frozenset()) -> readiness.Status | None:
    """The status a folded row shows: the more cautious of its own and its hidden twins'.

    A problem on either side wins, in the order of ui.Context.worst (no instructor, then needs people,
    then ready). "Staffing unknown" never outweighs a side that knows (Salesforce never lists
    instructors), and a cancelled twin doesn't cancel a live row. When the row that stays has someone
    teaching and Salesforce counts fewer staff than it expects, the booking is short, not uncovered:
    "Needs 1 more staff", as readiness.py says for one row, counting those teaching (`staff_short`).

    `rows` (event_id -> the event as loaded) says who teaches on the row that stays and how many staff each
    twin expects. Without them, a ready row or one short of staff is taken to have someone teaching, and a
    twin's shortfall is its own count.
    """
    own = statuses.get(kept_id)
    if own is not None and own.key == CANCELLED:
        return own
    rows = rows or {}
    short = own is not None and own.key == NEEDS and own.rule_id == "need_staff"  # teaching, short of staff
    if rows.get(kept_id) is not None:
        teaching = len(teachers(rows[kept_id], volunteer_ids))
    else:
        teaching = int(own is not None and (own.key == READY or short))
    theirs = [_taught(statuses.get(i), rows.get(i), teaching, own.count if short else 0, volunteer_ids)
              for i in hidden_ids]
    found = [s for s in (own, *theirs) if s is not None and s.applies]
    if not found:
        return own
    return min(found, key=lambda s: (readiness.RANK[s.key], _RULE_ORDER.get(s.rule_id, len(_RULE_ORDER)),
                                     -s.count))


def needs_of(kept, twin_rows=(), volunteer_ids=frozenset()) -> list[tuple[str, int, str]]:
    """What a folded booking still needs, as needs.needs_of says it ((kind, how many, detail), in
    needs.KINDS order): the row that stays and its hidden Salesforce twins (as loaded), each kind once with
    the larger count. A twin's staff gap counts the people teaching on the row that stays (`staff_short`),
    and none is added when that row already needs an instructor (the same gap: nobody teaching)."""
    out = {kind: (n, detail) for kind, n, detail in needs_mod.needs_of(kept)}
    teaching = len(teachers(kept, volunteer_ids))
    for twin in twin_rows:
        for kind, n, detail in needs_mod.needs_of(twin):
            if kind == "staff":
                if "instructor" in out:
                    continue
                gap = staff_short(twin, teaching)
                n = n if gap is None else gap
            if n > 0 and (kind not in out or n > out[kind][0]):
                out[kind] = (n, detail)
    order = list(needs_mod.KINDS)
    return [(kind, *out[kind]) for kind in sorted(out, key=lambda k: order.index(k) if k in order else len(order))]
