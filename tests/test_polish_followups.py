"""Polish, the parts that span pages: a line of names and times wraps only where it reads well (after a slash
between names, never inside a time) in To do, Shifts you offered, Who's free and Team availability; the
attention strip is one block on the page whatever it holds, so a new day never moves what's under it; an
answered To do row's receipt keeps the row's height; the Calendar's frame is measured again as soon as the page
changes; the page script gets past Streamlit's sanitizer; About the data never shows this computer's user folder. Invented data only: sample mode with
data/raw/ pointed at an empty folder."""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import access, todo, ui
from roundup import config as C
from roundup import needs as needs_mod
from roundup.views import answer, health, home, offer, team_availability
from roundup.views import needs as needs_view
from tests.test_pages import errors, open_as

PM = "Program manager"
SPLIT_TIME = re.compile(r"\d (AM|PM)\b")  # a time with a space a line could wrap at


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


# ---------------------------------------------------------------------------
# Where a line may wrap: after a slash between names, never inside a time (ui.soft_breaks)
# ---------------------------------------------------------------------------
def test_a_line_wraps_after_a_slash_between_names_and_never_inside_a_time():
    assert ui.soft_breaks("Camps/Community/Education") == "Camps/<wbr>Community/<wbr>Education"
    assert ui.soft_breaks("first one tomorrow, 9:00 AM") == "first one tomorrow, 9:00\u00a0AM"
    assert ui.soft_breaks("8:30 AM – 10 PM") == "8:30\u00a0AM – 10\u00a0PM"  # it may still wrap at the dash
    for kept in ("Sat 12/19", "supervisor AM/PM", "N/A", "Mon AM · Thu PM", "a 2 AMP fuse"):
        assert ui.soft_breaks(kept) == kept, kept
    # A plain label (an expander, a button) gets a zero-width space, which nobody sees or hears.
    assert ui.soft_breaks("Camps/Community/Education 9 AM", ui.ZWSP) == \
        "Camps/\u200bCommunity/\u200bEducation 9\u00a0AM"
    assert team_availability.wraps_at_slashes("Mon AM · Camps/Community/Education") == \
        "Mon AM · Camps/\u200bCommunity/\u200bEducation"


def test_todo_rows_keep_a_time_whole_and_break_names_at_a_slash():
    t = todo.Todo(key="nobody", title="Check 2 lessons with no instructor today or tomorrow",
                  when="first one tomorrow, 9:00 AM", icon="no_instructor",
                  detail="tomorrow · Ski lesson · K.G.; Camps/Community/Education · 10:30 AM")
    text = home._todo_text(t)
    assert "9:00\u00a0AM" in text and "10:30\u00a0AM" in text and not SPLIT_TIME.search(text)
    assert "Camps/<wbr>Community/<wbr>Education" in text
    # What an answer did, in its row's place, wraps the same way.
    said = answer.done_html(True, "Confirmed: Ski lesson, Sat Dec 19 at 9:00 AM for Camps/Community/Education")
    assert "9:00\u00a0AM" in said and "Camps/<wbr>Community" in said and not SPLIT_TIME.search(said)


def test_a_shift_offered_and_a_person_whos_free_keep_their_times_whole():
    ev = {"title": "CCE - Camps/Community Day", "start": pd.Timestamp("2026-12-19 09:00"),
          "end": pd.Timestamp("2026-12-19 12:00"), "all_day": False}
    line = offer.offer_line(SimpleNamespace(), {"state": "open", "kind": "staff", "asked": ["pat-ember"],
                                                 "open": ["pat-ember"], "taken": [], "passed": [], "spots": 1}, ev)
    assert "Camps/<wbr>Community Day" in line and not SPLIT_TIME.search(line)
    p = {"staff_id": "pat-ember", "name": "Pat Ember", "role": "instructor", "department": "Camps/Community/Education",
         "hours_this_week": 12.5, "usual": "Usually Mon–Fri", "status": needs_mod.AT_WORK,
         "before": "Rec - Invented Class until 9:45 AM", "after": "CCE - Invented Camp from 1:15 PM"}
    text = needs_view.person_html(p, {"pat-ember": "Level 2"})
    assert "Pat Ember · Level 2" in text and "Camps/<wbr>Community/<wbr>Education" in text
    assert "9:45\u00a0AM" in text and "1:15\u00a0PM" in text and not SPLIT_TIME.search(text)


# ---------------------------------------------------------------------------
# The attention strip: one block on the page, whatever it holds that day
# ---------------------------------------------------------------------------
def _top(at) -> list[tuple[str, str]]:
    """(type, key) of each thing drawn straight in the page's main block, in order."""
    return [(type(n).__name__, str(getattr(n, "key", "") or "")) for n in
            (at.main.children[i] for i in sorted(at.main.children))]


def _strip_box(at):
    [box] = [n for n in (at.main.children[i] for i in sorted(at.main.children))
             if str(getattr(n, "key", "") or "") == "rb_strip_box"]
    return box


def _keys(node, out=None) -> list[str]:
    """The keys of every block inside `node`."""
    out = [] if out is None else out
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        if hasattr(child, "children"):
            out.append(str(getattr(child, "key", "") or ""))
            _keys(child, out)
    return out


def test_the_attention_strip_is_one_block_on_the_page_whatever_it_holds(monkeypatch):
    """A day with something to do (buttons, and links under them) and a day outside the data (one line) draw the
    same things in the same places on the page: only what's inside the strip's box changes, so nothing under it
    is rebuilt and nothing jumps."""
    # Assignments: the Calendar has no strip any more (its chips count the same problems, ui.STRIP_PAGES).
    at = open_as(monkeypatch, "assign", PM, query={"day": C.SAMPLE_ANCHOR_DATE.isoformat()})
    assert errors(at) == []
    busy = _top(at)
    assert "rb_strip" in _keys(_strip_box(at)), "the day's counts are buttons inside the strip's box"
    at.query_params["day"] = "2030-03-04"  # long after the sample: nothing is loaded for it
    at.run()
    assert errors(at) == []
    box = _strip_box(at)
    assert "rb_strip" not in _keys(box) and any("Outside the data" in str(m.value) for m in box.markdown)
    assert _top(at) == busy


def test_the_strip_is_drawn_only_for_the_people_who_plan_on_the_pages_where_they_plan(monkeypatch):
    drawn = []
    monkeypatch.setattr(ui.st, "container", lambda **kw: drawn.append(kw.get("key")))
    ui.attention_strip(SimpleNamespace(view=SimpleNamespace(role="Staff member")), "calendar")
    ui.attention_strip(SimpleNamespace(view=SimpleNamespace(role=PM)), "home")
    assert drawn == []


def test_printing_leaves_out_the_whole_strip():
    printed = access.RESPONSIVE_CSS.split("@media print", 1)[1]
    assert ".st-key-rb_strip_box" in printed


# ---------------------------------------------------------------------------
# The page script: an answered row's receipt keeps its height; the Calendar is measured as the page changes
# ---------------------------------------------------------------------------
def test_an_answered_rows_receipt_keeps_the_rows_height_while_it_shows(monkeypatch):
    script = ui._theme_marker()
    # Rows (st-key-rb_todo_u<urgency>_<row>) are measured as drawn and as they change; a receipt for the same row
    # (st-key-rb_todo_ud_<row>) gets that height as its min-height, released once it goes.
    assert "st-key-rb_todo_u(d|\\d+i?)_([A-Za-z0-9_-]+)" in script
    assert "rowHeights[r.key] = box.getBoundingClientRect().height" in script
    assert "box.style.minHeight = minFor(box, rowHeights[r.key])" in script
    assert "box.style.minHeight = '';" in script
    # A receipt is held straight from the page's change (a class too: a row turned receipt), before the browser
    # paints it; rows are measured again before the next frame.
    assert "attributeFilter: ['class']" in script
    assert "new MutationObserver(function () { holdReceipts(); soon(); })" in script
    assert "requestAnimationFrame(function () { asked = false; fit(); holdRows(); ovAll(); })" in script
    sent = []
    monkeypatch.setattr(ui.st, "html", lambda body, **kw: sent.append(body))
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append(body))
    ui.inject_css()
    assert '[class*="st-key-rb_todo_ud_"] { justify-content:center; }' in "\n".join(sent)


def test_the_calendar_is_measured_again_as_soon_as_the_page_changes():
    script = ui._theme_marker()
    # Before, only every 400 ms: a frame drawn anew showed for a moment at the last place's height.
    assert "soon(); })" in script and "new ResizeObserver(soon)" in script
    assert "pageSwap.observe(main, {childList: true, subtree: true" in script
    assert "watchPage();" in script.split("setInterval", 1)[1]


BLOCK = re.compile(r"<(script|style)\b[^>]*>(.*?)</\1>", re.S)
MARKUP = re.compile(r"<[/\w!]")  # what DOMPurify reads as markup inside a script or style block


def test_every_script_and_style_survives_streamlits_sanitizer(monkeypatch):
    """st.html goes through DOMPurify, which drops a script or style block whose text has a "<" before a letter,
    "/" or "!" (it reads it as markup). One such "<" in a comment, and the whole page script silently never ran:
    no Skip link, no button names, no Calendar sizing, no receipt hold."""
    sent = []
    monkeypatch.setattr(ui.st, "html", lambda body, **kw: sent.append(body))
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append(body))
    ui.inject_css()
    sent.append(access.cookie_script(ui.settings()))
    blocks = [(m.group(1), m.group(2)) for body in sent for m in BLOCK.finditer(body)]
    assert any(kind == "script" and "__rbThemeMarker" in text for kind, text in blocks)
    found = [(kind, text[max(0, h.start() - 60):h.start() + 20]) for kind, text in blocks for h in MARKUP.finditer(text)]
    assert found == []
    # And every block written in the app's code, sent or not on this run.
    for path in sorted((C.ROOT / "roundup").rglob("*.py")):
        for m in BLOCK.finditer(path.read_text(encoding="utf-8")):
            assert not MARKUP.search(m.group(2)), f"{path.name}: {m.group(2)[:80]!r}"


# ---------------------------------------------------------------------------
# About the data: never this computer's user folder
# ---------------------------------------------------------------------------
def test_about_the_data_never_shows_this_computers_user_folder():
    temp = Path(tempfile.gettempdir())
    shown, where = health._folder(temp / "roundup-sample" / "a1b2c3-w2")
    assert (shown, where) == ("roundup-sample/a1b2c3-w2", " in this computer's temp folder")
    assert health._folder(C.ROOT / "data" / "sample") == ("data/sample", "")
    share = Path("/mnt/roundup-share/data")  # on Azure: a mounted share, shown in full
    if not share.is_relative_to(temp) and not share.is_relative_to(C.ROOT):
        assert health._folder(share) == (share.as_posix(), "")
