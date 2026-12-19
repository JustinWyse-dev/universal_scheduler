"""Approve, Decline and Publish, and their quieter partners, look and behave the same on every page.

Every decision button is drawn by ui.action_button, which gives each verb one kind of button and one icon
(ui.ACTIONS, ui.ACTION_WORDS): saying yes is primary, saying no secondary (never red), taking something back or
leaving it for later quiet. Approval lists share one row (ui.decision_row), so their buttons line up from list to
list. The checks read the source, so a new page can't draw its own Approve by hand.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from roundup import ui

ROOT = Path(__file__).resolve().parents[1]
SOURCES = sorted((ROOT / "roundup").rglob("*.py")) + [ROOT / "app.py"]
BUTTONS = {"button", "form_submit_button"}


def _label(node: ast.expr | None) -> str | None:
    """A label's fixed start: a string, or an f-string's text before its first value."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant):
        return str(node.values[0].value)
    return None


def _verb(label: str) -> str | None:
    """The decision a label starts with ("Publish the 3 drafts" -> "Publish"), longest first."""
    for word in sorted(ui.ACTION_WORDS, key=len, reverse=True):
        if label == word or label.startswith((word + " ", word + ":")):
            return word
    return None


def _calls(name: set[str]):
    for path in SOURCES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) in name:
                yield path.relative_to(ROOT), node


def _arg(node: ast.Call, i: int, name: str) -> ast.expr | None:
    if len(node.args) > i:
        return node.args[i]
    return next((k.value for k in node.keywords if k.arg == name), None)


def test_every_decision_button_is_drawn_by_the_shared_helper():
    hand_made = [f"{path}:{node.lineno} {label!r}" for path, node in _calls(BUTTONS)
                 if (label := _label(_arg(node, 0, "label"))) and _verb(label)]
    assert hand_made == [], "draw these with ui.action_button"


# A decision's word anywhere in a label ("Assign and publish"), not only first; and the icons of saying yes.
DECISION_WORDS = re.compile(r"\b(publish|approve|decline|discard)\b", re.I)
YES_ICONS = {icon for kind, icon in ui.ACTIONS.values() if kind == "primary"}


def _texts(node: ast.expr | None) -> str:
    """Every fixed piece of a label, an f-string's too."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return " ".join(str(v.value) for v in node.values if isinstance(v, ast.Constant))
    if isinstance(node, ast.IfExp):
        return f"{_texts(node.body)} {_texts(node.orelse)}"
    return ""


def test_no_button_drawn_by_hand_looks_or_reads_like_a_decision():
    """The Assign pop-up's "Assign and publish" was drawn by hand with the publish icon: its label doesn't start
    with a decision's word, so the check above missed it. A button by hand never carries a yes's icon nor a
    decision's word anywhere in its label."""
    found = []
    for path, node in _calls(BUTTONS):
        icon = _arg(node, 99, "icon")
        icon = icon.value if isinstance(icon, ast.Constant) else ""
        words = _texts(_arg(node, 0, "label"))
        if icon in YES_ICONS or DECISION_WORDS.search(words):
            found.append(f"{path}:{node.lineno} {words!r} {icon}")
    assert found == [], "draw these with ui.action_button"


def test_each_verb_has_one_kind_of_button():
    seen = 0
    for path, node in _calls({"action_button"}):
        kind, label = _arg(node, 0, "kind"), _label(_arg(node, 1, "label"))
        assert isinstance(kind, ast.Constant) and kind.value in ui.ACTIONS, f"{path}:{node.lineno}"
        if label is not None:
            assert _verb(label), f"{path}:{node.lineno} {label!r} isn't one of ui.ACTION_WORDS"
            assert ui.ACTION_WORDS[_verb(label)] == kind.value, f"{path}:{node.lineno} {label!r}"
        seen += 1
    assert seen >= 15  # Team availability, Assignments, Conflicts, offers, shift answers, Prepare files


def test_yes_is_primary_no_is_secondary_and_never_red_and_later_is_quiet():
    kinds = {k: t for k, (t, _) in ui.ACTIONS.items()}
    assert {k for k, t in kinds.items() if t == "primary"} == {"approve", "publish", "confirm", "pick_up"}
    assert {k for k, t in kinds.items() if t == "secondary"} == {"decline", "discard"}
    assert {k for k, t in kinds.items() if t == "tertiary"} == {"undo", "later"}
    assert all(icon.startswith(":material/") for _, icon in ui.ACTIONS.values())
    assert set(ui.ACTION_WORDS.values()) == set(ui.ACTIONS)


def test_approval_lists_share_one_row():
    from roundup.views import assign, team_availability
    import inspect
    for fn in (assign.pending_list, team_availability._approve_tab):
        src = inspect.getsource(fn)
        assert "ui.decision_row(" in src and "st.columns(" not in src, fn.__qualname__
