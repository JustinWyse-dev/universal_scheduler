"""The pointer never promises what isn't there (owner, Dec 22, 2026): no red "not allowed" sign over anything greyed
out, and no highlight over something a click doesn't open.

- The floor: the frame's styles (ui._frame_css, sent first) give a greyed-out button, anything marked data-disabled
  and a greyed-out widget the plain arrow, !important, so Streamlit's own rule never wins on hover; nothing in
  Roundup asks for that sign.
- A board's row lights up under the pointer only when something in it opens (a booking's button, a link).
- tests/layout_check.py keeps it from coming back: its pointer step moves the browser's own mouse over each kind of
  thing in the page and fails on the red sign ("cursor", high); a highlight that goes nowhere is listed ("hover").

Nothing here starts a browser or a server: stand-ins answer for them."""
from __future__ import annotations

import json
import re
import sys
from types import SimpleNamespace

from roundup import config as C
from roundup import ui

from .test_polish_shared_look import _calls, _rules, _sent

sys.path.insert(0, str(C.ROOT / "tests"))
import layout_check as lc  # noqa: E402

ROW_HOVER = ".rb-board tbody tr:has(button, [data-rb-open], a):hover"


# ---------------------------------------------------------------------------
# The floor
# ---------------------------------------------------------------------------
def test_the_floor_comes_with_the_frame_and_beats_streamlits_rule_on_hover(monkeypatch):
    frame = ui._frame_css()
    floor = [(s, b) for s, b, _ in _rules(frame) if "button:disabled:hover" in s.split(", ")]
    assert floor, "no rule for a greyed-out button under the pointer"
    for sel, body in floor:
        assert "cursor:default !important" in body
        parts = sel.split(", ")
        assert {"button:disabled", "button:disabled:hover", '[data-disabled]:not([data-disabled="false"])'} <= set(parts)
        for testid in ui.GREYED_WIDGETS:
            assert f'[data-testid="{testid}"]' in sel
    # The frame is the first thing the page gets, so the floor holds before the rest of the styles arrive.
    assert _calls(monkeypatch)[0][1].count("button:disabled:hover") >= 1


def test_roundup_never_asks_for_the_not_allowed_sign(monkeypatch):
    for css in (_sent(monkeypatch), _sent(monkeypatch, contrast=True, text="xlarge", motion=True)):
        assert "not-allowed" not in css and "no-drop" not in css
    for path in [C.ROOT / "app.py", *(C.ROOT / "roundup").rglob("*.py")]:
        text = path.read_text(encoding="utf-8")
        assert "not-allowed" not in text and "no-drop" not in text, path.name


# ---------------------------------------------------------------------------
# Highlights that go nowhere
# ---------------------------------------------------------------------------
def _parts(selector: str) -> list[str]:
    """A selector list's selectors (a comma inside :has(...) or :is(...) doesn't split it)."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(selector):
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            out.append(selector[start:i].strip())
            start = i + 1
    return [*out, selector[start:].strip()]


def test_a_board_row_lights_up_only_when_something_in_it_opens(monkeypatch):
    rules = _rules(_sent(monkeypatch))
    lit = [(s, b) for s, b, _ in rules if ".rb-board" in s and ":hover" in s and "background" in b]
    assert lit, "the board's row hover rule is gone"
    rows = [part for sel, _ in lit for part in _parts(sel) if re.search(r"\btr\b", part)]  # a row under the pointer
    assert rows and all(part.startswith(ROW_HOVER) for part in rows), rows
    assert f"{ROW_HOVER} td" in rows and f"{ROW_HOVER} .rb-name" in rows
    # Nowhere in Roundup does a row light up for being under the pointer alone.
    for path in (C.ROOT / "roundup").rglob("*.py"):
        assert "tr:hover" not in path.read_text(encoding="utf-8"), path.name


# ---------------------------------------------------------------------------
# The layout check's pointer step
# ---------------------------------------------------------------------------
def test_the_layout_check_fails_on_the_red_sign_and_lists_a_highlight_that_goes_nowhere():
    assert lc.SEVERITY["cursor"] == lc.LEVELS["high"]
    assert lc.SEVERITY["hover"] < lc.LEVELS["high"]  # listed; the run fails at high by default
    assert {"cursor", "hover"} <= set(lc.KINDS)
    opts = lc.parse_args([])
    assert (opts.cursor, opts.cursor_cap, opts.cursor_per, opts.fail_at) == (True, 150, 2, "high")
    assert lc.parse_args(["--no-cursor"]).cursor is False
    # What it points at: in the page and any open pop-up, every kind of button, field, label, element with a role
    # and board row, and the calendar's events and days in its frame; what it reads there: the pointer over the
    # element under it, and a background or border that changed.
    js = lc.CURSOR_JS
    for part in ('[data-testid="stMain"]', '[role="dialog"]', "button, input, label", "[role]", ".rb-board tbody tr",
                 ".fc-event", ".fc-daygrid-day", "elementFromPoint", "'not-allowed'", "backgroundColor",
                 "Color'", "data-rb-open"):
        assert part in js, part


def test_the_pointer_step_leaves_the_page_as_it_found_it():
    """Aiming again after the pointer rested starts from where every scroller was before the first aim (which had
    scrolled them), and a chart's hover box the step made (Vega's tooltip, which stays in the page with its words once
    hidden) goes at the end: the next view's look found the timeline's tooltip over the header before (Dec 22)."""
    js = lc.CURSOR_JS
    aim = js[js.index("function aim(i)"):]
    assert aim[aim.index("\n"):].lstrip().startswith("back();")  # its first line, after its own comment
    start = js[js.index("cmd.op === 'start'"):js.index("function back()")]
    assert "vg-tooltip-element" in start  # one there before the step stays
    end = js[js.index("cmd.op === 'end'"):]
    assert "vg-tooltip-element" in end and "tip.remove()" in end


class FakeCDP:
    def __init__(self):
        self.moves: list[tuple[float, float]] = []

    def send(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        if method == "Input.dispatchMouseEvent":
            assert params["type"] == "mouseMoved"  # it points, and never clicks
            self.moves.append((params["x"], params["y"]))
        return {}


def _finding(kind: str, text: str) -> dict:
    return {"kind": kind, "sev": lc.SEVERITY[kind], "text": text, "key": "st-key-rb_kpi_0", "path": ["stButton"],
            "cls": "", "near": "", "tag": "button", "frame": "", "box": {}, "ref": "c1", "rel": {}, "detail": ""}


def _fake_page(answers: list) -> tuple[lc.Page, list[dict]]:
    """A page whose steps answer in turn; what each step asked is kept."""
    page = object.__new__(lc.Page)
    page.cdp, page.vw, page.vh = FakeCDP(), 1366, 768
    asked: list[dict] = []

    def evaluate(expr: str, timeout: float = 60):
        if expr.startswith("window.__lcCursor && "):  # the end: the page as it was
            asked.append({"op": "end"})
            return True
        cmd = json.loads(expr[expr.rindex("({") + 1:-1])
        asked.append(cmd)
        return 3 if cmd["op"] == "start" else answers.pop(0)
    page.eval = evaluate
    return page, asked


def test_the_pointer_step_rests_between_looks_when_the_last_one_still_lights_up_the_next():
    cursor, hover = _finding("cursor", "0"), _finding("hover", "Check-in desk")
    page, asked = _fake_page([
        {"found": [], "aim": {"x": 10, "y": 20, "dirty": False}},      # the first thing: from the resting place
        {"found": [cursor], "aim": {"x": 30, "y": 40, "dirty": True}},  # read it; the next is still lit up by it
        {"found": [], "aim": None},                                      # aimed again from rest: nothing to point at
        {"found": [], "aim": {"x": 50, "y": 60, "dirty": False}},
        {"found": [hover], "aim": None},
    ])
    got = page.cursor_check(cap=10, per=1)
    assert got == {"findings": [cursor, hover], "probes": 3}
    rest = (1366 - 4, 4)
    assert page.cdp.moves == [rest, (10, 20), rest, (50, 60), rest]  # it ends at rest too
    assert asked[0] == {"op": "start", "skip": lc.SKIP_TESTIDS, "sev": lc.SEVERITY, "cap": 10, "per": 1}
    assert [(a["read"], a["next"]) for a in asked[1:-1]] == [(False, 0), (True, 1), (False, 1), (False, 2), (True, None)]
    assert asked[-1] == {"op": "end"}


def test_each_view_and_tab_gets_the_pointer_step_and_its_findings_count(tmp_path):
    cursor = _finding("cursor", "0")

    class Page:
        def __init__(self):
            self.pointed = 0

        def top(self):
            pass

        def detect(self):
            return {"findings": [dict(_finding("overlap", "Words"))], "ms": 5}

        def cursor_check(self, cap, per):
            self.pointed += 1
            assert (cap, per) == (150, 2)
            return {"findings": [dict(cursor)], "probes": 7}

        def probe(self):
            return {"state": "notRunning"}

    load = lc.Load("manager", "home", "1366", "default")
    for on in (True, False):
        opts = SimpleNamespace(cursor=on, cursor_cap=150, cursor_per=2, shots="none", state_timeout=40)
        run, page = lc.Run(None, opts, [], None, []), Page()
        res = run.visit(page, load, "http://127.0.0.1:9350/?as=manager", "view: Timeline", None, {"ms": 10}, 0)
        assert page.pointed == (1 if on else 0)
        kinds = [(f["kind"], f["severity"], f["id"].rsplit("-", 1)[1]) for f in res["findings"]]
        assert kinds == ([("overlap", "high", "1"), ("cursor", "high", "2")] if on else [("overlap", "high", "1")])
        if on:
            assert res["cursor_probes"] == 7 and "cursor_error" not in res
            assert res["findings"][1]["family"].startswith("st-key-rb_kpi_")  # grouped as the others are
