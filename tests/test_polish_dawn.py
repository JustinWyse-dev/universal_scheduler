"""Three edges that must hold at any width or setting (the last polish round before Dec 23, 2026):

- Details' "Planned in Roundup" with Undo beside each line (ui.plan_block): the heading and its lines are one box
  (st-key-rb_planlist_), and that box's own left edge is the one dotted edge down all of them, never a dotted edge
  on each line that stops between them or beside an Undo.
- Assignments > Your changes: a line with Undo beside it (ui.decision_row) has its rule under the whole row, its
  Undo included, never under its words' column alone.
- The day panel (views/day_panel.py): a bar's own border never reaches past the grid, so the box never scrolls
  sideways for it; the grid clips at its own edge, as a box, never a scroll box (its labels stay sticky).

The CSS is read as ui.inject_css sends it (tests/test_polish_shared_look.py's helpers), in each setting: default, high
contrast and extra-large text (dark mode reads the same rules through its colors, var(--rb-heading))."""
from __future__ import annotations

import pytest

from roundup.views import day_panel

from .test_polish_shared_look import _bodies, _one, _sent

SETTINGS = ({}, {"contrast": True}, {"text": "xlarge"}, {"contrast": True, "text": "xlarge"})


@pytest.mark.parametrize("setting", SETTINGS, ids=lambda s: "-".join(map(str, s.values())) or "default")
def test_planned_in_roundup_is_one_dotted_edge_down_the_heading_and_its_lines(monkeypatch, setting):
    css = _sent(monkeypatch, **setting)
    box = _one(css, '[class*="st-key-rb_planlist_"]', exact=True)
    assert "border-left:4px dotted var(--rb-heading)" in box
    for part in (".rb-plans.rb-plan-head", ".rb-plans.rb-plan-line"):
        assert "border-left:0" in " ".join(_bodies(css, part)), part  # no edge of its own: the box's is the one
    # Each line keeps its own height (no 1rem pull-up), so the last one ends inside the edge.
    lines = '[class*="st-key-rb_planlist_"] [data-testid="stMarkdownContainer"]:has(> .rb-plans)'
    assert "margin-bottom:0 !important" in _one(css, lines, exact=True)


def test_your_changes_rule_runs_under_the_whole_row_undo_included(monkeypatch):
    css = _sent(monkeypatch)
    row = _one(css, '.st-key-yc_list [data-testid="stHorizontalBlock"]:has(.rb-yc)', exact=True)
    assert "border-bottom:1px solid var(--rb-border)" in row
    words = _one(css, '.st-key-yc_list [data-testid="stHorizontalBlock"] .rb-yc', exact=True)
    assert "border-bottom:0" in words  # the words' own rule would stop at the Undo column
    held = '.st-key-yc_list [data-testid="stHorizontalBlock"] [data-testid="stMarkdownContainer"]:has(> .rb-yc)'
    assert "margin-bottom:0 !important" in _one(css, held, exact=True)  # their last line ends above the rule
    assert "border-bottom:1px solid var(--rb-border)" in _one(css, ".rb-yc", exact=True)  # a line with no Undo


def test_the_day_panel_grid_clips_at_its_own_edge_and_never_scrolls_sideways_for_a_bar():
    grid = day_panel.CSS.split(".rb-dp-grid {", 1)[1].split("}", 1)[0]
    assert "overflow-x:clip" in grid  # clip, never hidden: no scroll box, so the names stay sticky
    assert "overflow-x:auto" in day_panel.CSS.split(".rb-dp-box {", 1)[1].split("}", 1)[0]
    assert "display:block; grid-column: var(--c) / -1;" in day_panel._cols_css(16)  # FIRST_ONLY's rule as it was
