"""NAC Roundup: every NAC schedule in one place (read-only first draft).

Run locally:  .\\.venv\\Scripts\\streamlit.exe run app.py
"""
from __future__ import annotations

import streamlit as st

from roundup import code_reload

# A push to the live copy changes the files under the running app. Load all of the new code at once,
# even when nobody had the app open as it changed (roundup/code_reload.py says why that matters).
code_reload.drop_stale_modules()

from roundup import auth, avail, barncat  # noqa: E402
from roundup import config as C  # noqa: E402
from roundup import help as page_help  # noqa: E402  (the alias keeps Python's own help() in reach)
from roundup import ui  # noqa: E402
from roundup.views import (assignments, availability, calendar_view, callout, conflicts, health, home,
                          my_availability, my_schedule, needs, prepare, programs, resources, sales, staff,
                          team_availability, tv)
from roundup.views import search as find  # noqa: E402
from roundup.views import ski_instructor  # noqa: E402

# The page menu is in the sidebar, tailored to the role (ui.page_menu): open beside the page on a computer,
# folded away behind the menu button on a phone. Under it: "View as", Accessibility & display, the data source.
_icon = C.ROOT / C.ICON_PATH
st.set_page_config(page_title=C.APP_NAME, page_icon=str(_icon) if _icon.exists() else ":material/calendar_month:",
                   layout="wide", initial_sidebar_state="auto")
# On a deployed copy (the public sample copy, or NAC's server with sign-in on) an error shows a plain message, never
# its details, from the first run on: the header and the sidebar too, not only the page. Never in a test.
page_help.quiet_errors_when_deployed()


def page_home():
    home.render(ctx)


def page_calendar():
    calendar_view.render(ctx)


def page_programs():
    programs.render(ctx)


def page_ski_instructor():
    ski_instructor.render(ctx)


def page_needs():
    needs.render(ctx)


def page_callout():
    callout.render(ctx)


def page_my():
    my_schedule.render(ctx)


def page_my_availability():
    my_availability.render(ctx)


def page_team():
    team_availability.render(ctx)


def page_assign():
    assignments.render(ctx)


def page_prepare():
    prepare.render(ctx)


def page_availability():
    availability.render(ctx)


def page_sales():
    sales.render(ctx)


def page_conflicts():
    conflicts.render(ctx)


def page_staff():
    staff.render(ctx)


def page_resources():
    resources.render(ctx)


def page_health():
    health.render(ctx)


def page_home_address():
    # Home is the app's first page, so it lives at "/" and "/home" would be no page at all ("Page not found").
    # This hidden page keeps that address working for typed links and old bookmarks: it opens Home.
    st.switch_page(pages["home"])


# Who a page is for, as a closed page says it (page_closed): the roles whose own menu has it (ui.MENUS).
FOR_WHOM = {"Leadership": "leadership", "Program manager": "program managers",
            "Volunteer team": "the volunteer team", "Lodge & operations": "the lodge and operations team",
            "Group reservations": "the group reservations team"}


# Pages only a role with a right of its own may use (store.RIGHTS), besides the ones ui.MENU_HIDE leaves out:
# closed to every other role, and in no menu of theirs. Someone called out marks people out and assigns cover.
NEEDS_RIGHT = {"callout": "assignments"}


def page_closed(key: str) -> None:
    """A page this role never needs (ui.MENU_HIDE, or NEEDS_RIGHT without the right), opened from an old link or
    a typed address. It stays closed: it says who the page is for and the way Home, and draws nothing of the page
    itself."""
    name = pages[key].title.split(" (")[0]  # without the menu's count, as in "Conflicts (3)"
    roles = [r for r, sections in ui.MENUS.items() if any(key in keys for _, keys in sections)]
    words = [FOR_WHOM.get(r, r) for r in roles]
    if "Staff member" in roles:
        who = "NAC staff"
    elif not words:
        who = "the people who plan schedules"
    else:
        who = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
    st.title(name, anchor=False)
    page_help.empty(f"This page is for {who}.", "Your shifts, and any shift offered to you, are on Home.",
                    cat="page_closed")
    st.page_link(pages["home"], label="Go to Home", icon=":material/home:")


def make_pages(n_conflicts: int, n_approvals: int = 0) -> dict[str, st.Page]:
    # url_path values are kept stable: ui.PAGE_PATHS (dark mode) and links use them. The counts in the menu:
    # conflicts that need a decision, and availability waiting for this role's yes (avail.to_approve).
    return {
        # Served at "/". Streamlit still reserves a default page's url_path without serving it there, so
        # Home's is a name nobody types, and "/home" belongs to "home-address" below, which opens Home.
        "home": st.Page(page_home, title="Home", icon=":material/home:", url_path="start", default=True),
        "calendar": st.Page(page_calendar, title="Calendar", icon=":material/calendar_month:", url_path="calendar"),
        "programs": st.Page(page_programs, title="Program schedules", icon=":material/view_timeline:",
                            url_path="programs"),
        "ski-instructor": st.Page(page_ski_instructor, title="Ski lessons", icon=":material/downhill_skiing:",
                                  url_path="ski-instructor"),
        "needs": st.Page(page_needs, title="Open needs", icon=":material/person_search:", url_path="needs"),
        "callout": st.Page(page_callout, title="Someone called out", icon=":material/person_off:",
                           url_path="callout"),
        "my": st.Page(page_my, title="My schedule", icon=":material/person:", url_path="my"),
        "my-availability": st.Page(page_my_availability, title="My availability", icon=":material/event_available:",
                                   url_path="my-availability"),
        "team": st.Page(page_team, title=f"Team availability ({n_approvals})" if n_approvals else "Team availability",
                        icon=":material/groups:", url_path="team"),
        "assign": st.Page(page_assign, title="Assignments", icon=":material/assignment_ind:", url_path="assign"),
        "prepare": st.Page(page_prepare, title="Prepare files", icon=":material/upload_file:", url_path="prepare"),
        "availability": st.Page(page_availability, title="Booking", icon=":material/event_upcoming:",
                                url_path="availability"),
        "sales": st.Page(page_sales, title="Sales", icon=":material/storefront:", url_path="sales"),
        "conflicts": st.Page(page_conflicts, title=f"Conflicts ({n_conflicts})" if n_conflicts else "Conflicts",
                             icon=":material/report:", url_path="conflicts"),
        "staff": st.Page(page_staff, title="Staff & hours", icon=":material/badge:", url_path="staff"),
        "resources": st.Page(page_resources, title="Vehicles & rooms", icon=":material/directions_bus:",
                             url_path="resources"),
        "health": st.Page(page_health, title="About the data", icon=":material/info:", url_path="health"),
        "find": st.Page(lambda: find.render(ctx), title="Find", icon=":material/search:", url_path="find"),
        # Not in any menu (ui.MORE_ORDER lists the pages a menu shows): "/home" opens Home.
        "home-address": st.Page(page_home_address, title="Home", icon=":material/home:", url_path="home"),
    }


# The TV boards: only the board, no menus, no sidebar, nothing to click. ?board=ski-tv is the TV upstairs
# (the ski sheet); ?board=tv is every program for the lobby, or the ones in &programs=equestrian,rec.
_board = st.query_params.get("board")
if _board in ("ski-tv", "tv"):
    st.navigation(list(make_pages(0).values()), position="hidden")
    # With sign-in on, the board's address asks what every page asks (ui.context, which the board comes before):
    # nobody signed in, or no Roundup role, sees no board, no name and no count. Any Roundup role sees it.
    _user = auth.current_user()
    _refusal = auth.board_refusal(_user, C.ADMIN_VIEW_AS)
    if _refusal:
        # In Roundup's own frame (the navy bar with NAC's logo, Roundup's fonts and colors), as on every page.
        ui.inject_css()
        ui.brand_bar()
        st.title(C.APP_NAME, anchor=False)
        st.error(_refusal, icon=":material/lock:")
    else:
        tv.render(ui.default_mode(), kiosk=True, ski=_board == "ski-tv",
                  departments=ui.programs_from_slugs(st.query_params.get("programs", "")) if _board == "tv" else None)
    if _user is not None and C.ADMIN_VIEW_AS:
        # Whom this page was opened for, as every signed-in page says it (a one-way tag, never a name or address):
        # an admin's tab left open in this browser reloads when someone else opens the board here. Last, so it
        # moves nothing on the screen.
        st.html(auth.announce_script(auth.signin_key(_user)), unsafe_allow_javascript=True)
    st.stop()

# The page's frame first, so the top bar and the sidebar arrive already in place (nothing jumps on a reload).
ui.inject_css()
ui.brand_bar()  # NAC's logo in a navy bar across the top, as on nationalabilitycenter.org
# The page menu goes above "View as", once the role is known. Until it is drawn, what's under it waits out of
# sight (its key, in ui._frame_css), so "View as" never jumps down when the menu arrives.
menu_box = st.sidebar.container(key="rb_menu_box")
ctx = ui.context()
# The same counts as the Conflicts page's bottom line, and as To do, Team availability and Assignments.
pages = make_pages(ui.decisions_due(ctx), avail.to_approve(avail.waiting_for(ctx)) if ctx.can("approve") else 0)
ui.PAGES.update(pages)
if ctx.view.role == C.DISPLAY_ROLE:
    # The display role sees the TV board, for every program (My programs is a program manager's), and nothing
    # else. "View as" stays in the sidebar, so whoever may pick a role can switch back.
    st.navigation(list(pages.values()), position="hidden")
    tv.render(ctx.snap.mode, kiosk=False, departments=ctx.view.departments or None)
    st.stop()
# Every page is registered, so a link or a typed address finds it; the menu in the sidebar shows each role
# its own pages first and the rest under "More pages". A page a role never needs (ui.MENU_HIDE) stays
# closed to it, whatever the address says.
nav = st.navigation(list(pages.values()), position="hidden")
# ?view=ski-instructor (the address the ski instructors are given) opens Ski lessons. Here, after ui.context, so it
# asks what every page asks (with sign-in on: who is signed in, and their role); never with the TV boards above.
# &me= (whose My days) goes along in sample mode with sign-in off only.
if st.query_params.get("view") == "ski-instructor" and nav.url_path != pages["ski-instructor"].url_path:
    _me_ok = ctx.snap.mode == "sample" and auth.auth_mode() != auth.AZURE
    st.switch_page(pages["ski-instructor"], query_params={k: v for k, v in st.query_params.items()
                                                          if k != "view" and (k != "me" or _me_ok)})
shut = {k for k, right in NEEDS_RIGHT.items() if not ctx.can(right)}
ui.page_menu(menu_box, ctx, {k: p for k, p in pages.items() if k not in shut}, nav.url_path)
# Each browser tab says which page it shows ("Conflicts (7) · NAC Roundup"), not only the app's name.
st.set_page_config(page_title=f"{nav.title} · {C.APP_NAME}")
ui.header(ctx)
# A new run: one barn cat at most, never on Prepare files (roundup/barncat.py). It takes the page's key in pages.
barncat.start(next((k for k, p in pages.items() if p.url_path == nav.url_path), ""))
hidden = ui.MENU_HIDE.get(ctx.view.role, set()) | shut
closed = next((k for k in hidden if k in pages and pages[k].url_path == nav.url_path), "")
if closed:
    page_closed(closed)
    ui.footer()
    st.stop()
ui.attention_strip(ctx, nav.url_path)
# The page picked in the menu. If it breaks, the person sees "This page couldn't load. Your work is saved."
# with Go to Home and Try again, and the details go to the log (roundup/help.py).
page_help.run_page(nav)
ui.footer()
