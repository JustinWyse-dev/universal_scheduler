"""No emoji anywhere in the app: icons come from the Material Symbols font Streamlit already loads."""
import re
from pathlib import Path

from roundup import icons

ROOT = Path(__file__).resolve().parents[1]

# Emoji blocks, plus the dingbats that phones draw as colored emoji (✅ ➕ ⏰ ⛔ and friends). The plain
# typographic marks the app uses on purpose (⚠ ✔ ✖ ✎ ◐ ○ ■ ★ ◆ ⓘ →) draw as text everywhere.
EMOJI = re.compile("[\U0001F000-\U0001FAFF✅➕-➗⏰-⏳⛔❌❎❓-❕"
                   "❗⭐⭕⌚⌛◽◾☔☕♿⚓⚡⚪⚫"
                   "⚽⚾⛄⛅⛎⛪⛲-⛵⛺⛽✨⬛⬜️‍]")

# Every Material Symbols name Roundup uses, checked against the font in a browser (a name the font
# doesn't have would show as a word). Add a new one here only after checking it the same way.
CHECKED = {"co_present", "volunteer_activism", "groups", "badge", "pets", "warning", "info", "check_circle",
           "block", "schedule", "event", "meeting_room", "airport_shuttle", "hotel", "campaign", "add_circle",
           "trending_up", "hourglass_top", "event_available", "event_busy", "person", "person_search",
           "schedule_send", "task_alt", "diversity_3",
           # Already on screen through Streamlit's own icons: the Calendar page's menu icon (calendar_month),
           # Conflicts' "Fix it" button (build), the Calendar page's search box (search) and every page's Help
           # button (help, Home's staffing unknown tile too: checked Dec 21, 2026).
           "build", "calendar_month", "search", "help",
           # The top bar's weather (checked Dec 21, 2026: each draws one square glyph, as a real name does).
           "sunny", "clear_night", "partly_cloudy_day", "partly_cloudy_night", "cloud", "rainy", "weather_snowy",
           "thunderstorm", "foggy", "air", "thermostat"}


def test_no_emoji_in_the_app():
    files = [ROOT / "app.py", *(ROOT / "roundup").rglob("*.py"), *(ROOT / "roundup").rglob("*.toml")]
    hits = []
    for f in files:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if EMOJI.search(line):
                hits.append(f"{f.relative_to(ROOT)}:{n}")
    assert hits == []


def test_icons_use_only_names_the_font_has():
    assert set(icons.ICONS.values()) <= CHECKED


def test_an_icon_is_hidden_from_screen_readers():
    out = icons.icon("warning")
    assert 'aria-hidden="true"' in out and "warning" in out
    assert icons.md("teach") == ":material/co_present:"
