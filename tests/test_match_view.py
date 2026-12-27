""""Does it match?" (views/match_view.py): one tab per program, each difference with its next step in words.
Recreation and Adventure compare Salesforce with the Adventure Schedule (reconcile.compare), Equestrian the session
sheet with Outlook and GoMeddo (eqsync). Invented data only: made-up bookings here, and the committed sample with
data/raw/ pointed at an empty folder and the clock pinned. Bookings are found by what they are, never by counts of the
whole sample."""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import calendars, data, eqsync, reconcile
from roundup import config as C
from roundup.views import match_view, programs

from .conftest import WED, ev, events
from .test_pages import errors, run_page

NOW = datetime(2026, 12, 15, 9, 0)  # Tue Dec 15, 2026: inside the sample's copy; its session sheet ends Sat Dec 19
FIRST, LAST = date(2026, 12, 7), date(2026, 12, 13)


def _cal(title, start, end, **kw):
    return ev(title, start=start, end=end, calendar="Adventure Schedule", event_type="session", **kw)


def _sf(title, start, end, booked=3, **kw):
    return ev(title, start=start, end=end, source="portal", event_type="offering", calendar="Salesforce",
              program_code=kw.pop("code", "IC"), booked=booked, capacity=8, **kw)


def _rec_week() -> pd.DataFrame:
    """A Recreation week with one of each: the same, times differ, only on the calendar, only in Salesforce."""
    return calendars.assign(events(
        _cal("IC - Winter Session", f"{WED} 15:30", f"{WED} 17:00", event_id="cal-same"),
        _sf("Indoor Climbing - Winter Session", f"{WED} 15:30", f"{WED} 17:00", event_id="sf-same"),
        _cal("PB - Winter Session", "2026-12-10 10:00", "2026-12-10 11:30", event_id="cal-late"),
        _sf("Pickleball - Winter Session", "2026-12-10 10:30", "2026-12-10 11:30", code="PB", event_id="sf-late"),
        _cal("AR - Winter Session", "2026-12-11 15:30", "2026-12-11 17:00", event_id="cal-only"),
        _sf("Cycling - Winter Session", "2026-12-11 09:00", "2026-12-11 10:30", code="CY", event_id="sf-only"),
    ))


def _ctx(evs: pd.DataFrame, role: str = "Leadership") -> SimpleNamespace:
    return SimpleNamespace(snap=SimpleNamespace(events=evs, resources=None), view=SimpleNamespace(role=role),
                           events=evs, by_id={e["event_id"]: e for e in evs.to_dict("records")})


# ---------------------------------------------------------------------------
# a. Recreation: a time difference asks Salesforce's admin; a session sold nowhere checks with Group reservations
# ---------------------------------------------------------------------------
def test_reconcile_compare_pairs_each_class_and_says_how_it_differs():
    found = reconcile.compare(_rec_week(), (FIRST, LAST))
    got = dict(zip(found["status"], found["event_id"]))
    assert got == {reconcile.SAME: "cal-same", reconcile.TIMES_DIFFER: "cal-late",
                   reconcile.CAL_ONLY: "cal-only", reconcile.SF_ONLY: "sf-only"}
    assert list(found["start"]) == sorted(found["start"])  # soonest first
    assert reconcile.NEXT_STEP == {reconcile.TIMES_DIFFER: "Ask Salesforce's admin",
                                   reconcile.CAL_ONLY: "check with Group reservations",
                                   reconcile.SF_ONLY: "add it to the calendar"}
    # build's own lists are as they were (Conflicts and the tests that read them)
    assert set(reconcile.build(_rec_week())["event_id"]) == {"cal-only", "sf-only"}


def test_two_offerings_sold_for_one_session_both_match_it():
    df = calendars.assign(events(
        _cal("IC - Winter Session", f"{WED} 15:30", f"{WED} 17:00", event_id="cal"),
        _sf("Indoor Climbing - Ages 8-12", f"{WED} 15:30", f"{WED} 17:00", event_id="sf-a"),
        _sf("Indoor Climbing - Ages 13+", f"{WED} 15:30", f"{WED} 17:00", event_id="sf-b")))
    found = reconcile.compare(df)
    assert list(found["status"]) == [reconcile.SAME, reconcile.SAME]


def test_recreations_rows_say_each_difference_and_its_next_step():
    rows = match_view.salesforce_rows(_ctx(_rec_week()), "rec", FIRST, LAST)
    said = [html.unescape(re.sub(r"<[^>]+>", "", match_view.row_html(r))).replace("\u00a0", " ").replace("\u2060", "")
            for r in rows if r.differs]
    assert said == [
        "ⓘ Times differ: Pickleball · Winter Session · Thu Dec 10 · Salesforce says 10:30 AM, the calendar 10:00 AM "
        "· Ask Salesforce's admin",
        "ⓘ Only in Salesforce: Cycling - Winter Session · Fri Dec 11, 9:00 AM · 3 people signed up, not on the "
        "calendar · add it to the calendar",
        "ⓘ Only on the calendar: Archery · Winter Session · Fri Dec 11, 3:30 PM · sold nowhere "
        "· check with Group reservations"]
    assert "⚠" not in " ".join(said)  # a difference is a check, never a conflict
    assert match_view.count_words(rows) == "3 differences · 1 booking matches"
    # Each row's booking opens Details
    assert all('data-rb-open' in match_view.row_html(r) for r in rows)
    # Another program's list holds none of them
    assert match_view.salesforce_rows(_ctx(_rec_week()), "adventure", FIRST, LAST) == []


def test_the_heading_names_what_is_compared_and_the_week():
    assert match_view.heading("rec", date(2026, 12, 21), date(2026, 12, 27)) == \
        "Does it match? Salesforce and the calendar, Mon Dec 21 – Sun Dec 27"
    assert match_view.count_words([]) == "Everything matches: 0 bookings"


@pytest.fixture
def page(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: NOW.date())
    return lambda role="Leadership", **query: run_page(monkeypatch, "programs", role, query)


def _said(at) -> str:
    words = " ".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [b.label for b in at.button]
                     + [i.value for i in at.info] + [e.label for e in at.expander])
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", words)).replace("\u00a0", " ").replace("\u2060", ""))


def test_recreations_board_has_a_does_it_match_tab_for_the_roles_that_plan(page):
    at = page(cal="rec", tab="does-it-match", day="2026-12-08")
    assert errors(at) == []
    assert [t.label for t in at.tabs][:2] == ["Week", "Does it match?"]
    said = _said(at)
    assert "Does it match? Salesforce and the calendar, Mon Dec 7 – Sun Dec 13" in said
    # The sample plants one class only in Salesforce and one session only on the calendar (reconcile.build)
    assert "Only in Salesforce:" in said and "add it to the calendar" in said
    assert "Only on the calendar:" in said and "check with Group reservations" in said
    assert re.search(r"Show the \d+ that match", said)
    # A staff member gets the week only
    at = page("Staff member", cal="rec")
    assert errors(at) == []
    assert "Does it match?" not in [t.label for t in at.tabs]


# ---------------------------------------------------------------------------
# b. Equestrian: Only in Outlook with its next step; the matches folded; GoMeddo's needs-work folded
# ---------------------------------------------------------------------------
def test_equestrians_tab_lists_only_in_outlook_with_its_next_step_and_folds_the_matches(page):
    # The sample's barn visit is on Outlook's calendar only, in the week of Dec 14
    at = page(cal="equestrian", tab="does-it-match", day="2026-12-15")
    assert errors(at) == []
    assert at.session_state["prog_tab_equestrian"] == "Does it match?"
    said = _said(at)
    assert "Does it match? The session sheet, Outlook and GoMeddo, Mon Dec 14 – Sun Dec 20" in said
    assert "Only in Outlook: Sample Youth League barn visit" in said
    assert eqsync.NEXT_STEP["only in Outlook"] in said
    # The week of Dec 7: a time the sheet and Outlook give differently, and the sheet's own time first
    said = _said(page(cal="equestrian", tab="does-it-match", day="2026-12-08"))
    assert "Times differ:" in said and "the sheet says 1:15 PM, Outlook 1:00 PM" in said
    assert eqsync.NEXT_STEP["times differ"] in said
    assert re.search(r"Show the \d+ that match", said)
    assert re.search(r"Needs work in GoMeddo \(\d+\)", said)
    rows = [m.value for m in at.markdown if "rb-match" in m.value]
    assert rows and not any("⚠" in r for r in rows)  # checks, never conflicts
    labels = {e.label for e in at.expander}
    assert any(label.startswith("Show the ") for label in labels)


def test_gomeddo_kinds_and_next_steps():
    assert eqsync.gomeddo_kind("same", "Ready", "") == "same"
    assert eqsync.gomeddo_kind("same", "Ready", "GoMeddo says Pat Example") == "instructor differs"
    assert eqsync.gomeddo_kind("only in GoMeddo", "Open", "") == "open slot"
    assert eqsync.gomeddo_kind("only in GoMeddo", "Ready", "") == "only in GoMeddo"
    assert eqsync.GOMEDDO_NEXT_STEP["times differ"] == "Ask Salesforce's admin"
    assert eqsync.NEXT_STEP["only in Outlook"] == "add it to the sheet, or take it off the calendar"
    # GoMeddo's "needs work" is a need, never a conflict's mark
    assert eqsync.READINESS["Needs work"][0] == "!"


# ---------------------------------------------------------------------------
# c. Equestrian's five tabs, in order; the old comparison addresses open Does it match?
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("old", ["sheet-and-outlook", "sheet-and-gomeddo"])
def test_equestrians_five_tabs_and_the_old_addresses(page, old):
    at = page(cal="equestrian", tab=old, day="2026-12-08")
    assert errors(at) == []
    assert [t.label for t in at.tabs][:5] == list(programs.EQ_TABS) == \
        ["Day sheet", "Week", "Horses", "Volunteer spots", "Does it match?"]
    assert at.session_state["prog_tab_equestrian"] == "Does it match?"
    assert at.query_params["tab"] in ("does-it-match", ["does-it-match"])


# ---------------------------------------------------------------------------
# g. A wrong ?cal= says so, in Home's words, and offers the program it most likely meant
# ---------------------------------------------------------------------------
def test_a_wrong_program_address_says_so_and_offers_the_closest(page):
    at = page(cal="eq")
    assert errors(at) == []
    said = _said(at)
    shown = calendars.label(at.session_state["prog_cal"])
    assert f"No program called “eq”: showing {shown}." in said
    [near] = [b for b in at.button if b.key == "prog_cal_near"]
    assert near.label == "Did you mean Equestrian?"
    near.click().run()
    assert errors(at) == []
    assert at.session_state["prog_cal"] == "equestrian"
    assert "No program called" not in _said(at)


def test_close_cal_matches_a_start_or_a_misspelling():
    keys = list(C.CALENDARS)
    assert programs.close_cal("eq", keys) == "equestrian"
    assert programs.close_cal("equestrain", keys) == "equestrian"
    assert programs.close_cal("zzzz", keys) == ""
