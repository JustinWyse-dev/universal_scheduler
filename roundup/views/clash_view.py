"""A conflict's clash on a time strip (HTML), for the open conflict on Conflicts and in Home's pop-up.

`strip(clash, *, phone=False)` returns the HTML: a time axis across the top (its hours from assistant.fit_hours,
thinning out as the box narrows, as the scheduling assistant's do: views/day_panel), then each lane of the clash
(a person, a room or vehicle, a program in a block, a horse, a day of a week) with its label at the left and a row
per booking: the booking's words and time at the left, its bar on the strip. A bar that clashes has a dashed
outline in the conflict colors (theme.CONFLICT: never orange, never a red fill), and a limit (a block's most
programs, a week's hours) is a thin navy line with its words under the strip. Every booking is a button that opens
Details (ui.open_attr, read by ui.board_clicks). An alt line names the clash for a screen reader. `phone=True`
gives clash.short_list as an HTML list instead. `css(clash)` is the style the strip needs, `draw` both at once.
Vehicles & rooms (Wave 20) draws its fixes with the same strip.
"""
from __future__ import annotations

import html
from datetime import date, datetime

import pandas as pd
import streamlit as st

from .. import assistant, clash as clash_mod, ui
from . import day_panel

# No "<" anywhere in it: Streamlit's sanitizer drops a style block that has one (ui._theme_marker says why).
CSS = """
.rb-cl-box { margin:.15rem 0 .2rem 0; }
.rb-cl-box .rb-dp-box { margin:0; }
.rb-cl-lane { font-weight:700; color:var(--rb-ink); }
.rb-cl-sub { color:var(--rb-muted); font-size:.82rem; }
button.rb-cl-lab { font:inherit; color:inherit; text-align:left; cursor:pointer; margin:0; width:100%;
  border-top:0; border-right:1px solid var(--rb-border); border-left:0; border-radius:0; background:var(--rb-card); }
button.rb-cl-lab:hover .rb-cl-w { text-decoration:underline; }
button.rb-cl-lab:focus-visible, button.rb-cl-bar:focus-visible, button.rb-cl-open:focus-visible {
  outline:2px solid var(--rb-heading); outline-offset:-2px; }
.rb-cl-w { color:var(--rb-ink); }
.rb-cl-bar { display:flex; align-items:center; justify-content:center; align-self:stretch; min-height:1.35rem;
  margin:.3rem 0; padding:0; border:1px solid var(--rb-muted); border-radius:4px; background:var(--rb-surface);
  color:var(--rb-ink); font:inherit; font-size:.75rem; line-height:1; cursor:pointer; z-index:3; min-width:0;
  overflow:hidden; container-type:inline-size; }
.rb-cl-bar.rb-cl-clash { background:var(--st-conflict-fill); color:var(--st-conflict-text);
  border:2px dashed var(--st-conflict-border); }
.rb-cl-bar[data-mark]::after { content:attr(data-mark); }
@container (max-width: 1.3rem) { .rb-cl-bar[data-mark]::after { content:none; } }
.rb-cl-limit { display:flex; align-items:center; flex-wrap:wrap; gap:.25rem .45rem; color:var(--rb-heading);
  font-size:.85rem; font-weight:600; margin:.15rem 0 .35rem 0; }
.rb-cl-limit::before { content:""; display:inline-block; width:1.4rem; border-top:2px solid var(--rb-heading); }
.rb-cl-window { border-left:2px solid var(--rb-heading); border-right:2px solid var(--rb-heading); pointer-events:none;
  z-index:4; }
.rb-cl-list { margin:.15rem 0 .35rem 0; padding-left:1.1rem; color:var(--rb-ink); }
.rb-cl-list li { margin:.15rem 0; }
.rb-cl-list li.rb-cl-limit-li { color:var(--rb-heading); font-weight:600; list-style:none; margin-left:-1.1rem; }
button.rb-cl-open { font:inherit; color:var(--rb-link, var(--rb-heading)); background:none; border:0; padding:0;
  margin:0; cursor:pointer; text-align:left; text-decoration:underline; }
"""
MARK = "⚠︎"


def _e(text) -> str:
    return html.escape(ui.keep_together(str(text)))


def _hours(clash: clash_mod.Clash) -> tuple[int, int]:
    """The strip's first and last hour: assistant.fit_hours on the bars (a week's by their time of day)."""
    bars = [b for b in clash.bars if not b.all_day]
    if not bars:
        return assistant.WORK_HOURS
    ref = bars[0].start.date()
    recs = []
    for b in bars:
        start = datetime.combine(ref, b.start.time()) if clash.weekly else b.start
        end = start + (b.end - b.start)
        recs.append({"start": start, "end": end, "all_day": False})
    last = max(r["end"] for r in recs).date()
    lo, hi = assistant.fit_hours(recs, ref, last)
    if clash.window[0] is not None and not clash.weekly:
        lo = min(lo, clash.window[0].hour)
        hi = max(hi, clash.window[1].hour + (1 if clash.window[1].minute else 0))
    return lo, min(max(hi, lo + 1), 24)


def _day_of(b: clash_mod.Bar) -> date:
    return b.start.date()


def _words(b: clash_mod.Bar) -> str:
    return f"{b.words}, {clash_mod.bar_time(b)}" + (" (clashes)" if b.clashing else "")


def _label_cell(row: int, lane_html: str, b: clash_mod.Bar | None) -> str:
    if b is None:
        return f'<div class="rb-dp-lab"{day_panel._at(row, "1")}>{lane_html}</div>'
    body = (lane_html + f'<span class="rb-cl-w">{_e(b.words)}</span>'
            f'<span class="rb-cl-sub">{_e(clash_mod.bar_time(b))}</span>')
    opener = ui.open_attr([b.event_id], b.words) if b.event_id else ""
    return (f'<button type="button" class="rb-dp-lab rb-cl-lab"{day_panel._at(row, "1")}{opener} '
            f'aria-label="{html.escape(_words(b), quote=True)}">{body}</button>')


def _bar_cell(row: int, b: clash_mod.Bar, lo: int, n: int, day: date) -> str:
    start, end = b.start, b.end
    if b.all_day:
        start = datetime.combine(day, datetime.min.time())
        end = pd.Timestamp(start) + pd.Timedelta(days=1)
    at = day_panel.place(start, end, day, lo, n)
    if at is None:
        return ""
    cls = "rb-cl-bar rb-cl-clash" if b.clashing else "rb-cl-bar"
    mark = f' data-mark="{MARK}"' if b.clashing else ""
    opener = ui.open_attr([b.event_id], b.words) if b.event_id else ""
    return (f'<button type="button" class="{cls}"{day_panel._at(row, at)}{mark}{opener} '
            f'title="{html.escape(_words(b), quote=True)}" aria-label="{html.escape(_words(b), quote=True)}">'
            "</button>")


def _track(row: int) -> str:
    return f'<div class="rb-dp-track"{day_panel._at(row, "2 / -1")}></div>'


def strip(clash: clash_mod.Clash, *, phone: bool = False) -> str:
    """The clash as HTML (see the module's words). Draw it with css(clash) beside it, or with draw()."""
    alt = clash_mod.alt_words(clash, "The clash")
    if phone:
        return _short(clash, alt)
    if not clash.bars and not clash.weekly:
        return ""
    lo, hi = _hours(clash)
    n = (hi - lo) * 4
    body: list[str] = []
    row = 2
    fallback_day = clash.bars[0].start.date() if clash.bars else None
    for lane in clash.lanes:
        bars = [b for b in clash.bars if b.lane == lane.key]
        lane_html = f'<span class="rb-cl-lane">{_e(lane.label)}</span>'
        lane_day = date.fromisoformat(lane.key) if lane.kind == "day" else None
        if not bars:
            empty = "Day off" if lane.kind == "day" else "Nothing booked"
            body.append(_label_cell(row, lane_html + f'<span class="rb-cl-sub">{empty}</span>', None) + _track(row))
            row += 1
            continue
        if len(bars) > 1:
            body.append(_label_cell(row, lane_html, None) + _track(row))
            row += 1
            lane_html = ""
        for b in bars:
            day = lane_day or _day_of(b) or fallback_day
            body.append(_label_cell(row, lane_html, b) + _track(row) + _bar_cell(row, b, lo, n, day))
            lane_html = ""
            row += 1
    rows = row - 1
    if clash.window[0] is not None and not clash.weekly and clash.limit and fallback_day is not None:
        at = day_panel.place(clash.window[0], clash.window[1], clash.window[0].date(), lo, n)
        if at is not None:
            body.append(f'<div class="rb-cl-window"{day_panel._at(2, at, rows - 1)} aria-hidden="true"></div>')
    grid = day_panel._grid(n, rows, alt, day_panel._ruler(lo, hi, rows) + "".join(body))
    limit = f'<div class="rb-cl-limit">{_e(clash.limit)}</div>' if clash.limit else ""
    return f'<div class="rb-cl-box"><span class="rb-sr">{_e(alt)}</span>{grid}{limit}</div>'


def _short(clash: clash_mod.Clash, alt: str) -> str:
    """A phone's list: a lane a line, each booking a button that opens it."""
    items = []
    for lane in clash.lanes:
        bars = [b for b in clash.bars if b.lane == lane.key]
        if not bars:
            continue
        parts = []
        for b in bars:
            opener = ui.open_attr([b.event_id], b.words) if b.event_id else ""
            words = f"{_e(b.words)} {_e(clash_mod.bar_time(b))}"
            mark = f"{MARK}{ui.NBSP}" if b.clashing else ""
            parts.append(f'<button type="button" class="rb-cl-open"{opener}>{mark}{words}</button>' if opener
                         else f"{mark}{words}")
        items.append(f"<li><span class='rb-cl-lane'>{_e(lane.label)}:</span> " + " and ".join(parts) + "</li>")
    if clash.limit:
        items.append(f"<li class='rb-cl-limit-li'>{_e(clash.limit)}</li>")
    if not items:
        return ""
    return f'<ul class="rb-cl-list" aria-label="{html.escape(alt, quote=True)}">{"".join(items)}</ul>'


def css(clash: clash_mod.Clash) -> str:
    """The style block the strip needs: the scheduling assistant's grid (views/day_panel) with this strip's hours."""
    lo, hi = _hours(clash)
    return f"<style>{day_panel.CSS}{CSS}{day_panel._cols_css((hi - lo) * 4)}</style>"


def draw(clash: clash_mod.Clash, *, phone: bool = False) -> None:
    """The strip on the page, with its style."""
    found = strip(clash, phone=phone)
    if not found:
        return
    st.html(css(clash) if not phone else f"<style>{CSS}</style>")
    st.markdown(found, unsafe_allow_html=True)
