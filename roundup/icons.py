"""Roundup's icons: small symbols that sit beside words, never instead of them.

No emoji anywhere in the app: they look different on every device and read as casual. These come from
Material Symbols (Rounded), the icon font Streamlit already loads for its own buttons and menus, so the
page's icons and Streamlit's match. They take the text's color and size, so they follow the text size,
dark mode and high contrast settings. Each one is hidden from screen readers: the words beside it say
the same thing. Where only plain text can go (a table cell, a calendar box, a tooltip), use the words.

Every name below is checked against the font in the browser (tests/test_icons.py keeps the list fixed).
"""
from __future__ import annotations

import html

# What Roundup means -> the Material Symbols name that draws it.
ICONS = {
    "teach": "co_present",          # who teaches or leads
    "volunteer": "volunteer_activism",
    "group": "groups",              # who takes part (never named)
    "staff": "badge",
    "horse": "pets",                # the font has no horse
    "warning": "warning",
    "info": "info",
    "ok": "check_circle",
    "block": "block",
    "time": "schedule",
    "date": "event",
    "room": "meeting_room",
    "vehicle": "airport_shuttle",
    "lodge": "hotel",
    "promote": "campaign",
    "add": "add_circle",
    "trend": "trending_up",
    "waiting": "hourglass_top",
    "available": "event_available",
    "unavailable": "event_busy",
    "person": "person",
    "needs": "person_search",
    "unknown": "help",              # staffing unknown (readiness's ?)
    "requests": "schedule_send",
    "approve": "task_alt",
    "people": "diversity_3",
    "equipment": "build",           # shared equipment (a bike fleet)
    "day": "calendar_month",        # a day on the calendar
    "search": "search",
    # The weather in the top bar (brand.WEATHER_WORDS): day and night where the font has both.
    "wx-clear": "sunny",
    "wx-clear-night": "clear_night",
    "wx-partly": "partly_cloudy_day",
    "wx-partly-night": "partly_cloudy_night",
    "wx-cloud": "cloud",
    "wx-rain": "rainy",
    "wx-snow": "weather_snowy",
    "wx-storm": "thunderstorm",
    "wx-fog": "foggy",
    "wx-wind": "air",
    "wx-temp": "thermostat",        # forecast words with no icon of their own
}


def icon(name: str, cls: str = "") -> str:
    """An inline icon (HTML), hidden from screen readers. `name` is a key of ICONS."""
    glyph = ICONS.get(name, name)
    return f'<span class="rb-ms {cls}" aria-hidden="true">{html.escape(glyph)}</span>'


def md(name: str) -> str:
    """The same icon in Streamlit's own markdown syntax (st.markdown, labels, captions)."""
    return f":material/{ICONS.get(name, name)}:"
