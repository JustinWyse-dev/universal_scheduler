"""Wave 23: Leadership's and program managers' Home is three parts (the title row, the day as one picture, and on the
right Needs you today over This week) and nothing under them.

a. Leadership's Whole center draws none of the parts it lost (the scoreboard, "Show the day as", the next 14 days,
   Only Leadership decides, To approve, the key line, Who's working, To do, the shifts offered).
b. A program manager's Home draws exactly the title row, one picture, Needs you today and This week (found by their
   keys), and none of the old parts' keys.
c. Needs you today lists at most three needs, then "N more"; the Waiting row comes last and isn't counted.
d. Showing's choices are names only (no mark, no number).
e. Home's Team day draws no button in its Open row (its fixes are in Needs you today); the Calendar's Staff lanes keep
   theirs.
f. On a phone Whole center is the day itself, a list in time order, and nothing keyed home-sb-*.
g. roundup/overlay.py is gone (Time blocks left Home), and nothing imports it.
h. The helpers Home stopped calling are gone (lead item L6); the ones other Homes still call stay.
i. tests/layout_check.py measures Home's first screen at 1366x768 (lead item L11).

The pages run in sample mode with data/raw/ pointed at an empty folder and the clock pinned (sample_only); the
sample's invented names are never written here, and bookings are found by what they are."""
from __future__ import annotations

import ast
import re
from datetime import date

import pandas as pd
import pytest

from roundup import config as C
from roundup import fixfirst, ui
from roundup.views import home, home_rail, manager_home, team_day

from .test_home import LEAD, PM, TODAY, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_home_round2 import _home
from .test_manager_boards import _order, _popover_labels
from .test_pages import errors
from .test_team_day import DAY as TD_DAY
from .test_team_day import _ctx as td_ctx
from .test_team_day import _lesson as td_lesson

WHOLE = manager_home.WHOLE
GONE_WORDS = ("Programs today, worst first", "Show the day as", "Next 14 days", "Only Leadership decides",
              "Also waiting", "To approve", "Marks:", "Who's working", "All of To do", "Shifts you offered")
# Every part Home used to draw under the title, by its key: none is drawn now.
GONE_KEYS = ("rb_hold_home_chips", "home_chips", "home_filters", "home_program_row", "home_week_strip",
             "home_appr_home", "home_lead_home", "home_under_links", "rb_hold_home_scoreboard", "home_board_links",
             "rb_hold_home_ahead", "home_todo_all")


def _outside_popovers(node, out: list[str] | None = None) -> list[str]:
    """_order's lines for everything the page shows without opening a pop-over (Help's words are Help's)."""
    out = [] if out is None else out
    kind = getattr(node, "type", None)
    if kind == "popover":
        return out
    if kind:
        key, label = getattr(node, "key", None) or "", getattr(node, "label", None) or ""
        out.append(f"{kind}|{key}|{label}|{node.value if kind == 'markdown' else ''}")
    for child in getattr(node, "children", {}).values():
        _outside_popovers(child, out)
    return out


def _flat(at) -> str:
    """Everything the page's main part shows: each element's key, label and markdown, and the pop-overs' own words,
    no-break spaces as spaces."""
    return ("\n".join(_outside_popovers(at.main)) + "\n" + "\n".join(_popover_labels(at.main))).replace("\u00a0", " ")


def _keys(at) -> list[str]:
    return [part.split("|")[1] for part in _order(at.main) if part.split("|")[1]]


# a. ---------------------------------------------------------------------------------------------------------------
def test_a_leadership_whole_center_draws_none_of_the_parts_it_lost(monkeypatch):
    at = _home(monkeypatch, LEAD, None, False)
    assert at.session_state[manager_home.KEY] == WHOLE  # Leadership opens on Whole center
    flat = _flat(at)
    for words in GONE_WORDS:
        assert words not in flat, words
    assert "Needs you today" in flat and ">This week<" in flat


# b. ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("program", ["Recreation", WHOLE])
def test_b_a_program_managers_home_is_the_title_row_one_picture_needs_you_today_and_this_week(monkeypatch, program):
    at = _home(monkeypatch, PM, program, False)
    keys = _keys(at)
    for once in ("home_toolbar", home.DAY_BOX, "home_ff_home", manager_home.WEEK_BOX):
        assert keys.count(once) == 1, (once, keys.count(once))
    for gone in GONE_KEYS:
        assert gone not in keys, gone
    # The page's own parts, top level: the title row, then the picture beside the column (one row of two columns).
    top = [c for c in at.main.children.values() if getattr(c, "type", None) in ("flex_container", "block")]
    assert [getattr(c, "key", None) for c in top][:1] == ["home_toolbar"]
    assert len(top) == 2, [getattr(c, "key", None) for c in top]
    # Under the picture and the column there is nothing: This week's box is the last part with words (a folded
    # "Changed since you looked" only when something changed).
    after = keys[keys.index(manager_home.WEEK_BOX):]
    assert all(k.startswith(("home_wk_", "rb_hold_changed_", manager_home.WEEK_BOX, "rb_board_clicks"))
               for k in after), after


def test_b_the_title_row_holds_the_day_help_the_arrows_and_showing(monkeypatch):
    at = _home(monkeypatch, PM, "Recreation", False)
    labels = _popover_labels(at.main)
    assert "Go to a day" in labels and "Help" in labels
    assert [s.label for s in at.selectbox if s.key == manager_home.KEY] == [manager_home.SHOWING]
    assert [d.key for d in at.date_input] == ["home_pick"]  # inside the day's pop-over, not a box of its own
    assert "Recreation today" in _flat(at) or "Recreation ·" in _flat(at)


# c. ---------------------------------------------------------------------------------------------------------------
def _item(n: int, kind: str = fixfirst.STAFF) -> fixfirst.Item:
    return fixfirst.Item(n=n, kind=kind, event_ids=(f"e{n}",), head=f"Booking {n}", what="Needs 1 more staff",
                         mark="!")


def test_c_needs_you_today_lists_three_then_n_more_and_the_waiting_row_last(monkeypatch):
    """Five invented needs: three rows, "2 more on Open needs", then "Waiting for your yes: …" with Review; the
    heading counts the five needs, never what waits."""
    drawn: list[tuple] = []

    class Box:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    st = home_rail.st
    monkeypatch.setattr(st, "container", lambda **k: (drawn.append(("box", k.get("key"))), Box())[1])
    monkeypatch.setattr(st, "markdown", lambda body, **k: drawn.append(("md", str(body))))
    monkeypatch.setattr(st, "html", lambda body, **k: None)
    monkeypatch.setattr(st, "button", lambda label, **k: drawn.append(("button", label)))
    monkeypatch.setattr(st, "page_link", lambda page, label="", **k: drawn.append(("link", label)))
    monkeypatch.setattr(ui, "PAGES", {"needs": object(), "conflicts": object()})
    monkeypatch.setattr(ui, "today", lambda ctx: TODAY)
    monkeypatch.setattr(home_rail, "_settled", lambda ctx, key, day: None)
    monkeypatch.setattr(home_rail, "_actions", lambda *a, **k: drawn.append(("fix",)))
    monkeypatch.setattr(home_rail, "waiting_found", lambda ctx: {"time_off": [1], "drafts": [1, 2, 3]})
    ctx = pd.Series({"by_id": {}})  # what item_html reads of it: nothing (no conflict here)
    monkeypatch.setattr(home_rail, "item_html", lambda it, ctx=None: f"<div class='rb-ff'>{it.head}</div>")
    home_rail.needs_today(ctx, TODAY, [_item(i) for i in range(1, 6)], key="t")
    words = [d[1] for d in drawn if d[0] == "md"]
    assert any("Needs you today (5)" in w for w in words)
    rows = [w for w in words if w.startswith("<div class='rb-ff'>")]
    assert rows == [f"<div class='rb-ff'>Booking {i}</div>" for i in (1, 2, 3)]
    assert ("link", "2 more on Open needs") in drawn
    wait = next(i for i, d in enumerate(drawn) if d[0] == "md" and "Waiting for your yes:" in d[1])
    said = drawn[wait][1].replace("\u00a0", " ")
    assert "1 time off" in said and "3 drafts" in said
    assert drawn[wait + 1] == ("button", "Review")
    # The Waiting row is last: nothing after its Review.
    assert all(d[0] == "box" for d in drawn[wait + 2:])
    assert drawn.index(("link", "2 more on Open needs")) < wait


def test_c_nothing_needs_you_says_so_in_one_line():
    assert home_rail.nothing_words(TODAY, TODAY) == "Nothing needs you today."
    assert home_rail.heading(0, TODAY, TODAY) == "Needs you today"
    assert home_rail.heading(3, TODAY, TODAY) == "Needs you today (3)"
    assert home_rail.waiting_short({"time_off": [1], "answers": [1], "drafts": [1, 2, 3]}) == \
        "1 time off · 1 availability · 3 drafts"


def test_c_on_the_page_needs_you_today_has_at_most_three_rows(monkeypatch):
    at = _home(monkeypatch, LEAD, None, False)
    rows = [k for k in _keys(at) if k.startswith(("rb_ff_item_", "rb_lead_"))]
    assert len(rows) <= home_rail.SHOWN == 3
    order = _order(at.main)
    head = next(p for p in order if "rb-rail-head" in p and "Needs you today" in p)  # Help names it too
    n = int(re.search(r"Needs you today \((\d+)\)", head).group(1)) if "(" in head else 0
    if n > 3:
        assert any(re.search(rf"\|{n - len(rows)} more on (Open needs|Conflicts)\|", p) for p in order)


# d. ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("role, program", [(LEAD, None), (PM, "Recreation")])
def test_d_showing_names_programs_only(monkeypatch, role, program):
    at = _home(monkeypatch, role, program, False)
    [box] = [s for s in at.selectbox if s.key == manager_home.KEY]
    shown = [box.format_func(o) if box.format_func else str(o) for o in box.options]
    assert shown[-1] == WHOLE
    for words in shown:
        assert not re.search(r"\d", words) and not set(words) & set("✕!⚠?✓·"), words
        assert words in (*C.DEPARTMENTS, WHOLE), words


# e. ---------------------------------------------------------------------------------------------------------------
def _open_row(markup: str) -> str:
    """The Open row's part of the grid: from its label to the first person's lane."""
    start = markup.index("rb-td-need")
    end = markup.find("<button type=\"button\" class=\"rb-who\"", start)
    return markup[start:end if end > 0 else len(markup)]


def test_e_homes_team_day_has_no_button_in_its_open_row_and_the_calendars_lanes_keep_theirs():
    ctx = td_ctx()
    lesson = td_lesson(ctx)
    kw = dict(program="Recreation", people=["pat", "kim"], volunteers=0, lessons=[lesson], off=0,
              pins={lesson["event_id"]: 1})
    home_grid, _ = team_day.html_of(ctx, TD_DAY, fix_buttons=False, **kw)
    cal_grid, _ = team_day.html_of(ctx, TD_DAY, **kw)  # the Calendar's Staff lanes and Open needs: the default
    assert "<button" not in _open_row(home_grid)
    assert 'role="img"' in _open_row(home_grid) and "rb-td-pin" in _open_row(home_grid)  # its pin number stays
    assert "<button" in _open_row(cal_grid)
    # No key line under the grid: what the marks mean is in Help.
    assert "rb-td-key" not in home_grid and "dashed band" not in home_grid


def test_e_home_draws_the_team_day_with_fix_buttons_off(monkeypatch):
    seen = {}
    real = team_day.draw

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)

    monkeypatch.setattr(team_day, "draw", spy)
    at = _home(monkeypatch, PM, "Recreation", False)
    assert errors(at) == []
    assert seen.get("fix_buttons") is False


# f. ---------------------------------------------------------------------------------------------------------------
def test_f_on_a_phone_whole_center_is_the_day_as_a_list(monkeypatch):
    at = _home(monkeypatch, LEAD, None, True)
    keys = _keys(at)
    assert not [k for k in keys if k.startswith(("home-sb-", "home-sbp-", "home-ahead-", "rb_center_card_"))]
    flat = _flat(at)
    assert "rb-cday" in flat  # the day's list, in time order
    assert "Programs today" not in flat and "Days ahead that need help" not in flat
    # Needs you today's first row comes before the day.
    order = _order(at.main)
    assert next(i for i, p in enumerate(order) if "|home_ff_home|" in p) < \
        next(i for i, p in enumerate(order) if f"|{home.DAY_BOX}|" in p)


def test_f_the_days_list_reads_time_program_booking_and_status():
    from roundup.views import center_home
    r = {"event_id": "x", "when": "10:30 AM", "program": "Recreation", "title": "Cycling", "status": "✕ No instructor",
         "look": "no_instructor", "conflict": False}
    assert center_home.row_words(r) == "10:30 AM · Recreation · Cycling · ✕ No instructor"
    markup = center_home.list_html([r], date(2026, 12, 16))
    assert "data-rb-open" in markup and markup.count("<button") == 1


# g. ---------------------------------------------------------------------------------------------------------------
def test_g_overlay_is_gone_and_nothing_imports_it():
    """Time blocks left Home, and roundup/overlay.py with it (lead item L6): the file is gone, and no module of the
    app or its tests imports it."""
    assert not C.ROOT.joinpath("roundup", "overlay.py").exists()
    assert not C.ROOT.joinpath("tests", "test_overlay.py").exists()
    found = []
    paths = [*C.ROOT.joinpath("roundup").rglob("*.py"), *C.ROOT.joinpath("tests").glob("*.py"), C.ROOT / "app.py"]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and any(a.name == "overlay" for a in node.names):
                found.append(str(path))
            if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("overlay"):
                found.append(str(path))
            if isinstance(node, ast.Import) and any(a.name.endswith(".overlay") for a in node.names):
                found.append(str(path))
    assert found == []


# h. ---------------------------------------------------------------------------------------------------------------
# What Home drew before Wave 23 and nothing calls any more (lead item L6), by module.
GONE_NAMES = {
    home: ("can_offer_now", "PART_MARKS", "TILE_WORDS_MAX", "_tile_button", "_away_css", "_styles", "_tiles",
           "changes_today", "_personal", "TEAM_SPOTS_ROW"),
    home_rail: ("SAID", "waiting_words", "WAIT_WORDS", "approve_count"),
    manager_home: ("chip_row",),
}
# What the other Homes still call from home.py (lodge_home, groups_home, my_day, volunteer_day): these stay.
KEPT_NAMES = ("_todo_panel", "_offered", "_rail_duty", "duty_links", "day_tiles", "next_day_tiles", "_my_items",
              "_nothing_booked", "duty_off", "_go_team", "UNMATCHED", "given_up")


def test_h_each_helper_home_stopped_calling_is_gone():
    for module, names in GONE_NAMES.items():
        for name in names:
            assert not hasattr(module, name), f"{module.__name__}.{name}"
    for name in KEPT_NAMES:
        assert hasattr(home, name), name


# i. ---------------------------------------------------------------------------------------------------------------
def test_i_the_layout_check_measures_homes_first_screen_at_1366x768():
    """tests/layout_check.py (lead item L11): where Home's picture starts at 1366x768, as a program manager's and
    Leadership's Home opens with the default settings, is said in the summary every run, and a picture further down
    than FIRST_FAILS is a "first" finding, high, so the run fails. The design's targets stay beside the limits."""
    import sys
    from types import SimpleNamespace
    sys.path.insert(0, str(C.ROOT / "tests"))
    import layout_check as lc
    assert lc.SEVERITY["first"] == lc.LEVELS["high"] and "first" in lc.KINDS
    assert lc.FIRST_TARGETS == {"picture": 132, "board": 230}
    assert all(lc.FIRST_FAILS[k] >= lc.FIRST_TARGETS[k] for k in lc.FIRST_TARGETS)
    assert any(lc.FIRST_SIZE in widths for _, _, widths, _ in lc.QUICK)
    assert any(lc.FIRST_SIZE in widths for _, _, widths, _ in lc.FULL)

    class Page:
        def __init__(self, got):
            self.got = got

        def top(self):
            pass

        def detect(self):
            return {"findings": [], "ms": 1}

        def first_screen(self):
            return self.got

    opts = SimpleNamespace(cursor=False, shots="none", state_timeout=40, cap=80)
    over = lc.FIRST_FAILS["picture"] + 1
    results = []
    for role, size, setting, act, got, kinds in (
            ("manager", lc.FIRST_SIZE, "default", None, {"picture": over, "board": None}, ["first"]),
            ("leadership", lc.FIRST_SIZE, "default", None, {"picture": lc.FIRST_FAILS["picture"], "board": None}, []),
            ("manager", lc.FIRST_SIZE, "default", None, {"picture": 200, "board": lc.FIRST_FAILS["board"] + 1},
             ["first"]),
            ("manager", "1366", "default", None, {"picture": over, "board": None}, []),       # another size
            ("manager", lc.FIRST_SIZE, "xlarge", None, {"picture": over, "board": None}, []),  # larger text
            ("manager", lc.FIRST_SIZE, "default", {"name": "tab: Week"}, {"picture": over, "board": None}, []),
            ("staff", lc.FIRST_SIZE, "default", None, {"picture": over, "board": None}, [])):  # their own Home
        run = lc.Run(None, opts, [], None, [])
        res = run.visit(Page(got), lc.Load(role, "home", size, setting), "http://127.0.0.1:9730/", "default", act,
                        {"ms": 10}, 0)
        assert [f["kind"] for f in res["findings"]] == kinds, (role, size, setting, got)
        assert all(f["severity"] == "high" for f in res["findings"])
        results.append(res)
    text = lc.summary_text({"scenarios": results, "counts": {}, "clusters": [], "started": "", "commit": "",
                            "seconds": 0})
    assert f"Home's first screen at {lc.FIRST_SIZE}" in text
    assert f"{over:>4} px  manager home (the picture)" in text
    assert f"{lc.FIRST_FAILS['board'] + 1:>4} px  manager home (the ski board)" in text
    # Equestrian's Home is a board (its Day sheet under Needs you today's two lines): held to the board's numbers.
    for top, kinds in ((lc.FIRST_FAILS["board"], []), (lc.FIRST_FAILS["board"] + 1, ["first"])):
        res = lc.Run(None, opts, [], None, []).visit(
            Page({"picture": top, "board": None}),
            lc.Load("manager", "home", lc.FIRST_SIZE, "default", {"programs": "equestrian"}),
            "http://127.0.0.1:9730/", "default", None, {"ms": 10}, 0)
        assert [f["kind"] for f in res["findings"]] == kinds and res["first_screen"]["which"] == "board"
