"""Wave 22, the program boards: a phone's first card on the first screen, names in words, an intern over the limit
in navy, checks that look like checks, closed days in a day's head, rows with nothing folded, the picker whole,
the lobby board's red band on one line, and the board held while it is drawn again. Invented data only."""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, eqsync, tv, ui
from roundup.views import groups_board, programs
from roundup.views import tv as tv_view

from .conftest import ev, events, person, staff_df
from .test_pages import errors, run_page

NOW = datetime(2026, 12, 15, 9, 0)  # Tue Dec 15, 2026: inside the sample's copy
TUE = "2026-12-15"
CHRISTMAS_WEEK = [date(2026, 12, 21 + i) for i in range(7)]  # Mon Dec 21 to Sun Dec 27, 2026


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _ctx(*rows: dict, staff=("inst-a",)) -> ui.Context:
    snap = data.Snapshot("sample", Path("."), events(*rows), staff_df(*(person(s) for s in staff)), pd.DataFrame())
    return ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(), date(2026, 12, 15))


def _text(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", markup)).replace("\u00a0", " ")


def _filters(at) -> list:
    """The page's Filters pop-overs (Help is a pop-over too)."""
    return [p for p in at.get("popover") if p.proto.popover.label.startswith("Filters")]


def _boards(at) -> list[str]:
    return [m.value for m in at.markdown if "rb-board" in m.value]


def _block_keys(node, out: list[str] | None = None) -> list[str]:
    out = [] if out is None else out
    for i in sorted(getattr(node, "children", {}) or {}):
        child = node.children[i]
        if hasattr(child, "children"):
            out.append(str(getattr(child, "key", "") or ""))
            _block_keys(child, out)
    return out


@pytest.mark.parametrize("phone", [True, False])
def test_the_needs_attention_strip_leaves_program_schedules_on_a_phone(monkeypatch, phone):
    """L2: on a phone the week's chips and the one-line strip count the same problems, so the Needs attention strip
    (70 px at 375, 105 with extra-large text) stays off Program schedules and the first card is on the first screen;
    a computer keeps it, and so do Assignments on a phone."""
    monkeypatch.setattr(ui, "is_phone", lambda: phone)
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == []
    assert ("rb_strip_box" in _block_keys(at.main)) is (not phone)
    at = run_page(monkeypatch, "assign", role="Program manager", query={"day": TUE})
    assert errors(at) == []
    assert "rb_strip_box" in _block_keys(at.main)


# ---------------------------------------------------------------------------
# a. A phone: the chips in one Filters pop-over, the strip one line
# ---------------------------------------------------------------------------
def test_a_phones_chips_are_in_one_filters_popover_and_the_strip_is_one_line(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    for cal in ("rec", "equestrian"):
        query = {"cal": cal, "day": TUE, **({"tab": "week"} if cal == "equestrian" else {})}
        at = run_page(monkeypatch, "programs", role="Program manager", query=query)
        assert errors(at) == []
        pops = _filters(at)
        assert len(pops) == 1
        assert [m for m in pops[0].markdown if "This week:" in m.value]
        assert not [m for m in at.markdown if "This week:" in m.value and m not in pops[0].markdown]
        keys = [b.key or "" for b in at.button]
        if "prog_need_fold" in keys:
            label = at.button(key="prog_need_fold").label.replace("\u00a0", " ")
            assert re.fullmatch(r"✕ \d+ needs? an instructor · Show", label)
            assert not [k for k in keys if k.startswith("prog_find_")]
            return
    pytest.skip("no week with a booking nobody teaches")


def test_filters_and_the_folded_line_say_their_counts():
    assert programs.filters_label(0) == "Filters"
    assert programs.filters_label(2) == "Filters (2 on)"
    assert programs.need_fold_label(1, False) == "✕\u00a01 needs an instructor · Show"
    assert programs.need_fold_label(3, True) == "✕\u00a03 need an instructor · Hide"


def test_a_computer_keeps_the_chips_and_the_strip_out_in_the_open(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: False)
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == []
    assert not _filters(at)
    assert [m for m in at.markdown if "This week:" in m.value]
    assert "prog_need_fold" not in [b.key or "" for b in at.button]


def test_on_a_phone_the_ski_days_short_strip_folds_to_one_line_on_program_schedules_only(monkeypatch):
    """The ski Day's shortfalls fold under one line ("Short · Tue Dec 15: ✕ 3 need an instructor · …") on a phone, so
    the board's first lesson is on the first screen; Home's copy (key given) and a computer keep them open. On today
    the line names its day, "Short today · …", as the strips it folds do (cp3a #22)."""
    assert programs.ski_short_words({"no_instructor": ["a", "b", "c"], "vol_short": pd.DataFrame({"short": [2]}),
                                    "gaps": [("AM", 4, [])]}) == (
        "✕\u00a03 need an instructor · !\u00a02 volunteer spots short · ⓘ\u00a04 booked, not on the sheet")
    assert programs.ski_short_words({}) == "✓\u00a0Nothing short"
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "ski", "tab": "day", "day": TUE})
    assert errors(at) == []
    folds = [e for e in at.expander if str(e.label).startswith(("Short · ", "Short today · "))]
    assert len(folds) == 1


# ---------------------------------------------------------------------------
# b, c, f. Interns and Volunteers: names in words, the navy clock, rows with nothing folded
# ---------------------------------------------------------------------------
CODE_ALONE = re.compile(r"\b[A-Z][A-Z0-9]{1,3} - ")


@pytest.mark.parametrize("cal", ["interns", "volunteers"])
def test_the_interns_and_volunteers_boards_name_bookings_in_words(monkeypatch, cal):
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": cal, "day": TUE})
    assert errors(at) == []
    boards = _boards(at)
    assert boards
    for b in boards:
        assert not CODE_ALONE.search(_text(b)), CODE_ALONE.search(_text(b))


def test_an_intern_over_the_limit_reads_a_navy_clock_never_a_warning():
    over = programs.hours_total(42, 40)
    assert "rb-over" in over and 'aria-label="Over the limit: 42 hours of 40"' in over
    assert "<strong>42 h</strong>\u00a0of\u00a040" in over
    assert "⚠" not in over and "schedule" in over  # icons.icon("time")
    assert "rb-over" not in programs.hours_total(17.75, 29)
    assert "color:var(--rb-heading)" in programs.OVER_CSS.replace(" ", "")


def test_the_interns_board_has_no_warning_mark(monkeypatch):
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "interns", "day": TUE})
    assert errors(at) == []
    assert not [b for b in _boards(at) if "⚠" in b]


def test_rows_with_nothing_all_week_fold_under_one_counted_line():
    assert programs.empty_label(6, "intern", "interns", False) == "6 more interns with nothing this week · Show"
    assert programs.empty_label(1, "horse", "horses", True) == "1 more horse with nothing this week · Hide"
    assert programs.fold_empty([], [("A", [])], "interns") == [("A", [])]  # nothing has anything: every row


def test_the_interns_board_folds_its_interns_with_nothing(monkeypatch):
    """The sample's interns: those with nothing all week are one counted line under the board, shown on a click."""
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "interns", "day": TUE})
    assert errors(at) == []
    folds = [b for b in at.button if (b.key or "") == "prog_empty_interns"]
    if not folds:
        pytest.skip("every sample intern has something this week")
    label = folds[0].label
    n = int(re.match(r"(\d+) more interns? with nothing this week · Show$", label).group(1))
    rows = lambda: sum(len(re.findall(r"<th scope='row'", b)) for b in _boards(at))
    shown = rows()
    folds[0].click().run()
    assert rows() == shown + n and at.button(key="prog_empty_interns").label.endswith("· Hide")


# ---------------------------------------------------------------------------
# d. Checks look like checks
# ---------------------------------------------------------------------------
def test_checks_read_i_never_a_warning():
    assert programs.plan_vs_reserved({"planned_rooms": 3, "reserved_rooms": 1, "status": ""}).startswith("ⓘ")
    assert programs.plan_vs_reserved({"planned_rooms": 1, "reserved_rooms": 3, "status": ""}).startswith("ⓘ")
    line = groups_board._not_yet_line({"first_day": date(2026, 12, 15), "last_day": date(2026, 12, 16),
                                       "group": "Sample Group", "planned_people": 12})
    assert line.startswith("ⓘ Not booked yet") and "⚠" not in line
    marks = [m for m, _, _ in eqsync.READINESS.values()]
    assert "◐" not in marks and eqsync.READINESS["Partly ready"][0] == "!"
    assert eqsync.READINESS["Needs work"][0] == "!"
    assert len({(m, w) for w, (m, _, _) in eqsync.READINESS.items()}) == len(eqsync.READINESS)


# ---------------------------------------------------------------------------
# e. Closed days in a day's head
# ---------------------------------------------------------------------------
def test_a_week_holding_christmas_says_closed_christmas_day():
    ctx = _ctx(ev(title="AR - Test Group", start="2026-12-25 10:00", end="2026-12-25 11:00"))
    heads = programs.closed_heads(ctx, CHRISTMAS_WEEK)
    assert heads == {date(2026, 12, 25): "Closed: Christmas Day"}
    head = programs._day_heading(date(2026, 12, 25), date(2026, 12, 21), None, 0,
                                 closed=heads[date(2026, 12, 25)])
    assert "rb-closed-day" in head and "Closed: Christmas Day" in _text(head)
    assert "repeating-linear-gradient" in programs.CLOSED_CSS  # hatched, with words: never color alone


def test_a_table_boards_closed_column_says_so_under_its_head(monkeypatch):
    drawn = []
    monkeypatch.setattr(programs.st, "markdown", lambda body, **kw: drawn.append(body))
    days = CHRISTMAS_WEEK
    programs._board("Intern", [programs._day_head(d, days[0]) for d in days], [("Int-A", [""] * 7)],
                    closed=["", "", "", "", "Closed: Christmas Day", "", ""])
    board = "".join(drawn)
    assert board.count("rb-th-closed") == 1
    assert re.search(r"<th scope='col' class='rb-th-closed'>Fri 12/25<span class='rb-th-sub'>Closed:\s*Christmas"
                     r"\s*Day</span></th>", board.replace("\u00a0", " "))


def test_the_christmas_week_on_program_schedules_says_closed(monkeypatch):
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 21, 9, 0))
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "interns", "day": "2026-12-21"})
    assert errors(at) == []
    assert any("Closed: Christmas Day" in _text(b) for b in _boards(at))


# ---------------------------------------------------------------------------
# g. The lobby board's red band: one line, within its budget
# ---------------------------------------------------------------------------
def _need(i: int, lesson: str) -> tv.Row:
    t0 = pd.Timestamp(f"{TUE} 09:00") + pd.Timedelta(minutes=30 * i)
    return tv.Row(f"n{i}", t0, t0 + pd.Timedelta(hours=1), lesson, "A.B.", [], 0, C.SKI_DEFAULT_LOCATION, False, True)


def test_the_red_band_is_one_line_and_its_items_stay_within_the_budget():
    source = Path(tv_view.__file__).read_text(encoding="utf-8")
    block = re.search(r"\.tv-needs \{\{(.*?)\}\}", source, re.S).group(1)
    assert "flex-wrap: nowrap" in block
    assert re.search(r"\.tv-needs h2 \{\{[^}]*white-space: nowrap", source)
    names = ["Equipment lesson", "Priority Booking Ski & Snowboard Single Lesson", "Ski lesson", "Snowboard lesson"]
    needs = [_need(i, n) for i, n in enumerate(names)]
    band = tv_view._needs_band(needs)
    items = re.findall(r"<li>(.*?)</li>", band)
    shown = [_text(i).strip() for i in items]
    assert shown and len(shown) == tv.needs_fit([tv_view.need_words(r) for r in needs])
    more = re.search(r"<li class='tv-more'>\+ (\d+) more</li>", band)
    tail = len(f"+ {more.group(1)} more") + 3 if more else 0
    assert sum(len(s) + 3 for s in shown) + tail <= tv.NEEDS_CHARS + 3
    assert "A.B." not in band  # whom it is for stays on its row
    assert "4 lessons have no instructor" in _text(band)


def test_needs_fit_keeps_at_least_one_and_at_most_four():
    assert tv.needs_fit([]) == 0
    assert tv.needs_fit(["x" * 200]) == 1
    assert tv.needs_fit(["9:00 AM Ski"] * 6) == tv.NEEDS_MOST


def test_an_open_slot_on_the_session_sheet_reads_no_rider_yet_never_o():
    kind, who = tv.label({"title": "Private lesson · open", "event_type": "individual lesson", "program_code": ""})
    assert who == tv.NO_RIDER == "No rider yet"
    kind, who = tv.label({"title": "Private lesson · Sample Rider", "event_type": "individual lesson",
                          "program_code": ""})
    assert who == "S.R."


# ---------------------------------------------------------------------------
# h, i. The dead side list is gone; the picker's CSS matches the picker Streamlit draws
# ---------------------------------------------------------------------------
def test_the_dead_side_list_is_gone():
    assert not hasattr(programs, "_side_list")


def test_the_picker_css_matches_streamlits_picker_and_never_cuts_it():
    css = programs.PICKER_CSS
    assert '.st-key-prog_pick [data-testid="stSelectbox"]' in css and 'input[role="combobox"]' in css
    assert "nowrap" not in css and "ellipsis" not in css
    assert "anywhere" not in css and "break-all" not in css


def test_with_extra_large_text_the_picker_is_drawn_with_its_css(monkeypatch):
    monkeypatch.setattr(ui, "text_scale", lambda: 1.5)
    at = run_page(monkeypatch, "programs", role="Program manager", query={"cal": "rec", "day": TUE})
    assert errors(at) == []
    picker = at.selectbox(key="prog_pick")
    assert all(" · " not in str(o) for o in picker.options)  # names only, short enough to show whole
    assert any(programs.PICKER_CSS.strip() in str(h.proto.body) for h in at.get("html"))


# ---------------------------------------------------------------------------
# 10. The board is held while it is drawn again
# ---------------------------------------------------------------------------
def test_the_program_board_is_one_held_box(monkeypatch):
    source = Path(programs.__file__).read_text(encoding="utf-8")
    assert 'st.container(key="rb_hold_prog_board")' in source
