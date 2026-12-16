"""NAC Roundup: every NAC schedule in one place (read-only first draft).

Run locally:  .\\.venv\\Scripts\\streamlit.exe run app.py
"""
from __future__ import annotations

import streamlit as st

from roundup import config as C
from roundup import ui
from roundup.views import (assign, availability, calendar_view, conflicts, health, home, my_schedule, needs,
                          prepare, programs, resources, sales, staff, tv)

# The pages are a menu across the top, so schedules get the whole width. The sidebar keeps only
# "View as", Accessibility & display and the data source, folded away until opened (» at the top left).
_icon = C.ROOT / C.ICON_PATH
st.set_page_config(page_title=C.APP_NAME, page_icon=str(_icon) if _icon.exists() else ":material/calendar_month:",
                   layout="wide", initial_sidebar_state="collapsed")


def page_home():
    home.render(ctx)


def page_calendar():
    calendar_view.render(ctx)


def page_programs():
    programs.render(ctx)


def page_needs():
    needs.render(ctx)


def page_my():
    my_schedule.render(ctx)


def page_assign():
    assign.render(ctx)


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


def make_pages(n_conflicts: int) -> dict[str, st.Page]:
    # url_path values are kept stable: ui.PAGE_PATHS (dark mode) and links use them.
    return {
        "home": st.Page(page_home, title="Home", icon=":material/home:", url_path="home", default=True),
        "calendar": st.Page(page_calendar, title="Calendar", icon=":material/calendar_month:", url_path="calendar"),
        "programs": st.Page(page_programs, title="Program schedules", icon=":material/view_timeline:",
                            url_path="programs"),
        "needs": st.Page(page_needs, title="Open needs", icon=":material/person_search:", url_path="needs"),
        "my": st.Page(page_my, title="My schedule", icon=":material/person:", url_path="my"),
        "assign": st.Page(page_assign, title="Assignments", icon=":material/assignment_ind:", url_path="assign"),
        "prepare": st.Page(page_prepare, title="Prepare files", icon=":material/upload_file:", url_path="prepare"),
        "availability": st.Page(page_availability, title="Booking", icon=":material/event_available:",
                                url_path="availability"),
        "sales": st.Page(page_sales, title="Sales", icon=":material/storefront:", url_path="sales"),
        "conflicts": st.Page(page_conflicts, title=f"Conflicts ({n_conflicts})" if n_conflicts else "Conflicts",
                             icon=":material/report:", url_path="conflicts"),
        "staff": st.Page(page_staff, title="Staff & hours", icon=":material/badge:", url_path="staff"),
        "resources": st.Page(page_resources, title="Vehicles & rooms", icon=":material/directions_bus:",
                             url_path="resources"),
        "health": st.Page(page_health, title="About the data", icon=":material/info:", url_path="health"),
    }


# The TV upstairs (?board=ski-tv): only the board. No menus, no sidebar, nothing to click.
if st.query_params.get("board") == "ski-tv":
    st.navigation(list(make_pages(0).values()), position="hidden")
    tv.render(ui.default_mode(), kiosk=True)
    st.stop()

ui.brand_bar()  # NAC's logo in a navy bar across the top, as on nationalabilitycenter.org
ui.inject_css()
ctx = ui.context()
pages = make_pages(len(ui.active_violations(ctx)))
ui.PAGES.update(pages)
if ctx.view.role == C.DISPLAY_ROLE:
    # The display role sees the TV board and nothing else ("View as" stays in the sidebar for the demo).
    st.navigation(list(pages.values()), position="hidden")
    tv.render(ctx.snap.mode, kiosk=False)
    st.stop()
nav = st.navigation({
    "Schedules": [pages["home"], pages["calendar"], pages["programs"], pages["my"], pages["needs"]],
    "Plan & check": [pages["assign"], pages["availability"], pages["sales"], pages["conflicts"], pages["staff"],
                     pages["resources"], pages["prepare"]],
    "Help": [pages["health"]],
}, position="top")
# Each browser tab says which page it shows ("Conflicts (7) · NAC Roundup"), not only the app's name.
st.set_page_config(page_title=f"{nav.title} · {C.APP_NAME}")
ui.header(ctx)
ui.attention_strip(ctx, nav.url_path)
nav.run()
ui.footer()
