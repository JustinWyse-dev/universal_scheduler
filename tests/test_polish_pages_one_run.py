"""Polish, pages: a click is one run of the page. On Conflicts, Assignments, Team availability, My availability,
Staff & hours and Find, a button's work is done in its callback, before the page is drawn, so the page comes
back once, already showing the change; what it did is said where it was done (on its card, or in the card's
place once it left the list), never in a toast; a refusal says so in place. About the data's folder wraps only
between folders. Invented data only: sample mode with data/raw/ pointed at an empty folder."""
from __future__ import annotations

import html
import json
import re

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, planning
from roundup import ui as rui
from roundup.views import assign, conflicts, health, team_availability
from tests.test_pages import again, errors, open_as, pinned, run_page  # noqa: F401  (pinned: a fixture)

PM, LEAD = "Program manager", "Leadership"


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


@pytest.fixture
def runs(monkeypatch):
    """Counts what would make a click cost more than one run (st.rerun, st.switch_page) or flash (st.toast)."""
    import streamlit as st
    seen = {"rerun": 0, "switch_page": 0, "toast": 0}
    for name in seen:
        real = getattr(st, name)

        def counted(*args, _name=name, _real=real, **kwargs):
            seen[_name] += 1
            return _real(*args, **kwargs)
        monkeypatch.setattr(st, name, counted)
    return seen


def _zero(seen: dict) -> dict:
    for k in seen:
        seen[k] = 0
    return seen


def _said(at) -> list[str]:
    """The lines saying in place what a click did (assign.done_html), as words: no icon, no markup."""
    return [html.unescape(re.sub(r"<[^>]+>", "", re.sub(r'<span class="rb-ms[^>]*>[^<]*</span>', "", m.value)))
            for m in at.markdown if "rb-done" in m.value]


def _keys(at) -> set[str]:
    return {b.key for b in at.button if b.key}


def _pin_to_the_sample_week(monkeypatch) -> None:
    from datetime import datetime, time
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8)))
    monkeypatch.setattr(data, "mountain_today", lambda: C.SAMPLE_ANCHOR_DATE)


# ---------------------------------------------------------------------------
# The in-place line (assign.note / show_done): never a toast
# ---------------------------------------------------------------------------
def test_what_a_click_did_is_a_quiet_line_in_place_never_a_toast(monkeypatch):
    import streamlit as st
    state: dict = {}
    drawn, toasts = [], []
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(st, "markdown", lambda body, **kw: drawn.append(body))
    monkeypatch.setattr(st, "toast", lambda *a, **kw: toasts.append(a))
    assign.note("Published: Invented draft.")
    assign.note("Not allowed for this role.", "row-1", ok=False)
    assign.note("Discarded: Another draft.", "row-3")
    assign.show_done()
    assign.show_done("row-0")  # nothing there: nothing drawn
    assign.show_done("row-1")
    assign.show_rest("row", 2)  # what's left from row 2 on, in order (a list that got shorter)
    assert toasts == [] and len(drawn) == 3
    assert "rb-ok rb-done" in drawn[0] and "Published: Invented draft." in drawn[0]
    assert "rb-attn rb-done" in drawn[1] and "Not allowed for this role." in drawn[1]
    assert "Discarded: Another draft." in drawn[2]
    assert state.get(assign.NOTES) == {} and assign.DONE not in state


# ---------------------------------------------------------------------------
# Conflicts
# ---------------------------------------------------------------------------
def _rows(at) -> list[str]:
    """The keys of the rows Conflicts' list shows, in order."""
    return [b.key[3:] for b in at.button if b.key and b.key.startswith("cr-")]


def _open_key(at) -> str:
    [h] = [x for m in at.markdown for x in re.findall(r"class='rb-cp-meta' data-hit='([0-9a-f]+)'", m.value)]
    return h


def test_im_on_it_is_one_run_and_its_line_and_reopen_take_the_rows_place(monkeypatch, runs):
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", PM)
    assert errors(at) == []
    h = next(x for x in _rows(at) if f"ioi-save-cp{x}" in _keys(at)) if any(
        k.startswith("ioi-save-cp") for k in _keys(at)) else None
    if h is None:  # the open one takes no "I'm on it": open the next that does
        for x in _rows(at):
            at.button(key=f"cr-{x}").click().run()
            if f"ioi-save-cp{x}" in _keys(at):
                h = x
                break
    assert h
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("reviews"))
    _zero(runs)
    at.button(key=f"ioi-save-cp{h}").click().run()
    assert errors(at) == []
    assert runs == {"rerun": 0, "switch_page": 0, "toast": 0}  # saved in the callback: one run, no toast
    reviews = db.rows("reviews")
    assert len(reviews) == before + 1 and reviews.iloc[-1]["state"] == "in_hand"
    # In hand isn't yours to decide any more, so its row left; one line in its place says so, with Reopen there.
    assert h not in _rows(at)
    # The hit's heading in bold, then what happened, without saying the heading twice.
    [line] = [x for x in _said(at) if "In hand." in x]
    title = line.removesuffix(" · In hand. It still counts until it's fixed.")
    assert title and title != line and line.count(title) == 1
    assert f"reopen-j{h}" in _keys(at)
    # Reopen right there: one run, and the row is back, saying so.
    at.button(key=f"reopen-j{h}").click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert h in _rows(at)
    assert any("Reopened: it's back to decide." in x for x in _said(at))


def test_fine_as_booked_without_a_reason_saves_nothing_and_says_so_in_the_popover(monkeypatch, runs):
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", PM)
    h = _open_key(at)
    assert f"fab-save-cp{h}" in _keys(at)
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("reviews")), len(db.rows("overrides"))
    _zero(runs)
    at.button(key=f"fab-save-cp{h}").click().run()
    assert errors(at) == [] and not at.error and runs["rerun"] == 0
    assert (len(db.rows("reviews")), len(db.rows("overrides"))) == before and h in _rows(at)
    assert _said(at) == [conflicts.MISSING_WHY]  # in the pop-over, under the choices
    # With a reason, it saves, and the row's place says what happened, with Reopen.
    at.radio(key=f"fab-why-cp{h}").set_value("The data is wrong")
    at.button(key=f"fab-save-cp{h}").click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert len(db.rows("reviews")) == before[0] + 1
    assert conflicts.MISSING_WHY not in _said(at)
    assert any("Fine as booked: The data is wrong." in x for x in _said(at)) and f"reopen-j{h}" in _keys(at)


def test_approve_and_withdraw_are_one_run_each_and_undone_where_they_were_done(monkeypatch, runs):
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == []
    h = _open_key(at)  # Monday's hours or days off: Leadership approves those
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("overrides"))
    at.radio(key=f"fab-why-cp{h}").set_value("Planned this way")
    _zero(runs)
    at.button(key=f"fab-save-cp{h}").click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert len(db.rows("overrides")) == before + 1
    assert any("Fine as booked: Planned this way." in x and "Withdraw takes it back." in x for x in _said(at))
    # Fine as booked isn't listed with nothing picked: the line stands where the row was, with Withdraw beside it.
    [withdraw] = [b for b in at.button if b.label == "Withdraw"]
    withdraw.click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert any("Withdrawn: " in x and "counts as a conflict again." in x for x in _said(at))
    assert not [b for b in at.button if b.label == "Withdraw"]


def test_show_more_adds_rows_in_one_run(monkeypatch, runs):
    _pin_to_the_sample_week(monkeypatch)
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "conflicts")
    from streamlit.testing.v1 import AppTest

    from tests.test_pages import RUNNER
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = PM
    at.session_state["conf_limit"] = 2
    at.run()
    assert errors(at) == [] and len(_rows(at)) == 2
    _zero(runs)
    at.button(key="conf_more").click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert at.session_state["conf_limit"] == 2 + conflicts.ROWS and len(_rows(at)) > 2


def test_a_ready_made_fix_is_one_run_and_said_where_its_row_was(monkeypatch, runs):
    from tests.test_conflicts_list import context, find_row
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", PM)
    h = find_row(at, context(at, PM), lambda r: r["rule_id"] == "vehicle_double_booked" and r["severity"] == "conflict")
    at.button(key=f"cr-{h}").click().run()
    [fix, *_] = [b for b in at.button if b.key and b.key.startswith(f"fix-cp{h}-")]
    _zero(runs)
    fix.click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert h not in _rows(at)
    [line] = [x for x in _said(at) if "Saved as a draft" in x]
    assert " · " in line  # the conflict's heading, then what it did


def test_a_rule_saved_or_set_back_is_one_run_and_said_under_it(monkeypatch, runs):
    monkeypatch.setattr(C, "DEMO_STORE", "private")
    _pin_to_the_sample_week(monkeypatch)
    at = run_page(monkeypatch, "conflicts", LEAD)
    at.session_state["rs-x-days_off"] = True
    at.run()
    at.number_input(key="rs-days_off-min_per_week").set_value(3)
    _zero(runs)
    at.button(key="rs-days_off-save").click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert _said(at) == ["Saved: “Fewer than 3 days off”. Every page uses it now."]
    at.session_state["rs-x-days_off"] = True
    at.run()
    at.button(key="rs-days_off-reset").click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert _said(at) == ["“Fewer than 2 days off” is back to NAC's default."]


# ---------------------------------------------------------------------------
# Assignments
# ---------------------------------------------------------------------------
def test_publish_and_discard_write_in_the_click_and_say_so_where_the_draft_was(monkeypatch, pinned, runs):
    at = run_page(monkeypatch, "assign", PM, {"tab": "drafts"})
    db = at.session_state["_rb_store_sample"]
    evs = data.load_snapshot("sample").events
    # Two bookings still to come in the program manager's own program (My programs: Recreation): Wave 17's Drafts
    # tab lists another program's drafts read-only, under their own heading, with no Publish or Discard.
    assert at.session_state["view_depts"] == ["Recreation"]
    later = evs[(evs["source"] != planning.SOURCE) & ~evs["all_day"].astype(bool) & (evs["department"] == "Recreation")
                & (evs["start"] >= pd.Timestamp(pinned))].sort_values("start")
    ids = [db.add("assignments", PM, "Invented draft", event_id=e["event_id"], kind="equipment",
                  value=f"Invented kit {i}", status="draft", created_by_role=PM)
           for i, (_, e) in enumerate(later.head(2).iterrows())]
    at.run()
    assert errors(at) == []
    for row_id in ids:  # a draft with a conflict needs the tick first (its own run, as in a browser)
        tick = [c for c in at.checkbox if c.key == f"anyway-assignments-{row_id}"]
        if tick:
            tick[0].check().run()
    _zero(runs)
    at.button(key=rui.wkey("pub", "assignments", ids[0])).click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert db.get("assignments", ids[0])["status"] == "published"
    assert rui.wkey("pub", "assignments", ids[0]) not in _keys(at)
    assert any(line.startswith("Published: ") and "Invented kit 0" in line for line in _said(at))
    at.button(key=rui.wkey("discard", "assignments", ids[1])).click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert ids[1] not in set(db.rows("assignments")["id"].astype(int))
    assert any(line.startswith("Discarded: ") and "Invented kit 1" in line for line in _said(at))


# ---------------------------------------------------------------------------
# My availability and Team availability
# ---------------------------------------------------------------------------
def test_sending_availability_and_approving_it_are_one_run_each(monkeypatch, pinned, runs):
    staff = run_page(monkeypatch, "my-availability", "Staff member")
    who = staff.session_state["view_person"]
    [off] = [m for m in staff.multiselect if m.label.startswith("Dates you can't make it")]
    off.select(off.options[-1]).run()  # a change: Send waits for one (an untouched week is never sent)
    _zero(runs)
    staff.button(key=f"ma_send_{who}").click().run()
    assert errors(staff) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    db = staff.session_state["_rb_store_sample"]
    sent = db.rows("availability_responses", staff_id=who).iloc[-1]
    assert sent["status"] == "proposed" and any(line.startswith("Sent") for line in _said(staff))
    manager = open_as(monkeypatch, "team", PM, view_depts=[])
    manager.selectbox(key="team_dept").set_value("Every program").run()
    keys = {rui.wkey("team_ok", int(sent["id"]), n) for n in range(50)}
    [approve] = [b for b in manager.button if b.key in keys]
    _zero(runs)
    approve.click().run()
    assert errors(manager) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert db.get("availability_responses", int(sent["id"]))["status"] == "approved"
    assert not [b for b in manager.button if b.key in keys]
    assert any(line.startswith("Approved: ") for line in _said(manager))


def test_a_coverage_line_wraps_after_a_slash_never_inside_a_word():
    line = team_availability.wraps_at_slashes("Mon AM · Camps/Community/Education: 1 instructor short")
    assert line == "Mon AM · Camps/\u200bCommunity/\u200bEducation: 1 instructor short"
    assert line.replace("\u200b", "") == "Mon AM · Camps/Community/Education: 1 instructor short"


# ---------------------------------------------------------------------------
# Staff & hours: a ticked row opens that person's week in the tick's own run
# ---------------------------------------------------------------------------
def _tick_row(at, prefix: str, row: int):
    """Tick a row of a keyed st.dataframe the way the browser sends it (AppTest can't select a row)."""
    from streamlit.proto.WidgetStates_pb2 import WidgetState
    [table] = [d for d in at.dataframe if (d.key or "").startswith(prefix)]
    tree = at._tree
    real = tree.get_widget_states

    def states():
        ws = real()
        ws.widgets.append(WidgetState(id=table.proto.id, string_value=json.dumps(
            {"selection": {"rows": [row], "columns": [], "cells": []}})))
        return ws
    tree.get_widget_states = states
    return at.run()


def test_a_ticked_row_on_staff_and_hours_opens_that_persons_week_in_one_run(monkeypatch, pinned, runs):
    at = run_page(monkeypatch, "staff", PM)
    assert errors(at) == []
    [table] = [d for d in at.dataframe if (d.key or "").startswith("staff-hours-")]
    names = list(table.value["Name"])
    pick = 1 if len(names) > 1 else 0
    _zero(runs)
    _tick_row(at, "staff-hours-", pick)
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    staff = data.load_snapshot("sample").staff
    assert dict(zip(staff["staff_id"], staff["name"]))[at.session_state["staff_person"]] == names[pick]
    assert at.selectbox(key="staff_person").value == at.session_state["staff_person"]
    # The table starts fresh (a new key), so the next tick works too.
    assert [d.key for d in at.dataframe if (d.key or "").startswith("staff-hours-")] != [table.key]


# ---------------------------------------------------------------------------
# Find: a booking opens in the box's own run
# ---------------------------------------------------------------------------
def test_a_booking_picked_on_find_opens_its_details_without_a_second_run(monkeypatch, pinned, runs):
    at = run_page(monkeypatch, "find", PM)
    examples = [b for b in at.button if (b.key or "").startswith("rb_find_ex")]
    at.text_input(key="find_q").input(examples[1].label).run()  # "Where's <a group>?"
    [first, *_] = [b for b in at.button if (b.key or "").startswith("rb_find_r")]
    _zero(runs)
    first.click().run()
    assert errors(at) == [] and runs == {"rerun": 0, "switch_page": 0, "toast": 0}
    assert at.session_state["_rb_dialog"]["page"] == "find"


# ---------------------------------------------------------------------------
# About the data: the folder wraps only between folders
# ---------------------------------------------------------------------------
def test_the_data_folder_wraps_only_after_a_separator():
    out = health.path_html("C:/Users/someone/AppData/Local/Temp/roundup-sample/2026_12_14")
    assert out.startswith("<code>") and out.endswith("</code>")
    assert out.count("<wbr>") == 7 and out.count("/<wbr>") == 7  # after each "/", nowhere else
    assert "roundup-sample" in out and "2026\\_12\\_14" in out  # a name stays whole (markdown-escaped)
    assert health.path_html("data\\sample") == "<code>data&#92;<wbr>sample</code>"
    assert health.path_html("<x>/y") == "<code>&lt;x&gt;/<wbr>y</code>"


def test_about_the_data_shows_the_folder_with_its_breaks_and_the_mode_in_words(monkeypatch):
    at = run_page(monkeypatch, "health", PM)
    assert errors(at) == []
    [line] = [m.value for m in at.markdown if "**Folder:**" in m.value]
    assert "<code>" in line and "/<wbr>" in line and "`" not in line
    # The tiles hold numbers only: "Sample data" ran out of room in a tile on a tablet ("Sample d…").
    assert [m.label for m in at.metric][:4] == ["Events", "Staff seen", "Resources", "High confidence"]
    # No line starts with "·": each is joined to the word before it (ui.keep_together).
    assert line.startswith(rui.keep_together("**Mode:** Sample data · **Last refresh:** "))
    assert " ·" not in line and f"{rui.NBSP}· **Folder:** " in line
