"""Wave 22, names: every conflict, sign-off and change line reads in names, never codes, and a title led by a code
Roundup doesn't know drops it wherever words.title is read ("PC ALL - Winter Club" reads "Winter Club"; a closure
"Closed: building maintenance"). Conflicts' In hand has its own mark (a person, never a hold's half circle), and Home's
Conflicts pop-up keeps the page pane's narrow look and its decision buttons in a footer that stays on screen.

Invented names and bookings only; the pages run on the sample in sample mode, with data/raw/ pointed at an empty
folder."""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import clash, data, icons, rules, rulesettings, ui, words
from roundup import config as C
from roundup.views import changed, changes_view, conflicts, signoff

from .conftest import ev, events
from .test_pages import errors, run_page
from .test_words import CODE, page_words

ROOT = C.ROOT
LEAD = "Leadership"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


@pytest.fixture(scope="module")
def sample():
    old = (C.DATA_MODE, C.SF_MODE)
    C.DATA_MODE, C.SF_MODE = "sample", ""
    try:
        return data.load_snapshot("sample")
    finally:
        C.DATA_MODE, C.SF_MODE = old


def _raw_titles(snap) -> set[str]:
    """The sample's titles Roundup says in other words (a code in them): none of them may show on its own."""
    return {str(e["title"]) for e in snap.events.to_dict("records")
            if str(e.get("event_type") or "") != "time off" and words.title(e, snap.resources) != str(e["title"])}


def _codes(text: str) -> list[str]:
    """A program, department or resort code on its own (tests/test_words.py's scan), and "PC ALL"."""
    return CODE.findall(text) + re.findall(r"\bPC ALL\b", text)


# ---------------------------------------------------------------------------
# a, b, i. Unknown codes, closures, and the words that stay
# ---------------------------------------------------------------------------
def test_a_code_roundup_doesnt_know_is_dropped_and_known_words_stay(monkeypatch):
    assert words.title({"title": "PC ALL - Winter Club", "event_type": "camp"}) == "Winter Club"
    assert words.title({"title": "RD - MC Full Day", "event_type": "meeting"}) == "MC Full Day"  # the second stays
    assert words.title({"title": "SOAR - Day 2"}) == "SOAR - Day 2"
    assert words.title({"title": "SOAR · J.S.", "program_code": "SKI"}) == "SOAR · J.S."
    assert words.title({"title": "AR - Morning Group", "program_code": "AR"}) == "Archery · Morning Group"
    monkeypatch.setattr(words, "CODE_WORDS", {"PC ALL": "Park City camps"})
    assert words.title({"title": "PC ALL - Winter Club", "event_type": "camp"}) == "Park City camps · Winter Club"


def test_words_that_say_something_are_never_dropped():
    """A hold, a kind of booking other code reads, a vehicle, a program's code, a time still to name: they stay."""
    for title in ("HOLD - Sample School", "GF - Sample Retreat", "B05- Sample pickup", "TBD - Archery",
                  "PTO - Sample week", "IC - Sample Troop", "SKI - Sample camp", "J.S. - Lesson"):
        assert words.no_code(title) == title, title
    assert words.title({"title": "GF - Sample Retreat", "event_type": "GF shift"}) == (
        "Group facilitator shift · Sample Retreat")
    assert words.title({"title": "GF - Sample Retreat", "event_type": "meeting"}) == "GF - Sample Retreat"
    assert words.title({"title": "HOLD - Sample School", "event_type": "hold"}) == "HOLD - Sample School"
    assert words.no_code("") == "" and words.no_code(None) == ""
    # The TV boards' own rule reads the same.
    from roundup import tv
    for title in ("PC ALL - Winter Club", "SOAR - Day 2", "HOLD - Sample School"):
        assert words.no_code(title) == tv.no_code(title)


def test_a_department_s_tag_reads_as_the_department():
    """The Custom Schedule's "REC SUPPORT" shifts read "Recreation · Support"; a short word stays as written."""
    assert words.title({"title": "REC SUPPORT", "event_type": "staff shift"}) == "Recreation · Support"
    assert words.title({"title": "ADV - Gear day", "event_type": "staff shift"}) == "Adventure · Gear day"
    assert words.title({"title": "VOL TBD", "event_type": "staff shift"}) == "Volunteers · TBD"
    assert words.title({"title": "SKI camp", "event_type": "camp"}) == "SKI camp"  # a program's code: its own rule
    assert words.title({"title": "REC", "event_type": "staff shift"}) == "REC"


def test_a_closure_reads_the_places_it_names_and_why():
    assert words.title({"title": "CLOSED - Building maintenance", "event_type": "closure"}) == (
        "Closed: building maintenance")
    assert words.title({"title": "CLOSED - MPR2: floor refinishing", "event_type": "closure", "rooms": ["MPR2"]}) == (
        "MPR2 · Closed: floor refinishing")
    assert words.title({"title": "Unavailable: MPR2, MPR3", "event_type": "closure", "rooms": ["MPR2", "MPR3"]}) == (
        "MPR2 and MPR3 · Closed")
    assert words.title({"title": "CLOSED", "event_type": "closure", "rooms": []}) == "Closed"
    assert words.title(pd.Series({"title": "CLOSED - HVAC work", "event_type": "closure", "rooms": []})) == (
        "Closed: HVAC work")


def test_the_sample_s_unknown_codes_are_gone_from_every_title(sample):
    found = [words.title(e, sample.resources) for e in sample.events.to_dict("records")]
    assert "Winter Club" in found and not [t for t in found if t.startswith("PC ALL")]
    assert not [t for t in found if t.upper().startswith("CLOSED -")]


# ---------------------------------------------------------------------------
# c. Every headline names its bookings; reviews keep applying
# ---------------------------------------------------------------------------
def test_every_headline_of_the_sample_s_14_days_names_its_bookings(sample):
    snap = sample
    by_id = {e["event_id"]: e for e in snap.events.to_dict("records")}
    first = snap.events["start"].min().date()
    hits = rules.run_all_checks(snap.events, snap.staff, snap.resources, today=first)
    hits = hits[(hits["date"] >= first) & (hits["date"] <= first + timedelta(days=13))]
    assert not hits.empty
    keep = snap.staff[snap.staff["role"] != "volunteer"]
    names = dict(zip(keep["staff_id"].astype(str), keep["name"].astype(str)))
    raw = _raw_titles(snap)
    bad, changed_fp, renamed = [], [], 0
    for h in hits.to_dict("records"):
        before_fp, before = rulesettings.fingerprint(h), dict(h)
        head = clash.headline(h, by_id, names=names, resources=snap.resources)
        what = clash.what_words(h, by_id, names, snap.resources)
        if rulesettings.fingerprint(h) != before_fp or h != before:
            changed_fp.append(h["key"])
        for text in (head, what):
            if _codes(text) or [t for t in raw if f"“{t}”" in text]:
                bad.append(text)
        renamed += head != rules.headline(h, by_id)
    assert bad == [] and changed_fp == []
    assert renamed  # the sample has headlines that named a code before


def test_a_headline_names_people_and_vehicles_and_never_a_volunteer():
    df = events(ev("AR - Morning Group", start="2026-12-09 09:00", end="2026-12-09 10:00", staff=["pat"],
                   event_id="a", code="AR"),
                ev("Pat · Time off", start="2026-12-09 00:00", end="2026-12-10 00:00", staff=["pat"],
                   event_type="time off", all_day=True, event_id="off", code=""),
                ev("B05- Sample pickup", start="2026-12-09 13:30", end="2026-12-09 14:30", event_type="vehicle",
                   event_id="v1", code=""),
                ev("B05- Sample return", start="2026-12-09 13:30", end="2026-12-09 15:00", event_type="vehicle",
                   event_id="v2", code=""))
    df["program_code"] = ["AR", "", "", ""]
    by_id = {e["event_id"]: e for e in df.to_dict("records")}
    off = {"rule_id": "staff_double_booked", "subject": "Pat Example", "event_ids": ["a", "off"], "message": "",
           "recommendation": "", "date": date(2026, 12, 9)}
    names = {"pat": "Pat Example"}
    assert clash.headline(off, by_id, names=names) == (
        "Find cover for “Archery · Morning Group”: Pat E. has time off then")
    assert clash.headline(off, by_id, names={}) .startswith("Find cover for “Archery · Morning Group”: Someone")
    bus = {"rule_id": "vehicle_double_booked", "subject": "B05", "event_ids": ["v1", "v2"], "message": "",
           "recommendation": "", "date": date(2026, 12, 9)}
    assert clash.headline(bus, by_id) == "Move one of Bus 05's two bookings at 1:30 PM to another vehicle"
    assert clash.what_words(bus, by_id, names) == "Bus 05 double-booked"
    assert clash.clash_of(bus, by_id, names).lanes[0].label == "Bus 05"


def test_homes_hover_says_a_conflict_as_conflicts_does_never_a_code():
    """L1: Home's Timeline hover (ui.status_words through ui._conflict_words) said rules.headline's raw words ("Find
    cover for 'AR - Morning Group'"). It says the conflict as Conflicts does (clash.headline): the booking in words,
    the person by first name and initial, and a volunteer never by name."""
    from types import SimpleNamespace
    df = events(ev("AR - Morning Group", start="2026-12-09 09:00", end="2026-12-09 10:00", staff=["pat"],
                   event_id="a", code="AR"),
                ev("Pat · Time off", start="2026-12-09 00:00", end="2026-12-10 00:00", staff=["pat"],
                   event_type="time off", all_day=True, event_id="off", code=""))
    df["program_code"] = ["AR", ""]
    staff = pd.DataFrame([{"staff_id": "pat", "name": "Pat Example", "role": "instructor"}])
    hit = {"key": "w22-l1", "rule_id": "staff_double_booked", "subject": "Pat Example", "event_ids": ["a", "off"],
           "message": "", "recommendation": "", "date": date(2026, 12, 9), "severity": "conflict"}
    ctx = SimpleNamespace(scoped_violations=pd.DataFrame([hit]),
                          snap=SimpleNamespace(events=df, staff=staff, resources=None))
    said = ui._conflict_words(["a"], ctx)
    assert said == f"{ui.CONFLICT_SIGN} Conflict: Find cover for “Archery · Morning Group”: Pat E. has time off then"
    assert not _codes(said) and "AR - " not in said
    staff.loc[0, "role"] = "volunteer"  # a volunteer is "Someone", never named
    assert ui._conflict_words(["a"], ctx).endswith(": Someone has time off then")


# ---------------------------------------------------------------------------
# d, g. Conflicts as Leadership: names in every row, the pane, the ways and Print; In hand's own mark
# ---------------------------------------------------------------------------
def _labels(at) -> list[str]:
    return [str(b.label) for b in at.button] + [str(getattr(b.proto, "help", "") or "") for b in at.button]


def test_conflicts_as_leadership_shows_no_code_alone(monkeypatch, sample):
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == []
    raw = _raw_titles(sample)
    texts = [*page_words(at), *_labels(at), *ui_names(at)]
    shown = " ".join(texts)
    assert [t for t in raw if t in shown] == []
    assert [(_codes(x), x[:300]) for x in texts if _codes(x)] == []
    assert "◐" not in shown
    # Print for the meeting: one conflict to a line, in names.
    at.query_params["print"] = "1"
    at.run()
    assert errors(at) == []
    printed = " ".join(page_words(at))
    assert "What to do" in printed
    assert [t for t in raw if t in printed] == [] and not _codes(printed)


def ui_names(at) -> list[str]:
    """The spoken names given to buttons this run (ui.name_button): screen readers read them."""
    return [str(v) for v in (at.session_state["_rb_btn_names"] if "_rb_btn_names" in at.session_state
                             else {}).values()]


def test_in_hand_has_a_person_beside_it_never_a_hold_s_half_circle():
    source = (ROOT / "roundup" / "views" / "conflicts.py").read_text(encoding="utf-8")
    assert "◐" not in source
    assert conflicts.IN_HAND == f"{icons.icon('person')}In hand"
    line = conflicts._review_line({"review_state": "in_hand", "reviewed_by": "Program manager", "reviewed_at": "",
                                   "review_note": ""})
    assert icons.icon("person") in line and "In hand" in line and "◐" not in line


# ---------------------------------------------------------------------------
# e. Your changes and Changed since you looked name a saved summary's booking
# ---------------------------------------------------------------------------
def test_a_saved_summary_reads_its_booking_in_names(monkeypatch):
    from .test_your_changes import NOW, PM, at_time, context, fresh, words as text_of
    db = fresh()
    at_time(monkeypatch, NOW - timedelta(minutes=5))
    db.add("assignments", PM, "Closed the offer of AR - Morning Group", event_id="group", kind="room",
           value="Board Room", status="published", created_by_role=PM)
    at_time(monkeypatch, NOW)
    ctx = context(db)
    [line] = changes_view.lines_for(ctx, "Today", NOW)
    assert line["summary"] == "Closed the offer of Archery · Morning Group"
    assert "Archery · Morning Group" in text_of(changes_view.line_html(ctx, line, NOW))
    body = changed.body_html(ctx, NOW.date(), since=pd.Timestamp(NOW.date()), first=False, now=NOW)
    assert "Closed the offer of Archery · Morning Group." in text_of(body) and "AR - Morning Group" not in body
    # The store keeps the words it saved.
    assert db.rows("audit_log").iloc[-1]["summary"] == "Closed the offer of AR - Morning Group"
    # Only a whole title is replaced, and a booking Roundup no longer has keeps its words.
    from roundup import changes
    by_id = {"a": {"title": "AR - X", "event_type": "session", "program_code": "AR"}}
    assert changes.named_summary("Moved AR - X and AR - XY", ["a"], by_id) == "Moved Archery · X and AR - XY"
    assert changes.named_summary("Moved AR - X", ["gone"], by_id) == "Moved AR - X"
    assert changes.plural(2, "offer_asks") == "2 asks to the volunteer team"


# ---------------------------------------------------------------------------
# f. The sign-off panel names the booking
# ---------------------------------------------------------------------------
def test_the_sign_off_panel_s_row_and_done_words_name_the_booking(monkeypatch):
    from roundup.views import answer

    from .test_offers import crew
    from .test_todo import NOW, TODAY, context, fresh
    said = []
    monkeypatch.setattr(answer, "say", lambda ok, words_, spot=None: said.append((ok, words_, spot)))
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)
    evs = events(ev("AR - Open Group", start="2026-12-19 10:00", end="2026-12-19 11:00", event_type="session",
                    staff=["sky-larch"], event_id="lesson", notes="Volunteers: 2 needed"))
    db = fresh()
    ctx = context(db, "Volunteer team", evs=evs, staff=crew())
    lesson = ctx.by_id["lesson"]
    said_words = signoff._words(lesson, date(2026, 12, 19))
    assert said_words.startswith("Archery · Open Group, Sat Dec 19")
    found = signoff.rows(ctx, TODAY, NOW)
    row = signoff.row_html(ctx, found[0], lesson, 2, 3)
    assert "Archery" in html.unescape(row) and "AR - Open Group" not in html.unescape(row)
    signoff._approve(db, "Volunteer team", "lesson", signoff.free_ids(ctx, lesson), 2, said_words, ("s", "k"))
    [(ok, done, _)] = said
    assert ok and "Archery · Open Group" in done and "AR - " not in done
    assert "Offered Archery · Open Group" in " ".join(db.rows("audit_log")["summary"])


# ---------------------------------------------------------------------------
# h, i. Home's Conflicts pop-up: the narrow look and a footer that stays on screen
# ---------------------------------------------------------------------------
def _dialog_app():
    import pandas as pd
    import streamlit as st

    from roundup import ui as ui_
    from roundup.views import home
    from tests.test_home_align import TODAY, _planned
    ctx = _planned("Leadership")
    v = ctx.violations
    hits = v[(v["severity"] == "conflict") & (pd.to_datetime(v["date"]).dt.date == TODAY)]
    keys = list(hits["key"])[:2]
    st.session_state["keys"] = keys
    st.session_state["phone"] = ui_.is_phone()
    if keys:
        home._conflicts_dialog(home.conflicts_opened(ctx, hits, keys), TODAY, "", ctx=ctx)


def _blocks(node, out: list[str] | None = None) -> list[str]:
    """Every block's id under `node` (a keyed container's id carries its key)."""
    out = [] if out is None else out
    proto = getattr(node, "proto", None)
    if proto is not None and type(proto).__name__ == "Block":
        out.append(str(proto.id))
    for child in getattr(node, "children", {}).values():
        _blocks(child, out)
    return out


def _styles(node, out: list[str] | None = None) -> list[str]:
    out = [] if out is None else out
    proto = getattr(node, "proto", None)
    if proto is not None and type(proto).__name__ == "Html":
        out.append(str(proto.body))
    for child in getattr(node, "children", {}).values():
        _styles(child, out)
    return out


@pytest.mark.parametrize("phone,text", [(False, "default"), (False, "xlarge"), (True, "default"), (True, "xlarge")])
def test_homes_conflicts_pop_up_keeps_the_narrow_look_and_a_footer(monkeypatch, phone, text):
    from roundup.access import Settings
    if phone:
        monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = AppTest.from_function(_dialog_app, default_timeout=180)
    at.session_state[ui.ACCESS_KEY] = Settings(text=text)
    at.run()
    assert not at.exception, at.exception
    keys = at.session_state["keys"]
    if not keys:
        pytest.skip("No conflict in the sample on this day")
    assert at.session_state["phone"] is phone
    ids = _blocks(at._tree)
    # The buttons stay on screen, except on a phone with larger text, where they would cover half of it.
    sticks = not (phone and text != "default")
    feet = [i for i in ids if ("rb_cfoot_" if sticks else "rb_cbottom_") in i]
    panes = [i for i in ids if "rb_cpane_" in i]
    assert len(feet) == len(keys) and len(panes) == len(keys)
    assert not [i for i in ids if ("rb_cbottom_" if sticks else "rb_cfoot_") in i]
    css = " ".join(_styles(at._tree))
    assert "container:rb-cpane" in css and "position:sticky" in css
    # The decision buttons are inside the footer, as Fill this booking keeps its own.
    assert any(b.key and b.key.startswith(("ioi-save-", "fab-save-", "fix-", "pub-")) for b in at.button) or \
        any("Viewing as" in str(c.value) for c in at.caption)
