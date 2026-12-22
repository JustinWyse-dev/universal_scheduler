"""People's pages and privacy: a page a role never needs stays closed to it, whatever the address says (app.py,
page_closed), and Staff & hours lists staff only, with volunteers counted in one line (views/staff.py).

Sample mode only: data/raw/ is pointed at an empty folder first, so these tests never read real data. The app
runs headless through Streamlit's AppTest, with tests/apps/page_runner.py picking the page (as in
tests/test_pages.py). Names are the sample's own, all invented.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import ui

ROOT = Path(__file__).resolve().parents[1]
RUNNER = str(ROOT / "tests" / "apps" / "page_runner.py")
CLOSED = "This page is for "
HOME = "Your shifts, and any shift offered to you, are on Home."
# Each page's one h1 (as tests/test_pages.py has them).
NAMES = {"home": "Home", "find": "Find", "calendar": "Calendar", "programs": "Program schedules",
         "needs": "Open needs", "my": "My schedule", "my-availability": "My availability",
         "team": "Team availability", "assign": "Assignments", "prepare": "Prepare files", "availability": "Booking",
         "sales": "Sales", "conflicts": "Conflicts", "staff": "Staff & hours", "resources": "Vehicles & rooms",
         "health": "About the data", "ski-instructor": "Ski lessons"}


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)


def visit(monkeypatch, page: str, role: str, at: AppTest | None = None, **state) -> AppTest:
    """Open a page as a "View as" role: a new browser, or the same one again (at)."""
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = at or AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = role
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def errors(at: AppTest) -> list[str]:
    return [str(e.value)[:300] for e in at.exception]


def h1s(at: AppTest) -> list[str]:
    """The page's top-level headings, from st.title or an <h1> of its own."""
    found = [t.value for t in at.title]
    for m in at.markdown:
        found += [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<h1[^>]*>(.*?)</h1>", m.value, flags=re.S)]
    return found


def texts(at: AppTest) -> str:
    return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])


def home_links(at: AppTest) -> list[str]:
    return [str(link.proto.label) for link in at.main.get("page_link")]


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", sorted(ui.MENU_HIDE))
def test_a_page_a_role_never_needs_stays_closed(monkeypatch, role):
    """Every page left out of a role's menu (ui.MENU_HIDE) says who it is for and the way Home, and draws
    nothing of itself, even with its address typed in."""
    at = None
    for page in sorted(ui.MENU_HIDE[role]):
        at = visit(monkeypatch, page, role, at)
        assert errors(at) == [], (role, page)
        assert h1s(at) == [NAMES[page]], (role, page)
        said = texts(at)
        assert CLOSED in said and HOME in said, (role, page)
        assert home_links(at) == ["Go to Home"], (role, page)
        # Nothing of the page itself: no table, chart, tabs, figures, picker or button of its own.
        main = at.main
        assert not (main.dataframe or main.get("vega_lite_chart") or main.tabs or main.metric or main.selectbox
                    or main.multiselect or main.button or main.expander), (role, page)


@pytest.mark.parametrize("role,page,who", [
    ("Staff member", "staff", "leadership and program managers"),
    ("Staff member", "sales", "leadership and the group reservations team"),
    ("Staff member", "prepare", "the volunteer team"),
    ("Volunteer", "calendar", "NAC staff"),
    ("Volunteer", "conflicts", "leadership, program managers and the lodge and operations team"),
])
def test_a_closed_page_says_who_it_is_for(monkeypatch, role, page, who):
    at = visit(monkeypatch, page, role)
    assert errors(at) == []
    assert f"{CLOSED}{who}." in texts(at)


@pytest.mark.parametrize("role,pages", [
    ("Volunteer", ["find", "programs", "health"]),
    ("Staff member", ["find", "calendar", "resources"]),
])
def test_the_pages_a_role_may_open_stay_open(monkeypatch, role, pages):
    """Only the deny-list closes a page: Find, and every page not on it, opens as before."""
    at = None
    for page in pages:
        at = visit(monkeypatch, page, role, at)
        assert errors(at) == [], (role, page)
        assert CLOSED not in texts(at), (role, page)
        heads = h1s(at)
        assert heads and NAMES[page] in heads[0], (role, page, heads)


def test_the_gate_follows_view_as(monkeypatch):
    """The same browser, picking another role under "View as": the page opens for a role that may see it."""
    at = visit(monkeypatch, "staff", "Staff member")
    assert CLOSED in texts(at) and not at.main.dataframe
    at = visit(monkeypatch, "staff", "Program manager", at)
    assert errors(at) == []
    assert CLOSED not in texts(at) and at.main.dataframe


def test_no_menu_leads_to_a_closed_page():
    """A role's own menu never lists a page closed to it, and Home, Find and About the data are open to all."""
    for role, hidden in ui.MENU_HIDE.items():
        mine = {k for _, keys in ui.MENUS[role] for k in keys}
        assert not mine & hidden, role
        assert not {"home", "find", "health"} & hidden, role
        assert not set(ui.menu_for(role)[1]) & hidden, role  # nor does its "More pages"


# ---------------------------------------------------------------------------
# Staff & hours: staff only
# ---------------------------------------------------------------------------
def _volunteers(week: date) -> tuple[list[str], int]:
    """The sample's volunteers, and how many of them have time on the shared calendars that week."""
    from roundup import data, rules
    snap = data.load_snapshot("sample")
    vols = snap.staff[snap.staff["role"] == "volunteer"]
    busy = rules.staff_week_summary(snap.events, vols, [week])
    return list(vols["name"]), int((busy["hours"] > 0).sum())


def _chart_names(at: AppTest) -> set[str]:
    """The names in the hours chart's data (each Altair chart carries its rows as Arrow tables)."""
    import pyarrow as pa
    found: set[str] = set()
    for chart in at.main.get("vega_lite_chart"):
        for dataset in chart.proto.datasets:
            table = pa.ipc.open_stream(dataset.data.data).read_all()
            if "name" in table.column_names:
                found |= set(table.column("name").to_pylist())
    return found


def test_staff_and_hours_lists_staff_only_and_counts_the_volunteers(monkeypatch):
    week = date(2026, 12, 7)
    names, busy = _volunteers(week)
    assert names and busy > 1  # the sample's volunteers are on the ski sheet that week
    at = visit(monkeypatch, "staff", "Leadership", staff_week=week)
    assert errors(at) == []
    [table] = at.main.dataframe
    shown = set(table.value["Name"])
    assert shown and not shown & set(names)
    assert "Salaried / volunteer" not in set(table.value["Pay"]) and "Salaried" in set(table.value["Pay"])
    assert "volunteer" not in at.multiselect(key="staff_role").options
    assert not set(at.selectbox(key="staff_person").options) & set(names)
    charted = _chart_names(at)
    assert charted and not charted & set(names)
    said = texts(at)
    assert not any(n in said for n in names)
    assert f"Volunteers aren't listed here. {busy} have time on the shared calendars in the week of Dec 7." in said


def test_the_volunteers_line_counts_in_real_plurals():
    from roundup.views import staff as page
    wk = date(2026, 12, 14)
    assert page._volunteers_line(1, wk) == ("Volunteers aren't listed here. 1 has time on the shared calendars in "
                                            "the week of Dec 14.")
    assert "2 have time" in page._volunteers_line(2, wk)


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def test_app_py_says_nothing_of_a_demo():
    """Roundup is a real tool: app.py's words (comments included) never call it a demo. Names of settings such
    as ROUNDUP_DEMO_RESET_CODE keep theirs."""
    text = re.sub(r"\w*_\w*", "", (ROOT / "app.py").read_text(encoding="utf-8"))
    assert "demo" not in text.lower()


def test_the_week_picker_says_the_week_short_enough_to_fit():
    """Staff & hours' Week picker: "Dec 14 – 20" (the label says Week), "Dec 28 – Jan 3" across a month, and
    "(partial)" for a week the data doesn't cover whole: "Week of Dec 14 – Dec 20" was cut at extra-large text."""
    from datetime import date
    from roundup.views import staff as page
    assert page._week_label(date(2026, 12, 14), {date(2026, 12, 14)}) == "Dec 14 – 20"
    assert page._week_label(date(2026, 12, 28), {date(2026, 12, 28)}) == "Dec 28 – Jan 3"
    assert page._week_label(date(2027, 1, 11), set()) == "Jan 11 – 17 (partial)"
