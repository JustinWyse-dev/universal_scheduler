"""Draws Who could cover for one ski lesson or booking, for tests/test_ski_cover.py: the app's own context
(ui.context: the sidebar's "View as", the store and the plans), then, by ROUNDUP_SKI_COVER:

- details (the default): views/ski_cover.details for the lesson ROUNDUP_SKI_EVENT, shown on its own (fit), as
  ui.status_panel's ski hook calls it;
- panel: views/ski_cover.panel for that lesson, with no buttons;
- open_details: Details itself, opened on that lesson with ui.open_details (what a click on it does), so it goes
  through ui.status_panel and its ski hook;
- booking: views/ski_cover.panel for the Salesforce ski booking ROUNDUP_SKI_BOOKING (one not on the ski sheet).

The test points data/raw/ at an empty folder, picks sample mode and pins Utah's clock before it runs."""
import os

import streamlit as st

from roundup import ui
from roundup.views import ski_cover

PAGE = "ski-cover-test"

ctx = ui.context()
mode = os.environ.get("ROUNDUP_SKI_COVER", "details")
event_id = os.environ.get("ROUNDUP_SKI_EVENT", "")
if mode == "open_details":
    if not st.session_state.get("_ski_cover_opened"):
        st.session_state["_ski_cover_opened"] = True
        ui.open_details([event_id], PAGE, "")
    ui.show_details(ctx, PAGE)
elif mode == "booking":
    ski_cover.panel(ctx, ski_cover.spec_of_booking(ctx, os.environ.get("ROUNDUP_SKI_BOOKING", "")), None)
elif mode == "panel":
    ev = ctx.event(event_id)
    ski_cover.panel(ctx, ski_cover.spec_of(ctx, ev), ev)
else:
    ski_cover.details(ctx, ctx.event(event_id), "runner", fit=True)
