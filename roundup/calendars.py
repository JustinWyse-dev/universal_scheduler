"""Which calendar each event belongs to ("My calendars", like Outlook).

Every event gets one home calendar (`cal`, which sets its color) and a list
of every calendar it shows on (`cals`): a program that uses a bus is on its
program calendar and on Vehicles; a lesson with volunteers also shows on
Volunteers. Calendar names, groups and colors live in config.CALENDARS.

To add a program calendar (say a new Equestrian view): add it to
config.CALENDARS, point its department or keywords at it here if needed,
and optionally give it a tailored page in roundup/views/programs.py.
"""
from __future__ import annotations

import pandas as pd

from . import config as C

STAFF_TYPES = ("MOD", "on call", "time off")


def _has(text: str, words) -> bool:
    low = (text or "").lower()
    return any(w in low for w in words)


def home_calendar(ev: dict) -> str:
    """The one calendar an event belongs to (decides its color)."""
    source, etype, dept = ev.get("source", ""), ev.get("event_type", ""), ev.get("department", "")
    cal_text = ev.get("calendar", "") or ""
    text = f"{ev.get('title', '')} {ev.get('group_name', '')}"
    if source == "ski_schedule":
        return "staff" if etype in STAFF_TYPES else "ski"
    if source == "school_district":
        return "slcsd"
    for key, words in C.CALENDAR_KEYWORDS.items():
        if _has(text, words):
            return key
    if source == "group_estimates":
        return "estimates"
    if source == "lodge" or etype == "lodge stay":
        return "lodge"
    if etype == "vehicle":
        return "vehicles"
    if etype in STAFF_TYPES:
        return "staff"
    if "Intern Schedule" in cal_text and etype == "staff shift":
        return "interns"
    if dept == "Camps/Community/Education":
        is_camp = etype == "camp" or "camp" in text.lower() or "Camps" in cal_text
        return "camps" if is_camp else "community"
    return C.DEPARTMENT_CALENDARS.get(dept, "other")


def all_calendars(ev: dict, home: str, volunteer_ids: set[str]) -> list[str]:
    cals = [home]
    if len(ev.get("vehicles") or []) and "vehicles" not in cals:
        cals.append("vehicles")
    if any(str(r).lower().startswith("lodge room") for r in ev.get("rooms") or []) and "lodge" not in cals:
        cals.append("lodge")
    if volunteer_ids & set(ev.get("staff") or []) and "volunteers" not in cals:
        cals.append("volunteers")
    return cals


def assign(events: pd.DataFrame, staff: pd.DataFrame | None = None) -> pd.DataFrame:
    """Add `cal` (home calendar key) and `cals` (every calendar it shows on)."""
    out = events.copy()
    if out.empty:
        out["cal"], out["cals"] = pd.Series(dtype=str), pd.Series(dtype=object)
        return out
    volunteers = set()
    if staff is not None and not staff.empty:
        volunteers = set(staff.loc[staff["role"] == "volunteer", "staff_id"])
    recs = out.to_dict("records")
    homes = [home_calendar(ev) for ev in recs]
    out["cal"] = homes
    out["cals"] = [all_calendars(ev, h, volunteers) for ev, h in zip(recs, homes)]
    return out


def label(key: str) -> str:
    return C.CALENDARS.get(key, C.CALENDARS["other"])["label"]


def family(key: str) -> dict[str, str]:
    """The color family a calendar belongs to (config.CALENDAR_FAMILIES)."""
    return C.CALENDAR_FAMILIES[C.CALENDARS.get(key, C.CALENDARS["other"])["family"]]


def color(key: str, dark: bool = False) -> str:
    return family(key)["dark" if dark else "light"]


def groups() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for key, cal in C.CALENDARS.items():
        out.setdefault(cal["group"], []).append(key)
    return out


def default_visible() -> set[str]:
    return {k for k, c in C.CALENDARS.items() if c.get("default", True)}


def visible(events: pd.DataFrame, keys: set[str]) -> pd.DataFrame:
    """Events on any of the chosen calendars."""
    if events.empty or "cals" not in events.columns:
        return events
    return events[events["cals"].apply(lambda cs: bool(keys & set(cs)))]


# ---------------------------------------------------------------------------
# Colors for event blocks in light and dark mode
# ---------------------------------------------------------------------------
def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a: str, b: str, amount: float) -> str:
    """Blend color a toward b by `amount` (0 = a, 1 = b)."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#{:02X}{:02X}{:02X}".format(round(ra + (rb - ra) * amount), round(ga + (gb - ga) * amount),
                                        round(ba + (bb - ba) * amount))


DARK_BG = "#0E1117"
DARK_TEXT = "#F2F4F7"
# How far an event's background fades from its family color toward the page.
LIGHT_FILL = 0.84
DARK_FILL = 0.74


def swatch(key: str, dark: bool = False) -> dict[str, str]:
    """bar = accent stripe and checkbox color; fill = event background; text = event text."""
    bar = color(key, dark)
    if dark:
        return {"bar": bar, "fill": mix(bar, DARK_BG, DARK_FILL), "text": DARK_TEXT}
    return {"bar": bar, "fill": mix(bar, "#FFFFFF", LIGHT_FILL), "text": C.INK}
