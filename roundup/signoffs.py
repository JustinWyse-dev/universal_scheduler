"""A volunteer spot waits for the volunteer team's yes before it goes out to volunteers (pure: pandas only; no
Streamlit, and nothing here reads or writes the store).

Owner answer 1 (Dec 22, 2026): volunteers see only the urgent spots the volunteer team pushes, plus their own
shifts. So a program manager's or Leadership's offer of a volunteer spot is an ask (store table offer_asks,
store.Store.ask_to_offer) that waits for the volunteer team: its yes offers the spot to the volunteers free then
(store.Store.sign_off), "Not now" sets it aside for the day (store.Store.set_aside) and Decline answers the ask
(store.Store.decline_ask). A spot Roundup suggests to the team (nobody asked) that it sets aside or signs off is
a row too, asked by nobody. Instructor and staff offers don't change, and offers made before the sign-off stay open.

- `rows(plans)`: the asks (Plans.offer_asks); `state(row, today)`: where one stands today (a set-aside counts only
  on its own day, then it waits again); `asks_by(plans, role)`: a role's own asks.
- `words(row, n)`: where an ask stands, in the words Home's "Shifts you offered" and the offer pop-up show.
- `asker_words(ask, ev)`: who asked, 'Asked by the Equestrian program manager', 'Asked by Leadership', or for
  Roundup's own suggestion 'Roundup: short within 3 days'; `stands_words(...)`: where a spot on Open needs'
  Volunteers tab stands, 'Offered to 12 volunteers · no answer yet', 'Taken by a volunteer', '2 volunteers said they
  can help'.
- `heading(found)` and `count_words(found)`: the list's heading, "Urgent spots to offer (11)" (bookings), and the line
  under it, "17 spots on 11 bookings".
- `to_sign_off(...)`: the volunteer team's list (views/signoff.py, on its Home and Open needs' Volunteers tab):
  every ask still waiting, and Roundup's own suggestions, the spots short within needs.soon_days() days that nobody
  has offered, asked for or answered yet. It reads roundup/offers.py (imported inside it: offers imports the store,
  which imports this module's states).

No note, no reason and no person anywhere: the asker is a role, and volunteers are only ever counted.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

# Where an ask stands (store table offer_asks, column state). A suggestion the volunteer team set aside or signed
# off is a row too, asked by nobody (asked_by_role '').
WAITING, SET_ASIDE, OFFERED, DECLINED, WITHDRAWN, FILLED = (
    "waiting", "set_aside", "offered", "declined", "withdrawn", "filled")
STATES = (WAITING, SET_ASIDE, OFFERED, DECLINED, WITHDRAWN, FILLED)
OPEN = (WAITING, SET_ASIDE)  # still waiting for the volunteer team's answer: one per booking and kind
COLUMNS = ["id", "event_id", "kind", "spots", "asked_by_role", "state", "day", "batch", "decided_by_role",
           "created_at"]
KIND = "volunteers"  # what is signed off today (the table's kind column leaves room for ski pick-ups later)


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or not str(v).strip()


def _day(v) -> date | None:
    """A stored day ('2026-12-23'), or None."""
    if _blank(v):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v).strip()[:10])
    except ValueError:
        return None


def asker(row) -> str:
    """The role that asked ('' for Roundup's own suggestion)."""
    v = row.get("asked_by_role")
    return "" if _blank(v) else str(v)


def rows(plans) -> pd.DataFrame:
    """The asks Roundup keeps (Plans.offer_asks), or an empty frame with COLUMNS when there are none."""
    df = getattr(plans, "offer_asks", None)
    if df is None or df.empty or "state" not in df.columns:
        return pd.DataFrame(columns=COLUMNS)
    return df


def state(row, today: date) -> str:
    """Where an ask stands today. "Not now" sets one aside for its own day only: from the next day it waits again,
    so a suggestion the volunteer team set aside yesterday comes back."""
    found = str(row.get("state") or WAITING)
    if found == SET_ASIDE and _day(row.get("day")) != today:
        return WAITING
    return found


def asks_by(plans, role: str) -> pd.DataFrame:
    """The asks this role made (never Roundup's own suggestions)."""
    df = rows(plans)
    return df[df["asked_by_role"].fillna("").astype(str) == role] if not df.empty else df


def words(row, n: int = 0) -> str:
    """Where an ask stands, for the person who asked: 'Asked · waiting for the volunteer team', 'Set aside for today
    by the volunteer team', 'Offered to 14 volunteers by the volunteer team', 'The volunteer team declined it' or
    'Filled another way'. `row` carries its state as it reads today (state()); `n`: how many volunteers the yes
    offered it to (counted, never named)."""
    found = str(row.get("state") or WAITING)
    if found == SET_ASIDE:
        return "Set aside for today by the volunteer team"
    if found == OFFERED:
        many = f"{n} volunteer" + ("" if n == 1 else "s") if n else "volunteers"
        return f"Offered to {many} by the volunteer team"
    if found == DECLINED:
        return "The volunteer team declined it"
    if found == FILLED:
        return "Filled another way"
    if found == WITHDRAWN:
        return "Withdrawn"
    return "Asked · waiting for the volunteer team"


def _department(ev) -> str:
    """The booking's program as a program manager answers for it: its department ("Equestrian"), else its
    program code in words (words.program); '' when neither is known."""
    if ev is None:
        return ""
    dept = str(ev.get("department") or "").strip()
    if dept and dept != "Unassigned":
        return dept
    from . import words as said
    return said.program(ev.get("program_code"))


def asker_words(ask, ev=None, soon: int | None = None) -> str:
    """Who asked for a spot to go out, or why Roundup lists it: 'Asked by the Equestrian program manager' (a program
    manager's ask, named by the booking's program), 'Asked by Leadership', and for Roundup's own suggestion (nobody
    asked) 'Roundup: short within 3 days' (`soon`: needs.soon_days()). The asker is always a role, never a person."""
    role = asker(ask)
    if not role:
        if soon is None:
            from .needs import soon_days
            soon = soon_days()
        n = int(soon)
        return f"Roundup: short within {n} {'day' if n == 1 else 'days'}"
    if role == "Program manager":
        dept = _department(ev)
        return f"Asked by the {dept} program manager" if dept else "Asked by a program manager"
    if role == "Leadership":
        return "Asked by Leadership"
    return f"Asked by {role}"


def _volunteers(n: int) -> str:
    return "a volunteer" if n == 1 else f"{n} volunteers"


def stands_words(state_: str, batch: dict | None = None, *, asked: str = "", hands: int = 0) -> str:
    """Where a volunteer spot stands, for Open needs' Volunteers tab (one row of seats.rows; `state_` is its state:
    "open", "offered", "asked" or "filled"). `batch`: the newest offer of it to volunteers (offers.batches), if any;
    `asked`: who asked, in asker_words' words; `hands`: how many volunteers said they can help (store table
    help_offers). Volunteers are only ever counted:

    - offered: 'Offered to 12 volunteers · no answer yet', 'Offered to 12 volunteers · taken by a volunteer · 1 said
      no thanks';
    - asked: 'Asked by the Equestrian program manager' (with '· 2 volunteers said they can help' when hands are up);
    - filled: 'Taken by a volunteer' when an offer filled it, else 'Filled';
    - open: '2 volunteers said they can help', else ''."""
    taken = len((batch or {}).get("taken") or [])
    passed = len((batch or {}).get("passed") or [])
    up = f"{_volunteers(hands)} said they can help" if hands else ""
    if up:
        up = up[0].upper() + up[1:]
    if state_ == "filled":
        return f"Taken by {_volunteers(taken)}" if taken else "Filled"
    if state_ == "offered" and batch is not None:
        parts = [f"Offered to {len(batch.get('asked') or [])} "
                 f"{'volunteer' if len(batch.get('asked') or []) == 1 else 'volunteers'}"]
        if taken:
            parts.append(f"taken by {_volunteers(taken)}")
        if passed:
            parts.append(f"{passed} said no thanks")
        if not taken and not passed:
            parts.append("no answer yet")
        return " \u00b7 ".join(parts)
    if state_ == "offered":
        return "Offered"
    if state_ == "asked":
        return " \u00b7 ".join(p for p in (asked or "Asked", up[:1].lower() + up[1:] if up else "") if p)
    return up


def count_words(found: list[dict]) -> str:
    """Under "Urgent spots to offer (N)" (N counts bookings: each row is one booking): how many spots they hold, '17
    spots on 11 bookings' ('3 spots on 1 booking'), counts.spots_words; '' for none. Open needs' Volunteer spots say
    it the same way."""
    if not found:
        return ""
    from .counts import spots_words
    return spots_words(sum(max(1, int(r.get("spots") or 1)) for r in found), len(found))


def heading(found: list[dict]) -> str:
    """'Urgent spots to offer (11)': N counts the bookings listed (count_words says the spots on them)."""
    return f"Urgent spots to offer ({len(found)})"


def _start(v) -> pd.Timestamp | None:
    try:
        t = pd.Timestamp(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(t) else t


def to_sign_off(spots: pd.DataFrame, plans, events_by_id: dict, today: date, now, soon_days: int) -> list[dict]:
    """What waits for the volunteer team's yes before it goes out to volunteers, soonest first (pure):

    - every ask still waiting today (state(); a set-aside one counts again from the next day) whose booking is still
      short of volunteers (offers.still_needed on `events_by_id`'s copy) and hasn't started, on any day;
    - Roundup's own suggestions: `spots` rows (needs.volunteer_spots) for a booking (an event_id: the ski team's
      front- and back-of-house shifts have none, and are counted elsewhere, never offered), dated within
      `soon_days` days of `today`, not started, not a draft, with no volunteer offer still open
      (offers.open_event_ids) and no ask that was offered, declined or set aside today.

    Each is a dict: event_id, ask_id (None for a suggestion), asked_by_role ('' for a suggestion), spots, date,
    start and end. One per booking. `now`: the time on Utah's clock (todo.now_for)."""
    from . import offers  # offers imports the store, which imports this module
    asks = rows(plans)
    asks = asks[asks["kind"].astype(str) == KIND] if not asks.empty else asks
    now = pd.Timestamp(now)
    out: dict[str, dict] = {}

    def to_come(ev) -> bool:
        start = _start(ev.get("start")) if ev is not None else None
        return start is not None and start > now

    answered: set[str] = set()  # bookings the team has answered (offered, declined, or set aside today)
    for r in sorted(asks.to_dict("records"), key=lambda r: int(r.get("id") or 0)):
        eid, found = str(r["event_id"]), state(r, today)
        if found in (OFFERED, DECLINED, SET_ASIDE):
            answered.add(eid)
            continue
        if found != WAITING or not asker(r) or eid in out:
            continue
        ev = events_by_id.get(eid)
        if not to_come(ev):
            continue
        short = offers.still_needed(ev, KIND)
        if short <= 0:
            continue
        out[eid] = {"event_id": eid, "ask_id": int(r["id"]), "asked_by_role": asker(r),
                    "spots": max(1, min(int(r.get("spots") or 1), short)), "date": _start(ev["start"]).date(),
                    "start": _start(ev["start"]), "end": _start(ev.get("end"))}
    # An ask answered before it was asked again: the later ask is the one that stands.
    answered -= set(out)
    sent = offers.open_event_ids(plans) if plans is not None else set()
    last = today + timedelta(days=int(soon_days))
    if spots is not None and not spots.empty:
        for r in spots.to_dict("records"):
            eid = str(r.get("event_id") or "")
            if not eid or eid in out or eid in sent or eid in answered:
                continue
            day = _day(r.get("date"))
            ev = events_by_id.get(eid)
            if day is None or not (today <= day <= last) or not to_come(ev) or offers.is_draft(ev):
                continue
            out[eid] = {"event_id": eid, "ask_id": None, "asked_by_role": "", "spots": max(1, int(r.get("spots") or 1)),
                        "date": day, "start": _start(ev["start"]), "end": _start(ev.get("end"))}
    return sorted(out.values(), key=lambda d: (d["start"], d["event_id"]))
