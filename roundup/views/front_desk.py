"""Front desk: a Ski & Snowboard staff member's Home, switched from My day (owner, Dec 23, 2026).

Who gets it: a staff member (View as "Staff member", or signed in as one) whose row on the staff list has the
department Ski & Snowboard and isn't a volunteer (`offered`). Nobody else gets the switch: a program manager's Home
already opens on the ski board when Ski & Snowboard is the program picked, and Leadership picks it on the Program
switcher. A staff member Roundup can't match gets My day's "couldn't match you" line and no switch.

What it is: "My day | Front desk" at the top of Home (`switch`, under the day's toolbar, in the same place in both
views). Front desk (`render`) is the whole day's ski board, programs.ski_day_board, the same board as the ski Day tab
on Program schedules and the ski program manager's Home: one day view, never a second layout. Check-in, where the
desk marks instructors and participants as they arrive, is part of that board, so it comes from there. Nothing here
shows on the TV boards.

What is remembered: the pick, in this browser's own cookie `rb_desk` (prefs.DESK_COOKIE: "1" or "0", never a name
or a staff id), with sign-in on too, since it is a view of the person's own Home and not a role; so the desk's
computer stays on Front desk. `?desk=1` or `?desk=0` in the address wins (only a new address counts, and it is what
the browser keeps next). A pick is kept in the session as well (`SAVED`): the browser's cookies are read once, when
the session starts, so after a pick the cookie Roundup can read is still the old one. Tests: tests/test_front_desk.py.
"""
from __future__ import annotations

from datetime import date

import streamlit as st

from .. import prefs, ui
from . import home, programs

PAGE = home.PAGE
DEPARTMENT = "Ski & Snowboard"
MY_DAY, FRONT_DESK = "My day", "Front desk"
KEY = "home_desk_view"         # the switch (Streamlit forgets it on a page that doesn't draw it)
SAVED = "_rb_desk_saved"       # the view picked in this session: True for Front desk, False for My day
ADDRESS = "_rb_desk_qp"        # the address's ?desk= last read, so only a new address counts
WRITE = "_rb_desk_write"       # the view to save in this browser's cookie, on the next switch drawn
ROW = "home_desk_row"
SWITCH_HELP = ("My day: your own lessons and To do. Front desk: the whole day's ski board, where you check "
               "instructors and participants in. This browser remembers your choice.")


def offered(ctx: ui.Context) -> bool:
    """A staff member on the staff list's Ski & Snowboard rows, not a volunteer: they get My day and Front desk."""
    sid = ctx.view.staff_id
    if ctx.view.role != "Staff member" or not sid:
        return False
    staff = ctx.snap.staff
    row = staff[staff["staff_id"] == sid]
    if row.empty:
        return False
    return (str(row.iloc[0].get("department") or "") == DEPARTMENT
            and str(row.iloc[0].get("role") or "").strip().lower() != "volunteer")


def _held() -> bool | None:
    """What this browser's cookie holds now: this session's pick, else the cookie read when the session started."""
    if SAVED in st.session_state:
        return bool(st.session_state[SAVED])
    return prefs.desk_parse(ui._cookie(prefs.DESK_COOKIE))


def _remember(on: bool) -> None:
    """Keep the view for this session, and save it in the browser's cookie when that holds something else."""
    if _held() is not on:
        st.session_state[WRITE] = on
    st.session_state[SAVED] = on


def chosen(ctx: ui.Context) -> str:
    """The view Home opens on: a new ?desk= in the address ("1" Front desk, "0" My day), else this session's pick,
    else this browser's rb_desk cookie, else My day."""
    asked = str(st.query_params.get("desk") or "").strip()
    if asked in ("0", "1") and asked != st.session_state.get(ADDRESS):
        st.session_state[ADDRESS] = asked
        _remember(asked == "1")
    on = _held()
    return FRONT_DESK if on else MY_DAY


def _picked() -> None:
    """The switch's callback: keep the pick (session and cookie) and put it in the address, as a link that opens
    this view; the address it writes never counts as a new one."""
    on = st.session_state.get(KEY) == FRONT_DESK
    _remember(on)
    value = "1" if on else "0"
    st.session_state[ADDRESS] = value
    st.query_params["desk"] = value


def switch(ctx: ui.Context) -> None:
    """"My day | Front desk", in its own row, in the same place in both views. Saves the cookie once, on the run
    after a change (a script at the end of the side menu, where it moves nothing)."""
    view = chosen(ctx)
    if st.session_state.get(KEY) != view:
        st.session_state[KEY] = view
    with st.container(key=ROW):
        st.segmented_control("Home shows", [MY_DAY, FRONT_DESK], key=KEY, required=True, on_change=_picked,
                             label_visibility="collapsed", help=SWITCH_HELP)
    if WRITE in st.session_state:
        st.sidebar.html(prefs.desk_cookie_script(bool(st.session_state.pop(WRITE))), unsafe_allow_javascript=True)


def with_switch(top):
    """My day's `top` hook (home._personal) with the switch drawn first: My day keeps its order and To do logic."""
    def hook(ctx: ui.Context, day: date, found) -> bool:
        switch(ctx)
        return top(ctx, day, found)
    return hook


def render(ctx: ui.Context) -> None:
    """Front desk: Home's toolbar, the switch, then the whole day's ski board, as the ski Day tab draws it. The
    toolbar reads exactly as My day's ("Today · Wednesday, December 23"), so it wraps the same way in both views and
    the switch under it never moves when it is clicked; the h1's spoken name is the view's ("Front desk: Today · …",
    as My day's is "My day: …"), and the switch shows which view is on. Opens on today, as Home does; the arrows look
    ahead or back."""
    day = ui.current_day(ctx)
    home._toolbar(ctx, day, title=FRONT_DESK)
    switch(ctx)
    with st.container(key=home.DAY_BOX):
        programs.ski_day_board(ctx, day, page=PAGE, key="desk")
    page = ui.PAGES.get("programs")
    if page is not None:
        st.page_link(page, label="Ski & Snowboard on Program schedules", icon=":material/arrow_forward:",
                     query_params={"cal": "ski", "tab": "week"})
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)  # a lesson on the board, and the strips' counts, open Details here
    ui.show_details(ctx, PAGE)
