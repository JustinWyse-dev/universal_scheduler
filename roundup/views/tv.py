"""The TV boards. `?board=ski-tv`: Ski & Snowboard, on the screen upstairs. `?board=tv`: every program
(or `&programs=equestrian,rec`), for the lobby. "View as: Display (TV board)": every program, or the
ones picked under My programs.

Built for a 1920x1080 screen read from 4-5 m: body text at least 32px, no menus, nothing to click. It
pages through the day on a timer (C.TV_PAGE_SECONDS); with reduce motion on (the app setting,
`&motion=reduce` in the address, or the device's own setting) it steps from page to page instead of
scrolling. It is live: the clock is Utah time, and the schedule (with Roundup's published plans) reloads
every C.TV_REFRESH_SECONDS without reloading the page, so a change made in Roundup reaches the wall within
seconds; "Live · refreshed 4:25:30 PM" under the clock changes at every reload. A banner says when the data
behind it is older than C.TV_STALE_MINUTES (real data only). Along the bottom, "Shifts to pick up": what
still needs an instructor, staff or volunteers in the coming days (roundup/tv.open_shifts); one a program
manager offered in Roundup says "Offered on Home" (the people asked pick it up there), and leaves the band
once someone takes it.

What may appear (see roundup/tv.py): instructor names, rider initials, head counts and horse names only;
in the shifts band, only what a booking is and what it still needs, counted.
"""
from __future__ import annotations

import html
from datetime import datetime

import streamlit as st

from .. import config as C
from .. import data, offers, rules, theme, tv, ui

PAGE = "tv"
TITLE = "Ski & Snowboard"
EVERY = "Every program"
COLUMNS = ("Time", "Lesson", "Instructor", "Who", "Where")


# ---------------------------------------------------------------------------
# Time on the board
# ---------------------------------------------------------------------------
def board_now(mode: str, asked_day=None) -> datetime:
    """The time in Utah, live. Sample data asked for a set day (`&day=`, for a demo or a test): a demo
    clock on that day that starts at C.TV_SAMPLE_START when the board opens and runs in real time."""
    real = data.mountain_now()
    if mode == "real" or asked_day is None:
        return real
    start = st.session_state.setdefault("_tv_demo_start", real)
    return datetime.combine(asked_day, C.TV_SAMPLE_START) + (real - start)


# ---------------------------------------------------------------------------
# The board as HTML (one block, so the clock and the pages can run in the browser)
# ---------------------------------------------------------------------------
# The status red for a missing instructor (roundup/theme.py, light theme: white text on it), and the
# "needs people" orange as the dark theme draws it (the board is navy).
RED = theme.STATUS_COLORS["light"][theme.NO_INSTRUCTOR]["fill"]
NEEDS_MARK = theme.STATUS_COLORS["dark"][theme.NEEDS]["mark"]
NEEDS_EDGE = theme.STATUS_COLORS["dark"][theme.NEEDS]["border"]
NEEDS_INK = theme.STATUS_COLORS["light"][theme.NEEDS]["text"]
NEEDS_FILL = theme.STATUS_COLORS["light"][theme.NEEDS]["fill"]
NEEDS_LINE = theme.STATUS_COLORS["light"][theme.NEEDS]["border"]
# What the "Shifts to pick up" band asks people to do.
SHIFTS_HOW = "Can you help? Pick it up on your Roundup Home page, or tell a program manager."
# On a shift a program manager offered in Roundup (the people asked see "Pick it up" on Home).
OFFERED = "Offered on Home"


def _e(text) -> str:
    return html.escape(str(text), quote=False)  # text only, never inside an attribute


def _clock(ts) -> str:
    return rules.fmt_time(ts)


def _seconds(ts) -> str:
    """'4:25:30 PM': when the board last reloaded, to the second, so a glance shows it is live."""
    return ts.strftime("%I:%M:%S %p").lstrip("0")


def _program(r: tv.Row) -> str:
    """The program in words, with its calendar color as a dot (never color alone)."""
    if not r.program:
        return ""
    dot = C.CALENDAR_FAMILIES.get(r.family, C.CALENDAR_FAMILIES["other"])["dark"]
    return f"<span class='tv-prog'><i style='background:{dot}' aria-hidden='true'></i>{_e(r.program)}</span>"


def _row(r: tv.Row) -> str:
    cls = ["tv-row", f"is-{r.state}"] + (["needs"] if r.needs else []) + (["short"] if r.short else [])
    tag = {"next": "<span class='tv-tag tv-tag-next'>Starting soon</span>",
           "now": "<span class='tv-tag'>Under way</span>"}.get(r.state, "")
    if r.needs:
        inst = "<span class='tv-noinst'><span aria-hidden='true'>✕ </span>No instructor</span>"
    else:
        inst = _e(", ".join(r.instructors) or "—")
    extra = []
    if r.volunteers:
        extra.append(f"+ {r.volunteers} volunteer{'s' if r.volunteers > 1 else ''}")
    if r.horses:
        extra.append(f"Horse{'s' if len(r.horses) > 1 else ''}: {', '.join(r.horses)}")
    inst += "".join(f"<small>{_e(x)}</small>" for x in extra)
    if r.short:
        inst += f"<small class='tv-short'><span aria-hidden='true'>! </span>{_e(r.short)}</small>"
    where = (f"<span class='tv-offsite'>Offsite</span> {_e(r.where)}" if r.offsite
             else f"<span class='tv-home'>{_e(r.where)}</span>")
    # The program and the state on a small line above the lesson, so the lesson's name gets the whole line.
    eyebrow = f"<div class='tv-eyebrow'>{_program(r)}{tag}</div>" if (r.program or tag) else ""
    return (f"<div class='{' '.join(cls)}' role='row'>"
            f"<div class='tv-c tv-time' role='cell'><b>{_e(_clock(r.start))}</b><small>to {_e(_clock(r.end))}</small></div>"
            f"<div class='tv-c tv-lesson' role='cell'>{eyebrow}<div class='tv-name'>{_e(r.lesson)}</div></div>"
            f"<div class='tv-c tv-inst' role='cell'>{inst}</div>"
            f"<div class='tv-c tv-who' role='cell'>{_e(r.who) or '—'}</div>"
            f"<div class='tv-c tv-where' role='cell'>{where}</div></div>")


def _needs_band(needs: list[tv.Row]) -> str:
    if not needs:
        return ""
    shown = needs[:4]
    items = "".join(f"<li><b>{_e(_clock(r.start))}</b> {_e(r.lesson)} · {_e(r.who)}</li>" for r in shown)
    more = f"<li class='tv-more'>+ {len(needs) - len(shown)} more</li>" if len(needs) > len(shown) else ""
    n = len(needs)
    return (f"<section class='tv-needs' aria-label='No instructor'><h2><span aria-hidden='true'>✕ </span>"
            f"{n} {'lesson has' if n == 1 else 'lessons have'} no instructor</h2><ul>{items}{more}</ul></section>")


def _when(start, now: datetime | None) -> str:
    """'Today 1:00 PM', 'Tomorrow 9:00 AM', 'Fri Dec 18 9:00 AM'."""
    d = start.date()
    gap = (d - now.date()).days if now is not None else None
    day = "Today" if gap == 0 else "Tomorrow" if gap == 1 else f"{start:%a %b} {start.day}"
    return f"{day} {_clock(start)}"


def _shifts_band(shifts: list[tv.Shift], now: datetime | None, how: str = SHIFTS_HOW) -> str:
    """Bookings in the coming days that still need someone, so anyone walking past can offer to help.
    What it is and what it needs, counted: never who it's for, never a volunteer's name. One a program
    manager offered in Roundup says "Offered on Home", never to whom."""
    if not shifts:
        return ""
    shown = shifts[:C.TV_SHIFTS_SHOWN]

    def want(kind: str, words: str) -> str:
        urgent = kind in ("instructor", "staff")
        return (f"<span class='tv-want{' is-red' if urgent else ''}'><span aria-hidden='true'>"
                f"{'✕' if urgent else '!'} </span>{_e(words)}</span>")

    def offered(s: tv.Shift) -> str:
        return f"<span class='tv-offered'>{_e(OFFERED)}</span>" if s.offered else ""

    items = "".join(f"<li><b>{_e(_when(s.start, now))}</b> {_e(s.what)}"
                    + "".join(want(k, w) for k, w in s.needs) + offered(s) + "</li>" for s in shown)
    days, n = C.TV_SHIFT_DAYS, len(shifts)
    count = (f"{n} {'shift' if n == 1 else 'shifts'} in the next {days} {'day' if days == 1 else 'days'}"
             + (f" · {len(shown)} soonest shown" if n > len(shown) else ""))
    return (f"<section class='tv-shifts' aria-label='Shifts to pick up'><div class='tv-shifts-head'>"
            f"<h2>Shifts to pick up</h2><p>{_e(count)}</p><p class='tv-how'>{_e(how)}</p></div>"
            f"<ul>{items}</ul></section>")


def _people(label: str, names: list[str]) -> str:
    return f"<span><b>{_e(label)}:</b> {_e(', '.join(names))}</span>" if names else ""


def _empty(board: tv.Board, source: str = "the ski sheet") -> str:
    if board.total:
        head = "That's all of today's lessons."
    else:
        head = f"No lessons on {source} today."
    nxt = ""
    if board.next_day:
        d = board.next_day
        nxt = (f"<p>Next: <b>{d:%A, %B} {d.day}</b> · {board.next_count} "
               f"{'lesson' if board.next_count == 1 else 'lessons'}</p>")
    return f"<div class='tv-empty'><p class='tv-empty-head'>{_e(head)}</p>{nxt}</div>"


def _day_line(board: tv.Board, now: datetime | None) -> str:
    """'Wednesday, December 16', or once today is over 'Tomorrow · Thursday, December 17'."""
    d = board.day
    text = f"{d:%A, %B} {d.day}"
    if board.ahead:
        tomorrow = now is not None and (d - now.date()).days == 1
        text = f"{'Tomorrow' if tomorrow else 'Next'} · {text}"
    return _e(text)


def board_html(board: tv.Board, *, as_of: str, offset_ms: int = 0, reduce: bool = False, sample: bool = False,
               stale_minutes: float | None = None, per_page: int | None = None,
               page_seconds: int | None = None, now: datetime | None = None, title: str = TITLE,
               source: str = "Ski sheet", demo_clock: bool = True, shifts: list[tv.Shift] | None = None) -> str:
    """The whole board. Pure, so tests can read exactly what goes on the wall."""
    screens = tv.pages(board.rows, per_page)
    n = len(screens)
    per = max(1, per_page or C.TV_ROWS_PER_PAGE)
    head = "".join(f"<div class='tv-c' role='columnheader'>{c}</div>" for c in COLUMNS)
    if board.rows:
        body = "".join(
            f"<section class='tv-page' role='rowgroup' aria-label='Page {i + 1} of {n}'>"
            + "".join(_row(r) for r in rows) + "</section>" for i, rows in enumerate(screens))
        table = (f"<div class='tv-table' role='table' aria-label=\"Today's lessons\">"
                 f"<div class='tv-head' role='row'>{head}</div>"
                 f"<div class='tv-viewport'><div class='tv-track'>{body}</div></div></div>")
    else:
        table = _empty(board, "the ski sheet" if source == "Ski sheet" else "the schedule")
    stale = ""
    if stale_minutes:
        hours = stale_minutes / 60
        age = (f"{int(stale_minutes)} minutes" if hours < 2 else f"{hours:.0f} hours" if hours < 48
               else f"{hours / 24:.0f} days")
        stale = (f"<div class='tv-stale' role='note'><span aria-hidden='true'>⚠︎ </span>This board may be out of date: "
                 f"the {source.lower()} behind it is {age} old. Changes since then aren't shown.</div>")
    sample_pill = (f"<span class='tv-sample'>Sample data · invented names{' · demo clock' if demo_clock else ''}"
                   "</span>") if sample else ""
    lessons = "lesson" if board.total == 1 else "lessons"
    if board.ahead:
        left = (f"Today's {board.today_done} {'lesson is' if board.today_done == 1 else 'lessons are'} over · "
                if board.today_done else "") + f"<b>{board.total}</b> {lessons} next"
    else:
        left = f"<b>{board.total}</b> {lessons} today" + (f" · {board.done} done" if board.done else "")
    crew = " ".join(x for x in (_people("On call", board.on_call), _people("Flex", board.flex)) if x)
    pager = ("<div class='tv-pager' aria-hidden='true'><span class='tv-pageno'>Page 1 of "
             f"{n}</span>" + "".join(f"<i class='tv-dot{' on' if i == 0 else ''}'></i>" for i in range(n))
             + "</div>") if n > 1 and board.rows else ""
    which = "next lessons" if board.ahead else "today's lessons"
    return f"""<div class="tv-wrap">
<div class="tv" id="rb-tv" data-offset="{int(offset_ms)}" data-reduce="{1 if reduce else 0}"
     data-seconds="{int(page_seconds or C.TV_PAGE_SECONDS)}" style="--tv-rows:{per}">
  <header class="tv-top">
    <div class="tv-title"><h1>{_e(title)} <span>· {which}</span></h1>
      <p>{_day_line(board, now)} {sample_pill}</p></div>
    <div class="tv-clockbox"><time id="tv-clock">{_e(_clock(now or datetime.now()))}</time>
      <small class="tv-live"><i aria-hidden="true"></i>Live · refreshed {_e(_seconds(now or datetime.now()))}</small>
      <small>{_e(source)} as of {_e(as_of)}</small></div>
  </header>
  {stale}{_needs_band(board.needs)}
  {table}
  {_shifts_band(shifts or [], now)}
  <footer class="tv-foot"><div>{left}</div><div class="tv-crew">{crew}</div>{pager}</footer>
</div></div>
<script>{_SCRIPT}</script>"""


# The clock ticks every second in Utah time (plus the demo offset). Pages turn every few seconds:
# a smooth scroll, or a plain step when reduce motion is on. Timers from the previous refresh are
# cleared first, so a refresh never leaves two clocks running.
_SCRIPT = """
(function () {
  var W = window, root = document.getElementById('rb-tv');
  (W.__rbTvTimers || []).forEach(clearInterval); W.__rbTvTimers = [];
  if (!root) return;
  var offset = Number(root.dataset.offset || 0);
  var clock = root.querySelector('#tv-clock');
  var fmt = new Intl.DateTimeFormat('en-US', {timeZone: 'America/Denver', hour: 'numeric', minute: '2-digit'});
  function tick() { if (clock) clock.textContent = fmt.format(new Date(Date.now() + offset)); }
  tick(); W.__rbTvTimers.push(setInterval(tick, 1000));
  var track = root.querySelector('.tv-track'), pages = root.querySelectorAll('.tv-page');
  if (!track || pages.length < 2) return;
  var reduce = root.dataset.reduce === '1' || W.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce) root.classList.add('tv-reduce');
  var label = root.querySelector('.tv-pageno'), dots = root.querySelectorAll('.tv-dot');
  function show(n) {
    var i = n % pages.length; W.__rbTvPage = i;
    track.style.transform = 'translateY(' + (-pages[i].offsetTop) + 'px)';
    if (label) label.textContent = 'Page ' + (i + 1) + ' of ' + pages.length;
    dots.forEach(function (d, k) { d.classList.toggle('on', k === i); });
  }
  show(W.__rbTvPage || 0);
  W.__rbTvTimers.push(setInterval(function () { show((W.__rbTvPage || 0) + 1); },
                                  1000 * Number(root.dataset.seconds || 12)));
})();
"""


# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------
def page_css(kiosk: bool) -> str:
    """Hide everything but the board. On the TV (kiosk) that includes the top bar; in the demo's
    Display role the top bar stays, since the sidebar (View as) opens from it."""
    hide = ("header[data-testid='stHeader'], [data-testid='stSidebar'], [data-testid='stSidebarCollapsedControl'], "
            "[data-testid='stExpandSidebarButton'], [data-testid='stDecoration'], [data-testid='stStatusWidget'], "
            "[data-testid='stToolbar'], .rb-skip, ") if kiosk else ""
    top = "0px" if kiosk else "calc(var(--rb-bar, 68px) + 0.5rem)"
    return f"""<style>
{hide}[data-testid="stTopNavSection"], [data-testid="stNavSectionHeader"] {{ display: none !important; }}
/* A wall doesn't flicker: no "loading" note and no dimming while the board refreshes itself. */
.stApp [data-testid="stSpinner"] {{ display: none !important; }}
.stApp [data-stale="true"], .stApp .stale-element {{ opacity: 1 !important; transition: none !important; }}
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{ background: #00213A !important; }}
.block-container, [data-testid="stMainBlockContainer"] {{ padding: {top} 0 0 0 !important; max-width: none !important; }}
[data-testid="stMainBlockContainer"] > div {{ gap: 0 !important; }}
.tv-wrap {{ container-type: inline-size; width: 100%; }}
/* Text scales with the board's own width (cqw) and the screen's height: 33px on a 1920x1080 TV. */
.tv {{ --fs: clamp(16px, min(1.75cqw, 3.1vh), 72px); --navy: {C.NAVY}; --deep: #00213A; --ink: #FFFFFF;
  --muted: #C9D6E3; --line: rgba(255,255,255,.22); --accent: {C.ORANGE}; --green: {C.GREEN};
  --red: {RED};
  font-size: var(--fs); color: var(--ink); background: var(--deep); height: calc(100vh - {top});
  display: flex; flex-direction: column; overflow: hidden; font-family: "Source Sans Pro", "Segoe UI", sans-serif;
  line-height: 1.15; cursor: default; user-select: none; }}
.tv * {{ box-sizing: border-box; }}
.tv-top {{ display: flex; justify-content: space-between; align-items: center; background: var(--navy);
  padding: .45em 1em; border-bottom: 4px solid var(--accent); }}
.tv-top h1 {{ font-size: 1.45em; margin: 0; padding: 0; color: #FFFFFF; font-weight: 700; line-height: 1.1; }}
.tv-top h1 span {{ font-weight: 400; color: var(--muted); }}
.tv-top p {{ margin: .1em 0 0; font-size: .8em; color: var(--muted); }}
.tv-sample {{ margin-left: .8em; padding: .05em .5em; border: 2px solid var(--muted); border-radius: .3em;
  font-size: .8em; color: #FFFFFF; }}
.tv-clockbox {{ text-align: right; }}
.tv-clockbox time {{ display: block; font-size: 1.9em; font-weight: 700; font-variant-numeric: tabular-nums;
  line-height: 1; }}
.tv-clockbox small {{ display: block; font-size: .6em; color: var(--muted); }}
/* "Live · refreshed 4:25:30 PM": the time changes at every reload, and a soft pulse says it is on. */
.tv-clockbox .tv-live {{ color: #FFFFFF; font-variant-numeric: tabular-nums; margin: .15em 0 .05em; }}
.tv-live i {{ display: inline-block; width: .6em; height: .6em; border-radius: 50%; background: #8FC46A;
  margin-right: .4em; vertical-align: .05em; animation: tv-pulse 2.4s ease-in-out infinite; }}
@keyframes tv-pulse {{ 0%, 100% {{ box-shadow: 0 0 0 0 rgba(143,196,106,.7); }}
  60% {{ box-shadow: 0 0 0 .45em rgba(143,196,106,0); }} }}
.tv-reduce .tv-live i {{ animation: none; }}
@media (prefers-reduced-motion: reduce) {{ .tv-live i {{ animation: none; }} }}
.tv-stale {{ background: #FFFFFF; color: #00213A; font-weight: 700; padding: .3em 1em; font-size: .8em;
  border-left: .45em solid var(--accent); }}
/* No instructor: the one red on the wall (roundup/theme.py), pinned above the list. White on red is 6.5:1. */
.tv-needs {{ background: var(--red); color: #FFFFFF; padding: .4em 1em .45em; border-left: .45em solid #FFFFFF;
  display: flex; align-items: baseline; gap: 1em; flex-wrap: wrap; }}
.tv-needs h2 {{ font-size: 1em; margin: 0; padding: 0; color: #FFFFFF; font-weight: 800; white-space: nowrap; }}
.tv-needs ul {{ display: flex; flex-wrap: wrap; gap: .25em 1.2em; margin: 0; padding: 0; list-style: none; font-size: .85em; }}
.tv-needs li b {{ font-variant-numeric: tabular-nums; }}
/* Shifts to pick up, along the bottom: white so it reads as an ask, a green edge (an offer to help, not an
   alarm); each need says itself in words, red with "✕" for nobody to teach or run it, orange with "!" for
   volunteer spots. */
.tv-shifts {{ background: #FFFFFF; color: #00213A; padding: .4em 1em; border-left: .45em solid var(--green);
  display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: .2em 1.6em; align-items: center; }}
.tv-shifts h2 {{ font-size: .85em; margin: 0; padding: 0; color: #00213A; font-weight: 800; white-space: nowrap; }}
.tv-shifts-head p {{ margin: .1em 0 0; font-size: .6em; color: #3D4450; white-space: nowrap; }}
.tv-shifts-head .tv-how {{ color: #00213A; font-weight: 700; }}
/* The soonest few, two to a line, so the band stays short and the lessons keep their room. */
.tv-shifts ul {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .25em 1.6em; margin: 0;
  padding: 0; list-style: none; font-size: .74em; }}
.tv-shifts li {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.tv-shifts li b {{ font-variant-numeric: tabular-nums; margin-right: .25em; }}
.tv-want {{ display: inline-block; margin-left: .45em; padding: 0 .4em; border-radius: .25em; font-weight: 700;
  font-size: .86em; background: {NEEDS_FILL}; color: {NEEDS_INK}; border: 2px solid {NEEDS_LINE}; }}
.tv-want.is-red {{ background: var(--red); color: #FFFFFF; border-color: var(--red); }}
/* Offered in Roundup: the people asked pick it up on Home. Navy words in a dashed navy box (never color alone). */
.tv-offered {{ display: inline-block; margin-left: .45em; padding: 0 .4em; border-radius: .25em; font-weight: 700;
  font-size: .86em; background: #FFFFFF; color: #003C69; border: 2px dashed #003C69; }}
.tv-table {{ flex: 1; display: flex; flex-direction: column; min-height: 0; padding: 0 1em; }}
.tv-head, .tv-row {{ display: grid; grid-template-columns: 13% 31% 27% 9% 20%; align-items: center; }}
.tv-head {{ font-size: .62em; text-transform: uppercase; letter-spacing: .08em; color: var(--muted);
  border-bottom: 2px solid var(--line); padding: .55em 0 .35em; }}
.tv-c {{ padding: 0 .4em; min-width: 0; overflow: hidden; text-overflow: ellipsis; }}
.tv-viewport {{ flex: 1; overflow: hidden; position: relative; min-height: 0; }}
.tv-track {{ height: 100%; transition: transform .9s cubic-bezier(.3,.7,.3,1); }}
.tv-reduce .tv-track {{ transition: none; }}
@media (prefers-reduced-motion: reduce) {{ .tv-track {{ transition: none; }} }}
.tv-page {{ height: 100%; display: grid; grid-template-rows: repeat(var(--tv-rows), minmax(0, 1fr)); }}
.tv-row {{ border-bottom: 1px solid var(--line); border-left: .3em solid transparent; }}
.tv-row small {{ display: block; font-size: .62em; color: var(--muted); margin-top: .1em; }}
.tv-time b {{ font-variant-numeric: tabular-nums; white-space: nowrap; }}
.tv-lesson {{ font-weight: 600; }}
.tv-name {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
/* Above the lesson: its program (in words, with its calendar's color as a dot) and its state. */
.tv-eyebrow {{ display: flex; align-items: center; gap: .7em; font-size: .6em; line-height: 1.25;
  margin-bottom: .2em; white-space: nowrap; }}
.tv-eyebrow .tv-tag {{ margin-left: 0; font-size: .92em; }}
.tv-prog {{ display: inline-flex; align-items: center; gap: .4em; font-weight: 700; text-transform: uppercase;
  letter-spacing: .08em; color: var(--muted); }}
.tv-prog i {{ width: .85em; height: .85em; border-radius: 50%; display: inline-block;
  box-shadow: 0 0 0 2px rgba(255,255,255,.55); }}
.tv-row.is-next .tv-prog {{ color: #3D4450; }}
/* Short of volunteers or a horse: the app's "needs people" orange, with "!" and words. */
.tv-row.short:not(.needs) {{ border-left-color: {NEEDS_EDGE}; }}
.tv-row .tv-short {{ color: {NEEDS_MARK}; font-weight: 700; }}
.tv-row.is-next .tv-short, .tv-row.needs .tv-short {{ color: {NEEDS_INK}; }}
.tv-tag {{ display: inline-block; margin-left: .5em; font-size: .55em; font-weight: 700; padding: .12em .45em;
  border: 2px solid currentColor; border-radius: .3em; vertical-align: middle; text-transform: uppercase;
  letter-spacing: .05em; }}
.tv-row.is-next {{ background: #FFFFFF; color: #00213A; border-left-color: var(--green); }}
.tv-row.is-next small, .tv-row.is-next .tv-home {{ color: #3D4450; }}
.tv-row.is-now .tv-time b::before {{ content: "● "; color: var(--green); }}
.tv-row.needs {{ border-left-color: var(--red); background: #FDE8E7; color: #3B0A06; }}
.tv-row.needs small, .tv-row.needs .tv-home {{ color: #5C1F1A; }}
.tv-noinst {{ display: inline-block; background: var(--red); color: #FFFFFF; font-weight: 800; padding: .05em .45em;
  border-radius: .25em; text-transform: uppercase; letter-spacing: .03em; }}
.tv-home {{ color: var(--muted); }}
.tv-offsite {{ display: inline-block; font-size: .6em; font-weight: 700; padding: .1em .4em; margin-right: .3em;
  border: 2px solid currentColor; border-radius: .3em; text-transform: uppercase; vertical-align: middle;
  letter-spacing: .05em; }}
.tv-where {{ font-weight: 600; }}
.tv-empty {{ flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
  text-align: center; }}
.tv-empty-head {{ font-size: 1.4em; font-weight: 700; margin: 0 0 .4em; }}
.tv-empty p {{ margin: 0; color: var(--muted); }}
.tv-empty p b {{ color: #FFFFFF; }}
.tv-foot {{ display: flex; align-items: center; gap: 1.2em; padding: .35em 1em; background: var(--navy);
  font-size: .72em; color: var(--muted); }}
.tv-foot b {{ color: #FFFFFF; }}
.tv-crew {{ flex: 1; display: flex; gap: 1.2em; flex-wrap: wrap; }}
.tv-pager {{ display: flex; align-items: center; gap: .35em; white-space: nowrap; }}
.tv-pageno {{ margin-right: .3em; }}
.tv-dot {{ width: .55em; height: .55em; border-radius: 50%; border: 2px solid var(--muted); display: inline-block; }}
.tv-dot.on {{ background: #FFFFFF; border-color: #FFFFFF; }}
/* Narrower than a TV (a phone or a small window): every lesson in one list, no paging. */
@container (max-width: 800px) {{
  .tv {{ --fs: 17px; height: auto; overflow: visible; }}
  .tv-top {{ flex-wrap: wrap; gap: .4em; }}
  .tv-head {{ display: none; }}
  .tv-viewport {{ overflow: visible; }}
  .tv-track {{ transform: none !important; }}
  .tv-page {{ height: auto; display: block; }}
  .tv-row {{ grid-template-columns: 5.2em 1fr; grid-template-areas: "time lesson" "time inst" "time who" "time where";
    padding: .5em 0; }}
  .tv-time {{ grid-area: time; align-self: start; }} .tv-lesson {{ grid-area: lesson; }} .tv-inst {{ grid-area: inst; }}
  .tv-who {{ grid-area: who; }} .tv-where {{ grid-area: where; }}
  .tv-pager {{ display: none; }}
  .tv-shifts, .tv-shifts ul {{ grid-template-columns: minmax(0, 1fr); }}
  .tv-shifts li {{ white-space: normal; }}
}}
</style>"""


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _asked_day():
    """Sample data only: `&day=YYYY-MM-DD` opens the demo board on that day. Real data always shows today."""
    try:
        return datetime.strptime(st.query_params.get("day", ""), "%Y-%m-%d").date()
    except ValueError:
        return None


def _reduce() -> bool:
    return bool(ui.settings().motion) or st.query_params.get("motion") == "reduce"


def board_title(departments: list[str] | None) -> str:
    """'Every program', 'Ski & Snowboard', 'Equestrian & Recreation', or 'Equestrian, Recreation & 2 more'."""
    if not departments:
        return EVERY
    return ui.programs_phrase(list(departments), limit=2)


@st.fragment(run_every=C.TV_REFRESH_SECONDS)
def _live_board(mode: str, reduce: bool, departments: tuple[str, ...] | None, ski: bool) -> None:
    """Reloads the schedule, with Roundup's published plans, every C.TV_REFRESH_SECONDS (only this part
    of the page reruns). Drafts never reach the wall."""
    snap, _, _, plans = ui.load_planned(mode, C.DISPLAY_ROLE)
    asked = _asked_day() if snap.mode == "sample" else None
    if ski and asked:
        asked = tv.demo_day(snap.events, asked)
    now = board_now(snap.mode, asked)
    if snap.mode == "sample" and asked is None:
        # The invented schedule covers a few weeks around its own "today": keep the real time of day on it.
        day = data.app_today(snap.events, snap.mode, snap.window)
        if ski:
            day = tv.demo_day(snap.events, day)
        now = datetime.combine(day, now.time())
    if ski:
        board = tv.build(snap.events, snap.staff, now.date(), now)
        if not board.rows:
            board = tv.board_for(snap.events, snap.staff, now, [TITLE])
        stamp, source, stale_from = snap.ski_imported_at or snap.refreshed_at, "Ski sheet", snap.ski_imported_at
        programs = [TITLE]
    else:
        board = tv.board_for(snap.events, snap.staff, now, list(departments or []) or None)
        stamp, source, stale_from = snap.refreshed_at, "Schedule", snap.refreshed_at
        programs = list(departments or []) or None
    # The board's own rows already say what each still needs ("! Needs 1 vol", "No instructor"), so the band
    # lists the rest: duties planned in Roundup and the coming days. Shifts a program manager offered in
    # Roundup say so (read from the store, nothing written; never who was asked or who took one). One taken
    # is filled in the plans, so it leaves the band at the next reload.
    shifts = tv.open_shifts(snap.events, now, departments=programs, skip={r.event_id for r in board.rows},
                            offered=offers.open_event_ids(plans))
    offset = int((now - data.mountain_now()).total_seconds() * 1000)
    st.html(board_html(board, as_of=ui.fmt_stamp(stamp), offset_ms=offset, reduce=reduce,
                       sample=snap.mode == "sample", stale_minutes=tv.stale(stale_from, now, snap.mode), now=now,
                       title=TITLE if ski else board_title(list(departments or [])), source=source,
                       demo_clock=asked is not None, shifts=shifts),
            unsafe_allow_javascript=True)


def render(mode: str, kiosk: bool, departments: list[str] | None = None, ski: bool = False) -> None:
    """`ski`: the Ski & Snowboard board from the ski sheet. Otherwise every program, or `departments`."""
    st.html(page_css(kiosk))
    _live_board(mode, _reduce(), tuple(departments) if departments else None, ski)
