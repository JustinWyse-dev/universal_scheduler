"""The barn cat easter eggs: five still drawings of the barn cat, each in one fixed place.

While a page loads, the barn cat runs along the top bar's orange line (brand.BARN_CAT_SVG, ui._frame_css). Here it
sits still, in five spots, and each spot always shows the same pose (SPOTS; nothing is random):
- todo_clear: Home's To do with nothing left in it. Napping, its hat slid down over its eyes (the lead's hook in
  views/home.py).
- find_nothing: Find, when nothing matches. Tracking, nose to the ground, paw prints ahead.
- page_closed: a page closed to this role (app.page_closed). Sitting up, tipping its hat.
- broke: a page that couldn't load (help.broke). Standing, with its lasso.
- about_end: the end of About the data. Curled up asleep, its hat resting on its head.

Each is decorative and silent: an <img> with alt="" and aria-hidden, with no title and no words, so a screen reader
reads nothing and nothing new is said on screen. It sits on a line of its own, centered under the words, at most 48 x
27 pixels, and never moves (no animation, no transition), so Less motion changes nothing and the running cat is left
as it is. Its colors are the barn cat's own (brand.BARN_CAT_COLORS), inside the drawing; css() has none.

At most one a page: app.py calls start() on every run of a page, right after ui.header, and the first spot drawn
after it takes the run's one cat (a flag in the session). Find's results rerun on their own (an st.fragment, without
app.py), so its spot (ON_DEMAND) never asks the flag; it still takes it, so nothing else on that run draws one.

Never on the TV boards or the sign-in refusals (they stop before ui.header, so start() never runs there, and no spot
gives a cat until it has; ?board= in the address gives none either, and every rule in css() sits under
html:not(:has(#rb-tv))), never on Prepare files (NEVER_ON), never in exports or import files (roundup/exports and
the TV modules never import this module, and nothing Roundup writes to a file holds a cat), and never on paper.
spot() never raises: anything that goes wrong gives no cat.

config.BARN_CAT_EGGS (ROUNDUP_BARN_CAT_EGGS=0 where Roundup runs) turns them all off, in both modes.
"""
from __future__ import annotations

import functools

import streamlit as st

from . import brand
from . import config as C

# The drawings: pixel art on the running cat's grid (brand._BARN_CAT_ART, 34 x 18), one character per pixel, a letter
# of brand.BARN_CAT_COLORS or "." for clear, at most 32 x 18 so each is at most 48 x 27 screen pixels at
# brand.BARN_CAT_PX. Where the head shows it is the running cat's own (hat, band, ears, eyes, nose, whiskers).
POSES: dict[str, tuple[str, ...]] = {
    # Sitting low, its legs folded into a flat belly line and its tail curled on the ground behind it; its hat has
    # slid down three rows, so the brim covers its eyes.
    "nap": (
        "...................TtT........",
        "..............OO..LTtTT..OO...",
        "..............OKO.LTTTt.OKO...",
        "............TTOKNOBBBBBONKOTT.",
        "............TTTTTTTTTTTTTTTTT.",
        ".........OOOOOOKKKKKKKKKKKO...",
        ".......OOKKKKKOKKKKKNKKKKKOwww",
        "......OKKKKKKKOKKKKOKOKKKKO...",
        ".....OKKKKKKKKOKKKKKKKKKKKOwww",
        ".....OKKKKKKKKKOKKKKKKKKKO....",
        "....OKKKKKKKKKKKOOOOOOOOOKO...",
        "O...OKKKKKKKKKKKKKKKKKKKKKO...",
        "OKO.OKKKKKKKKKKKKKKKKKKKKKKO..",
        "OKOOOKKKKKKKKKKKKKKKKKKOKKKO..",
        ".OKKKKKKKKKKKKKKKKKKKKKOKKKO..",
        "..OOOOOOOOOOOOOOOOOOOOOOOOOO..",
    ),
    # Head lowered four rows, chin to the ground, its hat tipped forward and its tail up; three paw prints in the
    # dust ahead of it.
    "track": (
        ".OO...........................",
        "OKKO..........................",
        "OKO...........................",
        ".OKO..........................",
        "..OKOOOOO........TtT..........",
        "..OKKKKKKOOO...LTtTT.OO.......",
        "..OKKKKKKKOKO..LTTTtOKO.......",
        "..OKKKKKTTOKNOBBBBBONKO.......",
        "..OKKKKKTTTTTTTTTTTTTTT.......",
        "..OKKKKKKKOKKKKKKKKKKKTTTT....",
        "..OKKKKKKKOKKKKKKKKKKKO.......",
        "..OKKKKKKKOKYYKKKKKYYKO.......",
        "...OKKKKKKOKYKKKKKKYKKO.......",
        "..OKKOKKOOOKKKKKNKKKKKOwww....",
        "..OKKOKKO.OKKKKOKOKKKKO.......",
        "..OKKOKKO.OKKKKKKKKKKKOwww....",
        "..OKKOKKO..OKKKKKKKKKO.e..e..e",
        "...OO.OO....OOOOOOOOO.ee.ee.ee",
    ),
    # Sitting up, eyes open, one paw raised to the brim: the hat lifted two rows off its head and tilted one column.
    "tip_hat": (
        "..........TtT.......",
        ".........LTtTT......",
        ".........LTTTt......",
        "..TT.....BBBBB...TT.",
        "OOTTTTTTTTTTTTTTTTT.",
        "OKO.OO.........OO...",
        "OKO.OKO.......OKO...",
        "OKO.OKNOOOOOOONKO...",
        "OKO.OKKKKKKKKKKKO...",
        "OKO.OKYYKKKKKYYKO...",
        "OKO.OKYKKKKKKYKKO...",
        "OKO.OKKKKKNKKKKKOwww",
        "OKO.OKKKKOKOKKKKO...",
        "OKOOOKKKKKKKKKKKOwww",
        ".OKKKOKKKKKKKKKOKO..",
        "..OKKKOOOOOOOOOKKKO.",
        "..OKKKKOKKOKKOKKKKO.",
        "...OOOOOOOOOOOOOOO..",
    ),
    # Standing, a loop of tan rope over its back and the rope running down to a raised front paw.
    "lasso": (
        "..TTTTTT...........TtT........",
        ".T......T.....OO..LTtTT..OO...",
        "T........t....OKO.LTTTt.OKO...",
        ".t......t...TTOKNOBBBBBONKOTT.",
        "..tttttt.T..TTTTTTTTTTTTTTTTT.",
        "..........TOO.OKKKKKKKKKKKO...",
        "..........OKKOOKKKKKKKKKKKO...",
        ".....OOOOOOKKOOKYYKKKKKYYKO...",
        "....OKKKKKOKKOOKYKKKKKKYKKO...",
        "...OOKKKKKOKKOOKKKKKNKKKKKOwww",
        "..OKOKKKKKKKKOOKKKKOKOKKKKO...",
        ".OKOOKKKKKKKKKOKKKKKKKKKKKOwww",
        ".OKOOKKKKKKKKKKOKKKKKKKKKO....",
        ".OO..OKKKKKKKKKKOOOOOOOOO.....",
        "....OKKOKKOOOOKKO.............",
        "....OKKOKKO...OKKO............",
        "....OKKOKKO...OKKO............",
        ".....OO.OO.....OO.............",
    ),
    # Curled into a round loaf, head tucked and eyes closed (short cream lines), its tail wrapped round the front and
    # its hat resting tilted on its head.
    "curled": (
        ".............TtT......",
        ".......OO...LTtTT.OO..",
        "..OOOOOOKO..LTTTtOKO..",
        ".OKKKTTOKNOOBBBBBNKO..",
        "OKKKKTTTTTTTTTTTTTT...",
        "OKKKKKKOKKKKKKKKKKTTTT",
        "OKKKKKKOKOOKKKKKOOKO..",
        "OKKKKKKOKKKKKNKKKKKOw.",
        "OKKOOOOOOOOOOOOOOOOOO.",
        "OKKKKKKKKKKKKKKKKKKKKO",
        ".OKKKKKKKKKKKKKKKKKKO.",
        "..OOOOOOOOOOOOOOOOOO..",
    ),
}

# Each spot -> its pose: fixed, so a spot shows the same cat every time.
SPOTS = {"todo_clear": "nap", "find_nothing": "track", "page_closed": "tip_hat", "broke": "lasso",
         "about_end": "curled"}
# Spots drawn in a part of the page that reruns without app.py (Find's results): they never ask the run's flag.
ON_DEMAND = frozenset({"find_nothing"})
# Pages (their keys in app.py's pages) that never show a cat: Prepare files makes the import files.
NEVER_ON = frozenset({"prepare"})
# The session's flag (a cat was drawn on this run) and the page this run shows, both set by start().
DRAWN = "_rb_cat_drawn"
PAGE = "_rb_cat_page"
# Every rule in css() sits under this: never on a TV board, whatever is left on the page.
SCOPE = "html:not(:has(#rb-tv))"


@functools.lru_cache(maxsize=None)
def uri(pose: str) -> str:
    """The pose as a data URI for an <img>: one frame of the running cat's own kind of sprite (crisp, one path per
    color), encoded as brand.barn_cat_uri encodes."""
    return brand.svg_data_uri(brand._pixel_sprite((POSES[pose],), brand.BARN_CAT_COLORS, brand.BARN_CAT_PX))


def img(pose: str) -> str:
    """The pose's <img>: decorative (alt="", aria-hidden), no title and no words, its size in screen pixels."""
    rows = POSES[pose]
    w, h = len(rows[0]) * brand.BARN_CAT_PX, len(rows) * brand.BARN_CAT_PX
    return (f"<img class='rb-cat' src='{uri(pose)}' alt='' aria-hidden='true' width='{w:g}' height='{h:g}' "
            "draggable='false'>")


def spot(name: str) -> str:
    """The cat for this spot, as HTML to put inside the spot's own block, or "" for none: the switch is off, start()
    hasn't run in this session yet, a cat was already drawn on this run, the page never shows one (NEVER_ON), the
    address is a TV board's (?board=), the spot is unknown, or anything goes wrong. Never raises."""
    try:
        if not C.BARN_CAT_EGGS or name not in SPOTS:
            return ""
        state = st.session_state
        if PAGE not in state or state[PAGE] in NEVER_ON or "board" in st.query_params:
            return ""
        if name not in ON_DEMAND and state.get(DRAWN):
            return ""
        out = img(SPOTS[name])
        state[DRAWN] = True
        return out
    except Exception:  # noqa: BLE001 - an easter egg never breaks a page
        return ""


def draw(name: str) -> None:
    """The spot's cat on a line of its own, or nothing."""
    try:
        out = spot(name)
        if out:
            st.markdown(out, unsafe_allow_html=True)
    except Exception:  # noqa: BLE001 - help.broke draws one: it must never raise
        pass


def css() -> str:
    """The cats' styles: a line of their own, centered, never in the way of a click, a selection or a printed page.
    No animation, no transition, no color."""
    return (f"{SCOPE} .rb-cat{{display:block;margin:.4rem auto 0;pointer-events:none;user-select:none}}"
            f"@media print{{{SCOPE} .rb-cat{{display:none}}}}")


def start(page: str = "") -> None:
    """A new run of a page (app.py, right after ui.header): no cat drawn yet, the page this run shows (its key in
    app.py's pages, "prepare" for Prepare files), and the cats' styles, sent as ui.inject_css sends its own (style
    only, so they take no room on the page)."""
    try:
        st.session_state[DRAWN] = False
        st.session_state[PAGE] = page or ""
        if C.BARN_CAT_EGGS:
            st.html(f"<style>{css()}</style>")
    except Exception:  # noqa: BLE001 - never stops a page
        pass
