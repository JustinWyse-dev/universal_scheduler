"""Runs app.py with one page picked, for tests/test_pages.py (Streamlit's AppTest can't follow
st.navigation to a page that is a function). The page is ROUNDUP_TEST_PAGE, a url_path."""
import os
import runpy
from pathlib import Path

import streamlit as st

_navigation = st.navigation


def _pick(pages, *args, **kwargs):
    nav = _navigation(pages, *args, **kwargs)
    want = os.environ.get("ROUNDUP_TEST_PAGE", "")
    if want == "home":
        want = ""  # Home is the first page, served at "/"; the "/home" page only sends you there
    flat = [p for group in pages.values() for p in group] if isinstance(pages, dict) else list(pages)
    for page in flat:
        if page.url_path == want:
            nav._can_be_called = False
            page._can_be_called = True  # what st.navigation would do if the browser had asked for it
            return page
    return nav


st.navigation = _pick
try:
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "app.py"), run_name="__main__")
finally:
    st.navigation = _navigation
