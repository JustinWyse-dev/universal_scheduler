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

What a leader or a program manager opens on, Start with (the side menu, under View as), is kept in `rb_start`
(START_COOKIE): one of four view keys, "center" (the whole center today), "program:<key>" (one program today, the
program's key as in rb_view), "week" (this week's calendar) or "decide" (decisions waiting), and nothing else: never
a name or a staff id. It is kept with sign-in on too, being a view, as rb_desk is. app.py opens the Calendar or
Conflicts from it on a fresh visit to Home's own address; Home reads the program from it (start_choice).

Pure (no Streamlit) but for start_choice and remember_start, which read and keep this session's pick: ui.py reads
the cookies (st.context.cookies) and saves each with a script, once, on the run after a change. Tests:
tests/test_my_programs.py, tests/test_front_desk.py, tests/test_frame_w23.py.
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


START_COOKIE = "rb_start"  # what a leader or a program manager opens on: START_VIEWS' keys, or "program:<key>"
START_VIEWS = ("center", "program", "week", "decide")
START_SAVED = "_rb_start_saved"  # this session's pick (the cookie is read once, when the session starts)
START_WRITE = "_rb_start_write"  # a pick still to save in the browser's cookie (ui writes the script)


def start_dump(value) -> str:
    """`value` as rb_start may hold it: "center", "week", "decide" or "program:<key>" with a program's key
    (config.DEPARTMENT_CALENDARS), else "" (nothing may be kept: never a name, a staff id or anything else)."""
    value = str(value or "").strip().lower()
    if value in ("center", "week", "decide"):
        return value
    name, _, key = value.partition(":")
    if name == "program" and _keys([key]) == [key]:
        return f"program:{key}"
    return ""


def start_parse(raw: str | None) -> str:
    """What rb_start remembers ("" when nothing, or nothing it may hold)."""
    return start_dump(raw)


def start_program(value: str) -> str:
    """The program's key in "program:<key>" ("ski"), else ""."""
    value = start_dump(value)
    return value.partition(":")[2] if value.startswith("program:") else ""


def start_cookie_js(value: str) -> str:
    """The JavaScript statement that saves Start with in this browser; refuses anything start_dump doesn't keep."""
    kept = start_dump(value)
    if not kept or kept != str(value).strip().lower():
        raise ValueError("Start with keeps only a view's key or a program's key")
    return f"document.cookie = '{START_COOKIE}={kept}; max-age={COOKIE_DAYS * 86400}; path=/; SameSite=Lax';"


def start_cookie_script(value: str) -> str:
    return f"<script>{start_cookie_js(value)}</script>"


def start_choice(cookie: str | None = None) -> str:
    """What Start with holds for this browser: this session's pick, else the rb_start cookie (`cookie`, else read
    from the browser), else "" (the role's own default: Leadership the whole center, a program manager their first
    program)."""
    import streamlit as st
    if START_SAVED in st.session_state:
        return start_dump(st.session_state[START_SAVED])
    if cookie is None:
        try:
            cookie = str(st.context.cookies.get(START_COOKIE, "") or "")
        except Exception:  # noqa: BLE001 - no browser (some tests)
            cookie = ""
    return start_parse(cookie)


def remember_start(value: str) -> bool:
    """Keep a Start with pick for this session, and ask for it to be saved in the browser (once, ui writes the
    script). False, keeping nothing, for anything rb_start may not hold."""
    import streamlit as st
    kept = start_dump(value)
    if not kept or kept != str(value).strip().lower():
        return False
    if start_choice() != kept:
        st.session_state[START_WRITE] = kept
    st.session_state[START_SAVED] = kept
    return True
