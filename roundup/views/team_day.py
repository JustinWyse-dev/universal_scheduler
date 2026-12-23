"""The Team day: one program's instructors as lanes across the day, the lessons nobody teaches pinned on top.

Home's first picture for a program manager on one program (views/manager_home._team_day draws it in home.DAY_BOX):
`draw(ctx, day, program=, people=, volunteers=, lessons=, off=, only=, pins=, key=)` puts, on day_panel's grid (one
column per quarter hour, filling its box at any width, the hours across the top thinning out as it narrows):

- first, under the hours, "✕ Needs an instructor": each lesson with nobody to teach it a red filled bar ("✕ Cycling
  2:15 PM"), overlapping ones in lanes of their own. No such lesson, no row.
- then a row per person (`people`, in that order; never a volunteer): their name (opening their bookings) and the
  most useful fact about their day ("On shift 8:00 AM–2:30 PM · nothing assigned: open", "On call · free to cover",
  "Time off 1:00 PM–5:00 PM", else their usual hours); behind their bookings their shift as a pale band, on call as a
  dashed one and time off for part of the day as a grey block ("Time off", never a reason or the entry's own title).
- every booking a bar in its status's look (day_panel._bar_classes: red no instructor, orange needs people, a dashed
  outline for a conflict, dotted for a draft, muted for one they said they can't make) holding the longest of its
  words that fits: "✓ Archery 10:30 AM · ? Not confirmed", "✓ Archery 10:30 AM", "✓ Archery", "✓", or only its
  color. CSS container queries on the bar's words pick the step (STEP_CSS: width buckets in characters), so nothing
  is ever cut; its title and aria-label keep every word. "✎" leads the words of a booking changed in Roundup.
- on today, a navy line at now (todo.now_for: Utah's clock).
- `pins` ({event id: n}, Fix first's numbers) put a small navy number at the start of that booking's bar; `only` (the
  chip filter's event ids) dims every other bar, which still opens Details.
- more than SCROLL_AFTER people: the rows scroll up and down inside the box, the hours staying on top. Never
  sideways.

Under the grid, in the same block: the volunteers counted (never named), how many are on time off all day (counted,
never named or why) and one key line. Every bar and name opens Details (ui.open_attr), so the page calls
ui.board_clicks(PAGE) once and ends with ui.show_details(ctx, PAGE). Only a role that plans sees it (ui.plans_here).
Nothing here writes.
"""
from __future__ import annotations

import html
from dataclasses import replace
from datetime import date

import pandas as pd
import streamlit as st

from .. import assistant, icons, planning, readiness, rules, todo, ui
from . import answer, day_panel

NEEDS_HEAD = "Needs an instructor"
NOT_CONFIRMED = "? Not confirmed"
CHANGED = ui.CHANGED_MARK
SCROLL_AFTER = 10   # more people than this: the rows scroll inside the box
# Word steps: the narrowest bucket (in characters) that holds a step's words, each EM_PER_CHAR wide, plus PAD_EM to
# spare. A step longer than the widest bucket never shows (its words are in the bar's title and aria-label).
BUCKETS = (2, 4, 6, 9, 12, 16, 22, 30, 40, 56)
EM_PER_CHAR = 0.62
PAD_EM = 0.2
_UNSEEN = "\ufe0e\ufe0f\u2060\u200b"  # characters that take no room on screen


def room_em(k: int) -> float:
    """The narrowest words box (em of the bar's own text) that holds a step of `k` characters."""
    return round(k * EM_PER_CHAR + PAD_EM, 2)


def chars(text: str) -> int:
    """How many characters a step's words take on screen."""
    return sum(1 for c in str(text) if c not in _UNSEEN)


def bucket(text: str) -> int | None:
    """The narrowest bucket that holds these words, or None when they're longer than every bucket."""
    n = chars(text)
    return next((k for k in BUCKETS if n <= k), None)


def step_classes(steps: list[str]) -> list[str]:
    """Each step's classes, longest first: its own bucket's (rb-tw-b<k>: shown once the box holds it; rb-tw-x: never)
    and the step before it's (rb-tw-p<k>: hidden once the box holds that longer step), so exactly one shows: the
    longest that fits."""
    out, before = [], None
    for s in steps:
        b = bucket(s)
        cls = ["rb-tw", f"rb-tw-b{b}" if b else "rb-tw-x"]
        if before:
            cls.append(f"rb-tw-p{before}")
        out.append(" ".join(cls))
        before = b if b else before
    return out


def _step_css() -> str:
    out = [".rb-tw { display:none; white-space:nowrap; }"]
    for k in BUCKETS:  # the hiding rule is the more specific, so a longer step that fits wins
        out.append(f"@container (min-width: {room_em(k)}em) {{ .rb-tw.rb-tw-b{k} {{ display:inline; }} "
                   f".rb-tw.rb-tw.rb-tw-p{k} {{ display:none; }} }}")
    return "\n".join(out)


STEP_CSS = _step_css()

# No "<" anywhere in it (day_panel.CSS says why).
CSS = """
.rb-td-box .rb-dp-grid { font-size:.88rem; }
.rb-td-scroll { max-height:min(70vh, 40rem); overflow-y:auto; }
.rb-td-scroll .rb-dp-corner { position:sticky; top:0; left:0; z-index:9; }
.rb-td-scroll .rb-dp-rule { position:sticky; top:0; z-index:7; background:var(--rb-card); }
.rb-td-scroll .rb-dp-hour { position:sticky; top:0; z-index:8; background:var(--rb-card); }
.rb-td-need { gap:.2rem; }
.rb-td-fact { color:var(--rb-muted); font-size:.82rem; }
.rb-td-shift { background:var(--rb-today); border-top:1px solid var(--rb-border); border-bottom:1px solid var(--rb-border);
  align-self:stretch; margin:.2rem 0; z-index:1; pointer-events:none; }
.rb-td-oncall { border:1.5px dashed var(--rb-muted); border-radius:4px; align-self:stretch; margin:.2rem 0; z-index:1;
  pointer-events:none; }
.rb-td-off { display:flex; align-items:center; min-width:0; overflow:hidden; align-self:stretch; margin:.2rem 0;
  padding:0 .3em; border:1px solid var(--rb-muted); border-radius:4px; z-index:2; color:var(--rb-ink);
  background:color-mix(in srgb, var(--rb-muted) 24%, var(--rb-card)); font-size:.75rem; line-height:1.25; }
.rb-td-off.rb-td-asked { border-style:dashed; }
.rb-dp-bar.rb-td-bar { justify-content:flex-start; gap:.25em; padding:.1rem .25em; line-height:1.25; min-height:1.4rem;
  font-weight:600; container:rb-td-bar / inline-size; }
.rb-td-w { display:block; flex:1 1 auto; min-width:0; overflow:hidden; text-align:left; container-type:inline-size; }
.rb-td-chg { color:var(--rb-heading); }
.rb-dp-bar.rb-st-no_instructor .rb-td-chg, .rb-dp-bar.rb-st-needs .rb-td-chg { color:inherit; }
.rb-td-pin { flex:none; display:inline-flex; align-items:center; justify-content:center; min-width:1.15em;
  padding:0 .2em; border-radius:.6em; background:var(--rb-heading); color:var(--rb-card); font-weight:700;
  font-size:.9em; line-height:1.15; }
@container rb-td-bar (max-width: 1.6em) { .rb-td-pin { display:none; } }
.rb-td-dim { opacity:.35; }
.rb-td-now { align-self:stretch; justify-self:start; width:2px; margin-left:calc(var(--rb-at) - 1px);
  background:var(--rb-heading); z-index:1; pointer-events:none; }
.rb-td-key { flex-wrap:wrap; align-items:center; gap:.2rem .5rem; }
.rb-td-key .rb-td-k { display:inline-flex; align-items:center; gap:.25rem; white-space:nowrap; }
.rb-td-key .rb-td-k:not(:last-child)::after { content:"\\00B7"; margin-left:.3rem; color:var(--rb-muted); }
.rb-td-key .rb-st { white-space:nowrap; }
.rb-td-sw { display:inline-block; width:1.1em; height:.8em; border-radius:2px; flex:none; }
.rb-td-sw-dot { border:2px dotted var(--rb-ink); }
.rb-td-sw-off { border:1px solid var(--rb-muted); background:color-mix(in srgb, var(--rb-muted) 24%, var(--rb-card)); }
.rb-td-sw-now { width:2px; height:1em; background:var(--rb-heading); }
.rb-td-k-chg { color:var(--rb-heading); font-weight:700; }
"""


def _e(text) -> str:
    return day_panel._e(text)


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def named(ctx: ui.Context, event_id: str, title: str) -> str:
    """The booking's title as Home's pictures name it (readiness.named_title, "Archery · Morning Group"), or its own
    title until that is there."""
    name = getattr(readiness, "named_title", None)
    ev = ctx.by_id.get(event_id)
    if name is None or ev is None:
        return str(title)
    try:
        return str(name(ev) or title)
    except Exception:  # a stand-in event without what it reads
        return str(title)


def word_steps(mark: str, title: str, time: str, tail: str = "") -> list[str]:
    """A bar's words, longest first, each once: "<mark> <title> <time> · <tail>", "<mark> <title> <time>",
    "<mark> <title>", "<mark>". A named title ("Archery · Morning Group") also gives its program's name alone
    ("<mark> Archery 10:30 AM", "<mark> Archery"), so a short bar still says what it is."""
    def join(*bits):
        return " ".join(b for b in bits if b)
    changed = title.startswith(f"{CHANGED} ")
    rest = title[len(CHANGED) + 1:] if changed else title
    short = join(CHANGED if changed else "", rest.split(" · ")[0]) if " · " in rest else ""
    steps = [join(mark, title, time) + (f" · {tail}" if tail else ""), join(mark, title, time), join(mark, title),
             mark]
    if short:
        steps += [join(mark, short, time), join(mark, short)]
    found = [s for s in dict.fromkeys(s.strip() for s in steps) if s]
    return sorted(found, key=chars, reverse=True)  # a stable sort: the longest that fits shows


def steps_html(steps: list[str]) -> str:
    """The words box of a bar or block: every step, the CSS showing the longest that fits ("✎" in navy)."""
    out = []
    for s, cls in zip(steps, step_classes(steps)):
        text = html.escape(s).replace(CHANGED, f'<span class="rb-td-chg">{CHANGED}</span>')
        out.append(f'<span class="{cls}">{text}</span>')
    return f'<span class="rb-td-w" aria-hidden="true">{"".join(out)}</span>'


def fact(row: assistant.Row) -> str:
    """The most useful fact about a person's day, under their name: their shift ("On shift 8:00 AM–2:30 PM", with
    " · nothing assigned: open" when nothing is in one), on call ("On call · free to cover"), time off for part of
    the day ("Time off 1:00 PM–5:00 PM", "Time off asked for ..."), the whole day off ("Time off"), else their usual
    hours. Never a reason."""
    shifts = assistant.shifts(row)
    if shifts:
        joined: list[list] = []  # back-to-back shifts read as one span
        for b in sorted(shifts, key=lambda b: (b.start, b.end)):
            if joined and b.start <= joined[-1][1]:
                joined[-1][1] = max(joined[-1][1], b.end)
            else:
                joined.append([b.start, b.end])
        words = "On shift " + ", ".join(rules.fmt_range(a, b) for a, b in joined)
        return words + (" · nothing assigned: open" if assistant.open_shift(row) else "")
    if assistant.on_call(row):
        return "On call · free to cover"
    spans = sorted([*row.off, *row.asked], key=lambda s: (s.start, s.end))
    part = [s for s in spans if not s.all_day]
    if part:
        return ", ".join(f"{assistant.ASKED if s.asked else assistant.OFF} {rules.fmt_range(s.start, s.end)}"
                         for s in part)
    if spans:
        return assistant.OFF if any(not s.asked for s in spans) else assistant.ASKED
    return row.usual_words


def _now(ctx: ui.Context, day: date) -> pd.Timestamp | None:
    """Now, on the day shown when it is today (Utah's clock, todo.now_for); None on any other day."""
    today = ui.today(ctx)
    if day != today:
        return None
    now = pd.Timestamp(todo.now_for(ctx.snap.mode, today))
    now = now.tz_localize(None) if now.tzinfo is not None else now
    return now if now.date() == day else None


def now_words(now: pd.Timestamp) -> str:
    """'Now, 10:43 AM'."""
    return f"Now, {rules.fmt_time(now)}"


# ---------------------------------------------------------------------------
# Bars
# ---------------------------------------------------------------------------
def _unconfirmed(ctx: ui.Context, b: assistant.Block, staff_id: str, now) -> bool:
    """A published booking still to come that the person hasn't confirmed yet (answer.answerable, no answer)."""
    ev = ctx.by_id.get(b.event_id)
    if ev is None or getattr(ctx, "plans", None) is None or b.draft:
        return False
    return answer.answerable(ev, now) and planning.answer_for(ctx.plans, b.event_id, staff_id) == ""


def _bar(cls: list[str], at: str, attr: str, steps: list[str], label: str, pin: int | None) -> str:
    pin_html = f'<span class="rb-td-pin" aria-hidden="true">{int(pin)}</span>' if pin else ""
    label = f"{label}, Fix first {int(pin)}" if pin else label
    safe = html.escape(label, quote=True)
    return (f'<button type="button" class="{" ".join(cls)}"{at}{attr} aria-label="{safe}" title="{safe}">'
            f'{pin_html}{steps_html(steps)}</button>')


def lane_bar(ctx: ui.Context, b: assistant.Block, cant: bool, staff_id: str, *, at: str, heading: str, now,
             pin: int | None = None, dim: bool = False) -> str:
    """A booking on a person's lane: its status's look, the longest of its words that fits, and every word in its
    title and aria-label."""
    st_, conflict, ev = day_panel._facts(ctx, b)
    title = named(ctx, b.event_id, b.title)
    changed = ev is not None and not b.draft and bool(ui.change_lines(ctx, ev))
    unconfirmed = not cant and _unconfirmed(ctx, b, staff_id, now)
    marks = []
    if not cant:
        if st_ is not None and st_.problem:
            marks.append(st_.icon)
        if conflict:
            marks.append("⚠︎")
        if not marks and st_ is not None:
            marks.append(st_.icon)
    mark = " ".join(marks)
    tail = [assistant.CANT] if cant else [
        *([st_.label] if st_ is not None and st_.problem else []), *(["Conflict"] if conflict else []),
        *([NOT_CONFIRMED] if unconfirmed else []), *(["Draft"] if b.draft else [])]
    lead = f"{CHANGED} {title}" if changed else title
    steps = word_steps(mark, lead, rules.fmt_time(b.start), ", ".join(tail))
    words = day_panel.block_words(ctx, replace(b, title=title), cant)
    words += "".join(x for x in ((", " + ui.CHANGED_WORDS) if changed else "",
                                 (", " + NOT_CONFIRMED) if unconfirmed else ""))
    cls = [*day_panel._bar_classes(ctx, b, cant), "rb-td-bar", *(["rb-td-dim"] if dim else [])]
    return _bar(cls, at, ui.open_attr([b.event_id], f"{b.title} · {heading}"), steps, words, pin)


def need_bar(ctx: ui.Context, ev: dict, *, at: str, heading: str, pin: int | None = None, dim: bool = False) -> str:
    """A lesson nobody teaches, in the ✕ row: red and filled, "✕ Cycling 2:15 PM"; its title and aria-label "✕ No
    instructor: Cycling, 2:15 PM–3:30 PM"."""
    eid = str(ev["event_id"])
    title = named(ctx, eid, str(ev.get("title") or ""))
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    conflict = eid in ctx.conflict_ids
    draft = planning.is_draft(ev)
    icon = readiness.ICONS[readiness.NO_INSTRUCTOR]
    steps = word_steps(icon, title, rules.fmt_time(start), "Conflict" if conflict else "")
    words = f"{icon} {readiness.WORDS[readiness.NO_INSTRUCTOR]}: {title}, {rules.fmt_range(start, end)}"
    words += (", Conflict" if conflict else "") + (", Draft" if draft else "")
    cls = ["rb-dp-bar", f"rb-cal-{assistant._cal(ev)}", "rb-st-no_instructor", "rb-td-bar",
           *(["rb-dp-conflict"] if conflict else []), *(["rb-dp-draft"] if draft else []),
           *(["rb-td-dim"] if dim else [])]
    return _bar(cls, at, ui.open_attr([eid], f"{ev.get('title') or ''} · {heading}"), steps, words, pin)


# ---------------------------------------------------------------------------
# The grid
# ---------------------------------------------------------------------------
def _hours(rows: list[assistant.Row], lessons: list[dict], day: date) -> tuple[int, int]:
    """The rows' hours (assistant.hours), widened to cover the lessons nobody teaches."""
    lo, hi = assistant.hours(rows) if rows else assistant.WORK_HOURS
    recs = []
    for ev in lessons:
        a, b = assistant._clip(ev["start"], ev["end"], day)
        if b > a:
            recs.append({"start": a, "end": b})
    l2, h2 = assistant.fit_hours(recs, day, day)
    return min(lo, l2), max(hi, h2)


def _need_row(ctx: ui.Context, lessons: list[dict], day: date, lo: int, n: int, r: int, body: list[str], *,
              only: frozenset, pins: dict) -> int:
    """The ✕ row: "✕ Needs an instructor" and how many, each lesson nobody teaches a red bar. Returns the next row."""
    heading = day_panel._day_words(day)
    placed = [(ev, day_panel.place(ev["start"], ev["end"], day, lo, n)) for ev in lessons]
    placed = [(ev, at) for ev, at in placed if at]
    if not placed:
        return r
    lane, lanes = day_panel._lanes([at for _, at in placed])
    icon = readiness.ICONS[readiness.NO_INSTRUCTOR]
    body.append(f'<div class="rb-dp-lab rb-td-need"{day_panel._at(r, "1", lanes)}>'
                f'<span class="rb-st rb-st-no_instructor"><span aria-hidden="true">{icon}</span>{NEEDS_HEAD}</span>'
                f'<span class="rb-dp-sub">{_e(ui.plural(len(placed), "lesson"))}</span></div>'
                f'<div class="rb-dp-track"{day_panel._at(r, "2 / -1", lanes)}></div>')
    for (ev, at), ln in zip(placed, lane):
        eid = str(ev["event_id"])
        body.append(need_bar(ctx, ev, at=day_panel._at(r + ln, at), heading=heading, pin=pins.get(eid),
                             dim=bool(only) and eid not in only))
    return r + lanes


def _person_row(ctx: ui.Context, row: assistant.Row, day: date, lo: int, n: int, r: int, body: list[str], *,
                only: frozenset, pins: dict, now) -> int:
    """One person's lane(s): name and fact, their shift, on call and time off behind, their bookings as bars."""
    heading = day_panel._day_words(day)
    name = ui.name_or_someone(ctx, row.staff_id, short=False)
    progs = [(b, False) for b in row.blocks if not b.shift and b.event_type != assistant.ON_CALL]
    progs += [(b, True) for b in row.cant]
    placed = [(b, cant, day_panel.place(b.start, b.end, day, lo, n)) for b, cant in progs]
    placed = [(b, cant, at) for b, cant, at in placed if at]
    lane, lanes = day_panel._lanes([at for _, _, at in placed])
    who = (f'<button type="button" class="rb-who"{ui.open_attr(row.ids, f"{name} · {heading}")}>{_e(name)}</button>'
           if row.ids else f'<span class="rb-dp-t">{_e(name)}</span>')
    body.append(f'<div class="rb-dp-lab"{day_panel._at(r, "1", lanes)}>{who}'
                f'<span class="rb-td-fact">{_e(fact(row))}</span></div>'
                f'<div class="rb-dp-track"{day_panel._at(r, "2 / -1", lanes)}></div>')
    for b in assistant.shifts(row):
        at = day_panel.place(b.start, b.end, day, lo, n)
        if at:
            body.append(f'<div class="rb-td-shift"{day_panel._at(r, at, lanes)} aria-hidden="true"></div>')
    d0 = pd.Timestamp(day)
    for a, b in assistant.on_call(row):
        whole = a <= d0 and b >= d0 + pd.Timedelta(days=1)
        at = "2 / -1" if whole else day_panel.place(a, b, day, lo, n)
        if at:
            words = "On call" if whole else f"On call, {rules.fmt_range(a, b)}"
            body.append(f'<div class="rb-td-oncall"{day_panel._at(r, at, lanes)} role="img" '
                        f'aria-label="{html.escape(f"{name}: {words}", quote=True)}"></div>')
    taken = [at for _, _, at in placed]
    for s in [*row.off, *row.asked]:
        at = day_panel.place(s.start, s.end, day, lo, n)
        if not at:
            continue
        free = not any(a < at[1] and at[0] < b for a, b in taken)  # its words only where no bar sits on them
        steps = ([assistant.ASKED, assistant.OFF] if s.asked else [assistant.OFF]) if free else []
        words = html.escape(f"{name}: {s.words}", quote=True)
        body.append(f'<div class="rb-td-off{" rb-td-asked" if s.asked else ""}"{day_panel._at(r, at, lanes)} '
                    f'role="img" aria-label="{words}" title="{html.escape(s.words, quote=True)}">'
                    f'{steps_html(steps) if steps else ""}</div>')
    for (b, cant, at), ln in zip(placed, lane):
        body.append(lane_bar(ctx, b, cant, row.staff_id, at=day_panel._at(r + ln, at), heading=heading, now=now,
                             pin=pins.get(b.event_id), dim=bool(only) and b.event_id not in only))
    return r + lanes


def key_line(now: pd.Timestamp | None) -> str:
    """What the marks mean, each in its own look; the now line's part only on today."""
    def pill(key, icon, words):
        return (f'<span class="rb-td-k"><span class="rb-st rb-st-{key}"><span aria-hidden="true">{icon}</span>'
                f'{words}</span></span>')
    parts = [pill(readiness.NO_INSTRUCTOR, readiness.ICONS[readiness.NO_INSTRUCTOR], "No instructor"),
             pill(readiness.NEEDS, readiness.ICONS[readiness.NEEDS], "Needs people"),
             pill("conflict", "⚠︎", "Conflict"),
             f'<span class="rb-td-k rb-td-k-chg">{CHANGED} {_e(ui.CHANGED_WORDS)}</span>',
             '<span class="rb-td-k"><span class="rb-td-sw rb-td-sw-dot" aria-hidden="true"></span>dotted: draft</span>',
             f'<span class="rb-td-k">{_e(NOT_CONFIRMED)}</span>',
             '<span class="rb-td-k"><span class="rb-td-sw rb-td-sw-off" aria-hidden="true"></span>grey: Time off</span>']
    if now is not None:
        parts.append(f'<span class="rb-td-k"><span class="rb-td-sw rb-td-sw-now" aria-hidden="true"></span>'
                     f'navy line: now, {_e(rules.fmt_time(now))}</span>')
    return f'<p class="rb-dp-foot rb-td-key">{"".join(parts)}</p>'


def off_words(n: int) -> str:
    """"1 on time off", "2 on time off"; none, nothing."""
    return f"{n} on time off" if n else ""


def empty_words(program: str, day: date) -> str:
    return f"Nobody on the {program} staff has time on the shared calendars on {day:%a %b} {day.day}."


def html_of(ctx: ui.Context, day: date, *, program: str, people: list[str], volunteers: int, lessons: list[dict],
            off: int, only: frozenset = frozenset(), pins: dict | None = None) -> tuple[str, int]:
    """(the Team day as one HTML block, the grid's quarter-hour columns; 0 with no grid). ("", 0) for a role that
    doesn't plan."""
    if not ui.plans_here(ctx):
        return "", 0
    only, pins = frozenset(str(i) for i in (only or ())), {str(k): v for k, v in (pins or {}).items()}
    rows = assistant.day_rows(ctx.snap.events, ctx.snap.staff, ctx.plans, day, people)
    lessons = [ev for ev in (lessons or []) if ev is not None]
    now = _now(ctx, day)
    check_now = pd.Timestamp(todo.now_for(ctx.snap.mode, ui.today(ctx)))  # what is still to come
    out, n = [], 0
    if rows or lessons:
        lo, hi = _hours(rows, lessons, day)
        n = (hi - lo) * 4
        body, r = [], 2
        r = _need_row(ctx, lessons, day, lo, n, r, body, only=only, pins=pins)
        for row in rows:
            r = _person_row(ctx, row, day, lo, n, r, body, only=only, pins=pins, now=check_now)
        total = max(r - 1, 1)
        shown_now = None
        if now is not None and total > 1:
            minutes = (now - (pd.Timestamp(day) + pd.Timedelta(hours=lo))).total_seconds() / 60
            if 0 <= minutes < n * day_panel.QUARTER:
                col = int(minutes // day_panel.QUARTER) + 2
                share = (minutes % day_panel.QUARTER) / day_panel.QUARTER * 100
                words = html.escape(now_words(now), quote=True)
                body.append(f'<div class="rb-td-now" style="grid-row:2 / {total + 1};grid-column:{col} / {col + 1};'
                            f'--rb-at:{share:.1f}%" role="img" aria-label="{words}" title="{words}"></div>')
                shown_now = now
        cls = "rb-td-box" + (" rb-td-scroll" if len(rows) > SCROLL_AFTER else "")
        label = f"The {program} team's day, {day_panel._day_words(day)}"
        out.append(day_panel._grid(n, total, label, day_panel._ruler(lo, hi, total) + "".join(body), cls))
        if not rows:
            out.append(f'<p class="rb-dp-empty">{_e(empty_words(program, day))}</p>')
    else:
        shown_now = None
        words = " ".join(x for x in (empty_words(program, day), assistant.volunteers_line(volunteers)) if x)
        out.append(f"<div class='rb-empty-state'>{icons.icon('people')}<span>{_e(words)}</span></div>")
    if n and (line := assistant.volunteers_line(volunteers)):
        out.append(f'<p class="rb-dp-foot">{icons.icon("info")}<span>{_e(line)}</span></p>')
    if off:
        out.append(f"<p class='rb-pline rb-muted rb-team-off'>{icons.icon('unavailable')} {_e(off_words(off))}</p>")
    if n:
        out.append(key_line(shown_now))
    return "".join(out), n


def draw(ctx: ui.Context, day: date, *, program: str, people: list[str], volunteers: int, lessons: list[dict],
         off: int, only: frozenset = frozenset(), pins: dict | None = None, key: str = "home") -> None:
    """Draw the program's Team day (html_of) as one block: the caller holds it in its own box (home.DAY_BOX). Nothing
    for a role that doesn't plan. Call ui.board_clicks(PAGE) once on the page, then ui.show_details(ctx, PAGE): every
    bar and name opens in Details."""
    body, n = html_of(ctx, day, program=program, people=people, volunteers=volunteers, lessons=lessons, off=off,
                      only=only, pins=pins)
    if not body:
        return
    css = day_panel.CSS + (day_panel._cols_css(n) if n else "") + CSS + STEP_CSS
    st.html(f"<style>{css}</style>")
    st.markdown(f'<div class="rb-td rb-td-{day_panel._key(key)}">{body}</div>', unsafe_allow_html=True)
