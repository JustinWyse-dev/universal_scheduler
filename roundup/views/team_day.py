"""The Team day: one program's instructors as lanes across the day, the lessons nobody teaches pinned on top.

Home's first picture for a program manager on one program (views/manager_home._team_day draws it in home.DAY_BOX):
`draw(ctx, day, program=, people=, volunteers=, lessons=, off=, only=, pins=, key=)` puts, on day_panel's grid (one
column per quarter hour, filling its box at any width, the hours across the top thinning out as it narrows):

- first, under the hours, "Open" (as Open needs and the Calendar's Staff lanes say it): each lesson with nobody to
  teach it a red filled bar ("✕ Cycling 2:15 PM"), then each shift still short of staff and each booking that needs a
  horse an orange one ("! Lodge shift 8:00 AM", `needs`), overlapping ones in lanes of their own, each opening Details
  with its Fix first number when it has one. Nothing open, no row.
- then a row per person (`people`, in that order; never a volunteer), its head in two lines (lane_head, Wave 23):
  their name (opening their schedule for the day, Someone's schedule, through person_token; their role and level in
  its hover text and spoken name) with the week's hours as a thin navy bar beside it, then one fact line: the hours
  in words to the quarter, never a decimal, and the most useful fact about their day ("36 of 40 h · On shift 8:00
  AM–2:30 PM · nothing assigned: open", "On call · free to cover", "Time off 1:00 PM–5:00 PM", else their usual
  hours); behind their bookings their shift as a pale band, on call as a dashed one and time off for part of the day
  as a grey block ("Time off", never a reason or the entry's own title).
- every booking a bar in its status's look (day_panel._bar_classes: red no instructor, orange needs people, a dashed
  outline for a conflict, dotted for a draft, muted for one they said they can't make) holding the longest of its
  words that fits: "✓ Archery 10:30 AM · ? Not confirmed", "✓ Archery 10:30 AM", "✓ Archery", "Archery", never a mark
  alone. CSS container queries on the bar's words pick the step (STEP_CSS: width buckets in characters), so nothing
  is ever cut; its title and aria-label keep every word. A bar too narrow for any of them shows its color and outline,
  and its words just after it when the room up to the next bar in its lane holds them (after_html). "✎" leads the
  words of a booking changed in Roundup.
- on today, a navy line at now (todo.now_for: Utah's clock).
- `pins` ({event id: n}, Fix first's numbers) put a small navy number at the start of that booking's bar; `only` (the
  chip filter's event ids) dims every other bar, which still opens Details.
- more than ROWS_SHOWN people (draw): the first ROWS_SHOWN rows (the caller puts the people on a booking with a problem
  first), then one line "4 more working today · Show" that draws the rest in place. Nothing scrolls inside the page.

Under the grid, in the same block: the volunteers as seats when the program's bookings ask for them ("Volunteers
today: 2 of 3", a dot a seat) or counted ("2 volunteers working"), never named; how many are on time off all day
(counted, never named or why); what each mark and band means is in Help, never a key line on the page. Every bar
opens Details
(ui.open_attr) and every name the person's schedule, so the page calls ui.board_clicks(PAGE) once, then
person_clicked(PAGE), and ends with ui.show_details(ctx, PAGE). Only a role that plans sees it (ui.plans_here), so a
staff member never opens a colleague's schedule. Nothing here writes.
"""
from __future__ import annotations

import html
import zlib
from dataclasses import replace
from datetime import date

import pandas as pd
import streamlit as st

from .. import assistant, icons, planning, readiness, rules, todo, ui
from . import answer, day_panel

NEEDS_HEAD = "Open"
NOT_CONFIRMED = "? Not confirmed"
CHANGED = ui.CHANGED_MARK
ROWS_SHOWN = 10     # more people than this: the rest fold under "N more working today · Show"
MORE = "_rb_td_more"  # {program and day: True}: the Team days whose folded rows are shown
PERSON_MARK = "rb-person:"  # a name's click carries this and the person's id and day, never a name
# Word steps: the narrowest bucket (in characters) that holds a step's words, each EM_PER_CHAR wide, plus PAD_EM to
# spare. A step longer than the widest bucket never shows (its words are in the bar's title and aria-label).
BUCKETS = (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 18, 20, 22, 26, 30, 35, 40, 48, 56)  # a step a character
# apart at the short end, so a program's word alone ("Archery") shows where its mark and word ("✓ Archery") can't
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
.rb-dp-lab.rb-td-lab { gap:.05rem; padding-top:.25rem; padding-bottom:.25rem; }
.rb-td-lab .rb-td-hbar { display:inline-flex; vertical-align:middle; margin-right:.3rem; font-size:.78rem; }
.rb-td-lab .rb-hrs-bar { width:1.8rem; }
.rb-td-line { color:var(--rb-muted); font-size:.82rem; line-height:1.3; }
/* The head's column holds the name and its one short line (lane_head): a lane is about 56 px. */
.rb-dp-box.rb-td-box { --rb-dp-lab:minmax(min-content, clamp(10rem, 24cqi, 13rem)); }
.rb-td-over { color:var(--rb-heading); font-weight:700; }
.rb-td-over .rb-ms { font-size:1em; vertical-align:-.12em; margin-right:.15em; }
/* A narrow bar's words just after it (after_html): shown by its own container query, never a control. */
.rb-td-af { align-self:center; min-width:0; overflow:hidden; padding:0 .15em; font-size:.75rem; font-weight:600;
  line-height:1.25; color:var(--rb-ink); z-index:3; pointer-events:none; container-type:inline-size; }
.rb-td-afs { display:none; white-space:nowrap; }
.rb-td-seats { display:inline-flex; flex-wrap:wrap; gap:.2rem; vertical-align:middle; margin:0 .3rem; }
.rb-td-seat { display:inline-block; width:.7rem; height:.7rem; border-radius:50%; border:1.5px solid var(--rb-heading); }
.rb-td-seat-on { background:var(--rb-heading); }
.rb-td-need { gap:.2rem; }
.rb-td-open { display:flex; flex-wrap:wrap; gap:.2rem .35rem; }
.rb-td-shift { background:var(--rb-today); border-top:1px solid var(--rb-border); border-bottom:1px solid var(--rb-border);
  align-self:stretch; margin:.2rem 0; z-index:1; pointer-events:none; }
.rb-td-oncall { border:1.5px dashed var(--rb-muted); border-radius:4px; align-self:stretch; margin:.2rem 0; z-index:1;
  pointer-events:none; }
.rb-td-off { display:flex; align-items:center; min-width:0; overflow:hidden; align-self:stretch; margin:.2rem 0;
  padding:0 .3em; border:1px solid var(--rb-muted); border-radius:4px; z-index:2; color:var(--rb-ink);
  background:color-mix(in srgb, var(--rb-muted) 24%, var(--rb-card)); font-size:.75rem; line-height:1.25; }
.rb-td-off.rb-td-asked { border-style:dotted; }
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
/* A still bar (Home's Open row): the same look, nothing to click. */
.rb-dp-bar.rb-td-still { cursor:default; }
.rb-td-now { align-self:stretch; justify-self:start; width:2px; margin-left:calc(var(--rb-at) - 1px);
  background:var(--rb-heading); z-index:1; pointer-events:none; }
"""


def _e(text) -> str:
    return day_panel._e(text)


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------
def named(ctx: ui.Context, event_id: str, title: str) -> str:
    """The booking's title as Home's pictures name it (readiness.named_title, "Archery · Morning Group"); `title`
    for a booking Roundup doesn't have (a stand-in)."""
    ev = ctx.by_id.get(event_id)
    return str(readiness.named_title(ev) or title) if ev is not None else str(title)


# A title's first words never end on one of these ("Board of Directors Lunch" shortens to "Board of Directors").
_NEVER_LAST = frozenset({"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with",
                         "&", "+", "-", "–", "—", "·"})


# The marks of a problem (no instructor, needs people, a conflict): a bar with one never drops it (Status colors:
# always an icon plus a word), so its short steps keep the mark ("⚠︎ Weekly", "⚠︎ Conflict"), never the bare title.
PROBLEM_MARKS = ("\u2715", "!", "\u26a0")


def word_steps(mark: str, title: str, time: str, tail: str = "") -> list[str]:
    """A bar's words, longest first, each once: "<mark> <title> <time> · <tail>", "<mark> <title> <time>",
    "<mark> <title>". A named title ("Archery · Morning Group") also gives its program's name alone ("<mark> Archery
    10:30 AM", "<mark> Archery"), so a short bar still says what it is, and last the program's word without its mark
    ("Archery": the bar's look and its spoken name keep the status). A title of three words or more with no program
    in it also gives its first words, whole, down to two ("Weekly Scheduling Meeting": "Weekly Scheduling"), as a
    Calendar card lets its title's last words go. A problem's mark (PROBLEM_MARKS) is never dropped: its bar's short
    steps are its status in words ("⚠︎ Conflict", the tail's first part) and its first words down to one, each led by
    the mark ("⚠︎ Weekly"), never the bare title. Never a mark alone (Wave 23, design 3.3): a bar too narrow for any
    words shows its color and outline, and its words just after it where the gap holds them (after_html), every word
    in its title and aria-label."""
    def join(*bits):
        return " ".join(b for b in bits if b)
    problem = any(m in mark for m in PROBLEM_MARKS)
    changed = title.startswith(f"{CHANGED} ")
    rest = title[len(CHANGED) + 1:] if changed else title
    short = join(CHANGED if changed else "", rest.split(" · ")[0]) if " · " in rest else ""
    steps = [join(mark, title, time) + (f" · {tail}" if tail else ""), join(mark, title, time), join(mark, title)]
    if short:
        steps += [join(mark, short, time), join(mark, short)]
    words_ = (short or rest).split() if problem else rest.split()
    if (problem or not short) and len(words_) > (1 if problem else 2):
        for n in range(len(words_) - 1, 0 if problem else 1, -1):
            if words_[n - 1].lower().strip(",:;") in _NEVER_LAST:
                continue  # never "Board of"
            part = join(CHANGED if changed and not short else "", " ".join(words_[:n]).rstrip(" ·-–—,:;("))
            steps += [join(mark, part)] + ([] if problem else [part])
    if problem and tail:
        steps.append(join(mark, tail.split(", ")[0]))
    word = short or join(CHANGED if changed else "", rest)
    if mark and word and not problem:
        steps.append(word)
    found = [s for s in dict.fromkeys(s.strip() for s in steps) if s and s != mark.strip()]
    return sorted(found, key=chars, reverse=True)  # a stable sort: the longest that fits shows


def _step_spans(steps: list[str]) -> str:
    """Every step as a span, the CSS showing the longest that fits its box ("✎" in navy)."""
    out = []
    for s, cls in zip(steps, step_classes(steps)):
        text = html.escape(s).replace(CHANGED, f'<span class="rb-td-chg">{CHANGED}</span>')
        out.append(f'<span class="{cls}">{text}</span>')
    return "".join(out)


def steps_html(steps: list[str]) -> str:
    """The words box of a bar or block: every step, the CSS showing the longest that fits ("✎" in navy)."""
    return f'<span class="rb-td-w" aria-hidden="true">{_step_spans(steps)}</span>'


# Just after a bar too narrow for any of its words: its words in the empty time up to the next bar in its lane (or a
# time-off block on its row, or the day's end), as the day timeline names a short bar (ui.label_steps' `after`).
AFTER_PAD_EM = 0.15  # the words' room from the bar's end, and from what comes next (.rb-td-af's padding)
BAR_EXTRA_EM = 0.5   # a bar's own padding around its words box (its 5 px of border left out: when in doubt, neither)
PIN_EXTRA_EM = 1.285  # a pin's room in a bar (its number and the gap after it)


def room_end(cols: tuple[int, int], lane_spans: list[tuple[int, int]], blocks: list[tuple[int, int]], n: int) -> int:
    """The grid line where the room after a bar (its (first, last) grid lines) ends: the next bar in its lane
    (`lane_spans`), a time-off block on its row (`blocks`), or the grid's end; its own end when a block covers it."""
    end = cols[1]
    if any(a < end < b for a, b in blocks):
        return end
    stops = [a for a, _ in lane_spans if a >= end] + [a for a, _ in blocks if a >= end]
    return min(stops, default=n + 2)


def after_html(steps: list[str], cols: tuple[int, int], row: int, stop: int, pinned: bool,
               css: list[str] | None) -> str:
    """The words just after a bar, a grid item of their own from the bar's end to `stop`: shown only while the bar is
    too narrow for its shortest words (a container query worked out from the two widths, added to `css`), then the
    longest of its words that fits there. Never a control: the bar opens Details, and its aria-label says it all."""
    span, gap = cols[1] - cols[0], stop - cols[1]
    if not steps or gap <= 0 or span <= 0 or css is None:
        return ""
    k = bucket(steps[-1])
    inside = room_em(k) if k else 1e6  # the bar's shortest words never fit inside: always after, where they fit
    extra = BAR_EXTRA_EM + (PIN_EXTRA_EM if pinned else 0.0)
    most = round(gap * (inside + extra) / span - 2 * AFTER_PAD_EM, 2)
    if most <= 0:
        return ""
    uid = f"{zlib.crc32(f'{row}|{cols}|{stop}|{steps[0]}'.encode()):08x}"
    css.append(f"@container (max-width: {min(most, 9999)}em) {{ .rb-td-afs.rb-td-af-{uid} {{ display:block; }} }}")
    return (f'<div class="rb-td-af" style="grid-row:{row};grid-column:{cols[1]} / {stop}" aria-hidden="true">'
            f'<span class="rb-td-afs rb-td-af-{uid}">{_step_spans(steps)}</span></div>')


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


def _clock(t) -> str:
    """A time short, for a lane head: '8', '2:30' (the grid's hour axis beside it says morning or afternoon)."""
    hour = t.hour % 12 or 12
    return f"{hour}" if t.minute == 0 else f"{hour}:{t.minute:02d}"


def short_fact(row: assistant.Row) -> str:
    """fact() short enough for one line in a lane head (Wave 23 recheck: the head is the name and one line): the shift's
    times ('8–2:30'), 'On call', part-day time off ('Off 1–5'), 'Time off', or nothing (usual hours stay in the head's
    spoken words). The Open row and the empty shift band say what 'nothing assigned' said. Never a reason."""
    shifts = assistant.shifts(row)
    if shifts:
        joined: list[list] = []
        for b in sorted(shifts, key=lambda b: (b.start, b.end)):
            if joined and b.start <= joined[-1][1]:
                joined[-1][1] = max(joined[-1][1], b.end)
            else:
                joined.append([b.start, b.end])
        return ", ".join(f"{_clock(a)}\u2013{_clock(b)}" for a, b in joined)
    if assistant.on_call(row):
        return "On call"
    spans = sorted([*row.off, *row.asked], key=lambda s: (s.start, s.end))
    part = [s for s in spans if not s.all_day]
    if part:
        return ", ".join(f"{'Asked off' if s.asked else 'Off'} {_clock(s.start)}\u2013{_clock(s.end)}" for s in part)
    if spans:
        return assistant.OFF if any(not s.asked for s in spans) else assistant.ASKED
    return ""


def _now(ctx: ui.Context, day: date) -> pd.Timestamp | None:
    """Now, on the day shown when it is today (Utah's clock, todo.now_for); None on any other day."""
    today = ui.today(ctx)
    if day != today:
        return None
    now = pd.Timestamp(todo.now_for(ctx.snap.mode, today))
    now = now.tz_localize(None) if now.tzinfo is not None else now
    return now if now.date() == day else None


def _h(x: float) -> str:
    """Hours to the quarter, never a decimal: 22, 22½, 8¾ (myday's numbers, as a staff member's Home says them)."""
    from .. import myday
    return myday._quarters(float(x or 0.0))


def week_when(day: date, today: date) -> str:
    """'this week', or 'in the week of Mon Dec 28' when `day` isn't in `today`'s week (Utah's), as
    assistant.week_line and fixes.why_line name it."""
    monday = rules.week_start(day)
    return "this week" if rules.week_start(today) == monday else f"in the week of {monday:%a %b} {monday.day}"


def hours_words(hours: float, limit: float | None, when: str = "this week") -> tuple[str, str]:
    """(what the bar says beside it, what it says aloud): ('22 of 41 h this week', '22 of 41 hours this week'); over
    the limit ('44 of 41 h this week · Over by 3 h', '... over by 3 hours'); with no limit ('22 h this week', ...).
    `when` names the week (week_when): '22 of 41 h in the week of Mon Dec 28'."""
    h = float(hours or 0.0)
    if limit:
        over = h - float(limit)
        shown = f"{_h(h)} of {_h(limit)} h {when}"
        said = f"{_h(h)} of {_h(limit)} hours {when}"
        if over > 0.05:
            return f"{shown} · Over by {_h(over)} h", f"{said}, over by {_h(over)} hours"
        return shown, said
    return f"{_h(h)} h {when}", f"{_h(h)} {'hour' if _h(h) == '1' else 'hours'} {when}"


def hours_html(hours: float, limit: float | None, when: str = "this week") -> str:
    """A person's week as a thin navy bar with its words beside it ('22 of 41 h this week'), never the color alone;
    over the limit a navy clock and 'Over by 3 h', never red. With no limit, the words alone. HTML."""
    shown, said = hours_words(hours, limit, when)
    bar = _bar_only(hours, limit)
    over = bool(limit) and float(hours or 0.0) - float(limit) > 0.05
    clock = icons.icon("time") if over else ""
    return (f'<span class="rb-hrs{" rb-hrs-over" if over else ""}" role="img" aria-label="{html.escape(said, quote=True)}">'
            f'{bar}<span class="rb-hrs-w" aria-hidden="true">{clock}{html.escape(ui.keep_together(shown))}</span></span>')


def _bar_only(hours: float, limit: float | None) -> str:
    """The week's hours as a thin navy bar, filled as far as the hours go toward the limit ('' with no limit)."""
    if not limit:
        return ""
    share = max(0.0, min(1.0, float(hours or 0.0) / float(limit))) * 100
    return (f'<span class="rb-hrs-bar" aria-hidden="true"><span class="rb-hrs-fill" style="width:{share:.0f}%">'
            '</span></span>')


def lane_hours(hours: float, limit: float | None, when: str = "this week") -> str:
    """A lane head's hours, short, for its one fact line: '36 of 40 h', '44 of 41 h, over by 3 h', '22 h' with no
    limit; another week says which ('8¾ of 41 h in the week of Mon Dec 28')."""
    h = float(hours or 0.0)
    words = f"{_h(h)} of {_h(limit)} h" if limit else f"{_h(h)} h"
    if limit and h - float(limit) > 0.05:
        words += f", over by {_h(h - float(limit))} h"
    return words if when == "this week" else f"{words} {when}"


def lane_hours_html(hours: float, limit: float | None) -> str:
    """The lane head's hours bar at the start of its fact line: the bar alone, a picture of the words beside it
    (which a screen reader hears, so it skips the bar); with no limit, nothing. HTML."""
    bar = _bar_only(hours, limit)
    if not bar:
        return ""
    over = float(hours or 0.0) - float(limit) > 0.05
    return f'<span class="rb-hrs rb-td-hbar{" rb-hrs-over" if over else ""}" aria-hidden="true">{bar}</span>'


HOURS_CSS = """
.rb-hrs { display:inline-flex; align-items:center; gap:.35rem; flex-wrap:wrap; max-width:100%; font-size:.82rem;
  color:var(--rb-muted); line-height:1.3; }
.rb-hrs-bar { flex:none; display:inline-block; width:3.2rem; height:.4rem; border-radius:.2rem;
  border:1px solid var(--rb-heading); background:var(--rb-card); overflow:hidden; }
.rb-hrs-fill { display:block; height:100%; background:var(--rb-heading); }
.rb-hrs-w { white-space:normal; }
.rb-hrs-over .rb-hrs-w { color:var(--rb-heading); font-weight:700; }
.rb-hrs-w .rb-ms { font-size:1em; vertical-align:-.12em; margin-right:.15em; }
"""


def now_words(now: pd.Timestamp) -> str:
    """'Now, 10:43 AM'."""
    return f"Now, {rules.fmt_time(now)}"


# ---------------------------------------------------------------------------
# A name opens the person's schedule for the day (Someone's schedule)
# ---------------------------------------------------------------------------
def person_token(staff_id, day: date) -> str:
    """The id a name carries into the page (ui.open_attr) in place of booking ids: a click on it comes back through
    ui.board_clicks and person_clicked opens Someone's schedule on that person and day. A staff id and a date, never
    a name. Home's Who's working uses the same one."""
    return f"{PERSON_MARK}{staff_id}|{pd.Timestamp(day).date().isoformat()}"


def person_of(token) -> tuple[str, str] | None:
    """(staff id, day iso) from a person_token, or None for anything else."""
    text = str(token or "")
    if not text.startswith(PERSON_MARK) or "|" not in text:
        return None
    sid, _, iso = text.removeprefix(PERSON_MARK).rpartition("|")
    return (sid, iso) if sid and iso else None


def person_clicked(page: str) -> bool:
    """After ui.board_clicks(page): a name's click (person_token) opens Someone's schedule (/my?person=&day=&span=day)
    for a role that plans, never Details. "View as" goes along in the address (as=, sign-in off), so it carries over.
    True when it switched."""
    d = st.session_state.get("_rb_dialog")
    ids = list(d.get("ids") or []) if isinstance(d, dict) and d.get("page") == page else []
    found = person_of(ids[0]) if ids else None
    if found is None:
        return False
    st.session_state.pop("_rb_dialog", None)  # never Details
    target = ui.PAGES.get("my")
    if target is None:
        return False
    sid, iso = found
    query = {"person": sid, "day": iso, "span": "day"}
    from .. import auth
    role = str(st.session_state.get("view_role") or "")
    if auth.auth_mode() != auth.AZURE and role and ui.role_slug(role):
        query["as"] = ui.role_slug(role)
    st.switch_page(target, query_params=query)
    return True


def role_line(ctx: ui.Context, staff_id: str) -> str:
    """'Instructor · Level 3', 'Group facilitator', 'Intern': the staff list's role and the level on file."""
    staff = ctx.snap.staff
    if staff is None or staff.empty:
        return ""
    found = staff.loc[staff["staff_id"].astype(str) == str(staff_id), "role"]
    role = str(found.iloc[0]) if not found.empty else ""
    if not role:
        return ""
    level = str(ctx.levels.get(str(staff_id), "") or "") if role == "instructor" else ""
    words = role[:1].upper() + role[1:]
    return f"{words} · {level}" if level else words


def week_hours(ctx: ui.Context, staff_id: str, day: date) -> tuple[float, float | None]:
    """(hours this week, their weekly limit or None), as assistant.week_line counts them."""
    try:
        w = assistant.week_numbers(ctx.snap.events, ctx.snap.staff, ctx.plans, staff_id, day)
    except Exception:  # noqa: BLE001 - someone Roundup can't count: no bar
        return 0.0, None
    return float(w.hours or 0.0), (float(w.limit) if w.limit is not None else None)


# ---------------------------------------------------------------------------
# Bars
# ---------------------------------------------------------------------------
def _unconfirmed(ctx: ui.Context, b: assistant.Block, staff_id: str, now) -> bool:
    """A published booking still to come that the person hasn't confirmed yet (answer.answerable, no answer)."""
    ev = ctx.by_id.get(b.event_id)
    if ev is None or getattr(ctx, "plans", None) is None or b.draft:
        return False
    return answer.answerable(ev, now) and planning.answer_for(ctx.plans, b.event_id, staff_id) == ""


def _bar(cls: list[str], at: str, attr: str, steps: list[str], label: str, pin: int | None,
         button: bool = True) -> str:
    """A bar: a button that opens its booking in Details; with `button` False (Home's Open row, whose fix is in Needs
    you today) a still picture of the same words and look, its pin number the way to its fix, and no control."""
    pin_html = f'<span class="rb-td-pin" aria-hidden="true">{int(pin)}</span>' if pin else ""
    label = f"{label}, Needs you today {int(pin)}" if pin else label
    safe = html.escape(label, quote=True)
    if not button:
        return (f'<div class="{" ".join([*cls, "rb-td-still"])}"{at} role="img" aria-label="{safe}" title="{safe}">'
                f'{pin_html}{steps_html(steps)}</div>')
    return (f'<button type="button" class="{" ".join(cls)}"{at}{attr} aria-label="{safe}" title="{safe}">'
            f'{pin_html}{steps_html(steps)}</button>')


def lane_bar(ctx: ui.Context, b: assistant.Block, cant: bool, staff_id: str, *, at: str, heading: str, now,
             pin: int | None = None, dim: bool = False, after: tuple | None = None, css: list | None = None) -> str:
    """A booking on a person's lane: its status's look, the longest of its words that fits, and every word in its
    title and aria-label. `after` ((first, last) grid lines, grid row, where its room ends): its words just after it
    when it is too narrow for any (after_html, its rule added to `css`)."""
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
    return (_bar(cls, at, ui.open_attr([b.event_id], f"{b.title} · {heading}"), steps, words, pin)
            + (after_html(steps, after[0], after[1], after[2], bool(pin), css) if after else ""))


def need_bar(ctx: ui.Context, ev: dict, *, at: str, heading: str, pin: int | None = None, dim: bool = False,
             button: bool = True, after: tuple | None = None, css: list | None = None) -> str:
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
    return (_bar(cls, at, ui.open_attr([eid], f"{ev.get('title') or ''} · {heading}"), steps, words, pin, button)
            + (after_html(steps, after[0], after[1], after[2], bool(pin), css) if after else ""))


OPEN_WORDS = {"staff": "Needs staff", "horse": "Needs a horse", "instructor": readiness.WORDS[readiness.NO_INSTRUCTOR]}


def open_bar(ctx: ui.Context, ev: dict, kind: str, *, at: str, heading: str, pin: int | None = None,
             dim: bool = False, button: bool = True, after: tuple | None = None, css: list | None = None) -> str:
    """A shift still short of staff, or a booking that needs a horse, in the Open row: orange, "! Lodge shift 8:00
    AM"; its title and aria-label "! Needs staff: Lodge shift, 8:00 AM–2:00 PM"."""
    eid = str(ev["event_id"])
    title = named(ctx, eid, str(ev.get("title") or ""))
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    conflict = eid in ctx.conflict_ids
    draft = planning.is_draft(ev)
    icon = readiness.ICONS[readiness.NEEDS]
    steps = word_steps(icon, title, rules.fmt_time(start), "Conflict" if conflict else "")
    words = f"{icon} {OPEN_WORDS.get(kind, 'Needs people')}: {title}, {rules.fmt_range(start, end)}"
    words += (", Conflict" if conflict else "") + (", Draft" if draft else "")
    cls = ["rb-dp-bar", f"rb-cal-{assistant._cal(ev)}", "rb-st-needs", "rb-td-bar",
           *(["rb-dp-conflict"] if conflict else []), *(["rb-dp-draft"] if draft else []),
           *(["rb-td-dim"] if dim else [])]
    return (_bar(cls, at, ui.open_attr([eid], f"{ev.get('title') or ''} · {heading}"), steps, words, pin, button)
            + (after_html(steps, after[0], after[1], after[2], bool(pin), css) if after else ""))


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


def open_sub(placed: list) -> str:
    """The Open row's words under its name: '1 needs an instructor', '1 needs an instructor · 2 need people'."""
    return " · ".join(words for _, words in _open_parts(placed))


def _open_parts(placed: list) -> list[tuple[str, str]]:
    """(the look, the words) of each part of the Open row's line: lessons nobody teaches (✕), then other needs (!)."""
    teach = sum(1 for _, kind, _ in placed if kind == "instructor")
    other = len(placed) - teach
    parts = []
    if teach:
        parts.append(("no_instructor", f"{teach} need{'s' if teach == 1 else ''} an instructor"))
    if other:
        parts.append(("needs", f"{other} need{'s' if other == 1 else ''} people"))
    return parts


def open_sub_html(placed: list) -> str:
    """open_sub with each part's mark in its look: '✕ 1 needs an instructor', '! 2 need people'."""
    marks = {"no_instructor": readiness.ICONS[readiness.NO_INSTRUCTOR], "needs": readiness.ICONS[readiness.NEEDS]}
    return "".join(f'<span class="rb-st rb-st-{look}"><span aria-hidden="true">{marks[look]}</span>{ui.NBSP}'
                   f'{_e(words)}</span>' for look, words in _open_parts(placed))


def _need_row(ctx: ui.Context, lessons: list[dict], day: date, lo: int, n: int, r: int, body: list[str], *,
              only: frozenset, pins: dict, needs: list[dict] | None = None, fix_buttons: bool = True,
              css: list | None = None) -> int:
    """The Open row: "Open" and how many, each lesson nobody teaches a red bar first, then each shift short of staff
    and each horse need an orange one. Returns the next row."""
    heading = day_panel._day_words(day)
    first = [(ev, "instructor") for ev in lessons]
    seen = {str(ev["event_id"]) for ev, _ in first}
    rest = [(nd["ev"], nd["kind"]) for nd in (needs or []) if nd.get("ev") is not None
            and str(nd["ev"]["event_id"]) not in seen]
    placed = [(ev, kind, day_panel.place(ev["start"], ev["end"], day, lo, n)) for ev, kind in [*first, *rest]]
    placed = [(ev, kind, at) for ev, kind, at in placed if at]
    if not placed:
        return r
    lane, lanes = day_panel._lanes([at for _, _, at in placed])
    body.append(f'<div class="rb-dp-lab rb-td-need"{day_panel._at(r, "1", lanes)}>'
                f'<span class="rb-dp-t">{NEEDS_HEAD}</span>'
                f'<span class="rb-dp-sub rb-td-open">{open_sub_html(placed)}</span></div>'
                f'<div class="rb-dp-track"{day_panel._at(r, "2 / -1", lanes)}></div>')
    for (ev, kind, at), ln in zip(placed, lane):
        eid = str(ev["event_id"])
        where, pin, dim = day_panel._at(r + ln, at), pins.get(eid), bool(only) and eid not in only
        mine = [a for (_, _, a), l2 in zip(placed, lane) if l2 == ln]
        after = (at, r + ln, room_end(at, mine, [], n))
        body.append(need_bar(ctx, ev, at=where, heading=heading, pin=pin, dim=dim, button=fix_buttons, after=after,
                             css=css)
                    if kind == "instructor" else
                    open_bar(ctx, ev, kind, at=where, heading=heading, pin=pin, dim=dim, button=fix_buttons,
                             after=after, css=css))
    return r + lanes


def lane_head(ctx: ui.Context, row: assistant.Row, day: date, heading: str) -> str:
    """A lane's head in two lines (Wave 23): the name (opening their schedule; their role and level in its hover text
    and spoken name), then one short line led by their week's hours bar, "▬ 36/40 h · 8–2:30" (lane_hours_short, then
    short_fact), kept to one line so a lane is about 56 px; its full words ("36 of 40 hours this week · On shift 8:00
    AM–2:30 PM · nothing assigned: open") are its hover text and what a screen reader hears. Over the limit a navy
    clock, never red. HTML."""
    name = ui.name_or_someone(ctx, row.staff_id, short=False)
    role = role_line(ctx, row.staff_id)
    tip = " · ".join(x for x in (name, role) if x)
    said = f"{name}" + (f", {role}" if role else "") + f": their schedule, {heading}"
    who = (f'<button type="button" class="rb-who" title="{html.escape(tip, quote=True)}" '
           f'aria-label="{html.escape(said, quote=True)}"'
           f'{ui.open_attr([person_token(row.staff_id, day)], f"{name} · {heading}")}>{_e(name)}</button>')
    hours, limit = week_hours(ctx, row.staff_id, day)
    when = week_when(day, ui.today(ctx))
    over = bool(limit) and float(hours or 0.0) - float(limit) > 0.05
    clock = icons.icon("time") if over else ""
    full = " · ".join(x for x in (hours_words(hours, limit, when)[1], fact(row)) if x)
    brief = short_fact(row)
    line = (f'<span class="rb-td-hw{" rb-td-over" if over else ""}">{clock}{_e(lane_hours_short(hours, limit))}</span>'
            + (f' · <span class="rb-td-fact">{_e(brief)}</span>' if brief else ""))
    return (f'{who}<span class="rb-td-line" title="{html.escape(full, quote=True)}">{lane_hours_html(hours, limit)}'
            f'<span aria-hidden="true">{line}</span><span class="rb-sr">{_e(full)}</span></span>')


def lane_hours_short(hours: float, limit: float | None) -> str:
    """A lane head's hours in one short line: '36/40 h', '22 h' with no limit (the week and any overage are in its
    hover text and spoken words, hours_words)."""
    h = float(hours or 0.0)
    return f"{_h(h)}/{_h(limit)} h" if limit else f"{_h(h)} h"


def _person_row(ctx: ui.Context, row: assistant.Row, day: date, lo: int, n: int, r: int, body: list[str], *,
                only: frozenset, pins: dict, now, css: list | None = None) -> int:
    """One person's lane(s): name and fact, their shift, on call and time off behind, their bookings as bars (each
    too narrow for its words naming itself just after it, where the room holds them)."""
    heading = day_panel._day_words(day)
    name = ui.name_or_someone(ctx, row.staff_id, short=False)
    progs = [(b, False) for b in row.blocks if not b.shift and b.event_type != assistant.ON_CALL]
    progs += [(b, True) for b in row.cant]
    placed = [(b, cant, day_panel.place(b.start, b.end, day, lo, n)) for b, cant in progs]
    placed = [(b, cant, at) for b, cant, at in placed if at]
    lane, lanes = day_panel._lanes([at for _, _, at in placed])
    body.append(f'<div class="rb-dp-lab rb-td-lab"{day_panel._at(r, "1", lanes)}>{lane_head(ctx, row, day, heading)}'
                f'</div><div class="rb-dp-track"{day_panel._at(r, "2 / -1", lanes)}></div>')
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
    offs = [a for a in (day_panel.place(x.start, x.end, day, lo, n) for x in [*row.off, *row.asked]) if a]
    for (b, cant, at), ln in zip(placed, lane):
        mine = [a for (_, _, a), l2 in zip(placed, lane) if l2 == ln]
        body.append(lane_bar(ctx, b, cant, row.staff_id, at=day_panel._at(r + ln, at), heading=heading, now=now,
                             pin=pins.get(b.event_id), dim=bool(only) and b.event_id not in only,
                             after=(at, r + ln, room_end(at, mine, offs, n)), css=css))
    return r + lanes


def seats_html(have: int, need: int, when: str = "today") -> str:
    """'Volunteers today: 2 of 3' ('Volunteers that day: …' on another day) with a dot a seat (filled navy when someone
    is on it), never a name; at most 24 dots, the words say the number. HTML."""
    from .. import seats as seats_mod
    words = seats_mod.seats_words(have, need)
    dots = "".join(f'<span class="rb-td-seat{" rb-td-seat-on" if i < have else ""}"></span>'
                   for i in range(min(need, 24)))
    return (f'Volunteers {_e(when)}:<span class="rb-td-seats" aria-hidden="true">{dots}</span>'
            f'<span class="rb-sr">{_e(seats_mod.seats_label(have, need))}, </span>{_e(words)}')


def volunteer_line(volunteers: int, seats: tuple[int, int] | None, when: str = "today") -> str:
    """The volunteers under the grid: seats when the program's bookings ask for volunteers, else '2 volunteers
    working' ('' with none). HTML; counted, never named."""
    if seats and int(seats[1] or 0) > 0:
        return seats_html(int(seats[0] or 0), int(seats[1]), when)
    return _e(f"{volunteers} volunteer{'' if volunteers == 1 else 's'} working") if volunteers else ""


def off_words(n: int) -> str:
    """"1 on time off", "2 on time off"; none, nothing."""
    return f"{n} on time off" if n else ""


def empty_words(program: str, day: date) -> str:
    return f"Nobody on the {program} staff has time on the shared calendars on {day:%a %b} {day.day}."


def _parts(ctx: ui.Context, day: date, *, program: str, people: list[str], volunteers: int, lessons: list[dict],
           off: int, only: frozenset = frozenset(), pins: dict | None = None, needs: list[dict] | None = None,
           seats: tuple[int, int] | None = None, fix_buttons: bool = True,
           css: list | None = None) -> tuple[str, str, int]:
    """(the grid or what's empty, the lines under it, the grid's quarter-hour columns; 0 with no grid). `css` collects
    the rules that show a narrow bar's words just after it (after_html)."""
    only, pins = frozenset(str(i) for i in (only or ())), {str(k): v for k, v in (pins or {}).items()}
    rows = assistant.day_rows(ctx.snap.events, ctx.snap.staff, ctx.plans, day, people)
    lessons = [ev for ev in (lessons or []) if ev is not None]
    needs = [nd for nd in (needs or []) if nd.get("ev") is not None]
    now = _now(ctx, day)
    check_now = pd.Timestamp(todo.now_for(ctx.snap.mode, ui.today(ctx)))  # what is still to come
    grid, foot, n = [], [], 0
    shown_now = None
    if rows or lessons or needs:
        lo, hi = _hours(rows, [*lessons, *(nd["ev"] for nd in needs)], day)
        n = (hi - lo) * 4
        body, r = [], 2
        r = _need_row(ctx, lessons, day, lo, n, r, body, only=only, pins=pins, needs=needs, fix_buttons=fix_buttons,
                      css=css)
        for row in rows:
            r = _person_row(ctx, row, day, lo, n, r, body, only=only, pins=pins, now=check_now, css=css)
        total = max(r - 1, 1)
        if now is not None and total > 1:
            minutes = (now - (pd.Timestamp(day) + pd.Timedelta(hours=lo))).total_seconds() / 60
            if 0 <= minutes < n * day_panel.QUARTER:
                col = int(minutes // day_panel.QUARTER) + 2
                share = (minutes % day_panel.QUARTER) / day_panel.QUARTER * 100
                words = html.escape(now_words(now), quote=True)
                body.append(f'<div class="rb-td-now" style="grid-row:2 / {total + 1};grid-column:{col} / {col + 1};'
                            f'--rb-at:{share:.1f}%" role="img" aria-label="{words}" title="{words}"></div>')
                shown_now = now
        label = f"The {program} team's day, {day_panel._day_words(day)}"
        grid.append(day_panel._grid(n, total, label, day_panel._ruler(lo, hi, total) + "".join(body), "rb-td-box"))
        if not rows:
            grid.append(f'<p class="rb-dp-empty">{_e(empty_words(program, day))}</p>')
    else:
        words = " ".join(x for x in (empty_words(program, day), assistant.volunteers_line(volunteers)) if x)
        grid.append(f"<div class='rb-empty-state'>{icons.icon('people')}<span>{_e(words)}</span></div>")
    if n and (line := volunteer_line(volunteers, seats, "today" if day == ui.today(ctx) else "that day")):
        foot.append(f'<p class="rb-dp-foot">{icons.icon("info")}<span>{line}</span></p>')
    if off:
        foot.append(f"<p class='rb-pline rb-muted rb-team-off'>{icons.icon('unavailable')} {_e(off_words(off))}</p>")
    return "".join(grid), "".join(foot), n


def html_of(ctx: ui.Context, day: date, *, program: str, people: list[str], volunteers: int, lessons: list[dict],
            off: int, only: frozenset = frozenset(), pins: dict | None = None, needs: list[dict] | None = None,
            seats: tuple[int, int] | None = None, fix_buttons: bool = True) -> tuple[str, int]:
    """(the Team day as one HTML block, the grid's quarter-hour columns; 0 with no grid). ("", 0) for a role that
    doesn't plan. `needs`: the day's other open needs for the Open row ({"ev", "kind": "staff" or "horse"}); `seats`:
    (volunteers on, volunteer seats) when the program's bookings ask for volunteers."""
    if not ui.plans_here(ctx):
        return "", 0
    grid, foot, n = _parts(ctx, day, program=program, people=people, volunteers=volunteers, lessons=lessons, off=off,
                           only=only, pins=pins, needs=needs, seats=seats, fix_buttons=fix_buttons)
    return grid + foot, n


def more_words(n: int, when: str = "today") -> str:
    """'4 more working today · Show' ('4 more working that day · Show' on another day)."""
    return f"{n} more working {when} · Show"


def _more_key(key: str, program: str, day: date) -> str:
    return f"{key}|{program}|{pd.Timestamp(day).date().isoformat()}"


def _show_more(tag: str, on: bool) -> None:
    st.session_state.setdefault(MORE, {})[tag] = on


def folded(people: list[str], shown_all: bool) -> tuple[list[str], int]:
    """(the people drawn, how many more fold under 'N more working today · Show'): the first ROWS_SHOWN unless the
    rest were asked for."""
    people = list(people)
    if shown_all or len(people) <= ROWS_SHOWN:
        return people, 0
    return people[:ROWS_SHOWN], len(people) - ROWS_SHOWN


def draw(ctx: ui.Context, day: date, *, program: str, people: list[str], volunteers: int, lessons: list[dict],
         off: int, only: frozenset = frozenset(), pins: dict | None = None, key: str = "home",
         needs: list[dict] | None = None, seats: tuple[int, int] | None = None, fix_buttons: bool = True) -> None:
    """Draw the program's Team day as one block: the caller holds it in its own box (home.DAY_BOX). More than
    ROWS_SHOWN people: the first ROWS_SHOWN, then "N more working today · Show" (a quiet button, kept for this program
    and day in the session) that draws the rest in place. Nothing for a role that doesn't plan. Call
    ui.board_clicks(PAGE) once on the page, then person_clicked(PAGE) and ui.show_details(ctx, PAGE): every bar opens
    in Details and every name the person's schedule. `fix_buttons` False (Home, whose Needs you today holds the
    fixes): the Open row's bars are still pictures with their pin numbers, never a second way to fix them."""
    if not ui.plans_here(ctx):
        return
    tag = _more_key(key, program, day)
    shown_all = bool((st.session_state.get(MORE) or {}).get(tag))
    drawn, more = folded(people, shown_all)
    after: list[str] = []
    grid, foot, n = _parts(ctx, day, program=program, people=drawn, volunteers=volunteers, lessons=lessons, off=off,
                           only=only, pins=pins, needs=needs, seats=seats, fix_buttons=fix_buttons, css=after)
    css = (day_panel.CSS + (day_panel._cols_css(n) if n else "") + CSS + STEP_CSS + HOURS_CSS
           + "\n".join(dict.fromkeys(after)))
    st.html(f"<style>{css}</style>")
    k = f"td_more_{day_panel._key(key)}"
    fewer = shown_all and len(people) > ROWS_SHOWN
    box = f'<div class="rb-td rb-td-{day_panel._key(key)}">'
    if not (more or fewer):  # one block: the grid and the lines under it
        st.markdown(f"{box}{grid}{foot}</div>", unsafe_allow_html=True)
        return
    st.markdown(f"{box}{grid}</div>", unsafe_allow_html=True)
    if more:
        when = "today" if day == ui.today(ctx) else "that day"
        st.button(more_words(more, when), key=k, type="tertiary", icon=":material/expand_more:", on_click=_show_more,
                  args=(tag, True))
        ui.name_button(k, f"Show {more} more people working {when}")
    else:
        st.button("Show fewer", key=k, type="tertiary", icon=":material/expand_less:", on_click=_show_more,
                  args=(tag, False))
    if foot:
        st.markdown(f"{box}{foot}</div>", unsafe_allow_html=True)
