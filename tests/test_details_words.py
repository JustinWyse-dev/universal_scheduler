"""Details, the header strip, page titles and "View as" say only what each role needs, in plain words, and
nothing a person reads says "demo". Invented data only: pages run on the invented sample, with data/raw/
pointed at an empty folder and the clock pinned to 7 AM on Wednesday, December 16, 2026. Bookings are
picked by what they need, never by their invented names (those may change)."""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import catalog, clash, data, readiness, rules, ui
from roundup import config as C

from .conftest import ev, events
from .test_pages import RUNNER, errors

TODAY = date(2026, 12, 16)
RULE_IDS = tuple(readiness.NEED_RULES)  # need_instructor, need_staff, need_volunteers, need_horse


@pytest.fixture
def page(monkeypatch, tmp_path):
    """A page as a role on the invented sample, at 7 AM on Wednesday, December 16. `state` goes in the
    session first (Details open on a booking, or a "View as" pick). Details is views/details.py's one Details (the
    lead's L4 seam, applied by test_details_one.one_details until ui.py carries it)."""
    from .test_details_one import one_details
    one_details(monkeypatch)
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 7, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)

    def run(role, state=None, query=None, url="home"):
        monkeypatch.setenv("ROUNDUP_TEST_PAGE", url)
        at = AppTest.from_file(RUNNER, default_timeout=120)
        at.session_state["view_role"] = role
        for k, v in (state or {}).items():
            at.session_state[k] = v
        for k, v in (query or {}).items():
            at.query_params[k] = v
        if "day" in (query or {}):
            from roundup import ui
            at.session_state[ui.RUNS_KEY] = 1  # a link inside a session: a day gone by opens (test_today.py)
        at.run()
        assert errors(at) == []
        return at
    return run


@pytest.fixture
def snap(sample_snapshot):
    return sample_snapshot


def _details(*ids: str, url: str = "home") -> dict:
    """Session state with Details open on a page (what ui.open_details leaves)."""
    return {"_rb_dialog": {"ids": list(ids), "page": url, "heading": ""}}


def _first(snap, rule_id: str, day: date | None = None) -> dict:
    """The first booking (on `day`, or anywhere in the sample) whose status is `rule_id`."""
    vols = set(snap.staff.loc[snap.staff["role"] == "volunteer", "staff_id"])
    found = rules.active(snap.events if day is None else ui.on_day(snap.events, day))
    for ev in found.sort_values(["start", "title"]).to_dict("records"):
        if readiness.status_of(ev, vols).rule_id == rule_id:
            return ev
    raise AssertionError(f"the sample has no booking whose status is {rule_id}")


def _words(box) -> str:
    return " ".join([m.value for m in box.markdown] + [c.value for c in box.caption] + [b.label for b in box.button]
                    + [i.value for i in box.info])


def _said(at: AppTest) -> str:
    """What the Details pop-up says (its HTML as written)."""
    [box] = at.get("dialog")
    return _words(box)


# ---------------------------------------------------------------------------
# Details
# ---------------------------------------------------------------------------
def test_details_give_a_volunteer_one_line_and_a_manager_the_ways_to_fix(page, snap):
    short = _first(snap, "need_volunteers", TODAY)
    at = page("Volunteer", _details(short["event_id"]))
    said = _said(at)
    # A pop-up's links wrap on a phone and at large text instead of being cut off.
    css = "".join(getattr(e.proto, "body", "") for e in at.get("html"))
    assert '[data-testid="stDialog"] [data-testid="stPageLink"] p { white-space:normal; }' in css
    # The need is said by the status ("! Needs 1 volunteer") and its detail, not a third time with a time of its
    # own that could differ from the volunteers' shift in Notes.
    [box] = re.findall(r"<div class='rb-fixbox .*?</div></div>", said, re.S)
    assert re.search(r"Needs \d+ volunteers?</span>", box), box
    assert "volunteer spot" not in box
    when = rules.fmt_range(short["start"], short["end"])
    assert html.escape(when) not in box
    # No rule id, code, table, steps or planners' advice: those are for the people who plan.
    for word in ("<code>", *RULE_IDS, "Rule:", "How to fix", "Suggested fix", "Who needs to know", "Prepare files",
                 "HandsOn Connect"):
        assert word not in said, word
    said = _said(page("Program manager", _details(short["event_id"])))
    assert "Who needs to know" in said and "How to fix" in said and "HandsOn Connect" in said
    # Said once, by the status line: no rule line, check or "needs attention" item says it again (refinement 12).
    assert len(re.findall(r"Needs \d+ volunteers?</span>", said)) == 1
    assert readiness.NEED_RULES["need_volunteers"] not in said
    assert "<code>" not in said and not any(r in said for r in RULE_IDS)


def test_details_tell_a_staff_member_a_lesson_needs_an_instructor(page, snap):
    open_ = _first(snap, "need_instructor")
    said = _said(page("Staff member", _details(open_["event_id"])))
    [box] = re.findall(r"<div class='rb-fixbox .*?</div></div>", said, re.S)  # the one status line says it all
    assert "No instructor</span>" in box and "Program managers see it on Open needs<" in box
    assert "How to fix" not in said and "Who needs to know" not in said and "<code>" not in said
    said = _said(page("Program manager", _details(open_["event_id"])))
    assert "How to fix" in said and "Program managers see it on Open needs." not in said


def test_details_never_show_a_staff_member_a_colleagues_staff_rule(page, snap):
    with catalog.using({}):
        hits = rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window, today=TODAY)
    about = hits[hits["rule_id"].isin(rules.STAFF_RULES) & (hits["severity"] == "conflict")
                 & hits["event_ids"].apply(bool)].iloc[0]
    team = snap.staff[(snap.staff["role"] != "volunteer") & (snap.staff["name"] != about["subject"])]
    other = team.sort_values("name").iloc[0]["staff_id"]
    eid = about["event_ids"][0]

    def in_words(text: str) -> str:  # Details names each booking in words, as its heading does (details.named_words)
        for i in about["event_ids"]:
            e = snap.events[snap.events["event_id"] == i].iloc[0]
            text = text.replace(str(e["title"]), ui.title_words(e, SimpleNamespace(snap=snap)))
        return text

    def plain(value: str) -> str:
        text = html.unescape(re.sub(r"<[^>]+>", " ", value))
        return re.sub(r"\s+", " ", text.replace(ui.NBSP, " ").replace("\u2060", "").replace("\u200b", ""))

    head = in_words(clash.headline(about.to_dict(), snap.events))
    message = in_words(str(about["message"]))
    # A program manager: the status line names the conflict and What to do starts with its fix, so the rule's own
    # message isn't said a second time (cp3a #37).
    said = plain(_said(page("Program manager", _details(eid))))
    assert head in said and "How to fix" in said and message not in said
    said = plain(_said(page("Staff member", {**_details(eid), "view_person": other})))
    assert head not in said and message not in said and "Suggested fix" not in said and "How to fix" not in said


def test_what_a_booking_needs_is_a_line_each_in_plain_words():
    df = events(ev("Ski lesson · A.B.", event_type="individual lesson", start="2026-12-17 09:00",
                   end="2026-12-17 11:00", notes="Interns/Volunteer: 2 volunteers needed"),
                ev("Winter camp", event_type="camp", start="2026-12-17 09:00", end="2026-12-17 15:00"))
    lesson, camp = df.iloc[0], df.iloc[1]
    nobody = readiness.Status(readiness.NO_INSTRUCTOR, "No instructor", "", "need_instructor", 1)
    assert ui.need_lines(lesson, nobody) == [
        "This lesson needs an instructor. Program managers see it on Open needs.", "2 volunteer spots open."]
    # Short only of volunteers: the status says so ("! Needs 2 volunteers"), so no line says it again.
    vols = readiness.Status(readiness.NEEDS, "Needs 2 volunteers", "2 more volunteers needed", "need_volunteers", 2)
    assert ui.need_lines(lesson, vols) == []
    short = readiness.Status(readiness.NEEDS, "Needs 2 more staff", "", "need_staff", 2)
    assert ui.need_lines(camp, short) == ["This camp needs 2 more staff members. Program managers see it on Open needs."]
    one = readiness.Status(readiness.NEEDS, "Needs 1 more staff", "", "need_staff", 1)
    assert ui.need_lines(camp, one)[0].startswith("This camp needs 1 more staff member.")


def test_a_list_of_bookings_leads_each_row_with_its_day_for_every_role(page, snap):
    """A list (views/details.many) is the same for every role: a row a booking, each leading with its day; who needs
    to know is in each booking's own Details, for the roles that plan."""
    from roundup.views import details
    ids = list(ui.on_day(snap.events, TODAY)["event_id"].iloc[:2])
    for role in ("Volunteer", "Program manager"):
        at = page(role, _details(*ids))
        assert "Pick one to open its details." in _said(at)
        [box] = at.get("dialog")
        rows = [b.label.replace("\\", "") for b in box.button if b.help == "Open its details"]
        assert len(rows) == 2 and all(details.DAY_RE.match(r) for r in rows), rows
        assert "who needs to know" not in _said(at).lower()


def test_people_at_a_meeting_are_attending_not_teaching(page, snap):
    meetings = snap.events[(snap.events["event_type"] == "meeting") & snap.events["staff"].apply(bool)]
    said = _said(page("Program manager", _details(meetings.iloc[0]["event_id"])))
    assert "<dt>Attending</dt>" in said and "<dt>Teaching</dt>" not in said


# ---------------------------------------------------------------------------
# The header strip for Lodge & operations
# ---------------------------------------------------------------------------
LODGE = "Lodge & operations"


def _strip_keys(at: AppTest) -> set[str]:
    return {b.key for b in at.button if b.key and b.key.startswith("rb_strip")}


def _links(at: AppTest) -> list[str]:
    return [pl.proto.label for pl in at.get("page_link")]


def test_the_lodge_strip_counts_double_bookings_and_turnovers_never_who_teaches(page):
    # Dec 16: rooms double-booked, and lessons short of volunteers (another team's need).
    at = page(LODGE, query={"day": "2026-12-16"}, url="resources")
    keys = _strip_keys(at)
    assert "rb_strip_conflict" in keys
    assert not any(k.startswith(("rb_strip_r_", "rb_strip_o_")) for k in keys), keys
    assert "volunteer" not in at.button(key="rb_strip_conflict").label
    assert "See conflicts" in _links(at) and "See open needs and who's free" not in _links(at)
    # Dec 12: a vehicle double-booked and more lodge rooms turning over than housekeeping can turn.
    at = page(LODGE, query={"day": "2026-12-12"}, url="resources")
    turn = at.button(key="rb_strip_turnover")
    assert turn.label.startswith("ⓘ ") and turn.label.endswith(" rooms to turn over")
    assert "See lodge turnovers" in _links(at)
    [link] = [pl.proto for pl in at.get("page_link") if pl.proto.label == "See lodge turnovers"]
    assert "cal=lodge" in str(link) and "tab=turnovers" in str(link)
    # Dec 17: lessons still short of volunteers, nothing double-booked.
    at = page(LODGE, query={"day": "2026-12-17"}, url="resources")
    assert not _strip_keys(at)
    assert "Nothing is double-booked.</div>" in _words(at.main)


def test_other_planners_still_see_open_needs_in_the_strip(page):
    at = page("Leadership", query={"day": "2026-12-16"}, url="resources")
    assert any(k.startswith(("rb_strip_r_", "rb_strip_o_")) for k in _strip_keys(at))
    # Every program's counts name the programs they are about (cp3a #13), as a program manager's say "in Recreation".
    named = [b.label for b in at.button if str(b.key or "").startswith(("rb_strip_r_", "rb_strip_o_", "rb_strip_conf"))]
    assert named and all(" in " in label for label in named), named


def test_the_strip_all_clear_names_what_it_checked(page, monkeypatch):
    """With nothing open and no conflict, the strip says whose bookings it checked (cp3a #47): "Every program" for
    Leadership, never "Every program is staffed" beside a program manager's own programs only."""
    from roundup import needs as needs_mod
    monkeypatch.setattr(needs_mod, "open_needs", lambda *a, **k: pd.DataFrame(columns=needs_mod.COLUMNS))
    monkeypatch.setattr(ui, "strip_conflicts", lambda ctx, day: (pd.DataFrame(columns=["key", "event_ids"]), ""))
    at = page("Leadership", query={"day": "2026-12-16"}, url="resources")
    assert "Every program: every booking is staffed, with no conflicts.</div>" in _words(at.main)
    assert "Every program is staffed" not in _words(at.main)


# ---------------------------------------------------------------------------
# Page titles, the menu and "View as"
# ---------------------------------------------------------------------------
def test_a_title_that_is_the_page_name_is_said_once():
    assert ui.page_title("Assignments", "Assignments") == "<h1>Assignments</h1>"
    assert ui.page_title("Calendar", "Week of Dec 14") == ("<h1><span class='rb-sr'>Calendar: </span>"
                                                           "Week of Dec 14</h1>")
    assert ui.page_title("Home") == "<h1 class='rb-sr'>Home</h1>"


def test_planners_menus_call_my_schedule_someones():
    assert ui.menu_label("my", "Program manager") == "Someone's schedule"
    assert ui.menu_label("my-availability", "Leadership") == "Someone's availability"
    for role in ("Staff member", "Volunteer"):
        assert ui.menu_label("my", role) is None and ui.menu_label("my-availability", role) is None
    assert ui.menu_label("programs", "Volunteer") == "Programs"


def test_a_planners_menu_says_someones_schedule(page):
    labels = _links(page("Leadership"))
    assert "Someone's schedule" in labels and "My schedule" not in labels


def test_view_as_opens_a_volunteer_with_a_booking_soon_and_keeps_a_pick(page, snap):
    soon = ui.on_soon(snap.events, TODAY)
    at = page("Volunteer")
    assert at.session_state["view_volunteer"] in soon
    home = _words(at.main)  # their Home has something on it: today, or in the next 7 days
    assert not ("Nothing on your schedule this day." in home and "Nothing on your schedule in the next 7 days." in home)
    at = page("Staff member")
    assert at.session_state["view_person"] in soon
    # Someone picked stays picked, booked or not.
    vols = snap.staff[snap.staff["role"] == "volunteer"].sort_values("name")
    idle = next(s for s in vols["staff_id"] if s not in soon)
    at = page("Volunteer", {"view_volunteer": idle})
    assert at.session_state["view_volunteer"] == idle


def test_on_soon_is_who_has_a_booking_from_the_day_on_never_time_off():
    df = events(
        ev("CY - Soon", start="2026-12-17 09:00", end="2026-12-17 10:00", staff=["ash-ridge"]),
        ev("Birch Ridge OFF", start="2026-12-18 00:00", end="2026-12-19 00:00", all_day=True, event_type="time off",
           staff=["birch-ridge"]),
        ev("CY - Before", start="2026-12-15 09:00", end="2026-12-15 10:00", staff=["cedar-ridge"]),
        ev("CY - Weeks on", start="2026-12-30 09:00", end="2026-12-30 10:00", staff=["dune-ridge"]),
        ev("CY - Called off", start="2026-12-17 11:00", end="2026-12-17 12:00", staff=["elm-ridge"],
           status="cancelled"),
    )
    assert ui.on_soon(df, TODAY) == {"ash-ridge"}
    assert ui.on_soon(df.iloc[0:0], TODAY) == set()


def test_view_as_says_how_sign_in_sets_the_role_never_draft_or_demo(page):
    at = page("Leadership")
    [view_as] = [s for s in at.sidebar.selectbox if s.label == "View as"]
    assert "On NAC's own server your sign-in sets this instead." in view_as.help
    assert "draft" not in view_as.help.lower() and "demo" not in view_as.help.lower()


def test_the_change_log_says_only_what_is_true_about_names():
    """Your changes (the old Change log) names staff in its lines ("Pat E. can't make it: …"), so its note promises
    only what holds: volunteers never named, no reason for time off, the words saved with each change; and the tab
    says whose changes they are ("Changes made as Program manager")."""
    from roundup.views import changes_view
    said = changes_view.NOTE
    assert said == ("Volunteers are never named here, and no reason for time off is kept. The words are the ones "
                    "saved with each change, each booking named as Home names it.")
    assert "never the person's name" not in said and "can't say who" not in said
    assert not any(w in said.lower() for w in ("demo", "draft", "login"))


def test_the_change_log_never_names_a_volunteer_who_answers(monkeypatch):
    """What the caption promises: a volunteer's answer goes in the log as "A volunteer", a staff member's by name."""
    from roundup.store import Store
    from roundup.views import answer
    db = Store.open("sample", seed=C.ROOT / "does-not-exist.json")
    monkeypatch.setattr(answer, "say", lambda *_, **__: None)
    answer._save(db, "Volunteer", "wren-vale", "wren-vale", [("lesson", "AR - Sample Group, Thu Dec 17 at 9:00 AM")],
                 "confirmed", "Wren V.", True)
    answer._save(db, "Staff member", "pat-ember", "pat-ember", [("other", "AR - Sample Group, Thu Dec 17 at 9:00 AM")],
                 "declined", "Pat E.", False)
    said = list(db.rows("audit_log")["summary"])
    assert said == ["A volunteer confirmed: AR - Sample Group, Thu Dec 17 at 9:00 AM",
                    "Pat E. can't make it: AR - Sample Group, Thu Dec 17 at 9:00 AM"]
