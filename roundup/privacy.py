"""What staff see of their co-workers on Home: two settings per program, which its program managers (or Leadership)
turn on or off. Both are on (owner, Dec 22, 2026: "show everything, all the names for now", with settings program
managers can use for privacy).

- coworkers: staff see who else is working in the program today, by name; off, they're counted.
- shift_partners: staff see who is on their bookings with them, by name; off, they're counted.

Both reach only what Home shows a staff member (REACH says so where they're changed): booking cards, Program
schedules and the Calendar still say who teaches each booking.

Pure: no Streamlit and no store. The rows come from the store table privacy_settings (COLUMNS), read as
`plans.privacy_settings`; until the store has that table, or when a row can't be read, the setting is its default.

These settings never cover a volunteer's name: that stays the Dec 16, 2026 rule (config.SHOW_VOLUNTEER_NAMES,
ui.volunteer_names_shown), so volunteers are counted wherever that rule counts them, whatever is set here. The
manager on duty is always named, and a staff member is never shown a co-worker's hours, availability, level or time
off."""
from __future__ import annotations

import pandas as pd

SETTINGS = {"coworkers": "Staff see who else is working in the program today",
            "shift_partners": "Staff see who is on their bookings with them"}
DEFAULTS = {"coworkers": True, "shift_partners": True}
# Shown under the settings (w12-privacy): what they reach, and what they don't.
REACH = ("These name people in what Home shows a staff member: who else is working today, and who is with them now "
         "and next. Booking cards, Program schedules and the Calendar still say who teaches each booking.")
# The store table's columns (privacy_settings): a program's department name, a key of SETTINGS, 1 (names show) or 0
# (counted), the role that changed it, and "active" or "replaced".
COLUMNS = ["department", "setting", "value", "changed_by_role", "status", "created_at"]
ACTIVE = "active"
LEADERSHIP = "Leadership"
PROGRAM_MANAGER = "Program manager"
_NEEDED = ("department", "setting", "value", "status")
_YES = {"1", "true", "yes", "on"}
_NO = {"0", "false", "no", "off"}


def _flag(value) -> bool | None:
    """A stored value as on (True: 1) or off (False: 0); None when it can't be read."""
    if isinstance(value, bool):
        return value
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):  # a list or the like: not a value the store writes
        return None
    text = str(value).strip().lower()
    if text.endswith(".0"):  # 1.0, as a column with a blank in it reads
        text = text[:-2]
    return True if text in _YES else False if text in _NO else None


def settings_of(plans, department: str) -> dict[str, bool]:
    """{setting: on} for a program (its department name), every key of SETTINGS. The newest active row of each
    setting wins (by when it was saved, then by its place in the store); a setting with no row that can be read is
    its default."""
    out = dict(DEFAULTS)
    rows = getattr(plans, "privacy_settings", None)
    if not isinstance(rows, pd.DataFrame) or rows.empty or not set(_NEEDED) <= set(rows.columns):
        return out
    try:
        mine = rows[(rows["department"].astype(str).str.strip() == str(department or "").strip())
                    & (rows["status"].astype(str).str.strip().str.lower() == ACTIVE)]
        if mine.empty:
            return out
        order = pd.DataFrame({"at": mine["created_at"].fillna("").astype(str) if "created_at" in mine.columns
                              else "",
                              "id": pd.to_numeric(mine["id"], errors="coerce").fillna(-1) if "id" in mine.columns
                              else -1,
                              "place": range(len(mine))}, index=mine.index)
        mine = mine.loc[order.sort_values(["at", "id", "place"]).index]
        for setting, value in zip(mine["setting"].astype(str).str.strip(), mine["value"]):
            on = _flag(value)
            if setting in out and on is not None:
                out[setting] = on  # newest last: it wins
    except (KeyError, TypeError, ValueError, AttributeError):
        return dict(DEFAULTS)
    return out


def shows(plans, department: str, setting: str) -> bool:
    """Whether names show for this setting in this program (True: names; False: counted)."""
    if setting not in SETTINGS:
        raise ValueError(f"Not a privacy setting: {setting}")
    return settings_of(plans, department)[setting]


def may_change(role: str, department: str, mine=()) -> bool:
    """Who may change a program's settings: Leadership, any program; a program manager, the programs in `mine` (My
    programs), or any program when none are picked. Nobody else, and nobody for no program."""
    if not str(department or "").strip():
        return False
    if role == LEADERSHIP:
        return True
    if role == PROGRAM_MANAGER:
        picked = {str(d).strip() for d in (mine or ()) if str(d).strip()}
        return not picked or str(department).strip() in picked
    return False
