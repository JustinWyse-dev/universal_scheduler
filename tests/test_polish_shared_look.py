"""One finished look on every page (roundup/ui.py, roundup/access.py, app.py): boxes grow to fit their words,
words wrap only between them, rows of tiles line up, nothing sits on anything else, and a click runs the page
once without greying it out. These check the CSS each page is sent and the callbacks the clicks run; the
layout itself is checked in a browser with tests/layout_check.py."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from roundup import access, ui
from roundup.access import Settings

ROOT = Path(__file__).resolve().parents[1]


def _calls(monkeypatch, **setting) -> list[tuple[str, str]]:
    """What ui.inject_css sends to the page, in order: ("markdown" or "html", the body)."""
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(ui.st, "html", lambda body, **kw: sent.append(("html", body)))
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append(("markdown", body)))
    monkeypatch.setattr(ui, "settings", lambda: Settings(**setting))
    ui.inject_css()
    return sent


def _sent(monkeypatch, **setting) -> str:
    """Everything ui.inject_css sends to the page with these Accessibility & display settings."""
    return "\n".join(body for _, body in _calls(monkeypatch, **setting))


def _rules(css: str) -> list[tuple[str, str, str]]:
    """(selector, declarations, the @media or @container it sits in) for every rule in the <style> blocks."""
    text = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", css, flags=re.S)) or css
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
    # A narrow row (a phone at extra-large text) gives its words the row's whole width under the icon, so a long
    # name ("Camps/Community/Education") isn't broken in two.
    assert "container:rb-todo / inline-size" in _one(
        css, '[class*="st-key-rb_todo_u"] [data-testid="stMarkdownContainer"]:has(> .rb-todo)')
    narrow = "@container rb-todo (max-width: 22rem)"
    assert "display:flow-root" in _one(css, ".rb-todo", exact=True, at=narrow)
    assert "float:left" in _one(css, ".rb-todo > .rb-ms", exact=True, at=narrow)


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
    assert ("min-width:calc(9.5rem + var(--rb-blocks, 6) * var(--rb-col, 7.5rem))"
            in _one(css, ".rb-overlay .rb-board", exact=True))
    # A phone draws it as a card per calendar: no grid width to keep, so the page never scrolls sideways.
    assert "min-width:0" in _one(css, ".rb-overlay .rb-board", exact=True, at=f"max-width: {access.PHONE_MAX_PX}px")
    for blocks in range(1, 10):
        assert f".rb-overlay .rb-board:has(thead th:nth-child({blocks + 1})) {{ --rb-blocks:{blocks}; }}" in css


def test_time_blocks_that_dont_all_fit_show_whole_blocks_never_half_a_lesson(monkeypatch):
    css = _sent(monkeypatch)
    # The frame measures itself, and the blocks that fit beside the names share its whole width: the frame's
    # edge falls between two blocks, never across a lesson, and scrolling sideways stops on whole blocks.
    assert "container:rb-ov / inline-size" in _one(css, '[data-testid="stMarkdownContainer"]:has(> .rb-overlay)')
    frame = _one(css, ".rb-overlay", exact=True)
    assert "max-height:none" in frame  # no second scroll bar over the last block
    assert "scroll-snap-type:x mandatory" in frame and "scroll-padding-left:9.5rem" in frame
    assert "scroll-snap-align:start" in _one(css, ".rb-overlay .rb-board thead th:not(:first-child)", exact=True)
    rem = 16
    for n in range(1, 13):
        at = f"@container rb-ov (min-width: {9.7 + 7.5 * n:g}rem)"
        assert f"--rb-col:calc((100cqw - 9.5rem - 2px) / {n})" in _one(css, ".rb-overlay", exact=True, at=at), n
        # At the narrowest frame that takes n blocks, each is still at least 7.5rem.
        frame_px = (9.7 + 7.5 * n) * rem
        assert (frame_px - 9.5 * rem - 2) / n >= 7.5 * rem, n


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
    tones = ["r", "o", "k", "g", "n"]
    css = ui.tile_tones_css(tones, contrast=True)
    for i, color in enumerate(("no_instructor", "needs", "conflict", "ready")):
        assert f"var(--st-{color}-border) !important" in _one(css, f".st-key-rb_kpis .st-key-rb_kpi_{i} button",
                                                              exact=True), tones[i]
    assert ".st-key-rb_kpi_4 " not in css  # a neutral tile keeps the plain look
    # Without high contrast the tone's edge gives way to the hover's.
    assert "!important" not in ui.tile_tones_css(tones)


def test_readable_font_keeps_the_last_paragraphs_margin():
    css = access.css(Settings(readable=True))
    assert '.stMarkdown [data-testid="stMarkdownContainer"] > p:last-child:not([class]) { margin-bottom: 1rem; }' in css


def test_numbers_in_a_row_share_a_line(monkeypatch):
    css = _sent(monkeypatch)
    assert "align-items:stretch" in _one(css, '[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] '
                                              '[data-testid="stMetric"])')
    assert "flex:1 1 auto" in _one(css, '[data-testid="stElementContainer"]:only-child > [data-testid="stMetric"] '
                                        '[data-testid="stMetricLabel"]')


# ---------------------------------------------------------------------------
# Calm: one run per click, nothing greyed out, nothing jumping on a reload
# ---------------------------------------------------------------------------
def _nested_has(selector: str) -> bool:
    """A :has() inside another :has() makes the browser drop the whole rule."""
    for m in re.finditer(r":has\(", selector):
        depth, i = 1, m.end()
        while i < len(selector) and depth:
            if selector.startswith(":has(", i):
                return True
            depth += {"(": 1, ")": -1}.get(selector[i], 0)
            i += 1
    return False


@pytest.mark.parametrize("setting", [{}, {"contrast": True}, {"text": "xlarge", "readable": True, "targets": True,
                                                                 "motion": True}])
def test_every_rule_sent_is_one_a_browser_keeps(monkeypatch, setting):
    css = _sent(monkeypatch, **setting)
    assert not [s for s, _, _ in _rules(css) if _nested_has(s)]


def test_a_click_never_greys_the_page_out(monkeypatch):
    # In the frame, which never changes: the main styles are swapped when a setting changes, and the grey-out
    # showed for that moment. The pop-ups (drawn outside .stApp) keep full strength too.
    frame = _calls(monkeypatch)[0][1]
    fade = _one(frame, '[data-stale="true"], .stale-element', exact=True)
    assert "opacity:1 !important" in fade and "transition:none !important" in fade
    # A part whose code is still loading keeps its room without flashing a grey placeholder.
    assert "visibility:hidden !important" in _one(frame, '[data-testid="stSkeleton"]', exact=True)


def test_homes_tiles_show_once_the_row_is_whole(monkeypatch):
    # The tiles arrive one at a time: while the row is the last thing on the page (more tiles may follow) it
    # keeps its room out of sight, so tiles never jump from two across to five as Home loads. Never once the
    # page goes on below it (a rerun keeps the page's parts, so a click never hides the row).
    css = _sent(monkeypatch)
    hold = _one(css, '[data-testid="stLayoutWrapper"]:has(> .st-key-rb_kpis):last-child > .st-key-rb_kpis', exact=True)
    assert "visibility:hidden" in hold and "display" not in hold
    assert not [s for s, b, _ in _rules(css) if ".st-key-rb_kpis" in s and "visibility:hidden" in b
                and ":last-child >" not in s]


def test_a_run_shows_one_still_line_under_the_top_bar_instead_of_the_running_figure(monkeypatch):
    frame = _calls(monkeypatch)[0][1]
    line = _one(frame, 'header[data-testid="stHeader"]::after', exact=True)
    assert "height:3px" in line and "opacity:0" in line and "animation" not in line
    running = '[data-testid="stStatusWidgetRunningIcon"]'
    assert "opacity:.85" in _one(frame, f'html:has({running}) header[data-testid="stHeader"]::after', exact=True)
    assert "visibility:hidden" in _one(frame, f'[data-testid="stStatusWidget"]:has({running})', exact=True)
    css = _sent(monkeypatch)
    # Reduce motion (the device's or the Less motion setting) stops its fade too.
    assert "transition: none !important" in _one(css, "*, *::before, *::after", exact=True, at="prefers-reduced-motion")
    assert "*::after { animation: none !important; transition: none !important;" in access.css(Settings(motion=True))


def test_while_a_page_loads_the_barn_cat_runs_along_the_bars_line_and_less_motion_keeps_it_still(monkeypatch):
    """The owner's ask (Dec 22): while a page loads, a black barn cat in a cowboy hat runs along the orange line under
    the top bar, drawing it out behind it from the window's left edge (brand.BARN_CAT_SVG, ui._frame_css). Only the
    bar's own pseudo-elements draw it, so nothing moves and there is nothing to click or read. With less motion (the
    device's own setting or the Less motion setting), on the TV board and on paper, it is the thin still line."""
    from roundup import brand, config as C
    from roundup.views import tv as tv_view
    running = '[data-testid="stStatusWidgetRunningIcon"]'
    cat = f'html:not(:has(.{ui.CALM})):has({running}) header[data-testid="stHeader"]'
    moving = "@media screen and (prefers-reduced-motion: no-preference)"
    (w, h), px, frames = brand.BARN_CAT_SIZE, brand.BARN_CAT_PX, len(brand.BARN_CAT_FRAMES)
    cat_w, cat_h = round(w * px), round(h * px)  # whole screen pixels (test_the_barn_cat_is_a_small_crisp_pixel_drawing)
    paws, bob = round(brand.BARN_CAT_PAWS * px), max(1, round(px))
    for setting in ({}, {"text": "xlarge"}, {"contrast": True}):
        css = _sent(monkeypatch, **setting)
        # The cat: the sprite's frames side by side, stepped through as it runs a lap across the window ...
        body = _one(css, f"{cat}::after", exact=True, at=moving)
        assert f'url("{brand.barn_cat_uri()}") 0 0 / {cat_w * frames}px {cat_h}px no-repeat' in body
        assert f"width:{cat_w}px; height:{cat_h}px;" in body and "bottom:0;" in body
        assert f"rb-cat-run {ui.CAT_LAP_S}s linear infinite" in body
        assert f"rb-cat-step {ui.CAT_STRIDE_S}s steps({frames}) infinite" in body and "rb-cat-bob" in body
        # ... from just off the window's left edge to its right edge, bobbing up one of its pixels, rounded.
        assert f"translate:-{cat_w}px 0" in _one(css, "from", exact=True, at="@keyframes rb-cat-run")
        assert "translate:100vw 0" in _one(css, "to", exact=True, at="@keyframes rb-cat-run")
        assert f"background-position:-{cat_w * frames}px 0" in _one(css, "to", exact=True, at="@keyframes rb-cat-step")
        assert f"transform:translateY(-{bob}px)" in _one(css, "to", exact=True, at="@keyframes rb-cat-bob")
        # The trail: the bar's orange line, from the left edge to the cat's front paws on the same lap; the bar's
        # own rule goes navy meanwhile.
        trail = _one(css, f"{cat}::before", exact=True, at=moving)
        assert f"background:{C.ORANGE};" in trail and "height:3px" in trail and "bottom:-3px" in trail
        assert f"right:calc(100% - {paws}px)" in trail
        # Every length it runs on is a whole number of screen pixels: a half pixel would blur the drawing.
        lengths = re.findall(r"(-?[\d.]+)px", " ".join(b for s, b, at in _rules(css)
                                                       if s.startswith(cat) or at.startswith("@keyframes rb-cat-")))
        assert len(lengths) >= 8 and all(re.fullmatch(r"-?\d+", x) for x in lengths), lengths
        assert f"rb-cat-run {ui.CAT_LAP_S}s linear infinite" in trail
        assert f"border-bottom-color:{C.NAVY}" in _one(css, cat, exact=True, at=moving)
        # Nothing to click, read or make room for: empty pseudo-elements, out of the page's flow.
        for part in (trail, _one(css, 'header[data-testid="stHeader"]::after', exact=True)):
            assert 'content:""' in part and "position:absolute" in part and "pointer-events:none" in part
        # The device's reduced motion: whatever moves the cat is only where a screen that allows motion reads it.
        moves = [(s, at) for s, b, at in _rules(css) if "rb-cat-" in b and not at.startswith("@keyframes")]
        assert len(moves) == 4 and all(at == moving and s.startswith(cat) for s, at in moves)  # in both blocks
    # It comes with the frame, sent first, so it runs from a page's first load.
    frame = _calls(monkeypatch)[0][1]
    assert brand.barn_cat_uri() in _one(frame, f"{cat}::after", exact=True, at=moving)
    # The Less motion setting's own styles, and the TV board's, carry the class that keeps the cat still.
    assert f"<style class='{ui.CALM}'>" in _sent(monkeypatch, motion=True)
    assert f"class='{ui.CALM}'" not in _sent(monkeypatch)
    for kiosk in (True, False):
        assert tv_view.page_css(kiosk).startswith(f'<style class="{ui.CALM}">')


def test_the_barn_cat_is_a_small_crisp_pixel_drawing():
    """Four steps of one size, in its own colors only, drawn crisp, each frame (and so each step of its run) a whole
    number of screen pixels, in one small picture that the frame's styles carry. The owner asked for it a touch
    smaller (Dec 22): 51 x 27 screen pixels, three quarters of the first one's 68 x 36."""
    from roundup import brand
    w, h = brand.BARN_CAT_SIZE
    px, frames = brand.BARN_CAT_PX, len(brand.BARN_CAT_FRAMES)
    assert frames == 4 and (w * px, h * px) == (51, 27)
    for frame in brand.BARN_CAT_FRAMES:
        assert len(frame) == h and {len(row) for row in frame} == {w}
        assert set("".join(frame)) <= set(brand.BARN_CAT_COLORS) | {"."}
    assert f"width='{51 * frames}' height='27'" in brand.BARN_CAT_SVG
    # The trail's line ends just past the front paws: the right end of any step's bottom row, dust left out.
    front = max(len(f[-1].replace("d", ".").replace("e", ".").rstrip(".")) for f in brand.BARN_CAT_FRAMES)
    assert front < brand.BARN_CAT_PAWS
    assert "shape-rendering='crispEdges'" in brand.BARN_CAT_SVG and len(brand.BARN_CAT_SVG) < 3000
    assert re.fullmatch(r"data:image/svg\+xml,[\w%./:=,~-]+", brand.barn_cat_uri())


def test_a_greyed_out_control_never_shows_the_not_allowed_cursor(monkeypatch):
    """The owner's ask (Dec 22): hovering never shows the red "not allowed" cursor. Streamlit's rule for a greyed-out
    button beat Roundup's on hover (Home's tiles that read 0, Publish on a draft with a conflict, Prepare files'
    button, a number box's step at its limit); a widget whose own input is greyed out is greyed out as a whole.
    It comes with the frame, sent first, so it holds in every setting, and Roundup never asks for that cursor."""
    frame = _calls(monkeypatch)[0][1]
    for css in (frame, _sent(monkeypatch), _sent(monkeypatch, contrast=True, text="xlarge")):
        found = [(s, b) for s, b, _ in _rules(css) if "button:disabled:hover" in s]
        assert found and all("cursor:default !important" in b for _, b in found)
        sel = found[0][0]
        assert sel.startswith("button:disabled, button:disabled:hover, [data-disabled]:not([data-disabled=\"false\"]),")
        assert ':has(input:disabled, textarea:disabled, [role="slider"][aria-disabled="true"]) *' in sel
        for testid in ui.GREYED_WIDGETS:
            assert f'[data-testid="{testid}"]' in sel
        assert "not-allowed" not in css
    # The widgets Roundup greys out are all among them: a rule's settings (number boxes, lists, times, toggles).
    assert {"stNumberInput", "stSelectbox", "stMultiSelect", "stTimeInput", "stCheckbox"} <= set(ui.GREYED_WIDGETS)


def test_the_menu_glides_only_once_the_page_is_drawn(monkeypatch):
    css = _sent(monkeypatch)
    for s, b, at in _rules(css):
        if "transition" in b and "none" not in b and ('[data-testid="stSidebar"]' in s or "stSidebarUserContent" in s):
            assert s.startswith("html.rb-ready "), s
    assert "transition: none !important" in _one(css, '[data-testid="stSidebar"]', exact=True)
    assert "classList.add('rb-ready')" in ui._theme_marker()
    # Reduce motion and the Less motion setting keep it still once the page is ready, too.
    still = _one(css, 'html.rb-ready [data-testid="stSidebar"]', at="prefers-reduced-motion")
    assert "transition: none !important" in still
    assert 'html.rb-ready [data-testid="stSidebar"]' in access.css(Settings(motion=True))


def test_the_frame_goes_first_in_a_block_drawn_at_once(monkeypatch):
    calls = _calls(monkeypatch)
    kind, frame = calls[0]
    assert kind == "markdown" and frame.startswith("<style class='rb-frame'>") and frame.endswith("</style>")
    # The bar, the sidebar's place and the room the page keeps for it before it's drawn.
    assert "position: fixed !important" in _one(frame, 'header[data-testid="stHeader"]', exact=True)
    assert "position: fixed !important" in _one(frame, '[data-testid="stSidebar"]', exact=True)
    assert "margin-left: var(--rb-side)" in _one(
        frame, '[data-testid="stAppViewContainer"]:not(:has(> [data-testid="stSidebar"])) > div:has(> '
               '[data-testid="stMain"])', at="min-width: 769px")
    # A text block: no comments or words a page's text could pick up, and it takes no room.
    assert "/*" not in frame and "\n" not in frame
    assert "display: none !important" in _one(frame, '[data-testid="stElementContainer"]:has(> '
                                                     '[data-testid="stMarkdown"] style.rb-frame)')
    assert all(kind == "html" for kind, _ in calls[1:])


def test_the_pages_side_margins_grow_with_the_window(monkeypatch):
    frame = _calls(monkeypatch)[0][1]
    block = _one(frame, ".block-container", exact=True, at="")
    assert "padding-left: clamp(16px, 4vw, 80px) !important" in block
    assert "padding-right: clamp(16px, 4vw, 80px) !important" in block
    assert "5rem" not in _sent(monkeypatch).split("rb-frame", 1)[0]


def test_what_is_under_the_menu_waits_out_of_sight_until_the_menu_is_drawn(monkeypatch):
    frame = _calls(monkeypatch)[0][1]
    wait = _one(frame, 'html:not(.rb-ready) [data-testid="stLayoutWrapper"]:has(> .st-key-rb_menu_box)'
                       ':not(:has([data-testid="stPageLink"])) ~ *', exact=True)
    assert "display: none !important" in wait  # drawn anew when shown, so nothing counts as moving
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    order = [app.index(s) for s in ("ui.inject_css()", "ui.brand_bar()", 'st.sidebar.container(key="rb_menu_box")',
                                    "ui.context()")]
    assert order == sorted(order)


def test_saving_shows_no_spinner_and_a_cold_start_still_says_what_its_doing():
    assert ui._with_plans._info.show_spinner is False
    assert ui._load._info.show_spinner.startswith("Loading the schedule snapshot")


# ---------------------------------------------------------------------------
# Accessibility & display: a change runs the page once and is saved once
# ---------------------------------------------------------------------------
@pytest.fixture
def settings_app(monkeypatch, tmp_path):
    """About the data (a light page) with the Accessibility & display pop-up open, in sample mode only (data/raw/
    pointed at an empty folder), counting the page's runs and the pop-up's draws."""
    from streamlit.testing.v1 import AppTest

    from roundup import config as C
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "health")
    seen = {"runs": 0, "drawn": []}
    css, panel = ui.inject_css, ui.access_panel

    def counted_css():
        seen["runs"] += 1
        css()

    def counted_panel(where):
        seen["drawn"].append(where)
        panel(where)

    monkeypatch.setattr(ui, "inject_css", counted_css)
    monkeypatch.setattr(ui, "access_panel", counted_panel)
    at = AppTest.from_file(str(ROOT / "tests" / "apps" / "page_runner.py"), default_timeout=120)
    at.run()
    at.button(key="side_access").click().run()
    assert not at.exception and seen["drawn"] == ["dlg"]
    seen.update(runs=0, drawn=[])
    return at, seen


def _saved(at) -> list[str]:
    """The scripts this run sends that write the rb_access cookie."""
    bodies = [str(getattr(h.proto, "body", "")) for h in at.get("html")]
    return [b for b in bodies if f"{access.COOKIE}=" in b]


@pytest.mark.parametrize("change, expected", [
    (lambda at: at.toggle(key="dlg_acc_contrast").set_value(True), Settings(contrast=True)),
    (lambda at: at.radio(key="dlg_acc_text").set_value("large"), Settings(text="large")),
    (lambda at: at.toggle(key="dlg_acc_motion").set_value(True), Settings(motion=True)),
])
def test_a_setting_changes_the_whole_page_in_one_run_and_is_saved_once(settings_app, change, expected):
    at, seen = settings_app
    change(at).run()
    assert not at.exception
    assert at.session_state["rb_access"] == expected
    # The page runs once with the new setting, the pop-up still open: never the pop-up alone first and then the
    # page again.
    assert seen == {"runs": 1, "drawn": ["dlg"]}
    saved = _saved(at)
    assert len(saved) == 1 and access.dump(expected) in saved[0]
    # Reset to defaults: the same, one run and one save.
    seen.update(runs=0, drawn=[])
    at.button(key="dlg_acc_reset").click().run()
    assert at.session_state["rb_access"] == Settings() and seen == {"runs": 1, "drawn": ["dlg"]}
    assert len(_saved(at)) == 1


def test_dark_mode_saves_the_settings_once_in_the_script_that_reloads_the_page(settings_app):
    at, seen = settings_app
    at.toggle(key="dlg_acc_dark").set_value(True).run()
    assert not at.exception and seen["runs"] == 1
    saved = _saved(at)
    # One script saves the cookie and the theme for every page, then reloads (with no glide: html.rb-ready is
    # added only once the new page is drawn).
    assert len(saved) == 1 and "stActiveTheme-" in saved[0]
    assert "JSON.stringify('Dark')" in saved[0] and "window.location.reload()" in saved[0]


# ---------------------------------------------------------------------------
# Shared layout: tab bars, links and labels wrap; Home's rail and the boards fit the screen
# ---------------------------------------------------------------------------
def test_every_tab_bar_wraps_onto_more_rows_and_underlines_the_chosen_tab(monkeypatch):
    css = _sent(monkeypatch)
    bar = _one(css, '[data-testid="stTabs"] [role="tablist"]', exact=True)
    assert "flex-wrap:wrap !important" in bar and "overflow:visible !important" in bar
    tab = _one(css, '[data-testid="stTabs"] [role="tab"]', exact=True)
    assert "white-space:normal !important" in tab and "height:auto !important" in tab
    words = _one(css, '[data-testid="stTabs"] [role="tab"] p', exact=True)
    assert "white-space:normal !important" in words and "word-break:normal" in words
    # Streamlit's sliding mark is measured once along one row: it's hidden, and the chosen tab draws its own line.
    assert "display:none !important" in _one(css, '[data-testid="stTabs"] [role="tab"] > div:empty', exact=True)
    assert "box-shadow:inset 0 -3px 0 var(--rb-link)" in _one(
        css, '[data-testid="stTabs"] [role="tab"][aria-selected="true"]', exact=True)
    # (Each selector above is exact and names no key: every tab bar, keyed or not.)
    # Bigger click targets reach the tabs (divs in this Streamlit, not buttons).
    assert '\n[role="tab"], ' in access.TARGETS_CSS and 'button[role="tab"]' not in access.TARGETS_CSS


def test_a_page_links_words_wrap_at_spaces_instead_of_being_cut_off(monkeypatch):
    css = _sent(monkeypatch)
    label = _one(css, '[data-testid="stPageLink"] a > span:last-child, [data-testid="stPageLink"] a > span:last-child *',
                 exact=True)
    for d in ("white-space:normal !important", "overflow:visible !important", "text-overflow:clip !important",
              "word-break:normal"):
        assert d in label, d
    assert "max-width:100%" in _one(css, '[data-testid="stPageLink"] a', exact=True)


def test_one_rule_wraps_the_words_on_buttons_checkboxes_and_numbers_instead_of_dots(monkeypatch):
    css = _sent(monkeypatch)
    found = [(s, b) for s, b, _ in _rules(css) if "stMarkdownEllipsis" in s]
    assert len(found) == 1
    sel, body = found[0]
    for widget in (".stButton button", ".stDownloadButton button", '[data-testid="stLinkButton"]',
                   '[data-testid="stPopover"] button', '[data-testid="stCheckbox"]', '[data-testid="stMetricValue"]'):
        assert widget in sel, widget
    assert "white-space:normal !important" in body and "text-overflow:clip !important" in body
    # Between words only: Streamlit's break-word shrinks a word's room to a letter, so "Details" split in two.
    assert "word-break:normal !important" in body and "anywhere" not in body


def test_a_column_holding_only_a_button_or_a_number_keeps_room_for_its_longest_word(monkeypatch):
    css = _sent(monkeypatch)
    above_phones = f"(min-width: {access.PHONE_MAX_PX + 1}px)"
    found = [(s, b) for s, b, at in _rules(css) if s.startswith('[data-testid="stColumn"]:has(') and above_phones in at]
    assert len(found) == 1
    sel, body = found[0]
    assert "min-width:min-content" in body
    # Only a column whose one element is the button or number: a column holding a table or a chart keeps
    # shrinking with its row as before.
    assert '[data-testid="stElementContainer"]:only-child >' in sel
    for widget in (".stButton", ".stDownloadButton", '[data-testid="stLinkButton"]', '[data-testid="stPopover"]',
                   '[data-testid="stMetric"]'):
        assert widget in sel, widget
    # Phones stack the columns (Streamlit's own minimum width there is left alone).
    assert not [s for s, b, at in _rules(css) if s.startswith('[data-testid="stColumn"]:has(') and
                "min-content" in b and above_phones not in at]


def test_homes_rail_moves_under_the_schedule_when_narrow_and_its_names_stack(monkeypatch):
    css = _sent(monkeypatch)
    rail = '[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .rb-rail-head)'
    assert "container:rb-day / inline-size" in _one(
        css, '[data-testid="stLayoutWrapper"]:has(> [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] '
             '.rb-rail-head)', exact=True)
    narrow = "@container rb-day (max-width: 57rem)"
    assert "flex-wrap:wrap !important" in _one(css, rail, exact=True, at=narrow)
    assert "flex:1 1 100% !important" in _one(css, f'{rail} > [data-testid="stColumn"]', exact=True, at=narrow)
    assert "container:rb-kv / inline-size" in _one(css, '[data-testid="stMarkdownContainer"]:has(> .rb-kv)', exact=True)
    assert "grid-template-columns:minmax(0, 1fr)" in _one(css, ".rb-kv", exact=True,
                                                          at="@container rb-kv (max-width: 18rem)")


def test_a_board_scrolls_inside_its_frame_and_never_widens_the_page(monkeypatch):
    css = _sent(monkeypatch)
    frame = " ".join(b for s, b, at in _rules(css) if s == ".rb-board-wrap" and not at)
    # What's read aloud (span.rb-sr, placed absolutely) stays inside the frame instead of widening the page.
    assert "position:relative" in frame and "max-height:min(640px, 70vh)" in frame and "overflow:auto" in frame
    chain = [(s, b) for s, b, _ in _rules(css) if s.endswith(":has(.rb-board-wrap)")]
    assert chain and "min-width:0" in chain[0][1]
    for box in ("stColumn", "stHorizontalBlock", "stVerticalBlock", "stLayoutWrapper", "stElementContainer",
                "stTabPanel"):
        assert f'[data-testid="{box}"]' in chain[0][0], box
    corner = _one(css, ".rb-board:has(.rb-name) thead th:first-child", exact=True)
    assert "left:0" in corner and "z-index:3" in corner  # the heads are already sticky at the top


def test_a_week_board_too_wide_for_its_frame_becomes_a_card_per_row(monkeypatch):
    # Large text on a tablet: a week's grid ended part-way through Thursday at the frame's edge. Each board's frame
    # is measured (Home's Time blocks grid has its own measure: it shows whole block columns instead).
    css = _sent(monkeypatch)
    assert "container:rb-bd / inline-size" in _one(
        css, '[data-testid="stMarkdownContainer"]:has(> .rb-board-wrap:not(.rb-overlay))', exact=True)
    narrow = "@container rb-bd (max-width: 36rem)"
    week = ".rb-board-wrap:has(td[data-label]):has(thead th:nth-child(6))"
    frame = _one(css, week, exact=True, at=narrow)
    assert "max-height:none" in frame and "overflow:visible" in frame
    assert "display:block" in _one(css, f"{week} :is(.rb-board, tbody, tr, td, tbody th)", exact=True, at=narrow)
    assert "display:none" in _one(css, f"{week} thead", exact=True, at=narrow)
    assert "content:attr(data-label)" in _one(css, f"{week} td[data-label]::before", exact=True, at=narrow)
    assert "border-radius:8px" in _one(css, f"{week} tbody tr", exact=True, at=narrow)
    # Only a week board (six columns or more, each cell named): two half days, or the parts of a day, keep their
    # grid, and so does a board whose cells don't say their column.
    inside = [s for s, _, at in _rules(css) if at == narrow]
    assert len(inside) >= 8 and all(s.startswith(week) for s in inside)


def test_the_program_list_sits_above_the_board_in_a_narrow_window(monkeypatch):
    css = _sent(monkeypatch)
    nav = '[data-testid="stColumn"] [class*="st-key-prognav_"]'
    assert "container:rb-prog / inline-size" in _one(
        css, f'[data-testid="stLayoutWrapper"]:has(> [data-testid="stHorizontalBlock"] > {nav})', exact=True)
    narrow = "@container rb-prog (max-width: 50rem)"
    assert "flex:1 1 100% !important" in _one(
        css, f'[data-testid="stHorizontalBlock"]:has(> {nav}) > [data-testid="stColumn"]', exact=True, at=narrow)
    assert "flex-wrap:wrap !important" in _one(
        css, '[data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stVerticalBlock"]', exact=True,
        at=narrow)


def test_what_needs_fixing_is_a_box_and_a_suggested_fix_line_stays_plain(monkeypatch):
    from types import SimpleNamespace

    from roundup import readiness
    sent: list[str] = []
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append(body))
    ctx = SimpleNamespace(status=lambda ev: readiness.Status(key=readiness.READY, label="Ready", detail="All set"),
                          conflict_ids=set(), view=SimpleNamespace(role="Program manager"))
    ui.status_panel({"event_id": "e1", "source": "outlook"}, ctx, "k")
    assert "class='rb-fixbox rb-fixbox-ready'" in sent[0] and "class='rb-fixbox-head'" in sent[0]
    assert "rb-fix " not in sent[0] and "rb-fix-" not in sent[0]
    css = _sent(monkeypatch)
    plain = [b for s, b, _ in _rules(css) if s == ".rb-fix"]
    assert len(plain) == 1 and "border" not in plain[0]  # "Suggested fix: …" under a To do item or a hit
    assert "border-left:6px solid" in _one(css, ".rb-fixbox", exact=True)


def test_a_pop_up_opens_below_the_top_bar(monkeypatch):
    """Streamlit puts a pop-up 48px from the top of the window; Roundup's bar is taller, so the pop-up's edge cut
    off the logo. Its frame now starts at the bar's height, in every Accessibility & display setting."""
    for setting in ({}, {"text": "xlarge"}, {"contrast": True}):
        css = _sent(monkeypatch, **setting)
        rule = _one(css, '[data-testid="stDialog"]', exact=True)
        assert "padding-top:var(--rb-bar, 68px) !important" in rule
        assert "--rb-bar: 68px" in css


def test_a_ready_booking_with_a_conflict_never_says_nothing_is_missing(monkeypatch):
    """Beside "⚠︎ Conflict", Ready says only that an instructor is on it; without one, its own words stay."""
    from types import SimpleNamespace

    from roundup import readiness
    sent: list[str] = []
    monkeypatch.setattr(ui.st, "markdown", lambda body, **kw: sent.append(body))
    ready = readiness.Status(key=readiness.READY, label="Ready", detail="An instructor is on it and nothing is missing.")
    for conflicts, words in (({"e1"}, "An instructor is on it.</span>"), (set(), "nothing is missing.</span>")):
        sent.clear()
        ctx = SimpleNamespace(status=lambda ev: ready, conflict_ids=conflicts, view=SimpleNamespace(role="Leadership"))
        ui.status_panel({"event_id": "e1", "source": "outlook"}, ctx, "k")
        assert words in sent[0] and ("rb-st-conflict" in sent[0]) == bool(conflicts)


# ---------------------------------------------------------------------------
# One run per click: a bar on the Timeline opens Details from a callback
# ---------------------------------------------------------------------------
def _timeline(monkeypatch, items, day=None):
    """Draw ui.day_timeline over these bars; returns what st.altair_chart was given and the page's state."""
    import pandas as pd

    from roundup import data
    day = day or pd.Timestamp("2026-12-09").date()
    drawn, state = {}, {}
    monkeypatch.setattr(ui.st, "session_state", state)
    monkeypatch.setattr(ui, "timeline_items", lambda events, d, ctx, lanes: (items, pd.DataFrame()))
    monkeypatch.setattr(ui, "_allday_strip", lambda *a, **kw: None)
    monkeypatch.setattr(ui, "settings", lambda: Settings())
    monkeypatch.setattr(data, "mountain_now", lambda: pd.Timestamp("2026-12-01 09:00"))
    monkeypatch.setattr(ui.st, "altair_chart", lambda chart, **kw: drawn.update(kw, chart=chart))
    real_container = ui.st.container

    def container(*a, **kw):
        drawn.setdefault("boxes", []).append(kw.get("key"))
        return real_container(*a, **kw)

    monkeypatch.setattr(ui.st, "container", container)
    ui.day_timeline(pd.DataFrame(), day, None, "home")
    return drawn, state


def _bar(n, start, end, title="Adaptive ski lesson", cal="adventure"):
    import pandas as pd
    s, e = pd.Timestamp(f"2026-12-09 {start}"), pd.Timestamp(f"2026-12-09 {end}")
    return {"cal": cal, "s": s, "e": e, "ids": [f"e{n}"], "label": title, "status": "confirmed", "lane": 0,
            "tip_title": title, "tip_when": f"{start}-{end}", "tip_more": ""}


def test_a_click_on_a_timeline_bar_opens_details_in_the_same_run(monkeypatch):
    opened, bumped, reruns = [], [], []
    monkeypatch.setattr(ui, "open_details", lambda *a: opened.append(a))
    monkeypatch.setattr(ui, "bump", lambda key: bumped.append(key))
    monkeypatch.setattr(ui.st, "rerun", lambda *a, **kw: reruns.append(True))
    drawn, state = _timeline(monkeypatch, [_bar(1, "09:00", "10:00"), _bar(2, "11:00", "13:00", "Group day")])
    assert callable(drawn["on_select"]) and drawn["selection_mode"] == "pick" and not opened
    state[drawn["key"]] = {"selection": {"pick": [{"key": "b1"}]}}
    drawn["on_select"]()
    assert [a[:2] for a in opened] == [(["e2"], "home")] and "Group day" in opened[0][2]
    assert bumped == ["tl-home"] and reruns == []
    # A click on empty space picks nothing and opens nothing.
    state[drawn["key"]] = {"selection": {"pick": []}}
    drawn["on_select"]()
    assert len(opened) == 1


def test_a_chart_drawn_anew_after_a_click_keeps_its_room(monkeypatch):
    # The picked bar starts the chart afresh (a new key), so the next pick counts. Until the new chart is
    # drawn, its box keeps the last height: what's under it never jumps up and back down.
    drawn, _ = _timeline(monkeypatch, [_bar(1, "09:00", "10:00")])
    assert "rb_hold_tl_home" in drawn["boxes"]
    js = ui._theme_marker()
    assert "new MutationObserver" in js and "new ResizeObserver" in js and 'st-key-rb_hold_' in js
    assert "frame.style.minHeight = box.rbHeight + 'px'" in js


# ---------------------------------------------------------------------------
# Timeline labels fit their bars, in pixels
# ---------------------------------------------------------------------------
def test_a_timeline_label_fits_inside_its_bar_in_pixels_and_never_runs_into_the_next_bar(monkeypatch):
    """A label is picked to fit inside its own bar, with room to spare at both ends (Dec 21: labels picked for the
    time up to the next bar ran over their own bar's end). A bar with room for none of its labels names itself
    just after its end, in the empty time up to the next bar on its row (or the chart's end), so no label is ever
    drawn over a bar's edge or another bar. tests/test_timeline_labels.py works the picks out at every width.
    Its steps name what it is, never its code (owner, Dec 23, 2026: names everywhere)."""
    short_bar = {**_bar(2, "16:00", "16:20", "Group day visit"), "short": "Group 4:00", "name": "Group", "code": "GD"}
    drawn, _ = _timeline(monkeypatch, [_bar(1, "09:00", "16:00", "Adaptive ski lesson"), short_bar])
    spec = drawn["chart"].to_dict()
    inside, after = (layer for layer in spec["layer"] if (layer["mark"].get("type") if isinstance(layer["mark"], dict)
                                                          else layer["mark"]) == "text")
    # The layers share one x scale: a bar's own pixels, its start to its end, less the room kept at both ends.
    room = f"(scale('x', toDate(datum.e)) - scale('x', toDate(datum.s)) - {ui.LABEL_IN + ui.LABEL_END})"
    room_after = f"(scale('x', toDate(datum.n)) - scale('x', toDate(datum.e)) - {ui.LABEL_GAP + ui.LABEL_END})"
    assert (inside["encoding"]["x"]["field"], inside["mark"]["dx"]) == ("s", ui.LABEL_IN)
    # The limit is only a guard, 2 px short of the bar's end: a guess a pixel short never cuts a word to "…".
    assert inside["mark"]["limit"] == {"expr": f"max(1, {room} + {ui.LABEL_END - 2})"}
    assert inside["mark"]["text"] == {"expr": ui.fit_expr(room, 3, "t", "wt")}
    assert ui.fit_expr("R", 2, "t", "wt") == "R >= datum.wt0 ? datum.t0 : R >= datum.wt1 ? datum.t1 : ''"
    assert (after["encoding"]["x"]["field"], after["mark"]["dx"]) == ("e", ui.LABEL_GAP)
    assert after["mark"]["limit"] == {"expr": f"max(1, {room_after} + {ui.LABEL_END - 2})"}
    # After the bar: its title, its short form and its name; never a code, inside or after.
    assert after["mark"]["text"] == {"expr": f"{room} >= datum.wmin ? '' : {ui.fit_expr(room_after, 3, 'a', 'wa')}"}
    for layer in (inside, after):
        assert "text" not in layer["encoding"]  # the label is picked per bar, never a fixed string cut to "…"
    rows = {r["key"]: r for d in spec["datasets"].values() for r in d if "t0" in r}
    long, short = rows["b0"], rows["b1"]
    assert long["t0"] == "Adaptive ski lesson" and long["wt0"] == ui.text_px("Adaptive ski lesson")
    assert [short[f"t{i}"] for i in range(3)] == ["Group day visit", "Group 4:00", "Group"]
    assert [short[f"a{i}"] for i in range(3)] == ["Group day visit", "Group 4:00", "Group"]
    assert short["wt2"] < short["wt1"] < short["wt0"] and short["wmin"] == short["wt2"]
    assert "GD" not in {v for k, v in short.items() if k[:1] in "ta" and k[1:].isdigit()}
    # The long bar's room after it stops where the short one starts on the same row; the short one's at the end.
    assert (long["n"], short["n"]) == (short["s"], "2026-12-09T18:00:00")
    # A bar's code: its program code, or its title's first word (what a bar with no program is called).
    assert ui._code({"program_code": "IC/TB", "title": "IC - A.B."}) == "IC"
    assert ui._code({"program_code": None, "title": "Private lesson"}) == "Private"
    assert ui._cluster("ski", [{"s": short_bar["s"], "e": short_bar["e"], "event_id": f"e{n}",
                                "event_type": "individual lesson"} for n in range(3)])["code"] == "3 bookings"


def test_label_widths_are_guessed_on_the_generous_side():
    # Widths measured in a browser in the chart's font (Source Sans, 12px).
    for text, measured in (("SS 9:00", 35.9), ("Sample 10:30", 67.3), ("Group", 31.1), ("MMMMMMMMMM", 87.2),
                           ("abcdefghijklmnopqrstuvwxyz", 147.1), ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 176.7),
                           ("Hold · Pending request · Group visit", 175.4)):
        assert measured <= ui.text_px(text) <= measured * 1.25 + 4, text
    assert ui.text_px("Group visit", 18) > ui.text_px("Group visit") * 1.4  # larger text
    assert ui.text_px("Group visit", readable=True) > ui.text_px("Group visit")  # the Readable font is wider
