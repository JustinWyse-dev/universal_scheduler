"""Lodge & operations' Home: the resource day (home.render sends the role here).

From the top: the title with Help (home._toolbar), one count line ("Rooms and vehicles today: 11 room bookings · 1
lodge stay · 1 vehicle trip · ⚠︎ 1 conflict"), each count opening what it counts (its bookings in Details, the
conflicts in Home's Conflicts pop-up), then the day: each room, lodge room and vehicle with something that day as a
lane (roundup/resday.py), problems first, each booking a bar that opens Details, a double-booked overlap dashed over
its two bars, a closure hatched with its reason ("Closed: floor refinishing"), and on today a navy now line; at most
LANES_SHOWN lanes, double-booked ones first (never folded), then other problems, then lanes in use, the rest folded
under "N more rooms and vehicles in use, M with a problem · Show" (never a box that scrolls). Under it the rooms and
vehicles free all day on one line, and what the looks mean. Beside it, Fix first (views/home_rail.py on fixfirst.LODGE: the day's double-bookings,
closed rooms, shared equipment and turnovers that are Lodge's to decide, numbered, each number badged on its bar),
This week (the lodge rules' hits by kind, each opening them), Tomorrow (its counts, by the count line's definitions)
and On duty. Under both, To do (open: for Lodge & operations it is the work list), the shifts offered, and the week
strip (Monday to Sunday, each day's bookings and conflicts, opening that day). A bar too narrow for its number keeps
it only in its spoken name ("..., Fix first 1").

On a phone, one column: the count line, Fix first, the day as a list (each lane's name and line, then each booking's
time and title, opening Details), To do, Tomorrow, This week, On duty and the week strip.
"""
from __future__ import annotations

import html
import math
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import config as C
from .. import fixfirst, icons, resday, rules, todo, ui
from .. import groupsplan
from . import day_panel, home, home_rail

PAGE = home.PAGE
COUNT_BOX = "rb_hold_lodge_counts"
COUNT_KEY = "lodge-count-"     # a count's button: COUNT_KEY + its kind
WEEK_KEY = "home_lwk_"          # a day's button in the week strip: WEEK_KEY + its place in the week (0 is Monday)
LANES_SHOWN = 10                # lanes drawn before the rest fold under one line (no box that scrolls, SK2)
MORE_KEY = "_rb_lodge_more"     # session: the days whose folded lanes are shown
PIN_REM = 2                     # the room (rem) a Fix first number takes at the start of a bar
KEY_LINE = "\u26a0\ufe0e dashed: double-booked · hatched: closed · navy line: now"
WARN = "\u26a0\ufe0e"
# The kinds of hit This week counts, in order, each with its words for one and for several.
WEEK_KINDS = (("room_double_booked", "double-booked room", "double-booked rooms"),
              ("vehicle_double_booked", "double-booked vehicle", "double-booked vehicles"),
              ("room_closed", "booking in a closed room", "bookings in a closed room"),
              ("lodge_turnover", "turnover over the limit", "turnovers over the limit"),
              ("equipment_pool", "time shared equipment runs short", "times shared equipment runs short"))
# The count line's kinds, in the order they're said, by the icon home.day_tiles gives each Lodge tile.
COUNT_KINDS = (("room", "rooms"), ("lodge", "lodge"), ("vehicle", "vehicles"), ("warning", "conflicts"))

# No "<" anywhere in it (Streamlit drops a style block that has one).
CSS = """
.rb-lg .rb-dp-box { margin-bottom:.3rem; }
.rb-lg-line { color:var(--rb-muted); font-size:.82rem; }
.rb-lg-warn { color:var(--st-conflict-text); font-weight:700; }
.rb-lg-lab.rb-lg-problem { box-shadow:inset 4px 0 0 var(--st-conflict-border); }
.rb-lg-bar { justify-content:flex-start; padding:0 .3rem; white-space:nowrap; container-type:inline-size; }
.rb-lg-bar::after { content:attr(data-m); }
@container (max-width: 1.3rem) { .rb-lg-bar::after { content:none; } }
.rb-lg-bar.rb-lg-closed { background:repeating-linear-gradient(135deg, var(--rb-grid) 0 .3rem, transparent .3rem .6rem);
  color:var(--rb-ink); border-color:var(--rb-muted); align-self:stretch; margin:.3rem 0; z-index:2; }
.rb-lg-bar.rb-lg-past { opacity:.75; }
.rb-lg-pin { flex:none; display:inline-flex; align-items:center; justify-content:center; min-width:1.15em;
  margin-right:.25em; padding:0 .2em; border-radius:.6em; background:var(--rb-heading); color:var(--rb-card);
  font-weight:700; font-size:.9em; line-height:1.15; }
@container (max-width: 2.6rem) { .rb-lg-pin { display:none; } }
.rb-lg-clash { border:2px dashed var(--st-conflict-border); border-radius:4px; pointer-events:none; z-index:4;
  align-self:stretch; margin:.05rem 0; }
.rb-lg-now { border-left:2px solid var(--rb-heading); width:0; pointer-events:none; z-index:5; justify-self:start; }
p.rb-lg-free, p.rb-lg-key { margin:.15rem 0 .35rem 0; color:var(--rb-ink); }
p.rb-lg-key { color:var(--rb-muted); font-size:.85rem; }
.rb-lg-list-head { font-weight:700; margin:.5rem 0 0 0; }
.rb-lg-list-line { color:var(--rb-muted); font-size:.88rem; margin:0 0 .1rem 0; }
p.rb-lg-week { margin:.2rem 0 .4rem 0; color:var(--rb-ink); }
.st-key-rb_hold_lodge_counts [data-testid="stBaseButton-tertiary"] { padding:.25rem .2rem !important; }
.st-key-rb_lodge_week_lines [data-testid="stBaseButton-tertiary"],
.st-key-rb_hold_home_day [data-testid="stBaseButton-tertiary"] { justify-content:flex-start !important;
  text-align:left; padding-left:0 !important; }
.st-key-rb_lodge_week_lines [data-testid="stBaseButton-tertiary"] p,
.st-key-rb_hold_home_day [data-testid="stBaseButton-tertiary"] p { text-align:left; }
"""


# ---------------------------------------------------------------------------
# Fix first: the program managers' rail part, for Lodge's own rules (roundup/fixfirst.py, views/home_rail.py)
# ---------------------------------------------------------------------------
def _fix_items(ctx: ui.Context, day: date) -> list:
    """What Fix first lists for Lodge & operations: the day's hits of its own rules that are its to decide
    (fixfirst.LODGE: double-booked rooms and vehicles, a booking in a closed room, shared equipment, turnovers),
    numbered."""
    return fixfirst.items(ctx, day, scope=fixfirst.LODGE)


def _fix_first(ctx: ui.Context, day: date, items: list) -> None:
    """Fix first at the top of the rail (on a phone under the count line), its numbers on the grid's bars."""
    home_rail.fix_first(ctx, day, items, key="lodge")


# ---------------------------------------------------------------------------
# What the page counts
# ---------------------------------------------------------------------------
def _now(ctx: ui.Context):
    """Utah's clock (todo.now_for: the start of the sample's own today when it shows another day)."""
    return todo.now_for(ctx.snap.mode, ui.today(ctx))


def lodge_hits(ctx: ui.Context) -> pd.DataFrame:
    """The lodge rules' hits still open (ui.LODGE_RULES: rooms, vehicles, closures, shared equipment and turnovers),
    the turnover check included: never a Recreation time-block conflict that isn't theirs."""
    v = ui.active_violations(ctx, include_checks=True)
    shared = getattr(_counts(), "open_conflicts", None)
    if shared is not None and not v.empty:
        # The one count (counts.open_conflicts, Wave 16): the same hits Lodge's strip and To do count.
        return shared(v, ctx.by_id, ctx.snap.staff, first=ctx.first_day, last=ctx.last_day,
                      rule_ids=list(ui.LODGE_RULES))
    return v[v["rule_id"].isin(ui.LODGE_RULES)] if not v.empty else v


def _plan(ctx: ui.Context):
    """The Big Picture plan (a Program stay is named by its one planned group, resday.stay_words), or None."""
    plan = getattr(ctx.snap, "big_picture", None)
    return plan if plan is not None and not plan.empty else None


def _counts():
    """roundup/counts.py (Wave 16's counts package) when it is there, else None."""
    try:
        from .. import counts as found
    except ImportError:
        return None
    return found


def this_week(day: date, today: date) -> tuple[date, date]:
    """This week's first and last day: from today (or the day shown, in another week) to Sunday (counts.this_week
    when it is there, the one 'this week')."""
    start = max(day, today) if day - timedelta(days=day.weekday()) <= today else day
    shared = getattr(_counts(), "this_week", None)
    if shared is not None:
        return shared(start)
    return start, day + timedelta(days=6 - day.weekday())


def counts(ctx: ui.Context, day: date, hits: pd.DataFrame) -> list[dict]:
    """The count line's parts, in order: room bookings, lodge stays, vehicle trips, conflicts, each from
    home.day_tiles for this role (its words, its number and what it opens: "ids" or the conflicts' "keys")."""
    events = ctx.events
    day_live = rules.active(ctx.fold_ski(ui.on_day(events, day)))
    conf = hits[(hits["date"] == day) & (hits["severity"] == "conflict")] if not hits.empty else hits
    tiles = home.day_tiles(ctx, day_live, conf, pd.DataFrame(columns=["event_id", "kind"]), day, events,
                           approvals=False)
    by_icon = {t["icon"]: t for t in tiles}
    out = []
    for icon, kind in COUNT_KINDS:
        t = by_icon.get(icon)
        if t is not None:
            out.append({**t, "kind": kind})
    return out


def count_head(day: date, today: date) -> str:
    when = home.when_words(day, today)
    return f"Rooms and vehicles {when}:" if when else "Rooms and vehicles:"


def count_words(t: dict) -> str:
    """'11 room bookings', '⚠︎ 1 conflict'."""
    return (f"{WARN} " if t["kind"] == "conflicts" else "") + f"{t['n']} {t['label']}"


def _count_line(ctx: ui.Context, day: date, parts: list[dict]) -> None:
    """One line of counts, each a quiet button that opens what it counts (a count of none opens nothing). One keyed
    box that keeps its height while drawn again, so nothing under it moves."""
    heading_day = f"{day:%a %b} {day.day}"
    with st.container(key=COUNT_BOX, horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(f"<span class='rb-pl-head'>{html.escape(count_head(day, ui.today(ctx)))}</span>",
                    unsafe_allow_html=True, width="content")
        for i, t in enumerate(parts):
            words = count_words(t)
            label = ui._md(words.replace(" ", ui.NBSP)) + (f"{ui.NBSP}·" if i < len(parts) - 1 else "")
            key = f"{COUNT_KEY}{t['kind']}"
            kwargs: dict = {}
            if t.get("keys"):
                kwargs = {"on_click": home._open_conflicts, "args": (day.isoformat(), list(t["keys"]))}
            elif t.get("ids"):
                heading = f"{t['label'][:1].upper()}{t['label'][1:]} · {heading_day}"
                kwargs = {"on_click": ui.open_details, "args": (list(dict.fromkeys(t["ids"])), PAGE, heading)}
            st.button(label, key=key, type="tertiary", width="content", disabled=not kwargs,
                      help=t.get("help") or None, **kwargs)
            ui.name_button(key, words)


# ---------------------------------------------------------------------------
# The grid: one lane per room, lodge room and vehicle (resday.lanes), drawn with day_panel's grid
# ---------------------------------------------------------------------------
# Not "Double-booked": `_whole` keeps it with its mark, and a narrow line breaks between it and its time.
LEADS = ("Out", "Arrives", "Leaves", "Turnover", "Staying")


def kept(part: str) -> str:
    """A lane's line as it may wrap: never inside a time, a date, a count and its noun ("3 nights"), nor after the
    word that leads it ("Out 9:00 AM–1:00 PM")."""
    out = ui.keep_counts(part)
    for word in LEADS:
        out = out.replace(f"{word} ", f"{word}{ui.NBSP}", 1)
    return out


def _whole(escaped: str) -> str:
    """Escaped words with "⚠︎ Double-booked" kept on one line, its mark with it: a narrow name column would break
    it at its hyphen."""
    for words in (f"{WARN} Double-booked", "Double-booked"):
        if words in escaped:
            return escaped.replace(words, f"<span style='white-space:nowrap'>{words}</span>", 1)
    return escaped


def _label_rem(text: str) -> int:
    """About how wide (rem) a bar must be to show `text` whole at the bar's .75rem: never too little, so a label
    shows only where all of it fits."""
    return max(2, math.ceil(.5 + .47 * len(text)))


def _program(ev) -> str:
    """The program a booking is for, in full ("Archery"), from its program code; "" when it names none Roundup
    knows (never a code alone on screen)."""
    if ev is None:
        return ""
    for code in str(ev.get("program_code") or "").replace(",", "/").split("/"):
        code = C.PROGRAM_CODE_ALIASES.get(code.strip(), code.strip())
        if code in C.PROGRAMS:
            return str(C.PROGRAMS[code]["name"])
    return ""


def _bar_text(b: dict, ev=None) -> tuple[str, str, str]:
    """(the mark a bar always shows when it has room; its program's name, shown where that fits and the whole
    label doesn't, "" when it has none shorter; the words it shows when all of them fit)."""
    mark = WARN if b["conflict"] else (b["icon"] if b["problem"] else "")
    lead = mark or b["icon"]
    words = b["label"] if b["closure"] else f"{lead} {b['label']}".strip()
    prog = "" if b["closure"] else _program(ev)
    short = f"{lead} {prog}".strip() if prog else ""
    return mark, (short if short and len(short) < len(words) else ""), words


def _bar_words(b: dict) -> str:
    bits = [b["label"], rules.fmt_range(b["start"], b["end"]) if not b["closure"] else "all day"]
    if b["words"]:
        bits.append(b["words"])
    if b["conflict"]:
        bits.append("Conflict")
    return ", ".join(bits)


def grid_html(ctx: ui.Context, lanes: list[dict], day: date, now=None,
              pins: dict | None = None) -> tuple[str, int, tuple[list[int], list[int]]]:
    """(the lanes as day_panel's grid, HTML; its quarter-hour columns; the label widths (rem) its bars use, full
    and short).
    Each lane's name and its line on the left; its bars in their status looks, each a button that opens Details;
    bookings that overlap in their own rows; a double-booked overlap dashed over both; on today, the now line.
    `pins` ({event id: n}, fixfirst.pins): a bar Fix first lists starts with its number in a navy badge."""
    pins = {str(k): int(v) for k, v in (pins or {}).items()}
    lo, hi = resday.hours(lanes, day)
    n = (hi - lo) * 4
    heading = f"{day:%a %b} {day.day}"
    body: list[str] = []
    widths: set[int] = set()
    shorts: set[int] = set()
    r = 2
    for ln in lanes:
        placed = [(b, day_panel.place(b["start"], b["end"], day, lo, n)) for b in ln["bars"]]
        placed = [(b, at) for b, at in placed if at]
        rows_of, k = day_panel._lanes([at for _, at in placed])
        line = "".join(
            f"<span class='rb-lg-line{' rb-lg-warn' if p.startswith(WARN) else ''}'>{_whole(html.escape(kept(p)))}</span>"
            for p in ln["parts"])
        cls = "rb-dp-lab rb-lg-lab" + (" rb-lg-problem" if ln["problem"] else "")
        body.append(f'<div class="{cls}"{day_panel._at(r, "1", k)}><span class="rb-dp-t">{day_panel._e(ln["name"])}'
                    f'</span><span class="rb-sr">{html.escape(ln["type"])}</span>{line}</div>'
                    f'<div class="rb-dp-track"{day_panel._at(r, "2 / -1", k)}></div>')
        for (b, at), sub in zip(placed, rows_of):
            row = r + sub
            ev = ctx.by_id.get(b["event_id"])
            mark, short, words = _bar_text(b, ev)
            pin = pins.get(str(b["event_id"]))
            room = PIN_REM if pin else 0  # a numbered bar needs its badge's room beside the words
            w = _label_rem(words) + room
            widths.add(w)
            bcls = ["rb-dp-bar", "rb-lg-bar", f"rb-lg-w{w}"]
            if short:
                sw = _label_rem(short) + room
                shorts.add(sw)
                bcls.append(f"rb-lg-s{sw}")
            bcls.append(f"rb-cal-{ev['cal']}" if ev is not None and ev.get("cal") else "rb-cal-other")
            if b["closure"]:
                bcls.append("rb-lg-closed")
            elif b["problem"] and b["status"]:
                bcls.append(f"rb-st-{b['status']}")
            if b["over"]:
                bcls.append("rb-lg-past")
            said = _bar_words(b) + (f", Fix first {pin}" if pin else "")
            opens = ui.open_attr([b["event_id"]], f"{b['label']} · {heading}")
            badge = f'<span class="rb-lg-pin" aria-hidden="true">{pin}</span>' if pin else ""
            body.append(f'<button type="button" class="{" ".join(bcls)}"{day_panel._at(row, at)}{opens}'
                        f' data-m="{html.escape(mark, quote=True)}" data-short="{html.escape(short, quote=True)}"'
                        f' data-full="{html.escape(words, quote=True)}"'
                        f' aria-label="{html.escape(said, quote=True)}" title="{html.escape(said, quote=True)}">'
                        f'{badge}</button>')
        for a, z in ln["overlaps"]:
            at = day_panel.place(a, z, day, lo, n)
            if at:
                body.append(f'<div class="rb-lg-clash"{day_panel._at(r, at, k)} aria-hidden="true"></div>')
        r += k
    total = r - 1
    if now is not None and total:
        t = pd.Timestamp(now)
        mins = (t - (pd.Timestamp(day) + pd.Timedelta(hours=lo))).total_seconds() / 60
        if t.date() == day and 0 <= mins < n * day_panel.QUARTER:
            col = int(mins // day_panel.QUARTER) + 2
            frac = (mins % day_panel.QUARTER) / day_panel.QUARTER
            body.append(f'<div class="rb-lg-now" style="grid-row:2 / {total + 1};grid-column:{col} / {col + 1};'
                        f'margin-left:{frac * 100:.1f}%" aria-hidden="true"></div>')
    grid = day_panel._grid(n, max(total, 1), f"Rooms and vehicles, {heading}",
                           day_panel._ruler(lo, hi, max(total, 1)) + "".join(body))
    return f'<div class="rb-lg">{grid}</div>', n, (sorted(widths), sorted(shorts))


def _widths_css(widths) -> str:
    """Each bar shows its words only where all of them fit (a container query on the bar), else its program's name
    where that fits, else its mark alone. `widths` is grid_html's (full widths, short widths); the full rules come
    last, so they win where both fit."""
    full, short = widths if isinstance(widths, tuple) else (widths, [])
    return "\n".join(
        [f"@container (min-width: {w}rem) {{ .rb-lg-bar.rb-lg-s{w}::after {{ content:attr(data-short); }} }}"
         for w in short]
        + [f"@container (min-width: {w}rem) {{ .rb-lg-bar.rb-lg-w{w}::after {{ content:attr(data-full); }} }}"
           for w in full])


def free_line(names: list[str]) -> str:
    """'Free all day: Van 2, Bus 07, MPR1', wrapping between names only; "" when everything is used."""
    if not names:
        return ""
    return ("<p class='rb-lg-free'><strong>Free all day:</strong> "
            + ", ".join(f"<span style='white-space:nowrap'>{html.escape(ui.keep_together(n))}</span>" for n in names)
            + "</p>")


def _urgency(ln: dict) -> int:
    """0 a lane double-booked (two bookings at once: a conflict to settle), 1 any other problem (a turnover over the
    limit, a booking in a closed room), 2 the rest."""
    if not ln.get("problem"):
        return 2
    return 0 if resday.DOUBLE_WORDS in str(ln.get("line") or "") else 1


def folded(lanes: list[dict], opened: bool = False, shown: int = LANES_SHOWN) -> tuple[list[dict], int]:
    """(the lanes drawn, how many fold under "N more rooms and vehicles in use · Show"): at most `shown` lanes,
    double-booked ones first (never folded away), then other problems (a day the whole lodge turns over flags every
    room: those fold too), then lanes in use, each kept in its order; all of them when `opened`. No box that scrolls
    inside the page (SK2)."""
    if opened or len(lanes) <= shown:
        return list(lanes), 0 if not opened or len(lanes) <= shown else len(lanes) - shown
    ranked = sorted(range(len(lanes)), key=lambda i: (_urgency(lanes[i]), i))
    must = [i for i in ranked if _urgency(lanes[i]) == 0]
    keep = set(must) | set(ranked[:max(shown, len(must))])
    kept = [lanes[i] for i in ranked if i in keep]
    return kept, len(lanes) - len(kept)


def folded_problems(lanes: list[dict], kept: list[dict]) -> int:
    """How many of the folded lanes have a problem (said on the fold's line)."""
    return sum(1 for ln in lanes if ln.get("problem")) - sum(1 for ln in kept if ln.get("problem"))


def more_words(n: int, problems: int = 0) -> str:
    """'4 more rooms and vehicles in use · Show'; with problems among them, '16 more rooms and vehicles in use, 15
    with a problem · Show'."""
    with_ = f", {problems} with a problem" if problems else ""
    return f"{n} more {'room or vehicle' if n == 1 else 'rooms and vehicles'} in use{with_}\u00a0· Show"


def _toggle_more(day_iso: str) -> None:
    opened = set(st.session_state.get(MORE_KEY) or ())
    opened ^= {day_iso}
    st.session_state[MORE_KEY] = sorted(opened)


def _fold(lanes: list[dict], day: date) -> tuple[list[dict], int, bool]:
    opened = day.isoformat() in set(st.session_state.get(MORE_KEY) or ())
    shown, more = folded(lanes, opened)
    return shown, more, opened


def _more_button(n: int, opened: bool, day: date, problems: int = 0) -> None:
    """The fold's one quiet line: 'N more rooms and vehicles in use · Show' (how many of them have a problem), or
    Show fewer once open."""
    if not n:
        st.empty()
        return
    label = "Show fewer" if opened else more_words(n, problems)
    st.button(ui._md(label), key="lodge_more_lanes", type="tertiary", on_click=_toggle_more, args=(day.isoformat(),),
              icon=":material/expand_less:" if opened else ":material/expand_more:")


def _day_grid(ctx: ui.Context, lanes: list[dict], day: date, free: list[str], pins: dict | None = None) -> None:
    every = lanes
    lanes, more, opened = _fold(lanes, day)
    with st.container(key=home.DAY_BOX):
        if not lanes:
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>No room, lodge room or vehicle is "
                        "booked on this day.</span></div>", unsafe_allow_html=True)
        else:
            body, n, widths = grid_html(ctx, lanes, day, _now(ctx) if day == ui.today(ctx) else None, pins=pins)
            st.html(f"<style>{day_panel.CSS}{day_panel._cols_css(n)}{CSS}{_widths_css(widths)}</style>")
            st.markdown(body, unsafe_allow_html=True)
        _more_button(more, opened, day, folded_problems(every, lanes))
        st.markdown(free_line(free) + f"<p class='rb-lg-key'>{html.escape(KEY_LINE)}</p>", unsafe_allow_html=True)


def _day_list(ctx: ui.Context, lanes: list[dict], day: date, free: list[str]) -> None:
    """On a phone: one row per lane, its name and line, then each booking's time and title, opening Details."""
    heading = f"{day:%a %b} {day.day}"
    every = lanes
    lanes, more, opened = _fold(lanes, day)
    with st.container(key=home.DAY_BOX):
        st.html(f"<style>{CSS}</style>")
        if not lanes:
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>No room, lodge room or vehicle is "
                        "booked on this day.</span></div>", unsafe_allow_html=True)
        for ln in lanes:
            line = " · ".join(kept(p) for p in ln["parts"])
            st.markdown(f"<p class='rb-lg-list-head'>{html.escape(ui.keep_together(ln['name']))}</p>"
                        + (f"<p class='rb-lg-list-line{' rb-lg-warn' if ln['problem'] else ''}'>"
                           f"{_whole(html.escape(line))}</p>" if line else ""), unsafe_allow_html=True)
            for b in ln["bars"]:
                key = "lodge-bar-" + ui.wkey(ln["resource_id"], b["event_id"])
                when = "All day" if b["closure"] else rules.fmt_range(b["start"], b["end"]) if \
                    b["start"].date() == b["end"].date() else _stay_words(b, day)
                mark = (WARN + " ") if b["conflict"] else ""
                st.button(ui._md(f"{mark}{ui.keep_together(when)} · {b['label']}"), key=key, type="tertiary",
                          on_click=ui.open_details, args=([b["event_id"]], PAGE, f"{b['label']} · {heading}"))
        _more_button(more, opened, day, folded_problems(every, lanes))
        st.markdown(free_line(free) + "", unsafe_allow_html=True)


def _stay_words(b: dict, day: date) -> str:
    """A bar that runs past the day, as a list says it: 'From 4:00 PM', 'Until 10:00 AM', 'All day'."""
    d0 = pd.Timestamp(day)
    starts, ends = b["start"] >= d0, b["end"] <= d0 + pd.Timedelta(days=1)
    if starts and not ends:
        return f"From {rules.fmt_time(b['start'])}"
    if ends and not starts:
        return f"Until {rules.fmt_time(b['end'])}"
    return "All day" if not (starts and ends) else rules.fmt_range(b["start"], b["end"])


# ---------------------------------------------------------------------------
# The rail: This week, Tomorrow
# ---------------------------------------------------------------------------
def week_lines(hits: pd.DataFrame, day: date, today: date, turns: pd.DataFrame | None = None) -> list[dict]:
    """This week's lodge-rule hits (from the day shown, or today when later, to Sunday) by kind: one line each,
    '⚠︎ 4 double-booked rooms, the first tomorrow', '⚠︎ 1 double-booked vehicle, Sat', with the hits' keys. A day
    whose turnovers are over the limit is a check, said as the boards say it (resday.turnover_line, from `turns`,
    groupsplan.turnovers): 'ⓘ Sat Dec 26: 26 rooms turn over · 1 more than housekeeping can turn in 6 hours'. The
    turnover check is never in the conflict count's hits (counts.open_conflicts counts conflicts only), so with `turns`
    each day over the limit says so whether or not its hit is in `hits`; a line's "ids" are that day's stays, for
    Details when no hit of the day is in `hits`."""
    first, sunday = this_week(day, today)
    if first > sunday or (hits.empty and turns is None):
        return []
    v = hits[(hits["date"] >= first) & (hits["date"] <= sunday)] if not hits.empty else hits
    rows = {pd.Timestamp(r["day"]).date(): r for r in turns.to_dict("records")} if turns is not None else {}
    out = []
    for rule, one, many in WEEK_KINDS:
        mine = v[v["rule_id"] == rule].sort_values("date") if not v.empty else v
        if rule == "lodge_turnover":
            said = {d: list(g["key"]) for d, g in mine.groupby("date", sort=True)} if not mine.empty else {}
            over = {d for d, r in rows.items() if first <= d <= sunday and resday.turnover_line(r).startswith(
                resday.CHECK)}
            for d in sorted(over | set(said)):
                r = rows.get(d)
                words = (resday.turnover_line(r) if r is not None and r.get("out")
                         else f"{resday.CHECK} {d:%a %b} {d.day}: more rooms turn over than housekeeping can turn")
                out.append({"rule": f"{rule}-{d.isoformat()}", "words": words, "keys": said.get(d, []), "day": d,
                            "ids": list(r.get("event_ids") or []) if r is not None else []})
            continue
        if mine.empty:
            continue
        n = len(mine)
        d = mine.iloc[0]["date"]
        when = "today" if d == today else "tomorrow" if d == today + timedelta(days=1) else f"{d:%a}"
        words = f"{WARN} {n} {one if n == 1 else many}" + (f", {when}" if n == 1 else f", the first {when}")
        out.append({"rule": rule, "words": words, "keys": list(mine["key"]), "day": d})
    return out


def _this_week(ctx: ui.Context, hits: pd.DataFrame, day: date) -> None:
    st.markdown(f"<div class='rb-rail-head'>{icons.icon('date')}This week</div>", unsafe_allow_html=True)
    with st.container(key="rb_lodge_week_lines"):
        first, sunday = this_week(day, ui.today(ctx))
        turns = groupsplan.turnovers(ctx.events, first, sunday) if first <= sunday else None
        lines = week_lines(hits, day, ui.today(ctx), turns)
        if not lines:
            st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}Nothing double-booked this week.</div>",
                        unsafe_allow_html=True)
        for ln in lines:
            key = f"lodge-week-{ln['rule']}"
            said = ln["words"].removeprefix(WARN + " ").removeprefix(resday.CHECK + " ")
            if ln["keys"] or not ln.get("ids"):
                click = {"on_click": home._open_conflicts, "args": (day.isoformat(), ln["keys"], "", f"This week: {said}")}
            else:  # a turnover check the conflict count leaves out: that day's stays in Details
                d = ln["day"]
                click = {"on_click": ui.open_details, "args": (ln["ids"], PAGE, f"{d:%a %b} {d.day} · turnovers")}
            st.button(ui._md(ui.keep_together(ln["words"])), key=key, type="tertiary", **click)


def _tomorrow(ctx: ui.Context, day: date, open_conf: pd.DataFrame, sets: dict) -> None:
    nxt = day + timedelta(days=1)
    head = "Tomorrow" if day == ui.today(ctx) else f"{nxt:%A}"
    st.markdown(f"<div class='rb-rail-head'>{icons.icon('date')}{head}</div>", unsafe_allow_html=True)
    conf = open_conf[open_conf["severity"] == "conflict"] if not open_conf.empty else open_conf
    st.markdown(home.counts_html(home.next_day_tiles(ctx, ctx.events, nxt, conf), nxt, sets), unsafe_allow_html=True)
    turn = tomorrow_turnover(ctx, nxt)
    if turn:  # the boards' own turnover line (resday.turnover_line), never other words for it
        st.markdown(f"<p class='rb-lg-line'>{html.escape(ui.keep_together(turn))}</p>", unsafe_allow_html=True)
    st.button(f"Open {head.lower() if head == 'Tomorrow' else head}", key="lodge_open_next", type="tertiary",
              icon=":material/arrow_forward:", on_click=ui.set_day, args=(nxt,))


def tomorrow_turnover(ctx: ui.Context, nxt: date) -> str:
    """The next day's turnover line (resday.turnover_line), "" when no lodge room checks out then."""
    rows = groupsplan.turnovers(ctx.events, nxt, nxt).to_dict("records")
    return resday.turnover_line(rows[0]) if rows and rows[0]["out"] else ""


# ---------------------------------------------------------------------------
# The week strip
# ---------------------------------------------------------------------------
def week_words(row: dict) -> str:
    """'Thu 24 · 12 bookings · ⚠︎ 1', 'Sun 27 · Nothing booked'."""
    d = row["day"]
    head = f"{d:%a} {d.day}"
    if not row["bookings"] and not row["conflicts"]:
        return f"{head} · Nothing booked"
    out = f"{head} · {ui.plural(row['bookings'], 'booking')}"
    return out + (f" · {WARN} {row['conflicts']}" if row["conflicts"] else "")


def week_rows(ctx: ui.Context, monday: date, hits: pd.DataFrame) -> list[dict]:
    """Monday to Sunday by the count line's own definitions (`counts`), so a day's numbers on the strip are the ones
    the count line says when it is shown: its bookings (room bookings, lodge stays and vehicle trips, each booking
    once) and its conflicts. [{"day", "bookings", "conflicts"}]"""
    out = []
    for i in range(7):
        d = monday + timedelta(days=i)
        parts = counts(ctx, d, hits)
        ids = {i_ for t in parts if t["kind"] != "conflicts" for i_ in (t.get("ids") or [])}
        conf = next((int(t["n"]) for t in parts if t["kind"] == "conflicts"), 0)
        out.append({"day": d, "bookings": len(ids), "conflicts": conf})
    return out


def _week_strip(ctx: ui.Context, day: date, hits: pd.DataFrame) -> None:
    monday = day - timedelta(days=day.weekday())
    rows = week_rows(ctx, monday, hits)
    shown = next((i for i, r in enumerate(rows) if r["day"] == day), -1)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_lodge_week"):
        for i, row in enumerate(rows):
            key = f"{WEEK_KEY}{i}"
            words = week_words(row)
            st.button(ui._md(words.replace(" ", ui.NBSP)), key=key, type="tertiary", width="content",
                      on_click=ui.set_day, args=(row["day"],))
            ui.name_button(key, f"{row['day']:%A, %B} {row['day'].day}: " + words.split(" · ", 1)[1]
                           + (" (the day shown)" if i == shown else ""))
    st.html("<style>"
            f".st-key-{WEEK_KEY}{shown} button p {{ color:var(--rb-heading); font-weight:700; }}"
            f".st-key-{WEEK_KEY}{shown} button {{ text-decoration:underline; text-underline-offset:.25em; }}"
            "</style>")


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def render(ctx: ui.Context) -> None:
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    home._toolbar(ctx, day)
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                   f"{ctx.last_day.day}, {ctx.last_day.year}; this day may be incomplete.")
    st.html(f"<style>{home.HOME_CSS}{CSS}</style>")
    hits = lodge_hits(ctx)
    sets: dict = {}  # the conflicts each count of conflicts on the page opens (home._conflicts_clicked)
    _count_line(ctx, day, counts(ctx, day, hits))
    window = ui.in_range(ctx.events, day - timedelta(days=1), day)
    lanes = resday.lanes(window, ctx.snap.resources, day, turnovers=groupsplan.turnovers(ctx.events, day, day),
                         hits=hits, now=_now(ctx), status_of=ctx.status, plan=_plan(ctx))
    free = resday.free(ctx.snap.resources, lanes)
    items = _fix_items(ctx, day)
    if ui.is_phone():
        _fix_first(ctx, day, items)
        _day_list(ctx, lanes, day, free)
        home._todo_panel(ctx)
        home._offered(ctx)
        _tomorrow(ctx, day, hits, sets)
        _this_week(ctx, hits, day)
        home._rail_duty(ctx, day)
        _week_strip(ctx, day, hits)
    else:
        main, rail = st.columns([2.2, 1], gap="large")
        with main:
            _day_grid(ctx, lanes, day, free, fixfirst.pins(items))
        with rail:
            _fix_first(ctx, day, items)
            _this_week(ctx, hits, day)
            _tomorrow(ctx, day, hits, sets)
            home._rail_duty(ctx, day)
        home._todo_panel(ctx)
        home._offered(ctx)  # in the place right under To do, offers or none (nothing under it moves)
        _week_strip(ctx, day, hits)
    st.session_state[home.CONF_SETS] = sets
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)  # once: the grid's bars and the Tomorrow counts open Details through it
    home._conflicts_clicked()  # ... and a count of conflicts its conflicts
    home._show_conflicts(ctx, hits)
    ui.show_details(ctx, PAGE)
