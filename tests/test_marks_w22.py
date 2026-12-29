"""Marks that don't borrow (Wave 22, lead item L3): each status keeps a mark and a look of its own on every page.
Dashed is a conflict's alone; "?" is Staffing unknown's; a hold is ◐, striped with a solid edge; a request the
hourglass and "Requested"; cancelled a grey "– Cancelled"; nothing draws ✖.

Invented data only."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from roundup import config as C
from roundup import holds, readiness, resday, ui
from roundup.views import calendar_view as cv
from roundup.views import center_home, chips

from .test_polish_shared_look import _rules, _sent

ROOT = Path(__file__).resolve().parents[1]
CROSS = "\u2716"  # ✖, a heavy cross: never a mark of Roundup's
HALF = "\u25d0"   # ◐, a hold's mark alone

# A status class in the page's CSS (each status's own look) and the conflict's (the one that may be dashed).
STATUS_CLASS = re.compile(r"rb-st-(no_instructor|needs|ready|unknown|cancelled)\b|rb-status-\w+|"
                          r'\[class\*="-(p|d|x|sr|so|sg|su|sx)-"\]')
CONFLICT_CLASS = re.compile(r'rb-st-conflict|rb-conflict|\[class\*="-s[a-z]*k-"\]')


def _dashed_status_rules(css: str) -> list[tuple[str, str]]:
    """Every rule that draws a status's look dashed, unless each part of its selector is a conflict's."""
    out = []
    for sel, body, _ in _rules(css):
        if "dashed" not in body or not STATUS_CLASS.search(sel):
            continue
        parts = [p for p in sel.split(",") if p.strip()]
        if not all(CONFLICT_CLASS.search(p) for p in parts):
            out.append((sel, body))
    return out


@pytest.mark.parametrize("setting", [{}, {"contrast": True}])
def test_no_state_but_a_conflict_draws_a_dashed_border_on_the_page(monkeypatch, setting):
    css = _sent(monkeypatch, **setting)
    assert _dashed_status_rules(css) == []
    # The conflict pill itself is dashed (theme.CONFLICT), and so is a conflict's outline on a card.
    assert any("dashed" in b for s, b, _ in _rules(css) if s.strip() == ".rb-st-conflict")


def test_no_state_but_a_conflict_is_dashed_in_the_tables_every_page_reads():
    assert {k: v["border"] for k, v in C.STATUSES.items() if v["border"] == "dashed"} == {}
    assert [k for k, (_, _, style) in chips.LOOK.items() if style == "dashed"] == ["conflicts"]
    assert [k for k, (_, _, style) in cv.CHIP_LOOK.items() if style == "dashed"] == [cv.CONFLICT]
    assert "dashed" not in set(ui._DASH.values())  # Home's timeline: a hold's bar has a solid edge
    # Whole center's scoreboard: only the conflicts count is dashed.
    for sel, body, _ in _rules(center_home.CSS):
        if "dashed" in body:
            assert "-conflicts" in sel and "-staffing_unknown" not in sel, sel


@pytest.mark.parametrize("p", [ui.LIGHT, ui.DARK])
def test_the_calendar_draws_no_state_but_a_conflict_dashed(p):
    for sel, body, _ in _rules(cv._css(p)):
        if "dashed" not in body:
            continue
        named = re.search(r"rb-st-(no_instructor|needs|ready|unknown|cancelled)|rb-(hold|request|draft|estimate)\b", sel)
        assert not named, (sel, body)


def test_a_hold_pill_is_striped_inside_a_solid_edge_never_a_striped_edge_that_reads_as_dashed():
    import pandas as pd

    from roundup.views import groups_board, groups_home, programs
    for css in (groups_board.CSS, groups_home.CSS, programs.LODGE_CSS):
        assert ") border-box" not in css  # stripes painted on the edge itself look dashed at a glance
    hold = next(b for s, b, _ in _rules(groups_board.CSS) if s.strip() == ".rb-hd-st")
    assert "solid" in hold and "repeating-linear-gradient" in hold
    held = next(b for s, b, _ in _rules(groups_home.CSS) if s.strip() == ".rb-gh-st.rb-gh-held")
    assert "solid" in held and "repeating-linear-gradient" in held
    # A draft or an estimate is dotted on both boards.
    assert any("dotted" in b for s, b, _ in _rules(groups_board.CSS) if "rb-hd-est" in s)
    assert any("dotted" in b for s, b, _ in _rules(groups_home.CSS) if "rb-gh-est" in s)
    today = date(2026, 12, 17)
    row = {"status": "draft", "day": today, "title": "Archery", "group": "", "place": "", "next_step": "Publish it",
           "event_id": "x", "words": "\u270e Draft · starts today", "start": pd.Timestamp("2026-12-17 10:00"),
           "end": pd.Timestamp("2026-12-17 11:00"), "all_day": False}
    assert "rb-hd-st rb-hd-est" in groups_board.table_html([row])
    assert "rb-hd-st rb-hd-est" not in groups_board.table_html([{**row, "status": "hold", "words": f"{HALF} On hold"}])


def test_no_state_but_staffing_unknown_uses_a_question_mark():
    assert [k for k, mark in readiness.ICONS.items() if mark == "?"] == [readiness.UNKNOWN]
    assert [k for k, v in C.STATUSES.items() if "?" in v["icon"]] == []
    for status in C.STATUSES:
        badge = re.sub(r"<[^>]+>", "", ui.status_badge(status))
        assert "?" not in badge, status
    # A request: the hourglass and "Requested", in a badge (the icon) and in plain words (C.STATUSES' mark).
    request = ui.status_badge("request")
    assert "hourglass" in request and "Requested" in request
    assert ui.status_text("request") == f"{C.STATUSES['request']['icon']} Requested"


def test_none_uses_a_heavy_cross_and_cancelled_reads_a_grey_dash(monkeypatch):
    assert all(CROSS not in v["icon"] for v in C.STATUSES.values())
    assert all(CROSS not in mark for mark in readiness.ICONS.values())
    assert ui.status_text("cancelled") == "– Cancelled" and readiness.ICONS[readiness.CANCELLED] == "–"
    found = [str(p.relative_to(ROOT)) for p in (ROOT / "roundup").rglob("*.py")
             if CROSS in p.read_text(encoding="utf-8")]
    assert found == []
    # Grey, never struck through: the badge and the pill say "Cancelled" plainly.
    pills = [b for s, b, _ in _rules(_sent(monkeypatch)) if s.strip() in (".rb-st-cancelled", ".rb-status-cancelled")]
    assert len(pills) == 2 and all("line-through" not in b for b in pills)


def test_only_a_hold_uses_the_half_circle():
    assert [k for k, v in C.STATUSES.items() if v["icon"] == HALF] == ["hold"]
    assert HALF not in readiness.ICONS.values()
    assert [s for s in ("hold", "request", "draft", "estimate") if holds.mark(s) == HALF] == ["hold"]
    # A hold's words, a request's and a draft's each lead with their own mark.
    day = date(2026, 12, 20)
    for status, mark in (("hold", HALF), ("request", C.STATUSES["request"]["icon"]),
                         ("draft", C.STATUSES["draft"]["icon"])):
        said = holds.words({"status": status, "day": day, "days_to": 3, "days_held": 2, "since_from": "scheduled"},
                           date(2026, 12, 17))
        assert said.startswith(f"{mark} "), said
    # A lodge stay on request says so with the hourglass, never ◐.
    stay = {"status": "request", "title": "Lodge Room 202 – Program", "booked": 2,
            "start": "2026-12-20 15:00", "end": "2026-12-22 11:00"}
    words = resday.stay_words(stay)
    assert words.startswith(f"{C.STATUSES['request']['icon']} Requested") and HALF not in words


def test_waiting_asked_and_cant_make_it_never_borrow_a_conflicts_dashed_edge(monkeypatch):
    """Wave 22 lead (the leader's walk): "Not confirmed yet" and "Waiting for approval" (rb-chip-proposed), a request
    waiting for a yes on To approve, coverage with 2 or fewer free, can't make it on a person's day and time off asked
    for were dashed too. They keep solid or dotted edges; an ⓘ check's grey dashed edge and Team day's on-call band stay
    (each said in words)."""
    from roundup.views import day_panel, team_availability, team_day
    sent = _sent(monkeypatch)
    looks = {s.strip(): b for s, b, _ in _rules(sent + "".join(f"<style>{c}</style>" for c in (
        day_panel.CSS, team_day.CSS, team_availability.CSS)))}
    for sel in (".rb-chip-proposed", ".rb-cov-low", ".rb-dp-bar.rb-dp-cant", ".rb-dp-off.rb-dp-asked",
                ".rb-td-off.rb-td-asked", ".rb-dp-usual"):
        assert sel in looks and "dashed" not in looks[sel], (sel, looks.get(sel))
    assert "solid" in looks[".rb-attn.rb-attn-check.rb-appr"]
    assert "dotted" in looks[".rb-dp-off.rb-dp-asked"] and "dotted" in looks[".rb-td-off.rb-td-asked"]
    # Team day's on-call band is dashed and says so in words: its spoken name and the person's line (Wave 23 took the
    # key line off the page; Help explains the marks).
    from types import SimpleNamespace

    from roundup import assistant
    on_call = SimpleNamespace(day=date(2026, 12, 16), blocks=[], off=[], asked=[],
                              all_day=[SimpleNamespace(event_type=assistant.ON_CALL)])
    assert "dashed" in looks[".rb-td-oncall"] and team_day.fact(on_call) == "On call · free to cover"


def test_time_off_on_ski_lessons_and_the_lobby_boards_offered_tag_are_never_dashed():
    """Ski lessons' card on the viewer's own time off and its time-off line, and the lobby board's "Offered on Home"
    tag, were dashed. Each says what it is in words, with a solid edge (Wave 22 lead)."""
    from roundup.views import ski_instructor
    from roundup.views import tv as tv_view
    assert "dashed" not in ski_instructor.CSS
    offered = re.search(r"(?m)^\.tv-offered \{(.*?)\}", tv_view.page_css(kiosk=True), flags=re.S)
    assert offered and "2px solid #003C69" in offered.group(1) and "dashed" not in offered.group(1)
