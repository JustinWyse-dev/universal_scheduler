"""Home, To do and the TV board look finished and answer calmly: an answer stays where it was given (no toast),
the approvals tile opens Team availability in one run, tiles are a number and a few words, Vehicles & rooms
cards are one height and wrap instead of squeezing their words, every Time blocks cell names its block, and
what waits for approval is worked out once a run. Invented data only; the pages run in sample mode with
data/raw/ pointed at an empty folder."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import avail
from roundup import config as C
from roundup import data, planning, todo, ui
from roundup.views import answer, home, offer

from .conftest import person, staff_df
from .test_pages import errors, h1s, run_page

PM, STAFF = "Program manager", "Staff member"
APP = Path(__file__).resolve().parents[1] / "app.py"
NOW = datetime(2026, 12, 16, 7, 0)  # a Wednesday morning in the sample's weeks, before the day's first lesson


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)  # never the real time of day


def _blocks(node, out=None) -> list:
    """Every block under `node`, in the order the page draws them."""
    out = [] if out is None else out
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        if hasattr(child, "children"):
            out.append(child)
            _blocks(child, out)
    return out


def _texts(node) -> str:
    """The markdown inside a block, as one string."""
    return " ".join(str(m.value) for m in node if getattr(m, "type", "") == "markdown")


# ---------------------------------------------------------------------------
# An answer stays where it was given: no toast, and in its row's place
# ---------------------------------------------------------------------------
def test_confirm_on_home_says_so_in_the_rows_place_and_never_toasts(monkeypatch):
    at = run_page(monkeypatch, "home", STAFF)
    assert errors(at) == []
    rows = [b for b in _blocks(at.main) if str(b.key or "").startswith("rb_todo_u")]
    yes = next(((i, b) for i, r in enumerate(rows) for b in r if getattr(b, "type", "") == "button"
                 and str(b.key or "").endswith("-yes")), None)
    if yes is None:
        pytest.skip("No shift to confirm in the sample on this date")
    place, button = yes
    before = _texts(rows[place])
    button.click().run()
    assert errors(at) == []
    assert list(at.toast) == []  # nothing pops up and slides away
    rows = [b for b in _blocks(at.main) if str(b.key or "").startswith("rb_todo_u")]
    done = [i for i, r in enumerate(rows) if str(r.key).startswith("rb_todo_ud_")]
    assert done == [place], [r.key for r in rows]
    card = rows[place]
    assert "Confirmed: " in _texts(card)
    # About the row's height, so the rows below hardly move: the row's own time and place stay under the
    # words, and its Details stay one click away.
    meta = re.search(r"<div class='rb-todo-meta'>(.*?)</div>", _texts(card))
    assert meta and meta.group(1) and meta.group(1) in before
    [see] = [b for b in card if getattr(b, "type", "") == "button"]
    assert see.label == "Details" and "rb_todo_u" not in str(see.key)  # never styled as a card itself
    # It says what happened once, and is gone at the next click.
    assert sum("Confirmed: " in str(m.value) for m in at.markdown) == 1
    at.run()
    assert not any("Confirmed: " in str(m.value) for m in at.markdown)


def test_rows_keep_their_places_from_one_run_to_the_next():
    D = home.DONE_AT
    # The first run, or nothing in common with the last: drawn afresh, in order.
    assert home.placed([], ["a", "b"]) is None
    assert home.placed(["x", "y"], ["a", "b"]) is None
    # A row answered keeps its place for what the answer did; the rows after it keep theirs.
    assert home.placed(["a", "b", "c"], ["b", "c"], {"a"}) == [D + "a", "b", "c"]
    # One answer after another: each keeps its place while answers keep coming...
    assert home.placed([D + "a", "b", "c"], ["c"], {"a", "b"}) == [D + "a", D + "b", "c"]
    # ...and the next other click empties those places at once, without moving the rows under them.
    assert home.placed([D + "a", D + "b", "c"], ["c"]) == ["", "", "c"]
    assert home.placed(["", "", "c"], ["c"]) == ["", "", "c"]
    # A row that went another way leaves its place empty; a new row takes an empty place before the rows it
    # comes before, or goes after them all.
    assert home.placed(["a", "b", "c"], ["a", "c"]) == ["a", "", "c"]
    assert home.placed(["", "b"], ["x", "b"]) == ["x", "b"]
    assert home.placed(["a", "b"], ["a", "b", "x"]) == ["a", "b", "x"]
    # Rows in another order, or a new row before the others with no place for it: drawn afresh.
    assert home.placed(["a", "b"], ["b", "a"]) is None
    assert home.placed(["a", "b"], ["x", "a", "b"]) is None
    # An answer that didn't go through leaves its row where it is (the row says why).
    assert home.placed(["a", "b"], ["a", "b"], {"a"}) == ["a", "b"]
    # Empty places at the end go once they are empty already: nothing comes after them.
    assert home.placed(["a", D + "b"], ["a"]) == ["a", ""]
    assert home.placed(["a", ""], ["a"]) == ["a"]
    assert home.placed([D + "a"], []) == [""] and home.placed([""], []) == []


def _layout(block) -> list[str]:
    """What each place in a block holds, in order: a block's key (or "block"), or an element's type."""
    out = []
    for i in sorted(block.children):
        c = block.children[i]
        out.append(str(getattr(c, "key", "") or "block") if hasattr(c, "children") else str(getattr(c, "type", "?")))
    return out


def _page(at) -> list[str]:
    """_layout() of the page itself, leaving out the hidden list of button names the footer adds when there are
    any (the last thing on the page: nothing comes after it to move)."""
    kids = [at.main.children[i] for i in sorted(at.main.children)]
    return [k for k, c in zip(_layout(at.main), kids) if 'id="rb-btn-names"' not in str(getattr(c, "value", ""))]


def _block(at, key: str):
    found = [b for b in _blocks(at.main) if getattr(b, "key", None) == key]
    return found[0] if found else None


def _answer_in(at, row_key: str):
    """The Confirm (or Confirm all) button in the To do row with this key, if it has one."""
    row = _block(at, row_key)
    return next((b for b in row if getattr(b, "type", "") == "button"
                 and str(b.key or "").endswith(("-yes", "-all"))), None) if row is not None else None


def test_answers_one_after_another_leave_every_other_row_in_its_place(monkeypatch):
    """Each answer shows in its own row's place, earlier answers stay in theirs while answers keep coming, and
    the next other click empties those places at once: no other row (nor anything under To do) ever moves into
    another's place, where Streamlit would show the old row's buttons for a moment."""
    # A day ahead: the confirms To do lists aren't that day's bookings, which have Confirm on the booking itself. On a
    # phone the page is one column, so To do is one of the page's own places.
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = run_page(monkeypatch, "home", STAFF, {"day": (NOW.date() + timedelta(days=3)).isoformat()})
    assert errors(at) == []
    more = next((b for b in at.button if b.key == "home_todo_more"), None)
    if more is not None:  # every row of To do (it shows two here)
        more.click().run()
    page = _page(at)
    assert page.count("home_todo_list") == 1  # To do is one block of its own

    def rows_of() -> list[str]:  # To do's places, without "Show fewer" under them (it goes once 3 rows are left)
        found = _layout(_block(at, "home_todo_list"))
        return found[:-1] if found and found[-1] == "button" else found
    start = rows_of()
    rows = [k for k in start if k.startswith("rb_todo_u")]
    can = [k for k in rows if _answer_in(at, k) is not None]
    if len(can) < 2:
        pytest.skip("Fewer than two shifts to confirm in the sample on this date")
    expected = list(start)
    for row in can[:2]:
        _answer_in(at, row).click().run()
        assert errors(at) == []
        now = rows_of()
        expected[start.index(row)] = "rb_todo_ud_" + row.rsplit("_", 1)[1]  # its answer, in its place
        assert now == expected, (now, expected)
        assert _page(at) == page
    at.run()  # the next other click: the answers go, their places stay, empty
    now = rows_of()
    assert now == ["empty" if k.startswith("rb_todo_ud_") else k for k in expected], now
    assert not any("Confirmed: " in str(m.value) for m in at.markdown)
    assert _page(at) == page


def test_shifts_you_offered_keep_one_place_on_home(monkeypatch):
    """Nothing offered, something offered, the Withdraw's words in its row's place, nothing again: one place on
    Home all along, so nothing under it moves into another's place."""
    from .test_offers import SOON, _free_need
    from .test_todo import _button, _store
    at = run_page(monkeypatch, "home", PM)
    assert errors(at) == []
    db = _store(at)
    staff = data.load_snapshot("sample").staff
    sid = staff.loc[staff["role"] != "volunteer", "staff_id"].iloc[0]
    e, kind = _free_need(db, sid, SOON, dept="Recreation", drafts=True)
    if e is None:
        pytest.skip("No open Recreation shift in the sample")
    page = _page(at)
    if "home_todo_list" in page:  # To do drawn open (nothing in it)
        at_place = page.index("home_todo_list") + 1
    else:  # a program manager's To do, folded one click away: the shifts offered come right under the fold
        kids = [at.main.children[i] for i in sorted(at.main.children)]
        at_place = next(i for i, c in enumerate(kids) if str(getattr(c, "label", "")).startswith("All of To do")) + 1
    assert page[at_place] == "empty"  # nothing offered yet: an empty place
    db.offer_shift(PM, e["event_id"], kind, [sid])
    at.run()
    assert errors(at) == []
    shown = _page(at)
    assert len(shown) == len(page) and shown[at_place] == "home_offered_list"
    offered = _layout(_block(at, "home_offered_list"))
    [row] = [k for k in offered if k.startswith("rb_offer_")]
    _button(at, "-wd").click().run()
    assert errors(at) == []
    after = _layout(_block(at, "home_offered_list"))
    assert after[offered.index(row)] == "markdown" and not any(k.startswith("rb_offer_") for k in after)
    assert any("Withdrew the offer" in str(m.value) for m in at.markdown)
    assert len(_page(at)) == len(page)
    at.run()
    assert _page(at) == page  # an empty place again


def test_my_schedule_says_what_an_answer_did_where_it_shows_it_and_never_toasts(monkeypatch):
    at = run_page(monkeypatch, "my", STAFF)
    yes = next((b for b in at.button if str(b.key or "").endswith("-yes")), None)
    if yes is None:
        pytest.skip("No shift to confirm in the sample on this date")
    yes.click().run()
    assert errors(at) == []
    assert list(at.toast) == []
    assert any("Confirmed: " in str(m.value) for m in at.markdown)


def test_an_answer_belongs_to_the_list_it_was_given_on(monkeypatch):
    """Home's To do takes its own answers (and one given nowhere in particular); "Shifts you offered" takes
    its own. Each is taken once."""
    import streamlit as st
    state: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    answer.say(True, "Withdrew the offer for AR - Open Group.", ("offered", 1))
    assert answer.take_done("todo") is None and state  # not To do's: left for its own list
    assert answer.take_done("offered") == answer.Done(True, "Withdrew the offer for AR - Open Group.", 1)
    assert answer.take_done("offered") is None and not state
    answer.say(False, "Sorry.")
    assert answer.take_done("offered") is None
    assert answer.take_done("todo") == answer.Done(False, "Sorry.", None)


# ---------------------------------------------------------------------------
# The approvals tile: one run to Team availability
# ---------------------------------------------------------------------------
NAV_RUNNER = '''
import os, runpy
import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

_navigation = st.navigation


def _pick(pages, *args, **kwargs):
    """The page the browser asked for (st.switch_page), else ROUNDUP_TEST_PAGE (as tests/apps/page_runner.py)."""
    nav = _navigation(pages, *args, **kwargs)
    flat = [p for group in pages.values() for p in group] if isinstance(pages, dict) else list(pages)
    ctx = get_script_run_ctx()
    asked = ctx.page_script_hash if ctx else ""
    if any(p._script_hash == asked for p in flat):
        return nav
    want = os.environ.get("ROUNDUP_TEST_PAGE", "")
    want = "" if want == "home" else want
    for page in flat:
        if page.url_path == want:
            nav._can_be_called = False
            page._can_be_called = True
            return page
    return nav


st.navigation = _pick
try:
    runpy.run_path({app!r}, run_name="__main__")
finally:
    st.navigation = _navigation
'''


def test_the_approvals_tile_opens_team_availability_without_drawing_home_again(monkeypatch, tmp_path):
    runner = tmp_path / "nav_runner.py"
    runner.write_text(NAV_RUNNER.format(app=str(APP)), encoding="utf-8")
    drawn = []
    real = home.render
    monkeypatch.setattr(home, "render", lambda ctx: drawn.append(1) or real(ctx))
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "home")
    at = AppTest.from_file(str(runner), default_timeout=120)
    at.query_params["as"] = "manager"
    at.query_params["programs"] = "equestrian,rec"
    at.run()
    assert errors(at) == [] and drawn == [1]
    assert at.session_state["view_role"] == PM
    tile = at.button(key="home_appr_review")  # To approve's Review, in the rail
    tile.click().run()
    assert errors(at) == []
    assert h1s(at) and h1s(at)[0].startswith("Team availability")
    assert drawn == [1]  # Home was not drawn on the way: the switch happened in the click itself
    assert "_rb_goto" not in at.session_state
    # Still the program manager, with the same programs: a page switch had dropped "View as" to Leadership.
    assert at.session_state["view_role"] == PM
    assert at.session_state["view_depts"] == ["Equestrian", "Recreation"]
    assert at.query_params["as"] == "manager"


# ---------------------------------------------------------------------------
# Tiles: a number and two or three words, the rest in their help
# ---------------------------------------------------------------------------
def _draw_tiles(tiles: list[dict]) -> None:
    """home._tiles alone, as any Home that has tiles draws them (AppTest.from_function's script)."""
    from datetime import date as _date

    from roundup.views import home as _home
    _home._tiles(tiles, _date(2026, 12, 16))


@pytest.mark.parametrize("role", ["Leadership", PM, "Volunteer team", "Lodge & operations", "Group reservations"])
def test_every_tile_is_a_number_and_a_few_words(role):
    """Each role's tiles (home.day_tiles), drawn by home._tiles: whatever Home draws them, each is a number and a few
    words, with its help."""
    from .test_home import _ctx, _day_tiles
    found = _day_tiles(_ctx(role))
    at = AppTest.from_function(_draw_tiles, args=(found,), default_timeout=60)
    at.run()
    assert errors(at) == []
    tiles = [b for b in at.button if str(b.key or "").startswith("rb_kpi_")]
    assert len(tiles) == len(found) >= 4
    for b in tiles:
        found_ = re.fullmatch(r"\*\*(\d+)\*\* (.+)", b.label)
        assert found_, b.label
        words = found_.group(2).split()
        assert 1 <= len(words) <= 3, b.label
        # One line in the narrowest tile, so no tile's words wrap while the others' don't.
        assert len(found_.group(2)) <= home.TILE_WORDS_MAX, b.label
        assert b.help, b.label  # what it counts, in full
        n = int(found_.group(1))
        assert not (n == 1 and words[-1] in ("bookings", "conflicts", "groups", "rooms")), b.label  # real plurals
        assert not (n == 1 and words[0] == "need") and not (n != 1 and words[0] == "needs"), b.label
    if role == PM:
        [approve] = [b for b in tiles if b.label.endswith(" to approve")]
        assert approve.help.endswith("Open Team availability.")


@pytest.mark.parametrize("role, prefix", [("Lodge & operations", "lodge-count-"), ("Group reservations", "groups-count-")])
def test_lodge_and_groups_count_lines_say_a_number_and_a_few_words(monkeypatch, role, prefix):
    """Lodge & operations and Group reservations have count lines in place of tiles: each count a number and its
    words in a real plural ("1 room booking", "3 holds to follow up")."""
    at = run_page(monkeypatch, "home", role)
    assert errors(at) == []
    counts = [b for b in at.button if str(b.key or "").startswith(prefix)]
    assert len(counts) >= 2
    for b in counts:
        text = b.label.replace(ui.NBSP, " ").removesuffix(" ·")
        found = re.fullmatch(r"(?:\u26a0\ufe0e )?(\d+) ([a-z ]+?)(?:,.*)?", text)
        assert found, b.label
        n, words = int(found.group(1)), found.group(2).split()
        assert not (n == 1 and words[0].endswith("s") and words[0] not in ("lodge",)), b.label
        assert not (n == 1 and words[-1] in ("bookings", "conflicts", "groups", "stays", "trips")), b.label
        assert not (n != 1 and words[-1] in ("booking", "conflict", "group", "stay", "trip")), b.label


# ---------------------------------------------------------------------------
# Vehicles & rooms: cards of one height that wrap rather than squeeze
# ---------------------------------------------------------------------------
def test_vehicles_and_rooms_cards_are_one_height_and_wrap(monkeypatch):
    # Home's Vehicles & rooms tab (a program manager's and Leadership's; Lodge & operations' Home is its resource day).
    at = run_page(monkeypatch, "home", "Leadership")
    assert errors(at) == []
    [grid] = [g for g in at.grid if g.key == "home_vr"]
    assert grid.column_count == 3 and grid.wrap is True  # three side by side, fewer where they don't fit
    assert grid.border is True  # each card is a bordered cell, and the cells in a row are one height
    assert grid.min_column_width == home.RESOURCE_CARD_PX  # default text size
    cards = [grid.children[i] for i in sorted(grid.children)]
    assert len(cards) == 3
    assert "in use" in _texts(cards[0]) and "Rooms" in _texts(cards[1]) and "rooms booked" in _texts(cards[2])


def test_a_card_needs_more_room_with_larger_text(monkeypatch):
    from roundup import ui
    monkeypatch.setattr(ui, "text_scale", lambda: 1.5)
    at = run_page(monkeypatch, "home", "Leadership")
    assert errors(at) == []
    [grid] = [g for g in at.grid if g.key == "home_vr"]
    assert grid.min_column_width == round(home.RESOURCE_CARD_PX * 1.5)


# ---------------------------------------------------------------------------
# Time blocks: every cell names its block (a phone shows each row as a card)
# ---------------------------------------------------------------------------
def test_every_time_blocks_cell_names_its_block(monkeypatch):
    at = run_page(monkeypatch, "home", "Leadership")
    assert errors(at) == []
    assert at.session_state["home_view"] == "By program"  # Leadership opens on the center board's day by program
    at.segmented_control(key="home_view").set_value("Time blocks").run()
    assert errors(at) == []
    [board] = [m.value for m in at.markdown if "rb-overlay" in str(m.value)]
    heads = re.findall(r"<th scope='col'>(.*?)</th>", board)[1:]  # after "Calendar"
    cells = re.findall(r"<td([^>]*)>", board)
    assert cells and heads
    labels = [re.search(r'data-label="([^"]*)"', c) for c in cells]
    assert all(labels), "a time block cell without its block's name"
    # Row by row, the cells name the blocks in the heading's order.
    assert [m.group(1) for m in labels[:len(heads)]] == heads
    # The board keeps the classes the shared look styles (and the phone's card layout reads).
    assert "<div class='rb-board-wrap rb-overlay'" in board and "<table class='rb-board'>" in board
    assert "<thead>" in board and "<tbody>" in board and "class='rb-name'" in board


# ---------------------------------------------------------------------------
# Slashes: "Camps/Community/Education" breaks at a slash, never mid-word
# ---------------------------------------------------------------------------
def test_names_joined_by_slashes_break_at_a_slash():
    assert ui.soft_breaks("Camps/Community/Education") == "Camps/<wbr>Community/<wbr>Education"
    assert ui.soft_breaks("Sat 12/19") == "Sat 12/19"  # a date keeps its slash
    assert ui.soft_breaks("supervisor AM/PM; Thu") == "supervisor AM/PM; Thu"  # so does a short pair
    t = todo.Todo(key="approve", title="Approve 1 time-off request in Camps/Community/Education",
                  detail="Asked 12/14 for Camps/Community/Education", icon="approve")
    text = home._todo_text(t)
    assert text.count("Camps/<wbr>Community/<wbr>Education") == 2 and "12/14" in text
    ev = {"title": "CCE - Camps/Community Day", "start": pd.Timestamp("2026-12-19 09:00"),
          "end": pd.Timestamp("2026-12-19 12:00"), "all_day": False}
    line = offer.offer_line(SimpleNamespace(), {"state": "open", "kind": "staff", "asked": ["pat-ember"],
                                                 "open": ["pat-ember"], "taken": [], "passed": [], "spots": 1}, ev)
    assert "Camps/<wbr>Community Day" in line and "Offered to 1 person · waiting" in line


def test_a_requests_dates_keep_each_month_with_its_day():
    """"Jan 11 – Feb 7" may break at the dash, never between "Feb" and its 7."""
    assert avail.period_text({"first_day": "2027-01-11", "last_day": "2027-02-07"}) == "Jan\u00a011 – Feb\u00a07"


# ---------------------------------------------------------------------------
# What waits for approval: worked out once per run
# ---------------------------------------------------------------------------
def test_waiting_for_is_worked_out_once_per_context_and_time(monkeypatch):
    calls = []
    real = avail.waiting
    monkeypatch.setattr(avail, "waiting", lambda *a, **k: calls.append(k.get("now")) or real(*a, **k))
    staff = staff_df(person("pat-ember", name="Pat Ember", department="Recreation"))
    snap = SimpleNamespace(staff=staff, events=pd.DataFrame())
    ctx = SimpleNamespace(plans=planning.Plans(), snap=snap, view=SimpleNamespace(programs=["Recreation"]))
    first = avail.waiting_for(ctx)
    assert avail.waiting_for(ctx) == first and len(calls) == 1
    avail.waiting_for(ctx, NOW)
    avail.waiting_for(ctx, NOW)
    assert len(calls) == 2  # once more, for the To do's own time
    avail.waiting_for(ctx)["answers"].append("changed")  # a caller's copy: what is kept stays as it was
    assert avail.waiting_for(ctx) == first and len(calls) == 2
    ctx.plans = planning.Plans()  # new plans (after a save): worked out again
    avail.waiting_for(ctx)
    assert len(calls) == 3
    ctx.view.programs = ["Equestrian"]  # other programs: their own count
    avail.waiting_for(ctx)
    assert len(calls) == 4

    class Slotted:  # nowhere to keep it: worked out every time
        __slots__ = ("plans", "snap", "view")

    bare = Slotted()
    bare.plans, bare.snap, bare.view = planning.Plans(), snap, SimpleNamespace(programs=[])
    avail.waiting_for(bare)
    avail.waiting_for(bare)
    assert len(calls) == 6


def test_a_managers_home_works_out_what_waits_once(monkeypatch):
    """The menu's number, the approvals tile and the rail share one count; To do works out its own (with the
    time, for drafts and shifts someone can't make)."""
    calls = []
    real = avail.waiting
    monkeypatch.setattr(avail, "waiting", lambda *a, **k: calls.append(k.get("now")) or real(*a, **k))
    at = run_page(monkeypatch, "home", PM)
    assert errors(at) == []
    assert calls.count(None) == 1, calls
    assert len(calls) <= 2, calls
