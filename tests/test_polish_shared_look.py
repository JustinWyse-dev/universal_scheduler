"""One finished look on every page (roundup/ui.py, roundup/access.py, app.py): boxes grow to fit their words,
words wrap only between them, rows of tiles line up, nothing sits on anything else, and a click runs the page
once without greying it out. These check the CSS each page is sent and the callbacks the clicks run; the
layout itself is checked in a browser with tests/layout_check.py."""
from __future__ import annotations

import re

import pytest

from roundup import access, ui
from roundup.access import Settings


def _sent(monkeypatch, **setting) -> str:
    """Everything ui.inject_css sends to the page with these Accessibility & display settings."""
    sent: list[str] = []
    monkeypatch.setattr(ui.st, "html", lambda body, **kw: sent.append(body))
    monkeypatch.setattr(ui, "settings", lambda: Settings(**setting))
    ui.inject_css()
    return "\n".join(sent)


def _rules(css: str) -> list[tuple[str, str, str]]:
    """(selector, declarations, the @media or @container it sits in) for every rule in the <style> blocks."""
    text = "\n".join(re.findall(r"<style>(.*?)</style>", css, flags=re.S)) or css
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    out, stack, start = [], [], 0
    for i, ch in enumerate(text):
        if ch == "{":
            head = text[start:i].strip()
            head = head.rsplit(";", 1)[-1].strip() if not head.startswith("@") else head
            stack.append((head, i + 1))
            start = i + 1
        elif ch == "}" and stack:
            head, begin = stack.pop()
            body = text[begin:i]
            if "{" not in body and not head.startswith("@"):
                at = next((h for h, _ in reversed(stack) if h.startswith("@")), "")
                out.append((" ".join(head.split()), " ".join(body.split()), at))
            start = i + 1
    return out


def _bodies(css: str, selector: str, *, exact: bool = False, at: str | None = None) -> list[str]:
    """The declarations of every rule whose selector is (or, not exact, contains) `selector`."""
    sel = " ".join(selector.split())
    return [b for s, b, a in _rules(css) if (s == sel if exact else sel in s) and (at is None or at in a)]


def _one(css: str, selector: str, **kw) -> str:
    found = _bodies(css, selector, **kw)
    assert found, f"no rule for {selector}"
    return " ".join(found)


# ---------------------------------------------------------------------------
# To do cards and the boxes around Roundup's own text
# ---------------------------------------------------------------------------
def test_todo_words_wrap_between_words_and_the_card_grows(monkeypatch):
    css = _sent(monkeypatch)
    text = _one(css, ".rb-todo-text", exact=True)
    assert "overflow-wrap:break-word" in text and "anywhere" not in text
    # A To do row (To do, Shifts you offered, Open needs > Who's free) ends in a div: Streamlit's 1rem pull-up
    # under a text block would draw its last line over the card's bottom edge, on a computer and a phone.
    assert "margin-bottom:0 !important" in _one(css, '[data-testid="stMarkdownContainer"]:has(> .rb-todo:last-child)')


def test_a_boxs_last_line_stays_inside_it(monkeypatch):
    css = _sent(monkeypatch)
    for box in ('[class*="st-key-cc-"] > [data-testid="stElementContainer"]:last-child',  # Conflicts card
                '.st-key-rb_bluf > [data-testid="stElementContainer"]:last-child',  # Conflicts' bottom line
                '.st-key-home_more [data-testid="stLayoutWrapper"]'):  # Home's Vehicles & rooms boxes
        assert "margin-bottom:0 !important" in _one(css, box), box
    # Never every text block: a heading's spacing and the zero-height anchors rely on the pull-up.
    for s, b, _ in _rules(css):
        if s in ('[data-testid="stMarkdownContainer"]', ".stMarkdown", '[data-testid="stMarkdown"]'):
            assert "margin-bottom" not in b, s


# ---------------------------------------------------------------------------
# Home's Time blocks grid
# ---------------------------------------------------------------------------
def test_time_blocks_keep_each_calendar_beside_its_lessons_and_words_whole(monkeypatch):
    css = _sent(monkeypatch)
    # A fixed table takes its widths from the header row: the corner cell sets the names' column, and stays put.
    corner = _one(css, ".rb-overlay .rb-board thead th:first-child")
    assert "width:9.5rem" in corner and "left:0" in corner and "z-index:3" in corner
    cells = _one(css, ".rb-overlay .rb-board th, .rb-overlay .rb-board td")
    assert "overflow-wrap:normal" in cells and "word-break:normal" in cells
    # Each block keeps room for its longest word; the grid scrolls sideways inside its frame instead.
    assert "min-width:calc(9.5rem + var(--rb-blocks, 6) * 7.5rem)" in _one(css, ".rb-overlay .rb-board", exact=True)
    for blocks in range(1, 10):
        assert f".rb-overlay .rb-board:has(thead th:nth-child({blocks + 1})) {{ --rb-blocks:{blocks}; }}" in css


def test_a_calendars_chip_wraps_inside_its_cell_with_rounded_corners_in_every_mode(monkeypatch):
    for setting in ({}, {"contrast": True}, {"text": "xlarge"}):
        chip = _one(_sent(monkeypatch, **setting), ".rb-cal", exact=True)
        assert "white-space:normal" in chip and "max-width:100%" in chip
        assert "999px" not in chip and re.search(r"border-radius:\.\d+em", chip)  # a pill on one line only
    for chip in (".rb-chip", ".rb-status", ".rb-st"):
        assert "white-space:nowrap" not in _one(_sent(monkeypatch), chip, exact=True), chip


# ---------------------------------------------------------------------------
# Home's tiles and rows of numbers
# ---------------------------------------------------------------------------
def test_home_tiles_in_a_row_are_one_height_and_never_leave_one_alone(monkeypatch):
    css = _sent(monkeypatch)
    grid = _one(css, ".st-key-rb_kpis", exact=True)
    assert "align-items:stretch !important" in grid and "auto-fit" not in grid
    assert "container: rb-kpis / inline-size" in _one(css, '[data-testid="stLayoutWrapper"]:has(> .st-key-rb_kpis)')
    five = ".st-key-rb_kpis:has(> :nth-child(5):last-child)"
    # Two across: the first tile spans the row, then 2 + 2.
    assert "grid-column:1 / -1" in _one(css, f"{five} > :first-child", at="@container rb-kpis (min-width: 18.6rem)")
    # Then 3 + 2 on a six-column grid, so the second row is full too.
    assert "--rb-kpi-cols:6" in _one(css, five, exact=True, at="(min-width: 28.2rem)")
    assert "span 3" in _one(css, f"{five} > :nth-child(n+4)", at="(min-width: 28.2rem)")
    assert "--rb-kpi-cols:5" in _one(css, five, exact=True, at="(min-width: 47.4rem)")
    assert "--rb-kpi-cols:4" in _one(css, ".st-key-rb_kpis:has(> :nth-child(4):last-child)", at="(min-width: 37.8rem)")
    # The words start at the top and the numbers share a line; no word is split.
    assert "align-items:flex-start" in _one(css, ".st-key-rb_kpis button", exact=True)
    assert "word-break:normal" in _one(css, ".st-key-rb_kpis button *", exact=True)
    # Streamlit draws a tile twice (with and without its hover hint) and shows one by the kind of screen:
    # forcing the hinted copy to show would draw every tile twice on a phone.
    assert not any('div:has(> [data-testid="stTooltipIcon"])' in s and "display" in b for s, b, _ in _rules(css))


def test_high_contrast_keeps_each_tiles_tone():
    for tone, color in (("r", "no_instructor"), ("o", "needs"), ("k", "conflict"), ("g", "ready")):
        rule = re.search(rf'\.st-key-rb_kpis \[class\*="st-key-rb_kpi_{tone}_"\] button \{{([^}}]*)\}}',
                         access.HIGH_CONTRAST_CSS)
        assert rule and f"var(--st-{color}-border) !important" in rule.group(1), tone


def test_readable_font_keeps_the_last_paragraphs_margin():
    css = access.css(Settings(readable=True))
    assert '.stMarkdown [data-testid="stMarkdownContainer"] > p:last-child:not([class]) { margin-bottom: 1rem; }' in css


def test_numbers_in_a_row_share_a_line(monkeypatch):
    css = _sent(monkeypatch)
    assert "align-items:stretch" in _one(css, '[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] '
                                              '[data-testid="stMetric"])')
    assert "flex:1 1 auto" in _one(css, '[data-testid="stElementContainer"]:only-child > [data-testid="stMetric"] '
                                        '[data-testid="stMetricLabel"]')
