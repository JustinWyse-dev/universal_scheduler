"""Ski lessons: a read-only, phone-first page for ski instructors, at /ski-instructor (and ?view=ski-instructor,
which app.py sends here once the sign-in check has run).

Top to bottom: the days that need an instructor in the posted window (skidays.day_lines and line_words over
skidays.posted_window: the ski TV board's lines), the lesson coverage sheet's open requests ("Shifts to pick up":
day, half, resort and section, never a name or a reason; skicover.open_requests), then one day of the ski sheet's
lessons for everyone, or with My days on only the lessons of the person the page is for, over the posted window.
A lesson says its time, its type (Ski, Snowboard, Equipment, Session), its resort when offsite, who teaches it and
the participant's initials: never a discipline, a support need, an appointment number or a volunteer's name. Its
card opens nothing (Details would show its notes and volunteers). Nothing on the page writes: the ski sheet and the
lesson coverage sheet are the source, and Roundup only reads them.

Whose My days (`whose`): the person signed in (sign-in on: &me= is ignored then), else the person "View as" shows,
else &me=<staff id> in the address, in sample mode only. With real data the page says one line and shows no schedule
until C.SKI_INSTRUCTOR_VIEW_REAL is on. Tests: tests/test_ski_instructor.py.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import auth, away, data, planning, readiness, skicover, skidays, ui
from .. import config as C
from .. import help as page_help
from ..rules import fmt_range
from ..theme import NO_INSTRUCTOR
from .my_schedule import UNMATCHED

PAGE = "ski-instructor"
NAME = "Ski lessons"
OFF_REAL = "The instructor view isn't turned on for this copy of Roundup yet."
PICK_UP = "To pick one up, add your name on the lesson coverage sheet."
NO_SHEET = "Roundup has no copy of the ski sheet yet."
DAY_KEY = "skii_day"    # the day picker
MINE_KEY = "skii_mine"  # My days
HALVES = {"AM": "Morning", "PM": "Afternoon"}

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
.rb-skii-time { font-weight: 700; }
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


def days_html(lines: list[skidays.DayLine]) -> str:
    """One line per day that needs an instructor, each with the red mark: the ski TV board's words."""
    items = "".join(f"<li>{_mark()}<span>{ui.keep_counts(html.escape(skidays.line_words(line)))}</span></li>"
                    for line in lines)
    return (f"<ul class='rb-fixbox rb-fixbox-{NO_INSTRUCTOR} rb-skii-days' "
            f"aria-label='Days that need an instructor'>{items}</ul>")


def offsite(code) -> str:
    """'Offsite at DV' for a lesson or request at another resort; '' at the home mountain."""
    code = "" if code is None or (not isinstance(code, str) and pd.isna(code)) else str(code).strip()
    return f"Offsite at {code}" if code else ""


def request_words(row: dict) -> str:
    """'Sat Dec 12 · AM · Single', 'Sun Dec 13 · All day · Offsite at PCM · Single': day, half, resort, section.
    Never who asked or why."""
    day = row["day"]
    bits = [f"{day:%a %b} {day.day}", str(row.get("half") or "") or "All day", offsite(row.get("resort")),
            str(row.get("section") or "")]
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


def card_html(row: dict, ev: dict | None) -> str:
    """One lesson: its time, its type and resort, who teaches it (or the red mark) and the participant's initials.
    An instructor on time off is counted, never named."""
    gone = set(away.who(ev)) if ev is not None else set()
    names = _names(row)
    teaching = [name for sid, name in names.items() if sid not in gone]
    n_away = sum(1 for sid in names if sid in gone)
    need = str(row.get(skidays.NEED) or "")
    short = need in (skidays.NONE, skidays.DRAFT)
    kind = str(row.get("lesson_type") or "") or str(row.get("section") or "") or "Lesson"
    parts = [f"<div class='rb-skii-time'>{_esc(fmt_range(row['start'], row['end']))}</div>",
             f"<div>{_esc(' · '.join(b for b in (kind, offsite(row.get('resort'))) if b))}</div>"]
    if short:
        parts.append(f"<div>{_mark()}</div>")
    if teaching:
        draft = " (draft)" if need == skidays.DRAFT else ""
        parts.append(f"<div>Teaching: {_esc(', '.join(teaching) + draft)}</div>")
    if n_away:
        parts.append(f"<div class='rb-muted'>{_esc(away.short_words(n_away))}</div>")
    initials = str(row.get("initials") or "").strip()
    if initials:
        who = "Participants" if ("&" in initials or "," in initials) else "Participant"
        parts.append(f"<div class='rb-muted'>{who}: {_esc(initials)}</div>")
    return f"<li class='rb-card{' rb-skii-none' if short else ''}'>{''.join(parts)}</li>"


def cards_html(rows: pd.DataFrame, by_id: dict, label: str) -> str:
    cards = "".join(card_html(r, by_id.get(str(r["event_id"]))) for r in rows.to_dict("records"))
    return f"<ul class='rb-skii-cards' aria-label='{html.escape(label, quote=True)}'>{cards}</ul>"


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
        page_help.empty(NO_SHEET, "Once the ski sheet is imported, its lessons show here.")
        return
    said = f"From the ski sheet{_as_of(ctx, 'ski')}. The sheet is the source: Roundup only reads it."
    st.markdown(f"<p class='rb-skii-src'>{_esc(said)}</p>", unsafe_allow_html=True)
    today = ui.today(ctx)
    first, last = skidays.posted_window(today)
    lessons = lessons_for(ctx)
    stops = data.where_data_stops(ctx.snap, ["ski"], last)
    _days(lessons, first, last, stops)
    _shifts(ctx, first, last)
    _lessons(ctx, lessons, today, first, last)


def span(first: date, last: date) -> str:
    """'Mon Dec 7 to Sun Dec 20'."""
    return f"{first:%a %b} {first.day} to {last:%a %b} {last.day}"


def _days(lessons: pd.DataFrame, first: date, last: date, stops: str) -> None:
    ui.section("Days that need an instructor")
    lines = skidays.day_lines(lessons, first, last)
    if lines:
        st.markdown(days_html(lines), unsafe_allow_html=True)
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


def _lessons(ctx: ui.Context, lessons: pd.DataFrame, today: date, first: date, last: date) -> None:
    ui.section("Lessons")
    me, expected = whose(ctx)
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    day = shown_day(ui.current_day(ctx), first, last)
    ui.keep_day_in_address(day)
    with st.container(key="rb_skii_controls"):
        if expected and not me:
            st.info(UNMATCHED, icon=":material/link_off:")
        mine = bool(me) and st.toggle("My days", key=MINE_KEY)
        if not mine:
            if st.session_state.get(DAY_KEY) != day:
                st.session_state[DAY_KEY] = day
            st.selectbox("Day", days, key=DAY_KEY, on_change=_picked, label_visibility="collapsed",
                         format_func=lambda d: day_label(d, today))
    with st.container(key="rb_skii_list"):
        if mine:
            _my_days(ctx, lessons, me, today, first, last)
        else:
            _one_day(ctx, lessons, day, today)


def _in_window(lessons: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    if lessons.empty:
        return lessons
    days = lessons["day"].map(lambda d: pd.Timestamp(d).date())
    return lessons[(days >= first) & (days <= last)]


def _one_day(ctx: ui.Context, lessons: pd.DataFrame, day: date, today: date) -> None:
    rows = _in_window(lessons, day, day)
    if rows.empty:
        page_help.empty(f"No lessons on the ski sheet on {day:%a %b} {day.day}.",
                        data.where_data_stops(ctx.snap, ["ski"], day) or "Pick another day.")
        return
    halves = rows["half"].astype(str)
    for half, words in (*HALVES.items(), ("", "Other times")):
        part = rows[halves == half] if half else rows[~halves.isin(list(HALVES))]
        if part.empty:
            continue
        ui.subsection(ui.keep_together(f"{words} · {ui.plural(len(part), 'lesson')}"))
        st.markdown(cards_html(part, ctx.by_id, f"{words}, {day_label(day, today)}"), unsafe_allow_html=True)


def _my_days(ctx: ui.Context, lessons: pd.DataFrame, me: str, today: date, first: date, last: date) -> None:
    rows = _in_window(lessons, first, last)
    if not rows.empty:
        rows = rows[rows["staff"].map(lambda s: me in [str(x) for x in s] if isinstance(s, (list, tuple)) else False)]
    if rows.empty:
        page_help.empty(f"No lessons for you on the ski sheet from {span(first, last)}.",
                        "Turn off My days to see everyone's lessons.")
        return
    for day, part in rows.groupby(rows["day"].map(lambda d: pd.Timestamp(d).date()), sort=True):
        ui.subsection(ui.keep_together(f"{day_label(day, today)} · {ui.plural(len(part), 'lesson')}"))
        st.markdown(cards_html(part, ctx.by_id, day_label(day, today)), unsafe_allow_html=True)
