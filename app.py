"""NAC Roundup: every NAC schedule in one place (read-only first draft).

Run locally:  .\\.venv\\Scripts\\streamlit.exe run app.py
"""
from __future__ import annotations

import streamlit as st

from roundup import config as C
from roundup import ui
from roundup.views import availability, calendar_view, conflicts, health, resources, staff, today

st.set_page_config(page_title=C.APP_NAME, page_icon=":material/calendar_month:", layout="wide",
                   initial_sidebar_state="expanded")
ui.inject_css()
ctx = ui.context()


def page_today():
    today.render(ctx)


def page_calendar():
    calendar_view.render(ctx)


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
pages = [
    st.Page(page_today, title="Today", icon=":material/today:", url_path="today", default=True),
    st.Page(page_calendar, title="Calendar", icon=":material/calendar_month:", url_path="calendar"),
    st.Page(page_availability, title="Find availability", icon=":material/event_available:", url_path="availability"),
    st.Page(page_conflicts, title=f"Conflicts ({n_conflicts})", icon=":material/report:", url_path="conflicts"),
    st.Page(page_staff, title="Staff & hours", icon=":material/badge:", url_path="staff"),
    st.Page(page_resources, title="Resources", icon=":material/directions_bus:", url_path="resources"),
    st.Page(page_health, title="Data health", icon=":material/monitor_heart:", url_path="health"),
]
nav = st.navigation(pages, position="sidebar")
ui.header(ctx)
nav.run()
ui.footer()
