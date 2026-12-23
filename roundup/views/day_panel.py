"""Their day, their week, everyone that day: one panel to check a choice, like Outlook's Scheduling Assistant.

`person_panel(ctx, staff_id, day, proposed=None, key="")` draws one staff member's day on a time grid: the time
being considered first ("This booking", dotted, with what it means for them: free, busy and with what, on time
off), the hours they usually work as a light band, their time off ("Time off", striped, never a reason), each
booking they're on with its calendar's color and its status in an icon and words, and what they said they can't
make. Under it their week in one line (assistant.week_line) and two links, "Their day" and "Their week", to My
schedule (/my?person=<staff id>&day=<date>&span=day|week).

`team_panel(ctx, day, highlight=None, proposed=None, key="")` draws everyone on staff working that day (Home's Who's
working, My programs first) on the same grid, one row each: the person picked (`highlight`) on top, and with a
proposed time an "Everyone" row that says whether all of them are free then. Volunteers are never a row: one line
under the grid counts them.

Both are HTML (never a canvas table): every booking is a button that opens it in Details (ui.open_attr), so a page
that draws a panel calls ui.board_clicks(PAGE) once and ends with ui.show_details(ctx, PAGE). The grid fills its box
at any width, a phone's and a pop-up's too, so nothing hides off its side: the names and titles column takes a share
of it (never narrower than its longest word), and the hours across the top thin out as it narrows (every hour, every
2, 3 ... hours: _cols_css). Its words wrap between words. Colors are the page's own (calendar and status colors,
light, dark and high contrast). Only a role that plans sees a panel (ui.plans_here): a staff member or volunteer gets
nothing, so no one sees a colleague's hours or time off. Nothing here writes.
"""
from __future__ import annotations

import html
import math
import re
from datetime import date

import pandas as pd
import streamlit as st

from .. import assistant, icons, rules, ui

QUARTER = 15  # minutes a grid column stands for
PAGE_LINKS = (("Their day", "day", ":material/event:"), ("Their week", "week", ":material/date_range:"))
VERDICT = {"ok": ("✓", "rb-st-ready"), "busy": ("⚠︎", "rb-st-conflict"), "info": ("ⓘ", "rb-dp-info"),
           "no": ("ⓘ", "rb-dp-info")}
KEY_LINE = "Light band: usual hours. Striped: time off. Dotted: this booking. Each bar opens its booking."

# No "<" anywhere in it: Streamlit's sanitizer drops a style block that has one (ui._theme_marker says why).
CSS = """
.rb-dp-box { overflow-x:auto; border:1px solid var(--rb-border); border-radius:8px; background:var(--rb-card);
  margin:.2rem 0 .4rem 0; container:rb-dp / inline-size;
  --rb-dp-lab:minmax(min-content, clamp(8rem, 22cqi, 13rem)); }
.rb-dp-grid { display:grid; width:100%; position:relative; color:var(--rb-ink); font-size:.88rem; line-height:1.35;
  overflow-x:clip; }
.rb-dp-corner, .rb-dp-lab { position:sticky; left:0; z-index:5; background:var(--rb-card);
  border-right:1px solid var(--rb-border); }
.rb-dp-corner { grid-row:1; grid-column:1; border-bottom:1px solid var(--rb-border); }
.rb-dp-rule { grid-row:1; grid-column:2 / -1; border-bottom:1px solid var(--rb-border); }
.rb-dp-hour { display:none; grid-row:1; font-size:.72rem; color:var(--rb-muted); padding:.3rem .15rem .25rem .25rem;
  white-space:nowrap; border-left:1px solid var(--rb-grid); min-width:0; z-index:1; }
.rb-dp-line { display:none; border-left:1px solid var(--rb-grid); pointer-events:none; z-index:1; }
.rb-dp-lab { border-bottom:1px solid var(--rb-grid); padding:.35rem .55rem; min-width:0; display:flex;
  flex-direction:column; align-items:flex-start; justify-content:center; gap:.15rem; overflow-wrap:normal;
  word-break:normal; }
button.rb-dp-lab { font:inherit; color:inherit; text-align:left; cursor:pointer; margin:0; width:100%;
  border-top:0; border-left:4px solid var(--bar); border-radius:0; }
button.rb-dp-lab:hover .rb-dp-t { text-decoration:underline; }
button.rb-dp-lab:focus-visible, button.rb-dp-bar:focus-visible { outline:2px solid var(--rb-heading);
  outline-offset:-2px; }
.rb-dp-t { font-weight:700; }
.rb-dp-when, .rb-dp-sub { color:var(--rb-muted); font-size:.82rem; }
.rb-dp-pills { display:flex; flex-wrap:wrap; gap:.2rem .3rem; max-width:100%; }
.rb-dp-grid .rb-st { align-items:baseline; }
.rb-dp-meta { display:flex; flex-wrap:wrap; align-items:center; gap:.2rem .4rem; max-width:100%; }
.rb-dp-track { border-bottom:1px solid var(--rb-grid); z-index:0; }
.rb-dp-usual { background:var(--rb-today); border-top:1px dashed var(--rb-border); border-bottom:1px dashed var(--rb-border);
  align-self:stretch; margin:.3rem 0; z-index:1; }
.rb-dp-off { background:repeating-linear-gradient(135deg, var(--rb-grid) 0 .3rem, transparent .3rem .6rem);
  border:1px solid var(--rb-muted); border-radius:4px; align-self:stretch; margin:.3rem 0; z-index:2; }
.rb-dp-off.rb-dp-asked { border-style:dashed; }
.rb-dp-bar { display:flex; align-items:center; justify-content:center; align-self:center; min-height:1.4rem;
  margin:.15rem 0; padding:0; border:1px solid var(--bar); border-left:4px solid var(--bar); border-radius:4px;
  background:var(--fill); color:var(--text); font:inherit; font-size:.75rem; line-height:1; cursor:pointer; z-index:3;
  min-width:0; overflow:hidden; }
.rb-dp-bar[data-mark] { container-type:inline-size; }
.rb-dp-bar[data-mark]::after { content:attr(data-mark); }
@container (max-width: 1.3rem) { .rb-dp-bar[data-mark]::after { content:none; } }
.rb-dp-bar.rb-dp-shift { align-self:stretch; margin:.2rem 0; background:var(--fill); z-index:2; }
.rb-dp-bar.rb-dp-prog { background:var(--bar); color:var(--fill); }
.rb-dp-bar.rb-st-no_instructor { background:var(--st-no_instructor-fill); color:var(--st-no_instructor-text);
  border-color:var(--st-no_instructor-border); }
.rb-dp-bar.rb-st-needs { background:var(--st-needs-fill); color:var(--st-needs-text); border-color:var(--st-needs-border); }
.rb-dp-bar.rb-dp-conflict { outline:2px dashed var(--st-conflict-border); outline-offset:1px; }
.rb-dp-bar.rb-dp-draft { border-style:dotted; }
.rb-dp-bar.rb-dp-cant { background:transparent; color:var(--rb-muted); border:2px dashed var(--rb-muted); }
.rb-dp-this { align-self:center; min-height:1.4rem; margin:.15rem 0; border:2px dotted var(--rb-heading); border-radius:4px;
  background:var(--rb-today); z-index:3; }
.rb-dp-band { border-left:2px dotted var(--rb-heading); border-right:2px dotted var(--rb-heading); pointer-events:none;
  background:color-mix(in srgb, var(--rb-heading) 7%, transparent); z-index:4; }
.rb-dp-pick { box-shadow:inset 4px 0 0 var(--rb-heading); }
.rb-st.rb-dp-info { background:transparent; color:var(--rb-ink); border-color:var(--rb-border); font-weight:600; }
.rb-st.rb-dp-tag { background:transparent; color:var(--rb-ink); border:1.5px dotted var(--rb-muted); font-weight:600; }
.rb-dp-allday { display:flex; flex-wrap:wrap; align-items:center; gap:.3rem .4rem; margin:.1rem 0 .35rem 0;
  color:var(--rb-ink); }
button.rb-dp-chip { font:inherit; font-size:.8rem; cursor:pointer; border:1px solid var(--bar); border-left:4px solid var(--bar);
  border-radius:6px; background:var(--fill); color:var(--text); padding:.1rem .45rem; text-align:left; }
button.rb-dp-chip:hover { text-decoration:underline; }
.rb-dp-week, .rb-dp-foot { display:flex; align-items:flex-start; gap:.35rem; margin:.1rem 0 .3rem 0; color:var(--rb-ink); }
.rb-dp-foot { color:var(--rb-muted); font-size:.85rem; }
.rb-dp-empty { color:var(--rb-muted); margin:.2rem 0 .4rem 0; }
"""

# The hours across the top thin out as the box narrows, so a label never spills into the next: every hour where
# there is room, else every 2, 3, 4, 6 or 12 hours, else only the first (sparsest first), and none in a box too narrow
# for even that one (FIRST_ONLY: a phone with extra-large text, the box under a name in a pop-up). A label needs LABEL_REM
# ("10 AM" and its padding at any text size: rem follow the Accessibility & display setting). The names column is
# 22% of the box, from 8rem to 13rem; LAB_REM is what the widths below allow it (its longest word can take more).
EVERY = (12, 6, 4, 3, 2, 1)
LABEL_REM = 2.6
LAB_REM, LAB_SHARE, LAB_MAX = 8.5, .22, 13.0


def room_for(hours: int, every: int) -> float:
    """The narrowest box (rem) in which a label every `every` hours fits on a grid `hours` long."""
    t = LABEL_REM * hours / every  # the hours' part of the grid it needs
    if t + LAB_REM <= LAB_REM / LAB_SHARE:
        w = t + LAB_REM
    elif t / (1 - LAB_SHARE) <= LAB_MAX / LAB_SHARE:
        w = t / (1 - LAB_SHARE)
    else:
        w = t + LAB_MAX
    return math.ceil(w * 10) / 10


FIRST_ONLY = room_for(1, 1)  # the narrowest box (rem) with room for one label: narrower, the hours show none


def _cols_css(n: int) -> str:
    """The grid's columns for `n` quarter hours: the names and titles (never narrower than their longest word, so
    none spills), then one column per 15 minutes, filling the box at any width. Then which hours are labeled at
    each width of the box (a container query, in rem)."""
    hours = n // 4
    grid = f".rb-dp-grid.rb-dp-n{n}"
    out = [f"{grid} {{ grid-template-columns: var(--rb-dp-lab) repeat({n}, minmax(0, 1fr)); }}",
           f"@container rb-dp (min-width: {FIRST_ONLY}rem) {{ "
           f"{grid} .rb-dp-k0 {{ display:block; grid-column: var(--c) / -1; }} }}"]
    # Every width that fits a spacing also fits the sparser ones, so their rules all apply: each one first hides
    # every label (as specific as the labels it shows, so a later, denser one wins whole), then shows its own.
    for k in (k for k in EVERY if k <= hours):
        out.append(f"@container rb-dp (min-width: {room_for(hours, k)}rem) {{ "
                   f"{grid} .rb-dp-hour.rb-dp-hour, {grid} .rb-dp-line.rb-dp-line {{ display:none; }} "
                   f"{grid} .rb-dp-hour.rb-dp-k{k} {{ display:block; grid-column: var(--c) / var(--e{k}); }} "
                   f"{grid} .rb-dp-line.rb-dp-k{k} {{ display:block; }} }}")
    return "\n".join(out)


def _key(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "-", str(text))


def _e(text) -> str:
    """Escaped, with what must never break across lines kept together (a time, a date, a name and its initial)."""
    return html.escape(ui.keep_together(str(text)))


def _day_words(day: date) -> str:
    return f"{day:%a %b} {day.day}"


def _hour(h: int) -> str:
    """8 AM, 12 PM, 12 AM: an hour on the grid's ruler."""
    return f"{h % 12 or 12} {'AM' if h % 24 < 12 else 'PM'}"


# ---------------------------------------------------------------------------
# Placing things on the grid: column 1 holds the words, then one column per quarter hour from `lo`
# ---------------------------------------------------------------------------
def place(start, end, day: date, lo: int, n: int) -> tuple[int, int] | None:
    """(first grid line, last grid line) for start..end on a grid of `n` quarter hours from `lo` o'clock on `day`,
    clipped to it and at least one quarter hour wide; None when it's off the grid."""
    base = pd.Timestamp(day) + pd.Timedelta(hours=lo)
    a = (pd.Timestamp(start) - base).total_seconds() / 60 / QUARTER
    b = (pd.Timestamp(end) - base).total_seconds() / 60 / QUARTER
    if b <= 0 or a >= n:
        return None
    a, b = max(0, math.floor(a + 1e-9)), min(n, math.ceil(b - 1e-9))
    if b <= a:
        a, b = min(a, n - 1), min(a, n - 1) + 1
    return a + 2, b + 2


def _at(row: int, col, span: int = 1) -> str:
    rows = f"{row}" if span == 1 else f"{row} / span {span}"
    cols = col if isinstance(col, str) else f"{col[0]} / {col[1]}"
    return f' style="grid-row:{rows};grid-column:{cols}"'


def ruler_every(i: int, hours: int) -> list[int]:
    """At which spacings (EVERY) the `i`th hour of a grid `hours` long is labeled: where it falls on one, with room
    for the whole label before the grid ends; 0 for the first, the one label of the narrowest box."""
    return ([0] if i == 0 else []) + [k for k in EVERY if k <= hours and i % k == 0 and i + k <= hours]


def _ruler(lo: int, hi: int, rows: int) -> str:
    """The hours across the top, and a faint line down from each; _cols_css says which show at the box's width."""
    out = ['<div class="rb-dp-corner" aria-hidden="true"></div><div class="rb-dp-rule" aria-hidden="true"></div>']
    hours = hi - lo
    for h in range(lo, hi):
        i = h - lo
        c = i * 4 + 2
        every = ruler_every(i, hours)
        cls = " ".join(f"rb-dp-k{k}" for k in every)
        ends = "".join(f";--e{k}:{c + 4 * k}" for k in every if k)
        out.append(f'<div class="rb-dp-hour {cls}" style="--c:{c}{ends}" aria-hidden="true">{_hour(h)}</div>')
        if rows > 1:
            out.append(f'<div class="rb-dp-line {cls}" style="grid-row:2 / {rows + 1};grid-column:{c} / {c + 1}" '
                       'aria-hidden="true"></div>')
    return "".join(out)


def _grid(n: int, rows: int, label: str, body: str, cls: str = "") -> str:
    """The grid's box (`cls`: more classes on it, as the Team day's views/team_day.py adds its own)."""
    box = f"rb-dp-box {cls}".strip()
    return (f'<div class="{box}" role="region" aria-label="{html.escape(label, quote=True)}">'
            f'<div class="rb-dp-grid rb-dp-n{n}" style="grid-template-rows:repeat({rows}, auto)">{body}</div></div>')


# ---------------------------------------------------------------------------
# A booking's look and words
# ---------------------------------------------------------------------------
def _facts(ctx: ui.Context, b: assistant.Block):
    """(status or None, conflict?, the event) for a block, as every other page shows it."""
    ev = ctx.by_id.get(b.event_id)
    st_ = ctx.status(ev) if ev is not None else None
    return (st_ if st_ is not None and st_.applies else None), b.event_id in ctx.conflict_ids, ev


def _pills(ctx: ui.Context, b: assistant.Block, cant: bool = False) -> str:
    st_, conflict, _ = _facts(ctx, b)
    out = ui.status_chip(st_, conflict) if not cant else ""
    if b.draft and not cant:
        out += ' <span class="rb-st rb-dp-tag">Draft</span>'
    if cant:
        out += f' <span class="rb-st rb-dp-info">{html.escape(assistant.CANT)}</span>'
    return f'<span class="rb-dp-pills">{out}</span>' if out.strip() else ""


def _bar_classes(ctx: ui.Context, b: assistant.Block, cant: bool = False) -> list[str]:
    cls = ["rb-dp-bar", f"rb-cal-{b.cal}"]
    if cant:
        return [*cls, "rb-dp-cant"]
    st_, conflict, _ = _facts(ctx, b)
    if st_ is not None and st_.problem:
        cls.append(f"rb-st-{st_.key}")
    if conflict:
        cls.append("rb-dp-conflict")
    if b.draft:
        cls.append("rb-dp-draft")
    return cls


def block_words(ctx: ui.Context, b: assistant.Block, cant: bool = False) -> str:
    """A booking in words, as a screen reader and a hover say it: "Ski lesson · A.R., 9:00 AM–11:30 AM, Ready"."""
    st_, conflict, _ = _facts(ctx, b)
    bits = [b.title, b.when]
    if cant:
        bits.append(assistant.CANT)
    else:
        if st_ is not None:
            bits.append(st_.label)
        if conflict:
            bits.append("Conflict")
        if b.draft:
            bits.append("Draft")
    return ", ".join(bits)


def _verdicts(row: assistant.Row, short: bool = False) -> list[str]:
    """What the proposed time means for the person, as pills (an icon and words each). `short`: the first only,
    "Busy then" without what with (the team grid's rows are narrow; their bars say what)."""
    found = assistant.verdict(row)[:1] if short else assistant.verdict(row)
    out = []
    for kind, words in found:
        words = "Busy then" if short and words.startswith("Busy then") else words
        icon, cls = VERDICT[kind]
        out.append(f'<span class="rb-st {cls}"><span aria-hidden="true">{icon}</span>{_e(words)}</span>')
    return out


def _verdict_pills(row: assistant.Row, short: bool = False) -> str:
    out = _verdicts(row, short)
    return f'<span class="rb-dp-pills">{"".join(out)}</span>' if out else ""



# ---------------------------------------------------------------------------
# One person's day
# ---------------------------------------------------------------------------
def person_row(ctx: ui.Context, staff_id: str, day: date, proposed=None) -> assistant.Row | None:
    """The Row the person panel draws (None for a volunteer, who is never drawn)."""
    rows = assistant.day_rows(ctx.snap.events, ctx.snap.staff, ctx.plans, day, [staff_id], proposed=proposed)
    return rows[0] if rows else None


def person_html(ctx: ui.Context, staff_id: str, day: date, proposed=None) -> str:
    """One staff member's day as HTML: the all-day line, then the grid. "" for a role that doesn't plan, or for
    a volunteer."""
    return _person_parts(ctx, staff_id, day, proposed)[0]


def _person_parts(ctx: ui.Context, staff_id: str, day: date, proposed=None) -> tuple[str, int]:
    """(person_html, the grid's quarter-hour columns); ("", 0) when there's nothing to draw."""
    if not ui.plans_here(ctx):
        return "", 0
    row = person_row(ctx, staff_id, day, proposed)
    if row is None:
        return "", 0
    prop = row.proposed
    lo, hi = assistant.hours([row], prop)
    n = (hi - lo) * 4
    name = ui.name_or_someone(ctx, staff_id, short=False)
    heading = _day_words(day)
    body, r = [], 2
    if prop is not None:
        extra = "" if prop.title == assistant.THIS else f'<span class="rb-dp-sub">{_e(prop.title)}</span>'
        body.append(f'<div class="rb-dp-lab"{_at(r, "1")}><span class="rb-dp-t">{assistant.THIS}</span>{extra}'
                    f'<span class="rb-dp-when">{_e(rules.fmt_range(prop.start, prop.end))}</span>'
                    f'{_verdict_pills(row)}</div><div class="rb-dp-track"{_at(r, "2 / -1")}></div>')
        at = place(prop.start, prop.end, day, lo, n)
        if at:
            body.append(f'<div class="rb-dp-this"{_at(r, at)} aria-hidden="true"></div>')
        r += 1
    body.append(f'<div class="rb-dp-lab"{_at(r, "1")}><span class="rb-dp-sub">{_e(row.usual_words)}</span></div>'
                f'<div class="rb-dp-track"{_at(r, "2 / -1")}></div>')
    for a, b in row.usual or ():
        at = place(pd.Timestamp.combine(day, a), pd.Timestamp.combine(day, b), day, lo, n) if a and b else None
        if at:
            body.append(f'<div class="rb-dp-usual"{_at(r, at)} aria-hidden="true"></div>')
    r += 1
    for s in [*row.off, *row.asked]:
        body.append(f'<div class="rb-dp-lab"{_at(r, "1")}><span class="rb-dp-t">{_e(s.words)}</span></div>'
                    f'<div class="rb-dp-track"{_at(r, "2 / -1")}></div>')
        at = place(s.start, s.end, day, lo, n)
        if at:
            body.append(f'<div class="rb-dp-off{" rb-dp-asked" if s.asked else ""}"{_at(r, at)} aria-hidden="true"></div>')
        r += 1
    for b, cant in [*((b, False) for b in row.blocks), *((b, True) for b in row.cant)]:
        attr = ui.open_attr([b.event_id], f"{b.title} · {heading}")
        body.append(f'<button type="button" class="rb-dp-lab rb-cal-{b.cal}"{_at(r, "1")}{attr}>'
                    f'<span class="rb-dp-t">{_e(b.title)}</span><span class="rb-dp-when">{_e(b.when)}</span>'
                    f'{_pills(ctx, b, cant)}</button><div class="rb-dp-track"{_at(r, "2 / -1")}></div>')
        at = place(b.start, b.end, day, lo, n)
        if at:
            body.append(f'<div class="{" ".join(_bar_classes(ctx, b, cant))}"{_at(r, at)}{attr} '
                        'aria-hidden="true"></div>')
        r += 1
    if not (row.blocks or row.cant):
        body.append(f'<div class="rb-dp-lab"{_at(r, "1")}><span class="rb-dp-sub">Nothing booked this day</span></div>'
                    f'<div class="rb-dp-track"{_at(r, "2 / -1")}></div>')
        r += 1
    rows = r - 1
    if prop is not None:
        at = place(prop.start, prop.end, day, lo, n)
        if at:
            body.append(f'<div class="rb-dp-band" style="grid-row:2 / {rows + 1};grid-column:{at[0]} / {at[1]}" '
                        'aria-hidden="true"></div>')
    grid = _grid(n, rows, f"{name}'s day, {heading}", _ruler(lo, hi, rows) + "".join(body))
    return _all_day(row, heading) + grid, n


def _all_day(row: assistant.Row, heading: str) -> str:
    """The person's all-day entries (on duty, on call) above the grid, each a button that opens it."""
    if not row.all_day:
        return ""
    chips = "".join(f'<button type="button" class="rb-dp-chip rb-cal-{b.cal}"'
                    f'{ui.open_attr([b.event_id], f"{b.title} · {heading}")}>{_e(b.title)}</button>'
                    for b in row.all_day)
    return f'<div class="rb-dp-allday"><span class="rb-dp-sub">All day:</span>{chips}</div>'


def links(staff_id: str, day: date) -> list[tuple[str, dict, str]]:
    """(label, the address's query, icon) for "Their day" and "Their week" on My schedule."""
    return [(label, {"person": str(staff_id), "day": day.isoformat(), "span": span}, icon)
            for label, span, icon in PAGE_LINKS]


def person_panel(ctx: ui.Context, staff_id: str, day: date, proposed=None, key: str = "") -> None:
    """Draw one staff member's day (person_html), their week in one line and the links to their day and week on My
    schedule. Nothing for a role that doesn't plan. Call ui.board_clicks(PAGE) once on the page, then
    ui.show_details(ctx, PAGE): the bookings on it open in Details."""
    if not ui.plans_here(ctx):
        return
    body, n = _person_parts(ctx, staff_id, day, proposed)
    if not body:
        return
    box = "p-" + _key(key or staff_id)  # never the team panel's, drawn beside it with the same key
    with st.container(key=f"rb_hold_dp_{box}"):
        st.html(f"<style>{CSS}{_cols_css(n)}</style>")
        st.markdown(body, unsafe_allow_html=True)
        line = assistant.week_line(ctx.snap.events, ctx.snap.staff, ctx.plans, staff_id, day, proposed=proposed,
                                   today=ui.today(ctx))
        st.markdown(f'<p class="rb-dp-week">{icons.icon("time")}<span>{_e(line)}</span></p>', unsafe_allow_html=True)
        page = ui.PAGES.get("my")
        if page is not None:
            with st.container(horizontal=True, gap="small", key=f"rb_dp_links_{box}"):
                for label, query, icon in links(staff_id, day):
                    st.page_link(page, label=label, icon=icon, query_params=query)


# ---------------------------------------------------------------------------
# Everyone working that day
# ---------------------------------------------------------------------------
def team_ids(ctx: ui.Context, day: date, highlight: str | None = None, ids: list[str] | None = None) -> list[str]:
    """Who the team panel lists: the person picked first, then everyone on staff working that day, My programs'
    people first, each by department and name (as Home's Who's working). `ids`: exactly those people, in that order
    (Home's Team day: one program's staff), the person picked first when they are among them. Never a volunteer."""
    if ids is not None:
        out = [s for s in dict.fromkeys(str(s) for s in ids) if s not in ctx.volunteer_ids]
        if highlight and str(highlight) in out:
            out = [str(highlight)] + [s for s in out if s != str(highlight)]
        return out
    ids = assistant.working(ctx.snap.events, ctx.snap.staff, day)
    mine = set(ctx.view.programs)
    if mine:
        dept = dict(zip(ctx.snap.staff["staff_id"].astype(str), ctx.snap.staff["department"].astype(str)))
        ids = [s for s in ids if dept.get(s) in mine] + [s for s in ids if dept.get(s) not in mine]
    if highlight and str(highlight) not in ctx.volunteer_ids:
        ids = [str(highlight)] + [s for s in ids if s != str(highlight)]
    return ids


def _lanes(spans: list[tuple[int, int]]) -> tuple[list[int], int]:
    """A lane for each (first, last) column span so none overlaps another in its lane, and how many lanes."""
    order = sorted(range(len(spans)), key=lambda i: spans[i])
    ends: list[int] = []
    lane = [0] * len(spans)
    for i in order:
        a, b = spans[i]
        for j, e in enumerate(ends):
            if a >= e:
                ends[j], lane[i] = b, j
                break
        else:
            ends.append(b)
            lane[i] = len(ends) - 1
    return lane, max(1, len(ends))


def team_html(ctx: ui.Context, day: date, highlight: str | None = None, proposed=None,
              ids: list[str] | None = None) -> tuple[str, int]:
    """(everyone on staff working that day as HTML, the grid's quarter-hour columns; `ids`: exactly those people, as
    team_ids lists them). ("", 0) for a role that doesn't plan, or when nobody is listed."""
    if not ui.plans_here(ctx):
        return "", 0
    ids = team_ids(ctx, day, highlight, ids)
    rows = assistant.day_rows(ctx.snap.events, ctx.snap.staff, ctx.plans, day, ids, proposed=proposed)
    if not rows:
        return "", 0
    prop = assistant.proposal(proposed)
    lo, hi = assistant.hours(rows, prop)
    n = (hi - lo) * 4
    heading = _day_words(day)
    body, r = [], 2
    if prop is not None:
        busy = assistant.busy_count(rows, prop.start, prop.end, assistant._identity(prop, ctx.snap.events))
        kind, words = ("ok", "All free then") if not busy else ("busy", f"{busy} of {len(rows)} busy then")
        icon, cls = VERDICT[kind]
        body.append(f'<div class="rb-dp-lab"{_at(r, "1")}><span class="rb-dp-t">Everyone shown</span>'
                    f'<span class="rb-dp-when">{assistant.THIS}, {_e(rules.fmt_range(prop.start, prop.end))}</span>'
                    f'<span class="rb-dp-pills"><span class="rb-st {cls}"><span aria-hidden="true">{icon}</span>'
                    f'{_e(words)}</span></span></div><div class="rb-dp-track"{_at(r, "2 / -1")}></div>')
        at = place(prop.start, prop.end, day, lo, n)
        if at:
            body.append(f'<div class="rb-dp-this"{_at(r, at)} aria-hidden="true"></div>')
        r += 1
    for row in rows:
        r = _team_row(ctx, row, day, lo, n, r, body, picked=bool(highlight) and row.staff_id == str(highlight))
    total = r - 1
    if prop is not None:
        at = place(prop.start, prop.end, day, lo, n)
        if at:
            body.append(f'<div class="rb-dp-band" style="grid-row:2 / {total + 1};grid-column:{at[0]} / {at[1]}" '
                        'aria-hidden="true"></div>')
    return _grid(n, total, f"Everyone on staff working {heading}", _ruler(lo, hi, total) + "".join(body)), n


def _team_row(ctx: ui.Context, row: assistant.Row, day: date, lo: int, n: int, r: int, body: list[str], *,
              picked: bool) -> int:
    """One person's row(s) on the team grid; returns the next free grid row."""
    heading = _day_words(day)
    name = ui.name_or_someone(ctx, row.staff_id, short=False)
    progs = [(b, False) for b in row.blocks if not b.shift] + [(b, True) for b in row.cant]
    shifts = [b for b in row.blocks if b.shift]
    placed = [(b, cant, place(b.start, b.end, day, lo, n)) for b, cant in progs]
    placed = [(b, cant, at) for b, cant, at in placed if at]
    lane, lanes = _lanes([at for _, _, at in placed])
    # Under the name, on one line where they fit: their role (or "Picked") and what the time being considered
    # means for them.
    meta = (['<span class="rb-st rb-dp-tag">Picked</span>'] if picked else
            [f'<span class="rb-dp-sub">{_e(row.role.capitalize())}</span>'] if row.role else [])
    meta += _verdicts(row, short=True)
    sub = f'<span class="rb-dp-meta">{"".join(meta)}</span>' if meta else ""
    who = (f'<button type="button" class="rb-who"{ui.open_attr(row.ids, f"{name} · {heading}")}>{_e(name)}</button>'
           if row.ids else f'<span class="rb-dp-t">{_e(name)}</span>')
    body.append(f'<div class="rb-dp-lab{" rb-dp-pick" if picked else ""}"{_at(r, "1", lanes)}>{who}{sub}</div>'
                f'<div class="rb-dp-track"{_at(r, "2 / -1", lanes)}></div>')
    for a, b in row.usual or ():
        at = place(pd.Timestamp.combine(day, a), pd.Timestamp.combine(day, b), day, lo, n) if a and b else None
        if at:
            body.append(f'<div class="rb-dp-usual"{_at(r, at, lanes)} aria-hidden="true"></div>')
    for s in [*row.off, *row.asked]:
        at = place(s.start, s.end, day, lo, n)
        if at:
            body.append(f'<div class="rb-dp-off{" rb-dp-asked" if s.asked else ""}"{_at(r, at, lanes)} '
                        f'role="img" aria-label="{html.escape(f"{name}: {s.words}", quote=True)}"></div>')
    for b in shifts:
        at = place(b.start, b.end, day, lo, n)
        if at:
            body.append(_team_bar(ctx, b, False, r, at, lanes, heading, ["rb-dp-shift"]))
    for (b, cant, at), ln in zip(placed, lane):
        body.append(_team_bar(ctx, b, cant, r + ln, at, 1, heading, [] if cant else ["rb-dp-prog"]))
    return r + lanes


def bar_mark(ctx: ui.Context, b: assistant.Block, cant: bool = False) -> str:
    """The mark a booking's bar on the team grid carries: ⚠︎ for a conflict, else its status's icon when it is a
    problem ("✕" no instructor, "!" needs people); "" otherwise."""
    if cant:
        return ""
    st_, conflict, _ = _facts(ctx, b)
    if conflict:
        return "⚠︎"
    return st_.icon if st_ is not None and st_.problem else ""


def _team_bar(ctx: ui.Context, b: assistant.Block, cant: bool, r: int, at: tuple[int, int], span: int, heading: str,
              extra: list[str]) -> str:
    """A booking on the team grid: a button with its words for a screen reader and on hover, and its status mark,
    shown only while the bar is wide enough to hold it whole (the CSS's container query on the bar)."""
    words = block_words(ctx, b, cant)
    mark = bar_mark(ctx, b, cant)
    attr = f' data-mark="{html.escape(mark, quote=True)}"' if mark else ""
    cls = " ".join([*_bar_classes(ctx, b, cant), *extra])
    return (f'<button type="button" class="{cls}"{_at(r, at, span)}{ui.open_attr([b.event_id], f"{b.title} · {heading}")}'
            f'{attr} aria-label="{html.escape(words, quote=True)}" title="{html.escape(words, quote=True)}"></button>')


def team_panel(ctx: ui.Context, day: date, highlight: str | None = None, proposed=None, key: str = "",
               ids: list[str] | None = None, volunteers: int | None = None) -> None:
    """Draw everyone on staff working that day (team_html; `ids`: exactly those people), then volunteers counted
    (`volunteers`: that many, in the same words; else everyone's with time on the shared calendars that day) and
    what the marks mean ("Dotted: this booking" only with a time being considered). Nothing for a role that doesn't
    plan. Call ui.board_clicks(PAGE) once on the page, then ui.show_details(ctx, PAGE): every booking and name on it
    opens in Details."""
    if not ui.plans_here(ctx):
        return
    body, n = team_html(ctx, day, highlight, proposed, ids)
    box = "t-" + _key(key or "day")
    with st.container(key=f"rb_hold_dp_{box}"):
        if not body:
            st.markdown(f'<p class="rb-dp-empty">Nobody on staff has time on the shared calendars on '
                        f'{_e(_day_words(day))}.</p>', unsafe_allow_html=True)
            return
        st.html(f"<style>{CSS}{_cols_css(n)}</style>")
        st.markdown(body, unsafe_allow_html=True)
        n_vol = (assistant.volunteers_working(ctx.snap.events, ctx.snap.staff, day) if volunteers is None
                 else volunteers)
        key_line = KEY_LINE if assistant.proposal(proposed) is not None else KEY_LINE.replace(" Dotted: this booking.", "")
        foot = [assistant.volunteers_line(n_vol), key_line]
        st.markdown("".join(f'<p class="rb-dp-foot">{icons.icon("info")}<span>{_e(t)}</span></p>' for t in foot if t),
                    unsafe_allow_html=True)

