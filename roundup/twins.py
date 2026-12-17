"""One booking, one row: a Salesforce offering and its Outlook or sheet twin, shown once.

Salesforce knows who signed up; Outlook and the program sheets know who teaches. The same booking is
often in both:

- Recreation sells a session in Salesforce (an offering, with its sign-ups) and staffs it on the
  Adventure Schedule (an Outlook session, with its staff). They are one booking when `rules.same_booking`
  says so: the same program within 30 minutes of the start (overlay.build and reconcile.py use the same
  test). Only a session or a camp can be an offering's twin: day groups and individual lessons are booked
  other ways (reconcile.py). Ski & Snowboard has one code for the whole department, so there the titles
  must name the same program too (`rules.same_activity`): a social club isn't the ski lesson beside it.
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

from . import readiness, rules, skisync
from .theme import CANCELLED, NEEDS, NO_INSTRUCTOR, READY

SALESFORCE = "portal"
PARTNER_TYPES = ("session", "camp")  # what an offering is on the calendar or a sheet
WHOLE_DEPARTMENT_CODES = ("SKI",)    # one code for a whole department: the time alone can't pair its programs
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

    An offering takes its closest twin that no other offering has taken yet (two offerings sold for one
    session share it). An offering with no twin isn't listed, and no id is both kept and hidden. Each pair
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
        kept = next((o for o in found if o["event_id"] not in taken), found[0])["event_id"]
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


def cautious(statuses: dict, kept_id: str, hidden_ids=()) -> readiness.Status | None:
    """The status a folded row shows: the more cautious of its own and its hidden twins'.

    A problem on either side wins, in the order of ui.Context.worst (no instructor, then needs people,
    then ready). "Staffing unknown" never outweighs a side that knows (Salesforce never lists
    instructors), and a cancelled twin doesn't cancel a live row. When the row that stays has someone
    teaching and Salesforce counts fewer staff than it expects, the booking is short, not uncovered:
    "Needs 1 more staff", as readiness.py says for one row.
    """
    own = statuses.get(kept_id)
    if own is not None and own.key == CANCELLED:
        return own
    found = [s for s in (own, *(statuses.get(i) for i in hidden_ids)) if s is not None and s.applies]
    if not found:
        return own
    worst = min(found, key=lambda s: readiness.RANK[s.key])
    short = own is not None and own.key == NEEDS and own.rule_id == "need_staff"  # teaching, short of staff
    teaching = own is not None and (own.key == READY or short)
    if worst is not own and worst.key == NO_INSTRUCTOR and worst.rule_id == "need_staff" and teaching:
        n = max(worst.count, own.count if short else 0)
        return readiness.Status(NEEDS, f"Needs {n} more staff", worst.detail, "need_staff", n)
    return worst
