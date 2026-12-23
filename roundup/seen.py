"""When this browser last looked at Home: for "Changed since you looked" (views/changed.py).

Kept in a cookie in the person's own browser (`rb_seen`), never in Roundup's store and never on the server, as
"View as" is kept (prefs.py, `rb_view`). The cookie holds only a minute on Utah's clock, "2026-12-23T08:05", checked
with a regular expression: never a name, a staff id, a role or a page, so it says nothing about who looked. Anything
else in it is ignored. A first visit (no cookie) counts from midnight today in Utah.

`since` reads the cookie once a session and keeps it for the session, so the list doesn't empty itself while the
person reads it; `mark` saves the current minute with a script, at most once a minute per session. Once Azure
sign-in lands this can be kept per person (docs/AZURE_DEPLOY.md's cookie list adds rb_seen).
Tests: tests/test_changed_since.py.
"""
from __future__ import annotations

import re
from datetime import datetime, time

import pandas as pd
import streamlit as st

from . import data

COOKIE = "rb_seen"
COOKIE_DAYS = 365  # max-age: one year
SINCE_KEY = "_rb_seen_since"  # this session's "since", read once
FIRST_KEY = "_rb_seen_first"  # True when this browser had no (good) cookie: a first visit
MARKED_KEY = "_rb_seen_marked"  # the minute this session last wrote
_MINUTE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$")


def parse(raw) -> pd.Timestamp | None:
    """The minute a cookie value holds, or None for anything that isn't exactly YYYY-MM-DDTHH:MM (a real one)."""
    found = _MINUTE.match(str(raw or "").strip())
    if not found:
        return None
    try:
        return pd.Timestamp(datetime(*(int(x) for x in found.groups())))
    except ValueError:  # 2026-13-45T99:99
        return None


def minute(now) -> str:
    """The cookie's value for a time: the Utah minute, "2026-12-23T08:05", and nothing else."""
    return pd.Timestamp(now).strftime("%Y-%m-%dT%H:%M")


def cookie_js(value: str) -> str:
    """The JavaScript statement that saves the minute in this browser (as prefs.cookie_js saves rb_view)."""
    if parse(value) is None:
        raise ValueError("rb_seen holds only a minute")
    return f"document.cookie = '{COOKIE}={value}; max-age={COOKIE_DAYS * 86400}; path=/; SameSite=Lax';"


def _cookie() -> str:
    try:
        return str(st.context.cookies.get(COOKIE, "") or "")
    except Exception:  # noqa: BLE001 - no browser (some tests)
        return ""


def since(ctx=None) -> pd.Timestamp:
    """When this browser last looked, read once a session and kept for it; midnight today in Utah on a first visit
    (or a cookie that isn't a minute, or one from after now)."""
    if SINCE_KEY in st.session_state:
        return pd.Timestamp(st.session_state[SINCE_KEY])
    now = pd.Timestamp(data.mountain_now())
    got = parse(_cookie())
    first = got is None or got > now
    when = pd.Timestamp(datetime.combine(now.date(), time(0, 0))) if first else got
    st.session_state[SINCE_KEY] = when
    st.session_state[FIRST_KEY] = first
    return when


def first_visit() -> bool:
    """True when this browser had no good cookie when the session began (since() counts from midnight)."""
    if FIRST_KEY not in st.session_state:
        since()
    return bool(st.session_state.get(FIRST_KEY))


def mark(ctx=None) -> None:
    """Save the current Utah minute in this browser, at most once a minute per session (a script; draws nothing
    a person sees)."""
    value = minute(data.mountain_now())
    if st.session_state.get(MARKED_KEY) == value:
        return
    st.session_state[MARKED_KEY] = value
    st.html(f"<script>{cookie_js(value)}</script>", unsafe_allow_javascript=True)
