"""Ski lessons: a read-only, phone-first page for ski instructors, at /ski-instructor (and ?view=ski-instructor,
which app.py sends here once the sign-in check has run).

Top to bottom: the viewer's next lesson (`next_lesson`, a card: day and time, its type in words, "Offsite at Deer
Valley" when offsite, the participants' initials; "No lessons for you in the next 14 days." with none ahead), the
days that need an instructor in the posted window (skidays.day_lines and line_words over skidays.posted_window: the
ski TV board's lines), each a button that opens that day below, the lesson coverage sheet's open requests ("Shifts
to pick up": day, morning or afternoon, resort and the lesson's type in words, never a name or a reason;
skicover.open_requests), then one day of the ski sheet's lessons for everyone, grouped by when they start and where
("9:00 AM · Canyons"), or with My days on only the lessons of the person the page is for, over the posted window.
A lesson says its time, its type in words (skidays.lesson_words: "Private lesson", "Group lesson · 3 participants",
"Equipment lesson"), its resort when offsite, who else teaches it (never "Teaching:" with your own name) and the
participant's initials: never a discipline, a support need, an appointment number or a volunteer's name. Its card
opens nothing (Details would show its notes and volunteers); for a role that assigns, a lesson that needs an
instructor has "Find someone", a link to the ski Day board on Program schedules for that day. Nothing on the page
writes: the ski sheet and the lesson coverage sheet are the source, and Roundup only reads them.

Whose My days (`whose`): the person signed in (sign-in on: &me= is ignored then), else the person "View as" shows,
else &me=<staff id> in the address, in sample mode only. My days is on to start with for the person signed in or the
one "View as" shows when they have lessons in the posted window (`mine_first`); &me= starts on everyone's.

Their own time off (`own_time_off`): on a day where the person My days is for is on time off over a lesson they are
on (the away marks: time off on the ski sheet, in Outlook or approved in Roundup), one line on top says so ("You're on
time off 12:00 PM–3:30 PM: your program manager will find cover for your 1:00 PM lesson.", never a reason), and that
lesson's card is muted. The page asks nobody to confirm anything. Someone else's time off is only counted. With real data the page says one line and shows no schedule
until C.SKI_INSTRUCTOR_VIEW_REAL is on. Tests: tests/test_ski_instructor.py, tests/test_ski_find_w22.py.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import auth, away, data, icons, planning, readiness, skicover, skidays, ui, words
from .. import config as C
from .. import help as page_help
from ..rules import fmt_range, fmt_time
from ..theme import NO_INSTRUCTOR
from .my_schedule import UNMATCHED

PAGE = "ski-instructor"
NAME = "Ski lessons"
OFF_REAL = "The instructor view isn't turned on for this copy of Roundup yet."
PICK_UP = "To pick one up, add your name on the lesson coverage sheet."
NO_SHEET = "Roundup has no copy of the ski sheet yet."
DAY_KEY = "skii_day"    # the day picker
MINE_KEY = "skii_mine"  # My days
MINE_FOR = "_skii_mine_for"  # whose My days MINE_KEY was set for: a new person starts on mine_first's answer
COVER_WORDS = "your program manager will find cover"
HALVES = {"AM": "Morning", "PM": "Afternoon"}
HALF_WORDS = {"AM": "morning", "PM": "afternoon"}  # a request's half day, in words
NEXT_HEAD = "Your next lesson"
FIND = "Find someone"  # a planner's link to the ski Day board for a lesson that needs an instructor
DAYS_HINT = "Pick a day to see its lessons below."
HOLD = "rb_hold_skii"  # the page below its source line: one box that keeps its height while drawn again


def no_lessons_words() -> str:
    """'No lessons for you in the next 14 days.' (the posted window's length, C.SKI_POSTED_DAYS)."""
    return f"No lessons for you in the next {C.SKI_POSTED_DAYS} days."

# Phone first: cards stack in one column on a phone and sit side by side where there is room, each as tall as its
# words; the picker, My days and the sheet's link are at least 2.75rem (44 px) tall. Words wrap between words only.
CSS = """<style>
.rb-skii-src { color: var(--rb-muted); margin: -.15rem 0 .5rem 0; }
ul.rb-skii-days { list-style: none; margin: .2rem 0 .6rem 0; }
ul.rb-skii-days > li { display: flex; flex-wrap: wrap; align-items: center; gap: .2rem .5rem; margin: 0; padding: 0;
  color: var(--rb-ink); }
ul.rb-skii-req { list-style: none; margin: .2rem 0 .5rem 0; padding: 0; display: flex; flex-direction: column;
  gap: .35rem; }
ul.rb-skii-req > li { margin: 0; padding: .45rem .75rem; border: 1px solid var(--rb-border); border-radius: 8px;
  background: var(--rb-card); color: var(--rb-ink); }
ul.rb-skii-cards { list-style: none; margin: .2rem 0 .8rem 0; padding: 0; display: grid; gap: .55rem;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 16rem), 1fr)); }
ul.rb-skii-cards > li.rb-card { margin: 0; padding: .6rem .8rem; display: flex; flex-direction: column; gap: .15rem;
  min-width: 0; border-left: 6px solid var(--rb-border); }
ul.rb-skii-cards > li.rb-skii-none { border-left-color: var(--st-no_instructor-border); }
ul.rb-skii-cards > li.rb-skii-off { border-left-color: var(--rb-muted); background: none; }
.rb-skii-own { margin: .1rem 0 .55rem 0; padding: .45rem .75rem; border: 1px solid var(--rb-muted);
  border-radius: 8px; color: var(--rb-ink); }
.rb-skii-time { font-weight: 700; }
.rb-skii-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 .5rem; }
.rb-skii-find a { font-weight: 600; color: var(--rb-heading); }
.rb-skii-group { margin: .55rem 0 .15rem 0; font-weight: 600; color: var(--rb-ink); }
.st-key-rb_skii_days { border: 1px solid var(--rb-border); border-left: 6px solid var(--st-no_instructor-border);
  border-radius: 8px; padding: .45rem .75rem; gap: .1rem; margin: .2rem 0 .6rem 0; }
.st-key-rb_skii_days .rb-skii-days-head { display: flex; flex-wrap: wrap; align-items: center; gap: .2rem .5rem;
  color: var(--rb-muted); padding-bottom: .3rem; margin-bottom: 1rem; }
.st-key-rb_skii_days button { min-height: 2.75rem; justify-content: flex-start; text-align: left;
  padding: .3rem .1rem; }
.st-key-rb_skii_days button p { white-space: normal; text-align: left; margin: 0; color: var(--rb-heading); }
.st-key-rb_skii_days button:hover p { text-decoration: underline; }
.st-key-rb_skii_controls [data-testid="stSelectbox"] { max-width: 24rem; }
.st-key-rb_skii_controls [data-testid="stSelectbox"] [role="group"] { min-height: 2.75rem; }
.st-key-rb_skii_controls [data-testid="stCheckbox"] label { min-height: 2.75rem; align-items: center; }
.st-key-rb_skii_pickup [data-testid="stLinkButton"] a { min-height: 2.75rem; }
</style>"""


# ---------------------------------------------------------------------------
# Whose My days, and which day
# ---------------------------------------------------------------------------
def whose(ctx: ui.Context) -> tuple[str, bool]:
    """(the staff id My days is for, or "", whether the page should know who this is).

    The person signed in (sign-in on: whoever "View as" shows, for an admin; &me= is ignored), else the person
    "View as" shows, else &me=<staff id> in the address, in sample mode only. Never a volunteer: a volunteer is
    never an instructor here. True with "": someone Roundup can't match, who gets UNMATCHED where My days would be."""
    staff = ctx.snap.staff
    instructors = set(staff.loc[staff["role"] != "volunteer", "staff_id"].astype(str)) if not staff.empty else set()
    if ctx.view.staff_id:
        sid = str(ctx.view.staff_id)
        return (sid if sid in instructors else ""), True
    if auth.auth_mode() == auth.AZURE:
        user = auth.current_user()
        row = ui.staff_for_email(staff, user.email) if user is not None else None
        sid = str(row["staff_id"]) if row is not None else ""
        return (sid if sid in instructors else ""), True
    if ctx.view.role in ui.PERSONAL_ROLES:
        return "", True
    asked = str(st.query_params.get("me") or "").strip()
    if ctx.snap.mode != "sample" or not asked:
        return "", False
    return (asked if asked in instructors else ""), True


def is_own(ctx: ui.Context) -> bool:
    """Is My days for the person signed in or the one "View as" shows (never only &me= in the address)?"""
    return bool(ctx.view.staff_id) or auth.auth_mode() == auth.AZURE


def mine_first(lessons: pd.DataFrame, me: str, own: bool, first: date, last: date) -> bool:
    """Does My days start on? For the person signed in or the one "View as" shows (`own`) when they have lessons in
    the posted window; &me= in the address starts on everyone's."""
    return bool(me) and own and not _mine(lessons, me, first, last).empty


def shown_day(asked: date, first: date, last: date) -> date:
    """The day the picker shows: the day asked for (?day=, the day the other pages share), held inside the posted
    window. A day before it shows the first posted day, a day past it the last: day 15 never shows."""
    return min(max(asked, first), last)


def day_label(day: date, today: date) -> str:
    """'Mon Dec 7 · today', 'Tue Dec 8 · tomorrow', 'Wed Dec 9'."""
    tag = " · today" if day == today else " · tomorrow" if day == today + timedelta(days=1) else ""
    return f"{day:%a %b} {day.day}{tag}"


def _picked() -> None:
    picked = st.session_state.get(DAY_KEY)
    if picked:
        ui.set_day(picked)


# ---------------------------------------------------------------------------
# The words (HTML)
# ---------------------------------------------------------------------------
def _esc(text) -> str:
    return ui.keep_together(html.escape(str(text)))


def _mark() -> str:
    """The red ✕ No instructor mark: an icon and words, never color alone."""
    return (f"<span class='rb-st rb-st-{NO_INSTRUCTOR}'><span aria-hidden='true'>"
            f"{html.escape(readiness.ICONS[NO_INSTRUCTOR])}</span>{html.escape(readiness.WORDS[NO_INSTRUCTOR])}</span>")


def offsite(code) -> str:
    """'Offsite at Deer Valley' for a lesson or request at another resort (words.offsite: the resort's name, never
    its code alone); '' at the home mountain."""
    return words.offsite(code)


def request_words(row: dict) -> str:
    """'Sat Dec 12 · morning · private lesson', 'Sun Dec 13 · all day · Park City Mountain · private lesson': day,
    morning or afternoon, the resort by name when offsite, and the lesson's type in words (skidays.type_words).
    Never who asked or why."""
    day = row["day"]
    half = str(row.get("half") or "").strip()
    kind = skidays.type_words(row.get("section"))
    bits = [f"{day:%a %b} {day.day}", HALF_WORDS.get(half, half) or "all day", words.resort(row.get("resort")),
            kind[:1].lower() + kind[1:] if kind in skidays.SECTION_WORDS.values() else kind]
    return " · ".join(b for b in bits if b)


def requests_html(requests: pd.DataFrame) -> str:
    items = "".join(f"<li>{_esc(request_words(r))}</li>" for r in requests.to_dict("records"))
    return f"<ul class='rb-skii-req' aria-label='Shifts to pick up'>{items}</ul>"


def _names(row: dict) -> dict[str, str]:
    """A lesson's instructors (staff ids) -> their names as skidays.lessons wrote them, in the same order (the
    sheet's own name for someone not on the staff list); "Someone" when they don't line up. Never an id."""
    ids = [str(s) for s in (row.get("staff") if isinstance(row.get("staff"), (list, tuple)) else [])]
    names = [n for n in str(row.get("instructor") or "").split(", ") if n]
    return dict(zip(ids, names)) if len(ids) == len(names) else {sid: "Someone" for sid in ids}


def kind_words(row: dict, ev: dict | None = None) -> str:
    """A lesson's type in words and its resort when offsite: 'Private lesson · Offsite at Deer Valley', 'Group lesson ·
    3 participants' (the sign-ups on its event, when it has them)."""
    booked = ev.get("booked") if ev is not None else None
    return " · ".join(b for b in (skidays.lesson_words(row, booked), offsite(row.get("resort"))) if b)


def find_link(day) -> str:
    """The address of the ski Day board on Program schedules for `day` (?cal=ski&tab=day&day=): where a role that
    assigns finds someone for a lesson. Ski lessons itself writes nothing."""
    when = pd.Timestamp(day).date().isoformat()
    return f"programs?cal=ski&tab=day&day={when}"


def card_html(row: dict, ev: dict | None, me: str = "", *, day_words: str = "", find: str = "") -> str:
    """One lesson: its time (after `day_words`, "Mon Dec 28 · today", when given), its type in words and resort, who
    teaches it (or the red mark) and the participant's initials. On a lesson `me` (whose page this is) is on, it names
    who else teaches ("Also teaching: …"), never `me`, and nothing there when only `me` does. An instructor on time
    off is counted, never named. On a lesson `me` is on while on time off, the card is muted and says a program
    manager finds cover, in place of counting them. `find`: the address of "Find someone" (find_link), for a role
    that assigns on a lesson that needs an instructor."""
    gone = set(away.who(ev)) if ev is not None else set()
    names = _names(row)
    mine = bool(me) and me in names
    teaching = [name for sid, name in names.items() if sid not in gone and sid != (me if mine else None)]
    mine_off = mine and me in gone
    n_away = sum(1 for sid in names if sid in gone and sid != (me if mine_off else None))
    need = str(row.get(skidays.NEED) or "")
    short = need in (skidays.NONE, skidays.DRAFT)
    when = fmt_range(row["start"], row["end"])
    when = f"{day_words} · {when}" if day_words else when
    parts = [f"<div class='rb-skii-head'><span class='rb-skii-time'>{_esc(when)}</span>"
             f"<span>{_esc(kind_words(row, ev))}</span></div>"]
    if short:
        parts.append(f"<div>{_mark()}</div>")
    if teaching:
        draft = " (draft)" if need == skidays.DRAFT else ""
        label = "Also teaching" if mine else "Teaching"
        parts.append(f"<div>{label}: {_esc(', '.join(teaching) + draft)}</div>")
    if mine_off:
        parts.append(f"<div>{icons.icon('unavailable')}{_esc(f'Time off: {COVER_WORDS}.')}</div>")
    if n_away:
        parts.append(f"<div class='rb-muted'>{_esc(away.short_words(n_away))}</div>")
    initials = str(row.get("initials") or "").strip()
    if initials:
        who = "Participants" if ("&" in initials or "," in initials) else "Participant"
        parts.append(f"<div class='rb-muted'>{who}: {_esc(initials)}</div>")
    if find and short:
        parts.append(f"<div class='rb-skii-find'><a href='{html.escape(find, quote=True)}' target='_self'>"
                     f"{icons.icon('needs')}{html.escape(FIND)}</a></div>")
    marks = (" rb-skii-none" if short else "") + (" rb-skii-off" if mine_off else "")
    return f"<li class='rb-card{marks}'>{''.join(parts)}</li>"


def cards_html(rows: pd.DataFrame, by_id: dict, label: str, me: str = "", *, find=None) -> str:
    """The lessons as cards. `find(row)`: the address of a card's "Find someone" ("" for none)."""
    cards = "".join(card_html(r, by_id.get(str(r["event_id"])), me, find=find(r) if find is not None else "")
                    for r in rows.to_dict("records"))
    return f"<ul class='rb-skii-cards' aria-label='{html.escape(label, quote=True)}'>{cards}</ul>"


# ---------------------------------------------------------------------------
# Their own time off
# ---------------------------------------------------------------------------
def _clock(text) -> object:
    """'12:00' -> 12:00 (a time), else None."""
    found = str(text or "").strip()[:5]
    try:
        return pd.Timestamp(f"2000-01-01 {found}").time() if found else None
    except ValueError:
        return None


def time_off_spans(events: pd.DataFrame, plans, me: str, day: date) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """The person's time off on `day`, as (start, end) inside the day, soonest first and joined where they touch:
    time-off entries on the schedule (the ski sheet's OFF, Outlook's, an approved coverage request; never a cancelled
    one) and time off approved in Roundup (the plans' availability exceptions). Never a reason."""
    begin, finish = pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(days=1)
    spans = []
    if events is not None and not events.empty:
        off = events[(events["event_type"] == away.TIME_OFF) & (events["status"] != "cancelled")]
        for start, end, people in zip(off["start"], off["end"], off["staff"]):
            if me in [str(x) for x in (people if isinstance(people, (list, tuple)) else [])]:
                a, b = max(pd.Timestamp(start), begin), min(pd.Timestamp(end), finish)
                if a < b:
                    spans.append((a, b))
    exc = getattr(plans, "availability_exceptions", None)
    if exc is not None and not exc.empty:
        mine = exc[(exc["staff_id"].astype(str) == me) & (exc["kind"] == "off") & (exc["status"] == "approved")
                   & (exc["day"].astype(str).str[:10] == day.isoformat())]
        for r in mine.to_dict("records"):
            a, b = _clock(r.get("start_time")), _clock(r.get("end_time"))
            spans.append((pd.Timestamp.combine(day, a) if a else begin, pd.Timestamp.combine(day, b) if b else finish))
    joined: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for a, b in sorted(spans):
        if joined and a <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], b))
        else:
            joined.append((a, b))
    return joined


def own_time_off(rows: pd.DataFrame, by_id: dict, events: pd.DataFrame, plans, me: str, day: date) -> str:
    """'You're on time off 12:00 PM–3:30 PM: your program manager will find cover for your 1:00 PM lesson.' when `me`
    is on time off over lessons they're on that day (their away mark), '' otherwise. Only the time off that overlaps
    those lessons is said ("all day" for a whole day); never a reason."""
    if not me or rows is None or rows.empty:
        return ""
    mine = []
    for r in rows.to_dict("records"):
        ev = by_id.get(str(r["event_id"]))
        on = [str(x) for x in (r.get("staff") if isinstance(r.get("staff"), (list, tuple)) else [])]
        if me in on and ev is not None and me in away.who(ev):
            mine.append(r)
    if not mine:
        return ""
    spans = [(a, b) for a, b in time_off_spans(events, plans, me, day)
             if any(a < pd.Timestamp(r["end"]) and pd.Timestamp(r["start"]) < b for r in mine)]
    whole = pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(days=1)
    if not spans or any(a <= whole[0] and b >= whole[1] for a, b in spans):
        when = "all day"
    else:
        when = " and ".join(fmt_range(a, b) for a, b in spans)
    starts = sorted({pd.Timestamp(r["start"]) for r in mine})
    times = [fmt_time(t) for t in starts]
    which = times[0] if len(times) == 1 else ", ".join(times[:-1]) + f" and {times[-1]}"
    return f"You're on time off {when}: {COVER_WORDS} for your {which} lesson{'s' if len(mine) > 1 else ''}."


def _own_line(words: str) -> None:
    if words:
        st.markdown(f"<p class='rb-skii-own'>{icons.icon('unavailable')}{_esc(words)}</p>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def lessons_for(ctx: ui.Context) -> pd.DataFrame:
    """The ski sheet's lessons as this role sees the schedule (skidays.lessons on the merged events: published
    plans only for a staff member, as on the TV board; drafts too for a role that publishes them)."""
    snap, plans = ctx.snap, ctx.plans
    return skidays.lessons(snap.events, snap.ski_rows, staff=snap.staff,
                           off=lambda sid, start, end: planning.off_during(plans, sid, start, end))


def _as_of(ctx: ui.Context, key: str) -> str:
    found = next((s for s in data.source_times(ctx.snap) if s.key == key), None)
    return f" as of {ui.fmt_stamp(found.as_of)}" if found is not None and found.as_of else ""


def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, NAME)
    if ctx.snap.mode == "real" and not C.SKI_INSTRUCTOR_VIEW_REAL:
        page_help.empty(OFF_REAL)
        return
    st.html(CSS)
    rows = ctx.snap.ski_rows
    if rows is None or rows.empty:
        page_help.empty(NO_SHEET, "Once the ski sheet is imported, its lessons show here.", kind=page_help.YET)
        return
    said = f"From the ski sheet{_as_of(ctx, 'ski')}. The sheet is the source: Roundup only reads it."
    st.markdown(f"<p class='rb-skii-src'>{_esc(said)}</p>", unsafe_allow_html=True)
    today = ui.today(ctx)
    first, last = skidays.posted_window(today)
    lessons = lessons_for(ctx)
    stops = data.where_data_stops(ctx.snap, ["ski"], last)
    who = whose(ctx)
    with st.container(key=HOLD):  # keeps its room while the page is drawn again (ui._theme_marker), so nothing jumps
        _next(ctx, lessons, who[0], today, first, last)
        _days(lessons, first, last, stops)
        _shifts(ctx, first, last)
        _lessons(ctx, lessons, today, first, last, who=who)


def span(first: date, last: date) -> str:
    """'Mon Dec 7 to Sun Dec 20'."""
    return f"{first:%a %b} {first.day} to {last:%a %b} {last.day}"


def _now(ctx: ui.Context, today: date) -> pd.Timestamp:
    """Utah's clock (the start of the sample's own today while the sample shows another day): todo.now_for."""
    from ..todo import now_for
    return pd.Timestamp(now_for(ctx.snap.mode, today))


def next_lesson(lessons: pd.DataFrame, me: str, now, first: date, last: date) -> dict | None:
    """`me`'s next lesson in the posted window (one on now counts: it hasn't ended), soonest first; None with none."""
    rows = _mine(lessons, me, first, last)
    if rows.empty:
        return None
    rows = rows[pd.to_datetime(rows["end"]) > pd.Timestamp(now)]
    return None if rows.empty else rows.sort_values(["start", "event_id"], kind="stable").iloc[0].to_dict()


def _next(ctx: ui.Context, lessons: pd.DataFrame, me: str, today: date, first: date, last: date) -> None:
    """The viewer's next lesson first, on a phone's first screen: a card with its day and time, its type in words,
    "Offsite at …" and the initials; "No lessons for you in the next 14 days." with none ahead. Only for a page
    that is someone's (whose): a planner viewing as themselves has no lessons to show here."""
    if not me:
        return
    ui.section(NEXT_HEAD)
    found = next_lesson(lessons, me, _now(ctx, today), first, last)
    if found is None:
        st.markdown(f"<p>{_esc(no_lessons_words())}</p>", unsafe_allow_html=True)
        return
    day = pd.Timestamp(found["day"]).date()
    card = card_html(found, ctx.by_id.get(str(found["event_id"])), me, day_words=day_label(day, today))
    st.markdown(f"<ul class='rb-skii-cards rb-skii-next' aria-label='{html.escape(NEXT_HEAD, quote=True)}'>"
                f"{card}</ul>", unsafe_allow_html=True)


def _open_day(day: date) -> None:
    """A day that needs an instructor, picked (a callback): the Lessons below show that day, everyone's."""
    st.session_state[DAY_KEY] = day
    st.session_state[MINE_KEY] = False
    ui.set_day(day)


def _days(lessons: pd.DataFrame, first: date, last: date, stops: str) -> None:
    ui.section("Days that need an instructor")
    lines = skidays.day_lines(lessons, first, last)
    if lines:
        with st.container(key="rb_skii_days"):
            st.markdown(f"<div class='rb-skii-days-head'>{_mark()}<span>{_esc(DAYS_HINT)}</span></div>",
                        unsafe_allow_html=True)
            for line in lines:
                said = skidays.line_words(line)
                st.button(ui.keep_counts(said), key=f"rb_skii_day_{line.day.isoformat()}", type="tertiary",
                          icon=icons.md("date"), on_click=_open_day, args=(line.day,),
                          help=f"Show the lessons on {line.day:%a %b} {line.day.day}")
    else:
        said = (f"Every lesson on the ski sheet from {span(first, last)} has an instructor."
                if not _in_window(lessons, first, last).empty else f"No lessons on the ski sheet from {span(first, last)}.")
        st.markdown(f"<p>{_esc(said)}</p>", unsafe_allow_html=True)
    if stops:
        st.caption(ui.keep_together(stops))


def _shifts(ctx: ui.Context, first: date, last: date) -> None:
    ui.section("Shifts to pick up")
    coverage = ctx.snap.ski_coverage
    url = C.SHEET_LINKS.get("ski_coverage", "")
    with st.container(key="rb_skii_pickup"):
        if coverage is None or coverage.empty:
            st.markdown(f"<p>{_esc('Roundup has no copy of the lesson coverage sheet yet.')}</p>",
                        unsafe_allow_html=True)
            return
        st.caption(ui.keep_together(f"From the lesson coverage sheet{_as_of(ctx, 'ski_coverage')}."))
        requests = skicover.open_requests(coverage, first, last)
        if requests.empty:
            st.markdown(f"<p>{_esc(f'No open requests from {span(first, last)}.')}</p>", unsafe_allow_html=True)
        else:
            st.markdown(requests_html(requests), unsafe_allow_html=True)
            st.markdown(f"<p>{_esc(PICK_UP)}</p>", unsafe_allow_html=True)
        if url:
            st.link_button("Open the lesson coverage sheet", url, icon=":material/table_view:",
                           help="Opens in a new tab. Roundup only reads the sheet.")


def _lessons(ctx: ui.Context, lessons: pd.DataFrame, today: date, first: date, last: date, *,
             who: tuple[str, bool] | None = None) -> None:
    ui.section("Lessons")
    me, expected = who if who is not None else whose(ctx)
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    day = shown_day(ui.current_day(ctx), first, last)
    ui.keep_day_in_address(day)
    if st.session_state.get(MINE_FOR) != me:  # a new person starts where mine_first says
        st.session_state[MINE_FOR] = me
        st.session_state[MINE_KEY] = mine_first(lessons, me, is_own(ctx), first, last)
    with st.container(key="rb_skii_controls"):
        if expected and not me:
            st.info(UNMATCHED, icon=":material/link_off:")
        mine = bool(me) and st.toggle("My days", key=MINE_KEY)
        if not mine:
            if st.session_state.get(DAY_KEY) != day:
                st.session_state[DAY_KEY] = day
            st.selectbox("Day", days, key=DAY_KEY, on_change=_picked, label_visibility="collapsed",
                         format_func=lambda d: day_label(d, today))
    find = _finder(ctx, today)
    with st.container(key="rb_skii_list"):
        if mine:
            _my_days(ctx, lessons, me, today, first, last, find=find)
        else:
            _one_day(ctx, lessons, day, today, me, find=find)


def _finder(ctx: ui.Context, today: date):
    """For a role that assigns: a lesson's "Find someone" address (find_link) while it is still to come; else None.
    The link only opens the ski Day board: Ski lessons writes nothing."""
    if not ctx.can("assignments"):
        return None
    now = _now(ctx, today)
    return lambda row: find_link(row["day"]) if pd.Timestamp(row["end"]) > now else ""


def _in_window(lessons: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    if lessons.empty:
        return lessons
    days = lessons["day"].map(lambda d: pd.Timestamp(d).date())
    return lessons[(days >= first) & (days <= last)]


def _mine(lessons: pd.DataFrame, me: str, first: date, last: date) -> pd.DataFrame:
    """The lessons `me` is on from `first` to `last` (time off or not: they stay on it)."""
    rows = _in_window(lessons, first, last)
    if rows.empty or not me:
        return rows.iloc[0:0]
    return rows[rows["staff"].map(lambda s: me in [str(x) for x in s] if isinstance(s, (list, tuple)) else False)]


def group_words(start, resort) -> str:
    """'9:00 AM · Canyons' (the resort by name when offsite), '9:00 AM' at the home mountain: a group's heading."""
    place = words.resort(resort)
    return " · ".join(b for b in (fmt_time(pd.Timestamp(start)), place) if b)


def groups_html(rows: pd.DataFrame, by_id: dict, label: str, me: str = "", *, find=None) -> str:
    """The lessons grouped by when they start and where (as the ski TV board's lineup groups them): each group's
    heading ("9:00 AM · Canyons · 2 lessons"), then its cards. One group needs no heading of its own."""
    keys = list(zip(pd.to_datetime(rows["start"]), rows["resort"].fillna("").astype(str)))
    order = sorted(dict.fromkeys(keys), key=lambda k: (k[0], words.resort(k[1])))
    if len(order) <= 1:
        return cards_html(rows, by_id, label, me, find=find)
    out = []
    for start, resort in order:
        part = rows[[k == (start, resort) for k in keys]]
        head = f"{group_words(start, resort)} · {ui.plural(len(part), 'lesson')}"
        out.append(f"<div class='rb-skii-group'>{_esc(ui.keep_counts(head))}</div>"
                   + cards_html(part, by_id, f"{label}, {group_words(start, resort)}", me, find=find))
    return "".join(out)


def _one_day(ctx: ui.Context, lessons: pd.DataFrame, day: date, today: date, me: str = "", *, find=None) -> None:
    rows = _in_window(lessons, day, day)
    if rows.empty:
        page_help.empty(f"No lessons on the ski sheet on {day:%a %b} {day.day}.",
                        data.where_data_stops(ctx.snap, ["ski"], day) or "Pick another day.")
        return
    _own_line(own_time_off(rows, ctx.by_id, ctx.snap.events, ctx.plans, me, day))
    halves = rows["half"].astype(str)
    for half, words_ in (*HALVES.items(), ("", "Other times")):
        part = rows[halves == half] if half else rows[~halves.isin(list(HALVES))]
        if part.empty:
            continue
        ui.subsection(ui.keep_together(f"{words_} · {ui.plural(len(part), 'lesson')}"))
        st.markdown(groups_html(part, ctx.by_id, f"{words_}, {day_label(day, today)}", me, find=find),
                    unsafe_allow_html=True)


def _my_days(ctx: ui.Context, lessons: pd.DataFrame, me: str, today: date, first: date, last: date, *,
             find=None) -> None:
    rows = _mine(lessons, me, first, last)
    if rows.empty:
        page_help.empty(f"No lessons for you on the ski sheet from {span(first, last)}.",
                        "Turn off My days to see everyone's lessons.")
        return
    for day, part in rows.groupby(rows["day"].map(lambda d: pd.Timestamp(d).date()), sort=True):
        ui.subsection(ui.keep_together(f"{day_label(day, today)} · {ui.plural(len(part), 'lesson')}"))
        _own_line(own_time_off(part, ctx.by_id, ctx.snap.events, ctx.plans, me, day))
        st.markdown(cards_html(part, ctx.by_id, day_label(day, today), me, find=find), unsafe_allow_html=True)
