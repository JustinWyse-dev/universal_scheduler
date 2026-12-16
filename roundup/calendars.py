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


def outlook_calendars(ev: dict) -> set[str]:
    """Keys of the Outlook calendars an event came from (copies merged into one event
    carry every calendar's label, joined with " + ")."""
    labels = {p.strip() for p in str(ev.get("calendar") or "").split(" + ")}
    return {key for key, lab in C.OUTLOOK_CALENDARS.items() if lab in labels}


def is_intern_shift(ev: dict, roles: bool = False) -> bool:
    """A staff shift on an intern calendar. With roles=True, only on calendars whose shifts make
    the people on them interns (config.INTERN_ROLE_CALENDARS)."""
    cals = C.INTERN_ROLE_CALENDARS if roles else C.INTERN_CALENDARS
    return ev.get("event_type") == "staff shift" and bool(outlook_calendars(ev) & set(cals))


def home_calendar(ev: dict) -> str:
    """The one calendar an event belongs to (decides its color)."""
    source, etype, dept = ev.get("source", ""), ev.get("event_type", ""), ev.get("department", "")
    cal_text = ev.get("calendar", "") or ""
    text = f"{ev.get('title', '')} {ev.get('group_name', '')}"
    if source == "ski_schedule":
        return "staff" if etype in STAFF_TYPES else "ski"
    if source == "school_district":
        return "slcsd"
    if source == "equestrian_schedule":  # before the keywords: its school groups are Equestrian sessions
        return "staff" if etype in STAFF_TYPES else "equestrian"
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
    if is_intern_shift(ev):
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
    for key in sorted(outlook_calendars(ev)):
        also = C.OUTLOOK_ALSO_ON.get(key)
        if also and also not in cals:
            cals.append(also)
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


def tag(key: str) -> str:
    """The short program name each calendar card starts with ("Rec", "Equestrian"), so a card says
    which program it belongs to in words, not only by its color."""
    cal = C.CALENDARS.get(key, C.CALENDARS["other"])
    return cal.get("tag", cal["label"])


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


def swatch(key: str, dark: bool = False, high_contrast: bool = False) -> dict[str, str]:
    """bar = accent stripe and checkbox color; fill = event background; text = event text.

    High contrast keeps the calendar's color for the stripe and border only: events sit on the
    plain page color with black (or white) text."""
    bar = color(key, dark)
    if high_contrast:
        return {"bar": bar, "fill": "#000000" if dark else "#FFFFFF", "text": "#FFFFFF" if dark else "#000000"}
    if dark:
        return {"bar": bar, "fill": mix(bar, DARK_BG, DARK_FILL), "text": DARK_TEXT}
    return {"bar": bar, "fill": mix(bar, "#FFFFFF", LIGHT_FILL), "text": C.INK}
