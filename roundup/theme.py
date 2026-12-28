"""Status colors: the one place they are set (light, dark and both high-contrast themes).

Every page shows an event's readiness the same way (roundup/readiness.py decides which):

- No instructor: red, filled. The loudest thing on any page.
- Needs people (volunteers or a horse): orange tint with a strong orange border. Orange means this and nothing
  else (Moab Orange in ui.py's palettes, --rb-accent, too): a conflict has its own look (CONFLICT, below), and
  today, the page you're on and something due are marked in navy. The one other orange is the brand's thin rule
  under the top bar, as on NAC's website. tests/test_branding.py checks every rule of the page's CSS.
- Ready: quiet. The page's own card color with a thin green accent, so problems stand out.
- Staffing unknown: neutral, a quiet solid grey edge ("?"). Never green unless the data proves it. Dashed is a
  conflict's alone (Wave 22).
- Cancelled: grey ("–"); a cancelled booking's own words may be struck through on a board.

Color is never the only cue: each status also has an icon and a word (readiness.Status).
Red isn't an NAC brand color; the owner approved it on Dec 16, 2026 for "No instructor" only.
tests/test_readiness.py checks the text contrast of every status in every theme.
"""
from __future__ import annotations

NO_INSTRUCTOR, NEEDS, READY, UNKNOWN, CANCELLED = "no_instructor", "needs", "ready", "unknown", "cancelled"
KEYS = (NO_INSTRUCTOR, NEEDS, READY, UNKNOWN, CANCELLED)

# fill: card background ("" = the page's own card color); text: words on the card; border: outline and
# the thick left edge; mark: the icon's color on a quiet card.
STATUS_COLORS: dict[str, dict[str, dict[str, str]]] = {
    "light": {
        NO_INSTRUCTOR: {"fill": "#B42318", "text": "#FFFFFF", "border": "#7A1A12", "mark": "#FFFFFF"},
        NEEDS: {"fill": "#FFEDD5", "text": "#7C2D12", "border": "#C2410C", "mark": "#9A3412"},
        READY: {"fill": "", "text": "", "border": "#3F7D20", "mark": "#3F7D20"},
        UNKNOWN: {"fill": "", "text": "", "border": "#7D828B", "mark": "#5F6063"},
        CANCELLED: {"fill": "#EFEFEF", "text": "#5F6063", "border": "#B0B3B8", "mark": "#5F6063"},
    },
    "dark": {
        NO_INSTRUCTOR: {"fill": "#C8281E", "text": "#FFFFFF", "border": "#FF8A80", "mark": "#FFFFFF"},
        NEEDS: {"fill": "#3B2511", "text": "#FFD8A8", "border": "#FB923C", "mark": "#FDBA74"},
        READY: {"fill": "", "text": "", "border": "#8FC46A", "mark": "#8FC46A"},
        UNKNOWN: {"fill": "", "text": "", "border": "#6B7280", "mark": "#A9AFB8"},
        CANCELLED: {"fill": "#232833", "text": "#A9AFB8", "border": "#4A5160", "mark": "#A9AFB8"},
    },
    "light_hc": {
        NO_INSTRUCTOR: {"fill": "#9B1C1C", "text": "#FFFFFF", "border": "#000000", "mark": "#FFFFFF"},
        NEEDS: {"fill": "#FFE4C4", "text": "#4A1800", "border": "#9A3412", "mark": "#4A1800"},
        READY: {"fill": "", "text": "", "border": "#1F5F0A", "mark": "#1F5F0A"},
        UNKNOWN: {"fill": "", "text": "", "border": "#000000", "mark": "#000000"},
        CANCELLED: {"fill": "#E6E6E6", "text": "#2E2E2E", "border": "#4A4A4A", "mark": "#2E2E2E"},
    },
    "dark_hc": {
        NO_INSTRUCTOR: {"fill": "#A51D1D", "text": "#FFFFFF", "border": "#FFFFFF", "mark": "#FFFFFF"},
        NEEDS: {"fill": "#000000", "text": "#FFC27A", "border": "#FF9F43", "mark": "#FFC27A"},
        READY: {"fill": "", "text": "", "border": "#A3E07B", "mark": "#A3E07B"},
        UNKNOWN: {"fill": "", "text": "", "border": "#FFFFFF", "mark": "#FFFFFF"},
        CANCELLED: {"fill": "#1A1A1A", "text": "#DADDE2", "border": "#8A8A8A", "mark": "#DADDE2"},
    },
}
# The conflict badge sits on a card of any status. Red means "must fix" (no instructor, or two bookings
# at once); a conflict is told apart from a missing instructor by its words, its warning icon and its
# dashed edge, on the page's own card color. No yellow: the owner found the yellow highlights confusing
# (Dec 16, 2026).
CONFLICT = {"light": {"fill": "#FFFFFF", "text": "#9B1C1C", "border": "#B42318"},
            "dark": {"fill": "#2A1414", "text": "#FFB4AB", "border": "#FF8A80"},
            "light_hc": {"fill": "#FFFFFF", "text": "#7A0E0E", "border": "#000000"},
            "dark_hc": {"fill": "#000000", "text": "#FFB4AB", "border": "#FFFFFF"}}
# "✎ Changed in Roundup": a booking a published Roundup plan changed (planning.changes_on). Navy, as today and the
# page you're on are (ui's palettes' "heading"), on a navy tint: news, not a problem, so never red or orange. A draft
# keeps its own dotted look and "✎ Draft". Always the icon and the words too.
CHANGED = {"light": {"fill": "#E6ECF0", "text": "#003C69", "border": "#003C69"},
           "dark": {"fill": "#17233A", "text": "#9CC3E6", "border": "#9CC3E6"},
           "light_hc": {"fill": "#FFFFFF", "text": "#002A4A", "border": "#002A4A"},
           "dark_hc": {"fill": "#000000", "text": "#CDE3F7", "border": "#CDE3F7"}}


def theme_name(dark: bool, high_contrast: bool = False) -> str:
    return ("dark" if dark else "light") + ("_hc" if high_contrast else "")


def status_colors(key: str, dark: bool = False, high_contrast: bool = False, card: str = "",
                  ink: str = "") -> dict[str, str]:
    """A status's colors in this theme. Quiet statuses take the page's own card and ink colors."""
    c = dict(STATUS_COLORS[theme_name(dark, high_contrast)].get(key, STATUS_COLORS["light"][UNKNOWN]))
    c["fill"] = c["fill"] or card or ("#151A24" if dark else "#FFFFFF")
    c["text"] = c["text"] or ink or ("#F2F4F7" if dark else "#1B1B1B")
    return c


def conflict_colors(dark: bool = False, high_contrast: bool = False) -> dict[str, str]:
    return CONFLICT[theme_name(dark, high_contrast)]


def changed_colors(dark: bool = False, high_contrast: bool = False) -> dict[str, str]:
    """The "✎ Changed in Roundup" mark's colors in this theme (CHANGED)."""
    return CHANGED[theme_name(dark, high_contrast)]


def css_vars(dark: bool, high_contrast: bool, card: str, ink: str) -> str:
    """--st-<key>-fill/-text/-border/-mark, --st-conflict-* and --st-changed-* for the page's CSS."""
    out = []
    for key in KEYS:
        c = status_colors(key, dark, high_contrast, card, ink)
        out += [f"--st-{key}-{part}:{c[part]};" for part in ("fill", "text", "border", "mark")]
    cc = conflict_colors(dark, high_contrast)
    out += [f"--st-conflict-{part}:{cc[part]};" for part in ("fill", "text", "border")]
    ch = changed_colors(dark, high_contrast)
    out += [f"--st-changed-{part}:{ch[part]};" for part in ("fill", "text", "border")]
    return "".join(out)
