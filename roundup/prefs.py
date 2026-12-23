"""Choices Roundup remembers between visits: "View as" and My programs.

Like the Accessibility & display settings (access.py's rb_access cookie), they are kept in a cookie in the
person's own browser (`rb_view`), never in Roundup's store and never on the server. The cookie holds a role's key
("manager", as in the address's ?as=) and programs' keys ("rec", "equestrian": config.DEPARTMENT_CALENDARS) and
nothing else: never a name, a staff id or an address, so whom a planner viewed as is not remembered. A new visit
opens as it was left; the address still wins (a shared link opens as it says), and the TV board's display role
is never remembered (a planner who looked at it once would land on the board). With sign-in on
(ROUNDUP_AUTH=azure) the role comes from Microsoft Entra (CLAUDE.md rule 6), so only My programs is remembered.

The Home view of a Ski & Snowboard staff member, My day or Front desk (views/front_desk.py), is kept in a cookie of
its own (`rb_desk`), so rb_view, which is written whole on every change of role or My programs, never carries it. It
holds "1" (Front desk) or "0" (My day) and nothing else, never a name or a staff id. It is kept with sign-in on too,
because it is a view of the same person's Home, not a role: the front desk's computer stays on Front desk.

Pure (no Streamlit): ui.py reads the cookie (st.context.cookies) and saves it with a script, once, on the run
after a change. Tests: tests/test_my_programs.py, tests/test_front_desk.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import config as C

COOKIE = "rb_view"
COOKIE_DAYS = 400  # browsers keep a cookie at most about this long
EVERY = "all"  # My programs left empty: every program
_KEY = re.compile(r"^[a-z]{1,24}$")  # a role's or a program's key: lower-case letters only


@dataclass(frozen=True)
class Remembered:
    role: str = ""  # a role's key ("manager"), "" when none is remembered
    programs: tuple[str, ...] | None = None  # program keys; () for every program; None when none are remembered


def _keys(values) -> list[str]:
    out = []
    for v in values:
        v = str(v or "").strip().lower()
        if v in C.DEPARTMENT_CALENDARS.values() and v not in out:
            out.append(v)
    return out


def dump(role: str = "", programs=None) -> str:
    """Cookie-safe text (letters, dots, dashes, underscores): 'as-manager.programs-rec_equestrian'. `programs`:
    program keys, [] for every program, None to leave them out. A key that isn't one is left out."""
    parts = []
    role = str(role or "").strip().lower()
    if _KEY.match(role):
        parts.append(f"as-{role}")
    if programs is not None:
        given = [p for p in programs if p]
        keys = _keys(given)
        if keys or not given:  # none of them a program's key: nothing to remember
            parts.append(f"programs-{'_'.join(keys) if keys else EVERY}")
    return ".".join(parts)


def parse(raw: str | None) -> Remembered:
    """What the cookie remembers. Anything missing or unreadable is left out."""
    role, programs = "", None
    for part in str(raw or "").split("."):
        name, _, value = part.partition("-")
        if name == "as" and _KEY.match(value):
            role = value
        elif name == "programs" and value:
            keys = _keys(value.split("_")) if value != EVERY else []
            if keys or value == EVERY:
                programs = tuple(keys)
    return Remembered(role, programs)


def cookie_js(value: str) -> str:
    """The JavaScript statement that saves the remembered view in this browser."""
    return f"document.cookie = '{COOKIE}={value}; max-age={COOKIE_DAYS * 86400}; path=/; SameSite=Lax';"


def cookie_script(value: str) -> str:
    return f"<script>{cookie_js(value)}</script>"


DESK_COOKIE = "rb_desk"  # a Ski & Snowboard staff member's Home view: "1" Front desk, "0" My day


def desk_parse(raw: str | None) -> bool | None:
    """What rb_desk remembers: True for Front desk, False for My day, None when nothing (or nothing readable) is."""
    value = str(raw or "").strip()
    return True if value == "1" else (False if value == "0" else None)


def desk_cookie_js(on: bool) -> str:
    """The JavaScript statement that saves the Home view in this browser: '1' or '0', nothing else can get in."""
    value = "1" if on else "0"
    return f"document.cookie = '{DESK_COOKIE}={value}; max-age={COOKIE_DAYS * 86400}; path=/; SameSite=Lax';"


def desk_cookie_script(on: bool) -> str:
    return f"<script>{desk_cookie_js(on)}</script>"
