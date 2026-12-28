"""Accessibility and display settings, chosen on Home and kept in this browser.

Text size, high contrast, an easier-to-read font, bigger buttons, less motion,
lists instead of charts, and a phone or computer layout. The browser's own zoom
and the device's settings (dark mode, reduced motion, more contrast, Windows
contrast themes) are followed as well; these are for people who'd rather not dig
for them.

The choice is kept in a cookie (`rb_access`) that the app reads when it opens and
rewrites when a setting changes. It stays in this browser and holds nothing but
the settings. This module is plain Python and CSS so tests can check it without a
browser; roundup/ui.py does the Streamlit part.
"""
from __future__ import annotations

from dataclasses import dataclass, fields

COOKIE = "rb_access"
COOKIE_DAYS = 400  # browsers keep a cookie at most about this long

# key -> (label, percent of the browser's text size)
TEXT_SIZES = {"default": ("Default", 100), "large": ("Large", 125), "xlarge": ("Extra large", 150)}
SHOW_AS = {"auto": "Automatic", "charts": "Charts", "lists": "Lists"}
LAYOUTS = {"auto": "Automatic", "phone": "Phone", "computer": "Computer"}
# Calendar's Day, Work week and Week grids: roomy gives every day and hour room enough that events at the
# same time sit side by side and stay readable (the grid scrolls when it must); compact fits the screen.
CALENDAR_SPACING = {"roomy": "Roomy", "compact": "Compact"}

# Atkinson Hyperlegible was drawn for low-vision readers (Braille Institute); letters that
# are easy to mix up (I l 1, O 0, b d p q) look different.
READABLE_FONT = "'Atkinson Hyperlegible', Verdana, Tahoma, sans-serif"
READABLE_FONT_URL = ("https://fonts.googleapis.com/css2?family=Atkinson+Hyperlegible:ital,wght@0,400;0,700;1,400"
                     "&display=swap")

PHONE_MAX_PX = 640  # Streamlit stacks columns below this width
TARGET_PX = 44      # the size WCAG 2.5.5 asks for (Apple and Android guidance agree)


@dataclass(frozen=True)
class Settings:
    text: str = "default"   # TEXT_SIZES
    contrast: bool = False  # high contrast
    readable: bool = False  # easier-to-read font and spacing
    targets: bool = False   # bigger buttons and links
    motion: bool = False    # reduce motion
    show: str = "auto"      # SHOW_AS: lists on phones and at extra-large text, charts otherwise
    layout: str = "auto"    # LAYOUTS
    calendar: str = "roomy"  # CALENDAR_SPACING

    @property
    def scale(self) -> float:
        """Text size as a factor (1.0, 1.25, 1.5), for charts and the calendar's own frame."""
        return TEXT_SIZES[self.text][1] / 100

    @property
    def is_default(self) -> bool:
        return self == Settings()


NAMES = tuple(f.name for f in fields(Settings))
_CHOICES = {"text": TEXT_SIZES, "show": SHOW_AS, "layout": LAYOUTS, "calendar": CALENDAR_SPACING}
_SHORT = {"text": "t", "contrast": "c", "readable": "r", "targets": "b", "motion": "m", "show": "s", "layout": "l",
          "calendar": "k"}
_LONG = {v: k for k, v in _SHORT.items()}


def dump(s: Settings) -> str:
    """Cookie-safe text, e.g. 't-large.c-1.r-0.b-1.m-0.s-auto.l-auto.k-roomy' (letters, digits, dots, dashes)."""
    parts = []
    for name in NAMES:
        value = getattr(s, name)
        parts.append(f"{_SHORT[name]}-{int(value) if isinstance(value, bool) else value}")
    return ".".join(parts)


def parse(raw: str | None) -> Settings:
    """Settings from the cookie. Anything missing or unreadable keeps its default."""
    found: dict = {}
    for part in str(raw or "").split("."):
        short, _, value = part.partition("-")
        name = _LONG.get(short)
        if name in _CHOICES:
            if value in _CHOICES[name]:
                found[name] = value
        elif name and value in ("0", "1"):
            found[name] = value == "1"
    return Settings(**found)


def cookie_js(s: Settings) -> str:
    """The JavaScript statement that saves the settings in this browser."""
    return f"document.cookie = '{COOKIE}={dump(s)}; max-age={COOKIE_DAYS * 86400}; path=/; SameSite=Lax';"


def cookie_script(s: Settings) -> str:
    return f"<script>{cookie_js(s)}</script>"


# ---------------------------------------------------------------------------
# Phone or computer
# ---------------------------------------------------------------------------
def is_phone_browser(user_agent: str) -> bool:
    """A first guess from the browser's own description. Tablets count as computers: they have room
    for the timeline. Narrow windows on a computer are handled by CSS (RESPONSIVE_CSS)."""
    ua = (user_agent or "").lower()
    if "ipad" in ua or "tablet" in ua or ("android" in ua and "mobile" not in ua):
        return False
    return any(word in ua for word in ("iphone", "ipod", "android", "mobile", "mobi", "windows phone"))


def phone_layout(s: Settings, user_agent: str) -> bool:
    if s.layout != "auto":
        return s.layout == "phone"
    return is_phone_browser(user_agent)


def lists_instead_of_charts(s: Settings, user_agent: str) -> bool:
    """Timelines and charts become plain lists: on phones and at extra-large text by default (labels
    no longer fit in the bars), or whenever chosen. Lists also read well with a screen reader."""
    if s.show != "auto":
        return s.show == "lists"
    return phone_layout(s, user_agent) or s.text == "xlarge"


# ---------------------------------------------------------------------------
# CSS for each setting (added after the base styles, so these win)
# ---------------------------------------------------------------------------
SR_ONLY = ("position:absolute !important; width:1px !important; height:1px !important; padding:0 !important; "
           "margin:-1px !important; overflow:hidden !important; clip:rect(0,0,0,0) !important; "
           "white-space:nowrap !important; border:0 !important;")

_ICON = '[data-testid="stIconMaterial"]'

# Every row with a page's title and Help beside it: help.title's (rb_title_<page>) and the toolbars' (help.title_row).
PAGE_TITLE_ROW = '[class*="st-key-rb_title_"]'
TITLE_ROWS = (f':is({PAGE_TITLE_ROW}, .st-key-cal_title, .st-key-home_title, .st-key-prog_title, '
              '.st-key-prog_term_title, .st-key-needs_title)')

_READABLE_CSS = f"""
html, body, p, li, dd, dt, label, input, textarea, select, td, th, caption, h1, h2, h3, h4, h5, h6,
.stMarkdown, .rb-app, .rb-wordmark, .rb-heading, .rb-calhead, .rb-dayhead, .rb-agenda-day,
[data-testid="stMetricValue"], [data-testid="stMetricLabel"], [data-testid="stCaptionContainer"],
[data-testid="stWidgetLabel"], button p, [role="tab"] p, .stButton button, .stDownloadButton button,
.stLinkButton a, .stFormSubmitButton button, .st-key-cal_title p, .st-key-home_title p, .st-key-prog_title p,
[data-testid="stSidebarNavLink"] span:not({_ICON}) {{ font-family: {READABLE_FONT} !important; }}
p, li, dd, td, th, label, .stMarkdown, [data-testid="stCaptionContainer"] {{ line-height: 1.65 !important;
  letter-spacing: .03em !important; word-spacing: .12em !important; }}
p, .stMarkdown p {{ margin-bottom: .6em; }}
h1, h2, h3, h4, h5, h6 {{ letter-spacing: .01em !important; line-height: 1.3 !important; }}
*, *::before, *::after {{ text-transform: none !important; }}
[data-testid="stTopNavSection"] p {{ font-family: {READABLE_FONT} !important; text-transform: none !important;
  letter-spacing: .02em !important; }}
em, i, .rb-cell.rb-off {{ font-style: normal !important; }}
.rb-allday, .rb-chip, .rb-cal, .rb-status {{ white-space: normal !important; }}
/* A text block's last paragraph keeps the 1rem Streamlit pulls back up under it, so the shorter paragraph
   spacing above never draws the last line into the box or block below. */
.stMarkdown [data-testid="stMarkdownContainer"] > p:last-child:not([class]) {{ margin-bottom: 1rem; }}
"""

# Bigger buttons and links: on for touch screens anyway (see RESPONSIVE_CSS). A pop-over's button too, so it is
# as tall as the button beside it (Confirm, then Can't make it).
TARGETS_CSS = f"""
.stButton button, .stDownloadButton button, .stFormSubmitButton button, .stLinkButton a,
[data-testid="stPopoverButton"], [data-testid="stPageLink"] a, [data-testid="stSidebarNavLink"],
[data-testid="stExpander"] summary,
[role="tab"], [data-testid^="stBaseButton-pills"], [data-testid^="stBaseButton-segmented_control"],
[data-baseweb="select"] > div, [data-testid="stSelectbox"] [role="group"], [data-baseweb="input"],
[class*="st-key-evb-"] button, button.rb-cell, button.rb-who,
[class*="st-key-calon_"] label, [class*="st-key-calgrp_"] label, .st-key-calall label,
[class*="st-key-prognav_"] button {{ min-height: {TARGET_PX}px !important; }}
.stButton button, .stDownloadButton button, .stFormSubmitButton button {{ min-width: {TARGET_PX}px !important; }}
[data-testid="stCheckbox"] label, [data-testid="stRadio"] label {{ min-height: {TARGET_PX}px; align-items: center; }}
.st-key-rb_week_toggles [data-testid="stElementContainer"] [data-testid="stSkeleton"] {{
  height: max(1.5rem, {TARGET_PX}px) !important; }}
.st-key-rb_strip_links [data-testid="stElementContainer"] [data-testid="stSkeleton"] {{
  height: calc(max({TARGET_PX}px, 1.72rem) - .5rem) !important; }}
[class*="st-key-evb-"], .st-key-home_links [data-testid="stPageLink"] {{ margin-bottom: 0 !important; }}
"""

_NO_MOTION_CSS = """
*, *::before, *::after { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
html.rb-ready [data-testid="stSidebar"], html.rb-ready [data-testid="stSidebarUserContent"],
html.rb-ready [data-testid="stSidebar"] ~ div { transition: none !important; }
"""

# Colors come from the high-contrast palettes (ui.LIGHT_HC / ui.DARK_HC); this adds the rest.
HIGH_CONTRAST_CSS = """
.stApp { color: var(--rb-ink) !important; }  /* not the background: ui._theme_marker reads it to tell dark mode */
.stMarkdown p, .stMarkdown li, [data-testid="stWidgetLabel"] p, [data-testid="stMetricLabel"] p,
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, .rb-muted, .rb-sub, .rb-fix,
.rb-kv dt, .rb-board thead th, .rb-calgroup, .rb-allday-label { color: var(--rb-ink) !important;
  opacity: 1 !important; }
a { text-decoration: underline !important; text-underline-offset: .15em; }
.stButton button, .stDownloadButton button, .stFormSubmitButton button, .stLinkButton a,
[data-testid="stExpander"] details, [data-baseweb="select"] > div, [data-testid="stSelectbox"] [role="group"],
[data-baseweb="input"],
[data-baseweb="textarea"] { border: 2px solid var(--rb-ink) !important; }
[data-testid="stSidebar"] { border-right: 2px solid var(--rb-ink); }
.rb-cell small, .rb-cell.rb-cancelled, [class*="st-key-evb-"] button p { opacity: 1 !important; }
.rb-cell, .rb-allday, .rb-cal { border: 2px solid var(--bar) !important; border-left-width: 6px !important; }
/* ...and a cell that needs someone or something, or a horse booked on a day it's out, keeps its orange edge (one
   with no instructor keeps its red edge: orange means "needs people" only); a double-booked one, or the ski sheet
   and Salesforce apart, a conflict's edge. */
.rb-cell.rb-needs:not(.rb-st-no_instructor), .rb-cell.rb-unstaffed:not(.rb-st-no_instructor) {
  border-left-color: var(--rb-accent) !important; }
.rb-cell.rb-clash, .rb-cell.rb-sync.rb-sync-alert { border-left-color: var(--st-conflict-border) !important; }
/* A cell's thicker edges come out of its padding, so a board is as wide as with the usual colors: a week that
   fits its frame still fits, instead of its last day being cut at the frame's edge. */
.rb-cell { padding-left: calc(.45rem - 2px) !important; padding-right: calc(.45rem - 2px) !important; }
[class*="st-key-evb-"] button { border-width: 2px !important; border-left-width: 6px !important; }
[class*="st-key-prognav_"] button { border-left: 6px solid var(--bar) !important; }
[class*="st-key-calon_"] label:has(input:checked) { border: 2px solid var(--bar); }
.rb-board td, .rb-board th { border-bottom-color: var(--rb-border) !important; }
a:focus-visible, button:focus-visible, [role="button"]:focus-visible, input:focus-visible,
[tabindex]:focus-visible { outline-width: 4px !important; }
/* (Home's tiles keep their tone's edge over the plain dark one above: ui.tile_tones_css.) */
"""

RESPONSIVE_CSS = f"""
.rb-sr {{ {SR_ONLY} }}
@media (max-width: {PHONE_MAX_PX}px) {{
  .block-container {{ padding-left: 1rem !important; padding-right: 1rem !important;
    padding-top: calc(var(--rb-bar) + .75rem) !important; padding-bottom: 3rem !important; }}
  :root {{ --rb-bar: 60px; --rb-logo: 40px; }}
  .rb-header {{ gap: .35rem .8rem; padding-bottom: .45rem; margin-bottom: .5rem; }}
  .rb-app {{ font-size: 1.05rem; }}
  .rb-sub {{ display: none; }}
  .rb-asof {{ margin-left: 0; text-align: left; flex-basis: 100%; font-size: .82rem; }}
  h1 {{ font-size: 1.6rem !important; }}
  .rb-kv {{ grid-template-columns: 1fr; gap: 0; }}
  .rb-kv dd {{ margin-bottom: .55rem; }}
  .st-key-cal_title h1, .st-key-home_title h1, .st-key-prog_title h1, .st-key-needs_title h1,
  .st-key-prog_term_title h1 {{ font-size: 1.15rem !important; white-space: normal !important; }}
  /* The day or week title takes its own line above the arrows, and wraps there (the page's styles keep a
     title on one line on a computer). */
  [data-testid="stLayoutWrapper"]:has(> .st-key-home_title), [data-testid="stLayoutWrapper"]:has(> .st-key-cal_title),
  [data-testid="stLayoutWrapper"]:has(> .st-key-prog_title),
  [data-testid="stLayoutWrapper"]:has(> .st-key-needs_title) {{ flex: 1 1 100% !important; order: -1;
    min-width: 0 !important; }}
  /* Help beside a title shows only its icon (a screen reader still hears "Help"), so even at extra-large text
     the title keeps room for its longest word beside it and no word breaks in two. */
  {TITLE_ROWS} [data-testid="stPopoverButton"] [data-testid="stMarkdownContainer"] {{ {SR_ONLY} }}
  {TITLE_ROWS} [data-testid="stPopoverButton"] div[aria-hidden="true"] {{ display: none !important; }}
  {TITLE_ROWS} > [data-testid="stElementContainer"]:has(h1) {{ max-width: calc(100% - 3.5rem) !important; }}
  /* Calendar: Today, back, forward and the view menu share one line under the title. */
  .st-key-cal_toolbar {{ flex-wrap: wrap !important; row-gap: .4rem !important; }}
  .st-key-cal_toolbar .st-key-cal_view_menu,
  .st-key-cal_toolbar [data-testid="stLayoutWrapper"]:has(> .st-key-cal_view_menu) {{ flex: 1 1 6rem !important;
    min-width: 6rem !important; max-width: 14rem !important; width: auto !important; }}
  /* A table's tools (search, download, full screen) open in a row of their own above it, never over the
     names of the tabs it sits under. */
  [role="tabpanel"] [data-testid="stElementToolbar"] {{ position: static !important; display: flex !important;
    justify-content: flex-end; }}
  .rb-board {{ font-size: .86rem; }}
  .rb-board-wrap {{ max-height: 75vh; }}
  .rb-allday {{ max-width: 100%; white-space: normal; }}
  .rb-footer {{ margin-top: 1.5rem; }}
  /* Rows of numbers (st.metric in columns) sit two to a line instead of one tall stack. */
  [data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) {{ flex-direction: row !important;
    flex-wrap: wrap !important; gap: .25rem 1rem !important; }}
  [data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) > [data-testid="stColumn"] {{
    flex: 1 1 calc(50% - 1rem) !important; min-width: calc(50% - 1rem) !important; width: auto !important; }}
  [data-testid="stMetricValue"] {{ font-size: 1.75rem !important; }}
  [data-testid="stMetricLabel"], [data-testid="stMetricLabel"] * {{ white-space: normal !important;
    overflow: visible !important; text-overflow: clip !important; }}
  /* A narrow computer window: the side list of programs sits above the schedule as a row of chips. */
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]), [data-testid="stColumn"]:has([class*="st-key-calon_"]) {{
    flex: 1 1 100% !important; width: 100% !important; }}
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stVerticalBlock"] {{
    flex-direction: row !important; flex-wrap: wrap !important; gap: .35rem !important; }}
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) .rb-calgroup,
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) .rb-pagehint {{ display: none; }}
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stElementContainer"] {{
    width: auto !important; margin-bottom: 0 !important; }}
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stElementContainer"]:has(.rb-calgroup),
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stElementContainer"]:has(.rb-pagehint) {{
    display: none !important; }}
  [data-testid="stColumn"]:has([class*="st-key-prognav_"]) [data-testid="stElementContainer"]:has(.rb-calhead) {{
    width: 100% !important; }}
}}
@media (pointer: coarse) {{ {TARGETS_CSS} }}
@media (forced-colors: active) {{
  .rb-cal, .rb-chip, .rb-status, .rb-cell, .rb-allday, .rb-attn, .rb-banner, .rb-stat, .rb-ok,
  [class*="st-key-evb-"] button {{ border: 1px solid CanvasText !important; }}
  .rb-dot {{ forced-color-adjust: none; }}
}}
/* Phones: a program board (a wide table) becomes stacked cards, one per row, each cell under its column's
   name; cells with nothing scheduled are left out. */
@media (max-width: {PHONE_MAX_PX}px) {{
  .rb-board-wrap {{ max-height: none !important; overflow: visible !important; border: none !important; }}
  .rb-board, .rb-board tbody, .rb-board tr, .rb-board td, .rb-board tbody th {{ display: block; width: 100%; }}
  .rb-board thead {{ display: none; }}
  .rb-board tbody tr {{ border: 1px solid var(--rb-border); border-radius: 8px; margin: 0 0 .6rem;
    background: var(--rb-card); overflow: hidden; }}
  .rb-board .rb-name {{ position: static !important; white-space: normal !important; box-shadow: none !important; }}
  .rb-board td {{ border-bottom: none !important; padding: .3rem .6rem .45rem !important; }}
  .rb-board td[data-label]::before {{ content: attr(data-label); display: block; font-size: .72rem; font-weight: 700;
    color: var(--rb-muted); letter-spacing: .03em; margin-bottom: .15rem; }}
  .rb-board td:empty, .rb-board td:has(> .rb-muted:only-child) {{ display: none; }}
  /* A row with nothing in any cell (programs._board marks it) says so, instead of a card with only its name. */
  .rb-board tr.rb-blank::after {{ content: "None"; display: block; padding: .3rem .6rem .45rem; color: var(--rb-muted); }}
  .rb-board tr.rb-section {{ border: none; background: transparent; margin: .8rem 0 .3rem; }}
}}
/* Printing (a board on paper, as the ski team prints its sheet): only the page, full width, colors kept. */
@media print {{
  [data-testid="stSidebar"], header[data-testid="stHeader"], [data-testid="stToolbar"], .rb-skip, .rb-footer,
  [data-testid="stTabs"] [role="tablist"], .stButton, [data-testid="stLinkButton"], [data-testid="stPopover"],
  [data-testid="stExpander"], .st-key-rb_strip_box, [data-testid="stSelectbox"] {{ display: none !important; }}
  [data-testid="stMainBlockContainer"] {{ padding: 0 !important; max-width: none !important; }}
  * {{ -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
  .rb-board tr, .rb-cell {{ break-inside: avoid; }}
}}
"""


# Inside the calendar's own frame, which the page's CSS can't reach: on a phone or a touch screen each row of
# the Agenda list is at least 2.5rem tall, a comfortable target for a finger. Added by the Calendar page
# whatever the settings (its media query decides), so frame_css stays empty at the defaults.
FRAME_PHONE_CSS = f"""
@media (max-width: {PHONE_MAX_PX}px), (pointer: coarse) {{
  .fc .fc-list-event td {{ height: calc(2.5rem * var(--rb-text, 1)); vertical-align: middle; }}
}}"""


# The sidebar keeps one width (ui._frame_css' --rb-side), so at extra-large text the View as box cut its longest
# choices ("Group reservations") by 3 px inside its 12 px side padding (cp3a #20): less padding, the same box.
XLARGE_SIDE_CSS = ('[data-testid="stSidebar"] .st-key-view_role input { padding-left: 8px !important;'
                   ' padding-right: 2px !important; }')


def css(s: Settings) -> str:
    """CSS for the chosen settings. Empty when everything is at its default."""
    parts = []
    if s.readable:
        parts.append(f"@import url('{READABLE_FONT_URL}');")  # an @import must come first
    if s.text != "default":
        # Streamlit sizes text in rem, so this scales the whole page, and keeps the browser's own setting.
        parts.append(f"html {{ font-size: {TEXT_SIZES[s.text][1]}% !important; }}")
        if s.text == "xlarge":
            parts.append(XLARGE_SIDE_CSS)
    if s.readable:
        parts.append(_READABLE_CSS)
    if s.targets:
        parts.append(TARGETS_CSS)
    if s.motion:
        parts.append(_NO_MOTION_CSS)
    if s.contrast:
        parts.append(HIGH_CONTRAST_CSS)
    return "\n".join(parts)


def frame_css(s: Settings) -> str:
    """The same text size and font inside the calendar, which draws in its own frame.

    The calendar puts its own class in front of every rule it is given, so a rule for `html` never
    matches. The text size travels as a number instead (--rb-text): the calendar's sizes are written
    as calc(<rem> * var(--rb-text, 1)), and FullCalendar's own em sizes follow the .fc font size."""
    parts = []
    if s.readable:
        parts.append(f"@import url('{READABLE_FONT_URL}');")
    if s.text != "default":
        scale = TEXT_SIZES[s.text][1] / 100
        parts.append(f".fc {{ --rb-text: {scale:g}; font-size: {scale:g}rem; }}")
    if s.readable:
        parts.append(f".fc, .fc * {{ font-family: {READABLE_FONT} !important; letter-spacing: .02em; }}")
        parts.append(".fc * { text-transform: none !important; }")
    if s.contrast:
        parts.append(".fc-event { border-width: 2px !important; border-left-width: 6px !important; }"
                     " .fc-event * { opacity: 1 !important; } .fc a { text-decoration: underline; }")
    if s.motion:
        parts.append(_NO_MOTION_CSS)
    return "\n".join(parts)
