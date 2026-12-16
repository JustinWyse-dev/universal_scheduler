# Mobile audit, Dec 16, 2026

Checked at 375×812 (a phone) in sample mode, as a Program manager, in the in-app browser's phone
emulation (touch screen, Android user agent). The TV board is exempt: it is built for 1920×1080 and
already turns into one list below 800px.

Order of fixes, as asked: Calendar, Home, Ski Today, Conflicts, then the rest.

## What we found and what changed

| # | Page | Finding | Severity | Status |
|---|------|---------|----------|--------|
| 1 | Calendar | Below 768px it opens as Agenda (one line per event: calendar, status, program, instructor, initials, place). | — | Already right |
| 2 | Calendar | Tapping an event opens Details as a full-width sheet: status, rule, how to fix, who, where. | — | Already right |
| 3 | Calendar | The time grid's fill-the-window height is desktop-only (≥768px); on a phone the calendar grows with its content, so the page scrolls normally. | — | Done in this round |
| 4 | Calendar | Conflict rows in Agenda use a dashed outline that runs the full width; it is heavy next to the colored rows. | Low | Backlog |
| 5 | Home | The five number tiles take two columns and three rows; the day itself starts below the fold. Tiles are now buttons (44px+ targets) that open their lists. | Medium | Tiles done; layout in backlog |
| 6 | Home | "Show the day as", "Only what needs attention" and "Whole center" stack as three rows of controls before the day. They could sit in one "Filters" popover on a phone. | Medium | Backlog |
| 7 | Ski Today | The AM/PM board was a wide table squeezed into a scroll box: names took half the width and lessons wrapped one word per line. Below 640px every board on Program schedules now becomes stacked cards, one per instructor, each half day under its own label, empty halves left out. | High | Fixed |
| 8 | Ski Today | Seven day buttons wrap onto three rows. A select box (or scrolling chips) would take one row. | Low | Backlog |
| 9 | Ski tabs | Eight tabs scroll sideways; the arrow shows there are more. Acceptable; a "More" menu would be cleaner. | Low | Backlog |
| 10 | Sidebar | If the sidebar was open on a wider screen, it stays open after the window narrows and covers the page until closed. A fresh load on a phone starts closed. | Low | Noted (Streamlit behavior) |
| 11 | All | Tap targets: buttons, toggles and rows are at least 44px on touch screens (`TARGETS_CSS` under `@media (pointer: coarse)`). | — | Already right |
| 12 | Conflicts | Each conflict is an expander with the rule, who and how to fix; it reads top to bottom on a phone without sideways scrolling. | — | Already right |

## How to check again

```powershell
$env:DATA_MODE = "sample"; .\.venv\Scripts\streamlit.exe run app.py --server.headless true
```

Open the app in a browser, switch to a phone-sized window (375×812), and go through Calendar, Home,
Program schedules → Ski & Snowboard → Today, and Conflicts. Then turn on extra-large text and high
contrast under Accessibility & display and look again.
