"""Every page opens without an error, for every "View as" role, in sample mode only.

The app runs headless through Streamlit's AppTest. data/raw/ is pointed at an empty folder first, so
these tests can never read real data even on a computer that has a snapshot.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C

RUNNER = str(Path(__file__).resolve().parent / "apps" / "page_runner.py")
# url_path -> the words its one h1 starts with
PAGES = {"home": "Home", "calendar": "Calendar", "programs": "Program schedules", "needs": "Open needs",
         "availability": "Booking",
         "sales": "Sales", "conflicts": "Conflicts", "staff": "Staff & hours", "resources": "Vehicles & rooms",
         "health": "About the data"}


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


def run_page(monkeypatch, page: str, role: str | None = None, query: dict | None = None) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=120)
    if role:
        at.session_state["view_role"] = role
    for k, v in (query or {}).items():
        at.query_params[k] = v
    at.run()
    return at


def errors(at: AppTest) -> list[str]:
    return [str(e.value)[:300] for e in at.exception]


def h1s(at: AppTest) -> list[str]:
    """The page's top-level headings, from st.title or ui.show_title's <h1>."""
    import re
    found = [t.value for t in at.title]
    for m in at.markdown:
        found += [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<h1[^>]*>(.*?)</h1>", m.value, flags=re.S)]
    return found


@pytest.mark.parametrize("page", PAGES)
def test_every_page_opens(monkeypatch, page):
    at = run_page(monkeypatch, page)
    assert errors(at) == []
    heads = h1s(at)
    assert len(heads) == 1 and heads[0].startswith(PAGES[page]), heads


@pytest.mark.parametrize("role", C.VIEW_ROLES)
@pytest.mark.parametrize("page", ["home", "programs", "needs", "conflicts"])
def test_every_role_opens_its_main_pages(monkeypatch, page, role):
    assert errors(run_page(monkeypatch, page, role)) == []


def _html(at: AppTest) -> str:
    return "".join(str(getattr(e, "proto", "")) for e in at.get("html"))


def test_tv_board_opens_on_its_own_address(monkeypatch):
    at = run_page(monkeypatch, "home", query={"board": "ski-tv", "day": "2026-12-12"})
    assert errors(at) == []
    page = _html(at)
    assert 'id=\\"rb-tv\\"' in page
    assert "Saturday, December 12" in page and "Sample data" in page
    assert not at.sidebar.selectbox  # no "View as" on the TV: nothing to click
    assert h1s(at) == []  # the board's own heading is inside it, not the app's page title


@pytest.mark.parametrize("page", ["home", "programs"])
def test_display_role_sees_only_the_board(monkeypatch, page):
    at = run_page(monkeypatch, page, C.DISPLAY_ROLE)
    assert errors(at) == []
    assert "Ski sheet as of" in _html(at)
    assert h1s(at) == []  # no page of the app, only the board
