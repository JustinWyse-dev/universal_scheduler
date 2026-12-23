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

No note, no reason and no person anywhere: the asker is a role, and volunteers are only ever counted.
"""
from __future__ import annotations

from datetime import date, datetime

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
