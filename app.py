"""NAC Roundup: every NAC schedule in one place (read-only first draft).

Run locally:  .\\.venv\\Scripts\\streamlit.exe run app.py
"""
from __future__ import annotations

import streamlit as st

from roundup import config as C
from roundup import ui
from roundup.views import availability, calendar_view, conflicts, health, home, programs, resources, staff

st.set_page_config(page_title=C.APP_NAME, page_icon=":material/calendar_month:", layout="wide",
                   initial_sidebar_state="auto")  # open on computers, folded away on phones
ui.inject_css()
ctx = ui.context()


def page_home():
    home.render(ctx)


def page_calendar():
    calendar_view.render(ctx)


def page_programs():
    programs.render(ctx)


def page_availability():
    availability.render(ctx)


def page_conflicts():
    conflicts.render(ctx)


def page_staff():
    staff.render(ctx)


def page_resources():
    resources.render(ctx)


def page_health():
    health.render(ctx)


n_conflicts = len(ui.active_violations(ctx))
# url_path values are kept stable: ui.PAGE_PATHS (dark mode) and links use them.
pages = {
    "home": st.Page(page_home, title="Home", icon=":material/home:", url_path="home", default=True),
    "calendar": st.Page(page_calendar, title="Calendar", icon=":material/calendar_month:", url_path="calendar"),
    "programs": st.Page(page_programs, title="Program schedules", icon=":material/view_timeline:",
                        url_path="programs"),
    "availability": st.Page(page_availability, title="Find a time", icon=":material/event_available:",
                            url_path="availability"),
    "conflicts": st.Page(page_conflicts, title=f"Conflicts ({n_conflicts})" if n_conflicts else "Conflicts",
                         icon=":material/report:", url_path="conflicts"),
    "staff": st.Page(page_staff, title="Staff & hours", icon=":material/badge:", url_path="staff"),
    "resources": st.Page(page_resources, title="Vehicles & rooms", icon=":material/directions_bus:",
                         url_path="resources"),
    "health": st.Page(page_health, title="About the data", icon=":material/info:", url_path="health"),
}
ui.PAGES.update(pages)
nav = st.navigation({
    "Schedules": [pages["home"], pages["calendar"], pages["programs"]],
    "Plan & check": [pages["availability"], pages["conflicts"], pages["staff"], pages["resources"]],
    "Help": [pages["health"]],
}, position="sidebar")
ui.header(ctx)
nav.run()
ui.footer()
