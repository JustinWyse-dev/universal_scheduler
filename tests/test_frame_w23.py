"""Wave 23's frame: the header's words in the top bar, a pared menu without counts, Start with, and bars that say
words.

- On a computer the header line joins the top bar's corner (Data as of, Viewing as; the dates covered in Data as
  of's title); on a phone the line stays under the bar. "Viewing as …" longer than the corner is cut with "…", its
  full words in its title and spoken name; Data as of is never cut.
- The date is said once: the bar's clock leaves its date out on a page whose h1 names the day (ui.DAY_IN_TITLE).
- Leadership's and program managers' menus are Find and 9 links in 3 groups, with no count on any link; Someone
  called out and Someone's schedule are under More pages.
- Start with (prefs.START_COOKIE, rb_start) keeps only a view's or a program's key, and opens the Calendar or
  Conflicts on a fresh visit to Home's own address; the address always wins, the menu's Home opens Home.
- The day by program's bars never show a mark alone: a problem says it in words first, a block of several says
  "N bookings".
- Program schedules has no attention strip; the all-day items are one quiet line on top of the picture.

Invented names and data only.
"""
from __future__ import annotations

import ast
import html
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import streamlit as st

from roundup import brand, data, prefs, ui
from roundup import config as C

from .test_pages import errors, open_as, run_page
from .test_timeline_labels import _ctx, _lesson, _record

ROOT = Path(__file__).resolve().parents[1]
WORDED = re.compile(r"[^\W\d_]")  # a letter


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


# ---------------------------------------------------------------------------
# a, b, h. The header's words in the top bar's corner
# ---------------------------------------------------------------------------
def _header(monkeypatch, phone: bool, viewing: str = "Viewing as Program manager", show_date: bool = True) -> dict:
    """ui.header drawn with a stand-in context: what it sent, and in which keyed box ("" for none)."""
    snap = SimpleNamespace(window=("2026-12-07", "2027-01-10"), mode="sample", refreshed_at="2026-12-09T00:00:00")
    ctx = SimpleNamespace(snap=snap, view=SimpleNamespace(viewing_as=viewing, programs=[]))
    sent: list[tuple[str, str]] = []
    boxes: list[str] = []

    class Box:
        def __init__(self, key=None, **kw):
            self.key = key

        def __enter__(self):
            boxes.append(self.key)
            return self

        def __exit__(self, *a):
            boxes.pop()

    monkeypatch.setattr(ui.st, "session_state", {})
    monkeypatch.setattr(ui.st, "container", Box)
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append((boxes[-1] if boxes else "", body)))
    monkeypatch.setattr(data, "source_times", lambda s: [])
    monkeypatch.setattr(data, "mountain_today", lambda: date(2026, 12, 9))
    monkeypatch.setattr(ui, "is_phone", lambda: phone)
    ui.header(ctx, show_date=show_date)
    return {"sent": sent}


def _corner(body: str) -> str:
    found = re.search(r'data-corner="([^"]*)"', body)
    assert found, body
    return html.unescape(found.group(1))


def test_on_a_computer_the_headers_words_go_into_the_top_bars_corner(monkeypatch):
    out = _header(monkeypatch, phone=False)
    [(box, body)] = out["sent"]
    # One copy for the bar to take, a block the page never shows at the corner's widths: no header row of its own,
    # and no keyed box (a page's first part is still its own, tests/test_todo.py).
    assert box == "" and "id='rb-meta-src'" in body
    corner = _corner(body)
    assert "Data as of Wed" in re.sub(r"<[^>]+>", "", corner).replace(ui.NBSP, " ")
    assert "Viewing as Program manager" in corner and "Sample data" in corner
    # The dates covered are Data as of's title, never words of their own on the line.
    assert "covers" not in re.sub(r"<[^>]+>", " ", corner) and "title='covers Dec" in corner.replace(ui.NBSP, " ")
    css = ui._frame_css()
    assert (f"@media (min-width: {ui.CORNER_MIN_PX}px) {{ [data-testid=\"stElementContainer\"]:has(#rb-meta-src) "
            "{ display: none !important; } }") in css
    # Narrower, the bar's corner keeps only the time and temperature, and the line shows under the bar.
    drawn: list[str] = []
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: drawn.append(body))
    monkeypatch.setattr(ui.st, "html", lambda body, **kw: drawn.append(body))
    ui.inject_css()
    assert f"@media (max-width: {ui.CORNER_MIN_PX - 1}px) {{ .rb-now .rb-meta-slot {{ display: none; }} }}" in "".join(drawn)
    # The bar has the corner's place, and the page script copies the words into it on every run.
    assert 'class="rb-meta-slot"' in brand.now_html()
    script = brand.bar_script("NAC")
    assert "rb-meta-src" in script and "data-corner" in script and "rbMeta();" in script


def test_on_a_phone_the_header_line_stays_under_the_bar(monkeypatch):
    out = _header(monkeypatch, phone=True)
    [(box, body)] = out["sent"]
    assert box == "" and "rb-meta-src" not in body and "data-corner" not in body
    text = re.sub(r"<[^>]+>", " ", body)
    assert "Data as of 12:00" in text.replace(ui.NBSP, " ") and "Viewing as Program manager" in text


def test_a_long_viewing_as_is_cut_with_an_ellipsis_and_keeps_its_words_in_its_title(monkeypatch):
    long = "Admin viewing as Program manager · Ski & Snowboard, Camps/Community/Education and 3 more"
    corner = _corner(_header(monkeypatch, phone=False, viewing=long)["sent"][0][1])
    found = re.search(r"<span class='rb-corner-as' title='([^']*)' aria-label='([^']*)'>([^<]*)</span>", corner)
    assert found, corner
    title, spoken, shown = (html.unescape(g) for g in found.groups())
    assert title.replace(ui.NBSP, " ") == spoken.replace(ui.NBSP, " ") == long  # its times and names kept whole
    assert shown.endswith("…") and shown.replace(ui.NBSP, " ")[:-1] in long and len(shown) < len(long)
    assert ui.text_px(shown, 12.5) <= ui.CORNER_TEXT_PX
    # Short words stay whole, and Data as of is never cut.
    assert ui.corner_cut("Viewing as Leadership") == "Viewing as Leadership"
    assert "Data as of" in corner and "…" not in corner.split("rb-corner-as")[0]


def test_the_bars_clock_leaves_its_date_out_where_the_h1_names_the_day(monkeypatch):
    out = _header(monkeypatch, phone=False, show_date=False)
    assert "data-date='0'" in out["sent"][0][1]
    assert "rb-no-date" in brand.now_html(show_date=False) and "rb-no-date" not in brand.now_html()
    assert "home" in ui.DAY_IN_TITLE and "conflicts" not in ui.DAY_IN_TITLE


@pytest.mark.parametrize("page, shown", [("home", "0"), ("conflicts", "1")])
def test_app_passes_show_date_false_on_a_page_whose_h1_names_the_day(monkeypatch, page, shown):
    at = run_page(monkeypatch, page, "Leadership")
    assert errors(at) == []
    [src] = [str(m.value) for m in at.markdown if "id='rb-meta-src'" in str(m.value)]
    assert f"data-date='{shown}'" in src
    assert not [m for m in at.markdown if "rb-meta-text" in str(m.value) and "id='rb-meta-src'" not in str(m.value)]


def test_a_page_that_names_the_day_only_in_some_views_can_say_so(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append(body))
    ui.day_in_title()
    assert sent == [f"<span class='{ui.DAY_IN_TITLE_MARK}' hidden></span>"]
    assert ui.DAY_IN_TITLE_MARK in brand.bar_script("NAC")


# ---------------------------------------------------------------------------
# c. The menu: Find and 9 links in 3 groups, no counts
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role, plan", [("Leadership", "sales"), ("Program manager", "availability")])
def test_a_planners_menu_is_find_and_nine_links_in_three_groups(role, plan):
    sections, more = ui.menu_for(role)
    links = [k for _, keys in sections for k in keys]
    assert len(links) == 10 and links[0] == "find" and sections[0] == ("", ["find"])
    assert [t for t, _ in sections if t] == ["Today", "Fix", "Plan"]
    assert dict(sections)["Today"] == ["home", "calendar", "programs"]
    assert dict(sections)["Fix"] == ["conflicts", "needs"]
    assert dict(sections)["Plan"] == ["assign", "team", "staff", plan]
    assert "callout" in more and "my" in more


def test_no_link_in_the_menu_carries_a_count(monkeypatch):
    at = run_page(monkeypatch, "home", "Leadership")
    assert errors(at) == []
    labels = [el.proto.label for el in at.get("page_link")]
    assert labels and not [x for x in labels if re.search(r"\(\d+\)", x)], labels
    # No page title is built with a count either (app.make_pages takes none).
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "make_pages")
    assert not fn.args.args and not [n for n in ast.walk(fn) if isinstance(n, ast.JoinedStr)]
    # A section with no title (Find) draws no heading.
    heads = [re.sub(r"<[^>]+>", "", str(m.value)) for m in at.markdown if "rb-navhead" in str(m.value)]
    assert heads == ["Today", "Fix", "Plan"]


def test_programs_has_no_attention_strip():
    assert "programs" not in ui.STRIP_PAGES


# ---------------------------------------------------------------------------
# d, e. Start with
# ---------------------------------------------------------------------------
def test_rb_start_keeps_only_a_views_or_a_programs_key():
    for kept in ("center", "week", "decide", "program:ski", "program:rec"):
        assert prefs.start_dump(kept) == kept and prefs.start_parse(kept) == kept
        assert f"{prefs.START_COOKIE}={kept};" in prefs.start_cookie_js(kept)
    for refused in ("Pat Example", "program:Pat Example", "program:staff-0042", "staff-0042", "program:", "home",
                    "week; path=/", "program:ski,rec"):
        assert prefs.start_dump(refused) == "" and prefs.start_parse(refused) == ""
        with pytest.raises(ValueError):
            prefs.start_cookie_js(refused)
    assert prefs.start_program("program:equestrian") == "equestrian" and prefs.start_program("week") == ""


def test_remember_start_refuses_a_name_and_saves_a_pick_once(monkeypatch):
    state: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(st, "context", SimpleNamespace(cookies={}))
    assert not prefs.remember_start("Pat Example") and state == {}
    assert prefs.remember_start("week")
    assert state == {prefs.START_SAVED: "week", prefs.START_WRITE: "week"} and prefs.start_choice() == "week"
    state.pop(prefs.START_WRITE)
    assert prefs.remember_start("week") and prefs.START_WRITE not in state  # nothing new to save


def test_start_with_is_in_the_side_menu_for_planners_only(monkeypatch):
    """One select, "Open Roundup on", with help saying what it does (Wave 23 recheck: two selects whose purpose wasn't
    plain): the whole center today, a program today, this week's calendar, decisions waiting."""
    at = run_page(monkeypatch, "home", "Leadership")
    assert errors(at) == []
    [box] = [s for s in at.sidebar.selectbox if s.label == ui.START_LABEL]
    assert box.value == "center" and "next time" in (box.help or "")  # Leadership opens on the whole center
    assert box.options[0] == "Whole center today" and box.options[-2:] == ["This week's calendar", "Decisions waiting"]
    assert "Recreation today" in box.options and "Ski & Snowboard today" in box.options
    assert not [s for s in at.sidebar.selectbox if "Program to start with" in s.label]
    box.set_value("program:rec").run()
    assert at.session_state[prefs.START_SAVED] == "program:rec"
    staff = run_page(monkeypatch, "home", "Staff member")
    assert not [s for s in staff.sidebar.selectbox if s.label == ui.START_LABEL]


def test_a_program_managers_open_roundup_on_offers_my_programs():
    view = SimpleNamespace(programs=["Equestrian"], role="Program manager")
    assert ui.start_options(view) == ["center", "program:equestrian", "week", "decide"]
    lead = ui.start_options(SimpleNamespace(programs=[], role="Leadership"))
    assert "program:rec" in lead and "program:ski" in lead
    assert ui.start_words("program:rec") == "Recreation today" and ui.start_words("program:rec", True) == "Recreation"


def test_start_with_says_its_choices_shorter_with_larger_text(monkeypatch):
    """A select box never wraps: with larger text the side menu's Open Roundup on says its choices shorter, a program
    by its name alone."""
    monkeypatch.setattr(ui, "text_scale", lambda: 1.5)
    at = open_as(monkeypatch, "home", "Leadership")
    assert errors(at) == []
    [box] = [s for s in at.sidebar.selectbox if s.label == ui.START_LABEL]
    assert {*ui.START_SHORT.values(), "Recreation"} <= set(box.options)
    assert all(len(ui.START_SHORT[k]) < len(ui.START_WORDS[k]) for k in ui.START_WORDS)


def test_start_with_offers_programs_not_the_operations_calendars():
    view = SimpleNamespace(programs=["Equestrian"], role="Program manager")
    offered = ui.start_programs(view)
    assert offered[0] == "Equestrian" and "Recreation" in offered and "Ski & Snowboard" in offered
    assert not {"Lodge", "Equipment", "Volunteers"} & set(offered)
    assert ui.start_default(view) == "program:equestrian"
    assert ui.start_default(SimpleNamespace(programs=[], role="Leadership")) == "center"


def _switches(monkeypatch) -> list[str]:
    went: list[str] = []
    monkeypatch.setattr(st, "switch_page", lambda page, **kw: went.append(page.url_path))
    return went


def test_start_with_this_weeks_calendar_opens_the_calendar_on_a_fresh_visit(monkeypatch):
    went = _switches(monkeypatch)
    at = open_as(monkeypatch, "home", "Leadership", **{prefs.START_SAVED: "week"})
    assert errors(at) == [] and went == ["calendar"]
    # The menu's Home (a click inside the session) always opens Home.
    went.clear()
    at.run()
    assert went == []


def test_start_with_decisions_waiting_opens_conflicts(monkeypatch):
    went = _switches(monkeypatch)
    open_as(monkeypatch, "home", "Program manager", **{prefs.START_SAVED: "decide"})
    assert went == ["conflicts"]


@pytest.mark.parametrize("query", [{"cal": "rec"}, {"day": "2026-12-30"}])
def test_the_address_always_wins_over_start_with(monkeypatch, query):
    went = _switches(monkeypatch)
    at = open_as(monkeypatch, "home", "Leadership", query, **{prefs.START_SAVED: "week"})
    assert errors(at) == [] and went == []


def test_start_with_is_only_for_planners_and_only_from_home(monkeypatch):
    went = _switches(monkeypatch)
    open_as(monkeypatch, "home", "Staff member", **{prefs.START_SAVED: "week"})
    open_as(monkeypatch, "conflicts", "Leadership", **{prefs.START_SAVED: "week"})
    open_as(monkeypatch, "home", "Leadership", **{prefs.START_SAVED: "center"})
    assert went == []


# ---------------------------------------------------------------------------
# f. The day by program's bars never show a mark alone
# ---------------------------------------------------------------------------
def _all_steps(bar: dict) -> list[str]:
    inside, after = ui.label_steps(bar)
    return inside + after


def test_a_fine_bar_steps_down_to_its_name_and_time_never_its_mark_alone():
    ctx = _ctx(_lesson(event_id="les-1", title="AR - Morning Group", code="AR", staff=["sawyer-tamarack"]))
    bar = ui._single("rec", _record(ctx, "les-1"), ctx)
    steps = _all_steps(bar)
    assert steps and all(WORDED.search(t) for t in steps), steps
    assert "✓ Archery 9:00" in steps and steps[len(ui.label_steps(bar)[0]) - 1] == "Archery"


def test_a_conflict_bar_says_conflict_in_words_first():
    ctx = _ctx(_lesson(event_id="les-1", title="AR - Morning Group", code="AR", staff=["sawyer-tamarack"]))
    ctx.__dict__["conflict_ids"] = {"les-1"}
    bar = ui._single("rec", _record(ctx, "les-1"), ctx)
    inside, after = ui.label_steps(bar)
    assert all(WORDED.search(t) for t in inside + after), inside + after
    assert all(t.startswith(ui.CONFLICT_WORDS) for t in inside + after), inside + after
    assert inside[-1] == ui.CONFLICT_WORDS and f"{ui.CONFLICT_WORDS} · Archery 9:00" in inside
    assert "✓" not in " ".join(inside)  # never Ready beside a conflict


def test_a_bar_with_no_instructor_says_it_in_words_first():
    ctx = _ctx(_lesson(event_id="les-1", title="AR - Morning Group", code="AR", staff=[], notes="NOT STAFFED"))
    bar = ui._single("rec", _record(ctx, "les-1"), ctx)
    inside, _ = ui.label_steps(bar)
    assert all(t.startswith("✕ No instructor") for t in inside), inside
    assert inside[-1] == "✕ No instructor"


def test_a_block_of_four_says_four_bookings_and_its_problem_in_words():
    rows = [_lesson(event_id=f"les-{n}", staff=["sawyer-tamarack"] if n else [], notes="" if n else "NOT STAFFED")
            for n in range(4)]
    ctx = _ctx(*rows)
    ctx.__dict__["conflict_ids"] = {"les-1"}
    block = ui._cluster("ski", [_record(ctx, f"les-{n}") for n in range(4)], ctx)
    steps = _all_steps(block)
    assert all(WORDED.search(t) for t in steps), steps
    assert "▦" not in " ".join(steps) and "▦" not in block["code"]
    assert "✕ 1 needs an instructor · ⚠︎ Conflict · 4 bookings" in steps
    assert steps[0].startswith("✕ 1 needs an instructor · ⚠︎ Conflict · 4 ")
    fine = ui._cluster("ski", [_record(_ctx(*rows[1:]), f"les-{n}") for n in range(1, 4)], None)
    assert ui.label_steps(fine)[0] == ["3 lessons", "3 bookings"]


def test_the_day_timeline_has_no_marks_caption(monkeypatch):
    ctx = _ctx(_lesson(event_id="les-1"))
    captions: list[str] = []
    monkeypatch.setattr(ui.st, "session_state", {})
    monkeypatch.setattr(ui, "_allday_strip", lambda *a, **kw: None)
    monkeypatch.setattr(ui.st, "altair_chart", lambda chart, **kw: None)
    monkeypatch.setattr(ui.st, "caption", lambda text, **kw: captions.append(text))
    monkeypatch.setattr(data, "mountain_now", lambda: pd.Timestamp("2026-12-09 09:00"))
    ui.day_timeline(ctx.snap.events, date(2026, 12, 9), ctx, "home")
    assert captions == [] and not hasattr(ui, "MARKS_KEY")


# ---------------------------------------------------------------------------
# The all-day items: one quiet line on top of a picture
# ---------------------------------------------------------------------------
def _allday(**kw) -> dict:
    base = {"title": "Sample stay", "event_type": "lodge stay", "status": "confirmed", "cal": "lodge",
            "start": pd.Timestamp("2026-12-09"), "end": pd.Timestamp("2026-12-10"), "all_day": True}
    return {**base, **kw}


def test_the_all_day_line_counts_by_kind():
    rows = pd.DataFrame([_allday(status="estimate"), _allday(status="estimate", event_type="day group"),
                         _allday(status="hold"), _allday(), _allday(), _allday(), _allday(event_type="closure")])
    assert ui.allday_words(rows) == "3 lodge stays, 2 estimates, 1 hold and 1 more"
    assert ui.allday_words(pd.DataFrame([_allday(status="hold")])) == "1 hold"
    assert ui.allday_words(pd.DataFrame()) == ""


def test_the_all_day_line_is_drawn_once_above_the_picture(monkeypatch):
    drawn: list[tuple] = []
    state: dict = {ui.RUNS_KEY: 3}
    monkeypatch.setattr(ui.st, "session_state", state)
    monkeypatch.setattr(ui, "_allday_strip", lambda all_day, page="", day=None, ctx=None, events=None:
                        drawn.append((page, day, None if all_day is None else len(all_day))))
    events = pd.DataFrame([{**_allday(status="hold"), "event_id": "a1", "staff": [], "department": "Lodge"}])
    day = date(2026, 12, 9)
    monkeypatch.setattr(ui, "allday_on", lambda ev, d: ev)
    ui.banner_line(events, day, "home")
    assert drawn == [("home", day, 1)]
    monkeypatch.setattr(ui, "timeline_items", lambda *a, **kw: ([], events))
    monkeypatch.setattr(ui.st, "info", lambda *a, **kw: None)
    ui.day_timeline(events, day, SimpleNamespace(), "home")
    assert drawn == [("home", day, 1)]  # said above it already: one line
    state[ui.RUNS_KEY] = 4  # the next run, with no line above the picture: the timeline draws it
    ui.day_timeline(events, day, SimpleNamespace(), "home")
    assert drawn[-1] == ("home", day, 1) and len(drawn) == 2
